"""Prepare and preserve one independent, post-delivery stamp image request."""
from __future__ import annotations

from datetime import date as calendar_date
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
import uuid

import numpy as np
from PIL import Image

from assembly_core import asset
from learning_workflow import report_status
from source_workflow import choose_backend, now_iso, read_json, sha256


_REQUEST_NAME = 'stamp-request.json'
_TERMINAL_DELIVERY = {'PASS', 'COMPLETED_WITH_ISSUES'}
_TERMINAL_REPORT = {'completed', 'completed_with_issues'}


def _check_asset(record, path, label):
    if not path.is_file() or record != asset(path):
        raise ValueError(f'{label} differs from the selected delivery')


def _selected_delivery(root, run):
    manifest_path = root / 'delivery-manifest.json'
    if not manifest_path.is_file() or not run.get('best_valid_version'):
        raise ValueError('finish and select a qualified collage delivery before preparing a stamp')
    manifest = read_json(manifest_path)
    version = Path(run['best_valid_version']).resolve()
    selection_path = root / 'version-selection.json'
    status = manifest.get('status')
    if (status not in _TERMINAL_DELIVERY or version.parent != root / 'versions'
            or manifest.get('workflow') != run.get('workflow')
            or manifest.get('rules_version') != run.get('rules_version')
            or not (version / 'status.json').is_file()
            or read_json(version / 'status.json').get('status') != status):
        raise ValueError('stamp requires the terminal selected qualified delivery')
    for field, path in (
            ('final_image', version / 'final-collage.png'),
            ('layers', version / 'layers.json'),
            ('integrity', version / 'validation.json'),
            ('visual_review', version / 'final-review.json'),
            ('selection', selection_path)):
        _check_asset(manifest.get(field), path, field)
    selection = read_json(selection_path)
    if (selection.get('selected') != str(version)
            or not any(row.get('version') == str(version) and row.get('status') == status
                       and row.get('review') == manifest['visual_review']
                       for row in selection.get('versions', []))):
        raise ValueError('version selection differs from the delivered collage')
    review = read_json(version / 'final-review.json')
    if (review.get('decision') != ('ACCEPT' if status == 'PASS' else 'ACCEPT_WITH_ISSUES')
            or review.get('image_sha256') != manifest['final_image']['sha256']
            or review.get('layers_sha256') != manifest['layers']['sha256']):
        raise ValueError('stamp requires the final visual review for the selected version')
    integrity = read_json(version / 'validation.json')
    if (integrity.get('coverage', {}).get('status') != 'PASS'
            or integrity.get('exact_layer_recomposition') is not True
            or integrity.get('source_issues') != []):
        raise ValueError('stamp requires mechanically qualified selected artwork')
    if read_json(version / 'layers.json').get('stamp') is not None:
        raise ValueError('choose the original unsigned delivery for a stamp')
    return version, manifest_path, manifest


def _finished_report(root, run, manifest_path, delivery_status):
    report = report_status(root)
    path = Path(report['report'])
    outcome = report['report_status']
    if (outcome not in _TERMINAL_REPORT or report.get('run_id') != run.get('run_id')
            or report['report_changed_since_save'] or report['pending_report']
            or not path.is_file()
            or (delivery_status == 'COMPLETED_WITH_ISSUES' and outcome != 'completed_with_issues')):
        raise ValueError('save the completed run report before preparing a stamp')
    report_saved = (root / 'learning' / 'context.json').stat().st_mtime_ns
    if report_saved < manifest_path.stat().st_mtime_ns:
        raise ValueError('save the completed run report for the current selected delivery')

    # Final review of a qualified result with issues leaves an iteration
    # checkpoint. A later completed report closes it, and also closes a
    # rejected alternative when the existing selected delivery was retained.
    if run.get('status') not in _TERMINAL_DELIVERY:
        run_updated = (root / 'run.json').stat().st_mtime_ns
        if (run.get('status') not in {'NEEDS_NEXT_ROUND', 'NEEDS_FINE_REVISION'}
                or report_saved < run_updated):
            raise ValueError('finish the active collage iteration before preparing a stamp')
    return path


def _bound_delivery(run_path):
    from joint_workflow import load

    root, run = load(run_path)
    version, manifest_path, manifest = _selected_delivery(root, run)
    report_path = _finished_report(root, run, manifest_path, manifest['status'])
    return root, run, {
        'version': str(version),
        'base_image': manifest['final_image'],
        'base_layers': manifest['layers'],
        'delivery_manifest': asset(manifest_path),
        'run_report': asset(report_path),
    }


def _first_letter(text):
    if isinstance(text, str):
        for index, character in enumerate(text):
            if unicodedata.category(character).startswith('L'):
                end = index + 1
                while end < len(text) and unicodedata.category(text[end]).startswith('M'):
                    end += 1
                return text[index:end]
    raise ValueError('stamp wording must contain a Unicode letter or character')


def _date_literal(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}\.[0-9]{2}\.[0-9]{2}', value):
        raise ValueError('stamp date must use YYYY.MM.DD')
    try:
        calendar_date.fromisoformat(value.replace('.', '-'))
    except ValueError:
        raise ValueError('stamp date must be a valid calendar date') from None
    return value


def _prompt(letter, date):
    return (
        'Make one isolated signature for a hand-torn newspaper collage. Use a clean, flat, '
        'pure white background with ample white margins and no paper texture, gradient, '
        'shadow, other artwork, or annotations. Make one compact horizontal line with the '
        'red seal on the left and the handwritten date immediately to its right. Align their '
        'optical centers vertically and leave a small horizontal gap. Do not stack them.\n'
        f'1. On the left, a small square brick-red seal containing exactly the glyph “{letter}”. '
        'Preserve its exact shape and case. Use a restrained irregular ink edge and subtle '
        'dry-ink breaks. Any knockout inside the seal should be pure white. Keep the seal '
        'only slightly taller than the handwritten digits, about 1.05 to 1.3 times their height.\n'
        f'2. Immediately to its right, write exactly {date} once on a single line in '
        'charcoal-black handwriting. The date is several times wider than the seal. '
        'Each digit and period must remain distinct and readable. Use a lightly uneven '
        'handwritten baseline, with no other marks.\n'
    )


def _evidence_path(directory, backend):
    return directory / ('raw-stamp.api.json' if backend == 'openai-api' else 'stamp-evidence.json')


def prepare_stamp(run_path, text, date, backend=None):
    """Freeze an isolated generation request containing only one glyph and the date."""
    root, run, delivery = _bound_delivery(run_path)
    letter = _first_letter(text)
    date = _date_literal(date)
    backend = choose_backend(backend or run.get('backend') or 'auto')
    model = None
    if backend == 'openai-api':
        from generate_openai_image import load_config

        model = load_config()['model']

    attempt = uuid.uuid4().hex
    directory = root / 'stamps' / attempt
    directory.mkdir(parents=True)
    request_path = directory / _REQUEST_NAME
    prompt = directory / 'prompt.txt'
    prompt.write_text(_prompt(letter, date), encoding='utf-8')
    request = {
        **delivery, 'status': 'AWAITING_STAMP_IMAGE', 'stage': 'stamp', 'attempt': attempt,
        'created_at': now_iso(), 'backend': backend, 'model': model, 'size': '1024x1024',
        'quality': 'high', 'images': [], 'text': letter, 'date': date,
        'request': str(request_path), 'prompt': str(prompt), 'prompt_sha256': sha256(prompt),
        'output': str(directory / 'raw-stamp.png'), 'evidence': str(_evidence_path(directory, backend)),
    }
    data = _json_bytes(request)
    (directory / 'request.sha256').write_text(hashlib.sha256(data).hexdigest() + '\n', encoding='ascii')
    _publish(request_path, data)
    return request


def _json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _publish(path, data):
    """Publish complete immutable bytes, allowing an identical concurrent retry."""
    fd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f'stamp attempt already recorded a different {path.name}') from None
    finally:
        os.unlink(temporary)


def read_stamp_request(run_path, request_path):
    """Check frozen prompt, fixed output paths and the still-selected base."""
    root, _, delivery = _bound_delivery(run_path)
    request_path = Path(request_path).resolve()
    directory = request_path.parent
    if (request_path.name != _REQUEST_NAME or directory.parent != root / 'stamps'
            or not re.fullmatch(r'[0-9a-f]{32}', directory.name)):
        raise ValueError('use a prepared stamp request belonging to this run')
    if sha256(request_path) != (directory / 'request.sha256').read_text(encoding='ascii').strip():
        raise ValueError('frozen stamp request changed')
    request = read_json(request_path)
    prompt = directory / 'prompt.txt'
    if (request.get('stage') != 'stamp' or request.get('attempt') != directory.name
            or request.get('request') != str(request_path) or request.get('images') != []
            or request.get('case_budget_record') or request.get('prompt') != str(prompt)
            or request.get('output') != str(directory / 'raw-stamp.png')
            or request.get('evidence') != str(_evidence_path(directory, request['backend']))):
        raise ValueError('frozen stamp request paths or stage differ')
    if sha256(prompt) != request.get('prompt_sha256'):
        raise ValueError('frozen stamp prompt changed')
    if any(request.get(field) != value for field, value in delivery.items()):
        raise ValueError('stamp request is bound to a different delivery or run report')
    return request


def _verify_png(data):
    with Image.open(BytesIO(data)) as image:
        if image.format != 'PNG' or getattr(image, 'n_frames', 1) != 1:
            raise ValueError('stamp model output must be a single PNG image')
        image.verify()


def verify_stamp_output(request_path, image_path, evidence_path):
    """Bind actual returned pixels and verify evidence without claiming unseen transport."""
    request_path = Path(request_path).resolve()
    request = read_stamp_request(request_path.parents[2], request_path)
    output = Path(request['output'])
    evidence_path = Path(evidence_path).resolve()
    image_path = Path(image_path).resolve()
    if evidence_path != Path(request['evidence']):
        raise ValueError('stamp model evidence path differs from the request')
    data = image_path.read_bytes()
    _verify_png(data)
    image_hash = hashlib.sha256(data).hexdigest()
    expected = {
        'backend': request['backend'], 'request': str(request_path),
        'request_sha256': sha256(request_path), 'output': str(output),
        'output_sha256': image_hash, 'status': 'SUCCESS',
    }
    if request['backend'] == 'openai-api':
        if not evidence_path.is_file():
            raise ValueError('execute the frozen stamp request with the OpenAI API adapter first')
        evidence = read_json(evidence_path)
        if evidence.get('model_call_started') is not True or evidence.get('model') != request['model']:
            raise ValueError('API evidence does not attest the frozen stamp call')
    else:
        _publish(output, data)
        if not evidence_path.is_file():
            evidence = {**expected, 'evidence_source': 'agent-supplied-model-output',
                        'supplied_image': {'path': str(image_path), 'sha256': image_hash}}
            try:
                _publish(evidence_path, _json_bytes(evidence))
            except ValueError:
                # Another import can bind the same bytes from a different path.
                if not evidence_path.is_file():
                    raise
        evidence = read_json(evidence_path)
        if (evidence.get('evidence_source') != 'agent-supplied-model-output'
                or evidence.get('supplied_image', {}).get('sha256') != image_hash):
            raise ValueError('stamp model output evidence has an unknown source')
    if (any(evidence.get(field) != value for field, value in expected.items())
            or not output.is_file() or sha256(output) != image_hash):
        raise ValueError('stamp model output or evidence differs from the recorded attempt')
    return evidence


def _ink_box(mask):
    columns = np.flatnonzero(mask.any(axis=0))
    rows = np.flatnonzero(mask.any(axis=1))
    return int(columns[0]), int(rows[0]), int(columns[-1] + 1), int(rows[-1] + 1)


def _check_layout(red_ink, charcoal_ink):
    seal_left, seal_top, seal_right, seal_bottom = _ink_box(red_ink)
    date_left, date_top, date_right, date_bottom = _ink_box(charcoal_ink)
    seal_height = seal_bottom - seal_top
    date_height = date_bottom - date_top
    seal_width = seal_right - seal_left
    date_width = date_right - date_left
    gap = date_left - seal_right
    overlap = min(seal_bottom, date_bottom) - max(seal_top, date_top)
    center_distance = abs((seal_top + seal_bottom) - (date_top + date_bottom)) / 2
    if (not 0 <= gap <= max(seal_height, date_height)
            or not 0.65 <= seal_height / date_height <= 1.4
            or date_width < 1.8 * seal_width
            or overlap < 0.5 * min(seal_height, date_height)
            or center_distance > 0.5 * date_height):
        raise ValueError('generate a corrected stamp image with a small red seal on the left '
                         'and the date on the right, close together and aligned on one line')


def prepare_transparent_image(image_path):
    """Extract red seal and dark date ink with continuous, white-free edges."""
    with Image.open(image_path) as image:
        pixels = np.asarray(image.convert('RGBA'), dtype=np.float32)
    rgb, native_alpha = pixels[:, :, :3], pixels[:, :, 3] / 255
    darkness = 255 - rgb.min(axis=2)
    red = (rgb[:, :, 0] - rgb[:, :, 1:].max(axis=2)) > 0.13 * darkness
    strong = (darkness > 40) & (native_alpha > 0.2)
    red_ink = strong & red
    charcoal_ink = strong & ~red
    if not red_ink.any() or not charcoal_ink.any():
        raise ValueError('stamp image needs both red seal ink and a dark handwritten date')
    _check_layout(red_ink, charcoal_ink)

    # The ratio to representative core ink estimates coverage. Invert the
    # white matte before assigning alpha so edge pixels do not carry white.
    if np.any(native_alpha == 0):
        cleaned = rgb
        opacity = native_alpha * np.clip((darkness - 5) / 7, 0, 1)
    else:
        red_core = np.percentile(darkness[red_ink], 98)
        dark_core = np.percentile(darkness[charcoal_ink], 98)
        coverage = np.clip(darkness / np.where(red, red_core, dark_core), 0, 1)
        cleaned = 255 - (255 - rgb) / np.maximum(coverage[:, :, None], 1e-6)
        opacity = native_alpha * coverage * np.clip((darkness - 5) / 7, 0, 1)
    alpha = np.rint(opacity * 255)
    cleaned[alpha == 0] = 0
    result = Image.fromarray(np.uint8(np.dstack((np.rint(np.clip(cleaned, 0, 255)), alpha))))
    return result.crop(result.getchannel('A').getbbox())
