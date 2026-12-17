"""Execution evidence comes from successful work, including the failure path."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from paper_edges import calibrated_fields, render_masks
from programmatic_render import edge_masks, load_preset


class EdgeExecutionTest(unittest.TestCase):
    def setUp(self):
        self.cut = np.zeros((40, 60), np.uint8)
        self.cut[8:32, 8:52] = 255
        self.preset = load_preset()

    def test_default_v6_records_actual_parameters_without_changing_pixels(self):
        record = {}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = edge_masks(self.cut, 83, 'paper', self.preset, record=record)
        events = [json.loads(line) for line in stderr.getvalue().splitlines()]
        self.assertEqual(len(events), 2)
        self.assertEqual(events, list(record['execution'].values()))
        for event in events:
            self.assertEqual(event['status'], 'SUCCESS')
            self.assertEqual(event['configuration']['algorithm'], 'torn-fiber-v6')
            self.assertEqual(event['seed'], 83)
            self.assertTrue(event['completed_at'])
        cfg = events[0]['configuration']['effective_edge']
        self.assertEqual(cfg, self.preset['edge'])
        self.assertEqual(cfg['exposure_scale'], .35)
        with patch('paper_edges._execution_success'):
            without_logging = edge_masks(self.cut, 83, 'paper', self.preset)
        self.assertEqual([im.tobytes() for im in result], [im.tobytes() for im in without_logging])
        self.preset['edge']['exposure_scale'] = .5
        self.assertEqual(record['execution']['calibration']['configuration']['effective_edge']['exposure_scale'], .35)

    def test_failed_calibration_does_not_claim_success_or_keep_stale_record(self):
        record = {'status': 'SUCCESS'}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(ValueError):
            calibrated_fields(self.cut > 0, 83, -1, self.preset['edge'], execution_record=record)
        self.assertEqual(record, {})
        self.assertEqual(stderr.getvalue(), '')

    def test_failed_render_does_not_leave_old_assembly_execution(self):
        record = {'execution': {'render': {'status': 'SUCCESS'}}}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), patch('paper_edges.render_masks', side_effect=ValueError('render failed')):
            with self.assertRaisesRegex(ValueError, 'render failed'):
                edge_masks(self.cut, 83, 'paper', self.preset, record=record)
        self.assertNotIn('execution', record)
        events = [json.loads(line) for line in stderr.getvalue().splitlines()]
        self.assertEqual([e['stage'] for e in events], ['paper_edges.calibrated_fields'])

    def test_revision_renderer_records_only_render_and_rejects_invalid_fields(self):
        record = {}
        stderr = io.StringIO()
        width = np.ones(self.cut.shape)
        with contextlib.redirect_stderr(stderr):
            render_masks(self.cut, self.cut, self.cut, self.cut, width, width, 83,
                         hand_tear=True, execution_record=record)
        self.assertEqual(record['stage'], 'paper_edges.render_masks')
        self.assertNotIn('effective_edge', record['configuration'])
        self.assertEqual(json.loads(stderr.getvalue()), record)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(ValueError):
            render_masks(self.cut, self.cut, self.cut, self.cut, -width, width, 83,
                         hand_tear=True, execution_record=record)
        self.assertEqual(record, {})



if __name__ == '__main__':
    unittest.main()
