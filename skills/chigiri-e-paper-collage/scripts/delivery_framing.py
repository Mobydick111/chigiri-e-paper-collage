"""Place assembled paper on the skill's standard delivery canvas."""
from __future__ import annotations

import math

from PIL import Image

from composition_policy import CANVASES


def place(assembly, plan, orientation, *, scale=None, offset=(0, 0)):
    """Use the native subject mask for a single, uniform placement of all papers."""
    width, height = CANVASES[orientation]
    with Image.open(plan['subject_mask']) as mask:
        if list(mask.size) != plan['canvas']:
            raise ValueError('delivery framing mask differs from the working canvas')
        bounds = mask.convert('L').getbbox()
    if not bounds:
        raise ValueError('delivery framing needs a nonempty subject mask')
    left, top, right, bottom = bounds
    if scale is None:
        # Start near the scale of the reviewed historical compositions.
        scale = min(1., .68 * width / (right - left), .68 * height / (bottom - top))
    dx, dy = offset
    if not all(math.isfinite(value) for value in (scale, dx, dy)) or scale <= 0:
        raise ValueError('delivery scale must be positive and offsets must be finite')
    tx = width / 2 + dx - scale * (left + right) / 2
    ty = height / 2 + dy - scale * (top + bottom) / 2
    placed = [left * scale + tx, top * scale + ty, right * scale + tx, bottom * scale + ty]
    if placed[0] < 0 or placed[1] < 0 or placed[2] > width or placed[3] > height:
        raise ValueError('delivery placement would crop the subject')
    return {**assembly, 'canvas': [width, height], 'placement': {
        'orientation': orientation,
        'working_canvas': plan['canvas'], 'scale': scale, 'translation_pixels': [tx, ty],
        'subject_bounds': list(bounds), 'delivery_bounds': placed,
    }}
