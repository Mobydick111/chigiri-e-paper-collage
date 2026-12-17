import copy,json,sys,tempfile,unittest
from pathlib import Path
import cv2,numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from paper_edges import calibrated_fields,render_masks,context_fields,PROFILE
from programmatic_render import load_preset,edge_masks
from material_evidence import review,sha,fingerprint

class SampledEdgeTest(unittest.TestCase):
 def setUp(self):
  self.cut=np.zeros((140,320),bool);self.cut[15:125,15:305]=True;self.cfg=load_preset(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'assets/presets/accepted-paper-v5.json')['edge']
 def test_nonzero_continuous_base_survives_final_scale(self):
  edit,width,retreat=calibrated_fields(self.cut,42,1000,self.cfg)
  edge=self.cut&(cv2.distanceTransform(np.uint8(self.cut),cv2.DIST_L2,5)<=1.5)
  self.assertGreater(np.median(width[edge])*.815,.5)
  p,i,_=render_masks(self.cut,np.uint8(self.cut)*255,np.uint8(self.cut)*255,edit,width,retreat,42)
  p=np.array(Image.fromarray(p).resize((261,114),Image.Resampling.LANCZOS),float)
  i=np.array(Image.fromarray(i).resize((261,114),Image.Resampling.LANCZOS),float)
  self.assertGreater((p-i).sum()/255,350)
 def test_reference_accent_snaps_to_contour_and_preserves_base(self):
  options={'contour_accents':[{'at':[.5,.05],'radius_ratio':.025,'extra_ratio':.0025}]}
  context=context_fields(options,[320,140],[0,0,320,140],1000)
  _,before,_=calibrated_fields(self.cut,42,1000,self.cfg)
  _,after,_=calibrated_fields(self.cut,42,1000,self.cfg,context)
  self.assertGreater(after[15,160]-before[15,160],1)
  self.assertLessEqual(after.max(),4.20001)
  self.assertTrue(np.array_equal(before[15,15:80],after[15,15:80]))
 def test_same_final_width_across_placement_scales(self):
  base=np.uint8(self.cut)*255;areas=[]
  for k in (.5,1.):
   # Uniform final 2px requested exposure, once converted to local units.
   p,i,_=render_masks(self.cut,base,base,self.cut,np.ones(self.cut.shape)*2/k,np.zeros(self.cut.shape),4,detail_scale=1/k)
   size=(round(320*k),round(140*k));p=np.array(Image.fromarray(p).resize(size),float);i=np.array(Image.fromarray(i).resize(size),float)
   areas.append((p-i).sum()/255/(2*(290+110)*k))
  self.assertLess(abs(areas[0]-areas[1]),.3)
 def test_sample_bound_and_default_dispatch(self):
  self.assertFalse(json.loads(PROFILE.read_text())['rgb_used'])
  record={};p,i=edge_masks(np.uint8(self.cut),13,'water',load_preset(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'assets/presets/accepted-paper-v5.json'),context={'subject_span_px':1000},record=record)
  self.assertEqual(record['algorithm'],'sampled-dual-boundary-v5');self.assertEqual(len(record['contour_profile_sha256']),64)
  self.assertEqual(p.getpixel((80,60)),255);self.assertEqual(i.getpixel((80,60)),255)

class MaterialReviewTest(unittest.TestCase):
 def test_missing_or_stale_review_cannot_pass_and_failed_crop_stays_failed(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);sheet=root/'sheet.png';Image.new('RGB',(10,10)).save(sheet)
   e={'pieces':{'1':{'fingerprint':'raw-crop-A','sheet':str(sheet),'sheet_sha256':sha(sheet)}}};history=root/'history.json'
   self.assertTrue(review(e,{},history))
   d={'1':{'fingerprint':'raw-crop-A','sheet_sha256':sha(sheet),'raw_readability':'fail','final_readability':'fail','reference_fit':'pass','observation':'Only one blurred wave.'}}
   self.assertTrue(review(e,d,history));d['1'].update(raw_readability='pass',final_readability='pass')
   self.assertTrue(any('unchanged previously rejected' in x for x in review(e,d,history)))
   e['pieces']['1']['fingerprint']='raw-crop-B';d['1']['fingerprint']='raw-crop-B'
   self.assertFalse(review(e,d,history))
   sheet.write_bytes(b'changed');self.assertTrue(review(e,d,history))
 def test_grading_or_filename_cannot_clear_raw_failure(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);a=root/'source.png';b=root/'renamed.png';cut=root/'cut.png'
   Image.new('RGB',(20,20),'blue').save(a);b.write_bytes(a.read_bytes());Image.new('L',(10,10),255).save(cut)
   l={'source':{'path':str(a)},'source_from_local_affine':[1,0,2,0,1,2],'cut_mask':str(cut),'grading_group':'a'}
   before=fingerprint(l);l['source']['path']=str(b);l['grading_group']='new-grade';self.assertEqual(fingerprint(l),before)
   l['source_from_local_affine'][2]=5;self.assertNotEqual(fingerprint(l),before)

if __name__=='__main__':unittest.main()
