"""End-to-end geometry risks for the joint reference route, including real v6 alpha."""
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from outline_workflow import (extract, build, overlapping_masks, coverage_report,
                              rendered_feature_report, inspect_features, cyan_lines, _asset)
from programmatic_render import edge_masks, load_preset


class OutlineWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def save(self, name, a):
        path = self.root / name
        Image.fromarray(a).save(path)
        return path

    def reference(self, width=3, opening=False):
        rgb = np.full((80, 120, 3), 244, np.uint8)
        rgb[15:65, 15:105] = [160, 98, 52]
        # An ordinary black texture line must not create another paper.
        rgb[30, 20:52] = [20, 20, 20]
        cv2.rectangle(rgb, (15, 15), (105, 65), (0, 255, 255), width)
        cv2.line(rgb, (60, 15), (60, 65), (0, 255, 255), width)
        if opening:
            rgb[10:20, 30:39] = 244
        return self.save('reference.png', rgb)

    def test_annotation_pixels_become_ownership_not_gutters(self):
        report = extract(self.reference(width=5), self.root / 'extract')
        labels = np.asarray(Image.open(report['labels']['path']))
        self.assertEqual(len(report['regions']), 2)
        self.assertTrue((labels[25:55, 56:65] > 0).all())
        self.assertEqual(set(np.unique(labels[25:55, 56:65])), {1, 2})
        self.assertGreater(report['line_width_p90'], report['line_width_budget_px'])
        self.assertEqual(report['status'], 'NEEDS_AGENT_REVIEW')
        self.assertTrue(any('wider' in issue for issue in report['issues']))

    def test_open_outline_produces_diagnostics_not_silent_closing(self):
        target = np.zeros((80, 120), np.uint8)
        target[15:66, 15:106] = 255
        report = extract(self.reference(opening=True), self.root / 'extract', self.save('subject.png', target))
        self.assertGreater(report['unassigned_subject_pixels'], 500)
        self.assertTrue(report['open_endpoints_xy'])
        self.assertEqual(report['status'], 'NEEDS_AGENT_REVIEW')

    def test_frame_contact_requires_independent_mask(self):
        with self.assertRaisesRegex(ValueError, 'independently reviewed subject mask'):
            extract(self.reference(), self.root / 'extract', allow_frame_contacts=True)

    def test_frame_contact_keeps_mask_confirmed_cropped_piece(self):
        rgb = np.full((60, 80, 3), 244, np.uint8)
        cv2.rectangle(rgb, (-8, 12), (30, 45), (0, 255, 255), 1)
        subject = np.zeros((60, 80), np.uint8)
        # The independently reviewed silhouette follows the existing nearest
        # ownership rule at the one-pixel guide's equidistant outer boundary.
        subject[13:46, :31] = 255
        subject[45, 30] = 0
        report = extract(self.save('cropped.png', rgb), self.root / 'extract',
                         self.save('cropped-subject.png', subject), allow_frame_contacts=True)
        labels = np.asarray(Image.open(report['labels']['path']))
        self.assertEqual(len(report['regions']), 1)
        self.assertGreater(np.count_nonzero(labels[15:42, :25]), 0)
        self.assertEqual(report['frame_contacts']['accepted_cell_count'], 1)
        self.assertFalse(((subject > 0) & ~cyan_lines(rgb) & (labels == 0)).any())
        self.assertEqual(report['unassigned_subject_pixels'], 0)
        self.assertEqual(report['outside_independent_subject_pixels'], 0)

    def test_frame_contact_supports_separate_objects_and_preserves_inter_object_paper(self):
        rgb = np.full((70, 100, 3), 244, np.uint8)
        cv2.rectangle(rgb, (-8, 10), (25, 35), (0, 255, 255), 1)
        cv2.rectangle(rgb, (60, 40), (85, 62), (0, 255, 255), 1)
        subject = np.zeros((70, 100), np.uint8)
        subject[10:36, :26] = 255
        subject[40:63, 60:86] = 255
        report = extract(self.save('two-pieces.png', rgb), self.root / 'extract',
                         self.save('two-subject.png', subject), allow_frame_contacts=True)
        labels = np.asarray(Image.open(report['labels']['path']))
        self.assertEqual(len(report['regions']), 2)
        self.assertGreater(report['frame_contacts']['accepted_cell_count'], 0)
        self.assertFalse(labels[36:40, 60:86].any())
        self.assertFalse(labels[20:30, 35:55].any())

    def test_frame_contact_respects_true_hole_mask(self):
        rgb = np.full((70, 80, 3), 244, np.uint8)
        cv2.circle(rgb, (0, 35), 27, (0, 255, 255), 1)
        cv2.circle(rgb, (0, 35), 9, (0, 255, 255), 1)
        subject = np.zeros((70, 80), np.uint8)
        yy, xx = np.ogrid[:70, :80]
        subject[(xx**2 + (yy-35)**2 <= 27**2) & (xx**2 + (yy-35)**2 >= 9**2)] = 255
        hole = np.zeros((70, 80), np.uint8)
        hole[(xx**2 + (yy-35)**2 < 9**2)] = 255
        report = extract(self.save('holed-crop.png', rgb), self.root / 'extract',
                         self.save('holed-subject.png', subject), [self.save('hole.png', hole)],
                         allow_frame_contacts=True)
        labels = np.asarray(Image.open(report['labels']['path']))
        self.assertFalse(labels[35, 1:8].any())
        self.assertGreater(np.count_nonzero(labels[35, 12:22]), 0)
        self.assertFalse(((subject > 0) & ~cyan_lines(rgb) & (labels == 0)).any())

    def test_frame_contact_with_missing_boundary_stays_unassigned(self):
        rgb = np.full((60, 80, 3), 244, np.uint8)
        cv2.rectangle(rgb, (-8, 12), (35, 46), (0, 255, 255), 1)
        # Break the right boundary so foreground becomes connected to exterior.
        rgb[25:33, 35] = 244
        subject = np.zeros((60, 80), np.uint8)
        subject[12:47, :36] = 255
        report = extract(self.save('leaking-crop.png', rgb), self.root / 'extract',
                         self.save('leaking-subject.png', subject), allow_frame_contacts=True)
        labels = np.asarray(Image.open(report['labels']['path']))
        self.assertGreater(report['unassigned_subject_pixels'], 0)
        self.assertTrue(any(row['disposition'] == 'MIXED_UNASSIGNED'
                            for row in report['frame_contacts']['cells']))
        self.assertTrue(any('span foreground and background' in issue for issue in report['issues']))
        self.assertTrue(((subject > 0) & ~cyan_lines(rgb) & (labels == 0)).any())
        self.assertFalse(labels[20:39, 25:34].any())

    def test_legacy_frame_contact_default_matches_explicit_false_pixel_for_pixel(self):
        reference = self.reference(width=3)
        implicit = extract(reference, self.root / 'implicit')
        explicit = extract(reference, self.root / 'explicit', allow_frame_contacts=False)
        for key in ('labels', 'raw_labels', 'subject_mask', 'line_mask'):
            a = np.asarray(Image.open(implicit[key]['path']))
            b = np.asarray(Image.open(explicit[key]['path']))
            np.testing.assert_array_equal(a, b)

    def test_tiny_closed_identity_not_dropped_by_area_threshold(self):
        rgb = np.full((40, 40, 3), 240, np.uint8)
        cv2.rectangle(rgb, (12, 12), (16, 16), (0, 255, 255), 1)
        report = extract(self.save('tiny.png', rgb), self.root / 'extract')
        self.assertEqual(len(report['regions']), 1)
        self.assertLess(report['regions'][0]['area_pixels'], 64)

    def test_thin_antialiased_cyan_is_recovered_without_inventing_missing_line(self):
        rgb = np.full((50, 50, 3), [185, 95, 90], np.uint8)
        cv2.rectangle(rgb, (8, 8), (41, 41), (0, 255, 255), 1)
        # Observed weak cyan from annotation mixing with paper, and a dark
        # cyan sample that fails the old absolute g/b thresholds.
        rgb[8, 22:25] = [120, 145, 150]
        rgb[8, 25] = [15, 94, 100]
        rgb[20:24, 20:24] = [120, 145, 150]  # unrelated isolated material
        diag = {}
        line = cyan_lines(rgb, diagnostics=diag)
        self.assertTrue(line[8, 22:26].all())
        self.assertFalse(line[20:24, 20:24].any())
        self.assertGreater(diag['recovered_observed_aa_pixels'], 0)
        self.assertEqual(diag['noncyan_pixels_added'], 0)
        report = extract(self.save('aa-reference.png', rgb), self.root / 'aa')
        self.assertEqual(len(report['regions']), 1)
        rgb[8, 22:26] = [185, 95, 90]  # actually absent annotation
        self.assertFalse(cyan_lines(rgb)[8, 22:26].any())
        report = extract(self.save('open-reference.png', rgb), self.root / 'open')
        self.assertEqual(len(report['regions']), 0)

    def partition(self):
        labels = np.zeros((160, 240), np.uint16)
        labels[20:140, 20:120] = 1
        labels[20:140, 120:220] = 2
        # Hole and narrow independent top detail must survive physical overlap.
        labels[65:80, 155:170] = 0
        labels[42:54, 78:90] = 3
        return labels

    def test_hidden_cut_changes_only_lower_paper_under_adjacent_higher_paper(self):
        labels = self.partition()
        full = overlapping_masks(labels, [1, 2, 3], 9)
        np.testing.assert_array_equal(full[3], labels == 3)
        self.assertTrue(full[1][80, 124])
        self.assertFalse(full[2][80, 115])
        self.assertFalse(any(mask[labels == 0].any() for mask in full.values()))
        composed = np.zeros_like(labels)
        for key in [1, 2, 3]:
            composed[full[key]] = key
        np.testing.assert_array_equal(composed, labels)

    def test_hidden_overlap_cannot_jump_across_gap_to_nearby_non_neighbor(self):
        labels = np.zeros((30, 50), np.uint16)
        labels[3:27, 3:20] = 1
        labels[3:27, 21:45] = 2
        full = overlapping_masks(labels, [1, 2], 8)
        np.testing.assert_array_equal(full[1], labels == 1)

    def plan(self):
        labels = self.partition()
        reference = self.save('reference.png', np.full((*labels.shape, 3), 190, np.uint8))
        lab = self.save('labels.png', labels)
        target = self.save('subject.png', np.uint8(labels > 0)*255)
        return dict(version=1, reference=_asset(reference), labels=_asset(lab), subject_mask=_asset(target),
                    canvas=[240, 160], regions=[dict(id=key, z=key, description=f'paper {key}') for key in (1, 2, 3)],
                    critical_features=[dict(id='small-tip', kind='part', ids=[3], bbox=[78, 42, 90, 54],
                                            points=[[84, 48]], min_visible_pixels=50, status='PASS',
                                            evidence='independent small top plane is visible at the focal join'),
                                       dict(id='hole', kind='hole', bbox=[155, 65, 170, 80], points=[[160, 70]],
                                            status='PASS', evidence='reference shows background through this opening')],
                    review=dict(status='PASS', evidence='all visible ownership boundaries compared at native size'))

    def build_plan(self, plan):
        path = self.root / 'plan.json'
        path.write_text(json.dumps(plan))
        return build(path, self.root / 'build')

    def test_remap_is_integer_preserves_holes_and_critical_detail(self):
        plan = self.plan()
        plan['canvas'] = [360, 240]
        result = self.build_plan(plan)
        labels = np.asarray(Image.open(result['labels']['path']))
        self.assertEqual(labels.shape, (240, 360))
        self.assertEqual(set(np.unique(labels)), {0, 1, 2, 3})
        self.assertTrue(all(row['status'] == 'PASS' for row in result['critical_features']))
        self.assertFalse(result['refine_seams'])
        self.assertEqual(result['rendered_coverage_status'], 'NOT_RENDERED')
        self.assertGreaterEqual(result['overlap_budget']['overlap_px'],
                                2*(result['overlap_budget']['max_retreat_px']+1))

    def test_changed_assets_gap_and_missing_detail_review_are_rejected(self):
        plan = self.plan()
        bad = copy.deepcopy(plan)
        bad['labels']['sha256'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'unbound'):
            self.build_plan(bad)
        bad = copy.deepcopy(plan)
        bad['critical_features'] = []
        with self.assertRaisesRegex(ValueError, 'inventory'):
            self.build_plan(bad)
        target = np.asarray(Image.open(plan['subject_mask']['path'])).copy()
        target[10, 10] = 255
        bad = copy.deepcopy(plan)
        bad['subject_mask'] = _asset(self.save('gapped-subject.png', target))
        with self.assertRaisesRegex(ValueError, 'gap'):
            self.build_plan(bad)
        bad = copy.deepcopy(plan)
        bad['critical_features'] = bad['critical_features'][:1]
        with self.assertRaisesRegex(ValueError, 'true-hole'):
            self.build_plan(bad)

    def test_missing_connection_and_wrong_anchor_cannot_pass_as_present(self):
        labels = self.partition()
        feature = dict(id='stem', kind='connection', ids=[1, 2], bbox=[20, 20, 220, 140],
                       points=[[30, 100], [210, 100]], status='PASS', evidence='two planes touch')
        self.assertEqual(inspect_features(labels, [feature])[0]['status'], 'PASS')
        labels[:, 119:122] = 0
        self.assertEqual(inspect_features(labels, [feature])[0]['status'], 'FAIL')

    def test_v6_actual_render_has_no_internal_gutters_with_budgeted_overlap(self):
        labels = self.partition()
        # Large physical subject span exercises full v6 retreat, not only a
        # subpixel scaled example; the geometry itself is intentionally small.
        span = 1000
        retreat = span * .0045
        full = overlapping_masks(labels, [1, 2, 3], math_ceil(2*(retreat+1)))
        masks = {}
        records = {}
        with contextlib.redirect_stderr(io.StringIO()):
            for key in (1, 2, 3):
                record = {}
                paper, ink = edge_masks(np.uint8(full[key]), 160+key, 'paper', load_preset(),
                                        context={'subject_span_px': span}, record=record)
                masks[key] = np.array(paper)
                records[key] = record
                self.assertTrue((np.asarray(ink) <= masks[key]).all())
        report = coverage_report(labels, masks, retreat)
        self.assertEqual(report['status'], 'PASS', report)
        self.assertEqual(report['interior_gap_pixels'], 0)
        self.assertEqual(report['shared_seam_gap_pixels'], 0)
        self.assertGreater(report['exterior_retreat_pixels'], 0)
        for record in records.values():
            self.assertEqual(record['algorithm'], 'torn-fiber-v6')
            self.assertEqual(record['execution']['render']['status'], 'SUCCESS')
        # A single absent shared-seam pixel must fail.
        for mask in masks.values():
            mask[100, 120] = 0
        broken = coverage_report(labels, masks, retreat)
        self.assertEqual(broken['status'], 'FAIL')
        self.assertGreaterEqual(broken['shared_seam_gap_pixels'], 1)
        # An enclosed hole near the rim must fail too; eroding the subject
        # before checking would silently miss this actual gap.
        opaque = {key: np.uint8(value)*255 for key, value in full.items()}
        for mask in opaque.values():
            mask[22, 120] = 0
        self.assertEqual(coverage_report(labels, opaque, retreat)['status'], 'FAIL')

    def test_unoverlapped_real_v6_join_is_rejected(self):
        labels = self.partition()
        masks = {}
        with contextlib.redirect_stderr(io.StringIO()):
            for key in (1, 2, 3):
                paper, _ = edge_masks(np.uint8(labels == key), 160+key, 'paper', load_preset(),
                                      context={'subject_span_px': 1000})
                masks[key] = np.asarray(paper)
        report = coverage_report(labels, masks, 4.5)
        self.assertEqual(report['status'], 'FAIL')
        self.assertGreater(report['shared_seam_gap_pixels'], 0)

    def test_actual_thin_connection_break_is_rejected_even_in_outer_rim(self):
        labels = np.zeros((40, 60), np.int32)
        labels[5:35, 5:22] = 1
        labels[19:21, 22:30] = 1
        labels[5:35, 38:55] = 2
        labels[19:21, 30:38] = 2
        feature = dict(id='thin-stem', kind='connection', ids=[1, 2],
                       bbox=[5, 5, 55, 35], points=[[15, 20], [45, 20]])
        masks = {key: np.uint8(labels == key)*255 for key in (1, 2)}
        self.assertEqual(rendered_feature_report(labels, masks, [1, 2], [feature])['status'], 'PASS')
        masks[1][19:21, 28:30] = 0
        masks[2][19:21, 30:32] = 0
        # Ordinary outer-rim retreat stays legal; critical structure does not.
        self.assertEqual(coverage_report(labels, masks, 2.5, antialias_px=3.)['status'], 'PASS')
        broken = rendered_feature_report(labels, masks, [1, 2], [feature])
        self.assertEqual(broken['status'], 'FAIL')
        self.assertIn('critical anchors disconnected after actual paper rendering',
                      broken['features'][0]['issues'])
        masks[1][19:21, 28:30] = 127
        masks[2][19:21, 30:32] = 127
        self.assertEqual(rendered_feature_report(labels, masks, [1, 2], [feature])['status'], 'FAIL')
        masks[1][19:21, 28:30] = 128
        masks[2][19:21, 30:32] = 128
        self.assertEqual(rendered_feature_report(labels, masks, [1, 2], [feature])['status'], 'PASS')

    def test_rendered_parts_use_visible_contribution_and_ignore_unrelated_edge_islands(self):
        labels = np.zeros((30, 40), np.int32)
        labels[5:25, 5:35] = 1
        labels[10:20, 25:35] = 2
        feature = dict(id='leaf-tip', kind='part', ids=[2], bbox=[25, 10, 35, 20],
                       points=[dict(xy=[30, 15], owner=2)], min_visible_pixels=20)
        masks = {1: np.uint8(labels > 0)*255, 2: np.uint8(labels == 2)*255}
        self.assertEqual(rendered_feature_report(labels, masks, [1, 2], [feature])['status'], 'PASS')
        # Opaque lower stock must not prove that a hidden focal detail survives.
        self.assertEqual(rendered_feature_report(labels, masks, [2, 1], [feature])['status'], 'FAIL')
        connection = dict(id='leaf-body', kind='connection', ids=[1], bbox=[5, 5, 25, 25],
                          points=[[10, 10], [20, 20]])
        masks[1][5:7, 6:8] = 0
        masks[1][7, 5:8] = 0  # isolate an irrelevant outer-edge pixel
        self.assertEqual(rendered_feature_report(labels, masks, [1, 2], [connection])['status'], 'PASS')

    def test_rendered_true_hole_must_stay_open_and_enclosed(self):
        labels = np.zeros((30, 40), np.int32)
        labels[5:25, 5:35] = 1
        labels[10:20, 15:25] = 0
        hole = dict(id='handle-hole', kind='hole', bbox=[14, 9, 26, 21],
                    points=[dict(xy=[20, 15], owner=0)])
        paper = np.uint8(labels > 0)*255
        self.assertEqual(rendered_feature_report(labels, {1: paper}, [1], [hole])['status'], 'PASS')
        filled = paper.copy()
        filled[10:20, 15:25] = 255
        self.assertEqual(rendered_feature_report(labels, {1: filled}, [1], [hole])['status'], 'FAIL')
        paper[5:11, 19:21] = 0  # hole opens to exterior through a torn ring
        opened = rendered_feature_report(labels, {1: paper}, [1], [hole])
        self.assertEqual(opened['status'], 'FAIL')
        self.assertIn('reviewed hole changed its connection to exterior background',
                      opened['features'][0]['issues'])


def math_ceil(value):
    return int(np.ceil(value))


if __name__ == '__main__':
    unittest.main()
