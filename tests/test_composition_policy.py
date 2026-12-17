"""Composition planning stays separate from style and legacy run contracts."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / "scripts"))
import source_workflow as source
from composition_policy import check_version, validate_composition_brief


def brief_fixture():
    return {
        "composition_candidates": [{"summary": "A whole pepper viewed from its side"}],
        "composition_selection_reason": "The curved outline follows the available printed green stock.",
        "chosen_subject": "green pepper",
        "subject_structure": "One curved pepper with a short stem",
        "critical_features": [{"feature": "stem", "requirement": "Preserve its bent attachment", "source_support": []}],
        "global_value_structure": "green body and dark stem",
        "global_light_logic": "flat matte paper",
        "material_regions": [],
        "scene_exclusions": ["photographic scenery"],
        "visual_plan": {
          "composition_development": {
            "observed_structure": "A curved pepper wall folds around a darker inset stem socket.",
            "protected_details": ["Bent stem attachment", "Unequal lobes and the folded lower tip"],
            "internal_rhythm": "Follow the curved lobes with varied green print cuts and finer papers at the socket.",
            "selection_basis": "The unequal lobes and inward bend give the whole pepper a specific gesture.",
            "simplifications": []
          },
          "colour_plan": {
            "subject_colours": [{"region_id": "body", "observed": "Leaf green lobes with a darker green stem socket",
                "target": "Related fresh green midtones and deep green folds", "source_crop_id": "sheet",
                "grading_intent": "Preserve green native print, with bounded value variation at folds"}],
            "harmony": "Related green planes form one vegetable; small ink marks remain subordinate.",
            "value_structure": "Lighter convex lobes around a dark stem socket.",
            "temperature_and_chroma": "Slight warm/cool greens with fresh, restrained chroma variation.",
            "accent_policy": "The small dark socket anchors the stem without unrelated bright patches.",
            "support_relationship": "Warm white paper surrounds the green object without changing its hue."
          },
          "composition": {
            "state": "Whole and resting",
            "structure_or_relationship": "A broad body tapers toward the bent stem",
            "viewpoint": "Side view",
            "spatial_relationships": ["The bent stem emerges from the inset socket.",
                                      "The near lobe overlaps the far lobe at the tapered tip."],
            "placement": "Curves gently through the lower center",
            "support_space": "Exposed preset paper surrounds the pepper, with more room above",
            "framing": {"description": "Entire pepper visible", "frame_contacts": []},
            "canvas": [1536, 1024],
            "background_policy": "preset_only",
        }},
    }


class CompositionPolicyTests(unittest.TestCase):
    def test_single_candidate_and_single_object_are_valid_without_mutation(self):
        brief = brief_fixture()
        run = {"composition_policy_version": 1, "orientation": "auto"}
        before = copy.deepcopy((brief, run))
        resolved = validate_composition_brief(brief, run)
        self.assertEqual(resolved, {"canvas": [1536, 1024], "orientation": "landscape", "frame_contacts": []})
        self.assertEqual((brief, run), before)

    def test_related_separate_objects_and_declared_frame_contact_are_valid(self):
        brief = brief_fixture()
        brief["chosen_subject"] = "Toast and a small cup"
        composition = brief["visual_plan"]["composition"]
        composition["structure_or_relationship"] = "Large toast below a smaller separate cup"
        composition["framing"] = {"description": "Only the spoon handle enters from the right", "frame_contacts": ["right"]}
        resolved = validate_composition_brief(brief, {"composition_policy_version": 1})
        self.assertEqual(resolved["frame_contacts"], ["right"])

    def test_explicit_orientation_cannot_be_overridden_by_canvas(self):
        with self.assertRaisesRegex(ValueError, "explicitly requested"):
            validate_composition_brief(brief_fixture(), {"composition_policy_version": 1, "orientation": "portrait"})

    def test_original_auto_request_remains_auto_after_resolving_first_attempt(self):
        brief = brief_fixture()
        brief["visual_plan"]["composition"]["canvas"] = [1024, 1536]
        result = validate_composition_brief(brief, {
            "composition_policy_version": 1, "orientation": "landscape", "requested_orientation": "auto"})
        self.assertEqual(result["orientation"], "portrait")

    def test_missing_planning_decisions_are_rejected(self):
        for name in ("state", "structure_or_relationship", "viewpoint", "spatial_relationships", "placement", "support_space", "framing", "canvas", "background_policy"):
            with self.subTest(field=name):
                brief = brief_fixture()
                del brief["visual_plan"]["composition"][name]
                with self.assertRaises(ValueError):
                    validate_composition_brief(brief, {"composition_policy_version": 1})
        for name in ("composition_candidates", "composition_selection_reason"):
            with self.subTest(field=name):
                brief = brief_fixture()
                del brief[name]
                with self.assertRaises(ValueError):
                    validate_composition_brief(brief, {"composition_policy_version": 1})

    def test_invalid_background_canvas_and_frame_contacts_are_rejected(self):
        for field, value in (("background_policy", "generated_room"), ("canvas", [1536, 1536]),
                             ("canvas", [1536.0, 1024.0])):
            with self.subTest(field=field, value=value):
                brief = brief_fixture()
                brief["visual_plan"]["composition"][field] = value
                with self.assertRaises(ValueError):
                    validate_composition_brief(brief, {"composition_policy_version": 1})
        for contacts in (None, "right", ["center"], ["right", "right"]):
            with self.subTest(contacts=contacts):
                brief = brief_fixture()
                brief["visual_plan"]["composition"]["framing"]["frame_contacts"] = contacts
                with self.assertRaises(ValueError):
                    validate_composition_brief(brief, {"composition_policy_version": 1})

    def test_delivery_canvas_cannot_conflict_with_composition_canvas(self):
        brief = brief_fixture()
        brief["visual_plan"]["delivery_canvas"] = [1024, 1536]
        with self.assertRaisesRegex(ValueError, "delivery_canvas must match"):
            validate_composition_brief(brief, {"composition_policy_version": 1})

    def test_missing_or_unknown_versions_fail_closed(self):
        for version in (None, 0, 2, "1", True):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "unsupported"):
                check_version({"composition_policy_version": version})

    def test_initialization_records_requested_auto_orientation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "source.png"
            Image.new("RGB", (32, 32), "green").save(image)
            manifest = root / "material.json"
            manifest.write_text(json.dumps({"source_images": [{"id": "sheet", "path": str(image)}]}))
            run = source.initialize_run(manifest, root / "run", "fish", "chatgpt-imagegen")
            # Orientation follows the composition plan, never subject keywords such as "fish".
            self.assertEqual(run["orientation"], "auto")
            self.assertEqual(run["requested_orientation"], "auto")
            self.assertEqual(run["composition_policy_version"], 1)

if __name__ == "__main__":
    unittest.main()
