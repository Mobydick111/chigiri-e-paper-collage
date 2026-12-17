"""Recording affects retained files while creative evidence stays identical."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from current_fixture import CurrentRunFixture
import case_budget
import joint_workflow as joint
import orchestrate_generation as cli
from source_workflow import resolve_source
from test_source_return import AssembledRun


class RunRecordingTests(CurrentRunFixture, unittest.TestCase):
    def command(self, *args):
        stdout = io.StringIO()
        with patch.object(sys, 'argv', ['orchestrate_generation.py', *map(str, args)]), contextlib.redirect_stdout(stdout):
            self.assertEqual(cli.main(), 0)
        return json.loads(stdout.getvalue())

    def test_compact_run_counts_a_model_call_without_diagnostic_records(self):
        self.assertEqual(self.command('inspect', '--run', self.root)['recording_mode'], 'compact')
        self.command('prepare', '--run', self.root)
        request = self.root / 'generation-request.json'
        call = self.command('start-call', '--request', request)
        self.assertTrue(call['call_id'])
        with self.assertRaisesRegex(ValueError, 'already'):
            case_budget.start_call(request)
        self.assertEqual(self.command('inspect', '--run', self.root)['budget']['artwork_calls']['used'], 1)
        self.assertFalse((self.root / 'learning').exists())
        self.assertFalse((self.root / 'performance.jsonl').exists())
        budget = joint.read(self.root / 'run.json')['case_budget_record']
        self.assertFalse(Path(budget['path']).with_name('timing').exists())

    def test_full_mode_archives_input_and_continues_after_source_moves(self):
        full = self.base / 'full'
        result = self.command('init', '--material-manifest', self.manifest, '--output-dir', full,
                              '--subject', self.user_subject, '--recording', 'full')
        self.assertEqual(result['recording_mode'], 'full')
        full_run = joint.read(full / 'run.json')
        archive = Path(full_run['material_manifest'])
        manifest = joint.read(archive)
        saved = resolve_source(manifest['source_images'][0], archive, manifest)
        self.assertEqual(saved.read_bytes(), self.source.read_bytes())
        self.assertTrue((full / 'learning/report.md').is_file())
        self.assertTrue((full / 'performance.jsonl').is_file())
        self.source.rename(self.source.with_name('moved.png'))
        child = self.base / 'child'
        continued = joint.init(self.manifest, child, self.user_subject, continue_case=full)
        self.assertEqual(continued['recording_mode'], 'full')
        self.assertEqual(continued['material_manifest'], str(archive))
        self.assertEqual(continued['case_id'], full_run['case_id'])
        joint.write(child / 'subject-brief.json', self.brief)
        self.command('prepare', '--run', child)
        with self.assertRaisesRegex(ValueError, 'inherits the recording mode'):
            joint.init(self.manifest, self.base / 'conflicting', continue_case=full, recording='compact')


class RecordingParityTests(unittest.TestCase):
    def test_same_candidate_evidence_and_collage_with_smaller_retained_search(self):
        outputs = []
        for mode in ('compact', 'full'):
            class Fixture(AssembledRun, unittest.TestCase):
                recording = mode

            fixture = Fixture()
            self.addCleanup(fixture.doCleanups)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                fixture.setUp()
                version = fixture.assembled_version()
            search = fixture.base / 'search'
            records = [joint.read(path) for path in sorted((search / 'proposal-records').glob('*.json'))]
            candidates = [[(row['id'], row['score'], {key: asset['sha256'] for key, asset in row['evidence'].items()})
                           for row in record['candidates']] for record in records]
            files = [path.stat() for path in search.rglob('*') if path.is_file()]
            retained_bytes = sum({(row.st_dev, row.st_ino): row.st_size for row in files}.values())
            outputs.append((candidates, (version / 'final-collage.png').read_bytes(), retained_bytes))
        compact, full = outputs
        self.assertEqual(compact[:2], full[:2])
        self.assertLess(compact[2], full[2])
