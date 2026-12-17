"""Freeze stamps only for completed deliveries and preserve actual model pixels."""
import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from generate_openai_image import generate
from learning_workflow import initialize_run, save_report
from source_workflow import read_json, sha256, write_json
from stamp_generation import prepare_stamp, prepare_transparent_image, read_stamp_request, verify_stamp_output


def asset(path):
    return {'path': str(path), 'sha256': sha256(path)}


class StampGenerationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.version = self.root / 'versions' / 'v01'
        self.version.mkdir(parents=True)
        self.run = self.root / 'run.json'
        self.manifest = self.root / 'delivery-manifest.json'
        self.final = self.version / 'final-collage.png'
        self.layers = self.version / 'layers.json'
        Image.new('RGB', (12, 16), 'pink').save(self.final)
        write_json(self.layers, {'stamp': None})
        write_json(self.run, {'status': 'PASS', 'rules_version': 16, 'run_id': 'stamp-fixture',
                              'workflow': 'joint-outline-programmatic', 'backend': 'chatgpt-imagegen',
                              'best_valid_version': str(self.version)})
        self.delivery()
        initialize_run(self.root)
        self.complete_report()
        self.response = self.root / 'actual-model-return.png'
        image = Image.new('RGB', (28, 15), 'white')
        ink = ImageDraw.Draw(image)
        ink.rectangle((3, 3, 8, 9), fill=(165, 30, 40))
        ink.point((5, 6), fill='white')
        ink.point((2, 5), fill=(210, 143, 148))
        ink.line((12, 4, 12, 9), fill=(42, 42, 44))
        ink.point((14, 8), fill=(148, 148, 149))
        ink.line((24, 4, 24, 9), fill=(42, 42, 44))
        image.save(self.response)

    def delivery(self, status='PASS'):
        review = self.version / 'final-review.json'
        integrity = self.version / 'validation.json'
        selection = self.root / 'version-selection.json'
        write_json(review, {'decision': 'ACCEPT' if status == 'PASS' else 'ACCEPT_WITH_ISSUES',
                            'image_sha256': sha256(self.final), 'layers_sha256': sha256(self.layers)})
        write_json(integrity, {'coverage': {'status': 'PASS'}, 'source_issues': [],
                               'exact_layer_recomposition': True})
        write_json(self.version / 'status.json', {'status': status})
        write_json(selection, {'selected': str(self.version), 'versions': [
            {'version': str(self.version), 'status': status, 'review': asset(review)}]})
        write_json(self.manifest, {
            'status': status, 'rules_version': 16, 'workflow': 'joint-outline-programmatic',
            'final_image': asset(self.final), 'layers': asset(self.layers), 'selection': asset(selection),
            'visual_review': asset(review), 'integrity': asset(integrity),
        })

    def complete_report(self, outcome='completed'):
        draft = self.root / 'draft.md'
        draft.write_text(f'Reviewed selected delivery: {outcome}.', encoding='utf-8')
        save_report(self.root, draft, outcome)

    def prepare(self, text='  🎨 e\u0301clair', date='2026.11.23', backend=None):
        return prepare_stamp(self.root, text, date, backend)

    def test_only_first_letter_and_literal_date_are_frozen_in_an_independent_attempt(self):
        before = {p: p.read_bytes() for p in (self.run, self.manifest, self.final, self.layers)}
        request = self.prepare()
        prompt = Path(request['prompt']).read_text(encoding='utf-8')
        self.assertEqual(request['text'], 'e\u0301')
        self.assertIn('e\u0301', prompt)
        self.assertIn('2026.11.23', prompt)
        self.assertIn('red seal on the left', prompt)
        self.assertIn('handwritten date immediately to its right', prompt)
        self.assertNotIn('clair', json.dumps(request, ensure_ascii=False) + prompt)
        self.assertEqual(request['images'], [])
        self.assertEqual(request['base_image'], asset(self.final))
        self.assertNotIn('case_budget_record', request)
        self.assertEqual(request, read_stamp_request(self.root, request['request']))
        other = self.prepare('山海')
        self.assertEqual(other['text'], '山')
        self.assertNotEqual(other['request'], request['request'])
        self.assertEqual(self.prepare(' “Jing” ', backend='chatgpt-imagegen')['text'], 'J')
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        with self.assertRaisesRegex(ValueError, 'Unicode letter'):
            self.prepare(' 42 🧾')
        with self.assertRaisesRegex(ValueError, 'valid calendar date'):
            self.prepare(date='2026.02.29')

    def test_saved_report_and_selected_delivery_gate(self):
        run = read_json(self.run)
        run['status'] = 'AWAITING_FINAL_REVIEW'
        write_json(self.run, run)
        self.complete_report()
        with self.assertRaisesRegex(ValueError, 'active collage iteration'):
            self.prepare()
        self.delivery('COMPLETED_WITH_ISSUES')
        run['status'] = 'NEEDS_NEXT_ROUND'
        write_json(self.run, run)
        self.complete_report('completed_with_issues')
        self.assertEqual(self.prepare()['version'], str(self.version))

        # Retain the older selected delivery after finishing a later rejected version.
        alternate = self.version.parent / 'v02'
        alternate.mkdir()
        write_json(alternate / 'status.json', {'status': 'NEEDS_FINE_REVISION'})
        run.update(status='NEEDS_FINE_REVISION', current_version=str(alternate))
        write_json(self.run, run)
        with self.assertRaisesRegex(ValueError, 'active collage iteration'):
            self.prepare()
        self.complete_report('completed_with_issues')
        self.assertEqual(self.prepare()['version'], str(self.version))
        self.complete_report('paused')
        with self.assertRaisesRegex(ValueError, 'completed run report'):
            self.prepare()

    def test_changed_request_prompt_or_selected_layer_is_detected(self):
        one, two, three = self.prepare(), self.prepare(), self.prepare()
        Path(one['request']).write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'frozen stamp request changed'):
            read_stamp_request(self.root, one['request'])
        Path(two['prompt']).write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'frozen stamp prompt changed'):
            read_stamp_request(self.root, two['request'])
        self.layers.write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'layers differs'):
            read_stamp_request(self.root, three['request'])

    def test_report_must_follow_the_current_terminal_selection(self):
        self.delivery()
        with self.assertRaisesRegex(ValueError, 'report for the current selected delivery'):
            self.prepare()
        self.complete_report()
        self.assertEqual(self.prepare()['version'], str(self.version))

    def test_native_output_is_copied_once_and_binds_its_exact_bytes(self):
        request = self.prepare()
        def record(file):
            return verify_stamp_output(request['request'], file, request['evidence'])

        copy = self.root / 'same-response.png'
        copy.write_bytes(self.response.read_bytes())
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(record, (copy, self.response)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(Path(request['output']).read_bytes(), self.response.read_bytes())
        self.assertEqual(results[0]['evidence_source'], 'agent-supplied-model-output')
        self.assertNotIn('model_call_started', results[0])
        Image.new('RGB', (15, 15), 'white').save(copy)
        with self.assertRaisesRegex(ValueError, 'different raw-stamp'):
            record(copy)

    def test_white_matte_is_removed_without_erasing_knockout_or_date(self):
        output = prepare_transparent_image(self.response)
        self.assertEqual(output.mode, 'RGBA')
        self.assertEqual(output.size, (23, 7))
        self.assertEqual(output.getpixel((3, 3)), (0, 0, 0, 0))
        core = output.getpixel((1, 2))
        halo = output.getpixel((0, 2))
        self.assertEqual(core, (165, 30, 40, 255))
        self.assertTrue(110 < halo[3] < 140)
        self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(halo[:3], core[:3])))
        self.assertEqual(output.getpixel((10, 5)), (42, 42, 44, 255))
        native = self.root / 'rgba.png'
        output.save(native)
        self.assertEqual(prepare_transparent_image(native).tobytes(), output.tobytes())

    def test_wrong_stamp_order_scale_or_alignment_requires_a_corrected_image(self):
        for label, seal, date in (
                ('right', (70, 20, 80, 30), (25, 21, 59, 29)),
                ('stacked', (25, 8, 35, 18), (23, 23, 57, 31)),
                ('large', (25, 14, 43, 34), (47, 21, 90, 29)),
                ('large-gap', (12, 20, 22, 30), (48, 21, 82, 29)),
                ('misaligned', (25, 14, 35, 24), (39, 23, 73, 31))):
            with self.subTest(label=label):
                image = Image.new('RGB', (100, 46), 'white')
                ink = ImageDraw.Draw(image)
                ink.rectangle(seal, fill=(165, 30, 40))
                ink.rectangle(date, fill=(42, 42, 44))
                image.save(self.response)
                with self.assertRaisesRegex(ValueError, 'small red seal on the left'):
                    prepare_transparent_image(self.response)

    def test_openai_stamp_has_own_evidence_and_no_main_budget_or_timing(self):
        key = self.root / 'local-key'
        key.write_text('test-key-not-in-evidence', encoding='utf-8')
        run = read_json(self.run)
        run['backend'] = 'openai-api'
        write_json(self.run, run)
        encoded = base64.b64encode(self.response.read_bytes()).decode('ascii')
        response = BytesIO(json.dumps({'data': [{'b64_json': encoded}]}).encode())
        response.headers = {'x-request-id': 'test-call'}
        with patch('generate_openai_image.load_config', return_value={
                'model': 'stamp-test-model', 'api_key_file': str(key)}), \
             patch('generate_openai_image.urllib.request.urlopen', return_value=response) as transport, \
             patch('generate_openai_image.capture_run') as main_timing:
            request = self.prepare()
            self.assertEqual(request['backend'], 'openai-api')
            result = generate(request['request'])
            self.assertEqual(result['request_id'], 'test-call')
            self.assertEqual(verify_stamp_output(request['request'], request['output'], request['evidence']),
                             result)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                generate(request['request'])
            self.assertEqual(transport.call_count, 1)
            main_timing.assert_not_called()
        self.assertNotIn(key.read_text(), Path(request['evidence']).read_text())

    def test_openai_failure_is_preserved_without_response_body(self):
        key = self.root / 'local-key'
        key.write_text('private-test-key', encoding='utf-8')
        error = HTTPError('https://api.openai.com/v1/images/generations', 429,
                          'private-response-message', {}, None)
        with patch('generate_openai_image.load_config', return_value={
                'model': 'stamp-test-model', 'api_key_file': str(key)}), \
             patch('generate_openai_image.urllib.request.urlopen', side_effect=error) as transport:
            request = self.prepare(backend='openai-api')
            with self.assertRaisesRegex(RuntimeError, 'HTTP 429'):
                generate(request['request'])
            with self.assertRaisesRegex(ValueError, 'already exists'):
                generate(request['request'])
            self.assertEqual(transport.call_count, 1)
        self.assertFalse(Path(request['output']).exists())
        evidence = read_json(request['evidence'])
        self.assertEqual((evidence['status'], evidence['error']), ('FAILED', 'HTTP 429'))
        self.assertNotIn('private-', Path(request['evidence']).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
