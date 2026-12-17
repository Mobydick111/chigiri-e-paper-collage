import copy
import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from programmatic_render import edge_masks,load_preset

class PaperFiberTest(unittest.TestCase):
    def test_translucency_is_local_and_preserves_interior_and_determinism(self):
        m=np.zeros((90,120),np.uint8);m[12:78,12:108]=1
        preset=load_preset(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'assets/presets/accepted-paper-v4.json');plain=copy.deepcopy(preset);plain['edge'].pop('fiber')
        pa,ia=map(np.asarray,edge_masks(m,123,'olive',preset))
        old,_=map(np.asarray,edge_masks(m,123,'olive',plain))
        again,_=map(np.asarray,edge_masks(m,123,'olive',preset))
        self.assertTrue(np.array_equal(pa,again))
        self.assertTrue((pa[20:70,20:100]==255).all())
        self.assertGreater(np.count_nonzero(pa.astype(int)<old.astype(int)-10),20)
        self.assertTrue((ia.astype(int)<=pa.astype(int)+1).all())
        self.assertEqual(int(pa[:5].max()),0)

if __name__=='__main__':unittest.main()
