"""Check the Agent's cross-sections against the approved, visible paper labels."""
from pathlib import Path

from PIL import Image

from artistic_reference import checked
from source_workflow import read_json


VISIBLE = ('separate', 'native')
EXEMPT = ('front_only', 'occluded', 'flat', 'absent')
REVIEW_HINT = ('Check thin_structures in review-geometry against both mask views. '
               'For each visible side give front and side [x,y,piece_id] on the working canvas. '
               'Explain any exception. Recheck visible parts by name at selection and final review. '
               'See references/geometry.md#thin-structures.')


def _observed(row):
    observation = row.get('observation') if isinstance(row, dict) else None
    return isinstance(observation, str) and observation.strip(' .。!！\t\n').casefold() not in {
        '', 'pass', 'ok', 'done', 'true', 'n/a', 'none', '已检查', '通过', '无', '不适用'}


def _locked_parts(geometry_review):
    review = read_json(checked(geometry_review))
    if not review.get('thin_structures') or review.get('decision') != 'ACCEPT':
        raise ValueError('missing approved thin_structures review')
    return review['thin_structures']


def _anchor(labels, ids, point, part):
    if not (isinstance(point, list) and len(point) == 3 and all(type(v) is int for v in point)):
        raise ValueError(f'thin_structures {part} needs [x,y,piece_id] for front and side')
    x, y, owner = point
    if (owner <= 0 or owner not in ids or not (0 <= x < labels.width and 0 <= y < labels.height)
            or labels.getpixel((x, y)) != owner):
        raise ValueError(f'thin_structures {part} at ({x},{y}) must belong to visible piece {owner}')
    return owner


def check_masks(run, review, plan, base):
    """Called on ACCEPT only, after the geometry digest verified the label file."""
    parts = review.get('thin_structures')
    if not isinstance(parts, dict) or not parts:
        raise ValueError(REVIEW_HINT)
    for name, row in parts.items():
        if not name.strip() or not _observed(row) or row.get('mode') not in VISIBLE + EXEMPT:
            raise ValueError(f'thin_structures needs a named part, mode and located observation for {name!r}')
        if row['mode'] in EXEMPT and ('front' in row or 'side' in row):
            raise ValueError(f'thin_structures {name} cannot claim visible samples and an exception')
        if row['mode'] == 'absent' and len(parts) != 1:
            raise ValueError('thin_structures absent applies only to a subject without thin parts')
    if run.get('pending_geometry'):
        for name, prior in _locked_parts(run.get('geometry_review')).items():
            mode = parts.get(name, {}).get('mode')
            if prior['mode'] in VISIBLE and (mode not in VISIBLE or
                                             (prior['mode'] == 'separate' and mode != 'separate')):
                raise ValueError(f'local revision must retain thin_structures evidence for {name}')
    visible = {name: row for name, row in parts.items() if row['mode'] in VISIBLE}
    if not visible:
        return
    ids = {int(piece['id']) for piece in plan['pieces']}
    with Image.open(Path(base) / plan['labels']['path']) as labels:
        if list(labels.size) != plan['canvas']:
            raise ValueError('thin_structures requires the working-canvas labels')
        for name, row in visible.items():
            front = _anchor(labels, ids, row.get('front'), name)
            side = _anchor(labels, ids, row.get('side'), name)
            if row['front'][:2] == row['side'][:2]:
                raise ValueError(f'thin_structures {name} needs two distinct sample locations')
            if (front != side) != (row['mode'] == 'separate'):
                raise ValueError(f'thin_structures {name}: separate needs distinct pieces, native needs one')


def check_appearance(geometry_review, review):
    """Revisit the chosen branch's visible parts on trial cuts and the real assembly."""
    decision = review.get('decision')
    if decision not in ('SELECT', 'ACCEPT', 'ACCEPT_WITH_ISSUES'):
        return
    stage = 'on adjacent trial cuts' if decision == 'SELECT' else 'at thumbnail and detail size'
    observations = review.get('thin_structures', {})
    for name, part in _locked_parts(geometry_review).items():
        if part['mode'] in VISIBLE:
            row = observations.get(name) if isinstance(observations, dict) else None
            if not _observed(row) or row.get('status') != 'pass':
                raise ValueError(f'confirm thin_structures {name} {stage} with status pass and a located observation or REVISE')
