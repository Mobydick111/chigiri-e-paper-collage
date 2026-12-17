"""Group intentions, physical trials and reversible v2 mask comparisons."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from current_fixture import reviewed_choice, CurrentRunFixture
import joint_workflow as j
import album_workflow as album
from material_groups import expand, expand_evidence, review_reasons
from material_revision import _check_delta
from material_selection import plan_materials


class Groups(unittest.TestCase):
    def test_preferences_do_not_override_assignments_or_explicit_choices(self):
        groups = {'fruit':dict(piece_ids=['1','2','3'], accent_piece_ids=['2'], reason='Warm highlights',
            primary_source_crop_ids=['a'], backup_source_crop_ids=['b'], role=dict(direction_degrees=20))}
        args = [dict(material_groups=groups,pieces={'2':dict(source_crop_ids=['c'],direction_degrees=50)}),
                [dict(id='1'),dict(id='2'),dict(id='3')], {'3':dict(source_crop_id='c')},
                dict(a={},b={},c={})]
        roles, grouping = expand(*args)
        self.assertEqual(roles['1']['source_crop_ids'],['a','b'])
        self.assertEqual(roles['1']['preferred_source_crop_ids'],['a'])
        self.assertEqual(roles['2']['direction_degrees'],50)
        self.assertEqual(roles['3']['source_crop_ids'],['c'])
        self.assertEqual(grouping['focus_piece_ids'],['2'])
        masks = {str(i):np.ones((4,4),bool) for i in range(15)}
        rows = {'1':{}, '2':{}, '3':dict(grading_diagnostics=dict(texture_ratio=None))}
        flags = review_reasons({}, grouping, rows, masks)
        self.assertEqual(set(flags),{'2','3'})
        flagged = review_reasons({}, grouping, rows, masks, wider={'1': {}})
        self.assertEqual(flagged['1'], ['compare wider photo'])
        decision = dict(pieces={k:dict(candidate_id=k) for k in rows},
                        group_evidence={'fruit':'The same light sweeps over the left edges.'})
        with self.assertRaisesRegex(ValueError,'2:'):
            expand_evidence(decision,grouping,flags)
        self.assertEqual(decision['pieces']['1']['evidence_group'],'fruit')
        decision['pieces']['2']['evidence']='Distinct bright native highlight.'
        with self.assertRaisesRegex(ValueError,'3:'):
            expand_evidence(decision,grouping,flags)
        args[0]['pieces']['3']=dict(source_crop_ids=['a'])
        with self.assertRaisesRegex(ValueError,'inherited'):
            expand(*args)
        groups['duplicate']=groups['fruit']
        with self.assertRaisesRegex(ValueError,'distinct'):
            expand(*args)

    def test_detail_requires_small_independent_predeclared_paper_and_preserves_holes(self):
        before = np.zeros((120,120),np.uint16)
        before[10:110,10:80]=1
        before[60:70,90:100]=2
        after = before.copy()
        after[58:60,94:96]=2
        outline=dict(regions=[dict(id=1),dict(id=2,secondary_detail=True)],critical_features=[])
        change=dict(operation='detail',piece_id='2')
        _check_delta(before,after,outline,change,False)
        with self.assertRaisesRegex(ValueError,'identity'):
            _check_delta(before,after,outline,change,True)
        outline['regions'][0]['identity']=True
        _check_delta(before,after,outline,change,True)
        for y,x in ((65,95),(90,95),(25,30)):
            wrong=after.copy()
            wrong[y,x]=0 if before[y,x] else 2
            with self.assertRaises(ValueError):
                _check_delta(before,wrong,outline,change,False)
        outline['regions'][1]['secondary_detail']=False
        with self.assertRaisesRegex(ValueError,'predeclared'):
            _check_delta(before,after,outline,change,False)


class MaterialTrials(CurrentRunFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.brief.update(selection_mode='user_subject',user_request_quote=self.user_subject,
                          artwork_prompt='A folded paper fan.\n\n'+album.fixed_style())
        self.brief.pop('reference_image',None)
        self.put('run/subject-brief.json',self.brief)
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan, roles = self.ready_for_materials()
        self.config = j.read(roles)
        self.config['material_groups'] = dict(seed=dict(piece_ids=['1','2'],accent_piece_ids=['1'],
            reason='Seed colour from the same sheet, highlight on the first.',
            primary_source_crop_ids=['sheet']))
        self.config['pieces']['1']['motif_windows']=[dict(source_crop_id='sheet',
               box=[.46,.46,.53,.53],reason='Curved highlight at centre')]
        self.roles = self.put('group-roles.json',self.config)
        self.search = self.run_search('grouped',self.plan)
        self.original = j.read(self.search['report'])
        self.preview = j.read(self.original['selection_preview']['path'])
        self.outline = j.read(self.plan)['outline_plan']['path']

    def run_search(self,name,plan):
        with contextlib.redirect_stdout(io.StringIO()):
            return j.search(self.root,plan,self.base/name,self.roles)

    def decide(self, name, search, ids, **extra):
        data = dict(report_sha256=j.sha256(search['report']), decision='SELECT', reviewer='test',
                    native_size_inspected=True, pieces={k:dict(candidate_id=cid,evidence='Observed grain.')
                                                       for k,cid in ids.items()}, **extra)
        return reviewed_choice(self.root,search['report'],self.put(name+'.json',data),self.base/name)

    def exact(self, name, search, ids):
        receipt = plan_materials(self.root,search['report'],self.base/name,
            preview_choices=self.put(name+'.json',dict(report_sha256=j.sha256(search['report']),candidate_ids=ids)))
        return receipt['native_preview']

    def revise(self, name, mode='seam', decision='ACCEPT'):
        with Image.open(self.base/'labels.png') as source:
            labels = np.array(source)
        if mode=='seam':
            labels[280:292,432:434]=1
        else:
            labels[256:270,384:398]=3
        path=self.base/(name+'.png')
        Image.fromarray(labels.astype('uint16')).save(path)
        rev=dict(operation=mode, piece_id='1',labels=j.asset(path),search_report=j.asset(self.search['report']),
                 motif_window=0,motif='Highlight',fit_problem='Seam truncates the curve',
                 review_evidence='Both anchors unchanged.',child=dict(id=3,description='Highlight'))
        result=j.revise_outline(self.root,self.outline,self.put(name+'.json',rev),self.base/name)
        current=j.read(self.root/'run.json')
        self.assertEqual(result['status'],'AWAITING_LOCAL_MASK_REVIEW')
        with self.assertRaisesRegex(ValueError,'unchanged reviewed geometry'):
            self.run_search(name+'-unreviewed',result['piece_plan'])
        return album.review_geometry(self.root,current,self.put(name+'-review.json',dict(
            decision=decision,piece_plan_sha256=j.sha256(result['piece_plan']),
            thin_structures={'rectangle': dict(mode='flat', observation='Flat adjoining colour fields have no exposed side.')},
            reference_overlay='Contour preserved.',stacked_masks='Both anchors visible.')))['piece_plan']

    def test_photo_group_search_expands_single_scale_hint_and_publishes_area(self):
        self.config['search_config'].pop('scales')
        self.config['material_groups']['seed']['role'] = {'texture_class':'photo'}
        self.config['pieces']['2']['candidate_positions'] = [
            dict(source_crop_id='sheet',scale=1.,x=32.,y=32.,rotation_degrees=0.)]
        self.put('group-roles.json',self.config)
        result = self.run_search('photo',self.plan)
        report = j.read(result['report'])
        rows = j.read(report['proposals']['2']['path'])['candidates']
        self.assertTrue(any(row['scale']>1 for row in rows))
        self.assertIn(1.,{row['scale'] for row in rows})
        self.assertLessEqual(report['diagnostics']['2']['exact_proposals_checked'],16)
        preview = j.read(result['selection_preview']['path'])
        picked = next(row for row in rows if row['id']==preview['pieces']['2']['id'])
        self.assertEqual(preview['pieces']['2']['visible_source_fraction'],
                         picked['features']['visible_source_fraction'])
        self.assertEqual(preview['pieces']['2']['scale'],picked['scale'])
        self.assertIn('wider_photo_options',preview)
        for key in preview['wider_photo_options']:
            self.assertIn('compare wider photo',preview['individual_review'][key])

    def test_actual_variants_focus_cache_and_native_binding(self):
        options = self.preview['trial_binding']['options']
        self.assertEqual(len(options),3)
        self.assertEqual(options[0]['grade_fit']['1'],self.preview['pieces']['1']['grade_fit'])
        self.assertEqual(len({v['candidate_ids']['1'] for v in options}),3)
        self.assertEqual(len({v['candidate_ids']['2'] for v in options}),1)
        self.assertLessEqual(self.original['diagnostics']['1']['exact_proposals_checked'],16)
        first = j.read(self.original['proposals']['1']['path'])['candidates']
        self.assertTrue(any(v['motif_coverage'] > .8 for v in first))
        self.assertTrue(any(v['motif_coverage'] == 0 for v in first))
        counts=j.read(self.root/'run.json')['case_usage']
        self.config['material_groups']['seed']['reason']='Updated visual note only.'
        self.put('group-roles.json',self.config)
        cached=self.run_search('again',self.plan)
        self.assertEqual(cached['cache_hits'],2)
        self.assertEqual(self.search['trial_board'],cached['trial_board'])
        self.assertEqual(j.read(self.root/'run.json')['case_usage'],counts)
        other = options[1]['candidate_ids']
        with self.assertRaisesRegex(ValueError,'preview-choices'):
            self.decide('unseen',self.search,other)
        preview=self.exact('native',self.search,other)
        self.assertEqual(j.read(preview['path'])['grade_fit']['1'],options[1]['grade_fit']['1'])
        with self.assertRaisesRegex(ValueError,'native_preview differs'):
            self.decide('mixed',self.search,options[2]['candidate_ids'],native_preview=preview)
        result=self.decide('accepted',self.search,other,native_preview=preview)
        self.assertEqual(result['status'],'READY_FOR_ASSEMBLY')
        self.assertEqual(j.read(self.root/'run.json')['case_usage'],counts)
        self.assertEqual(j.read(self.root/'run.json')['material_lock'], {'1':'sheet','2':'sheet'})
        self.config['pieces']['1']['source_crop_ids']=['another']
        self.put('group-roles.json',self.config)
        with self.assertRaisesRegex(ValueError,'inherited'):
            self.run_search('old-plan-source-swap',self.plan)
        with self.assertRaisesRegex(ValueError,'before material selection'):
            self.revise('late')

    def test_reject_or_coverage_failure_keeps_original_then_choose_base(self):
        before=j.read(self.root/'run.json')['locked_geometry']
        self.assertEqual(Path(self.revise('reject',decision='REVISE')),self.plan.resolve())
        staged=self.revise('seam')
        result=self.run_search('new-seam',staged)
        options=j.read(result['selection_preview']['path'])['trial_binding']['options']
        self.assertEqual(options[0]['baseline_report'],j.asset(self.search['report']))
        self.assertEqual(j.read(self.root/'run.json')['locked_geometry'],before)
        with self.assertRaisesRegex(ValueError,'unchanged reviewed geometry'):
            j.preflight_coverage(self.root,result['piece_plan'],self.base/'early')
        proposal=j.read(result['report'])
        picks=j.read(proposal['proposals']['1']['path'])['candidates']
        marked={c['id'] for c in picks if c['motif_coverage']>0}
        ids=next(opt['candidate_ids'] for opt in options[1:] if opt['candidate_ids']['1'] in marked)
        exact=self.exact('revision-preview',result,ids)
        with self.assertRaisesRegex(ValueError,'local comparison'):
            self.decide('no-comparison',result,ids,native_preview=exact)
        with patch('assembly_core.coverage_precheck',return_value=dict(status='FAIL',gaps=[{}])):
            failed=self.decide('failed',result,ids,native_preview=exact,comparison_evidence='Better curve.')
        self.assertEqual(failed['status'],'NEEDS_GEOMETRY_REVISION')
        self.assertNotIn('material_lock',j.read(self.root/'run.json'))
        self.decide('base',self.search,options[0]['candidate_ids'])
        self.assertEqual(j.read(self.root/'run.json')['locked_geometry'],before)
        with self.assertRaisesRegex(ValueError,'unchanged reviewed geometry'):
            self.run_search('stale',staged)

    def test_split_reserves_unchanged_stock_then_promotes_after_selection(self):
        split=self.revise('split','split')
        run=j.read(self.root/'run.json')
        self.assertEqual(set(run['trial_geometry']['parent']['changed_piece_ids']),{'1','3'})
        self.assertEqual(j.read(split)['pieces'][1]['source_crop_id'],'sheet')
        search=self.run_search('trial-split',split)
        report=j.read(search['report'])
        self.assertEqual(report['locked_piece_ids'],['2'])
        self.assertEqual(j.read(report['proposals']['2']['path'])['candidates'][0]['id'],
                         self.preview['pieces']['2']['id'])
        options=j.read(search['selection_preview']['path'])['trial_binding']['options']
        pool=j.read(report['proposals']['1']['path'])['candidates']
        marked={c['id'] for c in pool if c['motif_coverage']>0}
        ids=next(opt['candidate_ids'] for opt in options[1:] if opt['candidate_ids']['1'] in marked)
        chosen=self.decide('use-split',search,ids,native_preview=self.exact('split-preview',search,ids),
                           comparison_evidence='Clearer curved highlight, same silhouette.')
        self.assertEqual(chosen['status'],'READY_FOR_ASSEMBLY')
        self.assertEqual(j.read(self.root/'run.json')['locked_geometry'],run['trial_geometry']['digest'])
        self.assertEqual(j.preflight_coverage(self.root,chosen['piece_plan'],self.base/'preflight')['status'],'PASS')
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(j.assemble(self.root,chosen['piece_plan'])['status'],'AWAITING_FINAL_REVIEW')
        with self.assertRaisesRegex(ValueError,'unchanged reviewed geometry'):
            self.run_search('old',self.plan)

    def test_window_or_focus_change_only_resamples_what_is_needed(self):
        before=j.read(self.root/'run.json')['case_usage']['material_searches']
        self.config['trial_focus'] = {'piece_ids':['2']}
        self.put('group-roles.json',self.config)
        result=self.run_search('focus',self.plan)
        self.assertEqual(result['searched_piece_count'],0)
        self.assertEqual(j.read(self.root/'run.json')['case_usage']['material_searches'],before)
        self.config['pieces']['1']['motif_windows'][0]['box']=[.12,.12,.2,.2]
        self.put('group-roles.json',self.config)
        result=self.run_search('moved',self.plan)
        self.assertEqual(result['searched_piece_count'],1)
        self.assertEqual(result['cache_hits'],1)
        self.assertEqual(j.read(self.root/'run.json')['case_usage']['material_searches'],before+1)

    def test_direct_route_refuses_revision_and_tampering_fails(self):
        from material_revision import stage
        with self.assertRaisesRegex(ValueError,'direct reference'):
            stage(self.root,dict(reference_import=True),None,None,None)
        trial=self.revise('pending')
        with (self.base/'pending.json').open('a') as stream:
            stream.write(' ')
        with self.assertRaisesRegex(ValueError,'changed'):
            self.run_search('tampered',trial)
