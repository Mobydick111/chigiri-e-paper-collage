"""Selection contracts use declared visual observations, not image recognition."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import subject_selection as ss
from test_creative_development import creative_brief


def selection_brief():
    b=creative_brief()
    b['source_crops'][0]['source_id']='sheet'
    b['subject_selection']=dict(atmosphere='A quiet green afternoon; anticipation of home',
        chosen_concept='A small pepper waiting beside an empty place',chosen_objects=['pepper'],
        source_observations=[dict(source_id='sheet',depicted_objects=['roof','cloth'],
                                  atmosphere='Muted green and suspended movement evoke waiting')])
    for c,concept,objects in zip(b['composition_candidates'],
            ['A small pepper waiting beside an empty place','A flower opening toward returning light'],
            [['pepper'],['flower']]):
        c.update(concept=concept,subject_objects=objects)
    b.update(selection_mode='reference_subject', reference_image=dict(source_id='blueprint', subject_bbox=[0,0,1,1],ignore_background=['room']))
    b['subject_selection']['user_request_quote']='A memory of home'
    return b


class SubjectSelectionTests(unittest.TestCase):
    def setUp(self):
        self.b=selection_brief()
        self.run={ss.POLICY:ss.VERSION,'reference_development_policy_version':1,'requested_subject':'A memory of home'}
        self.manifest=dict(source_images=[dict(id='sheet')])

    def validate(self,b=None,run=None):
        return ss.validate(b or self.b,run or self.run,self.manifest)

    def test_validation_does_not_change_the_brief(self):
        before=copy.deepcopy(self.b);self.validate();self.assertEqual(before,self.b)

    def test_same_source_object_type_is_allowed_with_new_observation(self):
        for tag in ('roof','cloth','  ROOF  '):
            with self.subTest(tag=tag):
                b=copy.deepcopy(self.b);b['composition_candidates'][0]['subject_objects']=[tag]
                b['subject_selection']['chosen_objects']=[tag]
                self.validate(b)

    def test_chosen_concept_must_be_one_of_the_actual_candidates(self):
        self.b['subject_selection']['chosen_concept']='Unreviewed literal roof'
        with self.assertRaisesRegex(ValueError,'match a reviewed candidate'):self.validate()

    def test_full_source_observations_are_required(self):
        for value in ([],[dict(source_id='unknown',depicted_objects=[])]):
            b=copy.deepcopy(self.b);b['subject_selection']['source_observations']=value
            with self.assertRaisesRegex(ValueError,'original'):self.validate(b)

    def test_designated_image_needs_actual_request_quote(self):
        b=copy.deepcopy(self.b);b['composition_candidates']=b['composition_candidates'][:2]
        b['composition_candidates'][0]['subject_objects']=['roof'];b['subject_selection']['chosen_objects']=['roof']
        b['subject_selection']['user_request_quote']='Recreate the roof in my photo'
        with self.assertRaisesRegex(ValueError,'actual user request'):self.validate(b)
        r=dict(self.run,requested_subject='Recreate the roof in my photo')
        self.validate(b,r)
        b['selection_mode']='user_specified_subject'
        with self.assertRaisesRegex(ValueError,'designated reference_subject'):self.validate(b,r)

    def test_blueprint_is_an_explicit_exception_and_not_material_inventory(self):
        self.manifest['source_images'].append(dict(id='blueprint'))
        self.b['composition_candidates']=self.b['composition_candidates'][:2]
        self.b.update(selection_mode='reference_subject',reference_image=dict(source_id='blueprint'))
        self.b['subject_selection']['user_request_quote']='Recreate my cat photo'
        self.validate(run=dict(self.run,requested_subject='Recreate my cat photo'))

    def test_missing_or_unknown_marker_is_rejected(self):
        for version in (None,True,1,2,'3'):
            with self.subTest(version=version),self.assertRaisesRegex(ValueError,'frozen request'):
                ss.check_version({ss.POLICY:version})
