"""Translate the Agent's crop coordinates into exact, bounded trial cuts."""
import math

import cv2
import numpy as np


def _unit(value, size):
    return (isinstance(value, list) and len(value) == size and
            all(type(x) in (float, int) and math.isfinite(x) and 0 <= x <= 1 for x in value))


def _rect(box):
    if not _unit(box, 4) or box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError('expected normalized [left, top, right, bottom] with positive area')
    return box


def validate(role):
    excluded = role.get('avoid_windows', [])
    if not isinstance(excluded, list):
        raise ValueError('avoid_windows must be a list')
    for window in excluded:
        if not isinstance(window, dict) or window.get('source_crop_id') not in role.get('source_crop_ids', []):
            raise ValueError('avoid_windows need an allowed source')
        _rect(window.get('box'))
    if 'frames' not in role:
        return
    frames = role['frames']
    if not isinstance(frames, list) or not 1 <= len(frames) <= 24 or 'candidate_positions' in role:
        raise ValueError('use 1–24 Agent frames without candidate_positions')
    for frame in frames:
        if not isinstance(frame, dict) or set(frame) - {
                'source_crop_id', 'center', 'at', 'rotation_degrees', 'scales', 'keep', 'reason'}:
            raise ValueError('unknown Agent frame field')
        if frame.get('source_crop_id') not in role.get('source_crop_ids', []):
            raise ValueError('frame must name an allowed source')
        if not isinstance(frame.get('reason'), str) or not frame['reason'].strip():
            raise ValueError('describe the visual reason for each frame')
        if not _unit(frame.get('center'), 2) or not _unit(frame.get('at', [.5, .5]), 2):
            raise ValueError('frame center and at must be normalized coordinate pairs')
        angle = frame.get('rotation_degrees', 0.)
        if type(angle) not in (float, int) or not math.isfinite(angle):
            raise ValueError('frame rotation must be finite')
        scales = frame.get('scales')
        if (not isinstance(scales, list) or not 1 <= len(scales) <= 64 or
                any(type(x) not in (float, int) or not math.isfinite(x) or x <= 0 for x in scales)):
            raise ValueError('frame needs finite positive scales')
        if not isinstance(frame.get('keep', []), list):
            raise ValueError('frame keep must be a list of boxes')
        for box in frame.get('keep', []):
            _rect(box)


def visible_window(box, size, affine, visible):
    """Conservatively cover the projected rectangle, including holes and occlusions."""
    a, b, c, d = box
    corners = np.array([[a,b],[a,d],[c,d],[c,b]]) * size
    xy = (corners - affine[:, 2]) @ np.linalg.inv(affine[:, :2]).T
    if np.any(xy < 0) or np.any(xy >= visible.shape[::-1]):
        return False
    mask = np.zeros(visible.shape, 'uint8')
    cv2.fillConvexPoly(mask, np.floor(xy).astype('int32'), 1)
    return not np.any(mask[~visible])


def excluded(windows, index, footprint):
    """Use actual sampler support in original coordinates across crop aliases."""
    for window in windows:
        entry = index[window['source_crop_id']]
        if entry['_inventory_identity'] != footprint['identity']:
            continue
        x, y, w, h = entry['source']['source_bbox']
        iw, ih = entry['_inventory_size']
        origin = np.rint([x*iw, y*ih])
        extent = np.maximum(1, np.rint([w*iw, h*ih]))
        left, top, right, bottom = footprint['bbox']
        a, b, c, d = window['box']
        lo = np.floor(origin+[a,b]*extent).astype(int)
        hi = np.ceil(origin+[c,d]*extent).astype(int)
        x0, y0 = max(left, lo[0]), max(top, lo[1])
        x1, y1 = min(right, hi[0]), min(bottom, hi[1])
        if x0 < x1 and y0 < y1 and footprint['_mask'][y0-top:y1-top, x0-left:x1-left].any():
            return True
    return False


def trials(piece, cut, visible, box, reference, index, role, cfg, grade, stats,
           final_scale, locks, limit):
    """Try a descending finite ladder per framing, never a nearby substitute."""
    import material_candidates as mc
    frames = role['frames']
    budget = cfg.get('max_exact_proposals', 64)
    if len(frames) > limit or sum(len(set(f['scales'])) for f in frames) > budget:
        raise ValueError('raise candidate_limit or max_exact_proposals to inspect all requested frames')
    y, x = np.where(visible)
    lo = np.array([x.min(), y.min()])
    span = np.array([x.max(), y.max()])+1-lo
    stats.update(agent_trials=[], exact_proposals_checked=0, proposal_count=0)
    rows = {}
    for number, frame in enumerate(frames, 1):
        crop = frame['source_crop_id']
        size = np.array(index[crop]['effective_size'])
        center = size * frame['center']
        anchor = lo + span * frame.get('at', [.5, .5])
        angle = frame.get('rotation_degrees', 0.)
        if 'rotations' in cfg and angle not in cfg['rotations']:
            raise ValueError('frame rotation outside allowed rotations')
        rad = math.radians(angle)
        rot = np.array([[math.cos(rad), -math.sin(rad)], [math.sin(rad), math.cos(rad)]])
        allowed = role.get('sampling_scales', cfg.get('scales', frame['scales']))
        if not set(frame['scales']) <= set(allowed):
            raise ValueError('frame scale outside allowed scales')
        for scale in sorted(set(frame['scales']), reverse=True):
            matrix = np.c_[rot*scale, center - (rot*scale) @ anchor]
            trial = dict(frame=number, scale=scale)
            stats['agent_trials'].append(trial)
            stats['proposal_count'] += 1
            if not all(visible_window(rect, size, matrix, visible) for rect in frame.get('keep', [])):
                trial['rejected'] = ['clipped_motif']
                continue
            hint = dict(source_crop_id=crop, scale=scale, rotation_degrees=angle,
                        x=float(matrix[0,2]), y=float(matrix[1,2]))
            diag = {}
            candidates = mc.search_candidates(piece, cut, visible, box, reference, index, role,
                final_scale=final_scale, limit=1, locked_footprints=locks, diagnostics=diag,
                config=dict(cfg, scales=[scale], rotations=[angle]), grading_config=grade,
                positions=[hint], _frame_trial=True)
            rejected = []
            for name, count in diag.items():
                if name.endswith('_rejections') or name in ('locked_conflicts', 'exact_proposals_checked'):
                    stats[name] = stats.get(name, 0) + count
                    if count and name != 'exact_proposals_checked':
                        rejected.append(name)
            if not candidates:
                trial['rejected'] = rejected or ['invalid_source_support']
                continue
            row = candidates[0]
            trial['candidate_id'] = row['id']
            row['agent_frame'] = number
            rows.setdefault(row['id'], row)
            break
    stats['retained_count'] = len(rows)
    return list(rows.values())


def atlas(root, output):
    """Numbered contact sheets, with positions in the registered crop's coordinates."""
    from material_candidates import _checked_asset, index_sources
    from source_workflow import read_json
    from assembly_core import asset
    run = read_json(root/'run.json')
    ledger = run.get('material_sources') or asset(root/'sources.json')
    index = index_sources(read_json(_checked_asset(ledger)), derive_texture=False)
    return indexed_atlas(index, ledger, output)


def indexed_atlas(index, ledger, output):
    """Use the exact registered stock of this search, including on a replay."""
    from pathlib import Path
    from PIL import Image, ImageDraw
    from source_workflow import write_json
    from assembly_core import asset
    out = Path(output).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh folder for the material atlas')
    if not index:
        raise ValueError('register material sources before making an atlas')
    out.mkdir(parents=True, exist_ok=True)
    record = dict(source_ledger=ledger, crops={}, sheets=[])
    for start in range(0, len(index), 9):
        sheet = Image.new('RGB', (1200, 960), '#f7f5ee')
        draw = ImageDraw.Draw(sheet)
        for j, key in enumerate(list(index)[start:start+9]):
            im = index[key]['_image'].copy()
            im.thumbnail((370, 270), Image.Resampling.LANCZOS)
            x, y = 400*(j%3)+15, 320*(j//3)+30
            sheet.paste(im, (x, y))
            label = key.encode('ascii', 'replace').decode()
            draw.text((x, y-22), f'{start+j+1:02d}  {label}', fill='#203a32')
            for i in range(11):
                dx, dy = round(i*im.width/10), round(i*im.height/10)
                draw.line((x+dx, y-4, x+dx, y-1), fill='#9c4930')
                draw.line((x-4, y+dy, x-1, y+dy), fill='#9c4930')
            record['crops'][key] = dict(number=start+j+1, sheet=len(record['sheets']),
                xywh=[x,y,im.width,im.height], size=index[key]['effective_size'],
                native=index[key]['source']['path'])
        path = out/f'sources-{start//9+1}.jpg'
        sheet.save(path, quality=93)
        record['sheets'].append(asset(path))
    write_json(out/'atlas.json', record)
    return dict(atlas=str(out/'atlas.json'), sheets=record['sheets'])


def comparisons(out, canvas, proposals, selected, visible, boxes):
    """One sheet per directed cut, including the surrounding art and blocking IDs."""
    from PIL import Image, ImageDraw
    from assembly_core import asset
    from material_candidates import _checked_asset, footprints_overlap
    from material_trials import _patch

    result = {}
    directed = [k for k, row in selected.items() if row.get('agent_frame') and not row.get('locked')]
    if not directed:
        return result
    folder = out/'framing'
    folder.mkdir(exist_ok=True)
    with Image.open(_checked_asset(canvas)) as image:
        for k in directed:
            a,b,c,d = boxes[k]
            margin = max(40, max(c-a,d-b)//3)
            roi = (max(0,a-margin), max(0,b-margin), min(image.width,c+margin), min(image.height,d+margin))
            options = []
            sheet = Image.new('RGB', (990, 248*len(proposals[k])), '#f7f5ee')
            draw = ImageDraw.Draw(sheet)
            for j, row in enumerate(proposals[k]):
                blockers = [i for i,r in selected.items() if i != k and
                            footprints_overlap(row['footprint'], r['footprint'])]
                frame = row['agent_frame']
                options.append(dict(agent_frame=frame, candidate_id=row['id'], blockers=blockers,
                    source_crop_id=row['source_crop_id'], scale=row['scale'],
                    reason=row['role']['frames'][frame-1]['reason']))
                comment = 'blocked by '+','.join(blockers) if blockers else 'free'
                if row['id'] == selected[k]['id']:
                    comment = 'in preview'
                top = j*248
                draw.text((10, top+4), f'#{k}   frame {frame}   {row["scale"]:g}x   {comment}', fill='#263931')
                context = _patch(image, {k:row}, [k], visible, boxes, roi)
                with Image.open(_checked_asset(row['evidence']['source_context'])) as source, \
                        Image.open(_checked_asset(row['evidence']['graded'])) as graded:
                    tile = Image.new('RGB', graded.size, '#e5e2d7')
                    tile.paste(graded, (0,0), Image.fromarray(np.uint8(visible[k][b:d,a:c])*255))
                    for i, part in enumerate((source, tile, context)):
                        part.thumbnail((320, 214), Image.Resampling.LANCZOS)
                        sheet.paste(part, (330*i+(330-part.width)//2, top+24+(214-part.height)//2))
            path = folder/f'{k}.jpg'
            sheet.save(path, quality=94)
            result[k] = dict(sheet=asset(path), options=options)
    return result
