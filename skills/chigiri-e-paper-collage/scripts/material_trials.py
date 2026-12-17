"""Compare actual stock-safe proposals before paper finishing or approval."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from assembly_core import asset
from delivery_framing import place
from material_candidates import _checked_asset
from source_workflow import read_json as read


def _focus_box(keys, visible, size):
    xs, ys = [], []
    for key in keys:
        y, x = np.where(visible[key])
        xs.extend([int(x.min()), int(x.max())+1])
        ys.extend([int(y.min()), int(y.max())+1])
    pad = max(6, round(max(max(xs)-min(xs), max(ys)-min(ys))*.12))
    return [max(0, min(xs)-pad), max(0, min(ys)-pad),
            min(size[0], max(xs)+pad), min(size[1], max(ys)+pad)]


def _thumbnail(canvas, mask, paper, framing):
    scale = 640/max(framing['canvas'])
    size = tuple(round(n*scale) for n in framing['canvas'])
    left, top, right, bottom = [round(n*scale) for n in framing['placement']['delivery_bounds']]
    src = framing['placement']['subject_bounds']
    dest = (max(1, right-left), max(1, bottom-top))
    background = paper.resize(size, Image.Resampling.LANCZOS)
    subject = canvas.crop(src).convert('RGBA')
    subject.putalpha(mask.crop(src))
    layer = subject.resize(dest, Image.Resampling.LANCZOS)
    background.paste(layer, (left, top), layer)
    return background


def _patch(baseline, selected, changed, visible, boxes, roi):
    """Reuse the background and unchanged pixels. Decode only substitutions."""
    patch = baseline.crop(roi)
    for key in changed:
        a, b, c, d = boxes[key]
        mask = Image.fromarray(np.uint8(visible[key][b:d, a:c])*255)
        with Image.open(_checked_asset(selected[key]['evidence']['graded'])) as graded:
            if graded.size != mask.size:
                raise ValueError('trial crop differs from its reviewed mask')
            patch.paste(graded, (a-roi[0], b-roi[1]), mask)
    return patch


def board(out, root, plan, grouping, alternatives, canvas, boxes, visible, previous, parent=None):
    focus = grouping.get('focus_piece_ids', [])
    if not focus or not alternatives:
        return {}
    run = read(root/'run.json')
    framing = place({}, plan, run['orientation'])
    region = _focus_box(focus, visible, plan['canvas'])
    support = run['support_background']
    options, variants = [], []
    base = alternatives[0]['selected']
    if parent:
        original = read(_checked_asset(parent['preview']))
        options.append(dict(id='A', baseline_report=parent['report'], candidate_ids=parent['candidate_ids'],
                            canvas_image=original['canvas_image'], changed_piece_ids=[],
                            sources={k:original['pieces'][k]['source_crop_id'] for k in focus if k in original['pieces']}))
    for variant in alternatives[:3-len(options)]:
        selected = variant['selected']
        changed = sorted(k for k in selected if selected[k]['id'] != base[k]['id'])
        if set(changed)-set(focus):
            raise ValueError('trial moved a paper outside its focus')
        changed_from_original = sorted(set(changed) | set(parent['changed_piece_ids'] if parent else []))
        options.append(dict(id='ABC'[len(options)], candidate_ids={k:v['id'] for k,v in selected.items()},
                            changed_piece_ids=changed_from_original,
                            sources={k:selected[k]['source_crop_id'] for k in focus},
                            grade_fit={k:selected[k]['grade_fit'] for k in focus},
                            graded={k:selected[k]['evidence']['graded']['sha256'] for k in focus}))
        variants.append((selected, changed))
    binding = dict(version=2, options=options, framing=framing, region=region, focus=focus,
                   support=support['sha256'], canvas=canvas['sha256'], mask=plan['subject_mask_sha256'],
                   parent_mask=parent['mask']['sha256'] if parent else None)
    for item in previous:
        try:
            record = read(_checked_asset(item))
            if record.get('trial_binding') == binding:
                _checked_asset(record['trial_board'])
                return dict(trial_binding=binding, trial_board=record['trial_board'])
        except (OSError, ValueError, KeyError):
            continue
    with Image.open(_checked_asset(canvas)) as image, Image.open(plan['subject_mask']) as matte, \
            Image.open(_checked_asset(support)) as backing:
        mask, paper = matte.convert('L'), backing.convert('RGB')
        whole = _thumbnail(image, mask, paper, framing)
        views = []
        if parent:
            with Image.open(_checked_asset(options[0]['canvas_image'])) as old, \
                    Image.open(_checked_asset(parent['mask'])) as old_mask:
                views.append((_thumbnail(old, old_mask.convert('L'), paper, framing), old.crop(region)))
        placement = framing['placement']
        factor = 640/max(framing['canvas'])
        tx, ty = placement['translation_pixels']
        for selected, changed in variants:
            detail = _patch(image, selected, changed, visible, boxes, region)
            thumb = whole.copy()
            if changed:
                # Project the same local patch into the common delivery frame.
                l,t,r,b = [round((n*placement['scale'] + offset)*factor)
                           for n,offset in zip(region, (tx, ty, tx, ty))]
                # Add only the difference. Replacing a rescaled rectangle would
                # also shift unchanged neighbours by a fraction of a pixel.
                size = (max(1,r-l), max(1,b-t))
                delta = (np.asarray(detail.resize(size, Image.Resampling.LANCZOS), dtype=np.int16)
                         - np.asarray(image.crop(region).resize(size, Image.Resampling.LANCZOS)))
                existing = np.asarray(whole.crop((l,t,l+size[0],t+size[1])))
                thumb.paste(Image.fromarray(np.uint8(np.clip(existing+delta,0,255))), (l,t))
            views.append((thumb, detail))
    width, height = whole.size
    zoom = min(width/views[0][1].width, 360/views[0][1].height)
    detail_size = tuple(max(1, round(n*zoom)) for n in views[0][1].size)
    sheet = Image.new('RGB', ((width+8)*len(views)-8, height+detail_size[1]+46), '#ece9e3')
    draw = ImageDraw.Draw(sheet)
    for i, (thumb, detail) in enumerate(views):
        x = i*(width+8)
        count = len(options[i]['changed_piece_ids'])
        label = options[i]['id'] + ('   |   baseline' if not count else f'   |   {count} changed')
        draw.text((x+10, 10), label, fill='#272420')
        sheet.paste(thumb, (x, 36))
        sheet.paste(detail.resize(detail_size, Image.Resampling.LANCZOS),
                    (x+(width-detail_size[0])//2, height+46))
    path = Path(out)/'material-trials.png'
    sheet.save(path, compress_level=1)
    return dict(trial_binding=binding, trial_board=asset(path))
