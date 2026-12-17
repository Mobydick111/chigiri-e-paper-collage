"""Expand visual intentions into ordinary, independently bound paper searches."""
import math
import numpy as np

from source_bindings import required_sources, search_role


def _ids(values, name):
    if (not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(name + ' must be a list of unique string IDs')
    return values


def windows(role):
    result = role.get('motif_windows', [])
    if not isinstance(result, list) or len(result) > 8:
        raise ValueError('provide at most eight motif_windows per paper')
    for row in result:
        box = row.get('box') if isinstance(row, dict) else None
        if (not isinstance(box, list) or len(box) != 4
                or not all(type(n) in (int, float) and math.isfinite(n) for n in box)
                or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)
                or row.get('source_crop_id') not in role.get('source_crop_ids', [])
                or not isinstance(row.get('reason'), str) or not row['reason'].strip()):
            raise ValueError('motif_windows need an allowed source, normalized box and visual reason')
    return result


def expand(roles, pieces, inherited, sources):
    by_id = {str(p['id']): p for p in pieces}
    groups = roles.get('material_groups', {})
    if not isinstance(groups, dict):
        raise ValueError('material_groups must be keyed by group ID')
    membership, accents, overrides = {}, [], roles.get('pieces', {})
    for name, group in groups.items():
        members = _ids(group.get('piece_ids'), 'piece_ids')
        special = _ids(group.get('accent_piece_ids', []), 'accent_piece_ids')
        main = _ids(group.get('primary_source_crop_ids', []), 'primary_source_crop_ids')
        backup = _ids(group.get('backup_source_crop_ids', []), 'backup_source_crop_ids')
        if (not name.strip() or not members or set(members)-by_id.keys()
                or set(special)-set(members) or set(members) & membership.keys()):
            raise ValueError('each material group needs distinct known members and contained accents')
        if set(main) & set(backup) or set(main+backup)-sources.keys():
            raise ValueError('group primary and backup sources must be distinct known crop IDs')
        if not isinstance(group.get('reason'), str) or not group['reason'].strip():
            raise ValueError('record the visual intention of each material group')
        if {'source_crop_ids', 'preferred_source_crop_ids'} & group.get('role', {}).keys():
            raise ValueError('use primary and backup crop IDs for group sources')
        membership.update(dict.fromkeys(members, name))
        accents.extend(special)
    if set(overrides) - by_id.keys():
        raise ValueError('unknown piece in material roles')
    from material_framing import validate
    expanded = {}
    for key, piece in by_id.items():
        group = groups.get(membership.get(key), {})
        parent = inherited.get(key, {})
        override = overrides.get(key, {})
        settings = dict(group.get('role', {}))
        main = group.get('primary_source_crop_ids', [])
        preferred = main + group.get('backup_source_crop_ids', [])
        hard = required_sources(piece, parent)
        if preferred:
            allowed = override.get('source_crop_ids', hard or preferred)
            settings['source_crop_ids'] = allowed
            settings['preferred_source_crop_ids'] = [k for k in main if k in allowed]
        if 'motif_windows' in settings and 'motif_windows' not in override:
            allowed = override.get('source_crop_ids', settings.get('source_crop_ids', hard or []))
            settings['motif_windows'] = [w for w in settings['motif_windows'] if w['source_crop_id'] in allowed]
        role = search_role(piece, {**settings, **override}, parent)
        windows(role)
        validate(role)
        expanded[key] = role
    focus = roles.get('trial_focus', {})
    if 'group_id' in focus and focus['group_id'] not in groups:
        raise ValueError('unknown trial focus group')
    members = groups.get(focus.get('group_id'), {}).get('piece_ids')
    ids = _ids(focus.get('piece_ids', members or accents or
                         [k for k, role in expanded.items() if role.get('motif_windows')]), 'trial focus')
    if set(ids)-set(members or by_id):
        raise ValueError('trial focus must name existing members')
    if not ids and groups:
        ids = next(iter(groups.values()))['piece_ids']
    directed = [k for k, role in expanded.items() if role.get('frames')]
    if directed and not focus:
        ids = directed
    return expanded, dict(directed_piece_ids=directed, material_groups=groups, focus_piece_ids=ids,
                          accent_piece_ids=accents, membership=membership)


def motif_translations(marked, crop_id, size, center, linear):
    for i, row in enumerate(marked):
        if row['source_crop_id'] == crop_id:
            a, b, c, d = row['box']
            x, y = np.array([(a+c)/2, (b+d)/2])*size - linear @ center
            yield float(x), float(y), -2-i


def coverage(marked, crop_id, size, matrix, visible):
    """Estimate the fraction of each marked source rectangle visible in the cut."""
    best, hit = 0., None
    for i, row in enumerate(marked):
        if row['source_crop_id'] != crop_id:
            continue
        a, b, c, d = row['box']
        v = (np.arange(9)+.5)/9
        grid = np.stack(np.meshgrid(a+(c-a)*v, b+(d-b)*v), axis=-1).reshape(-1, 2)
        xy = (grid*size - matrix[:, 2]) @ np.linalg.inv(matrix[:, :2]).T
        x, y = np.floor(xy).astype(int).T
        valid = (x >= 0) & (x < visible.shape[1]) & (y >= 0) & (y < visible.shape[0])
        fraction = float(visible[y[valid], x[valid]].sum()/len(grid))
        if fraction > best:
            best, hit = fraction, i
    return dict(motif_coverage=best, motif_window=hit)


def review_reasons(plan, grouping, selected, visible, changed=(), wider=()):
    flags = {}
    areas = {k:np.count_nonzero(v) for k,v in visible.items()}
    total = sum(areas.values())
    critical = {str(k) for f in plan.get('critical_features', []) for k in f.get('ids', [])}
    critical.update(str(p['id']) for p in plan.get('pieces',[]) if p.get('identity') or p.get('protected'))
    for key, row in selected.items():
        reasons = []
        if key in grouping.get('focus_piece_ids', []) and key not in grouping.get('membership', {}):
            reasons.append('focus')
        for label, keys in [('critical', critical), ('accent', grouping.get('accent_piece_ids', [])),
                            ('local revision', changed), ('compare wider photo', wider)]:
            if key in keys:
                reasons.append(label)
        if areas[key] >= total*.1:
            reasons.append('large visible area')
        features, role = row.get('features', {}), row.get('role', {})
        if row.get('agent_frame'):
            reasons.append('Agent framing')
        photo = role.get('texture_class') == 'photo'
        if features.get('photo_colour_risk',0.) > 1.:
            reasons.append('check photo colour and local marks')
        if features.get('largest_lightness_island',0.) > .1:
            reasons.append('inspect local lightness contrast')
        if photo and features.get('visible_source_fraction',1.) < .0001:
            reasons.append('inspect small visible photo window')
        if (features.get('fine_to_structure_ratio', 0) > role.get('fine_to_structure_max', 1.5 if photo else math.inf)
                or features.get('structure_contrast', math.inf) < role.get('structure_contrast_range', [2 if photo else 0])[0]
                or row.get('grading_diagnostics', {}).get('texture_ratio', 1) is None):
            reasons.append('check clarity')
        if row.get('motif_coverage', 0) > 0:
            reasons.append('marked motif')
        if reasons:
            flags[key] = reasons
    return flags


def expand_evidence(decision, grouping, flags):
    """Only share a stated reason; each paper still needs an explicit exact ID."""
    for key, item in decision['pieces'].items():
        if isinstance(item.get('evidence'), str) and item['evidence'].strip():
            continue
        group = grouping.get('membership', {}).get(key)
        shared = decision.get('group_evidence', {}).get(group)
        if not group or not isinstance(shared, str) or not shared.strip() or key in flags:
            raise ValueError(f'{key}: describe the located visual reason for this choice')
        item.update(evidence=shared, evidence_group=group)
