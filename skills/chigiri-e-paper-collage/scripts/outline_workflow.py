"""Joint reserved-guide reference -> editable ownership -> physically overlapping cuts.

The frozen reserved annotation is the only automatic boundary signal. Texture
edges are not segments. Extraction never closes lines or discards tiny parts;
its output needs a reference-bound Agent review before production. A label is
visible ownership, while a full cut includes material hidden under higher cuts.
"""
from __future__ import annotations
from workflow_timing import timed

import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from guide_spec import guide_lines, validate_guide_spec, guide_spec_sha256


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def _asset(path):
    return {'path': str(Path(path).resolve()), 'sha256': _sha(path)}


def _bound(spec, base):
    path = Path(spec['path'])
    if not path.is_absolute():
        path = base / path
    if _sha(path) != spec.get('sha256'):
        raise ValueError(f'changed or unbound outline asset: {path}')
    return path


def _binary(path, shape=None):
    a = np.asarray(Image.open(path).convert('L'))
    if not np.isin(a, [0, 255]).all() or (shape is not None and a.shape != shape):
        raise ValueError('subject/hole masks must be binary and match reference dimensions')
    return a > 0


def cyan_lines(rgb, *, diagnostics=None):
    """Recognize the reserved, saturated cyan annotation, including AA pixels.

    No Sobel/Canny/texture edge fallback: cyan material itself requires an Agent
    correction, or a reference with a different reserved annotation color.
    """
    r, g, b = np.asarray(rgb, np.int16).transpose(2, 0, 1)
    strong = (r < 170) & (g > 130) & (b > 140) & (g-r > 65) & (b-r > 70) & (abs(g-b) < 100)
    # A one-pixel hairline mixed with its underlying paper may retain only
    # weak cyan. Recover observed cyan samples at most two pixels from an
    # anchor. This is bounded color hysteresis, not morphological closing:
    # a non-cyan gap stays open and isolated material colors stay excluded.
    weak = (g > 90) & (b > 95) & (g-r > 15) & (b-r > 15) & (abs(g-b) < 100)
    line = strong.copy()
    for _ in range(2):
        adjacent = cv2.dilate(np.uint8(line), np.ones((3, 3), np.uint8)) > 0
        line |= adjacent & weak
    if diagnostics is not None:
        diagnostics.update(method='bounded-cyan-color-hysteresis-v1', strong_pixels=int(strong.sum()),
                           recovered_observed_aa_pixels=int(np.count_nonzero(line & ~strong)),
                           max_anchor_distance_pixels=2, noncyan_pixels_added=0)
    return line


def _skeleton(mask):
    """Zhang-Suen thinning for diagnostics only; never changes ownership."""
    a = np.pad(np.uint8(mask), 1)
    for _ in range(max(mask.shape)):
        changed = False
        for step in (0, 1):
            p = [a[:-2, 1:-1], a[:-2, 2:], a[1:-1, 2:], a[2:, 2:],
                 a[2:, 1:-1], a[2:, :-2], a[1:-1, :-2], a[:-2, :-2]]
            count = sum(p)
            transitions = sum((p[i] == 0) & (p[(i+1) % 8] != 0) for i in range(8))
            if step == 0:
                clear = (p[0]*p[2]*p[4] == 0) & (p[2]*p[4]*p[6] == 0)
            else:
                clear = (p[0]*p[2]*p[6] == 0) & (p[0]*p[4]*p[6] == 0)
            remove = (a[1:-1, 1:-1] != 0) & (count >= 2) & (count <= 6) & (transitions == 1) & clear
            if remove.any():
                a[1:-1, 1:-1][remove] = 0
                changed = True
        if not changed:
            return a[1:-1, 1:-1] > 0
    raise ValueError('line skeleton failed to converge')


def _region_rows(labels, rgb=None):
    rows = []
    for key in np.unique(labels):
        if not key:
            continue
        area = labels == key
        yy, xx = np.where(area)
        distance = cv2.distanceTransform(np.uint8(area), cv2.DIST_L2, 5)
        y, x = np.unravel_index(distance.argmax(), distance.shape)
        row = dict(id=int(key), area_pixels=int(area.sum()),
                   bbox=[int(xx.min()), int(yy.min()), int(xx.max()+1), int(yy.max()+1)],
                   label_xy=[int(x), int(y)],
                   component_count=int(cv2.connectedComponents(np.uint8(area), connectivity=4)[0]-1))
        if rgb is not None:
            row['median_rgb'] = np.median(rgb[area], axis=0).tolist()
        rows.append(row)
    return rows


def _enclosed_background(labels):
    count, background = cv2.connectedComponents(np.uint8(labels == 0), connectivity=4)
    border = set(np.unique(np.r_[background[0], background[-1], background[:, 0], background[:, -1]]))
    return background, [key for key in range(1, count) if key not in border]


def _preview(labels, path, rows=None):
    rng = np.random.default_rng(241)
    rgb = np.full((*labels.shape, 3), 245, np.uint8)
    if rows is None:
        rows = _region_rows(labels)
    for row in rows:
        rgb[labels == row['id']] = rng.integers(45, 210, 3)
    image = Image.fromarray(rgb)
    draw = ImageDraw.Draw(image)
    for row in rows:
        draw.text(tuple(row['label_xy']), str(row['id']), fill='white', stroke_width=1, stroke_fill='black')
    image.save(path)


def reference_overlay(reference, labels, path, rows=None):
    """Draw ownership boundaries and IDs over the approved artwork."""
    with Image.open(reference) as original:
        rgb = np.array(original.convert('RGB').resize(labels.shape[::-1], Image.Resampling.LANCZOS))
    edges = np.zeros(labels.shape, bool)
    across = labels[:, 1:] != labels[:, :-1]
    edges[:, 1:] |= across
    edges[:, :-1] |= across
    down = labels[1:] != labels[:-1]
    edges[1:] |= down
    edges[:-1] |= down
    rgb[edges & (labels > 0)] = (255, 35, 175)
    image = Image.fromarray(rgb)
    draw = ImageDraw.Draw(image)
    if rows is None:
        rows = _region_rows(labels)
    for row in rows:
        draw.text(tuple(row['label_xy']), str(row['id']), fill='white', stroke_width=1, stroke_fill='black')
    image.save(path)
    return _asset(path)


@timed('geometry.extract')
def extract(reference_path, output_dir, subject_mask=None, holes=None, features=None, *, guide_spec=None,
            allow_frame_contacts=False):
    """Save unapproved native labels and diagnostics, returning the report.

    With an explicit subject, open-line leaks remain zero/unassigned. Without
    it, foreground comes from closed cells and half of their outer annotation;
    this cannot prove that missing pale silhouettes or true holes were found.
    Every annotation pixel is assigned to its nearest free-space owner (which
    can be background); annotation width never becomes a gutter. No closing,
    erosion, minimum-area deletion, or invented semantic split is performed.

    Frame contacts are opt-in and require an independent subject mask. A cell
    touching the canvas may become foreground only when all its observed
    non-guide pixels are inside that mask. A cell spanning foreground and
    background stays unassigned: the mask cannot close a missing guide line.
    """
    if allow_frame_contacts and subject_mask is None:
        raise ValueError('frame contacts require an independently reviewed subject mask')
    root = Path(output_dir).resolve()
    if guide_spec is not None and root.exists() and any(root.iterdir()):
        raise ValueError('use a new outline-extraction folder; retain raw extraction and prior failures')
    root.mkdir(parents=True, exist_ok=True)
    rgb = np.asarray(Image.open(reference_path).convert('RGB'))
    detection = {}
    spec = validate_guide_spec(guide_spec) if guide_spec is not None else None
    # No implicit migration: an omitted spec keeps the original v15 detector.
    line = guide_lines(rgb, spec, diagnostics=detection) if spec else cyan_lines(rgb, diagnostics=detection)
    hole_union = np.zeros(line.shape, bool)
    for path in holes or []:
        hole_union |= _binary(path, line.shape)
    explicit_subject = subject_mask is not None
    independent_target = (_binary(subject_mask, line.shape) & ~hole_union) if explicit_subject else None
    count, cells = cv2.connectedComponents(np.uint8(~line), connectivity=4)
    exterior = set(np.unique(np.r_[cells[0], cells[-1], cells[:, 0], cells[:, -1]]))
    mapping = np.zeros(count, np.uint16)
    enclosed = [key for key in range(1, count) if key not in exterior]
    frame_cells = []
    accepted_frame_cells = []
    if allow_frame_contacts:
        for key in sorted(exterior - {0}):
            cell = cells == key
            inside = int(np.count_nonzero(cell & independent_target))
            outside = int(np.count_nonzero(cell & ~independent_target))
            disposition = 'FOREGROUND' if inside and not outside else ('MIXED_UNASSIGNED' if inside else 'BACKGROUND')
            frame_cells.append(dict(cell_id=int(key), non_guide_foreground_pixels=inside,
                                    non_guide_background_pixels=outside, disposition=disposition))
            if disposition == 'FOREGROUND':
                accepted_frame_cells.append(key)
    candidate_cells = enclosed + accepted_frame_cells
    if len(candidate_cells) > 65535:
        raise ValueError('too many reserved-colour cells; annotation color likely occurs in material')
    for number, key in enumerate(candidate_cells, 1):
        mapping[key] = number
    labels = mapping[cells]
    if line.any() and (~line).any():
        # DIST_LABEL_PIXEL IDs enumerate the zero pixels in row-major order.
        # Thus every reserved-line pixel inherits one nearest free-space owner.
        _, nearest = cv2.distanceTransformWithLabels(np.uint8(line), cv2.DIST_L2, 5,
                                                   labelType=cv2.DIST_LABEL_PIXEL)
        seed_owner = np.r_[np.uint16(0), labels[~line]]
        labels[line] = seed_owner[nearest[line]]
    # Retain exactly what the detector produced, even when an independently
    # reviewed silhouette subsequently clips native-colour false cells.
    raw_candidate_subject_pixels = int(np.count_nonzero(labels))
    Image.fromarray(labels).save(root / 'raw-visible-labels.png')
    target = independent_target if explicit_subject else (labels > 0) & ~hole_union
    outside_subject_pixels = int(np.count_nonzero((labels > 0) & ~target)) if explicit_subject else None
    labels[~target] = 0
    skeleton = _skeleton(line)
    neighbors = cv2.filter2D(np.uint8(skeleton), cv2.CV_16U, np.ones((3, 3), np.uint8)) - skeleton
    endpoints = np.argwhere(skeleton & (neighbors == 1))
    distance = cv2.distanceTransform(np.uint8(line), cv2.DIST_L2, 5)
    widths = np.maximum(1, 2*distance[skeleton]-1)
    width_limit = max(2., max(line.shape)*.0013)
    if spec:
        width_limit = max(2., spec['width_px_at_reference_width']*rgb.shape[1]/spec['reference_width']+1.)
    issues = []
    if not line.any():
        issues.append('no reserved annotation detected')
    if not explicit_subject:
        issues.append('subject completeness is UNKNOWN without an independently reviewed subject mask; closed cells cannot prove completeness')
    elif outside_subject_pixels:
        issues.append('closed guide cells extend beyond the independent subject mask; inspect native-colour collisions or silhouette mismatch')
    if len(endpoints):
        issues.append('open line endpoints require local inspection; no automatic line closing applied')
    if len(widths) and np.percentile(widths, 90) > width_limit:
        issues.append('annotation is wider than the thin-line budget; inspect lost tiny parts before building')
    if (target & (labels == 0)).any():
        issues.append('subject has unassigned pixels, usually an open outline; editable labels require repair')
    mixed_frame_cells = [row for row in frame_cells if row['disposition'] == 'MIXED_UNASSIGNED']
    if mixed_frame_cells:
        issues.append('frame-contact cells span foreground and background; missing guide boundaries remain unassigned, not clipped into shape by the subject mask')
    if not candidate_cells:
        issues.append('no usable annotation cells; no automatic partition' if allow_frame_contacts else
                      'no closed annotation cells; no usable automatic partition')
    line_name = 'guide-lines' if spec else 'cyan-lines'
    for name, mask in [(line_name, line), ('subject-mask', target), ('unassigned', target & (labels == 0))]:
        Image.fromarray(np.uint8(mask)*255).save(root / (name+'.png'))
    Image.fromarray(labels).save(root / 'visible-labels.png')
    _preview(labels, root / 'numbered-regions.png')
    native_features = inspect_features(labels, features or [], scale=(1., 1.))
    background, enclosed_holes = _enclosed_background(labels)
    missing = int(np.count_nonzero(target & (labels == 0))) if explicit_subject else None
    report = dict(version=2 if spec else 1, status='NEEDS_AGENT_REVIEW',
                  method='reserved-guide-cells-nearest-ownership-v2' if spec else 'reserved-cyan-cells-nearest-ownership-v1',
                  reference=_asset(reference_path), canvas=[rgb.shape[1], rgb.shape[0]],
                  labels=_asset(root / 'visible-labels.png'), subject_mask=_asset(root / 'subject-mask.png'),
                  raw_labels=_asset(root / 'raw-visible-labels.png'),
                  explicit_subject=explicit_subject, line_pixels=int(line.sum()),
                  line_mask=_asset(root / (line_name+'.png')),
                  annotation_detection=detection,
                  line_width_p50=float(np.median(widths)) if len(widths) else None,
                  line_width_p90=float(np.percentile(widths, 90)) if len(widths) else None,
                  line_width_budget_px=width_limit, open_endpoints_xy=endpoints[:, ::-1].tolist(),
                  unassigned_subject_pixels=missing,
                  outside_independent_subject_pixels=outside_subject_pixels,
                  subject_completeness={'status': 'UNKNOWN' if not explicit_subject else
                                        ('NEEDS_REPAIR' if missing or outside_subject_pixels else 'MASK_COVERED'),
                                        'basis': 'independent_subject_mask' if explicit_subject else 'closed_cell_inference_only',
                                        'independent_subject_mask': _asset(subject_mask) if explicit_subject else None,
                                        'candidate_subject_pixels': int(np.count_nonzero(labels)),
                                        'raw_candidate_subject_pixels': raw_candidate_subject_pixels,
                                        'independent_subject_pixels': int(target.sum()) if explicit_subject else None,
                                        'assigned_fraction': (float(np.count_nonzero(labels)/target.sum())
                                                              if explicit_subject and target.any() else None),
                                        'interpretation': 'Mask coverage is not artistic approval; verify silhouette, true holes and critical parts.'},
                  enclosed_background=_region_rows(np.uint16(np.where(np.isin(background, enclosed_holes), background, 0))),
                  regions=_region_rows(labels, rgb), critical_features=native_features, issues=issues,
                  limitations=['Closed cells are candidate visible regions, not proof of paper identity.',
                               'Inspect true holes, thin connectors and small focal details against the reference.',
                               'No model/reference texture is exported into production material.'])
    if spec:
        report.update(guide_spec=spec, guide_spec_sha256=guide_spec_sha256(spec))
    if allow_frame_contacts:
        report['frame_contacts'] = dict(enabled=True, basis='independent_subject_mask_non_guide_pixels',
                                        accepted_cell_count=len(accepted_frame_cells),
                                        mixed_unassigned_cell_count=len(mixed_frame_cells), cells=frame_cells)
    _json(root / 'outline-extraction.json', report)
    return report


def inspect_features(labels, features, scale=(1., 1.)):
    """Located evidence of critical parts/holes/connections, never auto approval."""
    h, w = labels.shape
    rows = []
    for item in features:
        key, kind = item.get('id'), item.get('kind', 'part')
        ids = list(map(int, item.get('ids', [])))
        if not key or kind not in ('part', 'hole', 'connection') or len(item.get('bbox', [])) != 4:
            raise ValueError('each critical feature requires id, kind and native bbox')
        sx, sy = scale
        a, b, c, d = item['bbox']
        box = [math.floor(a*sx), math.floor(b*sy), math.ceil(c*sx), math.ceil(d*sy)]
        x0, y0, x1, y1 = box
        if not 0 <= x0 < x1 <= w or not 0 <= y0 < y1 <= h:
            raise ValueError(f'critical feature bbox is outside canvas: {key}')
        crop = labels[y0:y1, x0:x1]
        found, areas = np.unique(crop, return_counts=True)
        pixels = dict(zip(map(int, found), map(int, areas)))
        problems = []
        wanted = [0] if kind == 'hole' else ids
        if not wanted:
            problems.append('no expected part identities declared')
        min_area = max(1, round(item.get('min_visible_pixels', 1)*sx*sy))
        if any(pixels.get(owner, 0) < min_area for owner in wanted):
            problems.append('critical identity is absent or below its required visible area')
        points = []
        if kind in ('hole', 'connection') and not item.get('points'):
            problems.append('holes and connectors require located anchors, not only a broad bbox')
        for px, py in item.get('points', []):
            if not np.isfinite([px, py]).all() or not 0 <= px*sx < w or not 0 <= py*sy < h:
                raise ValueError('critical feature point is outside canvas')
            x, y = int(px*sx), int(py*sy)
            actual = int(labels[y, x])
            points.append({'xy': [x, y], 'owner': actual})
            if actual not in wanted:
                problems.append('critical anchor has the wrong visible owner')
        if kind == 'connection' and ids:
            mask = np.uint8(np.isin(crop, ids))
            n, component = cv2.connectedComponents(mask, connectivity=4)
            anchor_components = {int(component[y-y0, x-x0]) for p in points
                                 for x, y in [p['xy']] if x0 <= x < x1 and y0 <= y < y1}
            if n != 2 or (points and (0 in anchor_components or len(anchor_components) != 1)):
                problems.append('critical connection is broken or disconnected')
        if item.get('status') != 'PASS' or not item.get('evidence'):
            problems.append('reference detail still needs located Agent review')
        rows.append(dict(id=key, kind=kind, ids=ids, bbox=box, observed_pixels=pixels,
                         min_visible_pixels=min_area,
                         points=points, status='FAIL' if problems else 'PASS', issues=problems,
                         evidence=item.get('evidence')))
    return rows


def shared_seams(labels):
    seams = np.zeros(labels.shape, bool)
    pairs = set()
    for axis in (0, 1):
        a, b = (labels[:-1], labels[1:]) if axis == 0 else (labels[:, :-1], labels[:, 1:])
        edge = (a > 0) & (b > 0) & (a != b)
        pairs.update(tuple(sorted((int(x), int(y)))) for x, y in zip(a[edge], b[edge]))
        if axis == 0:
            seams[:-1] |= edge
            seams[1:] |= edge
        else:
            seams[:, :-1] |= edge
            seams[:, 1:] |= edge
    return seams, pairs


def overlapping_masks(labels, z_order, overlap_px):
    """Extend only lower paper under its higher visible neighbors.

    Geodesic expansion cannot cross background/holes or an undeclared third
    owner. No top cut moves; compositing the cuts in order exactly reproduces
    visible labels before the independently rendered paper tears.
    """
    ids = set(map(int, np.unique(labels))) - {0}
    if set(z_order) != ids or len(z_order) != len(ids) or overlap_px < 1:
        raise ValueError('z order must contain every positive label exactly once; overlap must be positive')
    _, pairs = shared_seams(labels)
    z = {key: index for index, key in enumerate(z_order)}
    radius = math.ceil(overlap_px)
    full = {}
    for key in z_order:
        visible = labels == key
        higher = {b if a == key else a for a, b in pairs if key in (a, b) and
                  z[b if a == key else a] > z[key]}
        allowed = visible | np.isin(labels, list(higher))
        expanded = visible.copy()
        for _ in range(radius):
            expanded = (cv2.dilate(np.uint8(expanded), np.ones((3, 3), np.uint8)) > 0) & allowed
        distance = cv2.distanceTransform(np.uint8(~visible), cv2.DIST_L2, 5)
        full[key] = expanded & (distance <= overlap_px + .01)
    composed = np.zeros_like(labels)
    for key in z_order:
        composed[full[key]] = key
    if not np.array_equal(composed, labels):
        raise ValueError('hidden-cut expansion changed visible ownership')
    return full


@timed('geometry.build')
def build(plan_path, output_dir, *, review_images=False):
    """Import a reviewed partition, remap labels once, export renderable cuts."""
    path = Path(plan_path).resolve()
    plan = json.loads(path.read_text())
    if plan.get('version') != 1 or plan.get('review', {}).get('status') != 'PASS' or not plan['review'].get('evidence'):
        raise ValueError('outline plan needs version 1 and a located passing Agent review')
    reference = _bound(plan['reference'], path.parent)
    with Image.open(reference) as image:
        native_size = image.size
    labels_path = _bound(plan['labels'], path.parent)
    labels = np.asarray(Image.open(labels_path))
    if labels.ndim != 2 or not np.issubdtype(labels.dtype, np.integer) or labels.min() < 0 or labels.max() > 65535:
        raise ValueError('visible labels must be a single-channel integer image in 0..65535')
    if labels.shape != (native_size[1], native_size[0]):
        raise ValueError('labels must use the original reference canvas')
    target = _binary(_bound(plan['subject_mask'], path.parent), labels.shape)
    if not target.any() or np.any((labels > 0) != target):
        raise ValueError('visible labels have an unassigned gap or escape the approved subject/hole boundary')
    regions = plan.get('regions', [])
    ids = {int(row['id']) for row in regions}
    native_ids = set(map(int, np.unique(labels))) - {0}
    if ids != native_ids or len(regions) != len(ids) or len({row.get('z') for row in regions}) != len(ids):
        raise ValueError('regions require unique identities and explicit unique z order for every label')
    if any(type(row.get('z')) is not int or not row.get('description') for row in regions):
        raise ValueError('every region needs integer z and description')
    canvas = plan.get('canvas', list(native_size))
    if len(canvas) != 2 or any(type(n) is not int or n < 1 for n in canvas):
        raise ValueError('production canvas must be two positive integers')
    scale = (canvas[0]/native_size[0], canvas[1]/native_size[1])
    if abs(scale[0]-scale[1]) > max(1/native_size[0], 1/native_size[1]):
        raise ValueError('production canvas must preserve the reference aspect ratio (apart from pixel rounding)')
    labels = np.asarray(Image.fromarray(np.uint16(labels)).resize(tuple(canvas), Image.Resampling.NEAREST))
    if (set(map(int, np.unique(labels))) - {0}) != ids:
        raise ValueError('production size loses a paper region; increase canvas or review the detail plan')
    feature_specs = plan.get('critical_features', [])
    if len({row.get('id') for row in feature_specs}) != len(feature_specs):
        raise ValueError('critical feature inventory requires unique identities')
    features = inspect_features(labels, feature_specs, scale)
    if not features or any(row['status'] != 'PASS' for row in features):
        raise ValueError('critical part/hole/connection inventory is missing or fails at production size')
    background, holes = _enclosed_background(labels)
    for hole in holes:
        yy, xx = np.where(background == hole)
        if not any(row['kind'] == 'hole' and row['bbox'][0] <= xx.min() and row['bbox'][1] <= yy.min()
                   and row['bbox'][2] > xx.max() and row['bbox'][3] > yy.max()
                   and any(background[p['xy'][1], p['xy'][0]] == hole for p in row['points']) for row in features):
            raise ValueError('enclosed background lacks reviewed true-hole inventory; it may be an unintended gap')
    target = labels > 0
    yy, xx = np.where(target)
    span = max(int(np.ptp(xx))+1, int(np.ptp(yy))+1)
    cfg = plan.get('edge', {})
    strength = float(cfg.get('max_tear_strength', 1.))
    ratio = float(cfg.get('max_retreat_ratio', .0045))
    fringe = float(cfg.get('antialias_px', 3.))
    if not 0 <= strength <= 2 or ratio < .0045 or fringe < 1:
        raise ValueError('overlap budget must cover v6 retreat, tear strength and at least one AA pixel')
    retreat = span*ratio*strength
    overlap = math.ceil(2*(retreat+fringe))
    ordered = sorted(regions, key=lambda row: row['z'])
    z_order = [int(row['id']) for row in ordered]
    full = overlapping_masks(labels, z_order, overlap)
    root = Path(output_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / 'masks').mkdir(exist_ok=True)
    Image.fromarray(np.uint16(labels)).save(root / 'visible-labels.png')
    Image.fromarray(np.uint8(target)*255).save(root / 'subject-mask.png')
    pieces = []
    for row in ordered:
        key = int(row['id'])
        record = dict(row, id=str(key))
        for name, mask in [('visible', labels == key), ('full', full[key])]:
            dest = root / 'masks' / f'{key}-{name}.png'
            Image.fromarray(np.uint8(mask)*255).save(dest)
            record[name+'_mask'] = str(dest)
            record[name+'_mask_sha256'] = _sha(dest)
        record['hidden_overlap_pixels'] = int(np.count_nonzero(full[key] & (labels != key)))
        pieces.append(record)
    result = dict(version=1, workflow='joint-outline-reference', reference=_asset(reference),
                  outline_plan=_asset(path), canvas=canvas, reference_canvas=list(native_size),
                  reference_to_canvas_scale=list(scale), spatial_scale=span/1000.,
                  subject_mask=str(root / 'subject-mask.png'), subject_mask_sha256=_sha(root / 'subject-mask.png'),
                  labels=_asset(root / 'visible-labels.png'), refine_seams=False, pieces=pieces,
                  overlap_budget={'subject_span_px': span, 'max_retreat_px': retreat,
                                  'antialias_px': fringe, 'overlap_px': overlap,
                                  'formula': 'ceil(2 * (max_retreat + antialias)); lower cuts only'},
                  critical_features=features, review=plan['review'],
                  status='GEOMETRY_READY', rendered_coverage_status='NOT_RENDERED')
    _json(root / 'piece-plan.json', result)
    rows = _region_rows(labels)
    _preview(labels, root / 'numbered-regions.png', rows)
    if review_images:
        stacked = np.full((*labels.shape, 3), 245, np.uint8)
        rng = np.random.default_rng(241)
        colours = {row['id']: rng.integers(45, 210, 3) for row in rows}
        for key in z_order:
            stacked[full[key]] = colours[key]
        stack_path = root / 'stacked-masks.png'
        Image.fromarray(stacked).save(stack_path)
        result['review_images'] = dict(
            reference_overlay=reference_overlay(reference, labels, root / 'reference-overlay.png', rows),
            numbered_regions=_asset(root / 'numbered-regions.png'), stacked_masks=_asset(stack_path))
    return result


@timed('assembly.paper_reports')
def paper_reports(labels, paper_masks, paper_boxes, z_order, features, max_retreat_px):
    """Audit exported local alphas in working coordinates before placement."""
    survival = {}
    rendered = rendered_feature_report(labels, paper_masks, z_order, features,
                                       paper_boxes=paper_boxes, survival=survival)
    coverage = coverage_report(labels, paper_masks, max_retreat_px,
                               antialias_px=3., paper_boxes=paper_boxes)
    return survival, rendered, coverage


def rendered_feature_report(labels, paper_masks, z_order, features, *, paper_boxes=None, survival=None):
    """Check reviewed structure on actual visible paper, excluding ink/shadows.

    Inputs use production coordinates (the ``build`` feature records). A paper's
    contribution is its alpha times the transmission of all papers above it.
    Only declared anchors must connect: unrelated torn-edge islands are allowed.
    The 128/255 solid threshold accepts ordinary antialiasing without letting a
    translucent or absent bridge certify a structural connection.
    """
    labels = np.asarray(labels)
    ids = set(map(int, np.unique(labels))) - {0}
    masks = {int(key): np.asarray(value) for key, value in paper_masks.items()}
    order = list(map(int, z_order))
    if set(order) != ids or len(order) != len(ids) or set(masks) != ids:
        raise ValueError('rendered features require every paper and its unique back-to-front order')
    boxes = ({int(k):v for k,v in paper_boxes.items()} if paper_boxes is not None else
             {k:(0,0,labels.shape[1],labels.shape[0]) for k in order})
    if set(boxes) != ids:
        raise ValueError('rendered features require a box for every paper')
    for k, mask in masks.items():
        x,y,x2,y2 = boxes[k]
        if (not (0 <= x < x2 <= labels.shape[1] and 0 <= y < y2 <= labels.shape[0])
                or mask.shape != (y2-y,x2-x) or not np.isfinite(mask).all()
                or mask.min() < 0 or mask.max() > 255):
            raise ValueError('rendered features require matching in-canvas paper alpha in 0..255')
    # Keep each owner's contribution only where a reviewed feature needs it.
    # Transmission and void components remain global: local crops cannot prove
    # whether an intentional hole has accidentally opened to the exterior.
    h, w = labels.shape
    features = list(features)
    bounds = {}
    for feature in features:
        box = feature.get('bbox', [])
        if (not feature.get('id') or feature.get('kind', 'part') not in ('part', 'connection', 'hole')
                or len(box) != 4):
            raise ValueError('rendered feature requires id, kind and production bbox')
        a, b, c, d = box
        if any(type(v) is not int for v in box) or not 0 <= a < c <= w or not 0 <= b < d <= h:
            raise ValueError('rendered feature bbox is outside production canvas')
        for owner in map(int, feature.get('ids', [])):
            if owner not in ids:
                raise ValueError('rendered feature names an unknown paper')
            old = bounds.get(owner, box)
            bounds[owner] = [min(a, old[0]), min(b, old[1]), max(c, old[2]), max(d, old[3])]
    transmission = np.ones(labels.shape, np.float64)
    contributions = {}
    # Preserve the different original precisions and thresholds for the
    # survival and feature tests, updating only the current paper rectangle.
    live = np.ones(labels.shape, np.float32) if survival is not None else None
    for key in reversed(order):
        x, y, x2, y2 = boxes[key]
        mask = masks[key]
        if live is not None:
            alpha = mask.astype(np.float32) / 255.
            above = live[y:y2,x:x2]
            survival[str(key)] = int(np.count_nonzero(alpha * above >= .5))
            above *= 1-alpha
        if key in bounds:
            a,b,c,d = bounds[key]
            a,b,c,d = max(a,x), max(b,y), min(c,x2), min(d,y2)
            if a < c and b < d:
                local = mask[b-y:d-y,a-x:c-x] / 255.
                contributions[key] = ((a,b,c,d), local * transmission[b:d,a:c] * 255.)
        for top in range(y, y2, 64):
            end = min(top+64, y2)
            transmission[top:end,x:x2] *= 1-mask[top-y:end-y]/255.
    solid = (1-transmission)*255 >= 128
    _, planned_void = cv2.connectedComponents(np.uint8(labels == 0), connectivity=4)
    _, rendered_void = cv2.connectedComponents(np.uint8(~solid), connectivity=4)
    def border_ids(components):
        return set(map(int, np.unique(np.r_[components[0], components[-1],
                                           components[:, 0], components[:, -1]]))) - {0}
    planned_exterior = border_ids(planned_void)
    rendered_exterior = border_ids(rendered_void)
    def local_contribution(owner, box):
        a, b, c, d = box
        if owner in contributions:
            (x,y,x2,y2), pixels = contributions[owner]
            if x <= a and y <= b and c <= x2 and d <= y2:
                return pixels[b-y:d-y,a-x:c-x]
            left,top,right,bottom = max(a,x),max(b,y),min(c,x2),min(d,y2)
            if left < right and top < bottom:
                result = np.zeros((d-b,c-a), np.float64)
                result[top-b:bottom-b,left-a:right-a] = pixels[top-y:bottom-y,left-x:right-x]
                return result
        return np.zeros((d-b,c-a), np.float64)

    rows = []
    for feature in features:
        key, kind = feature.get('id'), feature.get('kind', 'part')
        wanted = list(map(int, feature.get('ids', [])))
        box = feature.get('bbox', [])
        if not key or kind not in ('part', 'connection', 'hole') or len(box) != 4:
            raise ValueError('rendered feature requires id, kind and production bbox')
        a, b, c, d = box
        if any(type(v) is not int for v in box) or not 0 <= a < c <= w or not 0 <= b < d <= h:
            raise ValueError('rendered feature bbox is outside production canvas')
        if any(owner not in ids for owner in wanted):
            raise ValueError('rendered feature names an unknown paper')
        problems = []
        minimum = int(feature.get('min_visible_pixels', 1))
        if minimum < 1:
            raise ValueError('rendered feature minimum visible area must be positive')
        counts = {owner: int(np.count_nonzero(local_contribution(owner, box) >= 128))
                  for owner in wanted}
        if kind != 'hole' and (not wanted or any(count < minimum for count in counts.values())):
            problems.append('critical paper has insufficient actual visible contribution')
        if kind == 'hole':
            effective = ~solid[b:d, a:c]
            if np.count_nonzero(effective & (labels[b:d, a:c] == 0)) < minimum:
                problems.append('reviewed hole has insufficient actual open area')
        else:
            effective = sum((local_contribution(owner, box) for owner in wanted),
                            np.zeros((d-b, c-a), np.float64)) >= 128
        points = []
        if kind in ('connection', 'hole') and not feature.get('points'):
            problems.append('critical connection or hole has no reviewed anchors')
        for point in feature.get('points', []):
            xy = point.get('xy') if isinstance(point, dict) else point
            if not isinstance(xy, (list, tuple)) or len(xy) != 2:
                raise ValueError('rendered feature anchor requires production xy')
            x, y = xy
            if any(type(v) is not int for v in xy) or not a <= x < c or not b <= y < d:
                raise ValueError('rendered feature anchor is outside its reviewed bbox')
            present = bool(effective[y-b, x-a])
            points.append(dict(xy=[x, y], present=present))
            if not present:
                problems.append('critical anchor lost actual paper or hole coverage')
            if kind == 'hole':
                before, after = int(planned_void[y, x]), int(rendered_void[y, x])
                if before == 0:
                    problems.append('reviewed hole anchor was not planned background')
                elif after and ((before in planned_exterior) != (after in rendered_exterior)):
                    problems.append('reviewed hole changed its connection to exterior background')
                points[-1].update(planned_void_component=before, rendered_void_component=after)
        if kind == 'connection' and points:
            _, components = cv2.connectedComponents(np.uint8(effective), connectivity=4)
            connected = {int(components[p['xy'][1]-b, p['xy'][0]-a]) for p in points}
            if 0 in connected or len(connected) != 1:
                problems.append('critical anchors disconnected after actual paper rendering')
        if kind == 'hole':
            for i, point in enumerate(points):
                for other in points[:i]:
                    if ((point['planned_void_component'] == other['planned_void_component']) !=
                            (point['rendered_void_component'] == other['rendered_void_component'])):
                        problems.append('reviewed hole anchor connectivity changed')
        rows.append(dict(id=key, kind=kind, status='FAIL' if problems else 'PASS',
                         actual_visible_pixels=counts, min_visible_pixels=minimum,
                         points=points, issues=sorted(set(problems))))
    return dict(status='PASS' if rows and all(row['status'] == 'PASS' for row in rows) else 'FAIL',
                solid_alpha_threshold=128, features=rows,
                interpretation='Actual z-composited paper contribution; no ink, texture or shadow pixels.')


def coverage_report(labels, paper_masks, max_retreat_px, antialias_px=1., alpha_threshold=254, *, paper_boxes=None):
    """Audit actual composited paper alpha, separately reporting joins and rim.

    The only exemptions are exterior-connected tears and antialiasing inside
    the physical outer rim budget. Enclosed open gaps fail even near that rim.
    Shared-seam deficits are separately located; no aggregate area tolerance
    can bless a one-pixel hole.
    """
    target = labels > 0
    if not paper_masks or (paper_boxes is not None and set(paper_boxes)!=set(paper_masks)):
        raise ValueError('coverage requires rendered paper alpha for every cut')
    if set(map(int, paper_masks)) != (set(map(int, np.unique(labels))) - {0}):
        raise ValueError('rendered paper alpha is missing a planned cut')
    transmittance = np.ones(labels.shape, np.float64)
    for key,mask in paper_masks.items():
        a = np.asarray(mask)
        if paper_boxes is None:
            area=transmittance
        else:
            x,y,x2,y2=paper_boxes[key]
            if not (0<=x<x2<=labels.shape[1] and 0<=y<y2<=labels.shape[0]):
                raise ValueError('paper alpha box lies outside the canvas')
            area=transmittance[y:y2,x:x2]
        if a.shape!=area.shape or not np.isfinite(a).all() or a.min()<0 or a.max()>255:
            raise ValueError('paper alpha values must be finite 0..255')
        area *= 1-a/255.
    alpha = (1-transmittance)*255
    missing = target & (alpha < alpha_threshold)
    outside = ~target
    _, void = cv2.connectedComponents(np.uint8(missing | outside), connectivity=4)
    exterior_ids = np.unique(void[outside])
    exterior_connected = np.isin(void, exterior_ids[exterior_ids != 0])
    # Padding makes distances correct even when the subject touches canvas edges.
    distance = cv2.distanceTransform(np.pad(np.uint8(target), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    allowance = max_retreat_px + antialias_px
    # LANCZOS antialiasing can leave isolated, almost-opaque fringe pixels
    # (e.g. alpha 252) behind an opaque pixel. They are not topology holes;
    # allow them only inside the exterior rim, never in an interior join.
    # Truly open enclosed holes (alpha < 127) still fail even next to the rim.
    allowed = missing & (exterior_connected | (alpha >= 127)) & (distance <= allowance)
    bad = missing & ~allowed
    seams, pairs = shared_seams(labels)
    near_seam = cv2.dilate(np.uint8(seams), np.ones((3, 3), np.uint8)) > 0
    seam_bad = bad & near_seam
    _, components, stats, _ = cv2.connectedComponentsWithStats(np.uint8(bad), connectivity=4)
    gaps=[]
    for i,(x,y,w,h,pixels) in enumerate(stats[1:].tolist(),1):
        local=components[y:y+h,x:x+w]==i
        nearby=labels[max(0,y-1):y+h+1,max(0,x-1):x+w+1]
        gaps.append(dict(pixels=pixels,bbox=[x,y,x+w,y+h],
                         minimum_alpha=float(alpha[y:y+h,x:x+w][local].min()),
                         nearby_piece_ids=[int(k) for k in np.unique(nearby) if k]))
    leaks = int(np.count_nonzero(outside & (alpha > 1)))
    return dict(status='PASS' if not bad.any() and not leaks else 'FAIL',
                interior_gap_pixels=int(bad.sum()), shared_seam_gap_pixels=int(seam_bad.sum()),
                exterior_retreat_pixels=int(allowed.sum()),
                shared_seam_exterior_retreat_pixels=int(np.count_nonzero(allowed & near_seam)),
                paper_outside_subject_pixels=leaks, gaps=gaps, shared_adjacencies=[list(p) for p in sorted(pairs)],
                alpha_threshold=alpha_threshold, exterior_retreat_budget_px=allowance,
                interpretation='Paper alpha coverage only; pulp/edge appearance still requires final-size visual review.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('extract', help='Extract frozen reserved-colour cells (legacy cyan if omitted); save editable diagnostics')
    p.add_argument('--reference', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--subject-mask')
    p.add_argument('--allow-frame-contacts', action='store_true',
                   help='Keep mask-confirmed foreground cells at canvas edges; requires --subject-mask')
    p.add_argument('--guide-spec', help='Frozen versioned guide_spec JSON; never auto-select colour after generation')
    p.add_argument('--hole', action='append', default=[])
    p.add_argument('--features', help='JSON list of located critical part/hole/connection checks')
    p = sub.add_parser('build', help='Import a reviewed native label plan and allocate hidden overlap at production size')
    p.add_argument('--plan', required=True)
    p.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    if args.command == 'extract':
        result = extract(args.reference, args.output, args.subject_mask, args.hole,
                         json.loads(Path(args.features).read_text()) if args.features else None,
                         guide_spec=json.loads(Path(args.guide_spec).read_text()) if args.guide_spec else None,
                         allow_frame_contacts=args.allow_frame_contacts)
        print(json.dumps({'status': result['status'], 'regions': len(result['regions']), 'issues': result['issues']}))
    else:
        result = build(args.plan, args.output)
        print(json.dumps({'status': result['status'], 'pieces': len(result['pieces']), 'overlap': result['overlap_budget']}))


if __name__ == '__main__':
    main()
