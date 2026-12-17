"""Observation-first preparation, expressive data transport and frozen history."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import subject_selection as ss
from test_subject_selection import selection_brief


def observation_brief():
    b = selection_brief()
    b['subject_selection'].pop('atmosphere')
    b['subject_selection']['source_observations'][0].pop('atmosphere')
    concepts = [
        'Unequal pepper lobes gather below a bent stem; cut directions reveal the inward socket',
        'An opened pepper exposes pale ribs around grouped seeds; continuous papers contrast with granular cuts',
    ]
    for candidate, concept in zip(b['composition_candidates'], concepts):
        candidate.update(concept=concept, subject_objects=['pepper'], summary=concept)
    b['subject_selection'].update(chosen_concept=concepts[0], chosen_objects=['pepper'])
    return b


class ObservationSelectionTests(unittest.TestCase):
    def setUp(self):
        self.b = observation_brief()
        self.run = {'requested_subject':'A memory of home', ss.POLICY: 3, 'reference_development_policy_version': 1}
        self.manifest = dict(source_images=[dict(id='sheet')])

    def test_concrete_same_subject_observations_need_no_atmosphere_or_symbolism(self):
        before = copy.deepcopy(self.b)
        ss.validate(self.b, self.run, self.manifest)
        self.assertEqual(self.b, before)
        self.b['subject_selection']['atmosphere'] = ''
        ss.validate(self.b, self.run, self.manifest)

    def test_optional_atmosphere_still_has_a_defined_type(self):
        for target in (self.b['subject_selection'], self.b['subject_selection']['source_observations'][0]):
            target['atmosphere'] = ['not text']
            with self.assertRaisesRegex(ValueError, 'atmosphere must be text'):
                ss.validate(self.b, self.run, self.manifest)
            target.pop('atmosphere')

    def test_photo_grounded_selection_allows_same_object_types_but_requires_all_originals(self):
        self.b['composition_candidates'][1]['subject_objects'] = ['roof']
        ss.validate(self.b, self.run, self.manifest)
        self.b = observation_brief()
        self.manifest['source_images'].append(dict(id='uninspected'))
        with self.assertRaisesRegex(ValueError, 'all available originals'):
            ss.validate(self.b, self.run, self.manifest)
