"""Add fresh native search crops from already-authorized original photographs.

This is technical source preparation, not image generation. It never changes
the frozen reference request, existing crop records, or physical inventory.
"""
from __future__ import annotations

import copy
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image

from source_workflow import read_json as read, write_json as write, sha256, resolve_source, _crop_box
from material_candidates import source_resolution, index_sources


def _asset(path):
    path = Path(path).resolve()
    return {'path': str(path), 'sha256': sha256(path)}


def _checked(spec, base):
    path = Path(spec['path'])
    path = path if path.is_absolute() else base / path
    if sha256(path) != spec.get('sha256'):
        raise ValueError('material source asset changed or unbound: '+str(path))
    return path.resolve()


def _bbox(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 4 or
            any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in value)):
        raise ValueError('source crop bbox must be four finite normalized numbers')
    x, y, width, height = value
    if x < 0 or y < 0 or width <= 0 or height <= 0 or x+width > 1 or y+height > 1:
        raise ValueError('source crop bbox lies outside the original photograph')
    return list(value)


def extend_sources(run_path, crops_path, output_dir):
    """Freeze a new ledger, retaining original stock and all old source records.

    Crop JSON is a list or ``{"source_crops": [...]}``. Each new crop requires
    a fresh safe ``id``, allowed ``source_id``, normalized ``bbox``, and a
    nonempty ``purpose`` or ``reason``. Optional valid_mask is binary and uses
    the new effective native crop's dimensions. Its path is relative to the
    crop-spec file, not the run directory. Only run.material_sources changes.
    """
    run_path, crops_path, out = Path(run_path).resolve(), Path(crops_path).resolve(), Path(output_dir).resolve()
    root = run_path.parent if run_path.is_file() else run_path
    run_file = root / 'run.json'
    run = read(run_file)
    if run.get('artwork_route') == 'album-v2' and not run.get('locked_geometry'):
        raise ValueError('complete both geometry checks before selecting v2 textures')
    if run.get('rules_version') != 16 or run.get('workflow') != 'joint-outline-programmatic':
        raise ValueError('adding material sources requires a new v16 joint-outline run; no legacy migration')
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError('use a fresh material-source folder; preserve previous source ledgers')
    manifest_path = Path(run['material_manifest'])
    manifest_path = manifest_path if manifest_path.is_absolute() else root / manifest_path
    if sha256(manifest_path) != run.get('material_manifest_sha256'):
        raise ValueError('material manifest changed')
    manifest, brief = read(manifest_path), read(root / 'subject-brief.json')
    sources = {row['id']: row for row in manifest['source_images']}
    if len(sources) != len(manifest['source_images']):
        raise ValueError('material manifest source IDs are not unique')
    excluded = {row.get('source_id') if isinstance(row, dict) else row
                for row in brief.get('excluded_sources', [])}
    subject_sha256 = None
    if brief.get('selection_mode') == 'reference_subject':
        excluded.add(brief['reference_image']['source_id'])
        request = read(root / 'generation-request.json')
        subject_sha256 = request['subject_original']['sha256']
    allowed = brief.get('allowed_source_ids')
    if allowed is not None and (not isinstance(allowed, list) or
                                any(not isinstance(key, str) or key not in sources for key in allowed)):
        raise ValueError('brief.allowed_source_ids must name original manifest sources')
    current_path = (_checked(run['material_sources'], root) if run.get('material_sources')
                    else root / 'sources.json')
    records = read(current_path)
    if not isinstance(records, dict):
        raise ValueError('current source ledger must be a mapping')
    payload = read(crops_path)
    crops = payload.get('source_crops') if isinstance(payload, dict) else payload
    if not isinstance(crops, list) or not crops:
        raise ValueError('source_crops must be a nonempty list')
    seen = set(records)
    planned = []
    for crop in crops:
        if not isinstance(crop, dict):
            raise ValueError('each added crop must be an object')
        key = crop.get('id')
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', key):
            raise ValueError('added crop id must be a safe nonempty filename identifier')
        if key in seen:
            raise ValueError('added crop requires a unique fresh id: '+key)
        seen.add(key)
        source_id = crop.get('source_id')
        if (not isinstance(source_id, str) or source_id not in sources or source_id in excluded or
                (allowed is not None and source_id not in allowed)):
            raise ValueError('crop source is outside the authorized material sources: '+str(source_id))
        purpose = crop.get('purpose') or crop.get('reason')
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError('added source crop requires a nonempty purpose or reason')
        requested = _bbox(crop.get('bbox'))
        source = sources[source_id]
        original = resolve_source(source, manifest_path, manifest)
        digest = sha256(original)
        if digest == subject_sha256:
            raise ValueError('crop source is outside the authorized material sources: '+source_id)
        if source.get('sha256') and source['sha256'] != digest:
            raise ValueError('original source hash changed: '+source_id)
        with Image.open(original) as opened:
            size = list(opened.size)
            if size != [source.get('width'), source.get('height')]:
                raise ValueError('original source dimensions changed: '+source_id)
            # Keep raw original coordinates: no exif_transpose/auto rotation.
            box = _crop_box(requested, *size)
            image = opened.convert('RGB').crop(box)
        resolution = source_resolution({'original_path': str(original),
                                        'source_resolution': source.get('source_resolution', {})},
                                       require_metadata=True, actual_size=size)
        mask = None
        if crop.get('valid_mask'):
            validity = crop['valid_mask']
            if isinstance(validity, dict):
                mask_path = _checked(validity, crops_path.parent)
            else:
                mask_path = Path(validity)
                mask_path = mask_path if mask_path.is_absolute() else crops_path.parent / mask_path
            with Image.open(mask_path) as opened:
                pixels = np.asarray(opened.convert('L'))
            if (pixels.shape != (image.height, image.width) or
                    not np.isin(pixels, [0, 255]).all() or not pixels.any()):
                raise ValueError('valid_mask must be nonempty binary effective-crop dimensions')
            mask = pixels.copy()
        x0, y0, x1, y1 = box
        record = {'id': key, 'path': str(out / 'crops' / (key+'.png')), 'source_id': source_id,
                  'original_path': str(original), 'original_sha256': digest,
                  'source_bbox': [x0/size[0], y0/size[1], (x1-x0)/size[0], (y1-y0)/size[1]],
                  'requested_source_bbox': requested, 'source_pixel_bbox': list(box),
                  'purpose': purpose.strip(), 'treatment': 'none',
                  'physical_sheet_id': source.get('physical_sheet_id', digest),
                  'inventory_size': source.get('inventory_size') or resolution.get('original_size') or size,
                  'coordinate_system': 'unrotated original pixels', 'exif_transposed': False,
                  'source_resolution': resolution, 'sampling_algorithm': run.get('sampling_algorithm', 'area-lanczos-v1')}
        if record['sampling_algorithm'] != 'area-lanczos-v1':
            raise ValueError('v16 added sources require area-lanczos-v1 sampling')
        planned.append((key, image, mask, record))
    # All specification/source/mask preflights precede creating the output.
    out.mkdir(parents=True, exist_ok=True)
    (out / 'crops').mkdir()
    merged = copy.deepcopy(records)
    for key, image, mask, record in planned:
        destination = Path(record['path'])
        image.save(destination)
        record['sha256'] = sha256(destination)
        if mask is not None:
            (out / 'valid-masks').mkdir(exist_ok=True)
            mask_path = out / 'valid-masks' / (key+'.png')
            Image.fromarray(mask).save(mask_path)
            record['valid_mask'] = _asset(mask_path)
        merged[key] = record
    # Reuse the actual finite-inventory contract, including equivalent originals
    # and previews. If it fails, old run bindings remain unchanged; keep evidence.
    index_sources(merged, require_resolution_metadata=True)
    write(out / 'sources.json', merged)
    write(out / 'source-extension.json', {'version': 1, 'status': 'MATERIAL_SOURCES_EXTENDED',
          'previous_source_ledger': _asset(current_path), 'crop_specification': _asset(crops_path),
          'material_manifest': _asset(manifest_path), 'added_crop_ids': [row[0] for row in planned],
          'source_records': _asset(out / 'sources.json'),
          'note': 'Search regions only; no selection, reference change or new physical inventory.'})
    run['material_sources'] = _asset(out / 'sources.json')
    write(run_file, run)
    return {'status': 'MATERIAL_SOURCES_EXTENDED', 'source_records': str(out / 'sources.json'),
            'report': str(out / 'source-extension.json')}
