"""Regression coverage for telemetry isolation and repair routing on real runs."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
import joint_workflow as joint
import material_candidates as candidates
import stock_packing
from current_fixture import reviewed_choice, TwoSheetRunFixture
from orchestrate_generation import _summary


class WorkflowRepairTests(TwoSheetRunFixture, unittest.TestCase):
    recording = 'full'

    def setUp(self):
        super().setUp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan, self.roles = self.ready_for_materials()

    def search(self, name, plan=None, roles=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return joint.search(self.root, plan or self.plan, self.base/name, roles or self.roles)

    def select(self, search, name='chosen'):
        report = joint.read(search['report'])
        allocation = joint.read(report['allocation_precheck']['path'])
        decision = self.put(name+'-decision.json', dict(
            report_sha256=joint.sha256(search['report']), reviewer='regression fixture',
            native_size_inspected=True, decision='SELECT',
            pieces={key:dict(candidate_id=cid, evidence='Inspected actual native fixture cut.')
                    for key,cid in allocation['candidate_ids'].items()}))
        return reviewed_choice(self.root, search['report'], decision, self.base/name)

    def test_log_failure_returns_completed_render_with_one_budget_charge(self):
        chosen = self.select(self.search('search'))
        metrics = self.root/'performance.jsonl'
        metrics.unlink()
        metrics.mkdir()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = joint.assemble(self.root, chosen['piece_plan'])
        self.assertTrue((Path(result['version'])/'final-collage.png').is_file())
        self.assertEqual(len(list((self.root/'versions').glob('*/final-collage.png'))), 1)
        self.assertEqual(joint.read(self.root/'run.json')['case_usage']['assemblies'], 1)
        self.assertIn('Performance log incomplete', stderr.getvalue())

    def test_preflight_accepts_edge_settings_and_rejects_changed_locked_cuts(self):
        chosen = self.select(self.search('search'))
        plan = joint.read(chosen['piece_plan'])
        # Edge rendering protection does not change the reviewed physical cut.
        plan['paper_finish'] = {'exposure_scale':.45}
        protected = self.put('protected-plan.json', plan)
        with contextlib.redirect_stderr(io.StringIO()):
            ready = joint.preflight_coverage(self.root, protected, self.base/'protected-preflight')
        self.assertEqual(ready['status'], 'PASS')
        self.assertEqual(ready['material_binding_status'], 'VALID')
        self.assertEqual(ready['affected_piece_ids'], [])
        # Add a hidden underlap pixel without changing visible ownership.
        full = np.array(Image.open(plan['pieces'][0]['full_mask']))
        front = np.asarray(Image.open(plan['pieces'][1]['visible_mask']))>127
        extra = (cv2.dilate(np.uint8(full>127),np.ones((3,3),np.uint8))>0)&(full<128)&front
        ys,xs = np.where(extra)
        self.assertGreater(len(xs),0)
        full[ys[len(xs)//2],xs[len(xs)//2]] = 255
        mask = self.base/'new-full.png'
        Image.fromarray(full).save(mask)
        plan['pieces'][0].update(full_mask=str(mask), full_mask_sha256=joint.sha256(mask))
        changed = self.put('changed-plan.json', plan)
        with self.assertRaisesRegex(ValueError, 'unchanged reviewed geometry'):
            joint.preflight_coverage(self.root, changed, self.base/'changed-preflight')
        self.assertEqual(joint.read(self.root/'run.json').get('case_usage',{}).get('assemblies',0),0)

    def test_coverage_failure_summary_counts_located_gaps(self):
        search = self.search('search')
        deficits = dict(status='FAIL',gaps=[dict(bbox=[10,20,12,22]),dict(bbox=[30,40,32,42])])
        with patch('assembly_core.coverage_precheck',return_value=deficits):
            result = self.select(search)
        self.assertEqual(result['status'],'NEEDS_GEOMETRY_REVISION')
        self.assertEqual(_summary('choose-materials',result,self.root)['issue_count'],2)

    def test_coverage_without_reviewed_selection_requests_materials(self):
        search = self.search('unselected-search')
        with contextlib.redirect_stderr(io.StringIO()):
            result = joint.preflight_coverage(self.root,search['piece_plan'],self.base/'unselected-preflight')
        self.assertEqual(result['coverage_precheck_status'],'PASS')
        self.assertEqual(result['status'],'NEEDS_MATERIAL_REVISION')
        self.assertEqual(result['affected_piece_ids'],['1','2'])

    def test_changed_search_rules_require_new_search_before_planning_or_selection(self):
        from material_selection import plan_materials
        search=self.search('rule-search')
        decisions=self.put('unused-decisions.json',{})
        for field,message in [('footprint_rule','footprint rule changed'),
                              ('candidate_policy','Candidate ranking changed')]:
            report=joint.read(search['report'])
            report[field]='different-rule'
            path=self.put('changed-rule-report.json',report)
            with self.assertRaisesRegex(ValueError,message):
                plan_materials(self.root,path,self.base/'invalid-plan')
            with self.assertRaisesRegex(ValueError,message):
                joint.choose_materials(self.root,path,decisions,self.base/'invalid-selection')
        self.assertFalse((self.base/'invalid-plan').exists())
        self.assertFalse((self.base/'invalid-selection').exists())


class ChangedLockRepairTests(WorkflowRepairTests):
    shared_sheet = '1'

    def conflicting_cache(self):
        first = self.search('search')
        chosen = self.select(first)
        report = joint.read(first['report'])
        selected = joint.read(chosen['report'])['allocation']['selected']
        a,b,c,d = selected['1']['footprint']['bbox']
        pool = joint.read(report['proposals']['2']['path'])
        def overlaps(row):
            e,f,g,h = row['footprint']['bbox']
            return min(c,g)>max(a,e) and min(d,h)>max(b,f)
        conflicting = [row for row in pool['raw_candidates'] if overlaps(row)]
        self.assertTrue(conflicting)
        # A small bounded pool, retaining actual searched pixels and bindings.
        pool['candidates'] = pool['raw_candidates'] = [conflicting[0]]
        folder = self.base/'bounded-cache'
        folder.mkdir()
        joint.write(folder/'piece2.json',pool)
        report['proposals']['2'] = joint.asset(folder/'piece2.json')
        joint.write(folder/'material-search.json',report)
        roles = joint.read(self.roles)
        roles.update(locked_piece_ids=['1'],reuse_candidates_from=str(folder))
        return chosen,selected,self.put('locked-roles.json',roles)

    def test_changed_lock_runs_default_packing_and_counts_expansion(self):
        chosen,selected,roles = self.conflicting_cache()
        real = candidates.search_candidates
        # Exhaust the bounded expansion, then validate actual packing positions.
        def bounded(*args,**kwargs):
            return real(*args,**kwargs) if kwargs.get('positions') is not None else []
        with patch.object(candidates,'search_candidates',side_effect=bounded), \
             patch.object(stock_packing,'expand_stock',wraps=stock_packing.expand_stock) as packing:
            result = self.search('repair',chosen['piece_plan'],roles)
        self.assertEqual(packing.call_count,1)
        self.assertEqual(result['status'],'AWAITING_MATERIAL_SELECTION')
        self.assertEqual(result['searched_piece_count'],1)
        report = joint.read(result['report'])
        self.assertTrue(report['diagnostics']['2']['lock_expansion'])
        fixed = joint.read(report['proposals']['1']['path'])['candidates'][0]
        self.assertEqual(fixed['source_from_canvas_affine'],selected['1']['source_from_canvas_affine'])
        # An unchanged successful cache is not searched or packed again.
        config = joint.read(roles)
        config['reuse_candidates_from'] = str(self.base/'repair')
        roles = self.put('repaired-roles.json',config)
        with patch.object(candidates,'search_candidates',side_effect=AssertionError('repeated search')), \
             patch.object(stock_packing,'expand_stock',side_effect=AssertionError('repeated packing')):
            repeated = self.search('repeat',chosen['piece_plan'],roles)
        self.assertEqual(repeated['searched_piece_count'],0)

    def test_unchanged_failed_lock_expansion_is_not_repeated(self):
        chosen,_,roles = self.conflicting_cache()
        real = stock_packing.expand_stock
        def short_repair(*args,**kwargs):
            kwargs.update(seconds=.1,trials_per_piece=1)
            return real(*args,**kwargs)
        with patch.object(candidates,'search_candidates',return_value=[]), \
             patch.object(stock_packing,'expand_stock',side_effect=short_repair) as packing:
            failed = self.search('failed-repair',chosen['piece_plan'],roles)
        self.assertEqual(packing.call_count,1)
        self.assertEqual(failed['searched_piece_count'],1)
        self.assertIn(failed['status'],('NEEDS_MATERIAL_REVISION','NEEDS_CANDIDATE_EXPANSION'))
        # Prefer the failed attempt's recorded lock context, not the old pool.
        config = joint.read(roles)
        config['reuse_candidates_from'] = str(self.base/'failed-repair')
        updated = self.put('same-lock.json',config)
        with patch.object(candidates,'search_candidates',side_effect=AssertionError('repeated expansion')), \
             patch.object(stock_packing,'expand_stock',side_effect=AssertionError('repeated packing')):
            repeated = self.search('same-failed-lock',chosen['piece_plan'],updated)
        self.assertEqual(repeated['searched_piece_count'],0)

    def test_lock_expansion_is_counted_when_packing_is_disabled(self):
        chosen,_,roles = self.conflicting_cache()
        config = joint.read(roles)
        config['stock_packing'] = {'enabled':False}
        roles = self.put('no-packing.json',config)
        with patch.object(candidates,'search_candidates',wraps=candidates.search_candidates) as searched, \
             patch.object(stock_packing,'expand_stock',side_effect=AssertionError('disabled packing')):
            result = self.search('expansion-only',chosen['piece_plan'],roles)
        self.assertEqual(searched.call_count,1)
        self.assertEqual(result['searched_piece_count'],1)
        self.assertEqual(result['status'],'AWAITING_MATERIAL_SELECTION')


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(cls(name) for cls in (WorkflowRepairTests,ChangedLockRepairTests)
                              for name in cls.__dict__ if name.startswith('test_'))


if __name__=='__main__':
    unittest.main()
