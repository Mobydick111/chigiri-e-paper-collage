"""Visible minification behavior, native detail budgets and bound sampling."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from programmatic_render import sample_source, sampling_support_radius
from material_candidates import (index_sources, native_density, source_resolution,
                                 conservative_footprint, search_candidates,
                                 texture_features, _candidate_score, _translation_grid,
                                 _photo_bonus, _photo_fraction, _photo_scales, _photo_colour)


class SamplingClarityTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        y,x=np.indices((300,300))
        # Fine marks should integrate; the broad, recognizable form must remain.
        v=np.uint8(127+80*np.sin(x*2.6)+30*np.sin(y*.035))
        self.image=Image.fromarray(np.stack([v]*3,axis=2))
        self.path=self.root/'parent.png';self.image.save(self.path)
        self.record={'id':'a','source_id':'photo-a','path':str(self.path),
                     'original_path':str(self.path),'source_bbox':[0,0,1,1],
                     'original_sha256':hashlib.sha256(self.path.read_bytes()).hexdigest()}

    def test_area_filter_removes_aliasing_but_preserves_broad_structure(self):
        affine=[4.1,0,40,0,4.1,40]
        old=np.asarray(sample_source(self.image,(40,40),affine))[:,:,0].astype(float)
        new=np.asarray(sample_source(self.image,(40,40),affine,'area-lanczos-v1'))[:,:,0].astype(float)
        fine=lambda a:np.std(a-a.mean(axis=1,keepdims=True))
        self.assertGreater(fine(old),30)
        self.assertLess(fine(new),1)
        self.assertGreater(np.std(new.mean(axis=1)),15)
        self.assertLess(abs(np.std(new.mean(axis=1))-np.std(old.mean(axis=1))),1)

    def test_legacy_pixels_and_unminified_new_pixels_are_unchanged(self):
        for affine in ([1,0,40,0,1,40],[2.5,0,40,0,2.5,40]):
            expected=self.image.transform((40,40),Image.Transform.AFFINE,affine,Image.Resampling.BICUBIC)
            np.testing.assert_array_equal(sample_source(self.image,(40,40),affine),expected)
        np.testing.assert_array_equal(sample_source(self.image,(40,40),[1,0,40,0,1,40]),
                                      sample_source(self.image,(40,40),[1,0,40,0,1,40],'area-lanczos-v1'))

    def test_rotated_sampling_is_independent_of_asset_box(self):
        theta=.3;scale=2.3
        matrix=np.array([[scale*np.cos(theta),-scale*np.sin(theta),80],
                         [scale*np.sin(theta),scale*np.cos(theta),40]])
        full=sample_source(self.image,(50,50),matrix,'area-lanczos-v1')
        local=matrix.copy();local[:,2]+=matrix[:,:2]@np.array([10,12])
        part=sample_source(self.image,(20,18),local,'area-lanczos-v1')
        np.testing.assert_array_equal(part,full.crop((10,12,30,30)))

    def test_new_filter_reserves_its_real_source_support(self):
        index=index_sources({'a':self.record})['a'];cut=np.ones((10,10),np.uint8)
        affine=[2,0,5,0,2,5]
        conservative_footprint(index,cut,affine)
        with self.assertRaisesRegex(ValueError,'outside crop'):
            conservative_footprint(index,cut,affine,'area-lanczos-v1')
        self.assertGreater(sampling_support_radius(affine,'area-lanczos-v1'),
                           sampling_support_radius(affine))

    def test_validity_mask_excludes_background_and_filter_contamination(self):
        valid=np.zeros((300,300),np.uint8);valid[20:180,20:180]=255
        path=self.root/'valid.png';Image.fromarray(valid).save(path)
        entry=index_sources({'a':self.record},{'a':{'valid_mask':str(path)}})['a']
        cut=np.ones((10,10),np.uint8)
        conservative_footprint(entry,cut,[2,0,60,0,2,60],'area-lanczos-v1')
        with self.assertRaisesRegex(ValueError,'leaves the valid material mask'):
            conservative_footprint(entry,cut,[2,0,24,0,2,24],'area-lanczos-v1')
        self.assertEqual(entry['validity_policy'],'full_filter_support')
        self.assertEqual(entry['valid_mask']['sha256'],hashlib.sha256(path.read_bytes()).hexdigest())

    def test_original_path_does_not_certify_an_original_file(self):
        with self.assertRaisesRegex(ValueError,'file_kind is required'):
            index_sources({'a':self.record},require_resolution_metadata=True)
        bad=dict(self.record,source_resolution={'file_kind':'original','original_size':[1200,1200]})
        with self.assertRaisesRegex(ValueError,'declared original dimensions'):
            source_resolution(bad)
        thumb=dict(self.record,source_resolution={'file_kind':'provider_thumbnail','original_size':[1200,1200]})
        entry=index_sources({'a':thumb},require_resolution_metadata=True)['a']
        self.assertIn('provider derivative',entry['source_resolution']['warning'])
        self.assertEqual(native_density(entry,[1,0,20,0,1,20]),1.)

    def test_upstream_preview_detail_cannot_be_restored_by_upscaling(self):
        record=dict(self.record,source_resolution={'file_kind':'preview','detail_size':[100,100]})
        entry=index_sources({'a':record},require_resolution_metadata=True)['a']
        self.assertAlmostEqual(native_density(entry,[1,0,20,0,1,20]),1/3)
        self.assertEqual(native_density(entry,[3,0,20,0,3,20]),1.)
        invalid=dict(self.record,source_resolution={'file_kind':'preview','detail_size':[900,900]})
        with self.assertRaisesRegex(ValueError,'cannot invent pixels'):
            index_sources({'a':invalid})

    def test_enhanced_parent_uses_documented_pre_enhancement_detail_limit(self):
        record=dict(self.record,source_resolution={'file_kind':'provider_thumbnail',
                     'detail_size':[240,240],'pre_enhancement_size':[90,120]})
        entry=index_sources({'a':record},require_resolution_metadata=True)['a']
        self.assertEqual(entry['source_resolution']['detail_size'],[90,120])
        self.assertAlmostEqual(native_density(entry,[1,0,20,0,1,20]),.3)

    def test_candidate_sampling_replays_exactly_and_reports_detail(self):
        record=dict(self.record,source_resolution={'file_kind':'original','original_size':[300,300]})
        index=index_sources({'a':record},require_resolution_metadata=True)
        cut=np.ones((18,18),np.uint8)
        choices=search_candidates({'id':'1','material_family':'paper'},cut,cut,[0,0,18,18],
            Image.new('RGB',(18,18),(127,127,127)),index,{'texture_class':'photo','sampling_scales':[2.]},
            config={'sampling_algorithm':'area-lanczos-v1','clarity_policy':'coherent-features-v1',
                    'rotations':[0.],'grid_steps':3,'max_exact_proposals':8})
        self.assertTrue(choices)
        for candidate in choices:
            self.assertEqual(candidate['sampling_algorithm'],'area-lanczos-v1')
            self.assertEqual(candidate['source_resolution']['file_kind'],'original')
            self.assertIn('structure_contrast',candidate['features'])
            np.testing.assert_array_equal(candidate['_raw'],sample_source(self.image,(18,18),
                candidate['source_from_local_affine'],candidate['sampling_algorithm']))

    def test_photo_scout_allows_wider_windows_but_packing_positions_stay_exact(self):
        index=index_sources({'a':self.record})
        cut=np.ones((18,18),bool)
        args=({'id':'1','material_family':'paper'},cut,cut,[0,0,18,18],
              Image.new('RGB',(18,18),(127,127,127)),index)
        hints=[dict(source_crop_id='a',scale=1.,rotation_degrees=0.,x=104.,y=85.)]
        role=dict(texture_class='photo',candidate_positions=hints,sampling_scales=[1.,2.])
        cfg=dict(sampling_algorithm='area-lanczos-v1',clarity_policy='coherent-features-v1',
                 rotations=[0.],grid_steps=3,max_exact_proposals=8)
        stats={}
        pool=search_candidates(*args,role,config=cfg,diagnostics=stats)
        self.assertEqual({row['scale'] for row in pool},{1.,2.})
        self.assertLessEqual(stats['exact_proposals_checked'],8)
        for row in pool:
            self.assertAlmostEqual(row['features']['visible_source_fraction'],
                                   (18*row['scale']/300)**2)
        exact,=search_candidates(*args,role,config=cfg,positions=hints)
        self.assertEqual(exact['source_from_local_affine'],[1.,0.,104.,0.,1.,85.])
        quiet,=search_candidates(*args,dict(role,texture_class='quiet'),config=cfg)
        self.assertEqual(quiet['source_from_local_affine'],exact['source_from_local_affine'])
        self.assertNotIn('photo_bonus',quiet['features'])

    def test_photo_scales_account_for_original_fraction_and_filter_work(self):
        entry=dict(source=dict(source_bbox=[.2,.3,.5,.5]),effective_size=[2000,1500])
        self.assertAlmostEqual(_photo_fraction(entry,100,3),900/12_000_000)
        self.assertEqual(_photo_scales(entry,(15,15),100)[-1],12.)
        self.assertEqual(_photo_scales(entry,(110,110),10000)[-1],3.)
        self.assertEqual(_photo_scales(entry,(250,250),100)[-1],3.)

    def test_photo_context_needs_coherent_detail_after_grading_and_a_colour_fit(self):
        features=dict(structure_contrast=10.,fine_to_structure_ratio=.75)
        grade=dict(graded_luma_std=12.,graded_highpass_mean=3.)
        wide=_photo_bonus(features,grade,.0025,0)
        self.assertGreater(wide,_photo_bonus(features,grade,.0001,0))
        self.assertGreater(wide,_photo_bonus(dict(features,fine_to_structure_ratio=6.),grade,.0025,0))
        self.assertEqual(wide,_photo_bonus(features,grade,.2,0))
        self.assertEqual(_photo_bonus(features,grade,.0025,12),0.)
        self.assertEqual(_photo_bonus(features,dict(grade,graded_highpass_mean=0),.0025,0),0.)

    def test_connected_foreign_colour_is_visible_even_with_perfect_median(self):
        ink=np.full((20,20,3),128,np.uint8)
        visible=np.ones((20,20),bool)
        fit=dict(intended_lab8=[137,128,128],requested_strength=1.,delta_e76=0.)
        ink[:4,:10]=[180,45,30]
        result=_photo_colour(ink,visible,fit,18.)
        self.assertEqual(result['largest_off_palette_fraction'],.1)
        self.assertGreater(result['photo_colour_risk'],1.)
        self.assertEqual(_photo_colour(ink,visible,fit,150.)['photo_colour_risk'],0.)
        visible[:4]=False
        self.assertEqual(_photo_colour(ink,visible,fit,18.)['photo_colour_risk'],0.)
        self.assertGreater(_photo_colour(ink,visible,dict(fit,delta_e76=12),18.)['photo_colour_risk'],1.)

    def test_neutral_dark_band_is_flagged_independently_of_colour(self):
        ink = np.full((20,20,3),128,np.uint8)
        ink[:, :3] = 5
        visible = np.ones((20,20),bool)
        fit = dict(intended_lab8=[137,128,128],requested_strength=1.,delta_e76=0.)
        features = _photo_colour(ink,visible,fit,18.)
        self.assertEqual(features['largest_lightness_island'],.15)
        self.assertEqual(features['photo_colour_risk'],0.)
        visible[:, :3] = False
        self.assertEqual(_photo_colour(ink,visible,fit,18.)['largest_lightness_island'],0.)

    def test_scarce_photo_uses_shared_map_inside_original_budget(self):
        index=index_sources({'a':self.record})
        cut=np.ones((14,14),bool)
        args=({'id':'1','material_family':'photo'},cut,cut,[0,0,14,14],
              Image.new('RGB',(14,14),(200,40,40)),index,{'texture_class':'photo'})
        cfg=dict(rotations=[0.],grid_steps=5,max_exact_proposals=12)
        stats={}
        search_candidates(*args,config=cfg,diagnostics=stats)
        self.assertTrue(stats['local_repair'])
        self.assertEqual(stats['exact_proposals_checked'],12)
        first=index['a']['_photo_map']
        search_candidates(*args,config=cfg)
        self.assertIs(first,index['a']['_photo_map'])

    def test_photo_layout_plans_all_rough_masks_before_first_exact_sample(self):
        from unittest.mock import patch
        import photo_layout as layout
        index = index_sources({'a':self.record}, derive_texture=False)
        cut = np.ones((18,18),bool)
        reference = Image.new('RGB',(18,18),(128,128,128))
        config = dict(rotations=[0.],scales=[1.,2.],max_exact_proposals=7)
        jobs = {k:layout.Job(dict(id=k,material_family='photo'),cut,cut,[0,0,18,18],
                      reference,dict(texture_class='photo',source_crop_ids=['a']),config,{}, {})
                for k in ('1','2','3')}
        with patch.object(layout,'_shortlist', wraps=layout._shortlist) as planned:
            original = layout._evaluate
            def evaluate(*args):
                self.assertEqual(planned.call_count,len(jobs))
                return original(*args)
            with patch.object(layout,'_evaluate',side_effect=evaluate):
                result = layout.arrange(jobs,index)
        self.assertTrue(all(result.values()))
        for job in jobs.values():
            self.assertLessEqual(job.stats['exact_proposals_checked'],7)
            self.assertGreater(job.stats['proposal_count'],job.stats['exact_proposals_checked'])
        from material_planning import plan_candidates
        plan = plan_candidates(result)
        self.assertEqual(len(plan['selected']),3)

    def test_photo_layout_releases_only_its_own_inventory_cells(self):
        from photo_layout import Occupancy
        index = index_sources({'a':self.record, 'b':self.record},derive_texture=False)
        foot = conservative_footprint(index['a'],np.ones((14,14),bool),[1,0,35,0,1,35])
        inventory = Occupancy(index,[foot,foot])
        self.assertEqual(len(inventory.maps),1)
        board = inventory.maps[foot['identity']]
        self.assertEqual(board.max(),2)
        inventory.add(foot,-1)
        self.assertEqual(board.max(),1)
        inventory.add(foot,-1)
        self.assertFalse(board.any())

    def test_photo_ranking_does_not_reward_grain_over_coherent_forms(self):
        role={'texture_class':'photo','structure_contrast_range':[2,65],'fine_to_structure_max':1.5}
        common={'luma_std':15.,'highpass_mean':6.,'motif_px':2.,'chroma_std':[0,0],
                'lab_median':[128,128,128],'direction_degrees':0.,'direction_coherence':0.}
        grain={**common,'structure_contrast':1.,'fine_to_structure_ratio':6.}
        form={**common,'structure_contrast':12.,'fine_to_structure_ratio':.5}
        self.assertGreater(_candidate_score(form,role,[128,128,128]),_candidate_score(grain,role,[128,128,128]))

    def test_local_valid_island_grid_finds_stock_missed_by_global_24_grid(self):
        # A 100px leaf on a large photograph has only a narrow range of valid
        # translations for this 80px cut. None of the old global rows fits it.
        y,x=np.indices((1007,1824));v=np.uint8(127+20*np.sin(x/9)+15*np.sin(y/11))
        source=Image.fromarray(np.stack([v]*3,axis=2));path=self.root/'leaf-photo.png';source.save(path)
        valid=np.zeros(v.shape,np.uint8);valid[210:310,300:400]=255
        valid_path=self.root/'leaf-valid.png';Image.fromarray(valid).save(valid_path)
        record={**self.record,'path':str(path),'original_path':str(path),
                'original_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        index=index_sources({'a':record},{'a':{'valid_mask':str(valid_path)}})
        cut=np.ones((80,80),np.uint8);reference=Image.new('RGB',(80,80),(127,127,127))
        config={'sampling_algorithm':'area-lanczos-v1','clarity_policy':'coherent-features-v1',
                'scales':[1.],'rotations':[0.],'grid_steps':24,'max_exact_proposals':32}
        args=({'id':'1','material_family':'paper'},cut,cut,[0,0,80,80],reference,index)
        old_stats={};new_stats={}
        self.assertFalse(search_candidates(*args,{'valid_component_grid':False},config=config,diagnostics=old_stats))
        found=search_candidates(*args,{'valid_component_grid':True},config=config,diagnostics=new_stats)
        self.assertTrue(found)
        self.assertEqual(new_stats['global_translation_count'],old_stats['global_translation_count'])
        self.assertGreater(new_stats['component_translation_count'],0)
        self.assertLessEqual(new_stats['component_translation_count'],256)
        self.assertLessEqual(new_stats['exact_proposals_checked'],32)
        for candidate in found:
            footprint=conservative_footprint(index['a'],cut,candidate['source_from_local_affine'],'area-lanczos-v1')
            self.assertEqual(footprint['identity'],record['original_sha256'])
            a,b,c,d=footprint['crop_support_bbox']
            self.assertTrue(valid[b:d,a:c].all())

    def test_component_grid_is_bounded_diverse_and_keeps_global_positions(self):
        valid=np.zeros((600,600),bool)
        for row in range(6):
            for col in range(6):valid[row*100+20:row*100+80,col*100+20:col*100+80]=True
        entry={'_valid':valid};low=np.array([0.,0.]);high=np.array([10.,10.])
        start=np.array([3.,3.]);stop=np.array([586.,586.])
        config={'clarity_policy':'coherent-features-v1','grid_steps':24,
                'max_component_translations':30,'max_valid_components':12,'component_grid_steps':5}
        old=_translation_grid(entry,low,high,start,stop,(3,4),config,{'valid_component_grid':False})
        new=_translation_grid(entry,low,high,start,stop,(3,4),config,{})
        self.assertEqual(new[:len(old)],old)
        added=new[len(old):]
        self.assertEqual(len(added),30)
        self.assertEqual(len({p[2] for p in added}),12)
        self.assertEqual(len({(x,y) for x,y,_ in new}),len(new))

    def test_role_can_refine_only_its_component_search_budget(self):
        valid=np.zeros((600,600),bool);valid[20:580,20:580]=True
        args=({'_valid':valid},np.array([0.,0.]),np.array([10.,10.]),
              np.array([3.,3.]),np.array([586.,586.]),(3,4))
        config={'clarity_policy':'coherent-features-v1','grid_steps':2,
                'component_grid_steps':3,'max_component_translations':6}
        baseline=_translation_grid(*args,config,{})
        refined=_translation_grid(*args,config,{'component_grid_steps':13,'max_component_translations':512})
        self.assertEqual(len(baseline),4+6)
        self.assertEqual(len(refined),4+169)
        self.assertEqual(config['component_grid_steps'],3)
        self.assertEqual(_translation_grid(*args,config,{}),baseline)

    def test_local_grid_still_rejects_invalid_holes_and_used_original_stock(self):
        valid=np.zeros((300,300),np.uint8);valid[90:140,90:140]=255
        valid[111:116,111:116]=0
        valid_path=self.root/'hole-valid.png';Image.fromarray(valid).save(valid_path)
        index=index_sources({'a':self.record},{'a':{'valid_mask':str(valid_path)}})
        cut=np.ones((40,40),np.uint8)
        args=({'id':'1','material_family':'paper'},cut,cut,[0,0,40,40],Image.new('RGB',(40,40),(127,127,127)),index)
        config={'sampling_algorithm':'area-lanczos-v1','clarity_policy':'coherent-features-v1',
                'scales':[1.],'rotations':[0.],'grid_steps':2,'max_exact_proposals':64}
        self.assertFalse(search_candidates(*args,{},config=config))
        valid[111:116,111:116]=255;Image.fromarray(valid).save(valid_path)
        index=index_sources({'a':self.record},{'a':{'valid_mask':str(valid_path)}})
        args=(*args[:-1],index)
        found=search_candidates(*args,{},config=config)
        self.assertTrue(found)
        locked=found[0]['footprint']
        self.assertFalse(search_candidates(*args,{},locked_footprints=[locked],config=config))


if __name__=='__main__':unittest.main()
