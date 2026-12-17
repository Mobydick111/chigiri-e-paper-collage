"""Validate the colour and simplification rules for a material plan."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import art_direction as direction
import joint_workflow as j
from current_fixture import CurrentRunFixture


class ArtDirectionTests(CurrentRunFixture, unittest.TestCase):
    def test_colour_plan_must_cover_bound_regions_without_substitution(self):
        before=copy.deepcopy(self.brief)
        run=j.read(self.root/'run.json')
        direction.validate(self.brief,run)
        self.assertEqual(self.brief,before)
        for value in ('another-sheet',None):
            brief=copy.deepcopy(self.brief)
            brief['visual_plan']['colour_plan']['subject_colours'][0]['source_crop_id']=value
            with self.assertRaisesRegex(ValueError,'assigned source crop'):direction.validate(brief,run)
        brief=copy.deepcopy(self.brief)
        brief['material_regions'].append(dict(brief['material_regions'][0],id='stem',target_region='bent stem',source_crop_id='sheet'))
        with self.assertRaisesRegex(ValueError,'cover every'):direction.validate(brief,run)

    def test_simplification_requires_an_artistic_reason_and_surviving_relationships(self):
        run=j.read(self.root/'run.json')
        brief=copy.deepcopy(self.brief)
        item=dict(change='Crop one distant background fragment outside the subject',
                  artistic_reason='Concentrate the curved lobes and bent stem in the chosen viewpoint',
                  preserved_relationships='Keep all unequal lobes, socket and folded lower tip')
        brief['visual_plan']['composition_development']['simplifications']=[item]
        direction.validate(brief,run)
        for field in item:
            broken=copy.deepcopy(brief)
            del broken['visual_plan']['composition_development']['simplifications'][0][field]
            with self.assertRaisesRegex(ValueError,field):direction.validate(broken,run)


if __name__=='__main__':unittest.main()
