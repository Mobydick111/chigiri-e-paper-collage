"""Texture preservation and honest rejection of impossible grading targets."""
import sys
import unittest
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from programmatic_render import apply_grade,bounded_grade_profile,grade_diagnostics,grade_photos,load_preset


class BoundedGradingTest(unittest.TestCase):
    def test_identity_grade_keeps_saturated_native_rgb_without_clipping(self):
        pixels=np.array([[[255,30,0],[221,0,120],[0,255,40],[250,190,0]],
                         [[250,20,2],[219,3,118],[4,247,42],[248,188,2]]],dtype=np.uint8)
        image=Image.fromarray(pixels)
        lab=cv2.cvtColor(pixels,cv2.COLOR_RGB2LAB).reshape(-1,3)
        profile=bounded_grade_profile(lab,[np.median(lab,axis=0)],
                                      {'luminance_contrast_mode':'preserve_source'})
        graded=apply_grade(image,profile)
        self.assertTrue(np.array_equal(pixels,np.asarray(graded)))
        report=grade_diagnostics(image,graded,np.ones(pixels.shape[:2],bool),profile)
        self.assertEqual(report['new_rgb_saturation_fraction'],0.)
        self.assertEqual(report['issues'],[])

    def image(self):
        y,x=np.indices((64,64));a=np.uint8(130+20*np.sin(x*2)+10*np.sin(y*.7))
        return Image.fromarray(np.stack([a,a,a],axis=2))

    def test_text_edges_do_not_get_unbounded_contrast(self):
        image=self.image();lab=cv2.cvtColor(np.array(image),cv2.COLOR_RGB2LAB)
        target=lab.copy();target[:,:,0]=np.uint8(np.clip((target[:,:,0].astype(float)-128)*3+140,0,255))
        profile=bounded_grade_profile(lab,target)
        graded=apply_grade(image,profile);core=np.zeros((64,64),bool);core[4:-4,4:-4]=1
        report=grade_diagnostics(image,graded,core,profile)
        self.assertLessEqual(profile['luminance_gain'],1.25)
        self.assertGreater(report['texture_ratio'],.8)
        self.assertLess(report['texture_ratio'],1.4)
        self.assertFalse(report['issues'])

    def test_clipping_is_rejected_instead_of_synthesizing_texture(self):
        # Highlights can clip even when the median stays within 16 L*.
        image=Image.new('RGB',(64,64),(205,205,205))
        image.paste((242,242,242),(0,0,64,16))
        lab=cv2.cvtColor(np.array(image),cv2.COLOR_RGB2LAB)
        target=np.tile([254,128,128],(len(lab.reshape(-1,3)),1))
        profile=bounded_grade_profile(lab,target);graded=apply_grade(image,profile)
        report=grade_diagnostics(image,graded,np.ones((64,64),bool),profile)
        self.assertEqual(report['status'],'REJECT_SOURCE')
        self.assertGreater(report['new_clipping_fraction'],.02)

    def test_rgb_gamut_clipping_is_detected_even_with_valid_lab_values(self):
        # Dark grey still loses the blue channel within the 20-unit shift bound.
        image=Image.new('RGB',(32,32),(18,18,18));lab=cv2.cvtColor(np.array(image),cv2.COLOR_RGB2LAB)
        profile=bounded_grade_profile(lab,np.tile([32,220,220],(1024,1)))
        report=grade_diagnostics(image,apply_grade(image,profile),np.ones((32,32),bool),profile)
        self.assertEqual(report['new_clipping_fraction'],0)
        self.assertGreater(report['new_rgb_saturation_fraction'],.02)
        self.assertEqual(report['status'],'REJECT_SOURCE')

    def test_quiet_real_material_is_not_rejected_for_low_variance(self):
        image=Image.new('RGB',(32,32),(140,141,139));lab=cv2.cvtColor(np.array(image),cv2.COLOR_RGB2LAB)
        profile=bounded_grade_profile(lab,np.tile([175,128,128],(1024,1)))
        report=grade_diagnostics(image,apply_grade(image,profile),np.ones((32,32)),profile)
        self.assertIsNone(report['texture_ratio']);self.assertFalse(report['issues'])
        self.assertLessEqual(abs(report['graded_lab_median'][0]-175),2)

    def test_explicit_material_chroma_cap_is_kept(self):
        image=self.image();ref=image.copy();preset=load_preset();preset['lab']['algorithm']='bounded-median-v1'
        preset['lab']['family_chroma_caps']={'stone':.55}
        _,profiles=grade_photos({'1':image},{'1':np.ones((64,64))},{'1':[0,0,64,64]},
                                {'1':'stone'},ref,preset)
        self.assertEqual(profiles['stone']['chroma_scale'],[.55,.55])

    def test_group_grade_limits_each_member_even_when_group_median_is_unchanged(self):
        textures={k:Image.new('RGB',(16,16),color) for k,color in
                  [('a',(200,80,80)),('b',(50,160,160))]}
        reference=Image.new('RGB',(32,16))
        for i,im in enumerate(textures.values()): reference.paste(im,(16*i,0))
        preset=load_preset()
        preset['lab'].update(algorithm='bounded-median-v1',family_chroma_caps={'paper':.1})
        _,profiles=grade_photos(textures,{k:np.ones((16,16)) for k in textures},
                                {'a':[0,0,16,16],'b':[16,0,32,16]},
                                {'a':'paper','b':'paper'},reference,preset)
        profile=profiles['paper']
        self.assertEqual(profile['target_lab_median'],profile['source_lab_median'])
        self.assertGreater(profile['grading_strength'],0)
        self.assertLess(profile['grading_strength'],1)
        self.assertAlmostEqual(profile['chroma_scale'][0],1-.9*profile['grading_strength'])
        for report in profile['piece_diagnostics'].values():
            self.assertLessEqual(report['median_chroma_shift_magnitude'],20)
            self.assertFalse(report['issues'])

    def test_new_algorithm_is_opt_in_and_retains_separate_roles(self):
        image=self.image();textures={'a':image,'b':image};masks={k:np.ones((64,64)) for k in textures}
        boxes={'a':[0,0,64,64],'b':[64,0,128,64]};families={k:'paper' for k in textures}
        ref=Image.new('RGB',(128,64),(220,220,220));ref.paste((100,100,100),(64,0,128,64))
        preset=load_preset();_,old=grade_photos(textures,masks,boxes,families,ref,preset,grading_groups={'a':'light','b':'dark'})
        preset['lab']['algorithm']='bounded-median-v1'
        result,new=grade_photos(textures,masks,boxes,families,ref,preset,grading_groups={'a':'light','b':'dark'})
        self.assertNotIn('algorithm',old['light']);self.assertEqual(new['light']['algorithm'],'bounded-median-v1')
        self.assertGreater(np.asarray(result['a']).mean()-np.asarray(result['b']).mean(),60)
        for key,role in [('a','light'),('b','dark')]:
            shift=new[role]['piece_diagnostics'][key]['median_luminance_shift']
            self.assertLessEqual(abs(shift)*100/255,16)
        self.assertIn('a',new['light']['piece_diagnostics'])
        with self.assertRaisesRegex(ValueError,'0.8, 1.25'):
            bounded_grade_profile(np.zeros((3,3)),np.ones((3,3)),{'luminance_gain_bounds':[.2,4.]})

if __name__=='__main__':unittest.main()
