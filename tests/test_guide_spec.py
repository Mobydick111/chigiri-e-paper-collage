"""Reserved colour is a frozen input, not an extraction-success optimisation."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from guide_spec import (make_guide_spec, validate_guide_spec, guide_lines,
                        select_guide_spec, guide_spec_sha256)
from outline_workflow import extract, cyan_lines


class GuideSpecTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def save(self, name, pixels):
        path = self.root / name
        Image.fromarray(pixels).save(path)
        return path

    def artwork(self, colour, gap=False):
        pixels = np.full((70, 100, 3), [70, 90, 170], np.uint8)
        pixels[:8] = [240, 240, 235]
        cv2.rectangle(pixels, (15, 15), (85, 55), tuple(colour), 1)
        cv2.line(pixels, (50, 15), (50, 55), tuple(colour), 1)
        if gap:
            pixels[15, 24:30] = [70, 90, 170]
        return pixels

    def test_red_cyan_magenta_are_parameterized_not_generic_edges(self):
        for colour in ('red', 'cyan', 'magenta'):
            with self.subTest(colour=colour):
                spec = make_guide_spec(colour)
                pixels = self.artwork(spec['rgb'])
                pixels[35:40, 27] = [0, 0, 0]
                report = extract(self.save(colour+'.png', pixels), self.root / colour, guide_spec=spec)
                self.assertEqual(len(report['regions']), 2)
                self.assertEqual(report['guide_spec_sha256'], guide_spec_sha256(spec))
                self.assertTrue((self.root / colour / 'guide-lines.png').is_file())
                self.assertFalse((self.root / colour / 'cyan-lines.png').exists())
                self.assertFalse(guide_lines(pixels, spec)[35:40, 27].any())

    def test_aa_recovery_is_bounded_and_cannot_close_a_noncolour_gap(self):
        for name, weak in [('red', [155, 120, 120]), ('cyan', [120, 155, 155]),
                           ('magenta', [155, 120, 155])]:
            with self.subTest(colour=name):
                spec = make_guide_spec(name)
                pixels = self.artwork(spec['rgb'])
                pixels[15, 25:29] = weak  # within two pixels of either anchor
                pixels[30:34, 28:32] = weak  # not connected to any anchor
                diagnostics = {}
                line = guide_lines(pixels, spec, diagnostics=diagnostics)
                self.assertTrue(line[15, 25:29].all())
                self.assertFalse(line[30:34, 28:32].any())
                self.assertEqual(diagnostics['noncolour_pixels_added'], 0)
                pixels[15, 25:29] = [110, 110, 110]
                self.assertFalse(guide_lines(pixels, spec)[15, 25:29].any())
                # An observed weak run farther than the recovery budget stays open.
                pixels[15, 23:32] = weak
                self.assertFalse(guide_lines(pixels, spec)[15, 27])

    def test_legacy_cyan_detector_remains_distinct_and_unchanged(self):
        pixels = self.artwork(make_guide_spec('red')['rgb'])
        self.assertFalse(cyan_lines(pixels).any())
        report = extract(self.save('legacy.png', pixels), self.root / 'legacy')
        self.assertEqual(report['annotation_detection']['method'], 'bounded-cyan-color-hysteresis-v1')
        self.assertNotIn('guide_spec', report)
        self.assertTrue((self.root / 'legacy' / 'cyan-lines.png').is_file())

    def test_absent_independent_subject_is_unknown_not_zero_unassigned(self):
        spec = make_guide_spec('red')
        report = extract(self.save('open.png', self.artwork(spec['rgb'], gap=True)),
                         self.root / 'unknown', guide_spec=spec)
        self.assertIsNone(report['unassigned_subject_pixels'])
        self.assertEqual(report['subject_completeness']['status'], 'UNKNOWN')
        self.assertEqual(report['subject_completeness']['basis'], 'closed_cell_inference_only')
        self.assertTrue(report['open_endpoints_xy'])
        self.assertTrue(any('UNKNOWN' in issue for issue in report['issues']))

    def test_independent_subject_reports_a_large_open_line_leak(self):
        spec = make_guide_spec('red')
        target = np.zeros((70, 100), np.uint8)
        target[15:56, 15:86] = 255
        report = extract(self.save('open.png', self.artwork(spec['rgb'], gap=True)), self.root / 'known',
                         subject_mask=self.save('subject.png', target), guide_spec=spec)
        self.assertGreater(report['unassigned_subject_pixels'], 1000)
        self.assertEqual(report['subject_completeness']['status'], 'NEEDS_REPAIR')
        self.assertEqual(report['subject_completeness']['independent_subject_pixels'], 41*71)

    def test_small_closed_identity_is_preserved(self):
        spec = make_guide_spec('magenta')
        pixels = np.full((30, 30, 3), [180, 180, 180], np.uint8)
        cv2.rectangle(pixels, (10, 10), (14, 14), tuple(spec['rgb']), 1)
        report = extract(self.save('tiny.png', pixels), self.root / 'tiny', guide_spec=spec)
        self.assertEqual(len(report['regions']), 1)
        self.assertLess(report['regions'][0]['area_pixels'], 30)

    def test_raw_cells_are_saved_before_subject_clipping_and_never_overwritten(self):
        spec = make_guide_spec('red')
        pixels = self.artwork(spec['rgb'])
        path = self.save('reference.png', pixels)
        mask = np.zeros(pixels.shape[:2], np.uint8)
        mask[15:56, 15:50] = 255
        report = extract(path, self.root / 'immutable', subject_mask=self.save('left.png', mask), guide_spec=spec)
        raw = np.asarray(Image.open(report['raw_labels']['path']))
        reviewed = np.asarray(Image.open(report['labels']['path']))
        self.assertGreater(np.count_nonzero(raw), np.count_nonzero(reviewed))
        self.assertGreater(report['outside_independent_subject_pixels'], 0)
        with self.assertRaisesRegex(ValueError, 'retain raw extraction'):
            extract(path, self.root / 'immutable', guide_spec=spec)

    def test_detector_tampering_and_colour_disagreement_are_rejected(self):
        spec = make_guide_spec('red')
        for mutate in (lambda row: row['detector'].update(max_anchor_distance_pixels=100),
                       lambda row: row.update(hex='#00FFFF'),
                       lambda row: row.update(width_px_at_reference_width=float('nan'))):
            broken = copy.deepcopy(spec)
            mutate(broken)
            with self.assertRaises(ValueError):
                validate_guide_spec(broken)

    def test_selection_inspects_rare_native_marks_and_valid_interiors(self):
        pixels = np.full((160, 160, 3), [0, 100, 200], np.uint8)
        pixels[91, 117] = [255, 0, 0]  # cannot vanish in thumbnail sampling
        path = self.save('source.png', pixels)
        support = self.save('support.png', np.full((3, 3, 3), 242, np.uint8))
        spec = select_guide_spec({'cloth': {'path': str(path)}}, support)
        candidates = {row['name']: row for row in spec['selection']['candidates']}
        red = next(row for row in candidates['red']['sources'] if row['id'] == 'cloth')
        self.assertAlmostEqual(red['min_delta_e'], 0., places=4)
        self.assertGreater(red['detector_collision_fraction'], 0)
        self.assertNotEqual(spec['hex'], '#FF0000')
        valid = np.full(pixels.shape[:2], 255, np.uint8)
        valid[91, 117] = 0
        mask = self.save('valid.png', valid)
        masked = select_guide_spec({'cloth': {'path': str(path), 'valid_mask': str(mask)}}, support)
        red_masked = next(row for row in masked['selection']['candidates'] if row['name'] == 'red')
        cloth = next(row for row in red_masked['sources'] if row['id'] == 'cloth')
        self.assertEqual(cloth['detector_collision_fraction'], 0)
        self.assertGreater(cloth['min_delta_e'], 10)
        self.assertEqual(masked['selection']['sources']['cloth']['eligible_pixels'], 160*160-1)

    def test_each_reserved_native_colour_is_reported_as_a_conflict(self):
        support = self.save('support.png', np.full((3, 3, 3), 242, np.uint8))
        for name in ('red', 'cyan', 'magenta'):
            with self.subTest(native=name):
                pixels = np.full((30, 30, 3), make_guide_spec(name)['rgb'], np.uint8)
                source = self.save('native-'+name+'.png', pixels)
                spec = select_guide_spec({'material': {'path': str(source)}}, support)
                candidate = next(row for row in spec['selection']['candidates'] if row['name'] == name)
                native = next(row for row in candidate['sources'] if row['id'] == 'material')
                self.assertEqual(native['detector_collision_fraction'], 1.)
                self.assertNotEqual(spec['hex'], make_guide_spec(name)['hex'])

    def test_requested_colour_is_explicit_and_roundtrips_as_frozen_json(self):
        source = self.save('blue.png', np.full((10, 10, 3), [0, 90, 180], np.uint8))
        support = self.save('white.png', np.full((10, 10, 3), 244, np.uint8))
        with self.assertRaisesRegex(ValueError, 'reason'):
            select_guide_spec({'blue': {'path': str(source)}}, support, requested='red')
        spec = select_guide_spec({'blue': {'path': str(source)}}, support, requested='red',
                                 reason='Red separates the blue fish and leaves its cyan native print unclassified.')
        restored = json.loads(json.dumps(spec))
        self.assertEqual(validate_guide_spec(restored), spec)
        self.assertEqual(spec['hex'], '#FF0000')
        self.assertEqual(spec['selection']['mode'], 'agent_choice')
        self.assertTrue(spec['selection']['requires_visual_confirmation'])


if __name__ == '__main__':
    unittest.main()
