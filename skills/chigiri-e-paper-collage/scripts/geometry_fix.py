"""Replay explicit ownership corrections against an immutable guide extraction."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from outline_workflow import _asset, _binary, _bound, _json, _region_rows, reference_overlay
from source_workflow import read_json


def _id(value):
    return type(value) is int and 1 <= value <= 65535


def _list(edits, key):
    rows = edits.get(key, [])
    if not isinstance(rows, list):
        raise ValueError(f'{key} must be a list')
    return rows


def _assignment_area(row, base, shape):
    if 'mask' in row:
        return _binary(_bound(row['mask'], base), shape)
    points = row['polygon']
    height, width = shape
    if (not isinstance(points, list) or len(points) < 3
            or any(not isinstance(point, list) or len(point) != 2
                   or any(type(n) is not int for n in point)
                   or not (0 <= point[0] < width and 0 <= point[1] < height) for point in points)
            or len({tuple(point) for point in points}) < 3):
        raise ValueError('assign polygon needs at least three distinct native pixel points inside the canvas')
    image = Image.new('1', (width, height))
    ImageDraw.Draw(image).polygon([tuple(point) for point in points], fill=1)
    return np.asarray(image)


def fix(extraction_asset, reference, edits_path, output_dir):
    extraction_path = _bound(extraction_asset, Path.cwd())
    edits_path = Path(edits_path).resolve()
    edits = read_json(edits_path)
    fields = {'extraction_sha256', 'reason', 'discard', 'merge', 'assign', 'fill_gaps'}
    if not isinstance(edits, dict) or edits.keys() - fields:
        raise ValueError('unknown geometry edit field')
    if edits.get('extraction_sha256') != extraction_asset['sha256']:
        raise ValueError('bind geometry edits to the current extraction SHA-256')
    if not isinstance(edits.get('reason'), str) or not edits['reason'].strip():
        raise ValueError('describe the located edits observed on the approved reference')
    extraction = read_json(extraction_path)
    if not extraction.get('explicit_subject'):
        raise ValueError('geometry repairs require an independent subject mask')
    labels_path = _bound(extraction['labels'], extraction_path.parent)
    with Image.open(labels_path) as image:
        original = np.array(image)
    if (original.ndim != 2 or not np.issubdtype(original.dtype, np.integer)
            or original.min() < 0 or original.max() > 65535):
        raise ValueError('extracted labels must use single-channel integer ownership IDs')
    subject_path = _bound(extraction['subject_mask'], extraction_path.parent)
    subject = _binary(subject_path, original.shape)
    if not subject.any() or np.any((original > 0) & ~subject):
        raise ValueError('extraction labels escape the independent subject mask')
    with Image.open(reference) as image:
        if image.size != original.shape[::-1]:
            raise ValueError('repair must use the approved reference canvas')
        rgb = np.asarray(image.convert('RGB'))

    ids = set(map(int, np.unique(original))) - {0}
    mapping = {}
    for key in _list(edits, 'discard'):
        if not _id(key) or key not in ids or key in mapping:
            raise ValueError('discard requires distinct extracted IDs')
        mapping[key] = 0
    for row in _list(edits, 'merge'):
        if not isinstance(row, dict) or row.keys() != {'from', 'into'}:
            raise ValueError('merge needs a from ID and an into ID')
        source, target = row['from'], row['into']
        if not all(_id(key) and key in ids for key in (source, target)) or source in mapping:
            raise ValueError('merge requires an unused source ID and an existing destination ID')
        mapping[source] = target
    if any(target in mapping for target in mapping.values() if target):
        raise ValueError('merge destinations must survive the edit; merge directly into the final ID')
    lookup = np.arange(65536, dtype=np.uint16)
    for source, target in mapping.items():
        lookup[source] = target
    labels = lookup[original]

    assigned = np.zeros(subject.shape, bool)
    for row in _list(edits, 'assign'):
        if (not isinstance(row, dict) or row.keys() not in ({'id', 'mask'}, {'id', 'polygon'})
                or not _id(row['id']) or row['id'] in mapping):
            raise ValueError('assign needs a surviving or new ID and either a binary mask or a polygon')
        area = _assignment_area(row, edits_path.parent, subject.shape)
        if not area.any() or np.any(area & (~subject | assigned)):
            raise ValueError('assigned masks must be nonempty, disjoint and inside the subject')
        labels[area] = row['id']
        assigned |= area

    requested = np.zeros(subject.shape, bool)
    h, w = labels.shape
    for box in _list(edits, 'fill_gaps'):
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box):
            raise ValueError('fill_gaps needs native pixel boxes [left, top, right, bottom]')
        left, top, right, bottom = box
        if not (0 <= left < right <= w and 0 <= top < bottom <= h):
            raise ValueError('gap box must lie inside the approved reference canvas')
        requested[top:bottom, left:right] = True
    gaps = subject & (labels == 0)
    fill = gaps & requested
    if fill.any():
        if not (labels > 0).any():
            raise ValueError('keep at least one paper seed before filling gaps')
        _, nearest = cv2.distanceTransformWithLabels(np.uint8(labels == 0), cv2.DIST_L2, 5,
                                                   labelType=cv2.DIST_LABEL_PIXEL)
        owners = np.r_[np.uint16(0), labels[labels > 0]]
        labels[fill] = owners[nearest[fill]]
    missing = subject & (labels == 0)
    root = Path(output_dir).resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError('use a fresh geometry repair directory')
    root.mkdir(parents=True, exist_ok=True)
    Image.fromarray(labels).save(root / 'visible-labels.png')
    Image.fromarray(np.uint8(missing) * 255).save(root / 'unassigned.png')
    rows = _region_rows(labels, rgb)
    report = dict(status='AWAITING_GEOMETRY_REVIEW', extraction=extraction_asset, edits=_asset(edits_path),
                  reference=_asset(reference), subject_mask=extraction['subject_mask'], canvas=[w, h],
                  labels=_asset(root / 'visible-labels.png'), regions=rows,
                  reference_overlay=reference_overlay(reference, labels, root / 'reference-overlay.png', rows),
                  unassigned=_asset(root / 'unassigned.png'), filled_gap_pixels=int(fill.sum()),
                  changed_pixels=int(np.count_nonzero(original != labels)), unassigned_subject_pixels=int(missing.sum()))
    if missing.any():
        report['issues'] = ['The independent subject mask still has unassigned pixels. Inspect unassigned.png.']
    _json(root / 'geometry-fix.json', report)
    return dict(report, report=str(root / 'geometry-fix.json'))
