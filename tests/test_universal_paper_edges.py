"""Behavioral coverage across geometry, subject scale and production entrypoints."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from paper_edges import calibrated_fields, context_fields, render_masks, topology
from prepare_edge_revision import prepare
from programmatic_render import load_preset, edge_masks
from revise_paper_edges import digest


def shapes(span):
    size = span + 20
    def polygon(points):
        out = np.zeros((size, size), np.uint8)
        cv2.fillPoly(out, [np.int32(np.array(points) * span + 10)], 1)
        return out.astype(bool)
    rectangle = polygon([(0, 0), (1, 0), (1, .55), (0, .55)])
    circle = np.zeros((size, size), np.uint8)
    cv2.circle(circle, (size // 2, size // 2), span // 2, 1, -1)
    concave = polygon([(0, 0), (1, 0), (.7, .35), (1, 1), (.4, .65), (0, 1), (.2, .4)])
    bridge = polygon([(0, .1), (.4, .1), (.4, .49), (.6, .49), (.6, .1),
                      (1, .1), (1, .9), (.6, .9), (.6, .51), (.4, .51), (.4, .9), (0, .9)])
    ring = circle.copy()
    cv2.circle(ring, (size // 2, size // 2), span // 4, 0, -1)
    return dict(rectangle=rectangle, circle=circle.astype(bool), concave=concave,
                bridge=bridge, hole=ring.astype(bool))


class UniversalPaperEdgesTest(unittest.TestCase):
    def test_broad_accents_preserve_quiet_runs_across_shapes_and_seeds(self):
        cfg = load_preset()['edge']
        for name, cut in shapes(320).items():
            boundary = cut & (cv2.distanceTransform(np.uint8(cut), cv2.DIST_L2, 5) <= 1.5)
            for seed in (2, 83, 179):
                with self.subTest(shape=name, seed=seed):
                    options = {'tear_strength': .28, 'wide_regions': [[0, 0, 1, 1]],
                        'contour_accents': [{'at': [.5, .1], 'radius_ratio': .5, 'extra_ratio': 1.}]}
                    context = context_fields(options, [340, 340], [0, 0, 340, 340], 320)
                    _, base, retreat = calibrated_fields(cut, seed, 320, cfg, {'tear_strength': .28})
                    e, wide, r = calibrated_fields(cut, seed, 320, cfg, context)
                    quiet = boundary & (base < 320 * cfg['max_width_ratio'] * .08 * .35)
                    self.assertGreater(quiet.sum(), 0)
                    np.testing.assert_array_equal(wide[quiet], base[quiet])
                    np.testing.assert_array_equal(r, retreat)
                    self.assertTrue((wide >= base).all())
                    self.assertGreater((wide[boundary] - base[boundary]).max(), .05)
                    self.assertLessEqual(wide.max(), 320 * cfg['max_width_ratio'] * .35 + 1e-6)
                    context['subject_span_px'] = 320
                    p, i = edge_masks(cut, seed, 'paper', load_preset(), context=context)
                    p0, _ = edge_masks(cut, seed, 'paper', load_preset(),
                        context={'subject_span_px': 320, 'tear_strength': .28})
                    np.testing.assert_array_equal(p, p0)
                    self.assertTrue((np.asarray(i) <= np.asarray(p)).all())

    def test_default_reduces_only_pulp_for_multiple_shapes_and_sizes(self):
        preset = load_preset()
        self.assertEqual(preset['edge']['exposure_scale'], .35)
        full = copy.deepcopy(preset)
        full['edge']['exposure_scale'] = 1.
        for span in (160, 320, 640):
            for name, cut in shapes(span).items():
                with self.subTest(shape=name, span=span):
                    e, w, r = calibrated_fields(cut, 83, span, preset['edge'])
                    e0, w0, r0 = calibrated_fields(cut, 83, span, full['edge'])
                    np.testing.assert_array_equal(w, w0 * .35)
                    np.testing.assert_array_equal(e, e0)
                    np.testing.assert_array_equal(r, r0)
                    context = {'subject_span_px': span}
                    p, i = edge_masks(cut, 83, 'arbitrary-material', preset, context=context)
                    p0, i0 = edge_masks(cut, 83, 'arbitrary-material', full, context=context)
                    np.testing.assert_array_equal(p, p0)
                    self.assertEqual(topology(np.asarray(p) > 127), topology(cut))
                    self.assertFalse(np.asarray(p)[~cut].any())
                    self.assertTrue((np.asarray(i) <= np.asarray(p)).all())
                    self.assertGreater(np.asarray(i, dtype=float).sum(), np.asarray(i0, dtype=float).sum())

    def test_caps_accents_and_protection_are_applied_before_width_reduction(self):
        cut = shapes(320)['concave']
        cfg = load_preset()['edge']
        options = {'contour_accents': [{'at': [.4, 0], 'radius_ratio': .1, 'extra_ratio': .2}],
                   'protected_regions': [[0, .5, .1, .3]], 'tear_strength': .55}
        context = context_fields(options, [340, 340], [0, 0, 340, 340], 320)
        e, w, r = calibrated_fields(cut, 2, 320, cfg, context)
        full = dict(cfg, exposure_scale=1.)
        e0, w0, r0 = calibrated_fields(cut, 2, 320, full, context)
        np.testing.assert_array_equal(w, w0 * .35)
        np.testing.assert_array_equal(e, e0)
        np.testing.assert_array_equal(r, r0)
        self.assertFalse(e[context['protected_regions'] >= .5].any())

    def test_canvas_whitespace_and_material_family_do_not_set_width(self):
        cut = shapes(160)['circle']
        preset = load_preset()
        outputs = []
        for canvas, box in [([180, 180], [0, 0, 180, 180]),
                            ([1800, 2200], [430, 700, 610, 880])]:
            context = context_fields({}, canvas, box, 160)
            context['subject_span_px'] = 160
            outputs.append(edge_masks(cut, 91, str(canvas), preset, context=context))
        for a, b in zip(*outputs):
            np.testing.assert_array_equal(a, b)

    def test_missing_scale_replays_full_width_and_invalid_values_fail(self):
        cut = shapes(160)['rectangle']
        cfg = load_preset()['edge']
        old = dict(cfg)
        del old['exposure_scale']
        for a, b in zip(calibrated_fields(cut, 3, 160, old),
                        calibrated_fields(cut, 3, 160, dict(cfg, exposure_scale=1.))):
            np.testing.assert_array_equal(a, b)
        for value in (-.1, 1.1, np.nan, np.inf):
            with self.subTest(scale=value), self.assertRaises(ValueError):
                calibrated_fields(cut, 3, 160, dict(cfg, exposure_scale=value))

    def test_field_compiler_and_normal_assembly_agree_at_final_scale(self):
        cut = shapes(160)['concave']
        # Compiler derives span from physical cut bounds, including both endpoints.
        yy, xx = np.where(cut)
        span = int(max(xx.max() - xx.min() + 1, yy.max() - yy.min() + 1))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            preset = load_preset()
            Image.fromarray(np.uint8(cut) * 255).save(root / 'cut.png')
            (root / 'preset.json').write_text(json.dumps(preset))
            doc = {'canvas': [180, 180], 'layers': [dict(id='piece', cut_mask='cut.png',
                   destination_xy=[0, 0], size=[180, 180], edge_seed=83)]}
            (root / 'layers.json').write_text(json.dumps(doc))
            plan = dict(layers='layers.json', grading='grade.json', preset='preset.json',
                        placement_record='placement.json', reference_observation='Reviewed broad irregular tears.',
                        pieces={'piece': dict(edge_kind='mixed', reason='Test shared compilation.')})
            (root / 'plan.json').write_text(json.dumps(plan))
            for scale in (.4, 1., 1.5):
                (root / 'placement.json').write_text(json.dumps(dict(scale=scale,
                    canvas=[round(180 * scale)] * 2, assembly_manifest_sha256=digest(root / 'layers.json'))))
                cfg = prepare(root / 'plan.json', root / str(scale))
                execution = json.loads((root / str(scale) / 'edge-execution.json').read_text())['piece']
                self.assertEqual(execution['status'], 'SUCCESS')
                self.assertEqual(execution['stage'], 'paper_edges.calibrated_fields')
                self.assertEqual(execution['configuration']['effective_edge'], preset['edge'])
                with np.load(cfg['pieces']['piece']['fields']) as fields:
                    e, w, r = calibrated_fields(cut, 83, span, preset['edge'])
                    np.testing.assert_array_equal(fields['editable'], e)
                    np.testing.assert_array_equal(fields['exposure_px'], w * scale)
                    np.testing.assert_array_equal(fields['retreat_px'], r * scale)
                    base = np.uint8(cut) * 255
                    p, i, _ = render_masks(cut, base, base, e, fields['exposure_px'] / scale,
                        fields['retreat_px'] / scale, 83, detail_scale=max(span / 1000, .2), hand_tear=True)
                    assembly = edge_masks(cut, 83, 'any', preset, context={'subject_span_px': span})
                    np.testing.assert_array_equal(p, assembly[0])
                    np.testing.assert_array_equal(i, assembly[1])


if __name__ == '__main__':
    unittest.main()
