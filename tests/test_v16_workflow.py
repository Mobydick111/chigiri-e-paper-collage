"""New contract integration, with local labelled fixtures and no model calls."""
import contextlib
import copy
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import joint_workflow as j
from guide_spec import make_guide_spec
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image
from current_fixture import TwoSheetRunFixture, FINAL_CHECKS


class V16WorkflowTests(TwoSheetRunFixture, unittest.TestCase):
    """Explicit Agent material choice, assembly and final review on a real run."""

    def setUp(self):
        super().setUp()
        self.p = self.root
        self.piece_plan, self.roles = self.ready_for_materials()

    def image(self, name, arr):
        path = self.base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(path)
        return path

    def asset(self, path):
        return j.asset(path)

    def search(self, name='search'):
        with contextlib.redirect_stdout(io.StringIO()):
            return j.search(self.p, self.piece_plan, self.base / name, self.roles)

    def decisions(self, search, choose_last=False):
        report = j.read(search['report'])
        rows = {}
        for key, source in report['proposals'].items():
            candidates = j.read(source['path'])['candidates']
            candidate = candidates[-1 if choose_last else 0]
            rows[key] = {'candidate_id': candidate['id'],
                         'evidence': f'Fixture plane {key}: inspected native pattern and final-scale value.'}
        return self.put('decisions.json', {
            'report_sha256': j.sha256(search['report']), 'reviewer': 'local fixture',
            'native_size_inspected': True, 'decision': 'SELECT', 'pieces': rows})

    def test_limited_grade_visible_in_search_plan_and_exact_selection(self):
        from material_selection import plan_materials
        from orchestrate_generation import _summary
        roles=j.read(self.roles)
        roles['pieces']['1']['grading_target']=dict(mode='palette_median',lab=[206,128,128],
                                                   reason='Bright upper plane')
        self.put('roles.json',roles)
        result=self.search()
        summary=_summary('search-materials',result,self.p)
        self.assertEqual(summary['limited_piece_ids'],['1'])
        self.assertEqual(summary['limited_piece_ids_count'],1)
        self.assertIn('grade_fit',summary['next_step'])
        report=j.read(result['report'])
        preview=j.read(report['selection_preview']['path'])
        self.assertEqual(preview['limited_piece_ids'],['1'])
        fit=preview['pieces']['1']['grade_fit']
        self.assertLess(fit['applied_strength'],fit['requested_strength'])
        self.assertLess(fit['lightness_error'],-10)
        for name,kwargs in [('cached',{}),('replanned',dict(seconds=.2))]:
            planned=plan_materials(self.p,result['report'],self.base/name,**kwargs)
            self.assertEqual(planned['limited_piece_ids'],['1'])
            record=j.read(planned['report'])
            key=record['candidate_ids']['1']
            candidates=j.read(report['proposals']['1']['path'])['candidates']
            self.assertEqual(record['grade_fit']['1'],next(c['grade_fit'] for c in candidates if c['id']==key))
        chosen=j.choose_materials(self.p,result['report'],self.decisions(result),self.base/'chosen')
        self.assertEqual(chosen['status'],'READY_FOR_ASSEMBLY')
        self.assertTrue(j.read(chosen['report'])['allocation']['selected']['1']['grade_fit']['limited'])

    def test_search_does_not_freeze_and_agent_can_choose_lower_rank(self):
        result = self.search()
        self.assertEqual(result['status'], 'AWAITING_MATERIAL_SELECTION')
        self.assertFalse((self.base / 'search/material-candidates.json').exists())
        self.assertTrue(all('frozen_material' not in p for p in j.read(result['piece_plan'])['pieces']))
        decisions = self.decisions(result, choose_last=True)
        chosen = j.choose_materials(self.p, result['report'], decisions, self.base / 'chosen')
        self.assertEqual(chosen['status'], 'READY_FOR_ASSEMBLY')
        selected = j.read(chosen['report'])['allocation']['selected']
        self.assertEqual({k: c['id'] for k, c in selected.items()},
                         {k: c['candidate_id'] for k, c in j.read(decisions)['pieces'].items()})

    def test_whole_subject_planner_proposes_without_freezing_or_approving(self):
        from material_selection import plan_materials
        result = self.search()
        before = (self.p / 'run.json').read_bytes()
        proposed = plan_materials(self.p, result['report'], self.base / 'planned', seconds=.2)
        record = j.read(proposed['report'])
        self.assertEqual(record['status'], 'NEEDS_VISUAL_REVIEW')
        self.assertEqual(set(record['candidate_ids']), {'1', '2'})
        self.assertFalse((self.base / 'planned/allocated-piece-plan.json').exists())
        self.assertEqual(before, (self.p / 'run.json').read_bytes())
        decision = j.read(self.decisions(result))
        for key, cid in record['candidate_ids'].items():
            decision['pieces'][key]['candidate_id'] = cid
        decisions = self.put('planned-decision.json', decision)
        chosen = j.choose_materials(self.p, result['report'], decisions, self.base / 'planned-chosen')
        self.assertEqual(chosen['status'], 'READY_FOR_ASSEMBLY')

    def test_whole_subject_planner_rejects_changed_evidence(self):
        from material_selection import plan_materials
        result = self.search()
        report = j.read(result['report'])
        path = Path(report['proposals']['1']['path'])
        path.write_text(path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            plan_materials(self.p, result['report'], self.base / 'planned')

    def test_search_quota_reuses_existing_candidates_and_still_requires_agent_selection(self):
        from best_available import select_best
        from case_budget import BudgetLimitReached
        from material_selection import plan_materials
        result=self.search()
        context=j.read(self.p/'run.json')['case_budget_record']['path']
        record=j.read(context);record['limits']['material_searches']=1;j.write(context,record)
        cached=self.search('cached-over-quota')
        self.assertEqual(cached['searched_piece_count'],0)
        roles=j.read(self.roles);roles['search_config']['rotations']=[0.,90.]
        self.put('roles.json',roles)
        with self.assertRaises(BudgetLimitReached):self.search('over-quota')
        assessment=self.put('search-selection.json',dict(field='material_searches',
            selected=j.asset(result['report']),inspected=True,
            selection_reason='Actual complete candidate pool supports both assigned papers.'))
        chosen=select_best(self.p,assessment)
        self.assertEqual(chosen['status'],'AWAITING_MATERIAL_SELECTION')
        self.assertFalse((self.base/'search/material-candidates.json').exists())
        planned=plan_materials(self.p,result['report'],self.base/'quota-plan',seconds=.2)
        self.assertEqual(planned['status'],'NEEDS_VISUAL_REVIEW')
        selected=j.choose_materials(self.p,result['report'],self.decisions(result),self.base/'quota-chosen')
        self.assertEqual(selected['status'],'READY_FOR_ASSEMBLY')

    def test_assigned_material_is_a_hard_binding_without_required_flag(self):
        roles = j.read(self.roles)
        roles['pieces'] = {}
        roles['search_config']['candidate_limit'] = 2
        self.put('roles.json', roles)
        result = self.search()
        for key,source in j.read(result['report'])['proposals'].items():
            choices = j.read(source['path'])['candidates']
            self.assertEqual({c['source_crop_id'] for c in choices}, {key})

    def test_role_cannot_replace_or_broaden_assigned_source(self):
        for limit in (['2'], ['1','2'], []):
            with self.subTest(limit=limit):
                roles=j.read(self.roles);roles['pieces']['1']['source_crop_ids']=limit
                self.put('roles.json',roles)
                with self.assertRaisesRegex(ValueError,'cannot broaden'):
                    self.search('forbidden-'+str(len(limit)))

    def test_all_legal_candidates_can_be_rejected_without_frozen_output(self):
        result = self.search()
        decisions = self.put('reject.json', {'report_sha256': j.sha256(result['report']),
            'reviewer': 'local fixture', 'decision': 'REVISE',
            'issues': ['Back plane motif does not fit the intended role.'],
            'actions': ['Try another allowed crop or split the long back.']})
        rejected = j.choose_materials(self.p, result['report'], decisions, self.base / 'rejected')
        self.assertEqual(rejected['status'], 'NEEDS_MATERIAL_REVISION')
        self.assertFalse((self.base / 'rejected/allocated-piece-plan.json').exists())

    def test_all_locked_search_keeps_exact_stock_and_saves_proposals(self):
        first = self.search()
        selected = j.choose_materials(self.p, first['report'], self.decisions(first), self.base / 'chosen')
        roles = j.read(self.roles)
        roles['locked_piece_ids'] = ['1', '2']
        locked = self.put('locked.json', roles)
        with contextlib.redirect_stdout(io.StringIO()):
            again = j.search(self.p, selected['piece_plan'], self.base / 'all-locked', locked)
        self.assertEqual(again['status'], 'AWAITING_MATERIAL_SELECTION')
        before = j.read(selected['report'])['allocation']['selected']
        for key, source in j.read(again['report'])['proposals'].items():
            candidate = j.read(source['path'])['candidates'][0]
            self.assertEqual(candidate['source_from_canvas_affine'], before[key]['source_from_canvas_affine'])
            self.assertEqual(candidate['evidence']['raw']['sha256'], before[key]['evidence']['raw']['sha256'])

    def test_proposal_tampering_invalidates_decision(self):
        result = self.search()
        decisions = self.decisions(result)
        report = j.read(result['report'])
        path = Path(report['proposals']['1']['path'])
        path.write_text(path.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'changed|stale'):
            j.choose_materials(self.p, result['report'], decisions, self.base / 'bad')

    def test_final_rejection_preserves_previous_delivery(self):
        result = self.search()
        selected = j.choose_materials(self.p, result['report'], self.decisions(result), self.base / 'chosen')
        with contextlib.redirect_stderr(io.StringIO()):
            rendered = j.assemble(self.p, selected['piece_plan'])
        out = Path(rendered['version'])
        review = {'version': str(out), 'image_sha256': j.sha256(out / 'final-collage.png'),
            'layers_sha256': j.sha256(out / 'layers.json'), 'decision': 'ACCEPT',
            'select_as_best': True, 'selection_reason': 'Only locally verified fixture version.',
            'checks': {k: {'status': 'pass', 'observation': 'Located fixture check: two joined planes.'}
                       for k in FINAL_CHECKS},
            'comparison': {'reference_sha256': j.sha256(self.p / 'reference-approved.png'),
                'inspected_scales': ['thumbnail','delivery','detail'],
                'observation': 'Fixture colour masses and join compared at matched scale.'}}
        review['blind_reading'] = self.reading(review['image_sha256'])
        rp = self.put('final.json', review)
        self.assertEqual(j.finish(self.p, rp)['status'], 'PASS')
        delivery = (self.p / 'delivery-manifest.json').read_bytes()
        # Re-reviewing the retained best as rejected must not mutate its approval.
        review.update(decision='REVISE', remaining_issues=['The upper motif is visually unsuitable.'],
                      actions=['Choose another candidate and rerender.'])
        review['blind_reading'] = self.reading(review['image_sha256'])
        self.put('final.json', review)
        with self.assertRaisesRegex(ValueError, 'best|accepted'):
            j.finish(self.p, rp)
        self.assertEqual(delivery, (self.p / 'delivery-manifest.json').read_bytes())
        with contextlib.redirect_stderr(io.StringIO()):
            second = j.assemble(self.p, selected['piece_plan'])
        newer = Path(second['version'])
        review.update(version=str(newer), image_sha256=j.sha256(newer/'final-collage.png'),
                      layers_sha256=j.sha256(newer/'layers.json'))
        review['comparison']['previous_best_image_sha256'] = j.sha256(out/'final-collage.png')
        review['blind_reading'] = self.reading(review['image_sha256'])
        self.put('final.json', review)
        self.assertEqual(j.finish(self.p, rp)['status'], 'NEEDS_FINE_REVISION')
        self.assertEqual(j.read(self.p/'run.json')['best_valid_version'], str(out))
        self.assertEqual(delivery, (self.p/'delivery-manifest.json').read_bytes())
        self.assertEqual(j.read(out/'status.json')['status'], 'PASS')
        accepted_review = (out/'final-review.json').read_bytes()
        review.update(version=str(out), image_sha256=j.sha256(out/'final-collage.png'),
                      layers_sha256=j.sha256(out/'layers.json'), decision='ACCEPT',
                      remaining_issues=[], selection_reason='Retain the earlier accepted fixture after comparison.')
        review.pop('actions', None)
        review['blind_reading'] = self.reading(review['image_sha256'])
        self.put('final.json', review)
        self.assertEqual(j.finish(self.p, rp)['status'], 'PASS')
        self.assertEqual(accepted_review, (out/'final-review.json').read_bytes())


class PreflightTests(TwoSheetRunFixture, unittest.TestCase):
    """A fresh run: preflight must fail before any request is frozen."""

    def test_failed_prepare_preflight_does_not_reserve_attempt(self):
        self.p=self.root
        brief=j.read(self.root/'subject-brief.json')
        broken=dict(brief, reference_image={'source_id': 'unknown'})
        self.put('run/subject-brief.json',broken)
        with self.assertRaisesRegex(ValueError,'original in the manifest'):
            j.prepare(self.p)
        self.assertFalse((self.p/'generation-inputs/attempt-1').exists())
        self.put('run/subject-brief.json',brief)
        request=j.prepare(self.p)
        self.assertEqual(request['attempt'],1)
        self.assertEqual(j.read(self.p/'generation-record.json')['attempts'],[])


if __name__ == '__main__':
    unittest.main()
