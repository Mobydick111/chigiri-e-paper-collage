"""Observable material, coverage, replay and local-control invariants."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
import cv2
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from programmatic_render import edge_masks,load_preset,LEGACY_PRESET_PATH
from assembly_core import _assembly_preset,_run_preset_path
from coupled_edges import region_fields


class CoupledEdgesTest(unittest.TestCase):
    def setUp(self):
        self.mask=np.zeros((100,180),np.uint8)
        self.mask[15:85,15:165]=1
        self.preset=load_preset(LEGACY_PRESET_PATH.with_name('accepted-paper-v4.json'))

    def render(self,**kwargs):
        return tuple(map(np.asarray,edge_masks(self.mask,24079,'new-material',self.preset,**kwargs)))

    def test_wide_core_tracks_contour_and_has_no_expansion(self):
        quiet,qi=self.render(context={'lower_alpha':np.ones(self.mask.shape)})
        record={}
        wide,wi=self.render(context={'lower_alpha':np.ones(self.mask.shape),'wide_regions':np.ones(self.mask.shape)},record=record)
        self.assertGreater(np.count_nonzero(wide<quiet),100)
        self.assertGreater(np.sum(wide.astype(float)-wi),np.sum(quiet.astype(float)-qi))
        self.assertFalse(wide[self.mask==0].any())
        self.assertTrue((wi<=wide).all())
        self.assertTrue((wi[25:75,25:155]==255).all())
        self.assertLessEqual(record['max_core_width_px'],self.preset['edge']['max_white_core_px'])
        self.assertEqual(record['multiplier_source'],'generic_default')

    def test_unsupported_and_protected_paper_stays_whole(self):
        for context in ({'lower_alpha':np.zeros(self.mask.shape)},
                        {'lower_alpha':np.ones(self.mask.shape),'protected_regions':np.ones(self.mask.shape)}):
            context['wide_regions']=np.ones(self.mask.shape)
            paper,ink=self.render(context=context)
            self.assertTrue(np.array_equal(paper,self.mask*255))
            self.assertTrue((ink<=paper).all())

    def test_opacity_does_not_resample_geometry_or_exposure(self):
        before={};after={}
        self.render(record=before)
        self.preset['edge']['fiber']['minimum_opacity']=.85
        self.preset['edge']['fiber']['depth_px']=.7
        self.render(record=after)
        for key in ('max_core_width_px','max_contour_retreat_px'):
            self.assertEqual(before[key],after[key])

    def test_width_cap_applies_after_family_multiplier(self):
        self.preset['edge']['family_width_multipliers']['new-material']=30
        for scale in (.75,1,1.34):
            record={}
            p,i=self.render(spatial_scale=scale,record=record)
            p2,i2=self.render(spatial_scale=scale)
            self.assertTrue(np.array_equal(p,p2));self.assertTrue(np.array_equal(i,i2))
            self.assertLessEqual(record['max_core_width_px'],3.6*scale+1e-6)

    def test_local_regions_use_canvas_coordinates_and_validate(self):
        fields=region_fields({'wide_regions':[[.2,.3,.4,.2]],'protected_regions':[[.3,.3,.1,.1]]},[200,100],[20,10,180,90],1)
        self.assertEqual(fields['wide_regions'].shape,(80,160))
        self.assertEqual(fields['wide_regions'][30,60],1)
        self.assertEqual(fields['wide_regions'][0,0],0)
        self.assertEqual(fields['protected_regions'][25,45],1)
        for bad in ({'wide_regions':[[.8,0,.5,.2]]},{'width':3},{'protected_regions':[[float('nan'),0,.1,.1]]}):
            with self.assertRaises(ValueError):region_fields(bad,[200,100],[0,0,100,100],1)

    def test_narrow_connector_and_hole_survive(self):
        self.mask[:]=0
        self.mask[15:75,15:70]=1;self.mask[15:75,110:165]=1
        self.mask[44:47,65:115]=1;self.mask[30:50,30:50]=0
        p,i=self.render(context={'lower_alpha':np.ones(self.mask.shape),'wide_regions':np.ones(self.mask.shape)})
        self.assertEqual(cv2.connectedComponents(np.uint8(p>127))[0],2)
        self.assertFalse(p[30:50,30:50].any())
        self.assertTrue((p[44:47,75:105]==255).all())

    def test_legacy_masks_match_pre_change_pixel_hashes(self):
        # Captured before introducing the v4 dispatch; no external test assets.
        expected = {'1': ['7b493ace4b05f2d1fefc9741849b4ee6a20eb74df8c042f058a0db1947a6fc2c', 'e582213ae792fa8378f39f4e1cad36af0f052240eb74596d5488419e87693c87'], '2': ['5ad9aac6727ae80898dd92d77af3917d4fc2e19bcfc0c4b4e8b5bd614fa37efe', 'c0db281e63f6d0501e7fa262405befa6e95c82c2948223c17776a7189749acef'], '3': ['78961b3d67ffd968aeab0feed56f13568a60d8929e3f13c8b92e54bf9bf9c52d', 'eb638dde3d28abc94c729d817a5232a057ea2fd04116b7972b9e59f795382721']}
        mask=np.zeros((120,180),np.uint8);mask[15:105,12:168]=1;mask[48:65,62:89]=0
        for version,hashes in expected.items():
            preset=load_preset(LEGACY_PRESET_PATH.with_name(f'accepted-paper-v{version}.json'))
            images=edge_masks(mask,24079,'olive',preset)
            self.assertEqual([hashlib.sha256(im.tobytes()).hexdigest() for im in images],hashes)

    def test_replay_uses_snapshot_and_legacy_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            preset,source=_assembly_preset(root,{},{});self.assertEqual(preset['name'],'accepted-paper-v3')
            self.assertEqual(source,'legacy_v3_fallback')
            run={'render_preset_default':'accepted-paper-v4.json'}
            self.assertEqual(_assembly_preset(root,run,{})[0]['name'],'accepted-paper-v4')
            (root/'programmatic').mkdir()
            saved=load_preset(LEGACY_PRESET_PATH);saved['edge']['fiber']['depth_px']=.7
            (root/'programmatic/render-preset.json').write_text(json.dumps(saved))
            self.assertEqual(_assembly_preset(root,run,{})[0]['edge']['fiber']['depth_px'],.7)
            self.assertEqual(_assembly_preset(root,run,{'preset':str(LEGACY_PRESET_PATH)})[1],'piece_plan')
            self.assertEqual(_run_preset_path({}),LEGACY_PRESET_PATH)


if __name__=='__main__':unittest.main()
