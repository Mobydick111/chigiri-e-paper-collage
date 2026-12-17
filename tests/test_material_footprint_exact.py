"""Compact occupancy must obey the documented support-cell specification."""
import hashlib
import json
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from material_candidates import conservative_footprint,FOOTPRINT_RULE,_resize_local_footprint


def specification_footprint(index,cut,affine,sampling='bicubic-v1'):
    """Slow scalar rectangle painting; no production helpers or OpenCV warp.

    Intentionally uses full rasters and forward row runs, independently of the
    optimized difference-grid union and integral-image inventory queries.
    """
    rec=index['source'];image=index['_image'];m=np.asarray(affine,dtype=float).reshape(2,3)
    mask=np.asarray(cut,dtype=np.uint8)
    # The maximum eigenvalue of A^T A also handles the small deviations from
    # perfect similarity allowed by the sampler's validation tolerance.
    xx=float(m[0,0])**2+float(m[1,0])**2
    yy=float(m[0,1])**2+float(m[1,1])**2
    xy=float(m[0,0])*float(m[0,1])+float(m[1,0])*float(m[1,1])
    scale=math.sqrt((xx+yy+math.sqrt((xx-yy)**2+4*xy**2))/2)
    area=sampling=='area-lanczos-v1' and scale>1.+1e-6-1e-12
    radius=math.ceil(3*math.sqrt(2)*scale)+2 if area else max(2,math.ceil(scale*.72)+2)
    rectangles=[]
    for y,x in zip(*np.where(mask)):
        px=float(m[0,0])*(int(x)+.5)+float(m[0,1])*(int(y)+.5)+float(m[0,2])-.5
        py=float(m[1,0])*(int(x)+.5)+float(m[1,1])*(int(y)+.5)+float(m[1,2])-.5
        x0,y0=math.floor(px),math.floor(py)
        if area:
            rectangles.append((x0-radius,y0-radius,x0+radius+1,y0+radius+1))
        else:
            # Explicitly map all four physical cell corners, independently of
            # the optimized axis projection used by production.
            corners=[(float(m[0,0])*u+float(m[0,1])*v+float(m[0,2]),
                      float(m[1,0])*u+float(m[1,1])*v+float(m[1,2]))
                     for u,v in [(int(x),int(y)),(int(x)+1,int(y)),
                                 (int(x),int(y)+1),(int(x)+1,int(y)+1)]]
            rectangles.append((min(x0-1,math.floor(min(p[0] for p in corners))),
                               min(y0-1,math.floor(min(p[1] for p in corners))),
                               max(x0+3,math.ceil(max(p[0] for p in corners))),
                               max(y0+3,math.ceil(max(p[1] for p in corners)))))
    bounds=[min(r[0] for r in rectangles),min(r[1] for r in rectangles),
            max(r[2] for r in rectangles),max(r[3] for r in rectangles)]
    if min(bounds[:2])<0 or bounds[2]>image.width or bounds[3]>image.height:
        raise ValueError('source sampling support is outside crop')
    source=np.zeros(image.size[::-1],bool)
    for a,b,c,d in rectangles:source[b:d,a:c]=True
    if index.get('_valid') is not None and np.any(source&~index['_valid']):
        raise ValueError('source sampling support leaves the valid material mask')
    for a,b,c,d in index['unavailable_xyxy']:
        if source[b:d,a:c].any():raise ValueError('source footprint intersects unavailable region')
    ow,oh=map(int,rec.get('inventory_size',index['original_raw_size']))
    x,y,bw,bh=rec['source_bbox'];pw,ph=max(1,round(bw*ow)),max(1,round(bh*oh))
    parent=np.zeros((ph,pw),bool)
    for row in range(image.height):
        edges=np.flatnonzero(np.diff(np.r_[False,source[row],False].astype(np.int8)))
        for a,c in zip(edges[::2],edges[1::2]):
            # Positive-area cell intersection, computed with integer ratios.
            left_cell=int(a)*pw//image.width
            right_cell=(int(c)*pw+image.width-1)//image.width
            top_cell=row*ph//image.height
            bottom_cell=((row+1)*ph+image.height-1)//image.height
            parent[top_cell:bottom_cell,left_cell:right_cell]=True
    ys,xs=np.where(parent)
    if not len(xs):raise ValueError('physical source footprint vanished')
    left=round(x*ow);top=round(y*oh)
    if left+pw>ow or top+ph>oh:raise ValueError('source bbox rounding outside original')
    a,b,c,d=int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)
    return {'identity':rec.get('physical_sheet_id',rec['original_sha256']),'footprint_rule':FOOTPRINT_RULE,
            'bbox':[left+a,top+b,left+c,top+d],'crop_support_bbox':bounds,
            'support_radius':radius,'_mask':parent[b:d,a:c]}


class LocalMaterialFootprintTest(unittest.TestCase):
    def setUp(self):
        self.previous_threads=cv2.getNumThreads();cv2.setNumThreads(1)
        self.addCleanup(cv2.setNumThreads,self.previous_threads)

    def entry(self,size=(900,700),inventory=(1800,1400),bbox=(.13,.17,.63,.61)):
        return {'_image':Image.new('RGB',size),'original_raw_size':list(size),
                'source':{'original_sha256':'same-original','physical_sheet_id':'same-sheet',
                          'inventory_size':list(inventory),'source_bbox':list(bbox)},
                'unavailable_xyxy':[],'_valid':None}

    def assert_equivalent(self,entry,cut,affine,sampling):
        try:expected=specification_footprint(entry,cut,affine,sampling)
        except ValueError as error:
            with self.assertRaises(ValueError) as actual:
                conservative_footprint(entry,cut,affine,sampling)
            self.assertEqual(str(actual.exception),str(error))
            return
        actual=conservative_footprint(entry,cut,affine,sampling)
        self.assertEqual({k:v for k,v in actual.items() if k!='_mask'},
                         {k:v for k,v in expected.items() if k!='_mask'})
        np.testing.assert_array_equal(actual['_mask'],expected['_mask'])

    def test_random_rotation_scale_cut_holes_and_inventory_resize_are_exact(self):
        rng=np.random.default_rng(1409)
        for iteration in range(160):
            height,width=rng.integers(12,90,2)
            cut=np.zeros((height,width),np.uint8)
            cv2.ellipse(cut,(int(width//2),int(height//2)),(max(1,int(width//2-2)),max(1,int(height//2-2))),0,0,360,255,-1)
            cut[height//3:height//2,width//3:width//2]=0
            if iteration%3==0:cut[rng.integers(height,size=8),rng.integers(width,size=8)]=255
            scale=rng.uniform(.35,4.5);angle=rng.uniform(-np.pi,np.pi)
            linear=scale*np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
            affine=np.c_[linear,rng.uniform([150,120],[650,500])]
            inventory=[(1800,1400),(3333,2222),(301,211),(900,700)][iteration%4]
            entry=self.entry(inventory=inventory)
            self.assert_equivalent(entry,cut,affine,['bicubic-v1','area-lanczos-v1'][iteration%2])

    def test_nearest_rounding_ties_and_clipped_photo_boundaries_are_exact(self):
        y,x=np.indices((17,21));cut=np.uint8((x+y)%3==0)
        entry=self.entry(size=(130,120),inventory=(317,211),bbox=(0,0,1,1))
        for scale in [.5,1.,1.3,2.75]:
            for offset in [.4999,.5,.5001]:
                for x,y in [(2,2),(62,53),(98,100)]:
                    for sampling in ['bicubic-v1','area-lanczos-v1']:
                        self.assert_equivalent(entry,cut,[scale,0,x+offset,0,scale,y+offset],sampling)

    def test_validity_and_unavailable_rejections_remain_exact(self):
        rng=np.random.default_rng(7);entry=self.entry(size=(220,180),inventory=(1700,1111))
        cut=np.ones((28,32),np.uint8)
        for iteration in range(40):
            valid=np.ones((180,220),bool)
            x,y=rng.integers([30,30],[160,130]);valid[y:y+8,x:x+8]=False
            entry['_valid']=valid
            entry['unavailable_xyxy']=[[110,80,130,100]] if iteration%2 else []
            scale=rng.uniform(.7,1.7);angle=rng.uniform(-1,1)
            affine=[scale*np.cos(angle),-scale*np.sin(angle),rng.uniform(35,145),
                    scale*np.sin(angle),scale*np.cos(angle),rng.uniform(35,100)]
            self.assert_equivalent(entry,cut,affine,['bicubic-v1','area-lanczos-v1'][iteration%2])

    def test_occupancy_does_not_allocate_a_full_photo_warp_or_parent_resize(self):
        entry=self.entry(size=(2341,2770),inventory=(4682,5540),bbox=(0,0,1,1))
        cut=np.ones((60,80),np.uint8);affine=[1.5,.0,705,.0,1.5,1105]
        expected=specification_footprint(entry,cut,affine,'area-lanczos-v1')
        with patch('material_candidates.cv2.warpAffine',side_effect=AssertionError('full warp')), \
             patch('material_candidates.cv2.resize',side_effect=AssertionError('full resize')):
            actual=conservative_footprint(entry,cut,affine,'area-lanczos-v1')
        self.assertEqual(actual['bbox'],expected['bbox'])
        np.testing.assert_array_equal(actual['_mask'],expected['_mask'])

    def test_recorded_linux_failure_inputs_obey_the_specification(self):
        root=Path(__file__).parent/'fixtures/footprint-inputs'
        provenance=json.loads((root/'provenance.json').read_text())
        for name,row in provenance['cases'].items():
            with self.subTest(case=name):
                folder=root/name
                for filename,digest in row['files'].items():
                    self.assertEqual(hashlib.sha256((folder/filename).read_bytes()).hexdigest(),digest)
                cfg=json.loads((folder/'input.json').read_text())
                entry=self.entry(tuple(cfg['source_size']),tuple(cfg['source_record']['inventory_size']),
                                 tuple(cfg['source_record']['source_bbox']))
                entry['source']=cfg['source_record'];entry['unavailable_xyxy']=cfg['unavailable_xyxy']
                if cfg['valid_file']:entry['_valid']=np.load(folder/cfg['valid_file'],allow_pickle=False)
                self.assert_equivalent(entry,np.load(folder/'cut.npy',allow_pickle=False),
                                       np.load(folder/'affine.npy',allow_pickle=False),cfg['sampling'])

    def test_half_pixel_ties_follow_forward_pillow_center_convention(self):
        cut=np.ones((1,1),np.uint8)
        for offset,start in [(10.4999,9),(10.5,9),(10.9999,9),(11.,10),(11.0001,10)]:
            foot=conservative_footprint(self.entry(size=(32,32),inventory=(32,32),bbox=(0,0,1,1)),
                                        cut,[1,0,offset,0,1,offset])
            self.assertEqual(foot['bbox'],[start,start,start+4,start+4])
            self.assertTrue(foot['_mask'].all())

    def test_inventory_cell_intersection_keeps_tiny_islands_at_every_scale(self):
        for size in [(1,1),(3,2),(7,11),(19,13)]:
            source=np.zeros((5,7),bool);source[0,0]=source[2,3]=source[4,6]=True
            actual,box=_resize_local_footprint(source,(2,3),(13,11),size)
            expanded=np.zeros(size[::-1],bool);a,b,c,d=box;expanded[b:d,a:c]=actual
            expected=np.zeros_like(expanded)
            # Enumerate source/parent cell intersections with exact ratios.
            for y,x in zip(*np.where(source)):
                for j in range(size[1]):
                    for i in range(size[0]):
                        if (i*13<(x+3)*size[0] and (i+1)*13>(x+2)*size[0]
                                and j*11<(y+4)*size[1] and (j+1)*11>(y+3)*size[1]):
                            expected[j,i]=True
            np.testing.assert_array_equal(expanded,expected)

    def test_physical_cut_reserves_unsampled_space_between_large_scale_taps(self):
        entry=self.entry(size=(80,80),inventory=(80,80),bbox=(0,0,1,1))
        # Two output pixels map to adjoining 10x10 physical cells. Bicubic
        # samples alone leave a gap, but the sheet cannot be reused there.
        foot=conservative_footprint(entry,np.ones((1,2),np.uint8),[10,0,20,0,10,20])
        expanded=np.zeros((80,80),bool);a,b,c,d=foot['bbox'];expanded[b:d,a:c]=foot['_mask']
        self.assertTrue(expanded[20:30,20:40].all())
        self.assert_equivalent(entry,np.ones((1,2),np.uint8),[10,0,20,0,10,20],'bicubic-v1')

    def test_opencv_switches_do_not_change_occupancy(self):
        original=(cv2.useOptimized(),cv2.ipp.useIPP(),cv2.ipp.useIPP_NotExact(),cv2.ocl.useOpenCL())
        self.addCleanup(cv2.setUseOptimized,original[0]);self.addCleanup(cv2.ipp.setUseIPP,original[1])
        self.addCleanup(cv2.ipp.setUseIPP_NotExact,original[2]);self.addCleanup(cv2.ocl.setUseOpenCL,original[3])
        cut=np.uint8(sum(np.indices((17,21)))%3==0)
        entry=self.entry(size=(130,120),inventory=(317,211),bbox=(0,0,1,1))
        expected=specification_footprint(entry,cut,[1,0,2.5,0,1,2.5])
        for optimized,ipp in [(True,True),(True,False),(False,False)]:
            cv2.setUseOptimized(optimized);cv2.ipp.setUseIPP(ipp)
            cv2.ipp.setUseIPP_NotExact(False);cv2.ocl.setUseOpenCL(False)
            actual=conservative_footprint(entry,cut,[1,0,2.5,0,1,2.5])
            self.assertEqual(actual['bbox'],expected['bbox'])
            np.testing.assert_array_equal(actual['_mask'],expected['_mask'])


if __name__=='__main__':unittest.main()
