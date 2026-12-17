"""A reversible, material-led alternative to one already reviewed v2 partition."""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from assembly_core import asset
from geometry_revision import _checked, _geometry_digest, _labels
from material_candidates import _checked_asset, index_candidate_ids, FOOTPRINT_RULE
from outline_workflow import build, _enclosed_background
from source_workflow import read_json as read, write_json as write


def _box(mask):
    return Image.fromarray(np.uint8(mask > 0)).getbbox()


def _near(mask, radius):
    return cv2.dilate(np.uint8(mask), np.ones((2*radius+1,)*2, np.uint8)) > 0


def _components(mask):
    return cv2.connectedComponents(np.uint8(mask), connectivity=4)[0]-1


def _holes(labels):
    background, ids = _enclosed_background(labels)
    return np.isin(background, ids)


def _check_delta(before, after, outline, revision, designated):
    if before.shape != after.shape or not np.any(before != after):
        raise ValueError('local revision needs changed labels on the exact reference canvas')
    rows = {int(r['id']): r for r in outline['regions']}
    key = int(revision['piece_id'])
    mode = revision.get('operation')
    delta = before != after
    changed = set(map(int, np.unique(np.r_[before[delta], after[delta]])))
    if key not in rows or key not in changed:
        raise ValueError('revision must change the named existing paper')
    x0,y0,x1,y1 = _box(before)
    span = max(x1-x0, y1-y0)
    l,t,r,b = _box(delta)
    if max(r-l, b-t) > max(8, span*.35) or delta.sum() > .08*np.count_nonzero(before):
        raise ValueError('revision exceeds a local detail; preserve overall composition')
    if _box(after) != (x0,y0,x1,y1):
        raise ValueError('preserve original framing and subject bounds')
    protected = {k for k,v in rows.items() if v.get('identity') or v.get('protected')}
    if designated and not protected:
        raise ValueError('mark identity and colour landmarks in the original designated reference outline')
    if changed & protected:
        raise ValueError('preserve identity, expression and colour landmarks')
    if mode == 'split':
        child = revision['child']
        new = child['id']
        if (type(new) is not int or not 0 < new <= 65535 or new in rows or changed != {key,new}
                or np.any(before[delta] != key) or np.any(after[delta] != new)
                or not isinstance(child.get('description'), str) or not child['description'].strip()
                or _components(after == new) != 1):
            raise ValueError('split one connected child from one parent with the same exact union')
        for row in rows.values():
            if row['z'] > rows[key]['z']:
                row['z'] += 1
        outline['regions'].append(dict(rows[key], id=new, z=rows[key]['z']+1,
                                       description=child['description']))
    elif mode == 'seam':
        if len(changed) != 2 or not changed <= rows.keys():
            raise ValueError('only one internal seam between existing neighbours may move')
        other, = changed-{key}
        a, z = before == key, before == other
        contact = cv2.dilate(np.uint8(a), cv2.getStructuringElement(cv2.MORPH_CROSS,(3,3))) > 0
        if not (contact & z).any() or np.any(delta & ~_near(contact & z, max(2, round(span*.025)))):
            raise ValueError('limit the edit to a narrow strip of the existing shared seam')
    elif mode == 'detail':
        a,z = before == key, after == key
        if changed != {0,key} or rows[key].get('secondary_detail') is not True:
            raise ValueError('only a predeclared independent secondary detail may change its outline')
        if (_components(a) != 1 or _components(z) != 1 or
                any(np.any(_near(mask,1) & (labels > 0) & ~mask) for mask,labels in [(a,before),(z,after)])
                or max(a.sum(),z.sum()) > .03*np.count_nonzero(before)
                or (a&z).sum() < .7*max(a.sum(),z.sum())
                or not np.array_equal(_holes(before), _holes(after))):
            raise ValueError('keep the small detail isolated, anchored and intact, preserving true holes')
        for mask in (a,z):
            u,v,w,h = _box(mask)
            if max(w-u,h-v) > .2*span:
                raise ValueError('never adjust a major silhouette')
    else:
        raise ValueError('local operation must be split, seam or detail')
    for k in changed & rows.keys():
        if _components(before == k) != _components(after == k):
            raise ValueError('preserve connected paper identities')
    for feature in outline['critical_features']:
        if any(delta[int(y),int(x)] for x,y in feature.get('points', [])):
            raise ValueError('preserve exact critical anchor ownership')
        a,b,c,d = feature['bbox']
        if not delta[b:d,a:c].any():
            continue
        if feature['kind'] == 'hole' or feature.get('identity') or feature.get('protected'):
            raise ValueError('do not touch protected features or true holes')
        if mode == 'detail' and feature['kind'] == 'connection':
            raise ValueError('never change a connecting silhouette')
        if mode == 'split' and key in map(int,feature['ids']):
            feature['ids'] = [k for k in [*feature['ids'], new] if np.any(after[b:d,a:c] == int(k))]
    return key


def _baseline(root, run, spec):
    from album_workflow import check_geometry
    report = read(_checked_asset(spec))
    if report.get('footprint_rule') != FOOTPRINT_RULE or not report.get('selection_preview'):
        raise ValueError('first inspect a complete legal trial on the original masks')
    path = _checked_asset(report['inputs']['piece_plan'])
    plan = read(path)
    check_geometry(run, plan, path, production=True)
    if plan['reference'] != asset(root/'reference-approved.png'):
        raise ValueError('trial belongs to another approved artwork')
    preview = read(_checked_asset(report['selection_preview']))
    _checked_asset(preview['canvas_image'])
    allocation = read(_checked_asset(report['allocation_precheck']))
    ids = allocation['candidate_ids']
    if (not ids or allocation['status'] != 'NEEDS_VISUAL_REVIEW'
            or allocation['proposals'] != report['proposals']
            or ids != {k:v['id'] for k,v in preview['pieces'].items()}):
        raise ValueError('baseline needs a complete bound legal allocation')
    return report, plan, ids


def stage(root, run, parent_path, revision_path, output_dir):
    if run.get('reference_import'):
        raise ValueError('direct reference mode preserves the exact approved contours')
    if not run.get('locked_geometry') or run.get('material_lock'):
        raise ValueError('local revision is available only after mask review and before material selection')
    parent_path, revision_path = Path(parent_path).resolve(), Path(revision_path).resolve()
    out = Path(output_dir).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a new local comparison folder')
    if asset(parent_path) != run['geometry_plan']:
        raise ValueError('start each local comparison from the reviewed baseline outline')
    revision, outline = read(revision_path), read(parent_path)
    for name in ('motif', 'fit_problem', 'review_evidence'):
        if not isinstance(revision.get(name), str) or not revision[name].strip():
            raise ValueError('record observed material, existing-fit failure and geometry review: '+name)
    report, plan, ids = _baseline(root, run, revision['search_report'])
    before = _labels(_checked(outline['labels'], parent_path.parent))
    after_path = _checked(revision['labels'], revision_path.parent)
    after = _labels(after_path)
    key = _check_delta(before, after, outline, revision,
                       bool(read(root/'generation-request.json').get('subject_original')))
    proposed = read(_checked_asset(report['proposals'][str(key)]))
    role = proposed.get('role', {})
    marker = revision.get('motif_window')
    if type(marker) is not int or not 0 <= marker < len(role.get('motif_windows', [])):
        raise ValueError('try the marked native motif on the original paper first')
    window = role['motif_windows'][marker]
    if not any(c['source_crop_id'] == window['source_crop_id'] for c in proposed['candidates']):
        raise ValueError('inspect an actual original-source candidate before revising geometry')
    for name in ('reference','subject_mask'):
        outline[name] = asset(_checked(outline[name], parent_path.parent))
    out.mkdir(parents=True,exist_ok=True)
    if revision['operation'] == 'detail':
        mask = out/'detail-subject.png'
        Image.fromarray(np.uint8(after>0)*255).save(mask)
        outline['subject_mask'] = asset(mask)
    outline.update(labels=asset(after_path), review=dict(status='PASS', evidence=revision['review_evidence']))
    path = out/'outline-plan.json'
    write(path, outline)
    built = build(path, out, review_images=True)
    candidate = asset(out/'piece-plan.json')
    old = {str(p['id']):p for p in plan['pieces']}
    changed = [str(p['id']) for p in built['pieces'] if any(
        old.get(str(p['id']),{}).get(field) != p[field] for field in ('visible_mask_sha256','full_mask_sha256'))]
    if str(key) not in changed:
        raise ValueError('revision vanished on the working canvas')
    parent = dict(report=revision['search_report'], preview=report['selection_preview'], candidate_ids=ids,
                  mask=dict(path=plan['subject_mask'],sha256=plan['subject_mask_sha256']),
                  changed_piece_ids=changed, window=window, target_ids=[str(key)],
                  revision=asset(revision_path))
    if revision['operation'] == 'split':
        parent['target_ids'].append(str(revision['child']['id']))
    run.pop('trial_geometry',None)
    run['pending_geometry'] = dict(candidate=candidate, parent=parent, images=built['review_images'])
    run['status'] = 'AWAITING_LOCAL_MASK_REVIEW'
    write(root/'run.json',run)
    from thin_structures import REVIEW_HINT
    return dict(status=run['status'], piece_plan=candidate['path'], review_images=built['review_images'],
                affected_piece_ids=changed, next_step=REVIEW_HINT + ' ACCEPT for trials only, or REVISE to discard.')


def validate_branch(branch):
    for item in [branch['candidate'],branch['review'], *branch['images'].values()]:
        _checked_asset(item)
    parent = branch['parent']
    for key in ('report','preview','mask'):
        _checked_asset(parent[key])
    _checked_asset(read(parent['preview']['path'])['canvas_image'])
    path = _checked_asset(parent['revision'])
    _checked(read(path)['labels'],path.parent)


def retained(parent, records):
    report = read(_checked_asset(parent['report']))
    previous = read(_checked_asset(report['inputs']['source_ledger']))
    result = {}
    for key,cid in parent['candidate_ids'].items():
        if key in parent['changed_piece_ids']:
            continue
        rows = read(_checked_asset(report['proposals'][key]))['candidates']
        row = index_candidate_ids(rows)[cid]
        crop = row['source_crop_id']
        if previous[crop] != records.get(crop):
            raise ValueError('unaffected comparison stock changed: '+key)
        for item in row['evidence'].values():
            _checked_asset(item)
        result[key] = row
    return result


def reference_changes(parent, plan):
    """Never sample the former neighbour or backing as the target colour."""
    source = read(_checked_asset(parent['report']))['inputs']['piece_plan']
    before = _labels(_checked_asset(read(_checked_asset(source))['labels']))
    after = _labels(_checked_asset(plan['labels']))
    if len(parent['target_ids']) == 2:
        key, child = map(int,parent['target_ids'])
        after[after == child] = key
    return before != after


def check_choices(parent, picks):
    if any(picks[key]['id'] != cid for key,cid in parent['candidate_ids'].items()
           if key not in parent['changed_piece_ids']):
        raise ValueError('comparison must preserve all unaffected reservations')
    for key in parent['target_ids']:
        row = picks[key]
        index = row.get('motif_window')
        if index is not None and row.get('motif_coverage',0) > 0:
            window = row['role']['motif_windows'][index]
            if all(window[k] == parent['window'][k] for k in ('box','source_crop_id')):
                return
    raise ValueError('local choice must actually show the motivating original motif')
