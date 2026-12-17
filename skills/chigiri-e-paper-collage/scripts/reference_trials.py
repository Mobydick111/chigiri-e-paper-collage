"""Focused source-pixel trials before reference approval, never a final collage.

``render_trials`` accepts the frozen ledger asset and the correspondence rows
passed to ``prepare-reference-review``.  A trial plan is ``{"trials": [...]}``;
each trial identifies ``material_region_id``, the row's ``artwork_bbox``, and
``pieces``.  Pieces have an id, z, assigned source_crop_id, a local pixel polygon
or hash-bound mask, and a source_from_local_affine (six numbers).  Optional
piece ``material_region_id`` binds a constituent paper to another frozen region
(for example a dark pupil within an ochre eye trial); it defaults to the focus.
The focus must contribute its own real cut, and constituent regions still need
their own declared full-extent trials when required.
Optional
``grading: {target_lab: [L, a, b]}`` fits the existing bounded, non-spatial grade.
Local pixels are delivery pixels; no guide or final production geometry is
required.  Missing trials remain explicit so an impossible reference can still
receive a truthful REVISE review.
"""
from __future__ import annotations

import copy
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from assembly_core import asset
from material_candidates import (index_sources, conservative_footprint,
                                 footprints_overlap, native_density,
                                 _footprint_binding)
from programmatic_render import (sample_source, bounded_grade_profile,
                                 apply_grade, grade_diagnostics)
from source_workflow import read_json as read, write_json as write, sha256


RISK_FLAGS = ('large_plane', 'identity_detail', 'surface_risk')
SAMPLING = 'area-lanczos-v1'


def _checked(row):
    if not isinstance(row, dict) or not row.get('path') or not row.get('sha256'):
        raise ValueError('hash-bound trial asset required')
    path = Path(row['path'])
    if not path.is_file() or sha256(path) != row['sha256']:
        raise ValueError('reference trial asset changed: '+str(path))
    return path


def _box(values, size):
    if (not isinstance(values, list) or len(values) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in values)):
        raise ValueError('trial artwork_bbox must be normalized [x,y,w,h]')
    x, y, w, h = values
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > 1 or y+h > 1:
        raise ValueError('trial artwork_bbox outside artwork')
    return (int(x*size[0]), int(y*size[1]),
            math.ceil((x+w)*size[0]), math.ceil((y+h)*size[1]))


def _region_id(row):
    return row.get('material_region_id', row.get('group'))


def required_groups(regions):
    """Validate the declared risks; their visual accuracy still needs inspection."""
    if not isinstance(regions, list) or not regions:
        raise ValueError('reference trial regions must be a nonempty list')
    required = set()
    for row in regions:
        if not isinstance(row, dict):
            raise ValueError('reference trial regions must be objects')
        risk = row.get('risk')
        if (not isinstance(risk, dict)
                or any(type(risk.get(k)) is not bool for k in RISK_FLAGS)
                or not isinstance(risk.get('reason'), str) or not risk['reason'].strip()):
            raise ValueError('each reference region needs risk flags and a located reason')
        if any(risk[k] for k in RISK_FLAGS):
            required.add(_region_id(row))
    return required


def _mask(spec, size):
    """Read only a real binary cut mask, or rasterize a coarse cut polygon."""
    if 'mask' in spec and 'polygon' in spec:
        raise ValueError('trial cut must use mask or polygon, not both')
    if 'mask' in spec:
        path = _checked(spec['mask'])
        with Image.open(path) as image:
            if image.size != size:
                raise ValueError('trial mask must use the local delivery-size canvas')
            values = np.asarray(image.convert('L'))
        if not np.isin(values, [0, 255]).all():
            raise ValueError('trial cut masks must be binary')
        result = values > 0
    else:
        points = spec.get('polygon')
        if (not isinstance(points, list) or len(points) < 3
                or any(not isinstance(p, list) or len(p) != 2
                       or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
                       or not (0 <= p[0] <= size[0] and 0 <= p[1] <= size[1]) for p in points)):
            raise ValueError('trial cut needs a finite polygon inside its local canvas')
        image = Image.new('L', size)
        ImageDraw.Draw(image).polygon([tuple(p) for p in points], fill=255)
        result = np.asarray(image) > 0
    if not result.any():
        raise ValueError('empty trial cut or target mask')
    return result


def _grading(raw, mask, spec):
    lab = cv2.cvtColor(np.asarray(raw), cv2.COLOR_RGB2LAB).astype('float32')
    source = lab[mask]
    target = spec.get('target_lab', np.median(source, axis=0).tolist())
    if (set(spec) - {'target_lab'} or not isinstance(target, list) or len(target) != 3
            or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 255 for v in target)):
        raise ValueError('trial grading accepts only a finite target_lab within [0,255]')
    config = {'luminance_contrast_mode': 'preserve_source'}
    profile = bounded_grade_profile(source, [target], config)
    graded = apply_grade(raw, profile)
    diagnostics = grade_diagnostics(raw, graded, mask, profile, config)
    if diagnostics['issues']:
        raise ValueError('trial grading rejected: '+'; '.join(diagnostics['issues']))
    return graded, profile, diagnostics


def _build(item, ledger, regions, plan):
    """Replay actual sampling and physical occupancy without writing outputs."""
    sources = read(_checked(ledger))
    if ledger != item['request']['reference_source_ledger']:
        raise ValueError('trial source ledger belongs to another request')
    with Image.open(_checked(item['image'])) as image:
        art = image.convert('RGB')
    contract = item['request']['composition_contract']
    brief = read(_checked(contract['brief']))
    frozen_regions = {r['id']: r for r in brief['material_regions']}
    assignments = {key: row['source_crop_id'] for key, row in frozen_regions.items()}
    protected_groups = {key for row in brief.get('visual_plan', {}).get('composition_development', {}).get('detail_realisation', [])
                        for key in row.get('region_ids', [])}
    if any(crop not in sources for crop in assignments.values()):
        raise ValueError('trial source ledger is missing a frozen assigned material')
    canvas = contract['canvas']
    if (not isinstance(canvas, list) or len(canvas) != 2
            or any(type(v) is not int or v <= 0 for v in canvas)):
        raise ValueError('trial delivery canvas required')
    delivered = art.resize(tuple(canvas), Image.Resampling.LANCZOS)
    by_id = {}
    for row in regions:
        key = _region_id(row)
        if key in by_id:
            raise ValueError('one representative reference row per material region required')
        if assignments.get(key) != row.get('source_crop_id'):
            raise ValueError('trial region differs from frozen assigned source')
        planned = frozen_regions[key].get('reference_risks')
        risk = row.get('risk')
        if (not isinstance(planned, dict) or not isinstance(risk, dict)
                or any(type(planned.get(flag)) is not bool for flag in RISK_FLAGS)):
            raise ValueError('trial needs frozen material reference_risks')
        if any(planned[flag] and risk.get(flag) is not True for flag in RISK_FLAGS):
            raise ValueError('trial cannot downgrade frozen material risks')
        # Review may discover a risk omitted by the initial plan.  Escalation is
        # valid without rewriting that frozen plan; protected groups must still
        # be marked high-risk now and therefore require their actual trials.
        if key in protected_groups and risk.get('identity_detail') is not True:
            raise ValueError('protected detail regions require identity_detail trials')
        by_id[key] = row
    required = required_groups(regions)
    stock = item['request'].get('stock_budget')
    if stock:
        required.update(read(_checked(stock)).get('required_trial_regions', []))
    if set(by_id) != set(assignments):
        raise ValueError('reference trial regions must cover every frozen material region')
    if not isinstance(plan, dict):
        raise ValueError('trial plan must contain a trials list')
    trials = plan.get('trials')
    if not isinstance(trials, list):
        raise ValueError('trial plan must contain a trials list')
    index = index_sources(sources)
    seen = set()
    occupied = []
    built = []
    for trial in trials:
        if not isinstance(trial, dict):
            raise ValueError('trial entries must be objects')
        key = trial.get('material_region_id')
        if key not in by_id or key in seen:
            raise ValueError('trial needs a unique assigned material_region_id')
        seen.add(key)
        row = by_id[key]
        if trial.get('artwork_bbox') != row['artwork_bbox']:
            raise ValueError('trial must cover its declared reference region, not an easy corner')
        bounds = _box(row['artwork_bbox'], canvas)
        width, height = bounds[2]-bounds[0], bounds[3]-bounds[1]
        size = (width, height)
        target = (_mask({'mask': row['target_mask']}, size)
                  if row.get('target_mask') else np.ones((height, width), bool))
        if row.get('target_mask'):
            ys, xs = np.where(target)
            if (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) != (0, 0, width-1, height-1):
                raise ValueError('target_mask must tightly fill the declared artwork_bbox extent, not select an easy corner')
        pieces = trial.get('pieces')
        if not isinstance(pieces, list) or not pieces:
            raise ValueError('trial needs actual source cuts')
        raw_trial = Image.new('RGBA', size)
        graded_trial = Image.new('RGBA', size)
        covered = np.zeros((height, width), bool)
        records = []
        ids, zs = set(), set()
        focus_present = False
        for piece in pieces:
            if (not isinstance(piece, dict) or not isinstance(piece.get('id'), str) or not piece['id'].strip()
                    or piece['id'] in ids or type(piece.get('z')) is not int or piece['z'] in zs):
                raise ValueError('trial pieces need unique ids and integer z order')
            ids.add(piece['id']); zs.add(piece['z'])
        for piece in sorted(pieces, key=lambda p: p['z']):
            crop = piece.get('source_crop_id')
            piece_region = piece.get('material_region_id', key)
            if (not isinstance(piece_region, str) or piece_region not in assignments
                    or crop != assignments[piece_region] or crop not in index):
                raise ValueError('trial cut cannot replace its assigned source')
            if piece_region == key:
                focus_present = True
            cut = _mask(piece, size)
            affine = piece.get('source_from_local_affine')
            if (not isinstance(affine, list) or len(affine) != 6
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in affine)):
                raise ValueError('trial cut needs a finite source_from_local_affine')
            footprint = conservative_footprint(index[crop], cut, affine, SAMPLING)
            for previous_id, previous in occupied:
                if footprints_overlap(footprint, previous):
                    raise ValueError('trial physical source area reused: '+previous_id+' / '+key+':'+piece['id'])
            occupied.append((key+':'+piece['id'], footprint))
            raw = sample_source(index[crop]['_image'], size, affine, SAMPLING)
            graded, profile, diagnostics = _grading(raw, cut, piece.get('grading', {}))
            alpha = Image.fromarray(np.uint8(cut)*255)
            for canvas_image, rgb_image in ((raw_trial, raw), (graded_trial, graded)):
                rgba = rgb_image.convert('RGBA'); rgba.putalpha(alpha)
                canvas_image.alpha_composite(rgba)
            covered |= cut
            records.append({'id': piece['id'], 'material_region_id': piece_region,
                            'source_crop_id': crop,
                            'source': asset(sources[crop]['path']),
                            'original': asset(sources[crop]['original_path']),
                            'source_from_local_affine': affine, 'z': piece['z'],
                            'native_density': native_density(index[crop], affine),
                            'footprint': _footprint_binding(footprint),
                            'grading_profile': profile, 'grading_diagnostics': diagnostics,
                            '_raw': raw, '_graded': graded, '_mask': cut,
                            '_context': index[crop]['_image']})
        if not focus_present:
            raise ValueError('trial focus must contain a cut from its own assigned material region')
        if np.any(target & ~covered):
            raise ValueError('trial cuts do not cover the declared target region')
        built.append({'material_region_id': key, 'artwork_bbox': row['artwork_bbox'],
                      'delivery_size': list(size), 'target_pixels': int(target.sum()),
                      'coverage_fraction': 1., 'pieces': records,
                      '_target_mask': target, '_reference': delivered.crop(bounds),
                      '_raw_trial': raw_trial, '_graded_trial': graded_trial})
    return built, sorted(required-seen)


def _public(value):
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if not k.startswith('_')}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return value


def _freeze_masks(value, output):
    """Copy mask pixels; subsequent validation never trusts mutable inputs."""
    if isinstance(value, dict):
        result = {}
        for key, row in value.items():
            if key in ('mask', 'target_mask'):
                source = _checked(row)
                target = output / ('mask-'+sha256(source)+source.suffix.lower())
                if not target.exists():
                    target.write_bytes(source.read_bytes())
                result[key] = asset(target)
            else:
                result[key] = _freeze_masks(row, output)
        return result
    if isinstance(value, list):
        return [_freeze_masks(row, output) for row in value]
    return copy.deepcopy(value)


def _source_context(piece):
    """The actual source overview, with this physical cut's outline."""
    context = piece['_context'].copy()
    matrix = np.asarray(piece['source_from_local_affine']).reshape(2, 3)
    contours, _ = cv2.findContours(np.uint8(piece['_mask']), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    draw = ImageDraw.Draw(context)
    for contour in contours:
        xy = np.c_[contour[:, 0, :], np.ones(len(contour))] @ matrix.T
        if len(xy) > 1:
            draw.line([tuple(point) for point in np.vstack([xy, xy[:1]])], fill=(255, 90, 0), width=2)
    context.thumbnail((800, 600))
    return context


def _comparison(trial):
    """Build the same-scale panel inspected by the reviewer."""
    width, height = trial['delivery_size']
    sheet = Image.new('RGB', (width*3+32, height+28), '#f2eee6')
    draw = ImageDraw.Draw(sheet)
    for j, (label, name) in enumerate((('REFERENCE', 'reference'),
                                     ('ACTUAL SOURCE CUTS', 'raw_trial'),
                                     ('BOUNDED GRADED TRIAL', 'graded_trial'))):
        x = j*(width+16)
        draw.text((x, 0), label, fill='black')
        image = trial['_'+name]
        sheet.paste(image, (x, 28), image if image.mode == 'RGBA' else None)
    return sheet


def render_trials(root, item, source_ledger, regions, trials_path, output_dir):
    """Freeze and render adopted local trials; missing groups stay unqualified."""
    plan = read(trials_path) if trials_path else {'trials': []}
    built, missing = _build(item, source_ledger, regions, plan)
    output = Path(output_dir).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError('use a fresh reference trial output directory')
    output.mkdir(parents=True, exist_ok=True)
    frozen = _freeze_masks({'regions': regions, 'plan': plan}, output)
    write(output/'trial-plan.json', frozen)
    rows = []
    for i, trial in enumerate(built, 1):
        directory = output/f'trial-{i}'
        directory.mkdir()
        row = _public(trial)
        for name in ('reference', 'raw_trial', 'graded_trial', 'target_mask'):
            target = directory/(name+'.png')
            image = trial['_'+name]
            if name == 'target_mask':
                image = Image.fromarray(np.uint8(image)*255)
            image.save(target)
            row[name] = asset(target)
        for j, piece in enumerate(trial['pieces'], 1):
            record = row['pieces'][j-1]
            for name in ('raw', 'graded', 'mask'):
                target = directory/f'cut-{j}-{name}.png'
                image = piece['_'+name]
                if name == 'mask':
                    image = Image.fromarray(np.uint8(image)*255)
                image.save(target)
                record[name] = asset(target)
            # This is explicitly a context overview; the sampled native pixels
            # above, not this thumbnail, establish final-size texture evidence.
            target = directory/f'cut-{j}-source-context.png'
            _source_context(piece).save(target); record['source_context'] = asset(target)
        target = directory/'comparison.png'
        _comparison(trial).save(target); row['comparison'] = asset(target)
        rows.append(row)
    record = {'version': 1, 'artwork': item['image'], 'source_ledger': source_ledger,
              'brief': item['request']['composition_contract']['brief'],
              'trial_plan': asset(output/'trial-plan.json'), 'trials': rows,
              'missing_trial_groups': missing,
              'note': 'Focused source-pixel feasibility evidence, not whole-picture allocation or final assembly approval.'}
    write(output/'reference-trials.json', record)
    return asset(output/'reference-trials.json')


def _assert_image(image, row):
    with Image.open(_checked(row)) as expected:
        if expected.mode != image.mode or expected.size != image.size or not np.array_equal(np.asarray(expected), np.asarray(image)):
            raise ValueError('reference trial pixels differ from real-source replay')


def validate_trials(item, source_ledger, regions, trial_evidence, observations=None):
    """Replay evidence and return completeness; visual PASS remains Agent-owned."""
    record = read(_checked(trial_evidence))
    if (record.get('version') != 1 or record.get('artwork') != item['image']
            or record.get('source_ledger') != source_ledger
            or record.get('brief') != item['request']['composition_contract']['brief']):
        raise ValueError('reference trial evidence belongs to another attempt')
    frozen = read(_checked(record['trial_plan']))
    # Compare actual region content while allowing frozen copies of mask paths.
    def bindings(value):
        if isinstance(value, dict):
            return {key: (row.get('sha256') if key in ('mask', 'target_mask') and isinstance(row, dict)
                          else bindings(row)) for key, row in value.items()}
        if isinstance(value, list):
            return [bindings(row) for row in value]
        return value
    if bindings(frozen['regions']) != bindings(regions):
        raise ValueError('reference trial risk/target regions changed')
    built, missing = _build(item, source_ledger, frozen['regions'], frozen['plan'])
    if record.get('missing_trial_groups') != missing or len(record.get('trials', [])) != len(built):
        raise ValueError('reference trial coverage changed')
    for trial, row in zip(built, record['trials']):
        expected = _public(trial)
        for key, value in expected.items():
            if key != 'pieces' and row.get(key) != value:
                raise ValueError('reference trial record differs from replay: '+key)
        if len(row.get('pieces', [])) != len(trial['pieces']):
            raise ValueError('reference trial cut count changed')
        for name in ('reference', 'raw_trial', 'graded_trial'):
            _assert_image(trial['_'+name], row[name])
        _assert_image(Image.fromarray(np.uint8(trial['_target_mask'])*255), row['target_mask'])
        _assert_image(_comparison(trial), row['comparison'])
        for piece, saved in zip(trial['pieces'], row['pieces']):
            for key, value in _public(piece).items():
                if saved.get(key) != value:
                    raise ValueError('reference trial cut binding differs from replay: '+key)
            for name in ('raw', 'graded'):
                _assert_image(piece['_'+name], saved[name])
            _assert_image(Image.fromarray(np.uint8(piece['_mask'])*255), saved['mask'])
            _assert_image(_source_context(piece), saved['source_context'])
    if observations is not None:
        names = {row['group']: _region_id(row) for row in regions}
        by_group = {row.get('material_region_id', names.get(row.get('group'), row.get('group'))): row
                    for row in observations}
        for trial in built:
            observation = by_group.get(trial['material_region_id'], {})
            if observation.get('status') == 'pass' and (
                    observation.get('trial_inspected') is not True
                    or not isinstance(observation.get('trial_observation'), str)
                    or not observation['trial_observation'].strip()):
                raise ValueError('passing source group requires actual trial inspection and observation')
    return not missing
