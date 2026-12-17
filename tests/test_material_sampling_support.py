"""Independent impulse probes through the actual Pillow sampling pipeline."""
import math
from pathlib import Path
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from material_candidates import conservative_footprint, footprints_overlap
from programmatic_render import sample_source


class PillowSupportTests(unittest.TestCase):
    def entry(self,size=(64,64),inventory=None):
        return dict(_image=Image.new('RGB',size),original_raw_size=list(size),
                    source=dict(original_sha256='impulse-sheet',physical_sheet_id='same-sheet',
                                source_bbox=[0,0,1,1],inventory_size=list(inventory or size)),
                    unavailable_xyxy=[],_valid=None)

    def expanded(self,foot,size):
        result=np.zeros(size[::-1],bool)
        a,b,c,d=foot['bbox'];result[b:d,a:c]=foot['_mask']
        return result

    def impulses(self,cut,affine,sampling,size=(64,64)):
        """A source pixel is needed if its isolated value changes a used output.

        F mode retains signed, sub-byte filter lobes that RGB quantization can
        hide. This calls the production sampler, not footprint math.
        """
        image=Image.new('F',size)
        needed=np.zeros(size[::-1],bool)
        for y in range(size[1]):
            for x in range(size[0]):
                image.putpixel((x,y),1.)
                rendered=np.asarray(sample_source(image,cut.shape[::-1],affine,sampling))
                needed[y,x]=np.any(rendered[cut>0]!=0)
                image.putpixel((x,y),0.)
        self.assertTrue(needed.any())
        return needed

    def test_every_pillow_tap_is_reserved_for_both_sampling_paths(self):
        cut=np.zeros((5,6),np.uint8);cut[1:4,1:5]=1;cut[2,2]=0
        for scale,angle in [(.35,0),(.6,.35),(1.,.4),(1.3,-2.1),(2.,0),(2.3,.2)]:
            affine=[scale*math.cos(angle),-scale*math.sin(angle),24.5,
                    scale*math.sin(angle),scale*math.cos(angle),24.5]
            for sampling in ('bicubic-v1','area-lanczos-v1'):
                with self.subTest(scale=scale,angle=angle,sampling=sampling):
                    needed=self.impulses(cut,affine,sampling)
                    for inventory in [(64,64),(17,19),(97,89)]:
                        entry=self.entry(inventory=inventory)
                        used=self.expanded(conservative_footprint(entry,cut,affine,sampling),inventory)
                        # Independently project actual contributing source cells.
                        physical=np.zeros(inventory[::-1],bool)
                        for y,x in zip(*np.where(needed)):
                            physical[y*inventory[1]//64:((y+1)*inventory[1]+63)//64,
                                     x*inventory[0]//64:((x+1)*inventory[0]+63)//64]=True
                        self.assertFalse(np.any(physical&~used))

    def test_recorded_rotated_pillow_tap_is_not_lost_and_cannot_be_reused(self):
        cut=np.zeros((8,9),np.uint8);cut[2:5,3:6]=1
        affine=[-.6677210734492137,1.1105435759935873,20.3,
                -1.1105435759935873,-.6677210734492137,20.7]
        image=Image.new('F',(40,40));image.putpixel((17,11),1.)
        output=np.asarray(sample_source(image,cut.shape[::-1],affine))
        self.assertTrue(np.any(output[cut>0]!=0))
        entry=self.entry((40,40))
        foot=conservative_footprint(entry,cut,affine)
        self.assertTrue(self.expanded(foot,(40,40))[11,17])
        other=conservative_footprint(entry,np.ones((1,1),np.uint8),[1,0,17,0,1,11])
        self.assertTrue(footprints_overlap(foot,other))
        entry['_valid']=np.ones((40,40),bool);entry['_valid'][11,17]=False
        with self.assertRaisesRegex(ValueError,'valid material mask'):
            conservative_footprint(entry,cut,affine)
        entry['_valid']=None;entry['unavailable_xyxy']=[[17,11,18,12]]
        with self.assertRaisesRegex(ValueError,'unavailable region'):
            conservative_footprint(entry,cut,affine)

    def test_isolated_small_cut_does_not_vanish_under_rotation_or_shrink(self):
        cut=np.zeros((5,6),np.uint8);cut[2,3]=1
        for scale,angle in [(.35,0),(.6,.35),(1.,.4)]:
            affine=[scale*math.cos(angle),-scale*math.sin(angle),16.5,
                    scale*math.sin(angle),scale*math.cos(angle),15.5]
            foot=conservative_footprint(self.entry((40,40)),cut,affine)
            self.assertGreater(int(foot['_mask'].sum()),0)
            needed=self.impulses(cut,affine,'bicubic-v1',(40,40))
            self.assertFalse(np.any(needed&~self.expanded(foot,(40,40))))

    def test_pillow_half_pixel_ties_and_source_edges_are_covered(self):
        cut=np.ones((3,3),np.uint8)
        for offset in [1.,1.4999,1.5,1.5001,5.,5.4999,5.5,5.5001]:
            affine=[1,0,offset,0,1,offset]
            foot=conservative_footprint(self.entry((10,10)),cut,affine)
            needed=self.impulses(cut,affine,'bicubic-v1',(10,10))
            self.assertFalse(np.any(needed&~self.expanded(foot,(10,10))))
        with self.assertRaisesRegex(ValueError,'outside crop'):
            conservative_footprint(self.entry((10,10)),cut,[1,0,.9999,0,1,.9999])

    def test_minification_threshold_includes_allowed_similarity_tolerance(self):
        cut=np.ones((3,3),np.uint8)
        for affine in ([1,0,24,0,1.000002,24],
                       [1,0.0000008,24,0,1.000002,24],
                       [1.000001,0,24,0,1.000001,24]):
            foot=conservative_footprint(self.entry(),cut,affine,'area-lanczos-v1')
            needed=self.impulses(cut,affine,'area-lanczos-v1')
            self.assertFalse(np.any(needed&~self.expanded(foot,(64,64))))


if __name__=='__main__':
    unittest.main()
