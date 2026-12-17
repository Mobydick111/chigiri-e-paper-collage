"""Frozen, material-aware reserved annotation colours for joint references.

Selection inspects actual effective source interiors, never atlas labels or
frames. It proposes a colour; Agent inspection of the generated reference is
still required because native marks cannot be distinguished by colour alone.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


PALETTE = {'red': '#FF0000', 'magenta': '#FF00FF', 'green': '#00FF00', 'cyan': '#00FFFF'}
DETECTOR = {'id': 'bounded-reserved-hue-hysteresis-v1',
            'strong_hue_tolerance': 8, 'strong_min_saturation': 150, 'strong_min_value': 96,
            'weak_hue_tolerance': 18, 'weak_min_saturation': 35, 'weak_min_value': 35,
            'max_anchor_distance_pixels': 2}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rgb(colour):
    if isinstance(colour, str):
        value = PALETTE.get(colour.lower(), colour)
        if len(value) != 7 or value[0] != '#':
            raise ValueError('guide colour must be a palette name or #RRGGBB')
        try:
            return [int(value[i:i+2], 16) for i in (1, 3, 5)]
        except ValueError as error:
            raise ValueError('guide colour must be #RRGGBB') from error
    if (not isinstance(colour, (list, tuple)) or len(colour) != 3 or
            any(type(v) is not int or not 0 <= v <= 255 for v in colour)):
        raise ValueError('guide rgb must be three integers in 0..255')
    return list(colour)


def make_guide_spec(colour, *, width_px=2., reference_width=1536):
    rgb = _rgb(colour)
    spec = {'version': 1, 'rgb': rgb, 'hex': '#'+''.join(f'{v:02X}' for v in rgb),
            'width_px_at_reference_width': float(width_px), 'reference_width': reference_width,
            'detector': dict(DETECTOR)}
    return validate_guide_spec(spec)


def validate_guide_spec(spec):
    """Reject unversioned or broadened detectors rather than silently guessing."""
    value = copy.deepcopy(spec)
    if not isinstance(value, dict) or type(value.get('version')) is not int or value.get('version') != 1:
        raise ValueError('guide_spec requires version 1')
    rgb = _rgb(value.get('rgb'))
    if value.get('hex') != '#'+''.join(f'{v:02X}' for v in rgb):
        raise ValueError('guide hex and rgb disagree')
    hsv = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0, 0]
    if hsv[1] < 200 or hsv[2] < 200:
        raise ValueError('reserved guide colour must be bright and saturated')
    width = value.get('width_px_at_reference_width')
    if (not isinstance(width, (int, float)) or isinstance(width, bool) or
            not np.isfinite(width) or not .5 <= width <= 4):
        raise ValueError('guide width must be finite in .5..4 pixels at reference width')
    if type(value.get('reference_width')) is not int or value['reference_width'] < 1:
        raise ValueError('guide reference_width must be a positive integer')
    # Changing these bounds is a new detector, not a per-run tolerance escape.
    if value.get('detector') != DETECTOR:
        raise ValueError('unknown or modified reserved guide detector')
    return value


def guide_spec_sha256(spec):
    return hashlib.sha256(json.dumps(validate_guide_spec(spec), sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def guide_lines(rgb, spec, *, diagnostics=None):
    """Observed colour only; bounded AA recovery never bridges an absent line."""
    spec = validate_guide_spec(spec)
    pixels = np.asarray(rgb)
    if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype != np.uint8:
        raise ValueError('guide detection requires uint8 RGB pixels')
    hsv = cv2.cvtColor(pixels, cv2.COLOR_RGB2HSV).astype(np.int16)
    hue = int(cv2.cvtColor(np.uint8([[spec['rgb']]]), cv2.COLOR_RGB2HSV)[0, 0, 0])
    hue_distance = np.abs(hsv[..., 0]-hue)
    hue_distance = np.minimum(hue_distance, 180-hue_distance)
    cfg = spec['detector']
    strong = ((hue_distance <= cfg['strong_hue_tolerance']) &
              (hsv[..., 1] >= cfg['strong_min_saturation']) &
              (hsv[..., 2] >= cfg['strong_min_value']))
    weak = ((hue_distance <= cfg['weak_hue_tolerance']) &
            (hsv[..., 1] >= cfg['weak_min_saturation']) &
            (hsv[..., 2] >= cfg['weak_min_value']))
    line = strong.copy()
    for _ in range(cfg['max_anchor_distance_pixels']):
        adjacent = cv2.dilate(np.uint8(line), np.ones((3, 3), np.uint8)) > 0
        line |= adjacent & weak
    if diagnostics is not None:
        diagnostics.update(method=cfg['id'], guide_rgb=spec['rgb'],
                           guide_spec_sha256=guide_spec_sha256(spec),
                           strong_pixels=int(strong.sum()),
                           recovered_observed_aa_pixels=int(np.count_nonzero(line & ~strong)),
                           max_anchor_distance_pixels=cfg['max_anchor_distance_pixels'],
                           noncolour_pixels_added=0,
                           native_colour_ambiguity='Requires source and generated-reference visual inspection.')
    return line


def _asset_path(record):
    if isinstance(record, (str, Path)):
        return Path(record), None
    path = Path(record['path'])
    return path, record.get('sha256')


def _source_palette(record):
    """All 16-level RGB bins, including rare marks; no thumbnail subsampling."""
    path, expected = _asset_path(record)
    digest = _sha(path)
    if expected and digest != expected:
        raise ValueError('guide selection source changed: '+str(path))
    with Image.open(path) as image:
        rgb = np.asarray(image.convert('RGB'))
    valid = np.ones(rgb.shape[:2], bool)
    mask_asset = None
    if isinstance(record, dict) and record.get('valid_mask'):
        mask_path, expected_mask = _asset_path(record['valid_mask'])
        mask_sha = _sha(mask_path)
        if expected_mask and mask_sha != expected_mask:
            raise ValueError('guide selection valid mask changed')
        with Image.open(mask_path) as image:
            mask = np.asarray(image.convert('L'))
        if mask.shape != valid.shape or not np.isin(mask, [0, 255]).all() or not mask.any():
            raise ValueError('guide selection valid_mask must be nonempty binary effective-crop dimensions')
        valid &= mask > 0
        mask_asset = {'path': str(mask_path.resolve()), 'sha256': mask_sha}
    pixels = rgb[valid]
    quantized = pixels.astype(np.uint16)//16
    keys = quantized[:, 0]*256+quantized[:, 1]*16+quantized[:, 2]
    counts = np.bincount(keys, minlength=4096)
    present = counts > 0
    centres = np.stack([np.bincount(keys, weights=pixels[:, channel], minlength=4096)[present]
                        / counts[present] for channel in range(3)], axis=1)
    binding = {'path': str(path.resolve()), 'sha256': digest,
               'valid_mask': mask_asset, 'eligible_pixels': int(len(pixels)),
               'occupied_colour_bins': int(present.sum())}
    return centres.astype(np.float32), counts[present], binding


def select_guide_spec(records, support, *, requested=None, reason=None,
                      width_px=2., reference_width=1536):
    """Suggest a reserved colour or freeze an explained Agent choice.

    ``records`` is the effective source mapping (optional binary valid_mask
    uses effective crop dimensions). SUPPORT is a path or hashed asset. This
    score is not an art approval and a zero collision rate is not a guarantee.
    """
    if not records:
        raise ValueError('guide selection requires actual source interiors')
    palettes = [(str(key), *_source_palette(row)) for key, row in records.items()]
    palettes.append(('SUPPORT', *_source_palette(support)))
    colours = dict(PALETTE)
    if requested is not None:
        chosen = make_guide_spec(requested, width_px=width_px, reference_width=reference_width)
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('an Agent guide colour override requires a selection reason')
        colours.setdefault('agent_choice', chosen['hex'])
    else:
        chosen = None
    rows = []
    for name, colour in colours.items():
        rgb = np.float32(_rgb(colour))/255
        target_lab = cv2.cvtColor(rgb.reshape(1, 1, 3), cv2.COLOR_RGB2Lab)[0, 0]
        per_source = []
        for key, centres, counts, _ in palettes:
            lab = cv2.cvtColor((centres/255).reshape(1, -1, 3), cv2.COLOR_RGB2Lab)[0]
            distance = np.linalg.norm(lab-target_lab, axis=1)
            order = np.argsort(distance)
            cumulative = np.cumsum(counts[order])/counts.sum()
            q05 = distance[order[min(int(np.searchsorted(cumulative, .05)), len(order)-1)]]
            # Also inspect actual detector confusability; perceptual distance
            # alone can miss a dark native mark with the same hue.
            bins = np.uint8(np.round(centres)).reshape(1, -1, 3)
            hsv = cv2.cvtColor(bins, cv2.COLOR_RGB2HSV)[0].astype(np.int16)
            target_hue = int(cv2.cvtColor(np.uint8([[_rgb(colour)]]), cv2.COLOR_RGB2HSV)[0, 0, 0])
            hue_distance = np.abs(hsv[:, 0]-target_hue)
            hue_distance = np.minimum(hue_distance, 180-hue_distance)
            detected = ((hue_distance <= DETECTOR['strong_hue_tolerance']) &
                        (hsv[:, 1] >= DETECTOR['strong_min_saturation']) &
                        (hsv[:, 2] >= DETECTOR['strong_min_value']))
            per_source.append({'id': key, 'min_delta_e': float(distance.min()),
                               'p05_delta_e': float(q05),
                               'near_colour_fraction': float(counts[distance < 20].sum()/counts.sum()),
                               'detector_collision_fraction': float(counts[detected].sum()/counts.sum())})
        nearest = min(row['min_delta_e'] for row in per_source)
        q05 = min(row['p05_delta_e'] for row in per_source)
        collision = max(row['detector_collision_fraction'] for row in per_source)
        rows.append({'name': name, 'hex': colour, 'score': nearest+.25*q05-150*collision,
                     'sources': per_source})
    rows.sort(key=lambda row: -row['score'])
    if chosen is None:
        chosen = make_guide_spec(rows[0]['hex'], width_px=width_px, reference_width=reference_width)
    chosen['selection'] = {'method': 'actual-interior-colour-bins-v1',
                           'mode': 'agent_choice' if requested is not None else 'automatic_proposal',
                           'reason': reason if requested is not None else
                           'Maximize worst-source colour separation while penalizing native detector collisions.',
                           'sources': {key: binding for key, _, _, binding in palettes},
                           'candidates': rows, 'requires_visual_confirmation': True,
                           'limitations': ['Native marks with reserved hue cannot be distinguished by colour alone.',
                                           'Inspect actual generated guides; do not select by closed-cell count.']}
    return validate_guide_spec(chosen)
