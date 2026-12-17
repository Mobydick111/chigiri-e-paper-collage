"""Real review/brief bindings and repair routing, without image-provider calls."""
import copy
import tempfile
import unittest
from pathlib import Path
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
import joint_workflow as j
import reference_feedback as rf


class ReferenceFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base/'parent'
        self.root.mkdir()
        self.brief = dict(selection_mode='user_subject', chosen_subject='sleepy cat',
            subject_structure='Head rests on the raised paw.',
            source_crops=[dict(id='warm', source_id='photo', bbox=[0, 0, 1, 1])],
            material_regions=[dict(id='body', target_region='body', source_crop_id='warm')],
            visual_plan=dict(composition=dict(canvas=[1536, 1024], viewpoint='front'),
                composition_development=dict(internal_rhythm='Two broad equal bands.'),
                colour_plan=dict(harmony='Warm body against the pale SUPPORT.')))
        self.put(self.root/'subject-brief.json', self.brief)
        frozen = self.put(self.root/'frozen-brief.json', self.brief)
        self.art = self.root/'reference-attempt-1.png'
        Image.new('RGB', (120, 80), '#b78045').save(self.art)
        support = self.base/'support.png'
        Image.new('RGB', (120, 80), '#eee9df').save(support)
        manifest = self.put(self.base/'manifest.json', {})
        self.run = dict(reference_development_policy_version=1, surface_realizability_policy_version=1,
            subject_selection_policy_version=3,
            workflow='joint-outline-programmatic', rules_version=16,
            composition_policy_version=1, requested_orientation='auto',
            material_manifest=str(manifest), material_manifest_sha256=j.sha256(manifest),
            support_background=j.asset(support), backend='chatgpt-imagegen',
            reference_mode='art-then-guide', status='RETRY_REFERENCE')
        import case_budget
        case_budget.initialize(self.root,self.run)
        self.run['prompt_max_chars']=30000
        self.put(self.root/'run.json', self.run)
        self.item = dict(status='REVISE', image=j.asset(self.art), request=dict(
            reference_development_policy_version=1,
            composition_contract=dict(brief=j.asset(frozen))))
        self.review = dict(decision='REVISE', repair_kind='recompose_brief',
            image_sha256=j.sha256(self.art), stage='reference-composition',
            issues=['Two broad equal bands flatten the observed gesture.'],
            actions=['Recompose the cheek, paw and shoulder relationships.'],
            checks=dict(observed_detail_and_rhythm=dict(status='fail', observation='Equal repeated bands.'),
                        source_material_fidelity=dict(status='pass', observation='Actual stock compared.')),
            brief_feedback=[dict(issue='Equal bands obscure the leaning gesture.',
                fields=['visual_plan.composition_development.internal_rhythm'],
                required_change='Use unequal cut groups and overlapping cheek/paw shapes.')])

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        j.write(path, value)
        return path

    def freeze_review(self):
        ledger = self.put(self.root/'source-ledger.json', {})
        plan = self.put(self.root/'empty-trial-plan.json', dict(plan=dict(trials=[]), regions=[]))
        trials = self.put(self.root/'empty-trials.json', dict(artwork=self.item['image'],
            source_ledger=j.asset(ledger), brief=self.item['request']['composition_contract']['brief'],
            trial_plan=j.asset(plan), trials=[]))
        evidence = self.put(self.root/'material-evidence.json', dict(artwork=self.item['image'],
            source_ledger=j.asset(ledger), trials=j.asset(trials)))
        self.review['material_evidence'] = j.asset(evidence)
        review_path = self.put(self.root/'art-review.json', self.review)
        feedback = rf.validate_review(self.root, self.run, self.item, self.review, False)
        feedback['reference_review'] = j.asset(review_path)
        feedback_path = self.put(self.root/'reference-feedback-attempt-1.json', feedback)
        self.item.update(review=j.asset(review_path), reference_feedback=j.asset(feedback_path))
        self.put(self.root/'generation-record.json', dict(attempts=[self.item]))
        assessment = copy.deepcopy(self.review)
        assessment['reference_review'] = self.item['review']
        return self.put(self.base/'repair.json', assessment)

    def changed_brief(self):
        brief = copy.deepcopy(self.brief)
        brief['visual_plan']['composition_development']['internal_rhythm'] = (
            'Unequal warm cut groups turn the cheek over a raised paw; a long shoulder shape anchors the lean.')
        return brief


    def test_missing_or_unknown_marker_is_rejected_and_a_pass_needs_no_feedback(self):
        for version in (None, True, 0, 2, '1'):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'frozen request'):
                rf.check_version({rf.POLICY: version})
        stripped = copy.deepcopy(self.run);stripped.pop(rf.POLICY)
        with self.assertRaisesRegex(ValueError, 'frozen request'):
            rf.validate_review(self.root, stripped, self.item, {}, False)
        self.assertIsNone(rf.validate_review(self.root, self.run, self.item, {}, True))

    def test_monotony_and_harmony_require_a_located_brief_recomposition(self):
        for check in rf.RECOMPOSITION_CHECKS:
            for status in ('fail', 'uncertain'):
                with self.subTest(check=check, status=status):
                    review = copy.deepcopy(self.review)
                    review.update(repair_kind='edit_artwork', brief_feedback=[])
                    review['checks'] = {check:dict(status=status, observation='Located visual defect.')}
                    with self.assertRaisesRegex(ValueError, 'return to the brief'):
                        rf.validate_review(self.root, self.run, self.item, review, False)
        review = copy.deepcopy(self.review)
        review['brief_feedback'][0]['fields'] = ['visual_plan']
        with self.assertRaisesRegex(ValueError, 'locate'):
            rf.validate_review(self.root, self.run, self.item, review, False)
        review['brief_feedback'][0]['fields'] = ['visual_plan.old_repair_history']
        with self.assertRaisesRegex(ValueError, 'artwork fields'):
            rf.validate_review(self.root, self.run, self.item, review, False)

    def test_local_invented_texture_uses_edit_unless_the_brief_is_the_cause(self):
        self.review.update(repair_kind='edit_artwork', brief_feedback=[])
        self.review['checks'] = dict(source_material_fidelity=dict(status='fail', observation='Model invented fibres.'))
        feedback = rf.validate_review(self.root, self.run, self.item, self.review, False)
        self.assertEqual(feedback['repair_kind'], 'edit_artwork')
        assessment = self.freeze_review()
        with self.assertRaisesRegex(ValueError, 'mode must follow'):
            rf.validate_revision(self.root, self.run, assessment, j.read(assessment), 'regenerate', self.brief)
        result = rf.validate_revision(self.root, self.run, assessment, j.read(assessment), 'edit', self.brief)
        self.assertEqual(result['brief_changes'], [])

    def test_final_layout_notes_do_not_reroute_a_material_repair(self):
        self.review.update(repair_kind='edit_artwork', brief_feedback=[])
        self.review['checks'] = dict(
            source_material_fidelity=dict(status='fail', observation='Model invented fibres.'),
            composition=dict(status='fail', observation='Subject occupies too much of the canvas.'),
            preset_background_and_space=dict(status='uncertain', observation='Needs wider exterior space.'))
        feedback = rf.validate_review(self.root, self.run, self.item, self.review, False)
        self.assertEqual(feedback['repair_kind'], 'edit_artwork')
        self.assertEqual(feedback['failed_checks'], ['source_material_fidelity'])

    def test_unchanged_unrelated_or_whitespace_edits_do_not_count_as_recomposition(self):
        assessment = self.freeze_review()
        unchanged = copy.deepcopy(self.brief)
        unrelated = copy.deepcopy(self.brief)
        unrelated['subject_structure'] = 'Another description of the same isolated symbol.'
        whitespace = copy.deepcopy(self.brief)
        whitespace['visual_plan']['composition_development']['internal_rhythm'] = ' Two  broad equal bands.\n'
        for brief in (unchanged, unrelated, whitespace):
            with self.assertRaisesRegex(ValueError, 'targeted artwork field'):
                rf.validate_revision(self.root, self.run, assessment, j.read(assessment), 'regenerate', brief)

    def test_wrong_review_stale_feedback_and_wrong_mode_are_rejected(self):
        assessment = self.freeze_review()
        review = j.read(assessment)
        review['reference_review'] = j.asset(self.put(self.base/'invented-review.json', self.review))
        with self.assertRaisesRegex(ValueError, 'actual failed'):
            rf.validate_revision(self.root, self.run, assessment, review, 'regenerate', self.changed_brief())
        review = j.read(assessment)
        with self.assertRaisesRegex(ValueError, 'mode must follow'):
            rf.validate_revision(self.root, self.run, assessment, review, 'edit', self.changed_brief())
        Path(self.item['reference_feedback']['path']).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'asset changed'):
            rf.validate_revision(self.root, self.run, assessment, review, 'regenerate', self.changed_brief())

    def test_audit_only_change_inside_an_artwork_object_is_not_recomposition(self):
        self.review['brief_feedback'][0]['fields']=['visual_plan.composition_development']
        assessment=self.freeze_review()
        changed=copy.deepcopy(self.brief)
        changed['visual_plan']['composition_development']['planning_audit']='Extra reasoning without changing the picture'
        with self.assertRaisesRegex(ValueError,'targeted artwork field'):
            rf.validate_revision(self.root,self.run,assessment,j.read(assessment),'regenerate',changed)


if __name__ == '__main__':
    unittest.main()
