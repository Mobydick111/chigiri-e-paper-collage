import sys,unittest
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from paper_edges import calibrated_fields,render_masks,context_fields,topology,protect_topology_locally
from programmatic_render import load_preset,edge_masks

class HandTornEdgesTest(unittest.TestCase):
 def setUp(self):
  self.cut=np.zeros((160,420),bool);self.cut[20:140,20:400]=True;self.preset=load_preset();self.cfg=self.preset['edge']
 def test_width_has_quiet_runs_and_broad_fiber_exposure(self):
  # Test the unscaled fracture profile; production exposure is independently .35.
  e,w,r=calibrated_fields(self.cut,83,1000,dict(self.cfg,exposure_scale=1.))
  line=w[20,25:395]
  self.assertLess(np.quantile(line,.1),.2)
  self.assertGreater(np.quantile(line,.9),3)
  self.assertGreater(line.max(),5)  # Regression: old 6px thin guard clipped peaks to ~2px.
  self.assertGreater(np.mean(line<.5),.1)
  self.assertGreater(np.mean(line>3),.1)
 def test_outer_boundary_really_changes_and_is_irregular(self):
  record={};p,i=edge_masks(np.uint8(self.cut),83,'paper',self.preset,context={'subject_span_px':1000},record=record)
  a=np.array(p);row=np.argmax(a[:,30:390]>127,axis=0)
  self.assertGreater(np.ptp(row),1)
  self.assertGreater(np.mean(np.abs(np.diff(row))),.15)
  self.assertGreater(np.count_nonzero(self.cut&(a<127)),200)
  self.assertFalse(a[~self.cut].any());self.assertTrue((np.array(i)<=a).all())
  self.assertEqual(topology(a>127),topology(self.cut));self.assertEqual(record['algorithm'],'torn-fiber-v6')
 def test_strength_reduces_only_outer_retreat(self):
  full=context_fields({},[420,160],[0,0,420,160],1000)
  reduced=context_fields({'tear_strength':.4},[420,160],[0,0,420,160],1000)
  _,w,r=calibrated_fields(self.cut,83,1000,self.cfg,full)
  _,w2,r2=calibrated_fields(self.cut,83,1000,self.cfg,reduced)
  np.testing.assert_array_equal(w2,w)
  self.assertLess(r2[self.cut].sum(),r[self.cut].sum()*.6)
  _,w0,r0=calibrated_fields(self.cut,83,1000,self.cfg,{'tear_strength':0})
  np.testing.assert_array_equal(w0,w)
  self.assertFalse(r0.any())
 def test_canvas_wide_accents_keep_quiet_runs(self):
  context=context_fields({'wide_regions':[[0,0,1,1]],
    'contour_accents':[{'at':[.5,.125],'radius_ratio':.5,'extra_ratio':.0012}]},
    [420,160],[0,0,420,160],1000)
  _,base,_=calibrated_fields(self.cut,83,1000,self.cfg)
  _,wide,_=calibrated_fields(self.cut,83,1000,self.cfg,context)
  base_line=base[20,25:395];wide_line=wide[20,25:395]
  quiet=base_line<.2
  self.assertGreater(quiet.mean(),.1)
  np.testing.assert_array_equal(wide_line[quiet],base_line[quiet])
  self.assertGreater(np.quantile(wide_line,.9),np.quantile(base_line,.9)+.5)
  self.assertLess(np.quantile(wide_line,.1),.2)
 def test_frozen_v6_preset_keeps_coupled_width_and_old_accents(self):
  old=dict(self.cfg);old.pop('pulp_model')
  quiet={'tear_strength':.28}
  _,full,_=calibrated_fields(self.cut,83,1000,old)
  _,reduced,_=calibrated_fields(self.cut,83,1000,old,quiet)
  self.assertLess(reduced[self.cut].sum(),full[self.cut].sum()*.4)
  wide=context_fields({'tear_strength':.28,'wide_regions':[[0,0,1,1]]},
    [420,160],[0,0,420,160],1000)
  _,stroked,_=calibrated_fields(self.cut,83,1000,old,wide)
  self.assertGreater(np.quantile(stroked[20,25:395],.1),
                     np.quantile(reduced[20,25:395],.1)+.5)
 def test_rejects_unknown_pulp_model(self):
  with self.assertRaisesRegex(ValueError,'unsupported pulp_model'):
   calibrated_fields(self.cut,83,1000,dict(self.cfg,pulp_model='unknown'))
 def test_body_and_unselected_pixels_stay_exact(self):
  e,w,r=calibrated_fields(self.cut,83,1000,self.cfg);old=np.uint8(self.cut)*255
  p,i,g=render_masks(self.cut,old,old,e,w,r,83,hand_tear=True)
  self.assertTrue(np.array_equal(p[~e],old[~e]));self.assertTrue(np.array_equal(i[~e],old[~e]))
  self.assertTrue((p[40:120,40:380]==255).all());self.assertTrue((i[40:120,40:380]==255).all())
 def test_one_fragile_bridge_does_not_restore_all_other_teeth(self):
  old=np.zeros((80,140),np.uint8);old[10:70,10:60]=255;old[10:70,80:130]=255;old[39:41,55:85]=255
  candidate=old.copy();candidate[38:42,65:75]=0;candidate[10:15,25:35]=0;candidate[10:13,100:108]=0
  fixed=protect_topology_locally(old,candidate)
  self.assertEqual(topology(fixed>127),topology(old>127))
  self.assertFalse(fixed[10:15,25:35].any());self.assertFalse(fixed[10:13,100:108].any())
  self.assertFalse(np.array_equal(old,fixed))
 def test_repeatable_without_uniform_period(self):
  a=edge_masks(np.uint8(self.cut),83,'paper',self.preset,context={'subject_span_px':1000})
  b=edge_masks(np.uint8(self.cut),83,'paper',self.preset,context={'subject_span_px':1000})
  self.assertEqual([x.tobytes() for x in a],[x.tobytes() for x in b])
  _,w,r=calibrated_fields(self.cut,83,1000,self.cfg)
  self.assertGreater(len(np.unique(np.round(r[20,25:395],1))),15)

if __name__=='__main__':unittest.main()
