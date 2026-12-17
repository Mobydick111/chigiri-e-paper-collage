"""Workflow routing, bounded summaries, local visibility and timing semantics."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
import joint_workflow as joint
from orchestrate_generation import _summary
from outline_workflow import rendered_feature_report
from workflow_metrics import collect, measure, record_interval, summarize


class WorkflowEfficiencyTests(unittest.TestCase):
    def test_performance_write_failure_preserves_success_and_original_exception(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'run.json').write_text('{}')
            (root/'performance.jsonl').mkdir()
            stderr=io.StringIO()
            error=ValueError('actual workflow failure')
            with contextlib.redirect_stderr(stderr):
                with collect('successful-stage',root):
                    pass
                with self.assertRaises(ValueError) as got:
                    with collect('failed-stage',root):
                        raise error
            self.assertIs(got.exception,error)
            self.assertEqual(stderr.getvalue().count('Performance log incomplete'),2)

    def test_import_summary_routes_each_precheck_outcome(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'run.json').write_text(json.dumps(dict(status='READY_FOR_MATERIAL_SEARCH')))
            for status,allocation in [('AWAITING_MATERIAL_SELECTION','NEEDS_VISUAL_REVIEW'),
                                     ('NEEDS_CANDIDATE_EXPANSION','NEEDS_CANDIDATE_EXPANSION')]:
                checked=dict(status=status, allocation_status=allocation,
                    allocation_precheck=dict(path=str(root/'allocation.json'),sha256='fixture'),
                    solution_count=2 if status=='AWAITING_MATERIAL_SELECTION' else 0,
                    empty_piece_ids=[], conflicting_piece_ids=[] if status=='AWAITING_MATERIAL_SELECTION' else ['spout','handle'],
                    cache_hits=7,searched_piece_count=2,next_step='Inspect existing cuts' if allocation=='NEEDS_VISUAL_REVIEW' else 'Expand spout and handle only')
                with patch.object(joint,'search',return_value=checked):
                    result=joint._automatic_precheck(root,dict(status='GEOMETRY_READY',piece_plan=str(root/'piece-plan.json')))
                summary=_summary('outline-import',result,root)
                self.assertEqual(summary['status'],status)
                self.assertEqual(summary['geometry_status'],'GEOMETRY_READY')
                self.assertEqual(summary['allocation_status'],allocation)
                self.assertEqual(summary['cache_hits'],7)
                self.assertEqual(summary['next_step'],checked['next_step'])
                self.assertEqual(summary['conflicting_piece_ids'],checked['conflicting_piece_ids'])
            oversized=dict(status='NEEDS_CANDIDATE_EXPANSION',conflicting_piece_ids=['x'*10000]*100)
            summary=_summary('search-materials',oversized,root)
            self.assertLessEqual(len((json.dumps(summary,ensure_ascii=False,indent=2)+'\n').encode()),8192)
            self.assertEqual(summary['conflicting_piece_ids_count'],100)
            with patch.object(joint,'search',side_effect=ValueError('native cut cannot fit')):
                result=joint._automatic_precheck(root,dict(status='GEOMETRY_READY',piece_plan=str(root/'piece-plan.json')))
            self.assertEqual(result['status'],'NEEDS_MATERIAL_REVISION')
            self.assertEqual(result['geometry_status'],'GEOMETRY_READY')

    def test_local_visibility_matches_direct_alpha_composition(self):
        rng=np.random.default_rng(17)
        labels=np.ones((80,100),np.int32)
        labels[:,35:70]=2
        labels[:,70:]=3
        masks={i:rng.integers(0,256,size=labels.shape,dtype=np.uint8) for i in (1,2,3)}
        transmission=np.ones(labels.shape,np.float64)
        contributions={}
        for owner in (3,2,1):
            alpha=masks[owner]/255.
            contributions[owner]=alpha*transmission*255.
            transmission*=1-alpha
        features=[dict(id='left',kind='part',ids=[1,2],bbox=[4,7,28,29],points=[[12,15]]),
                  dict(id='right',kind='part',ids=[1,3],bbox=[73,51,97,77],points=[[86,60]])]
        report=rendered_feature_report(labels,masks,[1,2,3],features)
        for feature,row in zip(features,report['features']):
            a,b,c,d=feature['bbox']
            for owner in feature['ids']:
                self.assertEqual(row['actual_visible_pixels'][owner],
                    int(np.count_nonzero(contributions[owner][b:d,a:c]>=128)))
            x,y=feature['points'][0]
            self.assertEqual(row['points'][0]['present'],
                bool(sum(contributions[owner][y,x] for owner in feature['ids'])>=128))

    def test_nested_timings_are_exclusive_and_missing_external_time_stays_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'run.json').write_text('{}')
            with patch('workflow_metrics.time.perf_counter',side_effect=[0,1,2,4,6,8]):
                with collect('search',root) as row:
                    with measure('search_allocation'):
                        with measure('evidence_io'):
                            pass
            self.assertEqual(row['seconds'],dict(search_allocation=3.,evidence_io=2.))
            self.assertEqual(row['total_seconds'],8.)
            self.assertEqual(row['unattributed_seconds'],3.)
            report=summarize(root)
            self.assertIn('model_wait',report['unmeasured_categories'])
            self.assertIn('agent_review',report['unmeasured_categories'])
            evidence=root/'review.json'
            evidence.write_text('{}')
            record_interval(root,'agent_review',4.,evidence)
            self.assertEqual(summarize(root)['seconds']['agent_review'],4.)
            with self.assertRaises(ValueError):
                record_interval(root,'agent_review',float('nan'),evidence)


if __name__=='__main__':
    unittest.main()
