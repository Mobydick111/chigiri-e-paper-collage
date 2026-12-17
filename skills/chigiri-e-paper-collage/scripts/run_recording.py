"""Task recording policy and lossless storage for generated evidence."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile


def mode_for_run(path):
    root = Path(path)
    run_file = root if root.name == 'run.json' else root / 'run.json'
    try:
        run = json.loads(run_file.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return 'compact'
    # Older runs already have a full evidence and reporting contract.
    return run.get('recording_mode', 'full')


def mode_for_init(recording, continue_case):
    if recording not in (None, 'compact', 'full'):
        raise ValueError('recording must be compact or full')
    if not continue_case:
        return recording or 'compact'
    inherited = mode_for_run(continue_case)
    if recording is not None and recording != inherited:
        raise ValueError('a continuation inherits the recording mode of its task')
    return inherited


def archive_inputs(material_path, output_dir, continue_case=None):
    """Save original bytes once per task and use those files as working inputs."""
    from source_workflow import read_json, resolve_source, sha256, write_json

    material_path = Path(material_path).resolve()
    output_dir = Path(output_dir).resolve()
    if (output_dir / 'run.json').exists():
        raise ValueError('run records already exist; choose a new output directory')
    if continue_case:
        parent = Path(continue_case).resolve()
        parent = read_json(parent if parent.is_file() else parent / 'run.json')
        current = Path(parent['material_manifest'])
        original = Path(parent.get('input_material_manifest', current))
        if material_path in (current, original) and 'input_material_manifest' in parent:
            if sha256(current) != parent['material_manifest_sha256']:
                raise ValueError('archived input manifest changed')
            return current, original

    manifest = read_json(material_path)
    sources = manifest.get('source_images')
    if not isinstance(sources, list) or not sources:
        raise ValueError('material manifest contains no source_images')
    if len({item.get('id') for item in sources}) != len(sources) or any(not item.get('id') for item in sources):
        raise ValueError('material manifest source ids must be unique and non-empty')
    archive = output_dir / 'original-inputs'
    archived_manifest = archive / 'material-manifest.json'
    if archive.exists():
        # A completed archive may predate a failed backend or run initialization.
        # Reuse it only when both the input manifest and all archived bytes match.
        if sha256(archive / 'input-manifest.json') != sha256(material_path):
            raise ValueError('original input archive belongs to a different material manifest')
        saved = read_json(archived_manifest)
        if len(saved['source_images']) != len(sources):
            raise ValueError('original input archive does not match the material manifest')
        for source, item in zip(sources, saved['source_images']):
            original = resolve_source(source, material_path, manifest)
            digest = sha256(resolve_source(item, archived_manifest, saved))
            if source['id'] != item['id'] or digest != (source.get('sha256') or sha256(original)):
                raise ValueError(f'original input archive differs for {original}')
        return archived_manifest, material_path
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.original-inputs-', dir=output_dir) as staging:
        staged = Path(staging) / 'archive'
        staged.mkdir()
        shutil.copyfile(material_path, staged / 'input-manifest.json')
        for index, item in enumerate(sources, start=1):
            source = resolve_source(item, material_path, manifest)
            relative = Path(f'{index:03d}') / source.name
            target = staged / relative
            target.parent.mkdir()
            shutil.copyfile(source, target)
            digest = sha256(target)
            if digest != (item.get('sha256') or sha256(source)):
                raise ValueError(f'original source changed: {source}')
            item.update(path=relative.as_posix(), sha256=digest)
        manifest['input_root'] = '.'
        write_json(staged / 'material-manifest.json', manifest)
        os.rename(staged, archive)
    return archived_manifest, material_path


def deduplicate_candidate_images(folder):
    """Share byte-identical generated PNGs while keeping every evidence path."""
    from source_workflow import sha256

    if not folder.is_dir():
        return
    by_size = {}
    for path in sorted(folder.glob('*/*.png')):
        if not path.is_symlink() and path.is_file():
            by_size.setdefault(path.stat().st_size, []).append(path)
    with tempfile.TemporaryDirectory(prefix='.links-', dir=folder) as staging:
        link = Path(staging) / 'candidate.png'
        for paths in by_size.values():
            if len(paths) < 2:
                continue
            by_hash = {}
            for path in paths:
                existing = by_hash.setdefault(sha256(path), path)
                if existing == path or path.samefile(existing):
                    continue
                try:
                    os.link(existing, link)
                    os.replace(link, path)
                except OSError:
                    link.unlink(missing_ok=True)
