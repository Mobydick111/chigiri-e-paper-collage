"""Local search reuse tracks actual piece, source and task dependencies."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
import material_cache as cache
from material_candidates import index_sources


class MaterialCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root/'source.png'
        self.rgb = np.random.default_rng(4).integers(30, 220, (60, 80, 3), dtype=np.uint8)
        Image.fromarray(self.rgb).save(self.path)
        self.record = dict(id='sheet', source_id='sheet', path=str(self.path),
            original_path=str(self.path), original_sha256=self.sha(self.path),
            source_bbox=[0, 0, 1, 1])
        self.index = index_sources({'sheet': self.record})
        self.reference = Image.fromarray(np.zeros((100, 160, 3), np.uint8)+120)
        self.inputs = dict(piece=dict(id=1, source_crop_id='sheet', material_region_id='leaves',
            material_family='green', grading_group='leaves', sampling_algorithm='bicubic-v1'),
            full=np.ones((12, 16), np.uint8), visible=np.ones((12, 16), np.uint8), box=[20, 20, 36, 32],
            reference=self.reference, source_entries=self.index,
            role=dict(source_crop_ids=['sheet']), config=dict(scales=[1.]),
            grading=dict(grading_semantics_version=2),
            reservation=dict(region='leaves', preferred=[[0, 0, 40, 40]]))

    def sha(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def write(self, path, value):
        path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value)); return path

    def binding(self, **changes):
        return cache.piece_binding(**{**self.inputs, **changes})

    def test_unrelated_reference_change_preserves_binding_but_local_pixels_and_halo_invalidate(self):
        from material_candidates import SearchReference
        original = self.binding()
        self.assertEqual(original,self.binding(reference=SearchReference(self.reference).rgb))
        changed = self.reference.copy(); changed.putpixel((120, 60), (0, 0, 0))
        self.assertEqual(original, self.binding(reference=changed))
        changed.putpixel((25, 25), (0, 0, 0))
        self.assertNotEqual(original, self.binding(reference=changed))
        changed = self.reference.copy(); changed.putpixel((19, 20), (0, 0, 0))
        self.assertNotEqual(original, self.binding(reference=changed))
        self.assertNotIn('locked_footprints', original)

    def test_hidden_underlap_sampling_group_target_and_reservations_are_dependencies(self):
        original = self.binding()
        full = self.inputs['full'].copy(); full[0, 0] = 0
        self.assertNotEqual(original, self.binding(full=full))
        changed = dict(self.inputs['piece'], sampling_algorithm='area-lanczos-v1')
        self.assertNotEqual(original, self.binding(piece=changed))
        self.assertNotEqual(original, self.binding(group_dependencies=np.zeros((8, 3), np.uint8)))
        self.assertNotEqual(original, self.binding(reservation=dict(region='leaves', preferred=[[40, 0, 80, 40]])))

    def test_reason_edits_reuse_but_computational_changes_invalidate(self):
        role=dict(self.inputs['role'],grading_target=dict(lab=[150,120,130],reason='Original intent'))
        original=self.binding(role=role)
        revised=copy.deepcopy(role);revised['grading_target']['reason']='Same target, clearer explanation'
        self.assertEqual(original,self.binding(role=revised))
        revised['grading_target']['lab'][0]=160
        self.assertNotEqual(original,self.binding(role=revised))
        revised=copy.deepcopy(role);revised['candidate_positions']=[dict(source_crop_id='sheet',scale=1.,
            rotation_degrees=0.,x=10.,y=20.)]
        self.assertNotEqual(original,self.binding(role=revised))

    def test_source_changes_validity_and_native_metadata_invalidate_while_copied_paths_do_not(self):
        original = self.binding()
        copied = copy.deepcopy(self.index)
        copied['sheet']['source'].update(path='/new/copy.png', original_path='/new/original.png')
        self.assertEqual(original, self.binding(source_entries=copied))
        for field, value in (('_effective_sha256', 'changed'),
                             ('detail_per_effective', [.5, .5]),
                             ('valid_mask', dict(path='/mask.png', sha256='new-mask'))):
            changed = copy.deepcopy(self.index); changed['sheet'][field] = value
            self.assertNotEqual(original, self.binding(source_entries=changed))
        changed = copy.deepcopy(self.index); changed['sheet']['source']['source_bbox'] = [.1, 0, .9, 1]
        self.assertNotEqual(original, self.binding(source_entries=changed))

    def case(self, name):
        root = self.root/name; root.mkdir()
        context = self.write(self.root/('.case-'+name)/'case-budget.json', dict(case_id=name))
        run = dict(case_id=name, case_budget_record=dict(case_id=name, path=str(context)))
        self.write(root/'run.json', run)
        return root, run

    def test_same_case_searches_are_discovered_without_scanning_other_tasks(self):
        root, run = self.case('first')
        report = self.write(self.root/'search-a/material-search.json', dict(version=3, proposals={}))
        before = (root/'run.json').read_bytes()
        cache.remember_search(root, run, report)
        self.assertEqual((root/'run.json').read_bytes(), before)
        self.assertEqual(cache.previous_searches(root, run), [str(report.parent.resolve())])
        child = self.root/'child'; self.write(child/'run.json', run)
        self.assertEqual(cache.previous_searches(child, run), [str(report.parent.resolve())])
        second, other = self.case('second')
        self.assertEqual(cache.previous_searches(second, other), [])
        report.write_text(report.read_text()+'\n')
        self.assertEqual(cache.previous_searches(root, run), [])

    def test_explicit_cache_from_another_case_is_rejected(self):
        root, run = self.case('first')
        other, unused = self.case('second')
        reference = other/'reference-approved.png'; Image.new('RGB', (10, 10)).save(reference)
        plan = self.write(self.root/'foreign-search/plan.json', dict(reference=cache._asset(reference)))
        report = self.write(plan.parent/'material-search.json', dict(version=3, proposals={},
            inputs=dict(piece_plan=cache._asset(plan))))
        with self.assertRaisesRegex(ValueError, 'current task'):
            cache.previous_searches(root, run, [report.parent])

    def compute(self, rgb):
        return dict(features=dict(median=np.median(rgb, axis=(0, 1)).tolist()),
                    highpass=rgb.mean(2).astype(np.float32))

    def test_source_cache_reuses_decode_and_features_but_still_hashes_actual_source(self):
        compute = Mock(side_effect=self.compute)
        first = cache.source_derivatives(self.root/'cache', self.path, self.sha(self.path), compute)
        self.assertFalse(first['cache_hit'])
        with patch.object(cache.Image, 'open', side_effect=AssertionError('source decoded twice')):
            second = cache.source_derivatives(self.root/'cache', self.path, self.sha(self.path), compute)
        self.assertTrue(second['cache_hit']); self.assertEqual(compute.call_count, 1)
        np.testing.assert_array_equal(second['rgb'], self.rgb)
        Image.new('RGB', (80, 60), (0, 0, 0)).save(self.path)
        with self.assertRaisesRegex(ValueError, 'actual file'):
            cache.source_derivatives(self.root/'cache', self.path, first['sha256'], compute)

    def test_corrupt_cache_is_recomputed_and_content_aliases_share_derivatives(self):
        compute = Mock(side_effect=self.compute)
        home = self.root/'cache'
        first = cache.source_derivatives(home, self.path, compute=compute)
        alias = self.root/'alias.png'; alias.write_bytes(self.path.read_bytes())
        self.assertTrue(cache.source_derivatives(home, alias, compute=compute)['cache_hit'])
        archive = next((home/'source-derivatives').glob('*.npz'))
        archive.write_bytes(b'broken')
        second = cache.source_derivatives(home, self.path, compute=compute)
        self.assertFalse(second['cache_hit']); self.assertEqual(compute.call_count, 2)
        np.testing.assert_array_equal(first['highpass'], second['highpass'])
        manifest = json.loads(next((home/'source-derivatives').glob('*.json')).read_text())
        self.assertNotIn('status', manifest)


if __name__ == '__main__':
    unittest.main()
