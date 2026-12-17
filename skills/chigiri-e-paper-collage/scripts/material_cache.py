"""Task-local reusable search inputs; cached data never grants material approval."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image


PIECE_CACHE_VERSION = 'local-target-and-stock-v11-agent-framing'
SOURCE_CACHE_VERSION = 'rgb-texture-highpass-v1'


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path):
    return json.loads(Path(path).read_text())


def _asset(path):
    path = Path(path).resolve()
    return dict(path=str(path), sha256=_hash(path))


def _checked(row):
    path = Path(row['path']).resolve()
    if _hash(path) != row['sha256']:
        raise ValueError('cached search association changed: '+str(path))
    return path


def _array(value):
    array = np.ascontiguousarray(value)
    return dict(shape=list(array.shape), dtype=str(array.dtype),
                sha256=hashlib.sha256(array.tobytes()).hexdigest())


def _semantic(value):
    """Bind computation, excluding copied paths and explanatory reason strings."""
    if isinstance(value, Image.Image):
        return _array(np.asarray(value))
    if isinstance(value, np.ndarray):
        return _array(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(k): _semantic(v) for k, v in value.items()
                if k not in ('path', 'original_path', 'reason', 'review_luminance_shift', 'review_chroma_shift')}
    if isinstance(value, (list, tuple)):
        return [_semantic(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def same_generation_inputs(first, second):
    return _semantic(first) == _semantic(second)


def piece_binding(*, piece, full, visible, box, reference, source_entries,
                  role, config, grading, reservation=None, group_dependencies=None):
    """Bind only this piece's generation dependencies, never all locks or RGB.

    ``source_entries`` must come from the already verified ``index_sources``.
    Current occupancy is deliberately absent: save legal raw candidates first,
    then re-filter them against current locked footprints at every cache use.
    The two-pixel reference halo covers guide-antialias exclusion dependencies.
    Explicit group/fallback target samples belong in ``group_dependencies``.
    """
    if isinstance(reference, Image.Image):
        reference = np.asarray(reference.convert('RGB'))
    reference = np.asarray(reference)
    if reference.ndim != 3 or reference.shape[2] != 3:
        raise ValueError('piece cache reference must be full-canvas RGB')
    a, b, c, d = map(int, box)
    if not (0 <= a < c <= reference.shape[1] and 0 <= b < d <= reference.shape[0]):
        raise ValueError('piece cache box is outside the reference')
    bounds = [max(0, a-2), max(0, b-2), min(reference.shape[1], c+2), min(reference.shape[0], d+2)]
    x0, y0, x1, y1 = bounds
    selected = role.get('source_crop_ids', list(source_entries))
    sources = {}
    for key in selected:
        entry = source_entries[key]
        sources[key] = _semantic(dict(
            record=entry['source'],
            effective_sha256=entry['_effective_sha256'],
            original_sha256=entry['_original_sha256_actual'],
            inventory_identity=entry['_inventory_identity'],
            inventory_size=entry['_inventory_size'],
            effective_size=entry['effective_size'],
            native_crop_size=entry['native_crop_size'],
            detail_per_effective=entry['detail_per_effective'],
            source_resolution=entry['source_resolution'],
            valid_mask=entry.get('valid_mask'),
            unavailable_xyxy=entry.get('unavailable_xyxy', [])))
    return dict(version=PIECE_CACHE_VERSION,
                piece=_semantic({k: piece.get(k) for k in
                    ('id', 'material_region_id', 'source_crop_id', 'material_family',
                     'grading_group', 'sampling_algorithm')}),
                full=_array(np.asarray(full)>0), visible=_array(np.asarray(visible)>0),
                box=[a, b, c, d], reference_shape=list(reference.shape),
                target=_array(reference[b:d, a:c]),
                reference_halo=dict(box=bounds, pixels=_array(reference[y0:y1, x0:x1])),
                role=_semantic(role), config=_semantic(config), grading=_semantic(grading),
                sources=sources, reservation=_semantic(reservation),
                group_dependencies=_semantic(group_dependencies))


def cache_home(root, run):
    """Locate the shared cache inside this task's externally stored case folder."""
    association = run.get('case_budget_record', {})
    if not association.get('path') or association.get('case_id') != run.get('case_id'):
        raise ValueError('material cache requires the current task association')
    budget = Path(association['path']).resolve()
    record = _read(budget)
    if record.get('case_id') != run['case_id']:
        raise ValueError('material cache task identity changed')
    return budget.parent/'material-cache'


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.cache-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def _registry_lock(home):
    home.mkdir(parents=True, exist_ok=True)
    with open(home/'search-history.lock', 'a') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield home/'search-history.json'
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def remember_search(root, run, report):
    """Register an actual report and update the supplied run object in memory.

    The caller owns writing its freshest ``run.json``. Registry writes are
    atomic and separately locked, avoiding concurrent run-state replacement.
    """
    report = Path(report).resolve()
    record = _read(report)
    if record.get('version') != 3 or 'proposals' not in record:
        raise ValueError('register an actual material-search report')
    binding = _asset(report)
    row = dict(owner_run=str(Path(root).resolve()), report=binding)
    home = cache_home(root, run)
    with _registry_lock(home) as path:
        registry = _read(path) if path.is_file() else dict(version=1, case_id=run['case_id'], searches=[])
        if registry.get('case_id') != run['case_id']:
            raise ValueError('material search registry belongs to another task')
        registry['searches'] = [r for r in registry['searches'] if r['report']['path'] != binding['path']]+[row]
        _atomic_json(path, registry)
    run['latest_material_search'] = binding
    return binding


def previous_searches(root, run, explicit=()):
    """Discover only registered task searches and explicitly bound same-case ones."""
    home = cache_home(root, run)
    registry_path = home/'search-history.json'
    registered = []
    if registry_path.is_file():
        registry = _read(registry_path)
        if registry.get('case_id') != run['case_id']:
            raise ValueError('material search registry belongs to another task')
        registered = list(reversed(registry.get('searches', [])))
    latest = run.get('latest_material_search')
    if latest:
        registered.insert(0, dict(owner_run=str(Path(root).resolve()), report=latest))
    if isinstance(explicit, (str, Path)):
        explicit = [explicit]
    rows = list(registered)
    for folder in explicit:
        path = Path(folder).resolve()
        if path.is_dir():
            path = path/'material-search.json'
        known = next((row for row in registered if row['report']['path'] == str(path)), None)
        if known is None:
            # An explicit cache still needs a real same-case reference
            # association; do not scan other run folders.
            report = _read(path)
            plan = _read(_checked(report['inputs']['piece_plan']))
            reference = Path(plan['reference']['path']).resolve()
            owner = next((p for p in reference.parents if (p/'run.json').is_file()), None)
            if owner is None or _read(owner/'run.json').get('case_id') != run['case_id']:
                raise ValueError('candidate reuse must belong to the current task')
            known = dict(owner_run=str(owner), report=_asset(path))
        rows.insert(0, known)
    found = []
    for row in rows:
        owner = Path(row['owner_run'])/'run.json'
        try:
            if _read(owner).get('case_id') != run['case_id']:
                continue
            path = _checked(row['report'])
        except (OSError, ValueError, KeyError):
            continue  # A stale cache is a miss, never recovered approval.
        folder = str(path.parent)
        if folder not in found:
            found.append(folder)
    return found


def source_derivatives(cache_dir, path, expected_sha256=None, compute=None):
    """Reuse decoded RGB and statistical features after actual source hashing.

    ``compute(rgb)`` returns ``features`` and ``highpass`` and runs only on a
    cache miss. No source, stock or visual review qualification is persisted.
    """
    path = Path(path).resolve()
    actual = _hash(path)
    if expected_sha256 is not None and actual != expected_sha256:
        raise ValueError('effective source hash differs from the actual file')
    if compute is None:
        raise ValueError('source derivative cache requires a compute callback')
    key = hashlib.sha256((SOURCE_CACHE_VERSION+':'+actual).encode()).hexdigest()
    folder = Path(cache_dir)/'source-derivatives'; folder.mkdir(parents=True, exist_ok=True)
    archive, manifest = folder/(key+'.npz'), folder/(key+'.json')
    try:
        meta = _read(manifest)
        if meta.get('version') != SOURCE_CACHE_VERSION or meta.get('source_sha256') != actual or meta['archive_sha256'] != _hash(archive):
            raise ValueError('source derivative cache changed')
        with np.load(archive, allow_pickle=False) as saved:
            rgb, highpass = saved['rgb'], saved['highpass']
        if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3 or highpass.shape != rgb.shape[:2]:
            raise ValueError('invalid cached source arrays')
        if meta['rgb'] != _array(rgb) or meta['highpass'] != _array(highpass):
            raise ValueError('source derivative pixels changed')
        return dict(rgb=rgb, highpass=highpass, features=meta['features'],
                    size=[rgb.shape[1], rgb.shape[0]], sha256=actual, cache_hit=True)
    except (OSError, ValueError, KeyError, EOFError):
        pass
    with Image.open(path) as image:
        rgb = np.array(image.convert('RGB'))
    derived = compute(rgb)
    highpass = np.asarray(derived['highpass'])
    if highpass.shape != rgb.shape[:2] or not np.issubdtype(highpass.dtype, np.number) or not np.isfinite(highpass).all():
        raise ValueError('invalid computed source highpass')
    features = _semantic(derived['features'])
    fd, temporary = tempfile.mkstemp(prefix='.source-', suffix='.npz', dir=folder)
    os.close(fd)
    try:
        np.savez_compressed(temporary, rgb=rgb, highpass=highpass)
        os.replace(temporary, archive)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    _atomic_json(manifest, dict(version=SOURCE_CACHE_VERSION, source_sha256=actual,
        archive_sha256=_hash(archive), rgb=_array(rgb), highpass=_array(highpass), features=features))
    return dict(rgb=rgb, highpass=highpass, features=features,
                size=[rgb.shape[1], rgb.shape[0]], sha256=actual, cache_hit=False)
