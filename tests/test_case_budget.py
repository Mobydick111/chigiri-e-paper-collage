"""Task identities, real call accounting, concurrent reservations and recovery."""
import contextlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from unittest.mock import patch

from current_fixture import CurrentRunFixture
import case_budget as budget
import joint_workflow as j
from best_available import select_best
import reference_guides as g


class CaseBudgetTests(CurrentRunFixture, unittest.TestCase):
    def test_started_call_timing_survives_recording_and_unknown_start_stays_unknown(self):
        from workflow_metrics import summarize
        import workflow_timing as timing
        request=j.prepare(self.root)
        with patch('case_budget.now_iso',side_effect=['2026-11-17T08:00:00+00:00','2026-11-17T08:00:01+00:00']), \
             patch('workflow_timing.stamp',side_effect=['2026-11-17T08:00:01+00:00','2026-11-17T08:00:03+00:00']):
            call=budget.start_call(Path(request['prompt']).parent/'request.json',time_external_tool=True)
            timing.stop_external(self.root,call['call_id'])
        with patch('case_budget.now_iso',return_value='2026-11-17T08:00:05+00:00'):
            j.record(self.root,self.artwork(),1)
        report=summarize(self.root)
        self.assertEqual(report['seconds']['model_wait'],2.)
        self.assertEqual(report['accounted_model_call_wall_seconds'],4.)
        self.assertEqual(report['measured_model_calls'],1)
        with patch('case_budget.now_iso',return_value='2026-11-17T08:00:10+00:00'):
            budget.reconcile(self.root,j.read(self.root/'run.json'),request,'SUCCESS')
        self.assertEqual(summarize(self.root)['seconds']['model_wait'],2.)
        root,run=j.load(self.root)
        row=budget.context(run)
        event=budget._reserve(row,'guide_calls')
        budget._settle(row,event['id'],'FAILED')
        events=j.read(row['path'])['events']
        self.assertNotIn('elapsed_seconds',events[-1])

    def test_exhausted_guides_block_an_already_frozen_art_call(self):
        request=j.prepare(self.root)
        root,run=j.load(self.root)
        row=budget.context(run)
        for _ in range(budget.DEFAULTS['guide_calls']):
            event=budget._reserve(row,'guide_calls')
            budget._settle(row,event['id'],'FAILED')
        with self.assertRaises(budget.BudgetLimitReached) as error:
            budget.start_call(Path(request['prompt']).parent/'request.json')
        self.assertEqual(error.exception.field,'guide_calls')
        self.assertEqual(budget.snapshot(run)['artwork_calls']['used'],0)
        with self.assertRaises(budget.BudgetLimitReached):
            j.prepare(root)

    def cap(self, field, limit):
        path = j.read(self.root/'run.json')['case_budget_record']['path']
        record = j.read(path); record['limits'][field] = limit; j.write(path, record)

    def choose(self, field, selected, name='selection.json'):
        return self.put(name, dict(field=field, selected=j.asset(selected), inspected=True,
            inspected_scales=['thumbnail','normal','detail'],
            selection_reason='Compared the existing actual artifacts and selected the complete usable result.',
            actions=['Repair the located boundary issue during geometry review.']))

    def test_reinit_and_move_keep_task_budget_but_same_material_is_independent(self):
        self.cap('artwork_calls',3)
        request=j.prepare(self.root)
        budget.start_call(Path(request['prompt']).parent/'request.json')
        continued=j.init(self.manifest,self.base/'elsewhere/continued',backend='chatgpt-imagegen',continue_case=self.root)
        independent=j.init(self.manifest,self.base/'independent',backend='chatgpt-imagegen')
        self.assertEqual(continued['case_id'],j.read(self.root/'run.json')['case_id'])
        self.assertEqual(budget.snapshot(continued)['artwork_calls'],dict(used=1,limit=3))
        self.assertNotEqual(independent['case_id'],continued['case_id'])
        self.assertEqual(budget.snapshot(independent)['artwork_calls'],dict(used=0,limit=4))

    def test_unrecorded_call_counts_and_duplicate_completion_does_not_charge_again(self):
        request=j.prepare(self.root);path=Path(request['prompt']).parent/'request.json'
        call=budget.start_call(path)
        run=j.read(self.root/'run.json')
        self.assertEqual(budget.snapshot(run)['artwork_calls']['used'],1)
        budget.finish_call(path,call['call_id'],'SUCCESS')
        j.record(self.root,self.artwork(),1)
        self.assertEqual(budget.snapshot(j.read(self.root/'run.json'))['artwork_calls']['used'],1)
        with self.assertRaisesRegex(ValueError,'already has a model call'):budget.start_call(path)

    def test_concurrent_call_reservations_cannot_exceed_budget_and_recording_remains_allowed(self):
        request=j.prepare(self.root)
        paths=[Path(request['prompt']).parent/'request.json']
        for i in range(4):
            other=self.base/f'parallel-{i}'
            j.init(self.manifest,other,self.user_subject,backend='chatgpt-imagegen',continue_case=self.root)
            j.write(other/'subject-brief.json',self.brief)
            other_request=j.prepare(other)
            paths.append(Path(other_request['prompt']).parent/'request.json')
        def start(path):
            try:return budget.start_call(path)
            except ValueError as error:return str(error)
        with ThreadPoolExecutor(max_workers=5) as executor:
            results=list(executor.map(start,paths))
        self.assertEqual(sum(isinstance(r,dict) for r in results),4)
        self.assertEqual(sum('budget exhausted' in r for r in results if isinstance(r,str)),1)
        with self.assertRaisesRegex(ValueError,'budget exhausted'):j.prepare(self.root)
        j.record(self.root,self.artwork(),1)
        self.assertEqual(j.read(self.root/'run.json')['status'],'AWAITING_REFERENCE_REVIEW')
        used=budget.snapshot(j.read(self.root/'run.json'))['artwork_calls']['used']
        self.assertEqual(used,4 if isinstance(results[0],dict) else 5)

    def test_root_and_frozen_paths_identify_the_same_call(self):
        request=j.prepare(self.root)
        root_request=self.root/'generation-request.json'
        budget.start_call(root_request)
        with self.assertRaisesRegex(ValueError,'already has a model call'):
            budget.start_call(Path(request['prompt']).parent/'request.json')
        j.record(self.root,self.artwork(),1)
        self.assertEqual(budget.snapshot(j.read(self.root/'run.json'))['artwork_calls']['used'],1)

    def test_exhaustion_selects_existing_reference_without_new_call_or_permission(self):
        from best_available import select_best
        self.prepare_and_record()
        image_hash = j.sha256(self.root / 'reference-attempt-1.png')
        review_path = self.put('best-review.json', dict(
            decision='REVISE', observation='The shoulder crosses the original silhouette.',
            blind_reading=self.reading(image_hash), image_sha256=image_hash, retry_from='original'))
        j.review_reference(self.root, review_path)
        failure=self.put('failed-call.json',dict(model_call_started=True,error='fixture failed'))
        for number in (2,3,4):
            # These calls are independent transport attempts in the same case.
            sibling=self.base/f'failed-{number}'
            j.init(self.manifest,sibling,self.user_subject,backend='chatgpt-imagegen',continue_case=self.root)
            j.write(sibling/'subject-brief.json',self.brief)
            j.prepare(sibling);j.record_failure(sibling,failure,1)
        with self.assertRaises(budget.BudgetLimitReached):j.prepare(self.root)
        selection=self.put('best-selection.json',dict(field='artwork_calls',
            selected=j.asset(self.root/'reference-attempt-1.png'),inspected=True,
            inspected_scales=['thumbnail','normal','detail'],
            selection_reason='The reviewed artwork remains structurally complete; later calls returned no image.',
            actions=['Replace the unsupported surface with native real-source cuts.']))
        before=Path(review_path).read_bytes()
        result=select_best(self.root,selection)
        self.assertEqual(result['status'],'READY_FOR_GUIDE')
        self.assertEqual(result['reference_qualification'],'BUDGET_SELECTED_WITH_ISSUES')
        self.assertFalse(result['user_input_required'])
        self.assertTrue(result['remaining_issues'])
        self.assertEqual(Path(review_path).read_bytes(),before)
        self.assertEqual(budget.snapshot(j.read(self.root/'run.json'))['artwork_calls']['used'],4)
        import reference_guides
        request=reference_guides.prepare(*j.load(self.root))
        self.assertEqual(request['stage'],'guide')

    def test_missing_shared_record_is_never_silently_reset(self):
        run=j.read(self.root/'run.json')
        Path(run['case_budget_record']['path']).unlink()
        with self.assertRaisesRegex(ValueError,'restore.*never reset'):j.prepare(self.root)


    def test_earlier_guide_can_be_selected_extracted_and_reviewed_without_erasing_failure(self):
        self.approve_artwork()
        for attempt in (1,2):
            request=g.prepare(*j.load(self.root))
            g.record(*j.load(self.root),self.guide_edit(request,f'guide-{attempt}.png'),attempt)
            assessment=self.put(f'guide-review-{attempt}.json',self.guide_review(attempt,failed=('physical_boundaries',)))
            g.review(*j.load(self.root),assessment)
        before=(self.root/'guide-record.json').read_bytes()
        selected=self.root/'guide-attempt-1.png'
        result=select_best(self.root,self.choose('guide_calls',selected))
        self.assertIn('横跨这段边', ''.join(result['quick_reference']))
        self.assertEqual(result['status'],'READY_FOR_OUTLINE')
        self.assertEqual((self.root/'guide-record.json').read_bytes(),before)
        self.assertEqual(g.reviewed_attempt(*j.load(self.root))['attempt'],1)
        self.assertEqual(j.read(self.root/'guide-request.json')['attempt'],1)
        j.extract(self.root,self.base/'selected-guide-extraction',self.subject_mask())
        review=self.guide_review(1)
        review['extraction']=j.read(self.root/'run.json')['current_extraction']
        result=g.review(*j.load(self.root),self.put('repaired-guide-review.json',review))
        self.assertEqual(result['status'],'READY_FOR_OUTLINE')
        ledger=j.read(self.root/'guide-record.json')['attempts']
        self.assertEqual(ledger[0]['status'],'PASS')
        self.assertEqual(ledger[0]['review_history'][0]['status'],'REVISE')
        self.assertEqual(ledger[1]['status'],'REVISE')


    def test_selection_rejects_unreached_quota_unrecorded_image_and_changed_image(self):
        self.approve_artwork()
        selection=self.choose('artwork_calls',self.root/'reference-attempt-1.png')
        with self.assertRaisesRegex(ValueError,'reached workflow quota'):select_best(self.root,selection)
        self.cap('artwork_calls',1)
        unrelated=self.artwork('unrecorded.png')
        with self.assertRaisesRegex(ValueError,'recorded and reviewed'):
            select_best(self.root,self.choose('artwork_calls',unrelated))
        selection=self.choose('artwork_calls',self.root/'reference-attempt-1.png')
        with (self.root/'reference-attempt-1.png').open('ab') as stream:stream.write(b'changed')
        with self.assertRaisesRegex(ValueError,'changed'):select_best(self.root,selection)

    def test_cli_quota_is_a_selection_checkpoint_without_user_input(self):
        from orchestrate_generation import main
        self.approve_artwork(); self.cap('artwork_calls',1)
        output=io.StringIO()
        with patch('sys.argv',['orchestrate_generation.py','prepare','--run',str(self.root)]), contextlib.redirect_stdout(output):
            code=main()
        result=json.loads(output.getvalue())
        self.assertEqual(code,0)
        self.assertEqual(result['status'],'SELECT_BEST_AVAILABLE')
        self.assertFalse(result['user_input_required'])


if __name__=='__main__':unittest.main()
