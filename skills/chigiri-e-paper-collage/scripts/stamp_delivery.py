"""Export a signed derivative of the delivered collage in its stamp attempt."""
from __future__ import annotations

import fcntl
import os
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from assembly_core import _compose, asset
from source_return import build_for_run
from source_workflow import read_json as read, sha256, write_json as write
from stamp_generation import prepare_transparent_image, read_stamp_request, verify_stamp_output


def _verified_base(request):
    assembly = read(request['base_layers']['path'])
    if assembly.get('stamp'):
        raise ValueError('base collage already has a stamp')
    with Image.open(request['base_image']['path']) as source:
        base = source.convert('RGB')
    if not np.array_equal(np.asarray(base), np.asarray(_compose(assembly)[0])):
        raise ValueError('delivered base no longer reproduces from its recorded paper layers')
    return assembly, base


def _publish(out, request, binding, ink, xy, assembly, base):
    """Validate in a private directory and publish the entire derivative at once."""
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='.stamp-delivery-') as tmp:
        staged = Path(tmp) / 'package'
        staged.mkdir()
        stamp_path = staged / 'stamp.png'
        ink.save(stamp_path)
        stamp = dict(**asset(stamp_path), destination_xy=list(xy), size=list(ink.size),
                     fixed_to_canvas=True)
        assembly['stamp'] = stamp
        composite = _compose(assembly)[0]
        expected = base.convert('RGBA')
        expected.alpha_composite(ink, tuple(xy))
        if not np.array_equal(np.asarray(composite), np.asarray(expected.convert('RGB'))):
            raise ValueError('signed layers differ from the delivered image plus its stamp')
        if np.array_equal(np.asarray(composite), np.asarray(base)):
            raise ValueError('the placed stamp is invisible against the collage')
        composite.save(staged / 'final-collage.png')

        stamp['path'] = str(out / 'stamp.png')
        write(staged / 'layers.json', assembly)
        outputs = {name: sha256(staged / name) for name in ('stamp.png', 'layers.json', 'final-collage.png')}
        write(staged / 'stamp-record.json', dict(
            status='STAMP_COMPOSED', binding=binding, base_image=request['base_image'],
            base_layers=request['base_layers'], delivery_manifest=request['delivery_manifest'],
            stamp=stamp, outputs=outputs, exact_layer_recomposition=True,
            unchanged_outside_stamp=True))
        os.rename(staged, out)


def _attach_viewer(root, request, result):
    base_manifest = read(request['delivery_manifest']['path'])
    text_path = root / 'story-text.json'
    if not text_path.is_file():
        text_path = Path(request['base_image']['path']).parent / 'source-return' / 'story-text.json'
    try:
        page = build_for_run(root, text_path, version=Path(result['version']))
    except (OSError, ValueError, KeyError, TypeError, cv2.error) as error:
        original = base_manifest.get('viewer')
        result.update(source_return='unavailable', source_return_error=str(error),
                      next_step='repair the signed source-return export or disclose its error alongside the signed PNG')
        if original and Path(original).is_file():
            result.update(source_return='original', viewer=original)
    else:
        result.update(source_return='signed', viewer=page['viewer'])


def apply_stamp(run_path, request_path, image_path, xy, width):
    """Apply an inspected model output; retries can reuse it at a different placement."""
    root = Path(run_path).resolve()
    if root.is_file():
        root = root.parent
    request_path = Path(request_path).resolve()
    request = read_stamp_request(root, request_path)
    if (len(xy) != 2 or any(type(v) is not int or v < 0 for v in xy)
            or type(width) is not int or width < 1):
        raise ValueError('use nonnegative integer x/y and a positive width in delivery pixels')
    with (request_path.parent / '.compose.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        verify_stamp_output(request_path, image_path, request['evidence'])
        raw = Path(request['output'])
        ink = prepare_transparent_image(raw)
        height = max(1, round(ink.height * width / ink.width))
        with Image.open(request['base_image']['path']) as base:
            if xy[0] + width > base.width or xy[1] + height > base.height:
                raise ValueError('the entire seal and date must fit inside the delivery canvas')
        ink = ink.resize((width, height), Image.Resampling.LANCZOS)
        out = request_path.parent / f'signed-{xy[0]}-{xy[1]}-{width}'
        binding = dict(request=asset(request_path), raw_image=asset(raw),
                       evidence=asset(request['evidence']), destination_xy=list(xy), width=width)
        assembly, base = _verified_base(request)
        record_path = out / 'stamp-record.json'
        if out.exists():
            record = read(record_path)
            if (record['binding'] != binding or any(
                    sha256(out / name) != record['outputs'][name]
                    for name in ('stamp.png', 'layers.json', 'final-collage.png'))):
                raise ValueError('existing signed derivative changed since its export')
        else:
            _publish(out, request, binding, ink, xy, assembly, base)
        result = dict(status='STAMP_COMPOSED', version=str(out), image=str(out / 'final-collage.png'),
                      report=str(record_path))
        _attach_viewer(root, request, result)
    return result
