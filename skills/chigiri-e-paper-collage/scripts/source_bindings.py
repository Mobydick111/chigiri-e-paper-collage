"""Assigned paper sources survive searches, splits and repair rounds."""


def required_sources(*rows, explicit_role=None):
    limits = []
    for row in rows:
        if row.get('required_source_crop_ids') is not None:
            limits.append(row['required_source_crop_ids'])
        if row.get('source_constraint') == 'required' and not row.get('source_crop_id'):
            raise ValueError('required parent source constraint has no source_crop_id')
        if row.get('source_crop_id'):
            limits.append([row['source_crop_id']])
    if explicit_role is not None and 'source_crop_ids' in explicit_role:
        limits.append(explicit_role['source_crop_ids'])
    required = None
    for values in limits:
        if (not isinstance(values, list) or not values
                or any(not isinstance(x, str) or not x.strip() for x in values)):
            raise ValueError('required source constraints need a nonempty list of source crop IDs')
        required = set(values) if required is None else required & set(values)
    if required is not None and not required:
        raise ValueError('inherited required source constraints conflict; assigned paper source cannot change')
    return sorted(required) if required is not None else None


def search_role(piece, override, inherited=None):
    hard = required_sources(piece, inherited or {})
    role = dict(preferred_source_crop_ids=piece.get('preferred_source_crop_ids', []))
    if hard is not None:
        role['source_crop_ids'] = hard
    role.update(override)
    if hard is not None and (not role.get('source_crop_ids') or not set(role['source_crop_ids']) <= set(hard)):
        raise ValueError('piece role cannot broaden an inherited required source constraint: '+str(piece['id']))
    return role


def preserve_brief_sources(before, after, *, preserve_targets=False):
    old_crops = {r['id']: r for r in before.get('source_crops', [])}
    new_crops = {r['id']: r for r in after.get('source_crops', [])}
    new_regions = {r['id']: r for r in after.get('material_regions', [])}
    for old in before.get('material_regions', []):
        crop = old.get('source_crop_id')
        if not crop:
            continue
        new = new_regions.get(old['id'], {})
        if preserve_targets and new.get('target_region')!=old.get('target_region'):
            raise ValueError('repair cannot rename or transfer an assigned material target: '+old['id'])
        if (new.get('source_crop_id') != crop or crop not in new_crops
                or new_crops[crop]['source_id'] != old_crops[crop]['source_id']):
            raise ValueError('repair cannot replace or remove an assigned material source: '+old['id'])
