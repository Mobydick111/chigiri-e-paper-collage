"""Search cache, locks, geometry binding, budgets and disclosed limits on a real v16 run."""
import contextlib,copy,io,json,sys,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import joint_workflow as j
import test_v16_workflow as fixtures
from current_fixture import reviewed_choice, FINAL_CHECKS
from material_candidates import index_sources,conservative_footprint,footprints_overlap

class JointWorkflowTests(fixtures.V16WorkflowTests):
    """Inherit the real-route helpers; load_tests below runs only these methods."""
    def search_with(self,name,roles,plan=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return j.search(self.p,plan or self.piece_plan,self.base/name,roles)
    def choose(self,result,name='chosen'):
        return reviewed_choice(self.p,result['report'],self.decisions(result),self.base/name)
    def final_review(self,out,**updates):
        review={'version':str(out),'image_sha256':j.sha256(out/'final-collage.png'),'layers_sha256':j.sha256(out/'layers.json'),
                'decision':'ACCEPT','select_as_best':True,'selection_reason':'Only valid fixture version.',
                'checks':{k:{'status':'pass','observation':'Located fixture check.'} for k in FINAL_CHECKS},
                'comparison':{'reference_sha256':j.sha256(self.p/'reference-approved.png'),
                              'inspected_scales':['thumbnail','delivery','detail'],'observation':'Fixture compared at matched scale.'}}
        review['blind_reading'] = self.reading(review['image_sha256'])
        review.update(updates);return review
    def test_old_run_is_not_migrated(self):
        self.put('old/run.json',{'rules_version':15,'workflow':j.WORKFLOW})
        before=(self.base/'old/run.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'snapshot'):j.load(self.base/'old')
        self.assertEqual(before,(self.base/'old/run.json').read_bytes())
    def test_resized_duplicate_does_not_add_physical_inventory(self):
        a=self.image('large.png',np.full((200,200,3),140,np.uint8));b=self.image('small.png',np.full((100,100,3),140,np.uint8))
        def rec(path):return dict(path=str(path),original_path=str(path),sha256=j.sha256(path),original_sha256=j.sha256(path),source_bbox=[0,0,1,1],physical_sheet_id='same-photograph',inventory_size=[200,200],source_resolution={'file_kind':'original' if path==a else 'provider_thumbnail','original_size':[200,200]})
        idx=index_sources({'a':rec(a),'b':rec(b)},require_resolution_metadata=True)
        large=conservative_footprint(idx['a'],np.ones((20,20)),[2,0,40,0,2,40])
        small=conservative_footprint(idx['b'],np.ones((20,20)),[1,0,20,0,1,20])
        self.assertTrue(footprints_overlap(large,small))
    def test_fine_render_with_finish_and_stale_review_keeps_best(self):
        chosen=self.choose(self.search())
        plan=j.read(chosen['piece_plan']);plan['paper_finish']={'exposure_scale':.45};pp=self.put('finished-plan.json',plan)
        with contextlib.redirect_stderr(io.StringIO()):r=j.assemble(self.p,pp)
        out=Path(r['version']);a=j.read(out/'layers.json');v=j.read(out/'validation.json')
        self.assertIsNone(a['stamp']);self.assertEqual(v['coverage']['status'],'PASS');self.assertTrue(v['exact_layer_recomposition'])
        self.assertTrue(all(l['edge_render']['effective_edge']['exposure_scale']==.45 for l in a['layers']))
        manifest=j.finish(self.p,self.put('final-review.json',self.final_review(out)));before=(self.p/'delivery-manifest.json').read_bytes()
        self.assertEqual(manifest['status'],'PASS')
        # A stale candidate review must fail before altering the previous valid output.
        plan['material_candidate_review']['sha256']='changed';bad=self.put('bad-plan.json',plan)
        with self.assertRaisesRegex(ValueError,'stale|changed'):j.assemble(self.p,bad)
        self.assertEqual(before,(self.p/'delivery-manifest.json').read_bytes())
        self.assertFalse((self.p/'versions/v02/final-collage.png').exists())
    def test_cache_reuses_unchanged_pieces_but_not_changed_roles(self):
        import material_candidates as mc
        self.search()
        config=j.read(self.roles);config['reuse_candidates_from']=str(self.base/'search')
        cached=self.put('cached-roles.json',config)
        with patch.object(mc,'search_candidates',side_effect=AssertionError('unchanged piece searched again')):
            again=self.search_with('cached',cached)
        self.assertEqual(again['status'],'AWAITING_MATERIAL_SELECTION')
        config['pieces']['1']['max_mark_fraction']=.4
        changed=self.put('changed-roles.json',config)
        with patch.object(mc,'search_candidates',wraps=mc.search_candidates) as spy:
            self.search_with('changed',changed)
        self.assertEqual([str(c.args[0]['id']) for c in spy.call_args_list],['1'])
        # Native proposal pixels are evidence, not a disposable cache thumbnail.
        row=j.read(self.base/'search/proposal-records/2.json')['candidates'][0]['evidence']['raw']
        with Image.open(row['path']) as old:size=old.size
        Image.new('RGB',size,(0,0,0)).save(row['path'])
        with self.assertRaisesRegex(ValueError,'cached proposal evidence changed'):
            self.search_with('tampered',cached)
    def test_local_resampling_reserves_locked_original_footprints(self):
        import material_candidates as mc
        chosen=self.choose(self.search())
        before=j.read(chosen['report'])['allocation']['selected']['1']
        config=j.read(self.roles);config['locked_piece_ids']=['1']
        locked=self.put('locked-roles.json',config)
        with patch.object(mc,'search_candidates',wraps=mc.search_candidates) as spy:
            result=self.search_with('local',locked,chosen['piece_plan'])
        self.assertEqual(spy.call_count,0)
        self.assertTrue(j.read(result['report'])['diagnostics']['2']['cache_hit'])
        after=j.read(j.read(result['report'])['proposals']['1']['path'])['candidates'][0]
        self.assertEqual(before['source_from_local_affine'],after['source_from_local_affine'])
        self.assertEqual(before['evidence']['raw']['sha256'],after['evidence']['raw']['sha256'])
        self.assertTrue(after['locked'])
        config['pieces']['1']['max_mark_fraction']=.01
        changed=self.put('bad-locked-roles.json',config)
        with self.assertRaisesRegex(ValueError,'unlock piece'):
            self.search_with('bad-locked',changed,chosen['piece_plan'])
    def test_new_locked_footprints_refilter_cached_free_piece_proposals(self):
        import material_candidates as mc
        chosen=self.choose(self.search())
        config=j.read(self.roles);config.update(reuse_candidates_from=str(self.base/'search'),locked_piece_ids=['1'])
        locked=self.put('locked-cache-roles.json',config)
        with patch.object(mc,'search_candidates',wraps=mc.search_candidates) as spy:
            result=self.search_with('with-lock',locked,chosen['piece_plan'])
        self.assertEqual(spy.call_count,0)
        before=j.read(self.base/'search/proposal-records/2.json')['binding']
        after=j.read(self.base/'with-lock/proposal-records/2.json')['binding']
        self.assertEqual(before,after)
        self.assertNotIn('locked_footprints',after)
        config['reuse_candidates_from']=str(self.base/'with-lock')
        self.put('locked-cache-roles.json',config)
        with patch.object(mc,'search_candidates',side_effect=AssertionError('same lock searched again')):
            repeated=self.search_with('same-lock',locked,chosen['piece_plan'])
        self.assertEqual(repeated['status'],'AWAITING_MATERIAL_SELECTION')
    def test_modified_geometry_cannot_reuse_critical_feature_review(self):
        plan=j.read(self.piece_plan);path=plan['pieces'][0]['full_mask']
        with Image.open(path) as image:mask=np.asarray(image).copy()
        ys,xs=np.nonzero(mask);mask[ys[0],xs[0]]=0;Image.fromarray(mask).save(path)
        with self.assertRaisesRegex(ValueError,'geometry revision asset changed or unbound'):
            self.search_with('bad-geometry',self.roles)
    def test_new_unavailable_source_region_invalidates_only_its_cache(self):
        import material_candidates as mc
        self.search()
        config=j.read(self.roles);config['reuse_candidates_from']=str(self.base/'search')
        config['sources']={'1':{'unavailable_xyxy':[[0,0,400,300]]}}
        changed=self.put('restricted-roles.json',config)
        with patch.object(mc,'search_candidates',wraps=mc.search_candidates) as spy:
            result=self.search_with('restricted',changed)
        self.assertEqual([str(c.args[0]['id']) for c in spy.call_args_list],['1'])
        self.assertEqual(result['status'],'NEEDS_MATERIAL_REVISION')
        self.assertEqual(j.read(result['report'])['failed_piece_ids'],['1'])
    def test_disclosed_material_limit_cannot_become_clean_final_pass(self):
        chosen=self.choose(self.search())
        plan=j.read(chosen['piece_plan']);review=j.read(plan['material_candidate_review']['path'])
        review.update(status='ACCEPTED_WITH_ISSUES')
        review['pieces']['1'].update(status='ACCEPTED_WITH_ISSUES',remaining_issues=['fixture local original material is soft'])
        plan['material_candidate_review']=j.asset(self.put('soft-review.json',review));pp=self.put('soft-plan.json',plan)
        with contextlib.redirect_stderr(io.StringIO()):out=Path(j.assemble(self.p,pp)['version'])
        assessment=self.final_review(out);ap=self.put('final.json',assessment)
        with self.assertRaisesRegex(ValueError,'must be disclosed|cannot be accepted'):j.finish(self.p,ap)
        assessment.update(decision='ACCEPT_WITH_ISSUES',remaining_issues=['Original material focus is limited.'])
        self.put('final.json',assessment)
        manifest=j.finish(self.p,ap)
        self.assertEqual(manifest['status'],'NEEDS_FINE_REVISION')
        self.assertEqual(manifest['version_status'],'COMPLETED_WITH_ISSUES')
        self.assertIn('Piece 1: fixture local original material is soft',manifest['remaining_issues'])


class GenerationBudgetTests(fixtures.PreflightTests):
    """A fresh run: failed calls keep their exact frozen inputs and respect the budget."""
    def test_failed_generation_budget_keeps_immutable_actual_inputs(self):
        first=j.prepare(self.root);self.assertEqual(first['attempt'],1)
        first_prompt=Path(first['prompt']).read_bytes()
        failure=self.put('failure.json',{'model_call_started':True,'error':'model returned no image'})
        self.assertEqual(j.record_failure(self.root,failure,1)['status'],'RETRY_REFERENCE')
        second=j.prepare(self.root);self.assertEqual(second['attempt'],2)
        self.assertEqual(Path(first['prompt']).read_bytes(),first_prompt)
        self.assertEqual(first['images'], second['images'])
        self.assertEqual(j.sha256(first['images'][0]['path']),first['images'][0]['sha256'])
        self.assertEqual(j.record_failure(self.root,failure,2)['status'],'RETRY_REFERENCE')
        j.prepare(self.root)
        self.assertEqual(j.record_failure(self.root,failure,3)['status'],'RETRY_REFERENCE')
        fourth=j.prepare(self.root);self.assertEqual(fourth['attempt'],4)
        self.assertEqual(j.record_failure(self.root,failure,4)['status'],'SELECT_BEST_AVAILABLE')
        # Failed actual calls count; a fifth request cannot be frozen.
        with self.assertRaisesRegex(ValueError,'budget exhausted|prepare artwork only'):j.prepare(self.root)
        self.assertFalse((self.root/'generation-inputs/attempt-5').exists())
        self.assertFalse((self.root/'delivery-manifest.json').exists())


def load_tests(loader, tests, pattern):
    suite=unittest.TestSuite()
    for cls in (JointWorkflowTests, GenerationBudgetTests):
        suite.addTests(cls(n) for n in cls.__dict__ if n.startswith('test_'))
    return suite


if __name__=='__main__':unittest.main()
