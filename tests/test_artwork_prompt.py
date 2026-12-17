"""Actual frozen requests and source bindings; no image-provider calls."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from source_bindings import search_role, preserve_brief_sources


class SourceBindingTests(unittest.TestCase):
    def test_assignment_allows_transforms_and_grading_but_not_replacement(self):
        p=dict(id='eye',source_crop_id='gold')
        override=dict(rotations=[90],scales=[.7],grading_target=dict(mode='palette_median',lab=[170,128,128]))
        role=search_role(p,override)
        self.assertEqual(role['source_crop_ids'],['gold'])
        self.assertEqual(role['grading_target'],override['grading_target'])
        for sources in ([],['other'],['gold','other']):
            with self.assertRaisesRegex(ValueError,'cannot broaden'):
                search_role(p,dict(source_crop_ids=sources))
        with self.assertRaisesRegex(ValueError,'cannot change'):
            search_role(dict(p,source_crop_id='other'),{},p)

    def test_repair_can_recrop_but_cannot_swap_or_drop_assigned_stock(self):
        before=dict(source_crops=[dict(id='gold',source_id='photo',bbox=[0,0,1,1])],
                    material_regions=[dict(id='eyes',source_crop_id='gold')])
        after=copy.deepcopy(before);after['source_crops'][0]['bbox']=[.1,.1,.5,.5]
        preserve_brief_sources(before,after)
        for mutation in ('source','region','remove'):
            after=copy.deepcopy(before)
            if mutation=='source':after['source_crops'][0]['source_id']='other-photo'
            elif mutation=='region':after['material_regions'][0]['source_crop_id']='other'
            else:after['material_regions']=[]
            with self.assertRaisesRegex(ValueError,'cannot replace or remove'):
                preserve_brief_sources(before,after)


if __name__=='__main__':unittest.main()
