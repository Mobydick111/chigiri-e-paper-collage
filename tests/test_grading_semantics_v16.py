"""Selection colours cannot silently flatten v16 material grading."""
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from guide_spec import guide_lines,make_guide_spec
from material_candidates import grading_targets
from programmatic_render import bounded_grade_profile,apply_grade,grade_diagnostics


class GradingSemanticsV16Test(unittest.TestCase):
    def setUp(self):
        self.cfg={'grading_semantics_version':2}
        x=np.indices((24,24))[1]
        gray=np.uint8(110+(x%12)*3)
        self.rgb=np.stack([gray]*3,axis=-1)
        self.core=np.ones((24,24),bool)
        self.source=cv2.cvtColor(self.rgb,cv2.COLOR_RGB2LAB).reshape(-1,3)

    def test_selection_target_is_ranking_only_including_legacy_alias(self):
        _,samples,cfg,_=grading_targets(self.rgb,self.core,{},self.cfg)
        base=bounded_grade_profile(self.source,samples,cfg)
        for name in ('selection_target_lab','target_lab'):
            target,other,fit,_=grading_targets(self.rgb,self.core,{name:[90,100,155]},self.cfg)
            self.assertEqual(target.tolist(),[90,100,155])
            self.assertTrue(np.array_equal(samples,other))
            self.assertEqual(base,bounded_grade_profile(self.source,other,fit))

    def test_explicit_median_preserves_contrast_and_requires_reason(self):
        intent={'mode':'palette_median','lab':[150,128,128],'reason':'lift this face into the light group'}
        _,samples,cfg,report=grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg)
        profile=bounded_grade_profile(self.source,samples,cfg)
        self.assertEqual(profile['luminance_gain'],1.)
        self.assertEqual(profile['target_lab_median'],[150,128,128])
        self.assertEqual(report['intent'],intent)
        del intent['reason']
        with self.assertRaisesRegex(ValueError,'requires a reason'):
            grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg)

    def test_reference_flatness_is_a_real_distribution_not_palette_bug(self):
        flat=np.full_like(self.rgb,140)
        _,samples,cfg,_=grading_targets(flat,self.core,{},self.cfg)
        profile=bounded_grade_profile(self.source,samples,cfg)
        self.assertEqual(profile['luminance_gain'],.8)
        self.assertEqual(profile['luminance_contrast_mode'],'target_distribution')

    def test_palette_can_explicitly_keep_reference_spread(self):
        intent={'mode':'palette_median','lab':[150,128,128],
                'contrast_policy':'reference_distribution','reason':'warmer median with the same surface relief'}
        _,samples,cfg,_=grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg)
        profile=bounded_grade_profile(self.source,samples,cfg)
        self.assertEqual(profile['luminance_gain'],1.)

    def test_guide_and_aa_excluded_without_contaminated_fallback(self):
        rgb=self.rgb.copy();rgb[:,10:12]=[255,0,0];spec=make_guide_spec('red')
        exclusion=cv2.dilate(np.uint8(guide_lines(rgb,spec)),np.ones((3,3),np.uint8))>0
        _,samples,_,report=grading_targets(rgb,self.core,{},self.cfg,reference_exclusion=exclusion)
        expected=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB)[~exclusion]
        self.assertTrue(np.array_equal(samples,expected))
        self.assertEqual(report['excluded_interior_pixels'],int(exclusion.sum()))
        with self.assertRaisesRegex(ValueError,'no clean reference interior'):
            grading_targets(rgb,self.core,{},self.cfg,reference_exclusion=self.core)

    def test_v15_explicit_target_keeps_its_original_distribution_semantics(self):
        _,samples,cfg,_=grading_targets(self.rgb,self.core,{'target_lab':[150,128,128]},{})
        self.assertEqual(bounded_grade_profile(self.source,samples,cfg)['luminance_gain'],.8)

    def test_explicit_palette_can_handle_tiny_part_without_guide_samples(self):
        intent={'mode':'palette_median','lab':[80,128,128],
                'reason':'Tiny pupil uses the reviewed dark art-group median.'}
        target,samples,cfg,report=grading_targets(self.rgb,self.core,{'grading_target':intent},
                                                self.cfg,reference_exclusion=self.core)
        self.assertEqual(target.tolist(),[80,128,128])
        self.assertEqual(report['reference_sample_pixels'],0)
        self.assertIsNone(report['reference_lab_median'])
        self.assertTrue(report['reference_sample_fallback'])
        self.assertEqual(bounded_grade_profile(self.source,samples,cfg)['luminance_gain'],1.)
        intent['contrast_policy']='reference_distribution'
        with self.assertRaisesRegex(ValueError,'no clean reference interior'):
            grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg,
                            reference_exclusion=self.core)

    def test_preserve_source_cannot_silently_clamp_away_from_one(self):
        for bounds in ([.8,.9],[1.1,1.25]):
            with self.assertRaisesRegex(ValueError,'containing 1.0'):
                bounded_grade_profile(self.source,[[150,128,128]],
                                      {'luminance_contrast_mode':'preserve_source',
                                       'luminance_gain_bounds':bounds})

    def test_zero_strength_keeps_native_colour_exactly(self):
        rgb=np.zeros((24,24,3),np.uint8);rgb[...,0]=200;rgb[...,1]=np.uint8(40+np.indices((24,24))[1]*4);rgb[...,2]=30
        source=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB).reshape(-1,3)
        for mode in ({'mode':'reference_distribution'},{'mode':'palette_median','lab':[150,128,128]}):
            intent=dict(mode,strength=0,reason='black-and-white photo keeps its own visual system')
            _,samples,cfg,_=grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg)
            profile=bounded_grade_profile(source,samples,cfg)
            self.assertEqual(profile['grading_strength'],0.)
            image=Image.fromarray(rgb)
            self.assertTrue(np.array_equal(np.asarray(apply_grade(image,profile)),rgb))

    def test_partial_strength_moves_part_of_the_way(self):
        intent={'mode':'palette_median','lab':[150,150,110],'strength':.25,'reason':'keep most of the print colour'}
        _,samples,cfg,_=grading_targets(self.rgb,self.core,{'grading_target':intent},self.cfg)
        profile=bounded_grade_profile(self.source,samples,cfg)
        native=np.median(self.source,axis=0)
        expected=native+.25*(np.asarray(intent['lab'])-native)
        self.assertEqual(profile['grading_strength'],.25)
        self.assertTrue(np.allclose(profile['target_lab_median'],expected))
        flat=np.full_like(self.rgb,140)
        _,samples,cfg,_=grading_targets(flat,self.core,{'grading_target':{'mode':'reference_distribution','strength':.5,'reason':'half'}},self.cfg)
        self.assertAlmostEqual(bounded_grade_profile(self.source,samples,cfg)['luminance_gain'],.9)

    def test_full_strength_profile_is_unchanged(self):
        _,samples,cfg,_=grading_targets(self.rgb,self.core,{},self.cfg)
        _,explicit,cfg1,_=grading_targets(self.rgb,self.core,{'grading_target':{'mode':'reference_distribution','strength':1}},self.cfg)
        base=bounded_grade_profile(self.source,samples,cfg)
        self.assertNotIn('grading_strength',base)
        self.assertEqual(base,bounded_grade_profile(self.source,explicit,cfg1))

    def test_strength_is_validated_and_partial_needs_reason(self):
        for bad in (-.1,1.5,'half',True,float('nan')):
            with self.assertRaisesRegex(ValueError,'strength must be'):
                grading_targets(self.rgb,self.core,{'grading_target':{'mode':'reference_distribution','strength':bad,'reason':'x'}},self.cfg)
        with self.assertRaisesRegex(ValueError,'requires a reason'):
            grading_targets(self.rgb,self.core,{'grading_target':{'mode':'reference_distribution','strength':.5}},self.cfg)

    def test_crab_shell_chroma_limit_scales_the_whole_grade(self):
        source=np.tile([132,130,127],(24,24,1)).astype(np.uint8)
        requested=.64
        profile=bounded_grade_profile(source,[[152,161,176]],{'grading_strength':requested})
        strength=profile['grading_strength']
        self.assertEqual(profile['requested_grading_strength'],requested)
        self.assertAlmostEqual(strength,20/np.hypot(31,49))
        self.assertTrue(np.allclose(profile['target_lab_median'],
                                    np.array([132,130,127])+strength*np.array([20,31,49])))
        self.assertAlmostEqual(profile['luminance_gain'],1.-.2*strength)

    def test_crab_piece_22_reduces_requested_strength_before_render(self):
        source=np.tile([87,133,132],(24,24,1)).astype(np.uint8)
        profile=bounded_grade_profile(source,[[152,161,176]],{'grading_strength':.64})
        self.assertEqual(profile['requested_grading_strength'],.64)
        self.assertLessEqual(profile['grading_strength'],20/np.hypot(28,44))
        self.assertGreater(profile['grading_strength'],.34)
        self.assertLessEqual(np.linalg.norm(np.subtract(profile['target_lab_median'][1:],[133,132])),20.)

    def test_actual_shift_after_quantization_in_both_directions(self):
        raw=Image.new('RGB',(24,24),(128,128,128))
        source=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2LAB)
        for target in ([0,128,128],[255,128,128],[137,78,78],[137,185,207]):
            with self.subTest(target=target):
                profile=bounded_grade_profile(source,[target],{'luminance_contrast_mode':'preserve_source'})
                graded=apply_grade(raw,profile)
                out=cv2.cvtColor(np.asarray(graded),cv2.COLOR_RGB2LAB)
                shift=np.median(out[self.core],axis=0)-np.median(source[self.core],axis=0)
                self.assertLessEqual(abs(shift[0])*100/255,16)
                self.assertLessEqual(np.hypot(*shift[1:]),20)
                if target[0]==137:
                    self.assertGreater(np.hypot(*shift[1:]),18)
                else:
                    self.assertGreater(abs(shift[0])*100/255,15)
                report=grade_diagnostics(raw,graded,self.core,profile)
                self.assertFalse(report['issues'])

    def test_frozen_out_of_bounds_grade_cannot_pass_diagnostics(self):
        raw=Image.new('RGB',(24,24),(128,128,128))
        source=cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2LAB)
        profile=bounded_grade_profile(source,source)
        for color in [(200,200,200),(180,90,90)]:
            report=grade_diagnostics(raw,Image.new('RGB',raw.size,color),self.core,profile)
            self.assertTrue(any('shift' in issue for issue in report['issues']))
            self.assertEqual(report['status'],'REJECT_SOURCE')


if __name__=='__main__':unittest.main()
