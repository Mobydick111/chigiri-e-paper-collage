"""Exercise the real pre-lock handoff with local images and scripted critic replies."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from current_fixture import TwoSheetRunFixture, trial_reply
import case_budget as budget
import joint_workflow as j
from material_selection import validate_selection
from orchestrate_generation import inspect_run, _summary


class TrialReviewTests(TwoSheetRunFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan, self.roles = self.ready_for_materials()
        self.report = self.plan.parent / 'material-precheck/material-search.json'
        self.pool = {key: j.read(row['path'])['candidates']
                     for key, row in j.read(self.report)['proposals'].items()}
        self.output = self.base/'selection'
        self.issue = dict(check='transitions', piece_ids=['1'], action='Try darker stock on the back plane.')

    def choose(self, first=0, second=0, reason='Observed at native size.', report=None):
        report = report or self.report
        rows = {k: dict(candidate_id=self.pool[k][n]['id'], evidence=reason)
                for k, n in [('1', first), ('2', second)]}
        decision = self.put('decision.json', dict(report_sha256=j.sha256(report),
                            decision='SELECT', reviewer='author', native_size_inspected=True, pieces=rows))
        return j.choose_materials(self.root, report, decision, self.output)

    def review(self, reply, reader='critic'):
        return j.review_trial(self.root, self.put('response.json', reply), reader)

    def test_unreviewed_choice_stays_open_and_invalid_reviews_cannot_pass(self):
        first = self.choose(1)
        self.assertEqual(first['status'], 'AWAITING_TRIAL_REVIEW')
        self.assertEqual(self.choose(1), first)
        self.assertFalse(self.output.exists())
        self.assertNotIn('material_lock', j.read(self.root/'run.json'))
        self.assertEqual(inspect_run(self.root)['request_sha256'], first['request_sha256'])
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.choose(2)
        request = j.read(first['request'])
        self.assertNotIn('author', request)
        self.assertNotIn('Observed at native size.', json.dumps(request))
        self.assertEqual(set(request['originals']), {'1','2'})
        self.assertTrue(request['stock_sheets'])
        with Image.open(request['trial']['path']) as image:
            # This trial must show the selected alternative, even without a focused board.
            with Image.open(self.pool['1'][1]['evidence']['graded']['path']) as crop:
                self.assertEqual(image.size, tuple(self.canvas))
                report = j.read(self.report)
                preview = j.read(report['selection_preview']['path'])
                a, b, _, _ = preview['canvas_binding']['pieces']['1']['box']
                self.assertEqual(image.getpixel((402,275)), crop.getpixel((402-a,275-b)))
        good = trial_reply(first)
        repeated = {key: dict(status='pass', observation='fine') for key in good['checks']}
        for override in (dict(independent=False), dict(request_sha256='stale'), dict(checks={}),
                         dict(checks=repeated), dict(issues=[self.issue]), dict(decision='REVISE')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.review(dict(good, **override))
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.review(good, 'author')
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.review(good, 'fixture-reader')
        for issue in (dict(self.issue, action=''), dict(self.issue, piece_ids=['missing'])):
            with self.assertRaisesRegex(ValueError, 'locate'):
                self.review(trial_reply(first, revise=[issue]))
        self.assertEqual(self.review(good)['status'], 'TRIAL_APPROVED')
        # A new set of valid cuts must return to review even with a prior PASS.
        new = self.choose(2)
        self.assertEqual(new['status'], 'AWAITING_TRIAL_REVIEW')
        self.assertNotEqual(new['request_sha256'], first['request_sha256'])
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.review(good, 'second')

    def test_rejected_trial_requires_changed_pixels_and_comparison_then_can_lock(self):
        first = self.choose()
        reply = trial_reply(first, revise=[self.issue])
        failed = self.review(reply)
        self.assertEqual(failed['status'], 'NEEDS_MATERIAL_REVISION')
        self.assertEqual(failed['affected_piece_ids'], ['1'])
        self.assertEqual(j.read(failed['report']), reply)
        self.assertEqual(inspect_run(self.root)['issues'], [self.issue])
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(ValueError, 'unchanged'):
            self.choose(reason='Changed the explanation only.')
        with self.assertRaisesRegex(ValueError, 'each rejected area'):
            self.choose(second=1)
        with contextlib.redirect_stdout(io.StringIO()):
            cached = j.search(self.root, self.plan, self.base/'cached', self.roles)
        with self.assertRaisesRegex(ValueError, 'unchanged'):
            self.choose(report=cached['report'])
        second = self.choose(1)
        request = j.read(second['request'])
        self.assertEqual(request['previous_trial'], j.read(first['request'])['trial'])
        self.assertEqual(request['changed_piece_ids'], ['1'])
        self.assertEqual(request['prior_issues'][0]['action'], self.issue['action'])
        with self.assertRaisesRegex(ValueError, 'independent'):
            self.review(trial_reply(second))
        with self.assertRaisesRegex(ValueError, 'compare'):
            self.review(dict(trial_reply(second), reassessment=[]), 'second')
        passed = self.review(trial_reply(second), 'second')
        self.assertEqual(passed['status'], 'TRIAL_APPROVED')
        self.assertNotIn('material_lock', j.read(self.root/'run.json'))
        selected = self.choose(1)
        self.assertEqual(selected['status'], 'READY_FOR_ASSEMBLY')
        self.assertIn('material_lock', j.read(self.root/'run.json'))
        plan = j.read(selected['piece_plan'])
        self.assertEqual(validate_selection(plan)['1']['id'], self.pool['1'][1]['id'])
        Path(passed['report']).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed'):
            j.assemble(self.root, selected['piece_plan'])

    def test_two_extra_searches_only_and_no_quota_override(self):
        run = j.read(self.root/'run.json')
        path = run['case_budget_record']['path']
        ledger = j.read(path)
        ledger['limits']['material_searches'] = 1  # First real search already used.
        j.write(path, ledger)
        self.assertEqual(budget.snapshot(run)['material_searches'], dict(used=1, limit=1))
        for attempt in range(3):
            trial = self.choose(attempt)
            reply = trial_reply(trial, revise=[self.issue])
            result = self.review(reply, f'critic-{attempt}')
            self.assertEqual(result['repairs_remaining'], 2-attempt)
            self.assertEqual(budget.snapshot(run)['material_searches']['limit'], min(attempt+2,3))
            with self.assertRaisesRegex(ValueError, 'no pending'):
                self.review(reply, 'duplicate')
            if attempt < 2:
                self.assertEqual(result['status'], 'NEEDS_MATERIAL_REVISION')
                with budget.lazy_operation(self.root, 'material_searches') as sample:
                    sample()
        self.assertEqual(result['status'], 'TRIAL_REVIEW_EXHAUSTED')
        self.assertEqual(self.choose(3)['status'], 'TRIAL_REVIEW_EXHAUSTED')
        self.assertFalse(self.output.exists())
        self.assertNotIn('material_lock', j.read(self.root/'run.json'))
        self.assertEqual(budget.snapshot(run)['assemblies']['used'], 0)
        self.assertEqual(budget.snapshot(run)['material_searches'], dict(used=3, limit=3))
        linked = j.init(self.manifest, self.base/'linked', self.user_subject,
                        backend='chatgpt-imagegen', continue_case=self.root)
        self.assertEqual(budget.trial_history(linked), budget.trial_history(run))
        self.assertEqual(budget.trial_rejections(budget.trial_history(linked)), 3)

    def test_unresolved_rejection_blocks_earlier_plan_and_each_issue_needs_repair(self):
        self.review(trial_reply(self.choose()))
        selected = self.choose()
        self.output = self.base/'revision'
        trial = self.choose(1)
        issues = [self.issue, dict(check='detail', piece_ids=['2'], action='Reframe the front edge.')]
        self.review(trial_reply(trial, revise=issues), 'second')
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            j.assemble(self.root, selected['piece_plan'])
        with self.assertRaisesRegex(ValueError, 'each rejected area'):
            self.choose(first=2)
        revised = self.choose(first=2, second=1)
        comparisons = trial_reply(revised)
        with self.assertRaisesRegex(ValueError, 'compare'):
            self.review(dict(comparisons, reassessment=['fixed']*2), 'third')
        self.assertEqual(self.review(comparisons, 'third')['status'], 'TRIAL_APPROVED')
        self.assertEqual(self.choose(2, 1)['status'], 'READY_FOR_ASSEMBLY')

    def test_cli_and_image_binding(self):
        first = self.choose()
        summary = _summary('choose-materials', first, self.root)
        self.assertEqual(summary['result_paths']['request'], first['request'])
        self.assertEqual(summary['request_sha256'], first['request_sha256'])
        path = Path(j.read(first['request'])['trial']['path'])
        pixels = path.read_bytes()
        path.write_bytes(pixels + b'!')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.review(trial_reply(first))
        path.write_bytes(pixels)
        submission = j.read(first['request'])['submission']
        self.assertEqual(Path(submission['cli']), Path(j.__file__).with_name('orchestrate_generation.py'))
        reply = Path(submission['reply'])
        reply.write_text(json.dumps(trial_reply(first, revise=[self.issue])))
        cli = [submission['python'], '-B', submission['cli']]
        result = json.loads(subprocess.check_output([*cli, 'review-trial',
            '--run', submission['run'], '--assessment', reply, '--reader-id', 'critic'], text=True))
        self.assertEqual(result['status'], 'NEEDS_MATERIAL_REVISION')
        self.assertEqual(result['affected_piece_ids'], ['1'])
        self.assertEqual(result['trial_actions'], [self.issue])
        self.assertEqual(Path(result['result_paths']['report']).read_bytes(), reply.read_bytes())
        self.assertIn('choose-materials', result['next_step'])
        resumed = json.loads(subprocess.check_output([*cli, 'inspect', '--run', self.root, 'status'], text=True))
        self.assertEqual(resumed['reader_id'], 'critic')
        for key in ('status', 'request_sha256', 'trial_actions', 'repairs_remaining', 'next_step'):
            self.assertEqual(resumed[key], result[key])
