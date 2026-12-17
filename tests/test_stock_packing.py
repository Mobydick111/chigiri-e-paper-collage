"""Real candidate validation for the bounded stock-packing repair path."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from material_candidates import index_sources, search_candidates, footprints_overlap, conservative_footprint
from material_planning import plan_candidates
from stock_packing import expand_stock


class StockPackingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        y,x=np.indices((160,160));v=np.uint8(120+22*np.sin(x*1.3)+12*np.sin(y*.8))
        self.image=Image.fromarray(np.stack([v,v,v],axis=2))
        path=self.root/'source.png';self.image.save(path)
        rec=dict(path=str(path),original_path=str(path),original_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),source_bbox=[0,0,1,1])
        self.index=index_sources({'a':rec,'alias':dict(rec)})
        self.cut=np.ones((18,18),np.uint8)
        self.reference=self.image.crop((20,20,38,38))
        self.jobs={str(k):dict(cut=self.cut,source_crop_ids=['a'],scales=[1.],rotations=[0.,90.],sampling_algorithm='bicubic-v1')
                   for k in range(12)}

    def evaluate(self,key,hint):
        return search_candidates(dict(id=key,material_family='paper'),self.cut,self.cut,[0,0,18,18],
            self.reference,self.index,dict(source_crop_ids=self.jobs[key]['source_crop_ids']),
            config=dict(scales=[1.],rotations=[0.,90.]),positions=[hint],limit=1)

    def test_repairs_a_conflicting_pool_with_real_validated_disjoint_positions(self):
        shared=dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=20.,y=20.)
        pool={key:self.evaluate(key,shared) for key in self.jobs}
        self.assertTrue(all(pool.values()))
        first=plan_candidates(pool,seconds=.1,steps=5)
        self.assertEqual(first['selected'],{})
        result=expand_stock(self.jobs,self.index,self.evaluate,existing=pool,seconds=5.)
        self.assertEqual(set(result['selected']),set(self.jobs))
        rows=list(result['selected'].values())
        self.assertTrue(result['added'])
        self.assertFalse(any(footprints_overlap(row['footprint'],other['footprint'])
            for i,row in enumerate(rows) for other in rows[:i]))
        for row in rows:
            replay=conservative_footprint(self.index[row['source_crop_id']],self.cut,row['source_from_local_affine'])
            np.testing.assert_array_equal(replay['_mask'],row['footprint']['_mask'])
            self.assertGreaterEqual(row['native_source_pixels_per_final_pixel'],1.)
            self.assertEqual(row['grading_diagnostics']['issues'],[])

    def test_locked_alias_uses_the_same_physical_stock_and_is_never_moved(self):
        fixed=self.evaluate('0',dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=10.,y=10.))[0]
        self.jobs['1']['source_crop_ids']=['alias']
        result=expand_stock({k:self.jobs[k] for k in ('0','1')},self.index,self.evaluate,locked={'0':fixed},seconds=2.)
        self.assertIs(result['selected']['0'],fixed)
        other=result['selected']['1']
        self.assertEqual(other['source_crop_id'],'alias')
        self.assertFalse(footprints_overlap(fixed['footprint'],other['footprint']))

    def test_rejected_materials_never_become_a_complete_packing(self):
        calls=[]
        def reject(key,hint):
            calls.append(hint)
            return []
        result=expand_stock({'0':self.jobs['0']},self.index,reject,seconds=2.,trials_per_piece=2)
        self.assertEqual(len(calls),2)
        self.assertEqual(result['selected'],{})
        self.assertEqual(result['added'],{})
        self.assertEqual(result['report']['unresolved_piece_ids'],['0'])

    def test_unchanged_nonconflicting_candidates_are_not_resampled_during_repair(self):
        fixed=self.evaluate('0',dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=20.,y=20.))[0]
        def unexpected(key,hint):
            raise AssertionError('unchanged candidate was resampled')
        result=expand_stock({'0':self.jobs['0']},self.index,unexpected,
            existing={'0':[fixed]},preserve_existing={'0'})
        self.assertIs(result['selected']['0'],fixed)
        self.assertEqual(result['report']['evaluated_positions'],0)

    def test_deadline_keeps_only_real_partial_proposals_without_claiming_completion(self):
        clock=[0.]
        def evaluated(key,hint):
            result=self.evaluate(key,hint)
            clock[0]=2.
            return result
        with patch('stock_packing.time.monotonic',side_effect=lambda:clock[0]):
            result=expand_stock(self.jobs,self.index,evaluated,seconds=1.)
        self.assertEqual(result['report']['stop_reason'],'time_limit')
        self.assertEqual(len(result['added']),1)
        self.assertEqual(result['selected'],{})
        self.assertEqual(len(result['report']['unresolved_piece_ids']),11)

    def test_unblocks_a_local_conflict_by_releasing_only_its_neighbor(self):
        def proposal(key,x):
            return self.evaluate(key,dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=x,y=20.))[0]
        first,alternative=proposal('0',20.),proposal('0',65.)
        blocked,unrelated=proposal('1',20.),proposal('2',108.)
        pool={'0':[first,alternative],'1':[blocked],'2':[unrelated]}
        def reject(key,hint):
            self.assertEqual(key,'1')
            return []
        result=expand_stock({k:self.jobs[k] for k in pool},self.index,reject,
            existing=pool,preserve_existing=set(pool),seconds=3.)
        self.assertEqual(result['report']['local_repairs'],[dict(piece_id='1',released_piece_ids=['0'])])
        self.assertIs(result['selected']['0'],alternative)
        self.assertIs(result['selected']['1'],blocked)
        self.assertIs(result['selected']['2'],unrelated)

    def test_public_positions_obey_source_scale_and_sampling_support(self):
        for changes in (dict(source_crop_id='alias'),dict(scale=.5),dict(rotation_degrees=45.),dict(x=float('nan'))):
            hint=dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=20.,y=20.,**{})
            hint.update(changes)
            with self.assertRaises(ValueError):self.evaluate('0',hint)
        self.assertEqual(self.evaluate('0',dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=0.,y=0.)),[])


if __name__=='__main__':
    unittest.main()
