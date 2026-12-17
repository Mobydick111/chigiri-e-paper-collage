"""Public workflow boundaries for the constrained tools, not visual quality."""
import contextlib
import io
import json
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
from source_workflow import sha256
from assembly_core import _assembly_preset
import orchestrate_generation as orchestrator
from orchestrate_generation import build_parser

def write(path, value):
    Path(path).write_text(json.dumps(value), encoding="utf-8")


class ConstrainedWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run_root = self.root / 'run'
        self.run_root.mkdir()




    def test_grading_policy_new_runs_opt_in_historical_snapshots_remain_replayable(self):
        root = self.root / 'grading-fixture'
        root.mkdir()
        bounded, _ = _assembly_preset(root, {'grading_algorithm': 'bounded-median-v1'}, {})
        self.assertEqual(bounded['lab']['algorithm'], 'bounded-median-v1')
        historical, _ = _assembly_preset(root, {}, {})
        self.assertNotEqual(historical['lab'].get('algorithm'), 'bounded-median-v1')
        (root / 'programmatic').mkdir()
        write(root / 'programmatic/render-preset.json', historical)
        replay, source = _assembly_preset(root, {'grading_algorithm': 'bounded-median-v1'}, {})
        self.assertEqual(source, 'recorded_snapshot')
        self.assertNotEqual(replay['lab'].get('algorithm'), 'bounded-median-v1')
        changed, _ = _assembly_preset(root, {}, {'grading_algorithm': 'bounded-median-v1'})
        self.assertEqual(changed['lab']['algorithm'], 'bounded-median-v1')

    def test_cli_routes_joint_outline_artifacts_explicitly(self):
        parser = build_parser()
        args = parser.parse_args(['outline-import', '--run', '/tmp/run.json', '--plan', '/tmp/geometry.json', '--output-dir', '/tmp/geometry'])
        self.assertEqual(args.plan, Path('/tmp/geometry.json'))
        args = parser.parse_args(['assemble', '--run', '/tmp/run.json', '--piece-plan', '/tmp/plan.json'])
        self.assertEqual(args.command, 'assemble')

    def test_cli_output_mode_can_be_set_before_or_after_subcommand(self):
        parser = build_parser()
        before = parser.parse_args([
            '--output', 'full', 'prepare', '--run', '/tmp/run.json'])
        after = parser.parse_args([
            'prepare', '--run', '/tmp/run.json', '--output', 'full'])
        default = parser.parse_args(['prepare', '--run', '/tmp/run.json'])
        self.assertEqual(before.output, 'full')
        self.assertEqual(after.output, 'full')
        self.assertEqual(default.output, 'summary')

    def test_inspect_parser_accepts_paginated_piece_query(self):
        parser = build_parser()
        args = parser.parse_args([
            'inspect', 'pieces', '--run', '/tmp/run.json', '--filter', 'leaf',
            '--page', '2', '--page-size', '7', '--output', 'full'])
        self.assertEqual(args.command, 'inspect')
        self.assertEqual(args.view, 'pieces')
        self.assertEqual(args.filter_text, 'leaf')
        self.assertEqual((args.page, args.page_size), (2, 7))
        self.assertEqual(args.output, 'full')

    def test_summary_is_bounded_and_points_to_next_step(self):
        run_path = self.run_root / 'run.json'
        payload = {
            'status': 'READY_FOR_OUTLINE',
            'remaining_issues': ['first', 'second'],
            'report': str(self.run_root / 'material-candidates.json'),
            'large_evidence': {'payload': 'x' * 100_000},
        }
        summary = orchestrator._summary('search-materials', payload, run_path)
        self.assertEqual(summary['command'], 'search-materials')
        self.assertEqual(summary['status'], 'READY_FOR_OUTLINE')
        self.assertEqual(summary['issue_count'], 2)
        self.assertEqual(summary['next_step'], 'outline-extract')
        self.assertIn('report', summary['result_paths'])
        # The summary should never carry the evidence payload into stdout.
        self.assertLess(len(json.dumps(summary, ensure_ascii=False)), 8_192)

    def test_inspect_status_and_piece_index_are_read_only_and_paginated(self):
        # joint.load validates the v16 contract; the rest of the index is
        # intentionally tiny fixture data, while evidence remains on disk.
        run = {
            'rules_version': 16,
            'workflow': 'joint-outline-programmatic',
            'status': 'AWAITING_MATERIAL_REVIEW',
            'subject': 'test subject',
            'best_valid_version': None,
        }
        import case_budget
        case_budget.initialize(self.run_root,run)
        (self.run_root/'generation-record.json').write_text(json.dumps({'attempts':[]}),encoding='utf-8')
        (self.run_root / 'run.json').write_text(json.dumps(run), encoding='utf-8')
        plan = {'pieces': [
            {'id': 1, 'material_family': 'leaf', 'source_crop_id': 'crop-a'},
            {'id': 2, 'material_family': 'petal', 'source_crop_id': 'crop-b'},
            {'id': 3, 'material_family': 'stem', 'source_crop_id': 'crop-c'},
        ]}
        (self.run_root / 'allocated-piece-plan.json').write_text(json.dumps(plan), encoding='utf-8')
        proposal_dir = self.run_root / 'proposal-records'
        proposal_dir.mkdir()
        for piece_id in (1, 2, 3):
            (proposal_dir / f'{piece_id}.json').write_text(json.dumps({
                'piece_id': piece_id,
                'diagnostics': {'status': 'ok'},
                'candidates': [{'id': f'candidate-{piece_id}'}],
            }), encoding='utf-8')

        status = orchestrator.inspect_run(self.run_root, 'status')
        self.assertEqual(status['status'], 'AWAITING_MATERIAL_REVIEW')
        self.assertEqual(status['subject'], 'test subject')

        page = orchestrator.inspect_run(self.run_root, 'pieces', page=2, page_size=2)
        self.assertEqual((page['total'], page['pages'], page['page']), (3, 2, 2))
        self.assertEqual([row['id'] for row in page['pieces']], ['3'])
        filtered = orchestrator.inspect_run(self.run_root, 'pieces', filter_text='PETAL')
        self.assertEqual([row['id'] for row in filtered['pieces']], ['2'])
        self.assertEqual(filtered['pieces'][0]['candidate_count'], 1)

        # Inspect must not modify the run or proposal records.
        self.assertEqual(json.loads((self.run_root / 'run.json').read_text()), run)

    def test_inspect_piece_full_loads_only_requested_proposal(self):
        run = {
            'rules_version': 16,
            'workflow': 'joint-outline-programmatic',
            'status': 'AWAITING_MATERIAL_REVIEW',
        }
        (self.run_root / 'run.json').write_text(json.dumps(run), encoding='utf-8')
        (self.run_root / 'allocated-piece-plan.json').write_text(
            json.dumps({'pieces': [{'id': 9, 'material_family': 'ink'}]}), encoding='utf-8')
        proposal_dir = self.run_root / 'proposal-records'
        proposal_dir.mkdir()
        detail = {'piece_id': 9, 'candidates': [{'id': 'chosen', 'evidence': {'raw': {'path': '/tmp/raw.png'}}}]}
        (proposal_dir / '9.json').write_text(json.dumps(detail), encoding='utf-8')

        result = orchestrator.inspect_run(self.run_root, 'piece', piece_id='9', output='full')
        self.assertEqual(result['piece']['id'], '9')
        self.assertEqual(result['piece']['proposal'], detail)

    def test_cli_main_outputs_json_without_progress_in_summary_or_full(self):
        payload = {
            'status': 'AWAITING_MATERIAL_REVIEW',
            'report': str(self.run_root / 'material-candidates.json'),
            'evidence': {'candidate_text': 'texture ' * 20_000},
            'issues': ['Review texture at native resolution'],
        }

        def search(*args):
            print('material candidates 1 12')
            print('paper_edge_execution event', file=sys.stderr)
            return payload

        base = [
            'orchestrate_generation.py', 'search-materials',
            '--run', str(self.run_root / 'run.json'),
            '--piece-plan', str(self.root / 'plan.json'),
            '--output-dir', str(self.root / 'search'),
        ]
        for output, extra in [('summary', []), ('full', ['--output', 'full'])]:
            with self.subTest(output=output):
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch.object(sys, 'argv', base + extra), \
                     patch.object(orchestrator.joint, 'search', side_effect=search), \
                     contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    self.assertEqual(orchestrator.main(), 0)
                result = json.loads(stdout.getvalue())
                self.assertEqual(stderr.getvalue(), '')
                self.assertEqual(result['status'], payload['status'])
                if output == 'full':
                    self.assertEqual(result, payload)
                else:
                    self.assertEqual(result['issue_count'], 1)
                    self.assertLess(len(stdout.getvalue().encode('utf-8')), 8_192)

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', base + ['--verbose']), \
             patch.object(orchestrator.joint, 'search', side_effect=search), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            self.assertEqual(orchestrator.main(), 0)
        self.assertEqual(json.loads(stdout.getvalue())['status'], payload['status'])
        self.assertIn('material candidates 1 12', stderr.getvalue())
        self.assertIn('paper_edge_execution event', stderr.getvalue())

    def test_cli_main_keeps_paginated_inspect_results_in_default_output(self):
        payload = {
            'status': 'AWAITING_MATERIAL_REVIEW', 'total': 21,
            'page': 2, 'page_size': 20, 'pages': 2, 'filter': None,
            'pieces': [{'id': '21', 'material_family': 'leaf'}],
            'run': str(self.run_root / 'run.json'),
        }
        stdout = io.StringIO()
        with patch.object(sys, 'argv', [
            'orchestrate_generation.py', 'inspect', 'pieces',
            '--run', str(self.run_root), '--page', '2',
        ]), patch.object(orchestrator, 'inspect_run', return_value=payload), \
             contextlib.redirect_stdout(stdout):
            self.assertEqual(orchestrator.main(), 0)
        result = json.loads(stdout.getvalue())
        self.assertEqual(result['pieces'], payload['pieces'])
        self.assertEqual((result['total'], result['page'], result['page_size']), (21, 2, 20))


if __name__ == '__main__':
    unittest.main()
