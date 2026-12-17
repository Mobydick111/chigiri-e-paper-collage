"""Source-aware creative planning without density or inventory-count scoring."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import art_direction
from test_composition_policy import brief_fixture


def creative_brief():
    brief = brief_fixture()
    brief['source_crops'] = [dict(id='sheet', source_id='green-photo', bbox=[0, 0, 1, 1])]
    brief['material_regions'] = [dict(id='body', target_region='Unequal pepper lobes and bent stem',
                                     source_crop_id='sheet', allowed_native_marks='Short dark green type',
                                     stock_demand=dict(extent_px=[128,96],area_px=6000,pieces=2,
                                                       largest_piece=dict(size_px=[64,64],shape='rectangle')),
                                     reference_risks=dict(large_plane=True, identity_detail=True, surface_risk=False,
                                                          reason='Broad lobes and the defining bent stem need native-size proof.'))]
    brief['composition_candidates'] = [
        dict(summary='Side view: a long bent stem balances unequal hanging lobes',
             material_opportunities=[dict(source_crop_id='sheet', observed_feature='Short dark green type near an ink edge',
                                          picture_role='Separate darker stem cuts and broad green lobes')]),
        dict(summary='End view: the inset stem socket gathers four unequal lobes',
             material_opportunities=[dict(source_crop_id='sheet', observed_feature='Small dark green printed patch',
                                          picture_role='A dark socket encircled by separate lobe cuts')]),
    ]
    details = brief['visual_plan']['composition_development']['protected_details']
    brief['visual_plan']['composition_development']['detail_realisation'] = [
        dict(detail=details[0], region_ids=['body'], method='cut_shape',
             source_evidence=[dict(source_crop_id='sheet', observed_feature='Green ink edge beside short dark type')]),
        dict(detail=details[1], region_ids=['body'], method='cut_arrangement',
             source_evidence=[dict(source_crop_id='sheet', observed_feature='Neighbouring related green printed patches')]),
    ]
    return brief


RUN = dict(composition_policy_version=1,
           reference_development_policy_version=1)
class CreativeDevelopmentTests(unittest.TestCase):
    def test_rich_single_subject_and_one_material_can_be_valid_without_mutation(self):
        brief = creative_brief()
        before = copy.deepcopy(brief)
        art_direction.validate(brief, RUN)
        self.assertEqual(brief, before)
        # Variety of observation/realisation, not more objects or sheets, is required.
        self.assertEqual(len(brief['material_regions']), 1)

    def test_alternatives_need_distinct_summaries_and_observed_material_opportunities(self):
        for defect in ('duplicate', 'no_opportunities', 'unknown_crop', 'no_feature', 'no_role'):
            with self.subTest(defect=defect):
                brief = creative_brief()
                candidate = brief['composition_candidates'][1]
                if defect == 'duplicate':
                    candidate['summary'] = '  ' + brief['composition_candidates'][0]['summary'].upper() + '  '
                elif defect == 'no_opportunities':
                    candidate['material_opportunities'] = []
                else:
                    opportunity = candidate['material_opportunities'][0]
                    if defect == 'unknown_crop':
                        opportunity['source_crop_id'] = 'imaginary-sheet'
                    elif defect == 'no_feature':
                        opportunity['observed_feature'] = ''
                    else:
                        opportunity.pop('picture_role')
                with self.assertRaises(ValueError):
                    art_direction.validate(brief, RUN)

    def test_every_protected_detail_needs_an_assigned_physical_realisation(self):
        for defect in ('missing_detail', 'unknown_detail', 'unknown_region', 'source_swap', 'pattern_warp', 'empty_evidence'):
            with self.subTest(defect=defect):
                brief = creative_brief()
                rows = brief['visual_plan']['composition_development']['detail_realisation']
                if defect == 'missing_detail':
                    rows.pop()
                elif defect == 'unknown_detail':
                    rows[0]['detail'] = 'Unplanned decorative flakes'
                elif defect == 'unknown_region':
                    rows[0]['region_ids'] = ['unassigned-stem']
                elif defect == 'source_swap':
                    rows[0]['source_evidence'][0]['source_crop_id'] = 'another-sheet'
                elif defect == 'pattern_warp':
                    rows[0]['method'] = 'bend_native_print'
                else:
                    rows[0]['source_evidence'] = []
                with self.assertRaises(ValueError):
                    art_direction.validate(brief, RUN)

    def test_two_region_realisation_cannot_hide_an_unsupported_assigned_crop(self):
        brief = creative_brief()
        brief['source_crops'].append(dict(id='dark', source_id='dark-photo', bbox=[0, 0, 1, 1]))
        brief['material_regions'].append(dict(brief['material_regions'][0],id='stem', target_region='Stem socket', source_crop_id='dark',
                                             reference_risks=dict(large_plane=False, identity_detail=True,
                                                                  surface_risk=False, reason='Small defining socket.')))
        brief['visual_plan']['colour_plan']['subject_colours'].append(dict(
            region_id='stem', observed='Deep green stem socket', target='Deep green', source_crop_id='dark',
            grading_intent='Keep native printed green'))
        row = brief['visual_plan']['composition_development']['detail_realisation'][0]
        row['region_ids'].append('stem')
        with self.assertRaisesRegex(ValueError, 'cover every named region'):
            art_direction.validate(brief, RUN)
        row['source_evidence'].append(dict(source_crop_id='dark', observed_feature='Small deep green printed letters'))
        art_direction.validate(brief, RUN)

    def test_single_candidate_requires_a_stated_limitation(self):
        brief = creative_brief()
        observation = brief['composition_candidates'][0]
        specified = dict(summary='One specified pepper',
                         material_opportunities=observation['material_opportunities'])
        for candidate in (observation, specified):
            with self.subTest(candidate=candidate['summary']):
                brief['composition_candidates'] = [candidate]
                with self.assertRaisesRegex(ValueError, 'composition_candidate_limitation'):
                    art_direction.validate(brief, RUN)

        brief['composition_candidates'] = [observation]
        brief['composition_candidate_limitation'] = 'The user fixed this exact side-view composition.'
        art_direction.validate(brief, RUN)

    def test_reference_risks_are_decided_before_generation_including_low_risk_reason(self):
        brief = creative_brief()
        for risks in (None, dict(large_plane=False, identity_detail=False, surface_risk=0, reason='No broad planes'),
                      dict(large_plane=False, identity_detail=False, surface_risk=False, reason='')):
            with self.subTest(risks=risks):
                brief['material_regions'][0]['reference_risks'] = risks
                with self.assertRaisesRegex(ValueError, 'reference_risks'):
                    art_direction.validate(brief, RUN)
        brief['material_regions'][0]['reference_risks'] = dict(
            large_plane=False, identity_detail=False, surface_risk=False,
            reason='Claiming that the defining pepper body is low risk cannot override protected detail.')
        with self.assertRaisesRegex(ValueError, 'protected-detail.*identity_detail'):
            art_direction.validate(brief, RUN)
        brief = creative_brief()
        brief['material_regions'].append(dict(brief['material_regions'][0],
            id='secondary-patch', target_region='Small secondary green print patch', source_crop_id='sheet',
            reference_risks=dict(large_plane=False, identity_detail=False, surface_risk=False,
                                 reason='Small secondary patch has no protected identity or surface modelling role.')))
        brief['visual_plan']['colour_plan']['subject_colours'].append(dict(
            region_id='secondary-patch', observed='Secondary green printed colour', target='Related green',
            source_crop_id='sheet', grading_intent='Keep the native hue'))
        art_direction.validate(brief, RUN)

    def test_other_risk_flags_cannot_replace_protected_detail_declaration(self):
        brief = creative_brief()
        brief['material_regions'][0]['reference_risks'].update(
            large_plane=True, surface_risk=True, identity_detail=False)
        with self.assertRaisesRegex(ValueError, 'protected-detail.*identity_detail'):
            art_direction.validate(brief, RUN)


if __name__ == '__main__':
    unittest.main()
