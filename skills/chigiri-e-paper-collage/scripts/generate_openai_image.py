#!/usr/bin/env python3
"""Execute one frozen image request with the user's OpenAI API credentials."""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import mimetypes
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

from workflow_timing import capture_run, root_for_request, span

API_ROOT = 'https://api.openai.com/v1'
DEFAULT_MODEL = 'gpt-image-2.5-sunburst'


def load_config(path=None):
    path = Path(path) if path else Path.home() / '.config/chigiri-e-paper-collage/openai-api.json'
    config = json.loads(path.read_text(encoding='utf-8'))
    config.setdefault('model', DEFAULT_MODEL)
    if not isinstance(config['model'], str) or not config['model'].strip():
        raise ValueError('API model must be a nonempty string')
    key_file = Path(config['api_key_file']).expanduser()
    if not key_file.is_absolute():
        key_file = path.parent / key_file
    if not key_file.is_file():
        raise ValueError('configured API key file is missing')
    config['api_key_file'] = str(key_file)
    return config


def load_key(config):
    path = Path(config['api_key_file'])
    if path.suffix.lower() == '.rtf':
        key = subprocess.check_output(
            ['textutil', '-convert', 'txt', '-stdout', str(path)],
            stderr=subprocess.DEVNULL, text=True).strip()
    else:
        key = path.read_text(encoding='utf-8').strip()
    if not key or any(c.isspace() for c in key):
        raise ValueError('API key file must contain one key')
    return key


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build_request(frozen, model):
    prompt_bytes = Path(frozen['prompt']).read_bytes()
    if digest(prompt_bytes) != frozen['prompt_sha256']:
        raise ValueError('frozen prompt changed')
    fields = dict(model=model, prompt=prompt_bytes.decode('utf-8'),
                  size=frozen['size'], quality=frozen['quality'], n=1)
    images = []
    for row in frozen['images']:
        path = Path(row['path'])
        data = path.read_bytes()
        if digest(data) != row['sha256']:
            raise ValueError('frozen image input changed')
        images.append((path, data))
    if not images:
        return '/images/generations', 'application/json', json.dumps(fields).encode()
    boundary = 'image-' + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                      f'\r\n\r\n{value}\r\n').encode())
    for index, (path, data) in enumerate(images, 1):
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; '
                  f'filename="input-{index}{path.suffix}"\r\nContent-Type: {mime}\r\n\r\n')
        parts.extend([header.encode(), data, b'\r\n'])
    parts.append(f'--{boundary}--\r\n'.encode())
    return '/images/edits', f'multipart/form-data; boundary={boundary}', b''.join(parts)


def _generate(request_path, config_path=None, timeout=240):
    request_path = Path(request_path).resolve()
    frozen_bytes = request_path.read_bytes()
    frozen = json.loads(frozen_bytes)
    if frozen['backend'] != 'openai-api':
        raise ValueError('prepare a request with backend openai-api first')
    stage = frozen.get('stage')
    if stage == 'stamp':
        from stamp_generation import read_stamp_request

        if read_stamp_request(request_path.parents[2], request_path) != frozen:
            raise ValueError('frozen stamp request changed')
    config = load_config(config_path)
    model = frozen['model']
    if not model or model != config['model']:
        raise ValueError('API model differs from frozen request; prepare a new request')
    output = Path(frozen['output'])
    evidence_path = output.with_suffix('.api.json')
    if output.exists() or evidence_path.exists():
        raise ValueError('output or API evidence already exists; prepare a fresh attempt')
    endpoint, content_type, body = build_request(frozen, model)
    key = load_key(config)
    output.parent.mkdir(parents=True, exist_ok=True)
    evidence = dict(backend='openai-api', model=model, endpoint=API_ROOT + endpoint,
                    request=str(request_path), request_sha256=digest(frozen_bytes),
                    model_call_started=True)
    request = urllib.request.Request(API_ROOT + endpoint, data=body,
                                     headers={'Authorization': 'Bearer ' + key,
                                              'Content-Type': content_type})
    if stage == 'stamp':
        try:
            with (output.parent / 'api-call-started.json').open('x', encoding='utf-8') as stream:
                json.dump({'request_sha256': evidence['request_sha256']}, stream)
        except FileExistsError:
            raise ValueError('stamp attempt already has an API call; prepare a fresh attempt') from None
    call_id = None
    if frozen.get('case_budget_record'):
        from case_budget import start_call
        call_id = start_call(request_path)['call_id']
        evidence['call_id'] = call_id
    try:
        with span({'guide': 'model.guide', 'stamp': 'model.stamp'}.get(stage, 'model.artwork'),
                  kind='model',call_id=call_id):
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.load(response)
                evidence['request_id'] = response.headers.get('x-request-id')
        png = base64.b64decode(result['data'][0]['b64_json'], validate=True)
        if not png.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('API did not return a PNG image')
        with output.open('xb') as stream:
            stream.write(png)
        evidence.update(status='SUCCESS', output=str(output.resolve()), output_sha256=digest(png),
                        usage=result.get('usage'), returned_model=result.get('model'))
    except Exception as error:
        # Do not log response bodies, auth headers or credential-bearing exceptions.
        message = f'HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else type(error).__name__
        evidence.update(status='FAILED', error=message)
        raise RuntimeError(f'OpenAI image call failed ({message}); see {evidence_path}') from None
    finally:
        if call_id:
            from case_budget import finish_call
            finish_call(request_path, call_id, evidence.get('status', 'FAILED'))
        with evidence_path.open('x', encoding='utf-8') as stream:
            json.dump(evidence, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    return evidence


def generate(request_path, config_path=None, timeout=240):
    frozen = json.loads(Path(request_path).read_text())
    root = None
    if frozen.get('case_budget_record'):
        try:
            root = root_for_request(request_path)
        except (OSError, ValueError, KeyError):
            print('Timing unavailable: image request has no associated run', file=sys.stderr)
    from run_recording import mode_for_run
    context = capture_run(root, 'api.generate') if root and mode_for_run(root) == 'full' else contextlib.nullcontext()
    with context:
        return _generate(request_path, config_path, timeout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--timeout', type=float, default=240)
    args = parser.parse_args()
    try:
        result = generate(args.request, args.config, args.timeout)
    except Exception as error:
        # Runtime errors above are sanitized; preflight errors contain no key values.
        print(f'Error: {error}' if isinstance(error, (ValueError, RuntimeError, OSError))
              else f'Error: {type(error).__name__}', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
