"""Local eye controls change edge geometry, not stock or unrelated defaults."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from paper_edges import context_fields, calibrated_fields, render_masks, topology
from programmatic_render import edge_masks, load_preset
from prepare_edge_revision import prepare
from revise_paper_edges import digest


class EyeDetailEdgesTest(unittest.TestCase):
    def setUp(self):
        self.cut = np.zeros((80, 100), np.uint8)
        cv2.ellipse(self.cut, (50, 40), (32, 25), -18, 0, 360, 255, -1)
        self.preset = load_preset()

    def context(self, options):
        c = context_fields(options, [100, 80], [0, 0, 100, 80], 1000)
        c['subject_span_px'] = 1000
        return c

    def test_no_core_matches_ink_and_paper_even_at_antialiased_edge(self):
        ctx = self.context(dict(exposure_scale=0, tear_strength=.2, edge_noise_scale=.25))
        record = {}
        p, i = edge_masks(self.cut, 83, 'eye', self.preset, context=ctx, record=record)
        np.testing.assert_array_equal(p, i)
        self.assertTrue(((np.asarray(p) > 0) & (np.asarray(p) < 255)).any())
        self.assertEqual(topology(np.asarray(p) > 127), topology(self.cut > 0))
        self.assertEqual(record['exposure_scale'], 0)
        self.assertEqual(record['edge_noise_scale'], .25)
        self.assertFalse(record['execution']['render']['configuration']['expose_core'])
        self.assertEqual(record['execution']['calibration']['configuration']['effective_exposure_scale'], 0)

    def test_local_exposure_override_does_not_change_paper_or_global_preset(self):
        a = edge_masks(self.cut, 83, 'eye', self.preset, context=self.context({}))
        b = edge_masks(self.cut, 83, 'eye', self.preset, context=self.context({'exposure_scale': 0}))
        np.testing.assert_array_equal(a[0], b[0])
        self.assertGreater(np.asarray(b[1], float).sum(), np.asarray(a[1], float).sum())
        self.assertEqual(self.preset['edge']['exposure_scale'], .35)
        # Omitted controls replay the exact same default pixels, regardless of family.
        again = edge_masks(self.cut, 83, 'body', self.preset, context=self.context({}))
        for x, y in zip(a, again):np.testing.assert_array_equal(x, y)

    def test_noise_zero_removes_seed_jitter_without_blurring_interior(self):
        base = self.cut.copy();edit = self.cut > 0;zero = np.zeros(base.shape)
        outputs = []
        for seed in (3, 92):
            p, i, _ = render_masks(edit, base, base, edit, zero, zero, seed,
                detail_scale=1., hand_tear=True, edge_noise_scale=0, expose_core=False)
            outputs.append(p)
            np.testing.assert_array_equal(p, i)
            np.testing.assert_array_equal(p[30:50, 40:60], base[30:50, 40:60])
        np.testing.assert_array_equal(*outputs)
        noisy = render_masks(edit, base, base, edit, zero, zero, 3,
            detail_scale=1., hand_tear=True, edge_noise_scale=1, expose_core=False)[0]
        self.assertTrue(np.any(noisy != outputs[0]))

    def test_no_core_revision_preserves_unselected_pixels(self):
        base = self.cut.copy();old_ink = np.uint8(base * .7)
        edit = (self.cut > 0) & (np.indices(base.shape)[0] < 40)
        p, i, _ = render_masks(self.cut > 0, base, old_ink, edit,
            np.zeros(base.shape), np.ones(base.shape)*.2, 83,
            edge_noise_scale=.2, expose_core=False)
        np.testing.assert_array_equal(p[edit], i[edit])
        np.testing.assert_array_equal(p[~edit], base[~edit])
        np.testing.assert_array_equal(i[~edit], old_ink[~edit])

    def test_invalid_controls_rejected(self):
        for key in ('exposure_scale', 'edge_noise_scale'):
            for value in (-.01, 1.01, np.nan, np.inf, True, '0'):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.context({key: value})
        with self.assertRaises(ValueError):
            calibrated_fields(self.cut, 83, 1000, self.preset['edge'], {'exposure_scale': -1})

    def test_revision_compiler_preserves_local_controls(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            Image.fromarray(self.cut).save(root/'cut.png')
            doc = {'canvas': [100,80], 'layers': [dict(id='eye', cut_mask='cut.png',
                destination_xy=[0,0], size=[100,80], edge_seed=83)]}
            (root/'layers.json').write_text(json.dumps(doc))
            (root/'preset.json').write_text(json.dumps(self.preset))
            (root/'placement.json').write_text(json.dumps(dict(scale=1., canvas=[100,80],
                assembly_manifest_sha256=digest(root/'layers.json'))))
            plan = dict(layers='layers.json', grading='grade.json', preset='preset.json',
                placement_record='placement.json', reference_observation='Original pupil has no pale outline.',
                pieces={'eye': dict(edge_kind='mixed', reason='Preserve small original eye shape.',
                    allow_subpixel_reason='No white border on pupil.',
                    edge_options=dict(exposure_scale=0, edge_noise_scale=.25, tear_strength=.2))})
            (root/'plan.json').write_text(json.dumps(plan))
            cfg = prepare(root/'plan.json', root/'compiled')
            self.assertEqual(cfg['pieces']['eye']['edge_noise_scale'], .25)
            self.assertFalse(cfg['pieces']['eye']['expose_core'])
            with np.load(cfg['pieces']['eye']['fields']) as fields:
                self.assertFalse(fields['exposure_px'].any())


if __name__ == '__main__':
    with contextlib.redirect_stderr(io.StringIO()):unittest.main()
