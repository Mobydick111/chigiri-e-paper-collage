"""Integrity checks for preset SUPPORT on composition-policy runs."""
from __future__ import annotations

import numpy as np
from PIL import Image

from assembly_core import _compose
from source_workflow import sha256


def preset_background_report(assembly: dict, support_record: dict, final_image: Image.Image,
                             subject: Image.Image | None = None) -> dict:
    """Verify the bound preset is intact wherever no paper or shadow is rendered."""
    source = assembly.get('support', {})
    path = support_record.get('path')
    if (not path or source.get('path') != path or source.get('sha256') != support_record.get('sha256')
            or sha256(path) != support_record.get('sha256')):
        return {'status': 'FAIL', 'reason': 'preset SUPPORT path or hash binding differs'}

    canvas = tuple(assembly.get('canvas', ()))
    if len(canvas) != 2 or final_image.size != canvas:
        return {'status': 'FAIL', 'reason': 'final image does not match the frozen canvas'}
    if subject is None:
        composed, subject, _, _ = _compose(assembly)
        if not np.array_equal(np.asarray(composed), np.asarray(final_image.convert('RGB'))):
            return {'status': 'FAIL', 'reason': 'final image differs from the recorded layer recomposition'}

    expected = Image.open(path).convert('RGB').resize(canvas, Image.Resampling.LANCZOS)
    expected_pixels = np.asarray(expected)
    actual_pixels = np.asarray(final_image.convert('RGB'))
    alpha = np.asarray(subject.convert('RGBA'))[:, :, 3]
    stamp=assembly.get('stamp')
    if stamp:
        # Requested stamps remain independent assets, excluded from untouched SUPPORT.
        stamp_layer=Image.new('RGBA',canvas)
        stamp_layer.alpha_composite(Image.open(stamp['path']).convert('RGBA'),tuple(stamp['destination_xy']))
        alpha=np.maximum(alpha,np.asarray(stamp_layer)[:,:,3])
    untouched = alpha == 0
    changed = np.any(expected_pixels != actual_pixels, axis=2)
    mismatch_count = int(np.count_nonzero(untouched & changed))
    clear_pixels = int(np.count_nonzero(untouched))
    occupied_y, occupied_x = np.nonzero(~untouched)
    occupied_bbox = ([int(occupied_x.min()), int(occupied_y.min()),
                      int(occupied_x.max()) + 1, int(occupied_y.max()) + 1]
                     if occupied_x.size else None)
    return {
        'status': 'PASS' if mismatch_count == 0 and clear_pixels > 0 else 'FAIL',
        'preset_support_sha256': support_record['sha256'],
        'canvas': list(canvas),
        'untouched_background_pixels': clear_pixels,
        'untouched_background_fraction': float(clear_pixels / alpha.size) if alpha.size else 0.0,
        'paper_shadow_and_stamp_bbox': occupied_bbox,
        'changed_pixels_outside_paper_and_shadow': mismatch_count,
        'reason': ('no visible untouched preset SUPPORT remains' if clear_pixels == 0 else
                   None if mismatch_count == 0 else 'pixels outside rendered paper and shadow differ from preset SUPPORT'),
    }
