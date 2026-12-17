"""Evidence-bound reference selection; visual quality remains an Agent judgment."""
from workflow_timing import timed
from pathlib import Path
import math
from PIL import Image, ImageDraw
from assembly_core import asset
from source_workflow import read_json as read, write_json as write, sha256
from case_budget import limited


def working_artwork(run):
    return run.get('working_artwork') or run.get('approved_artwork')


def checked(row):
    if not isinstance(row,dict) or not row.get('path') or not row.get('sha256'):
        raise ValueError('bound material evidence required')
    p = Path(row['path'])
    if sha256(p) != row['sha256']:
        raise ValueError('reference evidence/source changed: '+str(p))
    return p


def box(values, size):
    if (not isinstance(values, list) or len(values) != 4
        or any(type(x) not in (int,float) or not math.isfinite(x) for x in values)):
        raise ValueError('region must be normalized [x,y,w,h]')
    x,y,w,h = values
    if min(x,y)<0 or min(w,h)<=0 or x+w>1 or y+h>1:
        raise ValueError('reference region outside image')
    b=(int(x*size[0]),int(y*size[1]),math.ceil((x+w)*size[0]),math.ceil((y+h)*size[1]))
    if b[2]<=b[0] or b[3]<=b[1]:raise ValueError('empty reference region')
    return b


def _development_regions(request, rows, brief):
    """Keep pre-generation risks and require representative, located evidence.

    This validates bindings, not whether an Agent's visual judgment is correct.
    """
    assignments={r['id']:r for r in brief['material_regions']}
    seen=set()
    for row in rows:
        key=row.get('material_region_id',row.get('group'))
        if key not in assignments or key in seen:
            raise ValueError('one representative evidence region required per assigned material region')
        seen.add(key)
        risk=row.get('risk')
        planned=assignments[key].get('reference_risks',{})
        if not isinstance(risk,dict):raise ValueError('material region risk assessment required')
        for flag in ('large_plane','identity_detail','surface_risk'):
            if type(risk.get(flag)) is not bool:
                raise ValueError('reference risk flags must be booleans: '+flag)
            if planned.get(flag) is True and risk[flag] is not True:
                raise ValueError('reference review cannot downgrade frozen material risks: '+key)
        for value,label in ((risk.get('reason'),'risk reason'),
                            (row.get('coverage_observation'),'representative material coverage')):
            if not isinstance(value,str) or not value.strip():raise ValueError(label+' required')
    if seen!=set(assignments):raise ValueError('reference evidence must cover every assigned material region')


@limited('trial_evidence_per_attempt')
@timed('reference.trials')
def prepare(run_path, regions, output_dir, trials=None):
    import joint_workflow as j
    from iteration_workflow import _fresh_output
    root,run=j.load(run_path)
    item=read(root/'generation-record.json')['attempts'][-1]
    req=item['request']; ledger=req['reference_source_ledger']
    sources=read(checked(ledger)); art=Image.open(checked(item['image'])).convert('RGB')
    data=read(regions); rows=data.get('regions') if isinstance(data,dict) else data
    if not isinstance(rows,list):raise ValueError('material regions must be a list')
    from reference_carry import merge
    rows,merged_trials,carried=merge(root,run,item,rows,trials)
    if not rows:raise ValueError('nonempty material regions required')
    brief=read(root/'subject-brief.json'); excluded={x['source_id'] for x in brief.get('excluded_sources',[]) if isinstance(x,dict)}
    _development_regions(req,rows,brief)
    if brief.get('reference_image'):excluded.add(brief['reference_image']['source_id'])
    assignments={r['id']:r['source_crop_id'] for r in brief.get('material_regions',[]) if r.get('source_crop_id')}
    mapped=set()
    verified=[]
    for row in rows:
        if not row.get('group'):raise ValueError('name the material group')
        if 'input_roles' in req:
            group=row.get('material_region_id',row['group'])
            if group not in assignments or row.get('source_crop_id')!=assignments[group]:
                raise ValueError('reference evidence must use its assigned material region/source')
            mapped.add(group)
        src=sources.get(row.get('source_crop_id'))
        allowed=brief.get('allowed_source_ids')
        if not src or src['source_id'] in excluded or (allowed is not None and src['source_id'] not in allowed):
            raise ValueError('unknown/blueprint/excluded material crop')
        source=Image.open(checked(src)).convert('RGB')
        if sha256(src['original_path'])!=src['original_sha256']:raise ValueError('original source changed')
        a=art.crop(box(row['artwork_bbox'],art.size)); b=source.crop(box(row['source_bbox'],source.size))
        verified.append((dict(row),src,a,b))
    if 'input_roles' in req and mapped!=set(assignments):
        raise ValueError('reference evidence must cover every assigned material region')
    out=_fresh_output(output_dir);out.mkdir(parents=True)
    write(out/'merged-trial-plan.json',merged_trials)
    result=[]
    for i,(row,src,a,b) in enumerate(verified,1):
        sheet=Image.new('RGB',(a.width+b.width+24,max(a.height,b.height)+28),'#f2eee6')
        d=ImageDraw.Draw(sheet);d.text((0,0),'MODEL REGION',fill='black');d.text((a.width+24,0),'REAL SOURCE (native)',fill='black')
        sheet.paste(a,(0,28));sheet.paste(b,(a.width+24,28));p=out/f'group-{i}.png';sheet.save(p)
        result.append({**row,'source':asset(src['path']),'original':asset(src['original_path']),'comparison':asset(p)})
    record={'version':1,'artwork':item['image'],'source_ledger':ledger,'regions':result,
            'note':'Actual native crops, not automatic visual approval or stock allocation.'}
    from reference_trials import render_trials
    record.update(version=2,trials=render_trials(root,item,ledger,result,out/'merged-trial-plan.json',out/'trials'),carried_regions=carried)
    write(out/'reference-material-evidence.json',record)
    return {'status':'NEEDS_VISUAL_REVIEW','evidence':asset(out/'reference-material-evidence.json')}


def validate(root, item, review):
    evidence=read(checked(review.get('material_evidence',{})))
    if evidence['artwork']!=item['image'] or evidence['source_ledger']!=item['request']['reference_source_ledger']:
        raise ValueError('reference material evidence belongs to another attempt')
    sources=read(checked(evidence['source_ledger']));checked(evidence['artwork'])
    from reference_carry import expand_review
    expand_review(root,item,review,evidence)
    rows=evidence['regions']
    if not isinstance(rows,list) or not rows:raise ValueError('nonempty material evidence required')
    assignments=None
    if 'input_roles' in item['request']:
        brief=read(checked(item['request']['composition_contract']['brief']))
        assignments={r['id']:r['source_crop_id'] for r in brief['material_regions']}
        groups={r.get('material_region_id',r.get('group')) for r in rows}
        if groups!=set(assignments) or any(assignments.get(r.get('material_region_id',r.get('group')))!=r['source_crop_id'] for r in rows):
            raise ValueError('reference evidence differs from frozen material assignments')
        _development_regions(item['request'],rows,brief)
    observations=review.get('material_regions',[])
    if review.get('material_evidence_inspected') is not True or len(observations)!=len(rows):
        raise ValueError('inspect and review every material evidence group')
    statuses=[]
    for row,obs in zip(rows,observations):
        source=sources.get(row['source_crop_id'])
        if not source or row['source']!=asset(source['path']) or row['original']!=asset(source['original_path']):
            raise ValueError('source evidence binding changed')
        if row['source']['sha256']!=source['sha256'] or row['original']['sha256']!=source['original_sha256']:
            raise ValueError('source differs from frozen ledger')
        checked(row['source']);checked(row['original']);checked(row['comparison'])
        with Image.open(checked(evidence['artwork'])) as im:box(row['artwork_bbox'],im.size)
        with Image.open(checked(row['source'])) as im:box(row['source_bbox'],im.size)
        if obs.get('group')!=row['group'] or obs.get('status') not in ('pass','fail','uncertain'):
            raise ValueError('material group judgment required')
        for k in ('observation','feasibility_observation'):
            if not isinstance(obs.get(k),str) or not obs[k].strip():raise ValueError('located material and feasibility observations required')
        statuses.append(obs['status'])
    if evidence.get('version')!=2:raise ValueError('current reference trial evidence required')
    from reference_trials import validate_trials
    trial_pass=validate_trials(item,evidence['source_ledger'],rows,evidence.get('trials'),observations)
    from surface_realizability import validate as validate_surfaces
    surface_pass=validate_surfaces(review,brief,sources,rows)
    return trial_pass and surface_pass and all(s=='pass' for s in statuses)


def repaired(root,run):
    if not run.get('continuation'):return False
    c=read(checked(run['continuation']));checked(c['assessment'])
    parent=read(checked(c['parent_run']));p=Path(c['parent_run']['path']).parent
    attempts=read(p/'generation-record.json')['attempts']
    if not attempts or not attempts[-1].get('image') or not attempts[-1].get('review'):return False
    previous=attempts[-1];checked(previous['image'])
    r=read(checked(previous['review']))
    if r.get('image_sha256')!=previous['image']['sha256']:return False
    before=read(p/'subject-brief.json');after=read(root/'subject-brief.json')
    changed=before['chosen_subject']!=after['chosen_subject']
    current=read(root/'generation-record.json')['attempts']
    if not current or not current[-1].get('image'):return False
    checked(current[-1]['image'])
    with Image.open(checked(previous['image'])) as old, Image.open(checked(current[-1]['image'])) as new:
        if old.size==new.size and old.convert('RGB').tobytes()==new.convert('RGB').tobytes():return False
    if current[-1]['image']['sha256']==previous['image']['sha256']:return False
    if c.get('reference_feedback'):
        feedback=read(checked(c['reference_feedback']))
        if feedback.get('reference_review')!=previous['review'] or feedback.get('artwork')!=previous['image']:
            return False
    if c['mode']=='regenerate':
        return c.get('repair_kind')=='recompose_brief' and bool(c.get('brief_changes'))
    return not changed and c.get('image') is not None
