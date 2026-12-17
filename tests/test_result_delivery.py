"""Existing related results survive failed qualification without becoming PASS."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import joint_workflow as j
from result_delivery import share_result
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v16_workflow as fixtures
from current_fixture import reviewed_choice, FINAL_CHECKS


class ResultDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name)

    def review(self, image, kind='real_material_assembly', **updates):
        row = dict(image_sha256=j.sha256(image), artifact_kind=kind,
                   inspected=True, related_to_request=True,
                   observation='Fixture collage inspected: two joined paper planes.',
                   issues=['The preserved qualification check failed.'])
        row.update(updates)
        path = self.p / 'result-review.json'
        path.write_text(json.dumps(row))
        return path

    def test_failed_recomposition_is_shared_with_unchanged_pixels_and_records(self):
        image = self.p / 'final-collage.png'
        Image.new('RGB', (30, 20), (120, 140, 160)).save(image)
        # This malformed layer record represents a failed verification adapter.
        (self.p / 'layers.json').write_text('{}')
        status = self.p / 'status.json'
        status.write_text(json.dumps({'status': 'FAILED', 'error': 'recomposition failed'}))
        before = status.read_bytes()
        result = share_result(image, self.review(image), self.p / 'shared')
        self.assertEqual(result['status'], 'RESULT_SHARED')
        self.assertEqual(image.read_bytes(), Path(result['image']).read_bytes())
        self.assertEqual(before, status.read_bytes())
        self.assertFalse((self.p / 'delivery-manifest.json').exists())
        record = j.read(result['report'])
        self.assertEqual(record['recorded_checks']['current_exact_recomposition']['status'], 'ERROR')
        self.assertEqual(record['recorded_checks']['status.json']['result']['status'], 'FAILED')
        self.assertNotEqual(record['qualification_status'], 'PASS')

    def test_model_artwork_can_be_shared_without_claiming_actual_assembly(self):
        image = self.p / 'reference-attempt-1.png'
        Image.new('RGB', (30, 20), (100, 150, 130)).save(image)
        result = share_result(image, self.review(image, 'model_artwork'), self.p / 'artwork')
        self.assertIn('未完成真实素材拼装', Path(result['viewer']).read_text())
        self.assertEqual(j.read(result['report'])['artifact_kind'], 'model_artwork')

    def test_missing_unrelated_and_stale_results_are_not_published(self):
        image = self.p / 'image.png'
        Image.new('RGB', (10, 10)).save(image)
        with self.assertRaisesRegex(ValueError, 'relation'):
            share_result(image, self.review(image, related_to_request=False), self.p / 'unrelated')
        with self.assertRaisesRegex(ValueError, 'stale'):
            share_result(image, self.review(image, image_sha256='wrong'), self.p / 'stale')
        review = self.review(image)
        image.unlink()
        with self.assertRaises(FileNotFoundError):
            share_result(image, review, self.p / 'missing')
        self.assertFalse((self.p / 'missing').exists())


class FailedAssemblyAvailabilityTests(fixtures.V16WorkflowTests):
    """Inherit the real-route helpers; load_tests below runs only these methods."""

    def test_failed_gate_keeps_exportable_actual_assembly(self):
        result = self.search()
        selected = reviewed_choice(self.p, result['report'], self.decisions(result), self.base / 'chosen')
        sentinel = b'{"existing_verified_best":"must survive"}'
        (self.p / 'delivery-manifest.json').write_bytes(sentinel)
        failed = {'status': 'FAIL', 'interior_gap_pixels': 1, 'shared_seam_gap_pixels': 1,
                  'gaps': [{'pixels': 1, 'bbox': [79, 49, 80, 50]}]}
        with patch('outline_workflow.coverage_report', return_value=failed), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'leak SUPPORT'):
                j.assemble(self.p, selected['piece_plan'])
        out = self.p / 'versions/v01'
        self.assertTrue((out / 'final-collage.png').is_file())
        self.assertTrue((out / 'layers.json').is_file())
        self.assertEqual(j.read(out / 'validation.json')['coverage']['status'], 'FAIL')
        self.assertEqual(j.read(out / 'status.json')['status'], 'FAILED')
        self.assertEqual(j.read(out / 'result-availability.json')['status'], 'RESULT_AVAILABLE')
        self.assertEqual((self.p / 'delivery-manifest.json').read_bytes(), sentinel)
        from best_available import select_best
        context=j.read(self.p/'run.json')['case_budget_record']['path']
        budget=j.read(context);budget['limits']['assemblies']=1;j.write(context,budget)
        before=(out/'status.json').read_bytes()
        selection=self.put('assembly-choice.json',dict(field='assemblies',
            selected=j.asset(out/'final-collage.png'),inspected=True,
            selection_reason='Only actual assembly; preserve its coverage failure.'))
        self.assertEqual(select_best(self.p,selection)['status'],'AWAITING_FINAL_REVIEW')
        self.assertEqual((out/'status.json').read_bytes(),before)
        self.assertEqual((self.p / 'delivery-manifest.json').read_bytes(), sentinel)
        review = self.put('failed-final-review.json', {
            'version': str(out), 'image_sha256': j.sha256(out / 'final-collage.png'),
            'layers_sha256': j.sha256(out / 'layers.json'), 'decision': 'ACCEPT_WITH_ISSUES',
            'select_as_best': True, 'selection_reason': 'Fixture inspection.',
            'remaining_issues': ['Preserved coverage failure.'],
            'blind_reading': self.reading(j.sha256(out / 'final-collage.png')),
            'checks': {k: {'status': 'pass', 'observation': 'Fixture observation.'} for k in FINAL_CHECKS},
            'comparison': {'reference_sha256': j.sha256(self.p / 'reference-approved.png'),
                           'inspected_scales': ['thumbnail', 'delivery', 'detail'],
                           'observation': 'Fixture reference compared.'}})
        with self.assertRaisesRegex(ValueError, 'share-result'):
            j.finish(self.p, review)
        self.assertEqual((self.p / 'delivery-manifest.json').read_bytes(), sentinel)
def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(ResultDeliveryTests))
    names = [n for n in FailedAssemblyAvailabilityTests.__dict__ if n.startswith('test_')]
    suite.addTests(FailedAssemblyAvailabilityTests(n) for n in names)
    return suite


if __name__ == '__main__':
    unittest.main()
