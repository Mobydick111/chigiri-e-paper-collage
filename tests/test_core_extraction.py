"""The active workflow stays independent from frozen legacy state machines."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import assembly_core
import joint_workflow
import source_workflow


class CoreExtractionTest(unittest.TestCase):
    def test_backend_priority_and_explicit_choice(self):
        self.assertEqual(source_workflow.choose_backend('auto'), 'chatgpt-imagegen')
        self.assertEqual(source_workflow.choose_backend('auto', ['chatgpt-imagegen']), 'openai-api')
        self.assertEqual(source_workflow.choose_backend('openai-api'), 'openai-api')
        with self.assertRaisesRegex(ValueError, 'no image backend'):
            source_workflow.choose_backend('auto', source_workflow.BACKEND_ORDER)
        with self.assertRaisesRegex(ValueError, 'explicitly selected'):
            source_workflow.choose_backend('openai-api', ['openai-api'])

    def test_cli_passes_unavailable_capabilities_to_selection(self):
        import orchestrate_generation as cli
        args = cli.build_parser().parse_args([
            'init', '--material-manifest', 'material.json', '--output-dir', 'run',
            '--unavailable-backend', 'chatgpt-imagegen'])
        self.assertEqual(source_workflow.choose_backend(args.backend, args.unavailable_backend), 'openai-api')
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(joint_workflow, 'initialize_run', return_value={}) as initialize, patch.object(joint_workflow, 'write'):
                joint_workflow.init(Path('material.json'), Path(directory)/'run', unavailable_backends=args.unavailable_backend)
                self.assertEqual(initialize.call_args.args[-1], ['chatgpt-imagegen'])

    def test_current_workflow_does_not_import_legacy_state_machines(self):
        forbidden = {'model_workflow', 'programmatic_workflow', 'material_workflow',
                     'local_patch_workflow', 'placement_workflow'}
        self.assertTrue(forbidden.isdisjoint(sys.modules))
        self.assertEqual(joint_workflow.VERSION, 16)
        self.assertEqual(source_workflow.RULES_VERSION, 15)
        self.assertEqual(source_workflow.WORKFLOW, 'joint-outline-programmatic')
        for name in ('_geometry', '_render_pieces', '_source_footprints', '_compose'):
            self.assertTrue(callable(getattr(assembly_core, name)))



if __name__ == '__main__':
    unittest.main()
