"""Physical source ownership, native resolution, and bounded allocation search."""
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from material_candidates import (index_sources,native_density,conservative_footprint,
                                 footprints_overlap,allocate_candidates,search_candidates,
                                 validate_material_plan,_allocate_forward_checking,_freeze_material,_asset)
from assembly_core import _source_footprints


class MaterialCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        y,x=np.indices((160,160));v=np.uint8(120+22*np.sin(x*1.3)+12*np.sin(y*.8))
        self.image=Image.fromarray(np.stack([v,v,v],axis=2));self.path=self.root/'source.png';self.image.save(self.path)
        self.rec={'id':'a','source_id':'source-a','path':str(self.path),'original_path':str(self.path),'original_sha256':hashlib.sha256(self.path.read_bytes()).hexdigest(),'source_bbox':[0,0,1,1]}
        self.index=index_sources({'a':self.rec})

    def foot(self,x,y=20):return conservative_footprint(self.index['a'],np.ones((12,12),np.uint8),[1,0,x,0,1,y])

    def candidate(self,key,x,score=0):return {'id':key,'score':score,'footprint':self.foot(x)}

    def test_colour_fit_guides_scouting_and_exact_ranking_at_the_requested_strength(self):
        from material_candidates import grade_fit
        records={}
        for key,value in [('dark',80),('light',140)]:
            path=self.root/(key+'.png')
            Image.new('RGB',(64,64),(value,)*3).save(path)
            records[key]=dict(self.rec,id=key,source_id=key,path=str(path),original_path=str(path),
                              original_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        index=index_sources(records)
        cut=np.ones((16,16),np.uint8)
        positions=[dict(source_crop_id=k,scale=1.,rotation_degrees=0.,x=20.,y=20.) for k in records]
        def search(intent,budget):
            role=dict(selection_target_lab=[115,128,128],grading_target=intent)
            return search_candidates(dict(id='1',material_family='paper'),cut,cut,[0,0,16,16],
                Image.new('RGB',(16,16),(155,)*3),index,role,positions=positions,
                grading_config={'grading_semantics_version':2},
                config=dict(scales=[1.],rotations=[0.],max_exact_proposals=budget))
        for intent in [dict(mode='reference_distribution'),
                       dict(mode='palette_median',lab=[170,128,128],reason='Light plane')]:
            self.assertEqual(search(intent,1)[0]['source_crop_id'],'light')
            light,dark=search(intent,2)
            self.assertEqual(light['source_crop_id'],'light')
            self.assertFalse(light['grade_fit']['limited'])
            fit=dark['grade_fit']
            self.assertTrue(fit['limited'])
            self.assertGreater(fit['delta_e76'],10)
            self.assertEqual(fit,grade_fit(dark['grading_profile'],dark['grading_diagnostics']))
            self.assertEqual(fit['actual_lab8'],dark['grading_diagnostics']['graded_lab_median'])
            self.assertAlmostEqual(fit['lightness_error'],
                                   (fit['actual_lab8'][0]-fit['intended_lab8'][0])*100/255)
            # Native ranking favours the darker paper. A deliberate partial
            # grade should not be penalized for keeping that paper dark.
            partial=search(dict(intent,strength=.25,reason='Keep ink dark'),2)[0]
            self.assertEqual(partial['source_crop_id'],'dark')
            raw=partial['grading_diagnostics']['raw_lab_median'][0]
            self.assertAlmostEqual(partial['grade_fit']['intended_lab8'][0],
                                   raw+.25*(fit['intended_lab8'][0]-raw))
            self.assertLess(partial['grade_fit']['delta_e76'],1.)
            native=search(dict(intent,strength=0.,reason='Keep original'),1)[0]
            self.assertEqual(native['source_crop_id'],'dark')
            self.assertEqual(native['grade_fit']['delta_e76'],0.)

    def test_lock_check_reports_only_over_limit_cuts_together(self):
        from material_candidates import check_recorded_grades, incompatible_grade_ids
        def recorded(l,a,b):
            return dict(grading_diagnostics=dict(raw_lab_median=[120,128,128],
                                                  graded_lab_median=[l,a,b]))
        rows={'ok':recorded(160,140,144),'too-light':recorded(161,128,128),
              'too-colourful':recorded(120,141,144)}
        self.assertEqual(incompatible_grade_ids(rows),['too-colourful','too-light'])
        with self.assertRaisesRegex(ValueError,'too-colourful, too-light'):
            check_recorded_grades(rows)
        check_recorded_grades({'ok':rows['ok']})

    def test_duplicate_uploads_share_source_ownership(self):
        other=dict(self.rec,id='b',source_id='different-upload')
        entries=index_sources({'a':self.rec,'b':other});cut=np.ones((12,12),np.uint8)
        first=conservative_footprint(entries['a'],cut,[1,0,20,0,1,20])
        duplicate=conservative_footprint(entries['b'],cut,[1,0,20,0,1,20])
        self.assertTrue(footprints_overlap(first,duplicate))
        self.assertFalse(footprints_overlap(first,self.foot(80)))
        records={'1':self.rec,'2':other};ims={k:self.image for k in records};boxes={k:[0,0,12,12] for k in records};masks={k:cut for k in records};trans={k:[1,0,20,0,1,20] for k in records}
        _,issues=_source_footprints(records,ims,trans,masks,boxes)
        self.assertTrue(any('reused' in issue for issue in issues))

    def test_command_cache_reuses_decode_hash_and_features_for_duplicate_paths(self):
        import material_candidates as mc
        records={'a':self.rec,'b':dict(self.rec,id='b')};cache={}
        with patch.object(mc.Image,'open',wraps=Image.open) as opened, \
             patch.object(mc,'_hash',wraps=mc._hash) as hashed, \
             patch.object(mc,'texture_features',wraps=mc.texture_features) as features:
            entries=index_sources(records,runtime_cache=cache)
            again=index_sources(records,runtime_cache=cache)
        # One metadata-only parent read plus one RGB decode, for any number of
        # aliases and index calls inside this command.
        self.assertEqual(opened.call_count,2)
        self.assertEqual(hashed.call_count,1)
        self.assertEqual(features.call_count,1)
        self.assertIs(entries['a']['_image'],entries['b']['_image'])
        self.assertIs(entries['a']['_image'],again['a']['_image'])
        self.assertEqual(entries['a']['features'],self.index['a']['features'])
        np.testing.assert_array_equal(entries['a']['_highpass'],self.index['a']['_highpass'])
        # Public per-crop metadata remains independently mutable.
        entries['a']['features']['lab_median'][0]=-1
        self.assertNotEqual(entries['a']['features'],entries['b']['features'])

    def test_command_cache_still_rejects_changed_original(self):
        cache={};index_sources({'a':self.rec},runtime_cache=cache)
        Image.new('RGB',self.image.size,(0,0,0)).save(self.path)
        with self.assertRaisesRegex(ValueError,'original source hash differs'):
            index_sources({'a':self.rec},runtime_cache=cache)

    def test_assembly_image_pool_reuses_decode_but_still_checks_actual_file_hashes(self):
        pool={self.path.resolve():self.image}
        with patch.object(Image,'open',side_effect=AssertionError('shared source decoded again')):
            entries=index_sources({'a':self.rec},image_pool=pool)
        self.assertIs(entries['a']['_image'],self.image)
        np.testing.assert_array_equal(entries['a']['_rgb'],self.index['a']['_rgb'])
        Image.new('RGB',self.image.size,(0,0,0)).save(self.path)
        with self.assertRaisesRegex(ValueError,'original source hash differs'):
            index_sources({'a':self.rec},image_pool=pool)

    def test_cached_valid_mask_rechecks_each_crop_dimensions(self):
        mask=self.root/'valid.png';Image.new('L',self.image.size,255).save(mask)
        cache={};index_sources({'a':self.rec},{'a':{'valid_mask':str(mask)}},runtime_cache=cache)
        small=self.root/'small.png';self.image.resize((80,80)).save(small)
        with self.assertRaisesRegex(ValueError,'valid_mask must use effective crop dimensions'):
            index_sources({'small':dict(self.rec,path=str(small))},
                          {'small':{'valid_mask':str(mask)}},runtime_cache=cache)

    def test_duplicate_hash_cannot_be_split_by_explicit_physical_sheet_ids(self):
        records={'a':dict(self.rec,physical_sheet_id='upload-A',inventory_size=[160,160]),
                 'b':dict(self.rec,physical_sheet_id='upload-B',inventory_size=[160,160])}
        before=json.loads(json.dumps(records));entries=index_sources(records)
        cut=np.ones((12,12),np.uint8);affine=[1,0,20,0,1,20]
        first=conservative_footprint(entries['a'],cut,affine)
        second=conservative_footprint(entries['b'],cut,affine)
        self.assertTrue(footprints_overlap(first,second))
        self.assertEqual(first['identity'],self.rec['original_sha256'])
        self.assertEqual(records,before)
        self.assertEqual(entries['a']['source'],before['a'])

    def test_physical_inventory_aliases_are_transitive_across_resized_uploads(self):
        small=self.root/'small-original.png';self.image.resize((80,80)).save(small)
        derivative=dict(self.rec,path=str(small),original_path=str(small),
                        original_sha256=hashlib.sha256(small.read_bytes()).hexdigest(),
                        physical_sheet_id='alias-B',inventory_size=[160,160])
        records={'first':dict(self.rec,physical_sheet_id='alias-A',inventory_size=[160,160]),
                 'renamed':dict(self.rec,physical_sheet_id='alias-B',inventory_size=[160,160]),
                 'resized':derivative}
        entries=index_sources(records);cut=np.ones((12,12),np.uint8)
        first=conservative_footprint(entries['first'],cut,[2,0,40,0,2,40])
        last=conservative_footprint(entries['resized'],cut,[1,0,20,0,1,20])
        self.assertTrue(footprints_overlap(first,last))
        self.assertEqual(len({entry['_inventory_identity'] for entry in entries.values()}),1)

    def test_equivalent_originals_cannot_change_inventory_coordinates(self):
        records={'a':dict(self.rec,physical_sheet_id='upload-A',inventory_size=[160,160]),
                 'b':dict(self.rec,physical_sheet_id='upload-B',inventory_size=[320,320])}
        with self.assertRaisesRegex(ValueError,'inconsistent physical inventory dimensions'):
            index_sources(records)
        forged=dict(self.rec,original_sha256='different-hash-text')
        with self.assertRaisesRegex(ValueError,'original source hash differs'):
            index_sources({'a':self.rec,'forged':forged})

    def test_cut_shape_not_reservation_rectangle_drives_collision(self):
        upper=np.zeros((30,30),np.uint8);upper[:5,:5]=1
        lower=np.zeros_like(upper);lower[-5:,-5:]=1
        a=conservative_footprint(self.index['a'],upper,[1,0,20,0,1,20])
        b=conservative_footprint(self.index['a'],lower,[1,0,20,0,1,20])
        self.assertFalse(footprints_overlap(a,b))
        with self.assertRaisesRegex(ValueError,'outside crop'):conservative_footprint(self.index['a'],upper,[1,0,0,0,1,0])

    def test_treatment_upscaling_cannot_invent_native_pixels(self):
        path=self.root/'treated.png';self.image.resize((320,320)).save(path)
        record=dict(self.rec,path=str(path));entry=index_sources({'a':record})['a']
        self.assertTrue(entry['treatment_upscaled'])
        self.assertEqual(native_density(entry,[1,0,0,0,1,0]),.5)
        self.assertEqual(native_density(entry,[2,0,0,0,2,0]),1.)
        self.assertEqual(native_density(entry,[2,0,0,0,2,0],2.),.5)

    def test_low_native_preview_is_rejected_even_for_small_delivery(self):
        path=self.root/'treated-large.png';self.image.resize((320,320)).save(path)
        entries=index_sources({'a':dict(self.rec,path=str(path))})
        cut=np.ones((16,16),np.uint8)
        candidates=search_candidates({'id':'1','material_family':'paper'},cut,cut,[0,0,16,16],
                                     Image.new('RGB',(16,16),(150,150,150)),entries,
                                     final_scale=.5,config={'scales':[1.],'rotations':[0.]})
        self.assertFalse(candidates)

    def test_downsampled_effective_crop_cannot_claim_discarded_detail(self):
        path=self.root/'downsampled.png';self.image.resize((40,40)).save(path)
        entries=index_sources({'a':dict(self.rec,path=str(path))})
        self.assertEqual(native_density(entries['a'],[1,0,0,0,1,0],2),.5)
        cut=np.ones((8,8),np.uint8)
        choices=search_candidates({'id':'1','material_family':'paper'},cut,cut,[0,0,8,8],
                                 Image.new('RGB',(8,8),(150,150,150)),entries,
                                 final_scale=2,config={'scales':[1.],'rotations':[0.]})
        self.assertFalse(choices)

    def test_exact_footprint_collisions_match_renderer_for_rotations_and_scales(self):
        cut=np.zeros((18,22),np.uint8);cut[3:-3,3:-3]=255;cut[6:11,7:15]=0
        transforms=[]
        for scale,angle in [(1.,0),(1.3,20),(2.,90)]:
            rad=np.radians(angle);m=np.array([[scale*np.cos(rad),-scale*np.sin(rad),65],
                                            [scale*np.sin(rad),scale*np.cos(rad),65]])
            transforms.append(m.ravel().tolist())
        for m in transforms:
            for dx in [0,8,25,45]:
                shifted=np.array(m).reshape(2,3).copy();shifted[0,2]+=dx
                first=conservative_footprint(self.index['a'],cut,m)
                second=conservative_footprint(self.index['a'],cut,shifted)
                _,issues=_source_footprints({'1':self.rec,'2':self.rec},{'1':self.image,'2':self.image},
                                          {'1':m,'2':shifted.ravel().tolist()},{'1':cut,'2':cut},
                                          {'1':[0,0,22,18],'2':[0,0,22,18]})
                self.assertEqual(footprints_overlap(first,second),any('reused' in issue for issue in issues))

    def test_beam_avoids_greedy_dead_end(self):
        # Scarce p2 owns the best region for p1; p1 must choose disjoint stock.
        result=allocate_candidates({'p1':[self.candidate('p1-best',20,10),self.candidate('p1-alt',80,5)],'p2':[self.candidate('p2',20,10)]})
        self.assertEqual(result['selected']['p1']['id'],'p1-alt')

    def test_equal_candidate_counts_reserve_large_fragments_before_small_ones(self):
        def c(key,box,score):
            a,b,x,y=box
            return {'id':key,'score':score,'footprint':{'identity':'same','bbox':box,'_mask':np.ones((y-b,x-a),bool)}}
        candidates={'small':[c('small-best',[20,20,30,30],10),c('small-other',[90,20,100,30],0)],
                    'large':[c('large-a',[15,15,65,65],0),c('large-b',[18,18,68,68],0)]}
        result=allocate_candidates(candidates,beam_width=1)
        self.assertEqual(result['status'],'NEEDS_VISUAL_REVIEW')
        self.assertEqual(result['selected']['small']['id'],'small-other')

    def test_expands_to_twelve_once_and_retains_locks(self):
        locked={'eye':self.candidate('eye',20)}
        candidates=[self.candidate(str(i),20,10-i) for i in range(6)]+[self.candidate('seventh',80,-10)]
        result=allocate_candidates({'bill':candidates},locked)
        self.assertEqual(len(result['attempts']),2);self.assertEqual(result['selected']['bill']['id'],'seventh')
        self.assertIs(result['selected']['eye'],locked['eye'])
        fail=allocate_candidates({'bill':candidates[:6]},locked)
        self.assertEqual(fail['status'],'SEARCH_EXHAUSTED');self.assertEqual(len(fail['attempts']),2)

    def test_beam_exhaustion_is_not_an_infeasibility_claim(self):
        def c(key,x,score):
            return {'id':key,'score':score,'footprint':{'identity':'same','bbox':[x,0,x+10,10],'_mask':np.ones((10,10),bool)}}
        choices={'a':[c('best',0,10),c('other',50,0)],'b':[c('one',5,0),c('two',6,0)]}
        recovered=allocate_candidates(choices,beam_width=1)
        self.assertEqual(recovered['status'],'NEEDS_VISUAL_REVIEW')
        self.assertTrue(any(a['pruned_states'] for a in recovered['attempts']))
        self.assertEqual(recovered['selected']['a']['id'],'other')
        self.assertEqual(recovered['components'][0]['fallback']['stop_reason'],'solved')
        succeeded=allocate_candidates(choices,beam_width=2)
        self.assertEqual(succeeded['selected']['a']['id'],'other')
        self.assertEqual(allocate_candidates({'a':[]})['status'],'NO_CANDIDATES')

    def test_fallback_keeps_locks_and_never_returns_partial_allocation(self):
        lock=self.candidate('reserved',20)
        pool={'a':[self.candidate('clash',20,10),self.candidate('free',80,0)]}
        result=_allocate_forward_checking(pool,['a'],{'kept':lock})
        self.assertIs(result['selected']['kept'],lock)
        self.assertEqual(result['selected']['a']['id'],'free')
        pool['b']=[self.candidate('also-free',80)]
        failed=_allocate_forward_checking(pool,['a','b'],{'kept':lock})
        self.assertEqual(failed['selected'],{})
        self.assertEqual(failed['stop_reason'],'retained_candidates_exhausted')

    def test_fallback_budget_returns_no_partial_or_visual_approval(self):
        pool={'a':[self.candidate('one',20)]}
        for budget,reason in [({'node_limit':0},'node_limit'),({'seconds':0},'time_limit')]:
            result=_allocate_forward_checking(pool,['a'],{},**budget)
            self.assertEqual(result['selected'],{})
            self.assertEqual(result['stop_reason'],reason)

    def test_fallback_checks_real_cut_pixels_inside_shared_bounding_box(self):
        first=np.zeros((30,30),bool);first[:5,:5]=True
        second=np.zeros((30,30),bool);second[-5:,-5:]=True
        def candidate(key,mask):
            return {'id':key,'score':0,'footprint':{'identity':'same','bbox':[0,0,30,30],'_mask':mask}}
        pool={'a':[candidate('upper',first)],'b':[candidate('lower',second)]}
        result=_allocate_forward_checking(pool,['a','b'],{})
        self.assertEqual(set(result['selected']),{'a','b'})
        pool['b']=[candidate('duplicate',first)]
        self.assertEqual(_allocate_forward_checking(pool,['a','b'],{})['selected'],{})

    def test_independent_inventories_do_not_consume_each_others_beam(self):
        def c(key,identity,x,score):
            return {'id':key,'score':score,'footprint':{'identity':identity,'bbox':[x,0,x+10,10],'_mask':np.ones((10,10),bool)}}
        # With one global beam of width 2, combinations of A-best and B-best
        # eliminate A-other before either final piece gets its reservation.
        choices={'a-first':[c('a-best','A',0,10),c('a-other','A',50,0)],
                 'b-first':[c('b-best','B',0,10),c('b-other','B',50,0)],
                 'c-last':[c('c-one','A',5,0),c('c-two','A',6,0)],
                 'd-last':[c('d-one','B',5,0),c('d-two','B',6,0)]}
        result=allocate_candidates(choices,beam_width=2)
        self.assertEqual(result['status'],'NEEDS_VISUAL_REVIEW')
        self.assertEqual(result['selected']['a-first']['id'],'a-other')
        self.assertEqual(result['selected']['b-first']['id'],'b-other')
        self.assertEqual(len(result['components']),2)
        self.assertEqual({tuple(row['source_identities']) for row in result['components']},{('A',),('B',)})
        self.assertTrue(all(len(row['attempts'])<=2 for row in result['components']))

    def test_cross_source_alternatives_join_components_and_keep_locks(self):
        def c(key,identity,x,score=0):
            return {'id':key,'score':score,'footprint':{'identity':identity,'bbox':[x,0,x+10,10],'_mask':np.ones((10,10),bool)}}
        locks={'accepted-a':c('accepted-a','A',20),'accepted-c':c('accepted-c','C',20)}
        choices={'switch':[c('a-clashes','A',20,10),c('b-free','B',20)],
                 'another':[c('b-clashes','B',20,10),c('b-other','B',80)]}
        result=allocate_candidates(choices,locks,beam_width=2)
        self.assertEqual(result['status'],'NEEDS_VISUAL_REVIEW')
        self.assertEqual(len(result['components']),1)
        self.assertEqual(result['components'][0]['source_identities'],['A','B'])
        self.assertEqual(result['selected']['switch']['id'],'b-free')
        self.assertEqual(result['selected']['another']['id'],'b-other')
        for key,value in locks.items():self.assertIs(result['selected'][key],value)
        self.assertEqual(result['components'][0]['locked_piece_ids'],['accepted-a'])

    def test_shared_original_is_never_split_by_family_or_crop_id(self):
        first=self.candidate('one',20);second=self.candidate('two',20)
        first.update(material_family='pink',source_crop_id='upload-one')
        second.update(material_family='green',source_crop_id='duplicate-upload')
        result=allocate_candidates({'pink':[first],'green':[second]})
        self.assertEqual(result['status'],'SEARCH_EXHAUSTED')
        self.assertEqual(len(result['components']),1)
        self.assertEqual(result['selected'],{})
        with self.assertRaisesRegex(ValueError,'locked pieces already reuse'):
            allocate_candidates({},locked={'one':first,'two':second})

    def test_native_candidates_and_printed_role_reject_flat_source(self):
        import material_candidates as mc
        cut=np.ones((16,16),np.uint8);ref=Image.new('RGB',(16,16),(150,150,150))
        piece={'id':'1','material_family':'paper'}
        config={'scales':[1.2],'rotations':[0],'grid_steps':4,'max_exact_proposals':16}
        candidates=search_candidates(piece,cut,cut,[0,0,16,16],ref,self.index,{'texture_class':'printed'},config=config)
        self.assertGreater(len(candidates),1)
        self.assertTrue(all(c['native_source_pixels_per_final_pixel']>=1 for c in candidates))
        blank=self.root/'blank.png';Image.new('RGB',(160,160),(150,150,150)).save(blank)
        flat=index_sources({'a':dict(self.rec,path=str(blank),original_path=str(blank),original_sha256=hashlib.sha256(blank.read_bytes()).hexdigest())})
        stats={}
        with patch.object(mc,'bounded_grade_profile',side_effect=AssertionError('flat cut grade fitted')), \
             patch.object(mc,'apply_grade',side_effect=AssertionError('flat cut graded')), \
             patch.object(mc,'grade_diagnostics',side_effect=AssertionError('flat cut grade checked')):
            self.assertFalse(search_candidates(piece,cut,cut,[0,0,16,16],ref,flat,
                {'texture_class':'printed'},config=config,diagnostics=stats))
        self.assertGreater(stats['role_rejections'],0)
        # A quiet piece is allowed when declared intentionally quiet.
        quiet=search_candidates(piece,cut,cut,[0,0,16,16],ref,flat,{'texture_class':'quiet'},config=config)
        self.assertTrue(quiet)

    def test_automatic_limits_apply_during_search_for_both_target_modes(self):
        cut=np.ones((16,16),np.uint8)
        ref=Image.new('RGB',(16,16),(242,230,224))
        piece={'id':'1','material_family':'paper'}
        config={'scales':[1.],'rotations':[0],'max_exact_proposals':3}
        for intent in [dict(mode='reference_distribution'),
                       dict(mode='palette_median',lab=[140,210,190],strength=.8,reason='Warm shell')]:
            with self.subTest(mode=intent['mode']):
                rows=search_candidates(piece,cut,cut,[0,0,16,16],ref,self.index,
                                       {'grading_target':intent},config=config,
                                       grading_config={'grading_semantics_version':2})
                self.assertTrue(rows)
                for row in rows:
                    profile=row['grading_profile']
                    self.assertEqual(profile['grading_target']['intent'],intent)
                    self.assertLess(profile['grading_strength'],intent.get('strength',1.))
                    report=row['grading_diagnostics']
                    self.assertLessEqual(abs(report['median_luminance_shift'])*100/255,16)
                    self.assertLessEqual(report['median_chroma_shift_magnitude'],20)
                    self.assertFalse(report['issues'])

    def test_shared_reference_detects_once_without_changing_candidates_or_pixels(self):
        import material_candidates as mc
        import guide_spec
        reference=Image.new('RGB',(64,64),(128,128,128))
        reference.putpixel((15,20),(255,0,0))
        reference.putpixel((16,20),(155,120,120))
        cut=np.ones((16,16),np.uint8)
        grade=dict(grading_semantics_version=2,guide_spec=guide_spec.make_guide_spec('red'))
        cfg=dict(scales=[1.],rotations=[0.],max_exact_proposals=4)
        boxes=[[16,16,32,32],[20,16,36,32]]
        def search(ref,box):
            return search_candidates(dict(id='1',material_family='paper'),cut,cut,box,ref,
                                     self.index,config=cfg,grading_config=grade)
        expected=[search(reference,box) for box in boxes]
        prepared=mc.SearchReference(reference)
        with patch.object(guide_spec,'guide_lines',wraps=guide_spec.guide_lines) as detected:
            actual=[search(prepared,box) for box in boxes]
        self.assertEqual(detected.call_count,1)
        self.assertEqual(detected.call_args.args[0].shape,(64,64,3))
        self.assertTrue(prepared.exclusion(grade)[20,16])  # anchor outside the first box
        for before,after in zip(expected,actual):
            self.assertTrue(before)
            self.assertEqual(mc._public(before),mc._public(after))
            for first,second in zip(before,after):
                for field in ('_raw','_graded','_reference'):
                    np.testing.assert_array_equal(np.asarray(first[field]),np.asarray(second[field]))
                np.testing.assert_array_equal(first['footprint']['_mask'],second['footprint']['_mask'])

    def test_reference_exclusions_track_guide_spec_and_are_scoped_to_one_image(self):
        import material_candidates as mc
        import guide_spec
        red=dict(grading_semantics_version=2,guide_spec=guide_spec.make_guide_spec('red'))
        green=dict(grading_semantics_version=2,guide_spec=guide_spec.make_guide_spec('green'))
        reference=Image.new('RGB',(40,40),(128,128,128));reference.putpixel((20,20),(255,0,0))
        prepared=mc.SearchReference(reference)
        with patch.object(guide_spec,'guide_lines',wraps=guide_spec.guide_lines) as detected:
            self.assertTrue(prepared.exclusion(red)[20,20])
            self.assertFalse(prepared.exclusion(green)[20,20])
            self.assertIs(prepared.exclusion(red),prepared.exclusion(red))
            self.assertIsNone(prepared.exclusion({}))
            reference.putpixel((20,20),(128,128,128))
            self.assertFalse(mc.SearchReference(reference).exclusion(red).any())
        self.assertEqual(detected.call_count,3)

    def test_repeated_piece_phases_spread_candidate_positions_and_keep_soft_fallbacks(self):
        cut=np.ones((12,12),np.uint8);ref=Image.new('RGB',(12,12),(120,120,120))
        cfg=dict(scales=[1.],rotations=[0],grid_steps=10,max_exact_proposals=48,
                 clarity_policy='coherent-features-v1')
        reservation=dict(identity=self.index['a']['_inventory_identity'],
                         priority_regions=[[0,0,80,160]],shared_backup_regions=[[80,0,160,160]])
        def search(phase):
            return search_candidates(dict(id=str(phase),material_family='paper'),cut,cut,[0,0,12,12],
                ref,self.index,config=cfg,reservation=reservation,piece_phase=phase,limit=3)
        first,second=search(0),search(7)
        self.assertTrue(first and second)
        self.assertNotEqual({tuple(c['footprint']['bbox']) for c in first},
                            {tuple(c['footprint']['bbox']) for c in second})
        # A reservation wholly outside the source is a preference miss, never
        # a hard material exclusion or a false empty candidate pool.
        reservation['priority_regions']=[[500,500,600,600]]
        self.assertTrue(search(0))

    def test_disk_source_cache_reuses_features_across_commands_and_rechecks_original(self):
        import material_candidates as mc
        cache=self.root/'derived-cache'
        first=index_sources({'a':self.rec},disk_cache=cache)
        with patch.object(mc,'texture_features',side_effect=AssertionError('unexpected recompute')):
            second=index_sources({'a':self.rec},disk_cache=cache)
        np.testing.assert_array_equal(first['a']['_rgb'],second['a']['_rgb'])
        np.testing.assert_array_equal(first['a']['_highpass'],second['a']['_highpass'])
        Image.new('RGB',(160,160),(10,20,30)).save(self.path)
        with self.assertRaisesRegex(ValueError,'original source hash'):
            index_sources({'a':self.rec},disk_cache=cache)

    def test_retained_frozen_material_uses_local_reference_and_detector_halo(self):
        reference=Image.new('RGB',(80,40),(120,120,120));reference_path=self.root/'reference.png';reference.save(reference_path)
        visible=np.zeros((40,80),bool);visible[5:17,5:17]=True
        mask_path=self.root/'piece.png';Image.fromarray(np.uint8(visible)*255).save(mask_path)
        piece=dict(id='1',source_crop_id='a',source_from_canvas_affine=[1,0,10,0,1,10],
                   material_family='paper',grading_group='paper-1',visible_mask=str(mask_path),full_mask=str(mask_path))
        candidate=dict(id='one',source_crop_id='a',source_from_canvas_affine=piece['source_from_canvas_affine'],
                       grading_group='paper-1',grading_profile={},grading_config={},evidence={})
        box=[5,5,17,17]
        frozen=_freeze_material(piece,candidate,self.root,self.rec,reference,visible,visible,box)
        piece['frozen_material']=frozen
        report_path=self.root/'report.json';report_path.write_text(json.dumps(dict(version=2,
            reference_sha256=_asset(reference_path)['sha256'],inputs={'reference':_asset(reference_path)},
            allocation={'selected':{'1':dict(id='one',frozen_material=frozen)}})))
        plan=dict(pieces=[piece],material_candidate_record=_asset(report_path))
        def validate(image):
            return validate_material_plan(plan,image,{'1':self.rec},{'1':visible},{'1':visible},
                                          {'1':box},require_review=False,retained_ids={'1'})
        changed=reference.copy();changed.putpixel((70,30),(255,0,0))
        self.assertIn('1',validate(changed))
        changed.putpixel((9,9),(255,0,0))
        with self.assertRaisesRegex(ValueError,'geometry/reference changed'):validate(changed)
        changed=reference.copy();changed.putpixel((4,7),(255,0,0))
        with self.assertRaisesRegex(ValueError,'geometry/reference changed'):validate(changed)
        frozen['binding']['footprint_rule']='different-rule'
        report_path.write_text(json.dumps(dict(version=2,
            reference_sha256=_asset(reference_path)['sha256'],inputs={'reference':_asset(reference_path)},
            allocation={'selected':{'1':dict(id='one',frozen_material=frozen)}})))
        plan['material_candidate_record']=_asset(report_path)
        with self.assertRaisesRegex(ValueError,'footprint rule changed'):validate(reference)

if __name__=='__main__':unittest.main()
