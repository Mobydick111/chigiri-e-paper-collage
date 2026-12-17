"""Reviewed, exact-coverage paper splits with real underlap rebuilding.

This does not segment an image or make aesthetic decisions. The Agent supplies
native-resolution child labels, an artistic reason, and a fresh located review.
Only material selections whose *visible and full cuts* are exactly unchanged
are eligible for reuse; their original assets/contracts are still revalidated.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile

import cv2
import numpy as np
from PIL import Image

from outline_workflow import build


def _read(path):
    return json.loads(Path(path).read_text())


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def _asset(path):
    path = Path(path).resolve()
    return {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def _checked(spec, base):
    path = Path(spec['path'])
    path = path if path.is_absolute() else base / path
    if _asset(path)['sha256'] != spec.get('sha256'):
        raise ValueError(f'geometry revision asset changed or unbound: {path}')
    return path.resolve()


def _labels(path):
    with Image.open(path) as image:
        labels = np.asarray(image).copy()
    if (labels.ndim != 2 or not np.issubdtype(labels.dtype, np.integer)
            or labels.min() < 0 or labels.max() > 65535):
        raise ValueError('revision labels must be a native single-channel integer image in 0..65535')
    return labels


def _required_sources(*rows, explicit_role=None):
    from source_bindings import required_sources
    return required_sources(*rows, explicit_role=explicit_role)


def _mask(row, name, base):
    path = _checked({'path': row[name + '_mask'], 'sha256': row[name + '_mask_sha256']}, base)
    with Image.open(path) as image:
        mask = np.asarray(image.convert('L'))
    if not np.isin(mask, [0, 255]).all():
        raise ValueError('reviewed cut masks must remain binary')
    return mask > 0


def _geometry_digest(plan, base):
    """Verify every mask, then bind the geometry without a circular JSON hash."""
    _checked(plan['reference'], base)
    _checked(plan['outline_plan'], base)
    _checked(plan['labels'], base)
    subject = _checked({'path': plan['subject_mask'], 'sha256': plan['subject_mask_sha256']}, base)
    rows = []
    for row in sorted(plan['pieces'], key=lambda item: item['z']):
        masks = {}
        for kind in ('visible', 'full'):
            mask = _mask(row, kind, base)
            if mask.shape != (plan['canvas'][1], plan['canvas'][0]):
                raise ValueError('revised cut mask does not match its production canvas')
            masks[kind] = hashlib.sha256(np.uint8(mask).tobytes()).hexdigest()
        rows.append({'id': str(row['id']), 'z': row['z'], **masks})
    payload = {'reference_sha256': plan['reference']['sha256'], 'canvas': plan['canvas'],
               'outline_plan_sha256': plan['outline_plan']['sha256'],
               'labels_sha256': plan['labels']['sha256'], 'subject_sha256': _asset(subject)['sha256'],
               'overlap_budget': plan['overlap_budget'], 'spatial_scale': plan['spatial_scale'],
               'reference_to_canvas_scale': plan['reference_to_canvas_scale'],
               'critical_features': plan['critical_features'], 'pieces': rows}
    # JSON object keys become strings on disk. In particular observed_pixels
    # uses integer piece IDs in a fresh build: numeric 2,10 ordering must not
    # differ from the persisted "10","2" ordering when verifying retention.
    persisted = json.loads(json.dumps(payload))
    return hashlib.sha256(json.dumps(persisted, sort_keys=True).encode()).hexdigest()


def _feature_revision(parent, revision, before, after, splits):
    original = parent.get('critical_features', [])
    changed = any(set(map(str, row.get('ids', []))) & set(splits) for row in original)
    if changed and 'critical_features' not in revision:
        raise ValueError('split touches a critical feature; supply freshly reviewed critical_features')
    features = copy.deepcopy(revision.get('critical_features', original))
    mapped = {row.get('id'): row for row in features}
    if len(mapped) != len(features):
        raise ValueError('revised critical features require unique IDs')
    for old in original:
        new = mapped.get(old['id'])
        if not new or any(new.get(key) != old.get(key) for key in ('kind', 'bbox', 'points')):
            raise ValueError('revision must preserve critical feature identity, kind, bounds and anchors')
        x0, y0, x1, y1 = old['bbox']
        expected = set()
        for key in map(str, old.get('ids', [])):
            children = splits[key] if key in splits else [int(key)]
            expected.update(key for key in children if np.any(after[y0:y1, x0:x1] == key))
        if set(map(int, new.get('ids', []))) != expected:
            raise ValueError('critical feature must name exactly its surviving parent/child identities')
        old_union = np.isin(before[y0:y1, x0:x1], list(map(int, old.get('ids', []))))
        new_union = np.isin(after[y0:y1, x0:x1], list(expected))
        if not np.array_equal(old_union, new_union):
            raise ValueError('split changed a critical feature or connection')
    return features


def revise(parent_outline_plan_path, revision_path, output_dir, prior_piece_plan_path=None):
    """Apply reviewed native child labels; return paths and exact reuse eligibility.

    Revision schema v1 requires ``parent_outline_plan`` and ``labels`` assets,
    ``splits`` with parent_piece_id/split_reason/children (id, description), and
    a fresh PASS ``review`` with located evidence. Children are ordered back to
    front *within* their parent's old layer slot. Critical-feature definitions
    must be resubmitted if their expected piece identities change.

    Optional prior_piece_plan_path is an allocated parent plan. Its complete
    geometry must match an official rebuild; unchanged selections are hints for
    load_retained_candidates, never newly manufactured approvals.
    """
    parent_path, revision_path = Path(parent_outline_plan_path).resolve(), Path(revision_path).resolve()
    parent, revision = _read(parent_path), _read(revision_path)
    root = Path(output_dir).resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError('use a fresh geometry revision folder; preserve previous outputs')
    if revision.get('version') != 1:
        raise ValueError('geometry revision requires version 1')
    if _checked(revision['parent_outline_plan'], revision_path.parent) != parent_path:
        raise ValueError('geometry revision belongs to a different parent outline plan')
    review = revision.get('review', {})
    if review.get('status') != 'PASS' or not str(review.get('evidence', '')).strip():
        raise ValueError('geometry split requires a fresh located passing Agent review')
    before = _labels(_checked(parent['labels'], parent_path.parent))
    revised_labels_path = _checked(revision['labels'], revision_path.parent)
    after = _labels(revised_labels_path)
    if before.shape != after.shape or not np.array_equal(before > 0, after > 0):
        raise ValueError('split must preserve the exact subject silhouette and true holes')
    original_rows = {str(row['id']): row for row in parent['regions']}
    specs, child_rows, child_ids = {}, {}, set()
    allowed = {'id', 'description', 'material_family', 'visual_region', 'grading_group',
               'preferred_source_crop_ids'}
    for split in revision.get('splits', []):
        key = str(split.get('parent_piece_id'))
        if key not in original_rows or key in specs or not str(split.get('split_reason', '')).strip():
            raise ValueError('each split needs a unique existing parent and an artistic split_reason')
        children = split.get('children', [])
        if len(children) < 2:
            raise ValueError('a split requires at least two children')
        ids = []
        for child in children:
            raw_id = child.get('id')
            if (isinstance(raw_id, bool) or not str(raw_id).isdigit()
                    or not 0 < int(raw_id) <= 65535):
                raise ValueError('child IDs must be fresh positive integers in 1..65535')
            number = int(raw_id)
            if str(number) in original_rows or number in child_ids:
                raise ValueError('child IDs must be fresh; never inherit parent material approvals')
            if set(child) - allowed or not str(child.get('description', '')).strip():
                raise ValueError('child needs a description and cannot supply transforms, masks or approvals')
            area = after == number
            if not area.any() or cv2.connectedComponents(np.uint8(area), connectivity=4)[0] != 2:
                raise ValueError('each split child must be a nonempty connected physical paper')
            old = original_rows[key]
            row = {field: copy.deepcopy(old[field]) for field in
                   ('material_family', 'visual_region', 'preferred_source_crop_ids', 'material_region_id') if field in old}
            if old.get('source_crop_id') and 'preferred_source_crop_ids' not in row:
                row['preferred_source_crop_ids'] = [old['source_crop_id']]
            row.update(copy.deepcopy(child), id=number, parent_piece_id=key,
                       reference_region_id=str(old.get('reference_region_id', key)),
                       art_group_id=str(old.get('art_group_id', old.get('reference_region_id', key))),
                       split_reason=split['split_reason'])
            # Every assigned source is inherited, even without a required flag.
            if old.get('source_crop_id'):
                row.update(source_constraint='required', source_crop_id=old['source_crop_id'])
            required = _required_sources(old)
            if required is not None:
                row['required_source_crop_ids'] = required
            child_rows[number] = row
            child_ids.add(number)
            ids.append(number)
        if not np.array_equal(np.isin(after, ids), before == int(key)):
            raise ValueError('children must exactly cover their parent; no missing pixels or foreign ownership')
        specs[key] = ids
    if not specs:
        raise ValueError('geometry revision requires at least one reviewed split')
    for key in set(original_rows) - set(specs):
        if not np.array_equal(before == int(key), after == int(key)):
            raise ValueError('a split cannot change the visible ownership of an unsplit paper')
    expected = (set(map(int, original_rows)) - set(map(int, specs))) | child_ids
    if set(map(int, np.unique(after))) - {0} != expected:
        raise ValueError('revised labels contain undeclared or missing paper identities')
    features = _feature_revision(parent, revision, before, after, specs)
    rows = []
    for old in sorted(parent['regions'], key=lambda row: row['z']):
        key = str(old['id'])
        for row in ([child_rows[k] for k in specs[key]] if key in specs else [copy.deepcopy(old)]):
            # Outline metadata is not a channel for carrying material approvals.
            # Verified unchanged selections are restored from the bound prior
            # allocated plan below, after their full cuts have been compared.
            for field in ('frozen_material', 'material_candidate_review', 'visual_review',
                          'source_from_canvas_affine', 'source_from_local_affine'):
                row.pop(field, None)
            row['z'] = len(rows)
            rows.append(row)
    fresh = {name: copy.deepcopy(parent[name]) for name in
             ('version', 'canvas', 'edge', 'guide_spec') if name in parent}
    for name in ('reference', 'subject_mask'):
        fresh[name] = _asset(_checked(parent[name], parent_path.parent))
    fresh.update(labels=_asset(revised_labels_path), regions=rows, critical_features=features,
                 review=copy.deepcopy(review))
    # Rebuilding the parent also validates its original feature/underlap contract.
    with tempfile.TemporaryDirectory(prefix='collage-parent-geometry-') as temporary:
        old_build = build(parent_path, temporary)
        old_pieces = {str(row['id']): row for row in old_build['pieces']}
        prior = None
        if prior_piece_plan_path is not None:
            prior_path = Path(prior_piece_plan_path).resolve()
            prior = _read(prior_path)
            if (_checked(prior['outline_plan'], prior_path.parent) != parent_path
                    or prior['reference']['sha256'] != old_build['reference']['sha256']
                    or prior['canvas'] != old_build['canvas']):
                raise ValueError('prior material plan does not use the parent reference and geometry')
            prior_rows = {str(row['id']): row for row in prior['pieces']}
            if set(prior_rows) != set(old_pieces):
                raise ValueError('prior material plan paper inventory changed')
            for key, old in old_pieces.items():
                for kind in ('visible', 'full'):
                    if not np.array_equal(_mask(old, kind, Path(temporary)),
                                          _mask(prior_rows[key], kind, prior_path.parent)):
                        raise ValueError('prior material plan cuts differ from official parent geometry')
        # Old frozen roles are not new authority; actual assigned sheets and
        # current explicit limits both survive every split.
        for row in fresh['regions']:
            parent_key = row['parent_piece_id'] if int(row['id']) in child_ids else str(row['id'])
            old = original_rows[parent_key]
            prior_row = prior_rows[parent_key] if prior is not None else {}
            explicit_role = (prior_row.get('frozen_material', {}).get('role', {})
                             if prior is not None and prior.get('rules_version', 15) >= 16 else None)
            required = _required_sources(old, prior_row, explicit_role=explicit_role)
            if required is not None:
                row['required_source_crop_ids'] = required
        root.mkdir(parents=True, exist_ok=True)
        _write(root / 'revised-outline-plan.json', fresh)
        result = build(root / 'revised-outline-plan.json', root / 'build')
        retained, full_changed, visible_unchanged = [], [], []
        for row in result['pieces']:
            key = str(row['id'])
            if key not in old_pieces:
                continue
            same_visible = np.array_equal(_mask(row, 'visible', root / 'build'),
                                          _mask(old_pieces[key], 'visible', Path(temporary)))
            same_full = np.array_equal(_mask(row, 'full', root / 'build'),
                                       _mask(old_pieces[key], 'full', Path(temporary)))
            if same_visible:
                visible_unchanged.append(key)
            if not same_full:
                full_changed.append(key)
            if same_visible and same_full:
                retained.append(key)
            if prior is not None:
                old_row = prior_rows[key]
                for field in ('material_family', 'grading_group', 'sampling_algorithm'):
                    if field in old_row:
                        row[field] = copy.deepcopy(old_row[field])
                if key in retained:
                    for field in ('source_crop_id', 'source_from_canvas_affine', 'frozen_material',
                                  'edge_seed', 'paper_seed'):
                        if field in old_row:
                            row[field] = copy.deepcopy(old_row[field])
                elif old_row.get('source_crop_id'):
                    row.update(source_crop_id=old_row['source_crop_id'],source_constraint='required')
        # Unchanged masks are eligibility, not a fresh visual approval.
        manifest = {'version': 1, 'status': 'REBUILT_REQUIRES_MATERIAL_VALIDATION',
                    'parent_outline_plan': _asset(parent_path), 'revision': _asset(revision_path),
                    'revised_outline_plan': _asset(root / 'revised-outline-plan.json'),
                    'retained_piece_ids': sorted(retained, key=int),
                    'invalidated_piece_ids': sorted(set(old_pieces) - set(retained), key=int),
                    'new_piece_ids': list(map(str, sorted(child_ids))),
                    'unchanged_visible_piece_ids': sorted(visible_unchanged, key=int),
                    'changed_full_cut_neighbor_ids': sorted(full_changed, key=int),
                    'splits': copy.deepcopy(revision['splits']),
                    'geometry_sha256': _geometry_digest(result, root / 'build'),
                    'material_approval_policy': 'No child or changed full cut inherits approval; exact locks must revalidate original assets and contracts.'}
        if prior is not None:
            manifest['parent_piece_plan'] = _asset(prior_path)
        _write(root / 'geometry-revision.json', manifest)
        result['geometry_revision'] = _asset(root / 'geometry-revision.json')
        _write(root / 'build' / 'piece-plan.json', result)
    return {'status': result['status'], 'piece_plan': str(root / 'build' / 'piece-plan.json'),
            'outline_plan': str(root / 'revised-outline-plan.json'),
            'manifest': str(root / 'geometry-revision.json'),
            **{key: manifest[key] for key in ('retained_piece_ids', 'invalidated_piece_ids', 'new_piece_ids')}}


def load_retained_candidates(plan, reference, source_records, visible, full, boxes, requested_ids=None):
    """Read only exact unchanged selections, validating original frozen evidence.

    ``source_records`` is keyed by piece ID (not crop ID), just like
    material_candidates.validate_material_plan. ``reference`` is the actual
    production-size RGB image. All geometric and source/profile bindings are
    checked again; this helper never copies or fabricates a visual review.
    """
    from material_candidates import validate_material_plan
    if 'geometry_revision' not in plan:
        raise ValueError('retained geometry selections require a bound geometry_revision manifest')
    manifest_path = _checked(plan['geometry_revision'], Path.cwd())
    manifest = _read(manifest_path)
    if manifest.get('version') != 1 or _geometry_digest(plan, manifest_path.parent) != manifest.get('geometry_sha256'):
        raise ValueError('revised geometry no longer matches its exact retained-cut manifest')
    allowed = set(map(str, manifest['retained_piece_ids']))
    wanted = allowed if requested_ids is None else set(map(str, requested_ids))
    if wanted - allowed:
        raise ValueError('new children or changed full cuts cannot retain parent material approvals')
    if not wanted:
        return {}
    if 'parent_piece_plan' not in manifest:
        raise ValueError('no prior allocated plan was bound for material retention')
    prior_path = _checked(manifest['parent_piece_plan'], manifest_path.parent)
    prior = _read(prior_path)
    _checked(manifest['parent_outline_plan'], manifest_path.parent)
    _checked(manifest['revised_outline_plan'], manifest_path.parent)
    _checked(manifest['revision'], manifest_path.parent)
    original_rows = {str(row['id']): row for row in prior['pieces']}
    rows = {str(row['id']): row for row in plan['pieces']}
    for key in wanted:
        for field in ('source_crop_id', 'source_from_canvas_affine', 'material_family',
                      'grading_group', 'frozen_material'):
            if rows[key].get(field) != original_rows[key].get(field):
                raise ValueError('unlock retained material before changing its source, role or profile: ' + key)
    validate_material_plan(prior, reference, source_records, visible, full, boxes,
                           require_review=False, retained_ids=wanted)
    record_path = _checked(prior['material_candidate_record'], prior_path.parent)
    selected = _read(record_path)['allocation']['selected']
    return {key: copy.deepcopy(selected[key]) for key in sorted(wanted, key=int)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent-outline-plan', required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--prior-piece-plan')
    args = parser.parse_args(argv)
    result = revise(args.parent_outline_plan, args.revision, args.output, args.prior_piece_plan)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
