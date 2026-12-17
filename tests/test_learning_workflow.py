"""Local learning sidecars, manual report edits and explicit knowledge publication."""
import json
import contextlib
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import learning_workflow as learning
import orchestrate_generation as orchestrator
import iteration_workflow


INDEX = '''# Knowledge library

This library starts empty.

<!-- published-entries:start -->

<!-- published-entries:end -->
'''

PNG_1X1 = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\xcf\xc0\xf0'
    b'\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82'
)


class LearningWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'run-a'
        self.run.mkdir()
        (self.run / 'run.json').write_text(json.dumps({'run_id': 'run-a', 'status': 'READY_FOR_OUTLINE'}), encoding='utf-8')
        self.skill = self.root / 'skill'
        knowledge = self.skill / 'references' / 'knowledge'
        knowledge.mkdir(parents=True)
        (knowledge / 'index.md').write_text(INDEX, encoding='utf-8')
        (knowledge / 'library.json').write_text(json.dumps({'schema_version': 1, 'version': 0}), encoding='utf-8')

    def draft(self, text, name='draft.md'):
        path = self.run / 'learning' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_initialize_and_report_save_are_sidecars_with_history(self):
        run_before = (self.run / 'run.json').read_bytes()
        result = learning.initialize_run(self.run)
        self.assertEqual(result['status'], 'INITIALIZED')
        self.assertTrue((self.run / 'learning/report.md').is_file())
        learning.record_checkpoint(self.run, 'review-final', 'COMPLETED_WITH_ISSUES', 'One visible issue.')
        saved = learning.save_report(self.run, self.draft('# Report\n\nOutcome: completed with issues.\n'), 'completed_with_issues')
        self.assertEqual(saved['status'], 'SAVED')
        self.assertEqual((self.run / 'run.json').read_bytes(), run_before)
        self.assertEqual((self.run / 'learning/report.md').read_text(), '# Report\n\nOutcome: completed with issues.\n')
        self.assertEqual(len(list((self.run / 'learning/history').glob('report-v*.md'))), 1)
        events = [json.loads(line) for line in (self.run / 'learning/events.jsonl').read_text().splitlines()]
        self.assertEqual(events[0]['stage'], 'review-final')
        self.assertEqual(learning.report_status(self.run)['report_status'], 'completed_with_issues')

    def test_partial_learning_directory_is_preserved_on_initialize(self):
        learning_dir = self.run / 'learning'
        learning_dir.mkdir()
        report = learning_dir / 'report.md'
        report.write_text('Manual recovery required.\n', encoding='utf-8')
        event_log = learning_dir / 'events.jsonl'
        event_log.write_text('{"kept": true}\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'preserve it'):
            learning.initialize_run(self.run)
        self.assertEqual(report.read_text(encoding='utf-8'), 'Manual recovery required.\n')
        self.assertEqual(event_log.read_text(encoding='utf-8'), '{"kept": true}\n')
        self.assertFalse((learning_dir / 'context.json').exists())

    def test_orchestrator_records_stage_checkpoints_but_inspect_stays_read_only(self):
        learning.initialize_run(self.run)
        stdout = io.StringIO()
        with patch.object(sys, 'argv', ['orchestrate_generation.py', 'prepare', '--run', str(self.run)]), \
             patch.object(orchestrator.joint, 'prepare', return_value={'status': 'READY_FOR_GUIDE'}), \
             contextlib.redirect_stdout(stdout):
            self.assertEqual(orchestrator.main(), 0)
        event_data = (self.run / 'learning/events.jsonl').read_bytes()
        event = json.loads(event_data.decode('utf-8').splitlines()[0])
        self.assertEqual((event['stage'], event['status']), ('prepare', 'READY_FOR_GUIDE'))
        run = json.loads((self.run / 'run.json').read_text())
        run.update(rules_version=16, workflow='joint-outline-programmatic', status='READY_FOR_GUIDE')
        import case_budget
        case_budget.initialize(self.run,run)
        (self.run/'generation-record.json').write_text(json.dumps({'attempts':[]}),encoding='utf-8')
        (self.run / 'run.json').write_text(json.dumps(run), encoding='utf-8')
        before = (self.run / 'learning/events.jsonl').read_bytes()
        stdout = io.StringIO()
        with patch.object(sys, 'argv', ['orchestrate_generation.py', 'inspect', '--run', str(self.run)]), \
             contextlib.redirect_stdout(stdout):
            self.assertEqual(orchestrator.main(), 0)
        self.assertEqual((self.run / 'learning/events.jsonl').read_bytes(), before)

    def test_orchestrator_records_oserror_checkpoint(self):
        learning.initialize_run(self.run)
        with patch.object(sys, 'argv', ['orchestrate_generation.py', 'prepare', '--run', str(self.run)]), \
             patch.object(orchestrator.joint, 'prepare', side_effect=OSError('disk unavailable')), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(OSError, 'disk unavailable'):
                orchestrator.main()
        events = [json.loads(line) for line in (self.run / 'learning/events.jsonl').read_text().splitlines()]
        self.assertEqual([(row['stage'], row['status']) for row in events], [('prepare', 'FAILED')])

    def test_next_round_initialization_failure_does_not_log_against_parent(self):
        learning.initialize_run(self.run)
        child = self.root / 'run-b'

        def fail_during_child_learning_init(*args, **kwargs):
            child.mkdir()
            (child / 'run.json').write_text(json.dumps({'run_id': 'run-b'}), encoding='utf-8')
            raise OSError('child learning initialization failed')

        assessment = self.root / 'assessment.json'
        assessment.write_text('{}', encoding='utf-8')
        with patch.object(sys, 'argv', ['orchestrate_generation.py', 'next-round', '--run', str(self.run),
                                        '--assessment', str(assessment), '--output-dir', str(child)]), \
             patch.object(iteration_workflow, 'next_round', side_effect=fail_during_child_learning_init), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(OSError, 'child learning initialization failed'):
                orchestrator.main()
        self.assertEqual((self.run / 'learning/events.jsonl').read_text(), '')
        self.assertFalse((child / 'learning/events.jsonl').exists())

    def test_next_round_failure_is_recorded_in_child_run(self):
        learning.initialize_run(self.run)
        child = self.root / 'run-b'

        def create_child_then_fail(*args, **kwargs):
            child.mkdir()
            (child / 'run.json').write_text(json.dumps({'run_id': 'run-b'}), encoding='utf-8')
            learning.initialize_run(child, self.run)
            raise OSError('child preparation failed')

        assessment = self.root / 'assessment.json'
        assessment.write_text('{}', encoding='utf-8')
        with patch.object(sys, 'argv', ['orchestrate_generation.py', 'next-round', '--run', str(self.run),
                                        '--assessment', str(assessment), '--output-dir', str(child)]), \
             patch.object(iteration_workflow, 'next_round', side_effect=create_child_then_fail), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(OSError, 'child preparation failed'):
                orchestrator.main()
        child_events = [json.loads(line) for line in (child / 'learning/events.jsonl').read_text().splitlines()]
        self.assertEqual([(row['stage'], row['status']) for row in child_events], [('next-round', 'FAILED')])
        self.assertEqual((self.run / 'learning/events.jsonl').read_text(), '')

    def test_manual_report_edit_is_preserved_until_explicit_merge(self):
        learning.initialize_run(self.run)
        first = self.draft('# Report\n\nInitial observation.\n')
        learning.save_report(self.run, first, 'completed')
        report = self.run / 'learning/report.md'
        report.write_text(report.read_text() + '\n## My edit\n\nKeep this note.\n', encoding='utf-8')
        edited = report.read_bytes()
        conflict = learning.save_report(self.run, self.draft('# Report\n\nNew facts.\n', 'new-draft.md'), 'completed')
        self.assertEqual(conflict['status'], 'CONFLICT')
        self.assertEqual(report.read_bytes(), edited)
        self.assertTrue(Path(conflict['pending_report']).is_file())
        merged = self.draft('# Report\n\nInitial observation.\n\n## My edit\n\nKeep this note.\n\n## New run facts\n\nNew facts.\n', 'merged.md')
        saved = learning.save_report(self.run, merged, 'completed', resolve_conflict=True)
        self.assertEqual(saved['status'], 'SAVED')
        self.assertIn('Keep this note.', report.read_text())
        self.assertIn('New facts.', report.read_text())

    def test_report_save_recovers_if_report_write_precedes_context_write_interruption(self):
        learning.initialize_run(self.run)
        draft = self.draft('# Report\n\nSaved facts.\n')
        real_write = learning._atomic_write

        def fail_context_write(path, data):
            if Path(path).name == 'context.json':
                raise OSError('simulated interruption')
            return real_write(path, data)

        with patch.object(learning, '_atomic_write', side_effect=fail_context_write):
            with self.assertRaisesRegex(OSError, 'simulated interruption'):
                learning.save_report(self.run, draft, 'completed')
        self.assertEqual((self.run / 'learning/report.md').read_bytes(), draft.read_bytes())
        recovered = learning.save_report(self.run, draft, 'completed')
        self.assertTrue(recovered['recovered'])
        self.assertEqual(learning.report_status(self.run)['report_status'], 'completed')
        history = list((self.run / 'learning/history').glob('report-v*.md'))
        self.assertEqual(len(history), 1)
        self.assertNotEqual(history[0].read_bytes(), draft.read_bytes())

    def test_child_report_inherits_parent_copy_without_changing_parent(self):
        learning.initialize_run(self.run)
        parent_report = self.draft('# Case report\n\nParent observation.\n')
        learning.save_report(self.run, parent_report, 'completed')
        parent_run_before = (self.run / 'run.json').read_bytes()
        parent_report_before = (self.run / 'learning/report.md').read_bytes()
        child = self.root / 'run-b'
        child.mkdir()
        (child / 'run.json').write_text(json.dumps({'run_id': 'run-b'}), encoding='utf-8')
        learning.initialize_run(child, self.run)
        child_report = (child / 'learning/report.md').read_text()
        self.assertIn('Parent observation.', child_report)
        self.assertIn('Continued run: run-b', child_report)
        context = json.loads((child / 'learning/context.json').read_text())
        self.assertEqual(context['case_id'], 'run-a')
        self.assertEqual(context['parent_report_sha256'], learning._sha(parent_report_before))
        self.assertEqual((self.run / 'run.json').read_bytes(), parent_run_before)
        self.assertEqual((self.run / 'learning/report.md').read_bytes(), parent_report_before)

    def test_report_save_does_not_publish_and_selected_promotion_is_portable_and_idempotent(self):
        learning.initialize_run(self.run)
        image = self.run / 'versions' / 'after.png'
        image.parent.mkdir()
        image.write_bytes(PNG_1X1)
        candidate = '''<!-- candidate:KC-run-a-01 status=selected -->
### Candidate KC-run-a-01 — Preserve the printed mark

**Stage:** geometry and review.
**Quick:** 2 | 印刷 | 定位关键标记，次要纹样不拆。
**Problem:** A broad cut lost a defining printed mark.
**Applies when:** The source contains a small identity mark inside a larger plane.
**Advice:** Split the plane around that mark when the source resolution supports the cut.
**Exceptions:** Do not split when the mark is incidental or below delivery size.
**Evidence:** [After](../versions/after.png)
**Source:** run-a, user-selected report candidate.
**Conflict check:** none
<!-- /candidate -->
'''
        draft = self.draft('# Report\n\n' + candidate)
        index_path = self.skill / 'references/knowledge/index.md'
        library_path = self.skill / 'references/knowledge/library.json'
        package_before = (index_path.read_bytes(), library_path.read_bytes())
        learning.save_report(self.run, draft, 'completed')
        self.assertEqual(package_before, (index_path.read_bytes(), library_path.read_bytes()))
        with self.assertRaisesRegex(ValueError, 'explicit current-user request'):
            learning.promote(self.run, ['KC-run-a-01'], False, self.skill)
        promoted = learning.promote(self.run, ['KC-run-a-01'], True, self.skill)
        self.assertEqual(promoted['results'][0]['status'], 'PUBLISHED')
        entry = self.skill / 'references/knowledge/entries/KC-run-a-01.md'
        content = entry.read_text()
        self.assertIn('source_run_id: run-a', content)
        self.assertNotIn('../versions/after.png', content)
        evidence_link = content.split('**Evidence:** ', 1)[1].splitlines()[0].split('](', 1)[1].split(')', 1)[0]
        self.assertTrue((entry.parent / evidence_link).resolve().is_file())
        store = entry.parent.parent / 'evidence' / 'sha256'
        evidence_path = store / f'{learning._sha(PNG_1X1)}.png'
        self.assertEqual((entry.parent / evidence_link).resolve(), evidence_path.resolve())
        self.assertEqual(evidence_path.read_bytes(), PNG_1X1)
        self.assertIn('[KC-run-a-01]', index_path.read_text())
        quick = index_path.with_name('quick-reference.md')
        self.assertIn('## 2. 分区提取与锁片\n- [印刷](entries/KC-run-a-01.md) 定位关键标记，次要纹样不拆。', quick.read_text())
        snapshot = self.root / 'installed-snapshot'
        shutil.copytree(self.skill / 'references', snapshot / 'references')
        snapshot_index = (snapshot / 'references/knowledge/index.md').read_text()
        self.assertIn('[KC-run-a-01](entries/KC-run-a-01.md)', snapshot_index)
        snapshot_entry = snapshot / 'references/knowledge/entries/KC-run-a-01.md'
        snapshot_evidence_link = snapshot_entry.read_text().split('**Evidence:** ', 1)[1].splitlines()[0].split('](', 1)[1].split(')', 1)[0]
        self.assertTrue((snapshot_entry.parent / snapshot_evidence_link).resolve().is_file())
        self.assertEqual(learning.promote(self.run, ['KC-run-a-01'], True, self.skill)['results'][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual(quick.read_text().count('KC-run-a-01'), 1)
        quick.write_text(quick.read_text().replace('次要纹样不拆', 'old advice'))
        self.assertEqual(learning.promote(self.run, ['KC-run-a-01'], True, self.skill)['results'][0]['status'], 'RECONCILED')
        self.assertIn('次要纹样不拆', quick.read_text())

        renamed_image = image.with_name('same-mark.PNG')
        renamed_image.write_bytes(PNG_1X1)
        revised = candidate.replace('defining printed mark', 'visible printed mark')
        revised = revised.replace('[After](../versions/after.png)', '![Mark](../versions/same-mark.PNG#detail)')
        second = candidate.replace('KC-run-a-01', 'KC-run-a-02')
        learning.save_report(self.run, self.draft(revised + '\n' + second), 'completed')
        learning.promote(self.run, ['KC-run-a-01', 'KC-run-a-02'], True, self.skill)
        self.assertEqual(list(store.iterdir()), [evidence_path])
        self.assertIn(f'![Mark]({evidence_link}#detail)', entry.read_text())
        self.assertIn(evidence_link, entry.with_name('KC-run-a-02.md').read_text())
        archived, = (entry.parent.parent / 'history').glob('KC-run-a-01-*.md')
        self.assertIn(evidence_link, archived.read_text())
        self.assertEqual((archived.parent / evidence_link).resolve().read_bytes(), PNG_1X1)

    def test_promotion_retry_reconciles_entry_index_and_registry_after_interruption(self):
        learning.initialize_run(self.run)
        image = self.run / 'versions' / 'after.png'
        image.parent.mkdir()
        image.write_bytes(PNG_1X1)
        candidate = '''<!-- candidate:KC-run-a-recover status=selected -->
### Candidate KC-run-a-recover — Recover publication
**Stage:** review.
**Quick:** 5 | 复查 | 发布中断可重试，未核准不发布。
**Problem:** A partial package write.
**Applies when:** Publication stopped after writing its entry.
**Advice:** Retry publication to reconcile the index and registry.
**Exceptions:** Do not infer approval from an unselected candidate.
**Evidence:** [After](../versions/after.png)
**Source:** run-a.
**Conflict check:** none
<!-- /candidate -->
'''
        learning.save_report(self.run, self.draft('# Report\n\n' + candidate), 'completed')
        real_write = learning._atomic_write

        def fail_registry_write(path, data):
            if Path(path).name == 'library.json':
                raise OSError('simulated interruption')
            return real_write(path, data)

        with patch.object(learning, '_atomic_write', side_effect=fail_registry_write):
            with self.assertRaisesRegex(OSError, 'simulated interruption'):
                learning.promote(self.run, ['KC-run-a-recover'], True, self.skill)
        knowledge = self.skill / 'references' / 'knowledge'
        entry = knowledge / 'entries' / 'KC-run-a-recover.md'
        self.assertTrue(entry.is_file())
        self.assertIn('[KC-run-a-recover]', (knowledge / 'index.md').read_text())
        retry = learning.promote(self.run, ['KC-run-a-recover'], True, self.skill)
        self.assertEqual(retry['results'][0]['status'], 'RECONCILED')
        library = json.loads((knowledge / 'library.json').read_text())
        entry_hash = next(line.split(':', 1)[1].strip() for line in entry.read_text().splitlines()
                          if line.startswith('candidate_sha256:'))
        self.assertEqual(library['entries']['KC-run-a-recover'], entry_hash)
        publications = [json.loads(line) for line in (knowledge / 'publications.jsonl').read_text().splitlines()]
        self.assertEqual([row['candidate_id'] for row in publications], ['KC-run-a-recover'])

    def test_knowledge_usage_is_append_only_and_candidate_must_be_selected(self):
        learning.initialize_run(self.run)
        learning.record_knowledge_usage(self.run, 'KC-example', 'read')
        learning.record_knowledge_usage(self.run, 'KC-example', 'applied', 'Improved detail separation.')
        rows = [json.loads(line) for line in (self.run / 'learning/knowledge-usage.jsonl').read_text().splitlines()]
        self.assertEqual([row['action'] for row in rows], ['read', 'applied'])
        draft = self.draft('''<!-- candidate:KC-run-a-02 status=candidate -->
### Candidate KC-run-a-02 — Candidate
**Stage:** review.
**Problem:** A problem.
**Applies when:** A condition.
**Advice:** An action.
**Exceptions:** An exception.
**Evidence:** none.
**Source:** run-a.
**Conflict check:** none
<!-- /candidate -->
''')
        learning.save_report(self.run, draft, 'completed')
        with self.assertRaisesRegex(ValueError, 'not explicitly selected'):
            learning.promote(self.run, ['KC-run-a-02'], True, self.skill)
        self.assertEqual((self.skill / 'references/knowledge/index.md').read_text(), INDEX)

    def test_promotion_rejects_evidence_outside_the_case_folder(self):
        learning.initialize_run(self.run)
        outside = self.root / 'private.png'
        outside.write_bytes(PNG_1X1)
        draft = self.draft('''<!-- candidate:KC-run-a-03 status=selected -->
### Candidate KC-run-a-03 — Unsafe evidence
**Stage:** review.
**Problem:** A problem.
**Applies when:** A condition.
**Advice:** An action.
**Exceptions:** An exception.
**Evidence:** [Outside](../../private.png)
**Source:** run-a.
**Conflict check:** none
<!-- /candidate -->
''')
        learning.save_report(self.run, draft, 'completed')
        with self.assertRaisesRegex(ValueError, 'escapes the run folder'):
            learning.promote(self.run, ['KC-run-a-03'], True, self.skill)
        self.assertEqual((self.skill / 'references/knowledge/index.md').read_text(), INDEX)

    def test_promotion_requires_a_valid_local_evidence_link(self):
        learning.initialize_run(self.run)
        image = self.run / 'versions' / 'after.png'
        image.parent.mkdir()
        image.write_bytes(PNG_1X1)
        draft = self.draft('''<!-- candidate:KC-run-a-04 status=selected -->
### Candidate KC-run-a-04 — Missing evidence
**Stage:** review.
**Problem:** A problem.
**Applies when:** A condition.
**Advice:** An action shown in [the result](../versions/after.png).
**Exceptions:** An exception.
**Evidence:** none.
**Source:** run-a.
**Conflict check:** none
<!-- /candidate -->
''')
        learning.save_report(self.run, draft, 'completed')
        with self.assertRaisesRegex(ValueError, 'valid local evidence link'):
            learning.promote(self.run, ['KC-run-a-04'], True, self.skill)
        self.assertEqual((self.skill / 'references/knowledge/index.md').read_text(), INDEX)


if __name__ == '__main__':
    unittest.main()
