"""Tonal roles can differ while source and edge material identity stays shared."""
import sys
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from programmatic_render import grade_photos,load_preset


class GradingGroupsTest(unittest.TestCase):
    def test_same_material_can_preserve_distinct_light_and_dark_planes(self):
        textures={k:Image.new('RGB',(20,20),(150,130,90)) for k in ('1','2')}
        masks={k:np.ones((20,20),np.uint8) for k in textures}
        boxes={'1':(0,0,20,20),'2':(20,0,40,20)}
        families={'1':'gold','2':'gold'}
        reference=Image.new('RGB',(40,20),(220,180,80))
        reference.paste((100,60,20),(20,0,40,20))
        legacy,_=grade_photos(textures,masks,boxes,families,reference,load_preset())
        result,profiles=grade_photos(textures,masks,boxes,families,reference,load_preset(),grading_groups={'1':'light','2':'dark'})
        self.assertTrue(np.array_equal(np.array(legacy['1']),np.array(legacy['2'])))
        self.assertGreater(np.array(result['1']).mean()-np.array(result['2']).mean(),60)
        self.assertEqual(set(profiles),{'light','dark'})
        self.assertEqual(families,{'1':'gold','2':'gold'})


if __name__=='__main__':unittest.main()
