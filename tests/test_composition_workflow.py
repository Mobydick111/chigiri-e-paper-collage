"""Frozen composition requests, independent reviews, and preset SUPPORT integrity."""
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import joint_workflow as j
from assembly_core import _compose
from composition_integrity import preset_background_report
from delivery_framing import place


class PresetBackgroundIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        paper=Image.new('RGB',(40,60),'#e8dfca');ImageDraw.Draw(paper).line((0,0,39,59),fill='#ac9879')
        paper.save(self.root/'preset.png')
        self.support=j.asset(self.root/'preset.png')
        Image.new('RGBA',(10,10),(40,80,20,255)).save(self.root/'piece.png')
        Image.new('RGBA',(14,14),(0,0,0,25)).save(self.root/'shadow.png')
        self.assembly={'canvas':[80,60],'support':self.support,'stamp':None,'layers':[{
            'id':'1','z':0,'destination_xy':[20,20],'piece':str(self.root/'piece.png'),
            'shadow':{'file':str(self.root/'shadow.png'),'destination_xy':[18,18]}}]}

    def test_only_actual_paper_and_shadow_pixels_are_excluded(self):
        final,subject,_,_=_compose(self.assembly)
        report=preset_background_report(self.assembly,self.support,final,subject)
        self.assertEqual(report['status'],'PASS')
        self.assertEqual(report['untouched_background_pixels'],80*60-14*14)
        self.assertEqual(report['paper_shadow_and_stamp_bbox'],[18,18,32,32])
        self.assertEqual(report['changed_pixels_outside_paper_and_shadow'],0)

    def test_background_recolor_or_bound_file_mutation_fails(self):
        final,subject,_,_=_compose(self.assembly);ImageDraw.Draw(final).point((0,0),fill='red')
        self.assertEqual(preset_background_report(self.assembly,self.support,final,subject)['status'],'FAIL')
        Image.new('RGB',(40,60),'red').save(self.root/'preset.png')
        self.assertEqual(preset_background_report(self.assembly,self.support,final,subject)['status'],'FAIL')

    def test_no_preset_background_remaining_cannot_pass(self):
        final,_,_,_=_compose(self.assembly)
        report=preset_background_report(self.assembly,self.support,final,Image.new('RGBA',(80,60),(0,0,0,255)))
        self.assertEqual(report['status'],'FAIL')
        self.assertEqual(report['untouched_background_pixels'],0)

    def test_wide_input_keeps_equal_scale_and_gains_outer_paper(self):
        mask_path = self.root / 'wide-mask.png'
        mask = Image.new('L', (1774, 887))
        ImageDraw.Draw(mask).rectangle((10, 40, 1759, 849), fill=255)
        mask.save(mask_path)
        plan = dict(canvas=list(mask.size), subject_mask=mask_path)
        delivery = place(self.assembly, plan, 'landscape')
        left, top, right, bottom = delivery['placement']['delivery_bounds']
        self.assertEqual(delivery['canvas'], [1536, 1024])
        self.assertAlmostEqual((right - left) / (bottom - top), 1750 / 810)
        self.assertAlmostEqual(left, 1536 - right)
        self.assertAlmostEqual(top, 1024 - bottom)
        self.assertAlmostEqual((right - left) / 1536, .68)
        with self.assertRaisesRegex(ValueError, 'would crop'):
            place(delivery, plan, 'landscape', scale=1)


if __name__=='__main__':unittest.main()
