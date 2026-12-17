"""Conservative reuse of local judgments, backed by current-pixel replay."""
from __future__ import annotations

import copy
from pathlib import Path
from PIL import Image

from artistic_reference import checked, box
from source_workflow import read_json as read


def _bindings(value):
    """Compare asset contents across fresh run-local copies, not their paths."""
    if isinstance(value, dict):
        if 'path' in value and 'sha256' in value:
            checked(value)
        return {key:_bindings(row) for key,row in value.items() if key not in ('path','original_path')}
    if isinstance(value, list):
        return [_bindings(row) for row in value]
    return value


def _parent(root, run, item):
    if item['request'].get('recognition_repair_of'):
        return None  # The parent failed recognition before material review.
    if item['request'].get('model_operation') != 'edit' or not run.get('continuation'):
        return None
    continuation=read(checked(run['continuation']))
    if continuation.get('mode')!='edit':
        return None
    parent_path=checked(continuation['parent_run']).parent
    parent_items=read(parent_path/'generation-record.json')['attempts']
    if not parent_items or not parent_items[-1].get('review'):
        return None
    parent=parent_items[-1]
    if parent['image']['sha256']!=continuation['image']['sha256']:
        return None  # A final assembly or guide edit cannot inherit artwork approval.
    review=read(checked(parent['review']))
    checked(parent['image'])
    if review.get('image_sha256')!=parent['image']['sha256']:
        raise ValueError('carried parent review belongs to another artwork')
    evidence=read(checked(review['material_evidence']))
    if evidence.get('artwork')!=parent['image'] or evidence.get('source_ledger')!=parent['request']['reference_source_ledger']:
        raise ValueError('carried material evidence belongs to another attempt')
    trials=read(checked(evidence['trials']))
    if (trials.get('artwork')!=parent['image'] or trials.get('source_ledger')!=evidence['source_ledger']
            or trials.get('brief')!=parent['request']['composition_contract']['brief']):
        raise ValueError('carried trial evidence belongs to another attempt')
    frozen=read(checked(trials['trial_plan']))
    return parent,review,evidence,frozen


def candidates(root, run, item):
    context=_parent(root,run,item)
    if context is None:
        return {}
    parent,review,evidence,frozen=context
    old=read(checked(parent['request']['composition_contract']['brief']))
    new=read(checked(item['request']['composition_contract']['brief']))
    # Compare all non-local planning requirements. A dependency graph can relax
    # this later; uncertainty should cause a fresh review, never stale approval.
    local={'material_regions','source_crops','reference_atlases','guide'}
    if {k:v for k,v in old.items() if k not in local}!={k:v for k,v in new.items() if k not in local}:
        return {}
    old_regions={r['id']:r for r in old['material_regions']}
    new_regions={r['id']:r for r in new['material_regions']}
    old_crops={r['id']:r for r in old['source_crops']}
    new_crops={r['id']:r for r in new['source_crops']}
    sources=read(checked(evidence['source_ledger']))
    current_sources=read(checked(item['request']['reference_source_ledger']))
    observations={r['group']:r for r in review['material_regions']}
    trials={r['material_region_id']:r for r in frozen['plan']['trials']}
    trial_rows={r['material_region_id']:r for r in trials.values()}
    canvas=item['request']['composition_contract']['canvas']
    with Image.open(checked(parent['image'])) as im:
        parent_image=im.convert('RGB')
    with Image.open(checked(item['image'])) as im:
        child_image=im.convert('RGB')
    result={}
    for row in frozen['regions']:
        row={k:v for k,v in row.items() if k not in ('source','original','comparison')}
        group=row['group']; key=row.get('material_region_id',group)
        observation=observations.get(group,{})
        trial=trial_rows.get(key)
        if observation.get('status')!='pass' or observation.get('trial_inspected') is not True or not trial:
            continue
        if old_regions.get(key)!=new_regions.get(key):
            continue
        dependencies={key}
        dependencies.update(p.get('material_region_id',key) for p in trial['pieces'])
        for effect in observation.get('surface_effects',[]):
            dependencies.update(effect.get('region_ids',[]))
            dependencies.update(effect.get('caster_region_ids',[]))
        if any(old_regions.get(dep)!=new_regions.get(dep) for dep in dependencies):
            continue
        crop_ids={old_regions[dep]['source_crop_id'] for dep in dependencies}
        crop_ids.update(p['source_crop_id'] for p in trial['pieces'])
        if any(old_crops.get(crop)!=new_crops.get(crop)
               or crop not in current_sources or _bindings(sources[crop])!=_bindings(current_sources[crop])
               for crop in crop_ids):
            continue
        bounds=[box(row['artwork_bbox'],canvas)]
        bounds.extend(box(effect['artwork_bbox'],canvas) for effect in observation.get('surface_effects',[]))
        if any(parent_image.crop(b).tobytes()!=child_image.crop(b).tobytes() for b in bounds):
            continue
        # All original masks must still verify before copying their bound plan.
        _bindings(row); _bindings(trial)
        result[group]=dict(row=copy.deepcopy(row),trial=copy.deepcopy(trial),observation=copy.deepcopy(observation),
                           proof=dict(group=group,material_region_id=key,parent_review=parent['review'],
                                      pixel_checks=[dict(bbox=list(b),equal=True) for b in bounds]))
    return result


def merge(root, run, item, rows, trials):
    available=candidates(root,run,item)
    supplied={r.get('group') for r in rows}
    adopted={key:value for key,value in available.items() if key not in supplied}
    data=read(trials) if trials else {'trials':[]}
    plan=copy.deepcopy(data)
    plan['trials']=list(plan.get('trials',[]))
    named={r['material_region_id'] for r in plan['trials']}
    for value in adopted.values():
        if value['trial']['material_region_id'] in named:
            raise ValueError('a carried region cannot also supply a changed trial; submit its fresh region row')
        rows.append(value['row'])
        plan['trials'].append(value['trial'])
    return rows,plan,[value['proof'] for value in adopted.values()]


def expand_review(root, item, review, evidence):
    marked=[row for row in review.get('material_regions',[]) if 'carried' in row]
    if not marked:
        return
    run=read(Path(root)/'run.json')
    available=candidates(root,run,item)
    proofs=evidence.get('carried_regions',[])
    by_group={p['group']:p for p in proofs}
    evidence_rows={r['group']:r for r in evidence['regions']}
    trial_record=read(checked(evidence['trials']))
    frozen=read(checked(trial_record['trial_plan']))
    actual_trials={r['material_region_id']:r for r in frozen['plan']['trials']}
    for observation in marked:
        if type(observation['carried']) is not bool:
            raise ValueError('carried must be a boolean')
        if not observation['carried']:
            continue
        group=observation.get('group'); prior=available.get(group)
        if not prior or by_group.get(group)!=prior['proof']:
            raise ValueError('carried region lacks unchanged pixels, requirements or dependencies: '+str(group))
        # Comparison images/source assets are rebuilt, while the declared row
        # and complete cut/grade plan must be identical to those inspected.
        row={k:v for k,v in evidence_rows[group].items() if k not in ('source','original','comparison')}
        if (_bindings(row)!=_bindings(prior['row'])
                or _bindings(actual_trials.get(prior['trial']['material_region_id']))!=_bindings(prior['trial'])):
            raise ValueError('carried trial or evidence row changed: '+group)
        observation.clear()
        observation.update(copy.deepcopy(prior['observation']),carried=True)
