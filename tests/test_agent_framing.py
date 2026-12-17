"""The agent sets the admissible views, occupancy and visual sign-off remain binding."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from current_fixture import reviewed_choice, CurrentRunFixture
import joint_workflow as j
import material_candidates as mc
from material_framing import atlas, excluded, validate, visible_window
from material_selection import plan_materials, validate_selection


def frame(x, y=.5, **rest):
    return dict(dict(source_crop_id='sheet', center=[x,y], scales=[1.],
                     reason='The pale oval belongs on the rim.'), **rest)


class Framing(unittest.TestCase):
    def test_keep_checks_entire_visible_area_including_holes(self):
        visible = np.ones((100,100), bool)
        visible[48,49] = False
        matrix = np.array([[0.,-1.,100.],[1.,0.,0.]])
        self.assertFalse(visible_window([.4,.4,.6,.6], [100,100], matrix, visible))
        self.assertTrue(visible_window([.2,.2,.35,.35], [100,100], matrix, visible))
        self.assertFalse(visible_window([.8,.8,.9,.9], [200,200], matrix, visible))

    def test_exclusions_follow_original_stock_even_across_crop_aliases(self):
        index = {'detail':dict(_inventory_identity='shared', _inventory_size=[200,100],
                               source=dict(source_bbox=[.5,0,.5,1]))}
        win = [dict(source_crop_id='detail',box=[.1,.2,.2,.3])]
        foot = dict(identity='shared',bbox=[105,15,125,35],_mask=np.ones((20,20),bool))
        self.assertTrue(excluded(win,index,foot))
        foot['_mask'][5:15,5:15] = False
        self.assertFalse(excluded(win,index,foot))

    def test_no_silent_widening_or_bad_coordinates(self):
        for f in (frame(-.1), frame(.4, keep=[[0,0,1,0]]), frame(.2, scales=[0]),
                  frame(.1, reason=''), frame(.1, source_crop_id='unassigned'), frame(.4, typo=[])):
            with self.assertRaises(ValueError):
                validate(dict(source_crop_ids=['sheet'], frames=[f]))
        with self.assertRaises(ValueError):
            validate(dict(source_crop_ids=['sheet'], frames=[]))


class AgentWorkflow(CurrentRunFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan, self.roles = self.ready_for_materials()
        self.config = j.read(self.roles)
        self.config['pieces']['1'].update(texture_class='quiet', frames=[frame(.27),frame(.73)])
        self.config['pieces']['2'].update(texture_class='photo')

    def search(self):
        self.put('roles.json', self.config)
        with contextlib.redirect_stdout(io.StringIO()):
            return j.search(self.root,self.plan,self.base/'directed',self.roles)

    def test_exact_agent_frame_survives_native_preview_selection_and_geometry(self):
        report = atlas(self.root, self.base/'atlas')
        self.assertEqual(j.read(report['atlas'])['crops']['sheet']['number'],1)
        digest = j.sha256(self.plan)
        result = self.search()
        preview = j.read(result['selection_preview']['path'])
        meta = preview['framing']['1']
        self.assertTrue(Path(meta['sheet']['path']).is_file())
        self.assertEqual([a['agent_frame'] for a in meta['options']],[1,2])
        alternate = next(r for r in meta['options'] if r['candidate_id'] != preview['pieces']['1']['id'])
        proposal = result['report']
        request = dict(report_sha256=j.sha256(proposal), replace={'1':alternate['candidate_id']},
                       allow_moves=['2'])
        with self.assertRaisesRegex(ValueError, 'ordinary'):
            plan_materials(self.root, proposal, self.base/'bad', preview_choices=self.put(
                'bad.json',dict(request,allow_moves=['1'])))
        exact = plan_materials(self.root,proposal,self.base/'view',
                               preview_choices=self.put('inspect.json',request))
        selected = j.read(exact['report'])['candidate_ids']
        self.assertEqual(selected['1'],alternate['candidate_id'])
        decision = dict(report_sha256=j.sha256(proposal),reviewer='test',decision='SELECT',
                        native_size_inspected=True,native_preview=exact['native_preview'],
                        pieces={k:dict(candidate_id=cid,evidence='Inspected the rim and the left edge.')
                                for k,cid in selected.items()})
        with self.assertRaisesRegex(ValueError, 'agent_frame'):
            j.choose_materials(self.root,proposal,self.put('wrong.json',decision),self.base/'no-freeze')
        decision['pieces']['1']['agent_frame']=alternate['agent_frame']
        result=reviewed_choice(self.root,proposal,self.put('choose.json',decision),self.base/'freeze')
        chosen=validate_selection(j.read(result['piece_plan']))
        self.assertEqual(chosen['1']['id'],alternate['candidate_id'])
        self.assertEqual(chosen['1']['role']['texture_class'],'quiet')
        self.assertEqual(j.sha256(self.plan),digest)

    def test_no_fallback_even_when_packing_is_enabled(self):
        self.config['pieces']['1']['avoid_windows']=[dict(source_crop_id='sheet',box=[0,0,1,1])]
        result=self.search()
        self.assertIn('1',result['empty_piece_ids'])
        report=j.read(result['report'])
        self.assertEqual(j.read(report['proposals']['1']['path'])['candidates'],[])
        self.assertEqual(report['diagnostics']['1']['avoid_rejections'],2)

    def test_authorized_neighbour_stays_still_if_unobstructed(self):
        result = self.search()
        preview = j.read(result['selection_preview']['path'])
        initial = {k:row['id'] for k,row in preview['pieces'].items()}
        request = dict(report_sha256=j.sha256(result['report']),
                       replace={'1':initial['1']}, allow_moves=['2'])
        exact = plan_materials(self.root, result['report'], self.base/'same',
                               preview_choices=self.put('keep.json', request))
        self.assertEqual(exact['moved_piece_ids'], [])
        self.assertEqual(j.read(exact['report'])['candidate_ids'], initial)

    def test_direction_anchor_size_ladder_and_lock(self):
        result=self.search()
        rec=j.read(result['report'])
        stock=j.read(rec['inputs']['source_ledger']['path'])
        index=mc.index_sources(stock,derive_texture=False)
        reference=mc.SearchReference(index['sheet']['_image'])
        x,y=index['sheet']['effective_size']
        cut=np.ones((32,28),bool)
        role=dict(source_crop_ids=['sheet'], texture_class='photo',
                  frames=[frame(.5, at=[.25,.75], rotation_degrees=90, scales=[20.,2.,1.])])
        args=(dict(id='1',material_family='stone'),cut,cut,[0,0,28,32],reference,index,role)
        row=mc.search_candidates(*args)[0]
        self.assertEqual(row['scale'],2.)
        matrix=np.asarray(row['source_from_local_affine']).reshape(2,3)
        np.testing.assert_allclose(matrix@[7,24,1], [x*.5,y*.5])
        self.assertEqual(mc.search_candidates(*args,locked_footprints=[row['footprint']]),[])
        with self.assertRaisesRegex(ValueError,'substitute'):
            mc.search_candidates(*args,positions=[])
