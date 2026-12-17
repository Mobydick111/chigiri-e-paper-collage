"""User API transport preserves frozen inputs and records actual outcomes."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import generate_openai_image as api
import source_workflow

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


class ImageApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'key.txt').write_text('test-private-credential')
        self.config = self.root/'config.json'
        self.config.write_text(json.dumps({'api_key_file': 'key.txt'}))
        prompt = self.root/'prompt.txt'
        prompt.write_text('Keep the full source-conditioned prompt.\nSecond line.')
        self.frozen = dict(backend='openai-api', model=api.DEFAULT_MODEL,
                           prompt=str(prompt), prompt_sha256=api.digest(prompt.read_bytes()),
                           images=[], size='1024x1024', quality='low',
                           output=str(self.root/'output.png'))
        self.request = self.root/'request.json'

    def save_request(self):
        self.request.write_text(json.dumps(self.frozen))

    def response(self):
        response = io.BytesIO(json.dumps({'data': [{'b64_json': base64.b64encode(PNG).decode()}],
                                          'usage': {'total_tokens': 5}}).encode())
        response.headers = {'x-request-id': 'test-request'}
        return response

    def test_generation_saves_png_and_bound_evidence(self):
        self.save_request()
        with patch.object(api.urllib.request, 'urlopen', return_value=self.response()) as send:
            result = api.generate(self.request, self.config)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, api.API_ROOT+'/images/generations')
        self.assertEqual(json.loads(request.data)['prompt'], Path(self.frozen['prompt']).read_text())
        self.assertEqual(Path(result['output']).read_bytes(), PNG)
        evidence = json.loads((self.root/'output.api.json').read_text())
        self.assertEqual(evidence['request_sha256'], api.digest(self.request.read_bytes()))
        self.assertEqual(evidence['request_id'], 'test-request')
        self.assertNotIn('test-private-credential', json.dumps(evidence))
        with patch.object(api.urllib.request, 'urlopen') as send:
            with self.assertRaisesRegex(ValueError, 'already exists'):
                api.generate(self.request, self.config)
            send.assert_not_called()

    def test_api_reserves_task_capacity_before_network_and_keeps_one_call(self):
        import case_budget
        run={}
        case_budget.initialize(self.root/'run',run)
        self.frozen['case_budget_record']=case_budget.context(run)
        self.save_request()
        def response(request,timeout):
            self.assertEqual(case_budget.snapshot(run)['artwork_calls']['used'],1)
            return self.response()
        with patch.object(api.urllib.request,'urlopen',side_effect=response):
            result=api.generate(self.request,self.config)
        self.assertIn('call_id',result)
        self.assertEqual(case_budget.snapshot(run)['artwork_calls']['used'],1)

    def test_ordered_reference_images_use_edit_endpoint(self):
        for i, data in enumerate([b'first-image-content', b'second-image-content']):
            path = self.root/f'{i}.png'
            path.write_bytes(data)
            self.frozen['images'].append(dict(path=str(path), sha256=api.digest(data)))
        self.save_request()
        with patch.object(api.urllib.request, 'urlopen', return_value=self.response()) as send:
            api.generate(self.request, self.config)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, api.API_ROOT+'/images/edits')
        self.assertEqual(request.data.count(b'name="image[]"'), 2)
        self.assertLess(request.data.index(b'first-image-content'), request.data.index(b'second-image-content'))
        self.assertIn(Path(self.frozen['prompt']).read_bytes(), request.data)

    def test_changed_input_is_rejected_before_network_call(self):
        image = self.root/'image.png'
        image.write_bytes(b'changed')
        self.frozen['images'] = [dict(path=str(image), sha256=api.digest(b'original'))]
        self.save_request()
        with patch.object(api.urllib.request, 'urlopen') as send:
            with self.assertRaisesRegex(ValueError, 'input changed'):
                api.generate(self.request, self.config)
            send.assert_not_called()

    def test_annotated_artwork_is_an_ordinary_full_colour_image_input(self):
        image=self.root/'annotated-artwork.png';image.write_bytes(PNG)
        self.frozen.update(images=[dict(path=str(image),sha256=api.digest(PNG))])
        endpoint,content_type,body=api.build_request(self.frozen,api.DEFAULT_MODEL)
        self.assertEqual(endpoint,'/images/edits')
        self.assertEqual(body.count(b'name="image[]"'),1)
        self.assertNotIn(b'name="mask"',body)
        self.assertIn(PNG,body)

    def test_http_failure_is_recorded_without_leaking_credentials_or_retry(self):
        self.save_request()
        error = urllib.error.HTTPError(api.API_ROOT, 403, 'test-private-credential', {},
                                       io.BytesIO(b'test-private-credential'))
        with patch.object(api.urllib.request, 'urlopen', side_effect=error) as send:
            with self.assertRaisesRegex(RuntimeError, 'HTTP 403'):
                api.generate(self.request, self.config)
            self.assertEqual(send.call_count, 1)
        evidence = (self.root/'output.api.json').read_text()
        self.assertNotIn('test-private-credential', evidence)
        self.assertTrue(json.loads(evidence)['model_call_started'])
        self.assertFalse((self.root/'output.png').exists())

    def test_init_freezes_user_api_model(self):
        image = self.root/'source.png'
        image.write_bytes(PNG)
        manifest = self.root/'material.json'
        manifest.write_text(json.dumps({'source_images': [{'id': 'source', 'path': str(image)}]}))
        config = api.load_config(self.config)
        with patch.object(api, 'load_config', return_value=config):
            run = source_workflow.initialize_run(manifest, self.root/'run', None,
                       unavailable_backends=['chatgpt-imagegen'])
        self.assertEqual(run['backend'], 'openai-api')
        self.assertEqual(run['model'], 'gpt-image-2.5-sunburst')
        self.assertEqual(run['backend_order'], ['chatgpt-imagegen', 'openai-api'])


if __name__ == '__main__':
    unittest.main()
