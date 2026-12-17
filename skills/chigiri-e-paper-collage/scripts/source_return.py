"""Build the "paper returns to its sources" page for one assembled version.

Reads only a finished version's recorded layers; never changes the run, its
review or its approvals. The recorded affine to each original photo is checked
to round-trip before export. The browser can adjust the mapping locally using
the exported masks and source photos.
"""
from __future__ import annotations

import json
import mimetypes
import re
import shutil
from base64 import b64encode
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image

from programmatic_render import apply_grade
from source_return_appearance import encode_appearance
from source_return_title import ASSETS, build_title, make_tapes, photo_swatches, title_font
from source_workflow import read_json as read, write_json as write, sha256

TEMPLATE = Path(__file__).resolve().parents[1] / 'assets' / 'source-return' / 'template.html'
DATA_SLOT = '/*__SOURCE_RETURN_DATA__*/null'
TEXT_SLOT = '/*__SOURCE_RETURN_TEXT__*/null'
# Minimum review viewport; the page lays itself out for the actual window.
MIN_VIEWPORT = (1440, 900)
# Agent-written copy: (field, maximum characters). Counts are computed, never written.
TEXT_FIELDS = (('title', 24), ('lede', 90), ('start', 28), ('middle', 28), ('end', 28))
AFFINE_TOLERANCE = 1e-6
GRADE_GRID_SIZE = 33


def validate_text(text: dict) -> dict:
    """Plain text for fixed slots only; digits stay with the computed counts."""
    if not isinstance(text, dict):
        raise ValueError('story text must be an object with ' + ', '.join(k for k, _ in TEXT_FIELDS))
    unknown = set(text) - {k for k, _ in TEXT_FIELDS}
    if unknown:
        raise ValueError('unknown story text fields: ' + ', '.join(sorted(unknown)))
    clean = {}
    for key, limit in TEXT_FIELDS:
        value = text.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'story text {key} must be nonempty text')
        value = ' '.join(value.split())
        if len(value) > limit:
            raise ValueError(f'story text {key} exceeds {limit} characters')
        if any(ch.isdigit() for ch in value):
            raise ValueError(f'story text {key} must not contain numbers; counts are filled in from the data')
        clean[key] = value
    return clean


def _original_affine(layer: dict) -> np.ndarray:
    """Local piece pixels -> unrotated original photo pixels."""
    src = layer['source']
    with Image.open(src['original_path']) as original:
        ow, oh = original.size
    with Image.open(src['path']) as crop:
        cw, ch = crop.size
    x, y, w, h = src['source_bbox']
    pw, ph = max(1, round(w * ow)), max(1, round(h * oh))
    left, top = round(x * ow), round(y * oh)
    affine = np.array(layer['source_from_local_affine'], dtype=float).reshape(2, 3)
    affine[0] *= pw / cw
    affine[1] *= ph / ch
    affine[:, 2] += [left, top]
    return affine


class _Images:
    """Write each page image once under images/, returning its relative path."""

    def __init__(self, out: Path):
        self.root = out / 'images'
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, name: str, image: Image.Image) -> str:
        image.save(self.root / f'{name}.png', 'PNG', optimize=True)
        return f'images/{name}.png'

    def save_source(self, index: int, image: Image.Image) -> str:
        name = f'source-{index}.jpg'
        image.convert('RGB').save(self.root / name, 'JPEG', quality=88)
        return f'images/{name}'


def _recorded_grade(version: Path, layer: dict, records: dict) -> tuple[Path, str, dict]:
    pid = str(layer['id'])
    group = layer.get('grading_group') or layer.get('family')
    asset_root = Path(layer['ungraded_piece']).resolve().parent.parent
    for folder in dict.fromkeys((version, asset_root)):
        path = folder / 'color-grading.json'
        if not path.is_file():
            continue
        if path not in records:
            records[path] = read(path)
        profiles = records[path]
        for key in (f'candidate-{pid}', group):
            if key in profiles:
                return path, key, profiles[key]
    raise ValueError(f'piece {pid}: no recorded color grade for the source-return viewer')


def _grade_grid() -> Image.Image:
    axis = np.minimum(np.arange(GRADE_GRID_SIZE) * 8, 255).astype('uint8')
    rgb = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1)
    return Image.fromarray(rgb.reshape(GRADE_GRID_SIZE, GRADE_GRID_SIZE**2, 3))


def _silhouette_path(mask: np.ndarray) -> str:
    """Trace all closed boundaries of the combined cuts, including holes."""
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    paths = []
    for contour in contours:
        # Smooth pixel stair steps without collapsing narrow openings.
        points = cv2.approxPolyDP(contour, 2, True)
        if len(points) < 3:
            points = contour
        paths.append('M' + ' '.join(f'{x + .5},{y + .5}' for x, y in points.reshape(-1, 2)) + 'Z')
    return ''.join(paths)


def collect(version: Path, out: Path) -> tuple[dict, dict]:
    """Write page images and return (page data, audit); raise when the page would be incomplete."""
    version = Path(version).resolve()
    layers_path = version / 'layers.json'
    final_path = version / 'final-collage.png'
    if not layers_path.is_file() or not final_path.is_file():
        raise ValueError('source-return needs a real assembled version with layers.json and final-collage.png')
    assembly = read(layers_path)
    canvas = list(assembly['canvas'])
    placement = assembly.get('placement', {'working_canvas': canvas, 'scale': 1, 'translation_pixels': [0, 0]})
    working_canvas = placement['working_canvas']
    scale = placement['scale']
    tx, ty = placement['translation_pixels']
    images = _Images(out)
    sources, by_hash, rows, audit = [], {}, [], []
    grading_records, grade_ids, grades = {}, {}, []
    grade_grid = _grade_grid()
    grade_input = grade_grid.tobytes()
    presets = {}
    silhouette = np.zeros(working_canvas[::-1], np.uint8)
    lower_alpha = np.zeros(working_canvas[::-1], np.float32)
    with Image.open(assembly['support']['path']) as sheet:
        stock_source = sheet.convert('RGB')

    for n, layer in enumerate(sorted(assembly['layers'], key=lambda row: (row['z'], str(row['id'])))):
        src, pid = layer['source'], str(layer['id'])
        if src.get('treatment', 'none') != 'none':
            raise ValueError(f'piece {pid}: treated sources cannot be mapped back to an original photo')
        if sha256(src['original_path']) != src['original_sha256']:
            raise ValueError(f'piece {pid}: original source changed since assembly')
        if src['original_sha256'] not in by_hash:
            index = len(sources)
            by_hash[src['original_sha256']] = index
            with Image.open(src['original_path']) as original:
                size = list(original.size)
                ref = images.save_source(index, original)
            sources.append(dict(id=src['source_id'], size=size, image=ref, count=0))
        index = by_hash[src['original_sha256']]
        ow, oh = sources[index]['size']
        affine = _original_affine(layer)
        if not np.isfinite(affine).all() or np.linalg.det(affine[:, :2]) <= 0:
            raise ValueError(f'piece {pid}: source transform is not an orientation-preserving affine')
        w, h = layer['size']
        corners = np.array([[0., 0., 1.], [w, 0., 1.], [0., h, 1.], [w, h, 1.]])
        restored = np.c_[corners @ affine.T, np.ones(4)] @ cv2.invertAffineTransform(affine).T
        error = float(np.max(np.abs(restored - corners[:, :2])))
        if error >= AFFINE_TOLERANCE:
            raise ValueError(f'piece {pid}: source transform does not round-trip ({error:g} px)')
        with Image.open(layer['cut_mask']) as cut_image:
            cut = np.asarray(cut_image.convert('L'))
        cut_ys, cut_xs = np.where(cut > 127)
        if not len(cut_xs):
            raise ValueError(f'piece {pid}: its recorded cut is empty')
        # Map every cut pixel centre exactly; resampling the mask would undercount small papers.
        mapped = np.c_[cut_xs + .5, cut_ys + .5, np.ones(len(cut_xs))] @ affine.T
        if (mapped[:, 0] < 0).any() or (mapped[:, 1] < 0).any() or (mapped[:, 0] > ow).any() or (mapped[:, 1] > oh).any():
            raise ValueError(f'piece {pid}: part of its cut maps outside its original photo')
        warped = cv2.warpAffine(cut, affine, (ow, oh), flags=cv2.INTER_LINEAR)
        box = [max(0, int(np.floor(mapped[:, 0].min()))), max(0, int(np.floor(mapped[:, 1].min()))),
               min(ow, int(np.ceil(mapped[:, 0].max()))), min(oh, int(np.ceil(mapped[:, 1].max())))]
        x0, y0 = layer['destination_xy']
        art_box = [x0 + int(cut_xs.min()), y0 + int(cut_ys.min()), x0 + int(cut_xs.max()) + 1, y0 + int(cut_ys.max()) + 1]
        if art_box[0] < 0 or art_box[1] < 0 or art_box[2] > working_canvas[0] or art_box[3] > working_canvas[1]:
            raise ValueError(f'piece {pid}: its cut lies outside the collage canvas')
        # Union the original cuts before torn fibres introduce tiny gaps at seams.
        silhouette[cut_ys + y0, cut_xs + x0] = 1
        grade_path, profile_key, profile = _recorded_grade(version, layer, grading_records)
        grade_key = (grade_path, profile_key)
        if grade_key not in grade_ids:
            graded = apply_grade(grade_grid, profile).tobytes()
            if graded == grade_input:
                grade_ids[grade_key] = None
            else:
                grade_ids[grade_key] = len(grades)
                grades.append(b64encode(graded).decode('ascii'))
        with Image.open(layer['piece']) as piece:
            piece_ref = images.save(f'piece-{n}', piece.convert('RGBA'))
        with Image.open(layer['ungraded_piece']) as ungraded:
            raw = ungraded.convert('RGBA')
            asset_root = Path(layer['ungraded_piece']).resolve().parent.parent
            preset_path = asset_root / 'render-preset.json'
            if preset_path not in presets:
                presets[preset_path] = read(preset_path)
            appearance = encode_appearance(cut, raw, profile,
                                          layer, working_canvas, presets[preset_path], stock_source, lower_alpha)
            raw.putalpha(Image.fromarray(cut))
            raw_ref = images.save(f'raw-{n}', raw)
        # Transparent where the paper was taken: 'destination-out' needs alpha, not luminance.
        hole = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
        hole.putalpha(Image.fromarray(warped[box[1]:box[3], box[0]:box[2]]))
        hole_ref = images.save(f'hole-{n}', hole)
        shadow = layer.get('shadow') or {}
        shadow_ref = None
        if shadow.get('file'):
            with Image.open(shadow['file']) as shadow_image:
                shadow_ref = images.save(f'shadow-{n}', shadow_image.convert('RGBA'))
        center = affine @ np.array([w / 2, h / 2, 1.])
        # Coarse occupancy grid for hover picking.
        grid = max(1.0, max(w, h) / 16)
        gw, gh = max(1, round(w / grid)), max(1, round(h / grid))
        coarse = cv2.resize(cut, (gw, gh), interpolation=cv2.INTER_AREA)
        pick = dict(w=gw, h=gh, bits=''.join('1' if v > 64 else '0' for v in coarse.ravel()))
        hull = cv2.convexHull(np.column_stack((cut_xs, cut_ys)).astype('int32')).reshape(-1, 2)
        rows.append(dict(id=pid, z=layer['z'], source=index, size=[w, h], xy=[x0, y0], artBox=art_box, pick=pick,
                         piece=piece_ref, raw=raw_ref, appearance=appearance, hole=hole_ref, holeBox=box,
                         cutHull=(hull + .5).tolist(), grade=grade_ids[grade_key],
                         shadow=shadow_ref, shadowXY=list(shadow.get('destination_xy', [x0, y0])),
                         affine=[round(v, 9) for v in affine.ravel().tolist()],
                         center=[round(v, 6) for v in center.tolist()]))
        sources[index]['count'] += 1
        audit.append(dict(piece=pid, original=src['original_path'], original_sha256=src['original_sha256'],
                          affine_round_trip_error=error, original_box=box,
                          collage_box=[v * scale + shift for v, shift in zip(art_box, (tx, ty, tx, ty))]))
    if not rows:
        raise ValueError('source-return needs at least one recorded paper')
    if len(rows) != len(assembly['layers']):
        raise ValueError('every recorded layer must appear on the page')
    support_ref = images.save('support', stock_source.resize(tuple(canvas), Image.Resampling.LANCZOS))
    with Image.open(final_path) as final:
        if list(final.size) != canvas:
            raise ValueError('final image and source-return canvas differ')
        final_ref = images.save('final', final.convert('RGBA'))
    audit_record = dict(version=str(version), layers=str(layers_path), layers_sha256=sha256(layers_path),
                        final_sha256=sha256(final_path), piece_count=len(rows), source_count=len(sources),
                        mapping=audit, grading_files={str(path): sha256(path) for path in grading_records},
                        appearance_presets={str(path): sha256(path) for path in presets})
    data = dict(canvas=canvas, sources=sources, pieces=rows, support=support_ref, final=final_ref,
                silhouette=_silhouette_path(silhouette), placement=dict(scale=scale, translation=[tx, ty]),
                gradeGrid=GRADE_GRID_SIZE, grades=grades, minViewport=list(MIN_VIEWPORT),
                versionKey=audit_record['layers_sha256'] + ':' + audit_record['final_sha256'])
    stamp = assembly.get('stamp')
    if stamp:
        stamp_hash = sha256(stamp['path'])
        if stamp_hash != stamp['sha256']:
            raise ValueError('stamp changed since composition')
        with Image.open(stamp['path']) as ink:
            data['stamp'] = dict(image=images.save('stamp', ink.convert('RGBA')),
                                 xy=stamp['destination_xy'])
        audit_record['stamp'] = dict(path=stamp['path'], sha256=stamp_hash)
    return data, audit_record


def _encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True).replace('</', '<\\/')


CSS_IMAGE = re.compile(r'url\("(?P<path>images/[\w.-]+)"\)')


def _css_property(match) -> str:
    name = Path(match['path']).name.replace('.', '-')
    return f'var(--paper-asset-{name})'


def load_template() -> str:
    """Inline the fixed viewer code, paper styles and license notices."""
    template = TEMPLATE.read_text(encoding='utf-8')
    for slot, path in [('PAPER_CSS', ASSETS/'paper.css'), ('PAPER_FLIGHT', ASSETS/'flight.js'),
                       ('PAPER_RUNTIME', ASSETS/'vendor/paper-flight.min.js'),
                       ('PAPER_NOTICES', ASSETS/'vendor/NOTICES.txt')]:
        contents = path.read_text(encoding='utf-8')
        if slot == 'PAPER_CSS':
            contents = CSS_IMAGE.sub(_css_property, contents)
        else:
            contents = re.sub('</script', lambda _: r'<\/script', contents, flags=re.I)
        template = template.replace(f'/*__{slot}__*/', contents)
    return template


def render(template: str, data: dict, text: dict) -> str:
    """Fill only the two data slots; the template's markup, style and script never change."""
    if template.count(DATA_SLOT) != 1 or template.count(TEXT_SLOT) != 1:
        raise ValueError('source-return template must contain each data slot exactly once')
    values = {DATA_SLOT: data, TEXT_SLOT: text}
    return re.sub('|'.join(map(re.escape, values)), lambda m: _encode(values[m[0]]), template)


def template_body(page: str) -> str:
    """The page with both data slots blanked again; identical for every generated page."""
    lines = page.split('\n')
    for i, line in enumerate(lines):
        if line.startswith('const DATA='):
            lines[i] = 'const DATA=' + DATA_SLOT + ';'
        elif line.startswith('const TEXT='):
            lines[i] = 'const TEXT=' + TEXT_SLOT + ';'
    return '\n'.join(lines)


def _page_asset_hashes(out: Path) -> dict[str, str]:
    images = out / 'images'
    files = [out / 'index.html']
    if images.is_dir():
        files.extend(sorted(images.iterdir()))
    if (out / 'title-strokes.json').is_file():
        files.append(out / 'title-strokes.json')
    return {path.relative_to(out).as_posix(): sha256(path) for path in files}


def _design_inputs(guide_file: Path):
    files = [TEMPLATE, ASSETS/'flight.js', *sorted((ASSETS/'vendor').iterdir()), ASSETS/'paper.css', ASSETS/'tape-edges.png', ASSETS/'stroke-guides.json',
             ASSETS/'fonts/ZCOOLKuaiLe-Regular.ttf', ASSETS/'fonts/TapeFlow.ttf', *sorted((ASSETS/'images').iterdir()),
             Path(__file__), Path(__file__).with_name('source_return_title.py'),
             Path(__file__).with_name('source_return_appearance.py'), title_font(),
             Path(__file__).with_name('paper_edges.py'), ASSETS.parent/'presets/accepted-paper-v6.json']
    if guide_file.is_file():
        files.append(guide_file)
    return {str(path): sha256(path) for path in files}


def _paper_assets(out, data, audit, title, guide_file):
    folder = out/'images'
    # collect() assigns source slots by content hash, including duplicate originals.
    photos = {}
    for row in audit['mapping']:
        photos.setdefault(row['original_sha256'], Path(row['original']))
    palette, inks = photo_swatches(photos.values())
    data['titleGlyphs'] = build_title(title, folder, palette, guide_file)
    make_tapes(folder, inks)
    css = (ASSETS/'paper.css').read_text(encoding='utf-8')
    data['cssImages'] = sorted(set(CSS_IMAGE.findall(css)))
    paths = {out/name for name in data['cssImages']}
    paths.update(out/source['image'] for source in data['sources'])
    paths.update(out/p[key] for p in data['pieces'] for key in ('piece', 'raw', 'hole', 'shadow') if p[key])
    paths.update(out/glyph['image'] for glyph in data['titleGlyphs'] if glyph.get('image'))
    paths.update(folder.glob('tape-*.png'))
    if data.get('stamp'):
        paths.add(out/data['stamp']['image'])
    data['images'] = {}
    for path in sorted(paths):
        file = path if path.is_file() else ASSETS/'images'/path.name
        mime = mimetypes.guess_type(path.name)[0]
        payload = b64encode(file.read_bytes()).decode('ascii')
        data['images'][path.relative_to(out).as_posix()] = f'data:{mime};base64,{payload}'


def _export_result(out: Path, audit: dict) -> dict:
    return dict(status='SOURCE_RETURN_READY', viewer=str(out / 'index.html'),
                report=str(out / 'source-mapping-audit.json'),
                pieces=audit['piece_count'], sources=audit['source_count'])


def build(version: Path, text_path: Path, output_dir: Path | None = None, *, retain_images=True) -> dict:
    version = Path(version).resolve()
    out = Path(output_dir).resolve() if output_dir else version / 'source-return'
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh source-return folder; earlier pages are preserved')
    text = validate_text(read(text_path))
    template = load_template()
    out.mkdir(parents=True, exist_ok=True)
    guide_file = Path(text_path).resolve().with_name('title-strokes.json')
    workspace = nullcontext(out) if retain_images else TemporaryDirectory(prefix='.page-assets-', dir=out)
    with workspace as directory:
        scratch = Path(directory)
        data, audit = collect(version, scratch)
        _paper_assets(scratch, data, audit, text['title'], guide_file)
        (out / 'index.html').write_text(render(template, data, text), encoding='utf-8')
    write(out / 'story-text.json', text)
    if guide_file.is_file():
        shutil.copyfile(guide_file, out / 'title-strokes.json')
    audit.update(design_inputs=_design_inputs(guide_file), template_sha256=sha256(TEMPLATE), page=str(out / 'index.html'),
                 page_asset_hashes=_page_asset_hashes(out))
    write(out / 'source-mapping-audit.json', audit)
    return _export_result(out, audit)


def _existing_export(out: Path, version: Path, text: dict, guide_file: Path) -> dict | None:
    """Reuse a complete package bound to the current version and original photos."""
    page_path = out / 'index.html'
    try:
        audit = read(out / 'source-mapping-audit.json')
        if (audit['version'] != str(version) or audit['page'] != str(page_path)
                or audit['layers_sha256'] != sha256(version / 'layers.json')
                or audit['final_sha256'] != sha256(version / 'final-collage.png')
                or audit.get('design_inputs') != _design_inputs(guide_file)
                or audit['template_sha256'] != sha256(TEMPLATE)
                or read(out / 'story-text.json') != text):
            return None
        originals = {(row['original'], row['original_sha256']) for row in audit['mapping']}
        if not originals or any(sha256(path) != expected for path, expected in originals):
            return None
        inputs = audit['grading_files'] | audit['appearance_presets']
        if any(sha256(path) != expected for path, expected in inputs.items()):
            return None
        stamp = audit.get('stamp')
        if stamp and sha256(stamp['path']) != stamp['sha256']:
            return None

        if audit['page_asset_hashes'] != _page_asset_hashes(out):
            return None
        return _export_result(out, audit)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def build_for_run(run_path: Path, text_path: Path, version: Path | None = None, output_dir: Path | None = None) -> dict:
    """Use the selected assembled version and reuse matching default exports."""
    run_path = Path(run_path).resolve()
    root = run_path.parent if run_path.is_file() else run_path
    run = read(root / 'run.json')
    retain_images = run.get('recording_mode', 'full') == 'full'
    chosen = Path(version) if version else (Path(run['best_valid_version']) if run.get('best_valid_version') else None)
    if chosen is None:
        raise ValueError('no assembled version selected yet; pass --version for a specific versions/vNN folder')
    chosen = (root / chosen).resolve()
    if output_dir is not None:
        return build(chosen, text_path, output_dir, retain_images=retain_images)

    text = validate_text(read(text_path))
    if not all((chosen / name).is_file() for name in ('layers.json', 'final-collage.png')):
        raise ValueError('source-return needs a real assembled version with layers.json and final-collage.png')
    default = chosen / 'source-return'
    while True:
        exports = {1: default} if default.exists() or default.is_symlink() else {}
        for sibling in chosen.glob('source-return-*'):
            suffix = sibling.name.removeprefix('source-return-')
            if suffix.isascii() and suffix.isdecimal() and not suffix.startswith('0'):
                number = int(suffix)
                if number >= 2:
                    exports[number] = sibling
        for number in sorted(exports):
            existing = _existing_export(exports[number], chosen, text, Path(text_path).resolve().with_name('title-strokes.json'))
            if existing:
                return existing
        index = max(exports, default=0) + 1
        out = default if index == 1 else chosen / f'source-return-{index}'
        try:
            out.mkdir()
        except FileExistsError:
            continue
        return build(chosen, text_path, out, retain_images=retain_images)
