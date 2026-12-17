"""Safe artistic splits preserve shape but invalidate changed physical cuts."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from geometry_revision import revise, load_retained_candidates, _geometry_digest
from material_candidates import _freeze_material
from outline_workflow import build


class GeometryRevisionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        return path

    def save(self, name, array):
        path = self.root / name
        Image.fromarray(array).save(path)
        return path

    def asset(self, path):
        return {'path': str(path), 'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}

    def fixture(self):
        labels = np.zeros((50, 100), np.uint16)
        labels[5:20, 5:20] = 1
        labels[5:45, 20:60] = 2
        labels[30:35, 35:40] = 0
        labels[5:45, 70:95] = 3
        reference = self.save('reference.png', np.full((50, 100, 3), 175, np.uint8))
        plan = {'version': 1, 'reference': self.asset(reference),
                'labels': self.asset(self.save('original-labels.png', labels)),
                'subject_mask': self.asset(self.save('subject.png', np.uint8(labels > 0) * 255)),
                'canvas': [100, 50],
                'regions': [{'id': key, 'z': key, 'description': f'paper {key}',
                             'material_family': 'indigo', 'source_crop_id': 'cloth',
                             'material_region_id': 'coat'} for key in (1, 2, 3)],
                'critical_features': [
                    {'id': 'curved-body', 'kind': 'connection', 'ids': [2],
                     'bbox': [20, 5, 60, 45], 'points': [[30, 10], [30, 40]],
                     'status': 'PASS', 'evidence': 'body remains connected across its light transition'},
                    {'id': 'true-hole', 'kind': 'hole', 'bbox': [34, 29, 41, 36],
                     'points': [[37, 32]], 'status': 'PASS', 'evidence': 'intentional enclosed opening'},
                    {'id': 'separate-tip', 'kind': 'part', 'ids': [3], 'bbox': [70, 5, 95, 45],
                     'status': 'PASS', 'evidence': 'separate tip is visible'}],
                'review': {'status': 'PASS', 'evidence': 'native shape and all feature anchors inspected'}}
        parent = self.write('parent-outline.json', plan)
        revised = labels.copy()
        revised[labels == 2] = 4
        revised[(labels == 2) & (np.indices(labels.shape)[0] >= 22)] = 5
        features = copy.deepcopy(plan['critical_features'])
        features[0]['ids'] = [4, 5]
        features[0]['evidence'] = 'two papers retain the same body and connected anchor path'
        revision = {'version': 1, 'parent_outline_plan': self.asset(parent),
                    'labels': self.asset(self.save('child-labels.png', revised)),
                    'splits': [{'parent_piece_id': '2',
                                'split_reason': 'use a lighter native weave above the bend and darker print below',
                                'children': [{'id': 4, 'description': 'upper light-turn paper'},
                                             {'id': 5, 'description': 'lower shadow paper'}]}],
                    'critical_features': features,
                    'review': {'status': 'PASS', 'evidence': 'split follows form; silhouette, hole and anchors unchanged'}}
        return parent, revision, revised

    def run_revision(self, parent, revision, prior=None):
        return revise(parent, self.write('revision.json', revision), self.root / 'revised', prior)

    def test_valid_split_rebuilds_full_cuts_and_records_lineage(self):
        parent, revision, revised = self.fixture()
        result = self.run_revision(parent, revision)
        piece_plan = json.loads(Path(result['piece_plan']).read_text())
        manifest = json.loads(Path(result['manifest']).read_text())
        rows = {row['id']: row for row in piece_plan['pieces']}
        self.assertEqual([row['id'] for row in piece_plan['pieces']], ['1', '4', '5', '3'])
        np.testing.assert_array_equal(np.asarray(Image.open(piece_plan['labels']['path'])), revised)
        for key in ('4', '5'):
            self.assertEqual(rows[key]['parent_piece_id'], '2')
            self.assertEqual(rows[key]['reference_region_id'], '2')
            self.assertEqual(rows[key]['art_group_id'], '2')
            self.assertEqual(rows[key]['preferred_source_crop_ids'], ['cloth'])
            self.assertEqual(rows[key]['source_crop_id'], 'cloth')
            self.assertEqual(rows[key]['required_source_crop_ids'], ['cloth'])
            self.assertEqual(rows[key]['material_region_id'], 'coat')
            self.assertNotIn('frozen_material', rows[key])
            self.assertEqual(rows[key]['split_reason'], revision['splits'][0]['split_reason'])
        self.assertEqual(result['retained_piece_ids'], ['3'])
        self.assertEqual(result['invalidated_piece_ids'], ['1', '2'])
        self.assertEqual(manifest['changed_full_cut_neighbor_ids'], ['1'])
        self.assertEqual(manifest['unchanged_visible_piece_ids'], ['1', '3'])
        self.assertTrue(all(row['status'] == 'PASS' for row in piece_plan['critical_features']))

    def test_geometry_digest_survives_json_piece_count_key_roundtrip(self):
        parent, _, _ = self.fixture()
        plan = build(parent, self.root / 'digest-build')
        plan['critical_features'][0]['observed_pixels'] = {2: 120, 10: 80, 101: 40}
        persisted = json.loads(json.dumps(plan))
        self.assertEqual(_geometry_digest(plan, self.root),
                         _geometry_digest(persisted, self.root))
        persisted['critical_features'][0]['observed_pixels']['10'] += 1
        self.assertNotEqual(_geometry_digest(plan, self.root),
                            _geometry_digest(persisted, self.root))

    def test_hole_or_silhouette_change_is_rejected(self):
        parent, revision, revised = self.fixture()
        revised[32, 37] = 5
        revision['labels'] = self.asset(self.save('filled-hole.png', revised))
        with self.assertRaisesRegex(ValueError, 'silhouette and true holes'):
            self.run_revision(parent, revision)

    def test_missing_parent_coverage_cannot_be_hidden_as_an_unsplit_neighbor(self):
        parent, revision, revised = self.fixture()
        revised[10, 30] = 1
        revision['labels'] = self.asset(self.save('stolen-parent.png', revised))
        with self.assertRaisesRegex(ValueError, 'exactly cover their parent'):
            self.run_revision(parent, revision)

    def test_critical_identity_mapping_requires_new_review(self):
        parent, revision, _ = self.fixture()
        revision.pop('critical_features')
        with self.assertRaisesRegex(ValueError, 'freshly reviewed critical_features'):
            self.run_revision(parent, revision)

    def test_cannot_reuse_parent_id_or_omit_critical_anchors(self):
        parent, revision, _ = self.fixture()
        bad = copy.deepcopy(revision)
        bad['splits'][0]['children'][0]['id'] = 2
        with self.assertRaisesRegex(ValueError, 'fresh'):
            self.run_revision(parent, bad)
        bad = copy.deepcopy(revision)
        bad['critical_features'][0]['points'] = [[30, 10]]
        with self.assertRaisesRegex(ValueError, 'anchors'):
            self.run_revision(parent, bad)

    def test_child_cannot_supply_a_frozen_parent_approval(self):
        parent, revision, _ = self.fixture()
        revision['splits'][0]['children'][0]['frozen_material'] = {'pretend': 'approved'}
        with self.assertRaisesRegex(ValueError, 'cannot supply'):
            self.run_revision(parent, revision)

    def test_explicit_required_source_survives_split(self):
        parent, revision, _ = self.fixture()
        original = json.loads(parent.read_text())
        original['regions'][1]['source_constraint'] = 'required'
        parent = self.write('parent-outline.json', original)
        revision['parent_outline_plan'] = self.asset(parent)
        result = self.run_revision(parent, revision)
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        for key in ('4', '5'):
            self.assertEqual(rows[key]['source_constraint'], 'required')
            self.assertEqual(rows[key]['source_crop_id'], 'cloth')

    def allocated_parent(self, parent):
        plan = build(parent, self.root / 'parent-build')
        source_path = self.save('cloth.png', np.full((50, 100, 3), 170, np.uint8))
        source = {'path': str(source_path), 'original_path': str(source_path),
                  'source_bbox': [0, 0, 100, 50], 'source_id': 'original',
                  'physical_sheet_id': 'sheet', 'inventory_size': [100, 50],
                  'source_resolution': {'width': 100, 'height': 50}}
        reference = Image.open(plan['reference']['path']).convert('RGB')
        selected = {}
        for row in plan['pieces']:
            key = row['id']
            row.update(source_crop_id='cloth', source_from_canvas_affine=[1, 0, 0, 0, 1, 0],
                       grading_group=key, sampling_algorithm='bicubic-v1')
            visible = np.asarray(Image.open(row['visible_mask'])) > 0
            full = np.asarray(Image.open(row['full_mask'])) > 0
            evidence = {'raw': self.asset(source_path), 'graded': self.asset(source_path),
                        'reference': self.asset(plan['reference']['path'])}
            candidate = {'id': key + '-0001', 'source_crop_id': 'cloth',
                         'source_from_canvas_affine': row['source_from_canvas_affine'],
                         'grading_group': key, 'grading_profile': {}, 'grading_config': {},
                         'evidence': evidence, 'role': {}, 'sampling_algorithm': 'bicubic-v1'}
            candidate['frozen_material'] = _freeze_material(row, candidate, self.root, source,
                                                            reference, visible, full, [0, 0, 100, 50])
            row['frozen_material'] = candidate['frozen_material']
            selected[key] = candidate
        report = {'version': 2, 'inputs': {'reference': self.asset(plan['reference']['path'])},
                  'reference_sha256': plan['reference']['sha256'],
                  'allocation': {'selected': selected}}
        plan['material_candidate_record'] = self.asset(self.write('parent-materials.json', report))
        return self.write('parent-allocated.json', plan), source, reference

    def prior_with_source_role(self, parent, version, allowed):
        prior, _, _ = self.allocated_parent(parent)
        plan = json.loads(prior.read_text())
        report = json.loads(Path(plan['material_candidate_record']['path']).read_text())
        plan['rules_version'] = version
        row = next(row for row in plan['pieces'] if row['id'] == '2')
        row['frozen_material']['role'] = {'source_crop_ids': allowed}
        candidate = report['allocation']['selected']['2']
        candidate['role'] = {'source_crop_ids': allowed}
        candidate['frozen_material'] = copy.deepcopy(row['frozen_material'])
        plan['material_candidate_record'] = self.asset(self.write('parent-materials.json', report))
        return self.write('parent-allocated.json', plan)

    def test_v16_explicit_source_list_is_inherited_from_prior_role(self):
        parent, revision, _ = self.fixture()
        prior = self.prior_with_source_role(parent, 16, ['cloth', 'paper'])
        result = self.run_revision(parent, revision, prior)
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        for key in ('4', '5'):
            self.assertEqual(rows[key]['required_source_crop_ids'], ['cloth'])

    def test_legacy_role_does_not_remove_an_assigned_parent_source(self):
        parent, revision, _ = self.fixture()
        prior = self.prior_with_source_role(parent, 15, ['cloth'])
        result = self.run_revision(parent, revision, prior)
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        for key in ('4', '5'):
            self.assertEqual(rows[key]['required_source_crop_ids'], ['cloth'])
            self.assertEqual(rows[key]['preferred_source_crop_ids'], ['cloth'])

    def test_required_lists_and_singular_constraint_are_intersected(self):
        parent, revision, _ = self.fixture()
        original = json.loads(parent.read_text())
        original['regions'][1].update(required_source_crop_ids=['cloth', 'paper'], source_constraint='required')
        parent = self.write('parent-outline.json', original)
        revision['parent_outline_plan'] = self.asset(parent)
        prior = self.prior_with_source_role(parent, 16, ['cloth', 'other'])
        result = self.run_revision(parent, revision, prior)
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        for key in ('4', '5'):
            self.assertEqual(rows[key]['required_source_crop_ids'], ['cloth'])

    def test_conflicting_required_source_lists_cannot_silently_broaden(self):
        parent, revision, _ = self.fixture()
        original = json.loads(parent.read_text())
        original['regions'][1]['required_source_crop_ids'] = ['cloth']
        parent = self.write('parent-outline.json', original)
        revision['parent_outline_plan'] = self.asset(parent)
        prior = self.prior_with_source_role(parent, 16, ['other'])
        with self.assertRaisesRegex(ValueError, 'required source constraints conflict'):
            self.run_revision(parent, revision, prior)

    def test_second_split_keeps_reference_lineage_and_existing_siblings(self):
        parent, revision, labels = self.fixture()
        first = self.run_revision(parent, revision)
        before = json.loads(Path(first['outline_plan']).read_text())
        second_labels = labels.copy()
        second_labels[(labels == 4) & (np.indices(labels.shape)[0] < 13)] = 6
        second_labels[second_labels == 4] = 7
        features = copy.deepcopy(before['critical_features'])
        features[0]['ids'] = [6, 7, 5]
        second = {'version': 1, 'parent_outline_plan': self.asset(first['outline_plan']),
                  'labels': self.asset(self.save('second-split.png', second_labels)),
                  'splits': [{'parent_piece_id': '4', 'split_reason': 'follow a smaller local turn',
                              'children': [{'id': 6, 'description': 'top turn'},
                                           {'id': 7, 'description': 'middle turn'}]}],
                  'critical_features': features,
                  'review': {'status': 'PASS', 'evidence': 'second split preserves existing silhouette and anchors'}}
        result = revise(first['outline_plan'], self.write('second-revision.json', second),
                        self.root / 'second-revised')
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        self.assertEqual(rows['5']['parent_piece_id'], '2')
        for key in ('6', '7'):
            self.assertEqual(rows[key]['parent_piece_id'], '4')
            self.assertEqual(rows[key]['reference_region_id'], '2')
            self.assertEqual(rows[key]['art_group_id'], '2')

    def test_retention_checks_exact_masks_original_contract_and_source(self):
        parent, revision, _ = self.fixture()
        prior, source, reference = self.allocated_parent(parent)
        result = self.run_revision(parent, revision, prior)
        plan = json.loads(Path(result['piece_plan']).read_text())
        visible = {row['id']: np.asarray(Image.open(row['visible_mask'])) > 0 for row in plan['pieces']}
        full = {row['id']: np.asarray(Image.open(row['full_mask'])) > 0 for row in plan['pieces']}
        boxes = {key: [0, 0, 100, 50] for key in visible}
        retained = load_retained_candidates(plan, reference, {'3': source}, visible, full, boxes)
        self.assertEqual(set(retained), {'3'})
        self.assertEqual(retained['3']['id'], '3-0001')
        with self.assertRaisesRegex(ValueError, 'cannot retain'):
            load_retained_candidates(plan, reference, {'3': source}, visible, full, boxes, ['1'])
        with self.assertRaisesRegex(ValueError, 'cannot retain'):
            load_retained_candidates(plan, reference, {'3': source}, visible, full, boxes, ['4'])
        # A geometry label/underlap edit is not "unchanged" just because its ID is.
        changed = copy.deepcopy(plan)
        row = next(row for row in changed['pieces'] if row['id'] == '3')
        pixels = np.asarray(Image.open(row['full_mask'])).copy()
        pixels[5, 70] = 0
        row['full_mask'] = str(self.save('modified-full.png', pixels))
        row['full_mask_sha256'] = self.asset(row['full_mask'])['sha256']
        with self.assertRaisesRegex(ValueError, 'retained-cut manifest'):
            load_retained_candidates(changed, reference, {'3': source}, visible, full, boxes)
        self.save('cloth.png', np.full((50, 100, 3), 160, np.uint8))
        with self.assertRaisesRegex(ValueError, 'changed|hash'):
            load_retained_candidates(plan, reference, {'3': source}, visible, full, boxes)

    def test_retention_never_copies_child_or_changed_neighbor_bindings(self):
        parent, revision, _ = self.fixture()
        prior, _, _ = self.allocated_parent(parent)
        result = self.run_revision(parent, revision, prior)
        rows = {row['id']: row for row in json.loads(Path(result['piece_plan']).read_text())['pieces']}
        self.assertIn('frozen_material', rows['3'])
        for key in ('1', '4', '5'):
            self.assertNotIn('frozen_material', rows[key])
            self.assertNotIn('source_from_canvas_affine', rows[key])


if __name__ == '__main__':
    unittest.main()
