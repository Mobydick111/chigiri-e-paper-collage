"""Evidence/operation gates and real prepare-review-repair policy inheritance."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import surface_realizability as surface


def native_effect():
    return dict(kind='source_print', appearance='Existing native green printing',
                artwork_bbox=[.2,.2,.3,.3], source_crop_id='sheet',
                source_bbox=[0,0,.5,.5], status='pass',
                observation='Located native marks retain direction and spacing in a rigid flat cut.')


class SurfaceValidationTests(unittest.TestCase):
    def setUp(self):
        self.brief={'material_regions':[dict(id='body',source_crop_id='sheet')]}
        self.review={'checks':{surface.CHECK:dict(status='pass',observation='Whole body inspected.')},
                     'material_regions':[dict(group='body',surface_observation='Full body including smooth interior inspected.',
                                               surface_effects=[native_effect()])]}

    def validate(self):
        return surface.validate(self.review,self.brief,{'sheet':{}})

    def test_native_print_or_gradient_is_allowed_without_new_lighting(self):
        self.assertTrue(self.validate())
        self.review['material_regions'][0]['surface_effects'][0]['appearance']='Existing smooth printed gradient'
        self.assertTrue(self.validate())

    def test_native_origin_must_be_assigned_and_located(self):
        effect=self.review['material_regions'][0]['surface_effects'][0]
        effect['source_crop_id']='other'
        with self.assertRaisesRegex(ValueError,'assigned source'):self.validate()
        effect['source_crop_id']='sheet';effect['source_bbox']=[.8,.8,.5,.5]
        with self.assertRaisesRegex(ValueError,'outside image'):self.validate()
        effect.pop('source_bbox')
        with self.assertRaisesRegex(ValueError,'source_bbox'):self.validate()

    def test_descriptive_group_label_uses_the_bound_region_identity(self):
        self.review['material_regions'][0]['group']='green head comparison'
        evidence=[dict(group='green head comparison',material_region_id='body')]
        self.assertTrue(surface.validate(self.review,self.brief,{'sheet':{}},evidence))
        evidence[0]['material_region_id']='unassigned'
        with self.assertRaisesRegex(ValueError,'bind every assigned'):
            surface.validate(self.review,self.brief,{'sheet':{}},evidence)

    def test_similar_material_or_passing_trial_does_not_replace_effect_review(self):
        self.review['material_regions'][0].update(trial_inspected=True,trial_observation='Similar texture passed.')
        self.review['material_regions'][0].pop('surface_effects')
        with self.assertRaisesRegex(ValueError,'surface_effects'):self.validate()
        self.review['material_regions'][0]['surface_effects']=[]
        self.review['material_regions'][0].pop('surface_observation')
        with self.assertRaisesRegex(ValueError,'full-region'):self.validate()

    def test_unsupported_light_cannot_be_hidden_by_generic_pass(self):
        effect=self.review['material_regions'][0]['surface_effects'][0]
        effect.update(kind='unsupported',appearance='New concavity lighting inside one paper')
        with self.assertRaisesRegex(ValueError,'cannot pass'):self.validate()
        effect.update(status='fail',required_change='Remove the existing radial lightmap; use separate source-backed cuts.')
        self.assertFalse(self.validate())
        effect['status']='uncertain'
        self.assertFalse(self.validate())

    def test_only_declared_alpha_shadows_with_consistent_direction_are_allowed(self):
        effect=dict(kind='contact_shadow',appearance='Paper overlap shadow',artwork_bbox=[.2,.2,.3,.3],
                    status='pass',observation='Shadow from declared flat-paper contour falls onto the lower paper.',
                    operation='alpha_contact_shadow',caster_region_ids=['body'],shadow_direction=[1,2])
        effects=self.review['material_regions'][0]['surface_effects'];effects[:]=[effect,copy.deepcopy(effect)]
        effects[1]['shadow_direction']=[.5,1]
        self.assertTrue(self.validate())
        effects[1]['shadow_direction']=[-1,-2]
        with self.assertRaisesRegex(ValueError,'consistent direction'):self.validate()
        effects.pop();effect['operation']='curved_object_lightmap'
        with self.assertRaisesRegex(ValueError,'alpha_contact_shadow'):self.validate()
        effect['operation']='alpha_contact_shadow';effect['caster_region_ids']=['invented']
        with self.assertRaisesRegex(ValueError,'declared caster'):self.validate()

    def test_discrete_cuts_and_official_paper_edges_are_valid_realizations(self):
        effect=self.review['material_regions'][0]['surface_effects'][0]
        effect.update(kind='cut_arrangement',operation='separate_flat_cuts',region_ids=['body'])
        self.assertTrue(self.validate())
        effect.update(kind='paper_edge',operation='v6_paper_edge')
        self.assertTrue(self.validate())
        effect['operation']='painted_white_outline'
        with self.assertRaisesRegex(ValueError,'v6_paper_edge'):self.validate()


if __name__=='__main__':unittest.main()
