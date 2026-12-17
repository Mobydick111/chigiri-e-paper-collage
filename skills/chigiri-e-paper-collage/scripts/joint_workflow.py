"""Art reference, separately edited technical contours, then real paper.

No model API calls. CLI prepares exact inputs; Agent generates and reviews.
Historical run contracts remain immutable and use their matching snapshot.
"""
from __future__ import annotations
from workflow_metrics import measured, operation
from workflow_timing import timed
import copy,json,shutil,hashlib
from pathlib import Path
import cv2,numpy as np
from PIL import Image
from source_workflow import initialize_run, read_json as read, write_json as write, sha256, now_iso
from assembly_core import asset
from iteration_workflow import checkpoint
import case_budget as budget
from run_recording import archive_inputs, deduplicate_candidate_images, mode_for_init
VERSION=16
WORKFLOW='joint-outline-programmatic'
def load(run_path):
    p=Path(run_path).resolve();root=p.parent if p.is_file() else p;run=read(root/'run.json')
    if run.get('rules_version')!=VERSION or run.get('workflow')!=WORKFLOW or 'composition_contract' in run:
        raise ValueError('This entry requires a joint-outline-programmatic v16 run. Use the matching frozen skill snapshot for older runs; no automatic migration.')
    return root,run

@operation('init', 'output_dir')
def init(material_manifest,output_dir,subject=None,backend='auto',orientation='auto',background='warm_white',learning_parent=None,unavailable_backends=(),continue_case=None,recording=None):
    recording = mode_for_init(recording, continue_case)
    original_manifest = None
    if recording == 'full':
        material_manifest, original_manifest = archive_inputs(material_manifest, output_dir, continue_case)
    run=initialize_run(material_manifest,output_dir,subject,backend,orientation,background,unavailable_backends)
    run['recording_mode'] = recording
    if original_manifest is not None:
        run['input_material_manifest'] = str(original_manifest)
    run.update(rules_version=VERSION,workflow=WORKFLOW,max_local_retries=0,
               sampling_algorithm='area-lanczos-v1',require_resolution_metadata=True,stamp_policy='offer_after_delivery',
               best_valid_version=None,reference_mode='art-then-guide',prompt_max_chars=30000)
    budget.initialize(output_dir,run,continue_case)
    run['surface_realizability_policy_version']=1
    run['reference_development_policy_version']=1
    run['subject_selection_policy_version']=3
    write(Path(output_dir)/'run.json',run)
    write(Path(output_dir)/'generation-record.json',{'rules_version':VERSION,'workflow':WORKFLOW,'attempts':[]})
    write(Path(output_dir)/'guide-record.json',{'stage':'guide','attempts':[]})
    if recording == 'full':
        from learning_workflow import initialize_run as initialize_learning
        initialize_learning(output_dir, parent_run=learning_parent or continue_case)
    return run

def _composition_contract(root, run):
    from album_workflow import contract

    return contract(root, run)


def _composition_mask(contract,row,base):
    """Apply declared framing to imported/revised masks as well as extraction."""
    path=Path(row['path'] if isinstance(row,dict) else row)
    if not path.is_absolute():path=Path(base)/path
    with Image.open(path) as supplied_mask:
        if list(supplied_mask.size)!=contract['canvas']:
            raise ValueError('independent subject mask differs from the frozen composition canvas')
        mask=np.asarray(supplied_mask.convert('L'))>0
    sides={name for name,edge in [('left',mask[:,0]),('right',mask[:,-1]),('top',mask[0]),('bottom',mask[-1])] if edge.any()}
    undeclared=sides-set(contract['frame_contacts'])
    if undeclared:
        raise ValueError('independent subject mask touches undeclared frame sides: '+', '.join(sorted(undeclared)))

@operation('prepare', 'run_path')
@timed('reference.prepare')
def prepare(run_path):
    from album_workflow import prepare as prepare_album

    root, run = load(run_path)
    brief = read(root / 'subject-brief.json')
    budget.resume_if_available(root, run)
    budget.check_artwork_path(root, run)
    if brief.get('selection_mode') not in ('agent_selected', 'user_subject', 'reference_subject'):
        raise ValueError('choose agent_selected, user_subject or reference_subject')
    return prepare_album(root, run, brief)


@operation('register-reference', 'run_path')
def register_reference(run_path):
    from album_workflow import register_reference as register

    root, run = load(run_path)
    return register(root, run, read(root / 'subject-brief.json'))


@operation('record-image', 'run_path')
def record(run_path,image,attempt):
    root,run=load(run_path);req=read(root/'generation-request.json');ledger=read(root/'generation-record.json')
    if run['status']!='AWAITING_REFERENCE' and not (run['status']=='SELECT_BEST_AVAILABLE' and run.get('budget_resume_status')=='AWAITING_REFERENCE'):
        raise ValueError('prepare an artwork request first')
    if attempt!=req['attempt'] or attempt!=len(ledger['attempts'])+1:raise ValueError('generation attempt mismatch')
    for row in req['images']:
        if sha256(row['path'])!=row['sha256']:raise ValueError('generation input changed')
    if sha256(req['prompt'])!=req['prompt_sha256']:raise ValueError('generation prompt changed')
    contract=_composition_contract(root,run)
    if contract:
        with Image.open(image) as supplied:
            if list(supplied.size)!=contract['canvas']:
                raise ValueError('artwork dimensions differ from the frozen composition canvas; never silently resize')
    dest=root/f'reference-attempt-{attempt}.png'
    if dest.exists():raise ValueError('attempt already bound')
    with Image.open(image) as supplied:
        model=supplied.convert('RGB')
    model.save(dest)
    if contract:run['pixel_size']=list(contract['canvas'])
    call_id=budget.reconcile(root,run,req,'SUCCESS',asset(image))
    ledger['attempts'].append({'attempt':attempt,'image':asset(dest),'request':req,'status':'NEEDS_REVIEW','call_id':call_id})
    write(root/'generation-record.json',ledger);run.update(current_attempt=attempt,status='AWAITING_REFERENCE_REVIEW');write(root/'run.json',run)
    return asset(dest)

@operation('record-failure', 'run_path')
def record_failure(run_path,evidence,attempt):
    """Consume an actual failed model call; transport permission failures stay external."""
    root,run=load(run_path);req=read(root/'generation-request.json');ledger=read(root/'generation-record.json');failure=read(evidence)
    if run['status']!='AWAITING_REFERENCE' and not (run['status']=='SELECT_BEST_AVAILABLE' and run.get('budget_resume_status')=='AWAITING_REFERENCE'):
        raise ValueError('prepare an artwork request first')
    if attempt!=req['attempt'] or attempt!=len(ledger['attempts'])+1:raise ValueError('generation attempt mismatch')
    if failure.get('model_call_started') is not True or not failure.get('error'):
        raise ValueError('record an actual model failure with model_call_started=true and error; transport retries reuse the saved request')
    call_id=budget.reconcile(root,run,req,'FAILED',asset(evidence))
    ledger['attempts'].append({'attempt':attempt,'request':req,'failure':asset(evidence),'status':'FAILED','call_id':call_id})
    run['status']=budget.retry_status(run,'artwork_calls','RETRY_REFERENCE')
    write(root/'generation-record.json',ledger);write(root/'run.json',run);return {'status':run['status'],'budget':budget.snapshot(run)}

@operation('review', 'run_path')
def review_reference(run_path,assessment):
    root,run=load(run_path);ledger=read(root/'generation-record.json');item=ledger['attempts'][-1];review=read(assessment)
    if not item.get('image'):raise ValueError('failed generation has no reference image to review')
    status = run.get('budget_resume_status') if run['status'] == 'SELECT_BEST_AVAILABLE' else run['status']
    if status != 'AWAITING_REFERENCE_REVIEW' or item['status'] != 'NEEDS_REVIEW':
        raise ValueError('record an artwork before reviewing it')
    from blind_reading import reference_identified, record_miss
    from artistic_reference import checked
    checked(item['image'])
    _composition_contract(root, run)
    if not reference_identified(item, review):
        return record_miss(root, run, ledger, review, assessment)
    from album_workflow import review_reference as review_album
    return review_album(root, run, ledger, review, assessment)


@operation('outline-extract', 'run_path')
def extract(run_path,output_dir,subject_mask=None):
    root,run=load(run_path)
    if run['status'] not in ['READY_FOR_OUTLINE','AWAITING_GEOMETRY_REVIEW']:raise ValueError('reference must pass first')
    from outline_workflow import extract as extract_outline, reference_overlay
    kwargs={'guide_spec':run['approved_guide_spec']}
    contract=_composition_contract(root,run)
    if run.get('artwork_route') == 'album-v2' and subject_mask is None:
        raise ValueError('v2 extraction requires a subject mask checked against the original artwork')
    if contract and contract['frame_contacts']:
        if subject_mask is None:raise ValueError('planned frame contacts require an independently reviewed subject mask')
        kwargs['allow_frame_contacts']=True
    if contract and subject_mask is not None:
        _composition_mask(contract,subject_mask,root)
    from reference_guides import extraction_reference
    guide_reference=extraction_reference(root,run)
    result=extract_outline(guide_reference,output_dir,subject_mask=subject_mask,**kwargs)
    extraction_report=Path(output_dir).resolve()/'outline-extraction.json'
    if not extraction_report.is_file():
        raise ValueError('outline extraction did not write its review report')
    with Image.open(result['labels']['path']) as image:
        result['reference_overlay'] = reference_overlay(root / 'reference-approved.png', np.asarray(image),
                                                        extraction_report.parent / 'reference-overlay.png', result['regions'])
    write(extraction_report, result)
    run['current_extraction']=asset(extraction_report)
    run['status']='AWAITING_GEOMETRY_REVIEW';write(root/'run.json',run)
    return dict(result, report=str(extraction_report))


@operation('geometry-fix', 'run_path')
def fix_geometry(run_path, edits_path, output_dir):
    from geometry_fix import fix
    from reference_guides import extraction_reference

    root, run = load(run_path)
    if (run['status'] != 'AWAITING_GEOMETRY_REVIEW' or run.get('locked_geometry')
            or not run.get('current_extraction')):
        raise ValueError('extract the approved guide before repairing unlocked geometry')
    extraction_reference(root, run)
    return fix(run['current_extraction'], root / 'reference-approved.png', edits_path, output_dir)


def _validate_paper_assignments(root,run,rows):
    request=read(root/'generation-request.json') if (root/'generation-request.json').exists() else {}
    if 'input_roles' not in request:return
    binding=request['composition_contract']['brief']
    if sha256(binding['path'])!=binding['sha256']:raise ValueError('frozen material assignments changed')
    regions={r['id']:r['source_crop_id'] for r in read(binding['path'])['material_regions']}
    for row in rows:
        group=row.get('material_region_id')
        if group not in regions or row.get('source_crop_id')!=regions[group]:
            raise ValueError('paper must preserve its reference material_region_id and assigned source_crop_id: '+str(row['id']))


def _automatic_precheck(root,result,roles_path=None):
    """Keep the reviewed geometry even if its first material search needs repair."""
    out=Path(result['piece_plan']).resolve().parent/'material-precheck'
    try:
        checked=search(root,result['piece_plan'],out,roles_path)
        result.update(geometry_status=result['status'],status=checked['status'],
            material_precheck=checked,allocation_precheck=checked['allocation_precheck'])
        for key in ('allocation_status','solution_count','empty_piece_ids','conflicting_piece_ids',
                    'unchecked_piece_ids','lock_blocked_piece_ids','packing_unresolved_piece_ids',
                    'stock_packing','cache_hits','searched_piece_count','limited_piece_ids','next_step'):
            if key in checked:result[key]=checked[key]
    except budget.BudgetLimitReached as exc:
        result.update(status='SELECT_BEST_AVAILABLE',geometry_status='GEOMETRY_READY',
            next_step=budget.HINT,material_precheck={'status':'SELECT_BEST_AVAILABLE','field':exc.field,
            'user_input_required':False,'next_step':budget.HINT})
    except ValueError as exc:
        out.mkdir(parents=True,exist_ok=True)
        write(out/'precheck-error.json',{'status':'NEEDS_MATERIAL_REVISION','error':str(exc)})
        result.update(status='NEEDS_MATERIAL_REVISION',geometry_status='GEOMETRY_READY',
            next_step='Inspect the precheck error and repair affected materials or geometry; retain the reviewed geometry.',
            material_precheck={'status':'NEEDS_MATERIAL_REVISION',
            'error':str(exc),'report':str(out/'precheck-error.json')})
        run=read(root/'run.json')
        run['status']='NEEDS_MATERIAL_REVISION'
        write(root/'run.json',run)
    return result


@operation('outline-import', 'run_path')
def import_plan(run_path,plan_path,output_dir,roles_path=None):
    root,run=load(run_path)
    from reference_guides import extraction_reference
    if run['status']!='AWAITING_GEOMETRY_REVIEW' and not run.get('geometry_plan'):
        raise ValueError('extract and review the approved guide first')
    extraction_reference(root,run)
    from outline_workflow import build
    contract=_composition_contract(root,run)
    if contract and read(plan_path).get('canvas')!=contract['canvas']:
        raise ValueError('geometry canvas differs from the frozen composition canvas')
    if contract:_composition_mask(contract,read(plan_path)['subject_mask'],Path(plan_path).resolve().parent)
    if read(plan_path).get('reference',{}).get('sha256')!=sha256(root/'reference-approved.png'):
        raise ValueError('geometry reference differs from approved reference')
    _validate_paper_assignments(root,run,read(plan_path)['regions'])
    if run.get('artwork_route') == 'album-v2' and run.get('locked_geometry'):
        raise ValueError('v2 geometry already locked')
    result=build(plan_path,output_dir,review_images=run.get('artwork_route') == 'album-v2')
    result['piece_plan']=str(Path(output_dir).resolve()/'piece-plan.json')
    if run.get('artwork_route') == 'album-v2':
        run.update(status='AWAITING_V2_MASK_REVIEW', geometry_candidate=asset(result['piece_plan']))
        write(root/'run.json',run)
        from thin_structures import REVIEW_HINT
        return dict(result, status=run['status'], next_step=REVIEW_HINT)
    run.update(status='READY_FOR_MATERIAL_SEARCH',geometry_plan=asset(plan_path));write(root/'run.json',run)
    return _automatic_precheck(root,result,roles_path)

@operation('outline-revise', 'run_path')
def revise_outline(run_path,parent_plan,revision,output_dir,prior_piece_plan=None,roles_path=None):
    root,run=load(run_path)
    if run.get('artwork_route') == 'album-v2':
        from material_revision import stage
        if prior_piece_plan or roles_path:
            raise ValueError('use the baseline search_report in the local revision; supply roles at search-materials')
        return stage(root, run, parent_plan, revision, output_dir)
    from geometry_revision import revise
    if read(parent_plan)['reference']['sha256']!=sha256(root/'reference-approved.png'):
        raise ValueError('geometry reference differs from approved reference')
    contract=_composition_contract(root,run)
    if contract:_composition_mask(contract,read(parent_plan)['subject_mask'],Path(parent_plan).resolve().parent)
    result=revise(parent_plan,revision,output_dir,prior_piece_plan)
    run.update(status='READY_FOR_MATERIAL_SEARCH',geometry_plan=asset(result['outline_plan']))
    write(root/'run.json',run)
    return _automatic_precheck(root,result,roles_path)

@operation('search-materials', 'run_path')
@measured('search_allocation')
@timed('materials.search')
def search(run_path,plan_path,output_dir,roles_path=None):
    root,_=load(run_path)
    with budget.lazy_operation(root,'material_searches') as account:
        from material_candidates import (index_sources,search_candidates,allocate_candidates,_candidate_sheet,
                                         _freeze_material,_public,conservative_footprint,
                                         _locked_footprint_summary,SearchReference,index_candidate_ids)
        from assembly_core import _geometry
        from programmatic_render import load_preset
        cv2.setNumThreads(1)
        root,run=load(run_path);out=Path(output_dir).resolve()
        compact = run.get('recording_mode') == 'compact'
        if out.exists() and any(out.iterdir()):raise ValueError('use a new material-search folder; retain failed attempts')
        out.mkdir(parents=True,exist_ok=True);plan=read(plan_path);roles=read(roles_path) if roles_path else {}
        if plan.get('reference',{}).get('sha256')!=sha256(root/'reference-approved.png'):
            raise ValueError('piece geometry is not bound to this approved reference')
        from album_workflow import check_geometry
        parent = check_geometry(run, plan, plan_path)
        for p in plan['pieces']:
            if str(p['id']) in run.get('material_lock', {}):
                p['source_crop_id'] = run['material_lock'][str(p['id'])]
        _validate_paper_assignments(root,run,plan['pieces'])
        source_ledger=run.get('material_sources') or asset(root/'sources.json')
        if sha256(source_ledger['path'])!=source_ledger['sha256']:raise ValueError('material source ledger changed')
        records=read(source_ledger['path'])
        for key,ann in roles.get('sources',{}).items():
            if ann.get('valid_mask'):records[key]['valid_mask']=ann['valid_mask']
        from material_cache import cache_home, previous_searches, piece_binding, remember_search, same_generation_inputs
        disk_cache=cache_home(root,run)
        runtime_cache={}
        plan.update(sampling_algorithm=run['sampling_algorithm'],overlap_policy='ordered-underlap-v1',refine_seams=False)
        reference=Image.open(root/'reference-approved.png').convert('RGB').resize(tuple(plan['canvas']),Image.Resampling.LANCZOS)
        reference.save(out/'reference-production.png');plan['reference_production']=asset(out/'reference-production.png')
        search_reference=SearchReference(reference)
        if parent or run.get('selected_revision'):
            from material_revision import reference_changes
            search_reference.ownership_changes=reference_changes(parent or run['selected_revision']['parent'],plan)
        preset=load_preset();preset['lab']['algorithm']='bounded-median-v1'
        write(out/'render-preset.json',preset)
        for p in plan['pieces']:
            p.setdefault('material_family',p.get('visual_region',p.get('source_crop_id','material')))
            p.setdefault('grading_group',str(p['id']));p.setdefault('edge_seed',47000+int(p['id']));p.setdefault('paper_seed',67000+int(p['id']))
            p['sampling_algorithm']=run['sampling_algorithm']
        pieces,target,visible,full=_geometry(root,plan,reference,preset)
        cfg={'sampling_algorithm':run['sampling_algorithm'],'clarity_policy':'coherent-features-v1',
             'grid_steps':6,'max_exact_proposals':64,**roles.get('search_config',{})}
        margin=max(1,round(preset['geometry']['asset_margin_px']*plan['spatial_scale']));boxes={};proposals={};stats={}
        grade={**preset['lab'],**roles.get('grading_config',{})}
        grade.update(grading_semantics_version=2,guide_spec=run['approved_guide_spec'])
        inherited={}
        if plan.get('outline_plan'):
            row=plan['outline_plan']
            if sha256(row['path'])!=row['sha256']:raise ValueError('bound outline plan changed')
            inherited={str(r['id']):r for r in read(row['path'])['regions']}
        from material_groups import expand
        from material_candidates import grading_intent, check_recorded_grades, grade_fit
        piece_roles, grouping = expand(roles,pieces,inherited,records)
        detail_sources = {crop for role in piece_roles.values()
                          if role.get('texture_class') != 'photo' and 'frames' not in role
                          for crop in role.get('source_crop_ids', ())}
        index=index_sources(records,roles.get('sources',{}),require_resolution_metadata=True,
                            runtime_cache=runtime_cache,disk_cache=disk_cache,derive_texture=detail_sources)
        for key,entry in index.items():
            if entry.get('valid_mask'):
                records[key]['valid_mask']=entry['valid_mask']
        write(out/'sources.json',records)
        comparison_locks = {}
        if parent:
            from material_revision import retained
            comparison_locks = retained(parent,records)
            grouping['focus_piece_ids'] = parent['changed_piece_ids']
        for p in pieces:
            key=str(p['id'])
            if key in comparison_locks:
                old = comparison_locks[key]
                if old['source_crop_id'] not in piece_roles[key].get('source_crop_ids',[old['source_crop_id']]):
                    raise ValueError('preserve unaffected comparison stock: '+key)
                piece_roles[key] = old['role']
            grading_intent(piece_roles[key])
            if not piece_roles[key].get('source_crop_ids'):
                raise ValueError('assign a source_crop_id to every paper before search: '+key)
        locked={};lock_ids=set(map(str,roles.get('locked_piece_ids',[])))
        if parent and lock_ids:
            raise ValueError('comparison reservations are inherited from the baseline trial')
        lock_ids.update(comparison_locks)
        if plan.get('geometry_revision') and roles.get('auto_retention',True):
            revision=read(plan['geometry_revision']['path'])
            lock_ids.update(revision.get('retained_piece_ids',[]) if revision.get('parent_piece_plan') else [])
        for p in pieces:
            key=str(p['id']);ys,xs=np.where(full[key]);boxes[key]=[max(0,int(xs.min())-margin),max(0,int(ys.min())-margin),min(reference.width,int(xs.max())+margin+1),min(reference.height,int(ys.max())+margin+1)]
        if lock_ids:
            from material_candidates import validate_material_plan
            if lock_ids-set(boxes):raise ValueError('unknown locked piece')
            rec_by_piece={str(p['id']):records[p['source_crop_id']] for p in pieces if p.get('source_crop_id') in records}
            if parent:
                prior = comparison_locks
            elif plan.get('geometry_revision') and not plan.get('material_candidate_record'):
                from geometry_revision import load_retained_candidates
                prior=load_retained_candidates(plan,reference,rec_by_piece,visible,full,boxes,requested_ids=lock_ids)
            else:
                validate_material_plan(plan,reference,rec_by_piece,visible,full,boxes,require_review=False,retained_ids=lock_ids)
                prior=read(plan['material_candidate_record']['path'])['allocation']['selected']
            check_recorded_grades({key:prior[key] for key in lock_ids})
            for key in lock_ids:
                old=copy.deepcopy(prior[key]);box=boxes[key];aa,bb,cc,dd=box
                if old['source_crop_id'] not in piece_roles[key].get('source_crop_ids',[old['source_crop_id']]):
                    raise ValueError('retained paper source conflicts with its assignment: '+key)
                if not parent and not same_generation_inputs(old.get('grading_config'),grade):
                    raise ValueError('unlock piece before changing its grading configuration: '+key)
                for field,value in ({} if parent else roles.get('pieces',{}).get(key,{})).items():
                    if not same_generation_inputs({field:old.get('role',{}).get(field)},{field:value}):
                        raise ValueError('unlock piece before changing its role: '+key)
                for field in ('frames', 'avoid_windows'):
                    if field in piece_roles[key] and not same_generation_inputs(
                            piece_roles[key][field], old.get('role', {}).get(field)):
                        raise ValueError('unlock piece before changing its framing: '+key)
                    if field in old.get('role', {}):
                        piece_roles[key].setdefault(field, old['role'][field])
                if old.get('agent_frame') and key not in grouping['directed_piece_ids']:
                    grouping['directed_piece_ids'].append(key)
                # Keep the actual grading intent of the locked cut, even under a
                # different group default. Recompute the fit from its measured ink.
                old['grade_fit']=grade_fit(old['grading_profile'],old['grading_diagnostics'])
                old['role']=dict(piece_roles[key],grading_target=old['grading_profile']['grading_target']['intent'])
                old['footprint']=conservative_footprint(index[old['source_crop_id']],full[key][bb:dd,aa:cc],old['source_from_local_affine'],old.get('sampling_algorithm','bicubic-v1'))
                old['locked']=True;locked[key]=old
        reservation_record=read(root/'generation-request.json').get('stock_reservations')
        reservations=read(reservation_record['path']) if reservation_record else {'regions':{}}
        if reservation_record and sha256(reservation_record['path'])!=reservation_record['sha256']:
            raise ValueError('stock reservations changed')
        previous=previous_searches(root,run,roles.get('reuse_candidates_from',[]))
        previous_reports=[read(Path(folder)/'material-search.json') for folder in previous]
        from material_candidates import footprints_overlap
        lock_context=_locked_footprint_summary(locked)
        from photo_layout import Job, arrange
        pending, bindings = {}, {}
        important = set(grouping['accent_piece_ids']) | set(grouping['focus_piece_ids'])
        important.update(str(k) for f in plan.get('critical_features',[]) for k in f.get('ids',[]))
        areas = {k:int(np.count_nonzero(mask)) for k,mask in visible.items()}
        important.update(sorted(areas,key=lambda k:-areas[k])[:max(1,len(areas)//6)])
        raw_pools={}
        for p in sorted(pieces,key=lambda p:str(p['id'])):
            key=str(p['id']);box=boxes[key];a,b,c,d=box
            region=p.get('material_region_id',inherited.get(key,{}).get('material_region_id'))
            phase=int(hashlib.sha256(key.encode()).hexdigest()[:8],16)
            if key in locked:
                proposals[key]=[locked[key]];stats[key]={'retained_locked':True};continue
            role=piece_roles[key]
            reservation=reservations['regions'].get(region)
            hint={**reservation,'piece_phase':phase} if reservation else None
            stats[key]={}
            (out/'proposal-records').mkdir(exist_ok=True)
            binding=piece_binding(piece=p,full=full[key],visible=visible[key],box=box,
                reference=search_reference.rgb,source_entries=index,role=role,config=cfg,grading=grade,reservation=hint,
                group_dependencies=search_reference.changed_region(box))
            cached=None
            for old_report in previous_reports:
                cache_asset=old_report['proposals'].get(key)
                cache=Path(cache_asset['path']) if cache_asset else None
                if cache and cache.is_file():
                    if sha256(cache)!=cache_asset['sha256']:
                        raise ValueError('cached proposal record changed')
                    candidate_cache=read(cache)
                    if candidate_cache.get('binding')==binding:cached=candidate_cache;break
            if 'frames' in role and cached and cached.get('filtered_for_locks') != lock_context:
                cached = None
            if not cached and role.get('texture_class')=='photo' and 'frames' not in role:
                account()
                bindings[key] = binding
                pending[key] = Job(p,full[key][b:d,a:c],visible[key][b:d,a:c],box,
                    search_reference,role,cfg,grade,stats[key],
                    limit=min(24,max(1,int(cfg.get('candidate_limit',12)))),phase=phase,reservation=reservation,
                    important=bool(key in important or p.get('identity') or p.get('protected')))
                continue
            raw=[]
            if cached:
                stats[key]=copy.deepcopy(cached['diagnostics']);stats[key]['cache_hit']=True
                stats[key].pop('packing_evaluations',None)
                stats[key].pop('packing_rejections',None)
                stats[key].pop('lock_expansion',None)
                stats[key]['lock_context_changed']=cached.get('filtered_for_locks',[])!=lock_context
                cached_raw = index_candidate_ids(cached.get('raw_candidates', cached['candidates']))
                for old in cached_raw.values():
                    candidate=copy.deepcopy(old)
                    candidate['role']=copy.deepcopy(role)
                    for row in candidate['evidence'].values():
                        if sha256(row['path'])!=row['sha256']:raise ValueError('cached proposal evidence changed')
                    # Planning uses metadata and current occupancy. Decode only
                    # chosen evidence when choose-materials needs actual pixels.
                    candidate['footprint']=conservative_footprint(index[candidate['source_crop_id']],full[key][b:d,a:c],candidate['source_from_local_affine'],candidate['sampling_algorithm'])
                    raw.append(candidate)
                retained_ids=index_candidate_ids(cached['candidates'])
                raw.sort(key=lambda row:row['id'] not in retained_ids)
            else:
                account()
                raw=search_candidates(p,full[key][b:d,a:c],visible[key][b:d,a:c],box,search_reference,index,role,
                    config=cfg,diagnostics=stats[key],grading_config=grade,reservation=reservation,piece_phase=phase,
                    locked_footprints=[r['footprint'] for r in locked.values()] if 'frames' in role else (),
                    limit=min(24,max(1,int(cfg.get('candidate_limit',12)))))
                stats[key]['cache_hit']=False
                _candidate_sheet(raw,out/'proposal-evidence'/key)
            available=[candidate for candidate in raw if not any(footprints_overlap(candidate['footprint'],other['footprint']) for other in locked.values())]
            if 'frames' not in role:
                stats[key]['locked_conflicts']=len(raw)-len(available)
            available=available[:24]
            # A changed lock may exclude every cached position. Expand only this piece.
            expanded_for_locks=cached.get('expanded_for_locks') if cached else None
            if not available and raw and locked and expanded_for_locks!=lock_context:
                account()
                expanded=search_candidates(p,full[key][b:d,a:c],visible[key][b:d,a:c],box,search_reference,index,role,
                    config=cfg,diagnostics=stats[key],grading_config=grade,reservation=reservation,piece_phase=phase,
                    locked_footprints=[other['footprint'] for other in locked.values()],limit=24)
                previous_by_id = index_candidate_ids(raw)
                new = [candidate for candidate in expanded if candidate['id'] not in previous_by_id]
                _candidate_sheet(new,out/'proposal-evidence'/key)
                raw += new
                available = [previous_by_id.get(candidate['id'], candidate) for candidate in expanded]
                stats[key]['lock_expansion']=True
                expanded_for_locks=lock_context
            proposals[key]=available;raw_pools[key]=raw
            write(out/'proposal-records'/f'{key}.json',{'piece_id':key,'binding':binding,'role':role,'diagnostics':stats[key],
                'filtered_for_locks':lock_context,'expanded_for_locks':expanded_for_locks,
                'candidates':_public(available),'raw_candidates':_public(raw)}, compact=compact)
            print('material candidates',key,len(available),flush=True)
        if pending:
            # Cached choices are soft obstacles, locked stock remains absolute.
            pools = arrange(pending,index,locks=[r['footprint'] for r in locked.values()],
                neighbours=[v[0]['footprint'] for k,v in proposals.items() if v and k not in locked])
            for key,job in pending.items():
                rows = pools[key]
                stats[key]['cache_hit'] = False
                _candidate_sheet(rows,out/'proposal-evidence'/key)
                raw_pools[key] = list(rows)
                proposals[key] = rows
                public = _public(rows)
                write(out/'proposal-records'/f'{key}.json',dict(piece_id=key,binding=bindings[key],
                    role=job.role,diagnostics=stats[key],filtered_for_locks=lock_context,
                    expanded_for_locks=lock_context,candidates=public,raw_candidates=public), compact=compact)
        from material_selection import save_search
        from material_planning import plan_candidates
        allocation=plan_candidates(proposals,locked=locked,focus=grouping['focus_piece_ids'])
        packing_settings=roles.get('stock_packing',{})
        if not isinstance(packing_settings,dict) or not isinstance(packing_settings.get('enabled',True),bool):
            raise ValueError('stock_packing must be an object with an optional enabled boolean')
        packing=None
        # An unchanged cached failure is returned without repeating its repair.
        # Explicit stock_packing settings request a new bounded repair using the
        # same raw candidates, rather than invalidating every local cache key.
        if (not allocation['selected'] and packing_settings.get('enabled',True) and
                (any(row.get('cache_hit') is False or row.get('lock_expansion') or row.get('lock_context_changed')
                     for row in stats.values())
                 or 'stock_packing' in roles)):
            from stock_packing import expand_stock
            from material_candidates import DEFAULT_SCALES
            jobs={}
            by_key={str(p['id']):p for p in pieces}
            for key,p in by_key.items():
                a,b,c,d=boxes[key]
                jobs[key]=dict(directed='frames' in piece_roles[key],cut=full[key][b:d,a:c],source_crop_ids=piece_roles[key]['source_crop_ids'],
                    scales=piece_roles[key].get('sampling_scales',cfg.get('scales',DEFAULT_SCALES)),
                    rotations=cfg.get('rotations',[0.,-20.,20.,90.]),sampling_algorithm=p['sampling_algorithm'])
            raw_by_id = {key: index_candidate_ids(pool) for key, pool in raw_pools.items()}
            def evaluate_position(key,hint):
                account()
                p=by_key[key];a,b,c,d=boxes[key];located={}
                rows=search_candidates(p,full[key][b:d,a:c],visible[key][b:d,a:c],boxes[key],
                    search_reference,index,piece_roles[key],config=cfg,grading_config=grade,diagnostics=located,
                    locked_footprints=[row['footprint'] for row in locked.values()],positions=[hint],limit=1)
                stats[key]['packing_evaluations']=stats[key].get('packing_evaluations',0)+1
                rejected=stats[key].setdefault('packing_rejections',{})
                for field,value in located.items():
                    if field.endswith('_rejections') or field=='locked_conflicts':
                        rejected[field]=rejected.get(field,0)+value
                return [raw_by_id[key].get(row['id'], row) for row in rows]
            repaired=expand_stock(jobs,index,evaluate_position,locked=locked,existing=proposals,
                preserve_existing={key for key,row in stats.items() if row.get('cache_hit')},
                seconds=packing_settings.get('seconds',30.),
                trials_per_piece=packing_settings.get('trials_per_piece',12))
            packing=repaired['report']
            packing['initial_candidate_precheck']={key:value for key,value in allocation.items()
                if key not in ('selected','alternatives')}
            for key,row in repaired['added'].items():
                if row['id'] not in raw_by_id[key]:
                    _candidate_sheet([row],out/'proposal-evidence'/key)
                    raw_pools[key].append(row)
                if row['id'] not in index_candidate_ids(proposals[key]):
                    if len(proposals[key])>=24:proposals[key].pop()
                    proposals[key].append(row)
                path=out/'proposal-records'/f'{key}.json'
                record=read(path);record.update(diagnostics=stats[key],raw_candidates=_public(raw_pools[key]))
                write(path,record,compact=compact)
            selected=repaired['selected']
            allocation.update(selected=selected,score=sum(row['score'] for row in selected.values()) if selected else None,
                status='NEEDS_VISUAL_REVIEW' if selected else 'NEEDS_CANDIDATE_EXPANSION',
                alternatives=[dict(selected=selected,score=sum(row['score'] for row in selected.values()))] if selected else [],
                solution_count=int(bool(selected)),conflicting_piece_ids=[],
                empty_piece_ids=[k for k,v in proposals.items() if not v],
                unchecked_piece_ids=[] if selected else [k for k,v in proposals.items() if v and k not in locked],
                lock_blocked_piece_ids=[],minimum_conflict_pairs=0 if selected else None,
                stop_reason='stock_repair_complete' if selected else 'stock_repair_incomplete')
        result=save_search(out,root,plan,proposals,stats,index,full,boxes,preset,locked,visible=visible,
            previous_previews=[row['selection_preview'] for row in previous_reports if 'selection_preview' in row],
            allocation=allocation,packing=packing,compact=compact,grouping=grouping,parent=parent)
        if compact:
            deduplicate_candidate_images(out/'proposal-evidence')
        remember_search(root,run,result['report'])
        run['status']=result['status'];write(root/'run.json',run)
        if result['status'] in ('NEEDS_MATERIAL_REVISION','NEEDS_CANDIDATE_EXPANSION'):
            affected=(result['empty_piece_ids'] or result['conflicting_piece_ids'] or
                result.get('packing_unresolved_piece_ids') or result['unchecked_piece_ids'])
            result['repair_checkpoint']=checkpoint(root,run,'material-candidates',
                ['No complete allocation in this bounded candidate pool; inspect pieces: '+', '.join(affected)],report=result['report'])
        return result

@operation('choose-materials', 'run_path')
def choose_materials(run_path,search_report,decisions,output_dir):
    root,run=load(run_path)
    from material_selection import choose
    if run.get('artwork_route') == 'album-v2':
        from album_workflow import check_geometry
        report = read(search_report)
        plan_path = report['inputs']['piece_plan']['path']
        parent = check_geometry(run, read(plan_path), plan_path)
        if report.get('local_comparison') != parent and not (
                run.get('selected_revision') and report.get('local_comparison') == run['selected_revision']['parent']):
            raise ValueError('stale local comparison; search the reviewed masks again')
        from thin_structures import check_appearance
        review = run['trial_geometry']['review'] if parent else run.get('geometry_review')
        check_appearance(review, read(decisions))
    result=choose(root,search_report,decisions,output_dir)
    if result['status'] in ('AWAITING_TRIAL_REVIEW','TRIAL_REVIEW_EXHAUSTED'):
        run['trial_review']=result
    if run.get('artwork_route') == 'album-v2' and result['status']=='READY_FOR_ASSEMBLY':
        plan = read(result['piece_plan'])
        assigned = {str(p['id']):p['source_crop_id'] for p in plan['pieces']}
        if parent:
            branch = run['trial_geometry']
            run.update(selected_revision=branch, locked_geometry=branch['digest'],
                       geometry_plan=plan['outline_plan'], geometry_review=branch['review'])
        run['material_lock'] = assigned
        run.pop('trial_geometry',None)
        run.pop('pending_geometry',None)
    run['status']=result['status'];write(root/'run.json',run)
    if result['status'] in ('NEEDS_MATERIAL_REVISION','ALLOCATION_CONFLICT'):
        result['repair_checkpoint']=checkpoint(root,run,'material-selection',[result['status']],report=result['report'])
        result['next_step']=('Adjust the affected source choices on the locked masks and trial again.'
                             if run.get('artwork_route') == 'album-v2' else
                             'Keep the result and issues; repair exact choices or use assemble-diagnostic and next-round.')
    return result

@operation('review-trial', 'run_path')
def review_trial(run_path,assessment,reader_id):
    from trial_review import record
    root,run=load(run_path)
    return record(root,run,assessment,reader_id)

@operation('preflight-coverage', 'run_path')
def preflight_coverage(run_path,plan_path,output_dir):
    from assembly_core import _geometry, coverage_precheck, production_preset
    root,run=load(run_path)
    plan=read(plan_path)
    from album_workflow import check_geometry
    check_geometry(run, plan, plan_path, production=True)
    contract=_composition_contract(root,run)
    if contract and plan['canvas']!=contract['canvas']:
        raise ValueError('coverage canvas differs from the frozen composition canvas')
    reference_row=plan.get('reference_production') or plan['reference']
    if sha256(reference_row['path'])!=reference_row['sha256']:
        raise ValueError('coverage reference changed')
    with Image.open(reference_row['path']) as image:
        reference=image.convert('RGB').resize(tuple(plan['canvas']),Image.Resampling.LANCZOS)
    preset=production_preset(plan)
    pieces,target,visible,full=_geometry(root,plan,reference,preset)
    from render_cache import RenderCache
    cache=RenderCache(root)
    result=coverage_precheck(plan,preset,pieces,target,visible,full,cache=cache)
    status=result['status']
    binding=None
    next_step='Inspect the located deficits and adjust edge protection without moving reviewed masks.'
    if status=='PASS':
        from material_selection import preflight_material_binding
        binding=preflight_material_binding(plan,reference,preset,pieces,visible,full)
        if binding['status']=='VALID':
            next_step='Assemble the reviewed material selection.'
        else:
            status='NEEDS_MATERIAL_REVISION'
            next_step=('Search and review materials for the affected pieces: '+', '.join(binding['affected_piece_ids'])+
                       '. Retain valid choices for unaffected pieces before assembling.')
    out=Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh coverage preflight folder')
    out.mkdir(parents=True,exist_ok=True)
    write(out/'coverage-precheck.json',{**result,'piece_plan':asset(plan_path),
          'workflow_status':status,'material_binding':binding})
    return {'status':status,'report':str(out/'coverage-precheck.json'),
            'render_cache':cache.stats.copy(),
            'coverage_precheck_status':result['status'],
            'issue_count':len(result['gaps'])+(len(binding['issues']) if binding else 0),
            **({'material_binding_status':binding['status'],
                'affected_piece_ids':binding['affected_piece_ids']} if binding else {}),
            'next_step':next_step}


@operation('assemble', 'run_path')
@budget.limited('assemblies')
@measured('assembly_checks')
@timed('assembly.pipeline')
def assemble(run_path,plan_path,*,diagnostic_output=None):
    from assembly_core import _geometry,_render_pieces,_source_footprints,_compose,production_preset
    from outline_workflow import paper_reports
    from delivery_framing import place
    from material_evidence import prepare as evidence_prepare
    root,run=load(run_path);plan=read(plan_path)
    from album_workflow import check_geometry
    check_geometry(run, plan, plan_path, production=True)
    diagnostic=diagnostic_output is not None
    contract=_composition_contract(root,run)
    if contract and plan['canvas']!=contract['canvas']:
        raise ValueError('assembly canvas differs from the frozen composition canvas')
    if contract:_composition_mask(contract,plan['subject_mask'],Path(plan_path).resolve().parent)
    from reference_guides import extraction_reference
    extraction_reference(root,run)
    if not diagnostic:
        from material_selection import validate_selection
        from material_candidates import check_recorded_grades
        check_recorded_grades(validate_selection(plan, run))
    fields=['reference_production','source_records','material_candidate_record']
    if not diagnostic:fields.append('material_candidate_review')
    for field in fields:
        row=plan[field]
        if sha256(row['path'])!=row['sha256']:raise ValueError('stale '+field)
    records=read(plan['source_records']['path']);reference=Image.open(plan['reference_production']['path']).convert('RGB')
    if list(reference.size)!=plan['canvas']:raise ValueError('production canvas mismatch')
    preset=production_preset(plan);support=Image.open(run['support_background']['path']).convert('RGB')
    if diagnostic:
        out=Path(diagnostic_output).resolve()
        if out.parent==root/'versions':raise ValueError('diagnostic output cannot be a qualified version')
    else:
        out=_new_version(root)
    try:
        pieces,target,visible,full=_geometry(root,plan,reference,preset)
        rec={str(p['id']):records[p['source_crop_id']] for p in pieces}
        decoded={};images={}
        for key,record in rec.items():
            path=Path(record['path']).resolve()
            if path not in decoded:
                with Image.open(path) as opened:decoded[path]=opened.convert('RGB')
            # Sampling reads these shared images without modifying source pixels.
            images[key]=decoded[path]
        from render_cache import RenderCache
        cache=RenderCache(root)
        layers,profiles,validation,boxes,transforms=_render_pieces(out,plan,reference,support,preset,rec,images,pieces,target,visible,full,require_review=not diagnostic,cache=cache)
        assembly={'version':1,'rules_version':run['rules_version'],'workflow':WORKFLOW,'canvas':plan['canvas'],
                  'reference':plan['reference_production'],'support':asset(run['support_background']['path']),
                  'layers':layers,'stamp':None,'piece_plan':asset(plan_path),'sources':plan['source_records'],'reference_uses_rgb_texture':False,
                  'reference_qualification':run.get('reference_qualification'),
                  'reference_remaining_issues':run.get('reference_remaining_issues',[])}
        assembly['reference_route']={'mode':run['reference_mode'],'artwork':run.get('working_artwork',run.get('approved_artwork')),
            'guide_edit':run['approved_guide_reference'],'guide_review':run['guide_review'],
            'guide_rgb_used_as_material_or_grading':False}
        assembly=place(assembly,plan,run['orientation'])
        write(out/'layers.json',assembly);write(out/'color-grading.json',profiles);write(out/'render-preset.json',preset)
        image,subject,plain,_=_compose(assembly);image.save(out/'final-collage.png');subject.save(out/'subject.png');plain.save(out/'subject-no-shadow.png')
        budget.rendered_result_available()
        if contract:
            from composition_integrity import preset_background_report
            validation['preset_background']=preset_background_report(assembly,run['support_background'],image,subject)
            write(out/'preset-background.json',validation['preset_background'])
        footprint,issues=_source_footprints(rec,images,transforms,full,boxes,{str(p['id']):plan['sampling_algorithm'] for p in pieces})
        labels = np.zeros(target.shape, np.int32)
        paper, paper_boxes = {}, {}
        paper_within_cut = ink_within_paper = True
        for layer in layers:
            key = layer['id']
            owner = int(key)
            labels[visible[key]] = owner
            x,y = layer['destination_xy']
            w,h = layer['size']
            paper_boxes[owner] = (x,y,x+w,y+h)
            # Independently read the exported assets once, including cache hits.
            with Image.open(layer['paper_mask']) as mask, Image.open(layer['cut_mask']) as cut, \
                    Image.open(layer['ink_mask']) as ink:
                alpha = paper[owner] = np.asarray(mask)
                paper_within_cut &= bool(np.all((alpha > 0) <= (np.asarray(cut) > 0)))
                ink_within_paper &= bool(np.all(np.asarray(ink) <= alpha))
        survival, rendered_features, coverage = paper_reports(
            labels,paper,paper_boxes,[int(l['id']) for l in layers],plan['critical_features'],
            plan['overlap_budget']['max_retreat_px'])
        write(out/'rendered-piece-survival.json',survival)
        write(out/'rendered-features.json',rendered_features)
        write(out/'coverage.json',coverage)
        material_review=read(plan['material_candidate_review']['path']) if not diagnostic else {'pieces':{}}
        material_issues=[f"Piece {key}: {issue}" for key,row in material_review['pieces'].items() for issue in row.get('remaining_issues',[]) if row.get('status')=='ACCEPTED_WITH_ISSUES']
        validation.update(material_issues=material_issues,rendered_piece_survival=survival,rendered_features=rendered_features,source_footprints=footprint,source_issues=issues,coverage=coverage,
             source_hashes_current=all(sha256(r['path'])==r['sha256'] and sha256(r['original_path'])==r['original_sha256'] for r in records.values()),
             exact_layer_recomposition=bool(np.array_equal(np.asarray(image),np.asarray(_compose(read(out/'layers.json'))[0]))),
             paper_within_cut=paper_within_cut,
             v6_execution_records=all(l.get('edge_render',{}).get('execution',{}).get('calibration',{}).get('status')=='SUCCESS' and l.get('edge_render',{}).get('execution',{}).get('render',{}).get('status')=='SUCCESS' for l in layers),
             ink_within_paper=ink_within_paper)
        write(out/'validation.json',validation);evidence_prepare(assembly,out/'source-evidence',image_pool=decoded)
        # Export the actual rendered result before applying qualification gates.
        # Failed checks remain failed; they must not erase an existing collage.
        problems=['Diagnostic provisional selection is unverified; no standard material approval or qualification.'] if diagnostic else []
        if issues:problems.extend(issues)
        if any(n==0 for n in survival.values()):problems.append('paper detail disappeared after actual z-order/edge rendering')
        if rendered_features['status']!='PASS':problems.append('critical structure failed after actual paper rendering')
        if coverage['status']!='PASS':problems.append('rendered internal seams leak SUPPORT: inspect edge protection on the reviewed cuts')
        if not all(validation[k] for k in ['source_hashes_current','exact_layer_recomposition','ink_within_paper','paper_within_cut','v6_execution_records']):problems.append('render integrity failure')
        if contract and validation['preset_background']['status']!='PASS':
            problems.append('preset background integrity failed; retain visible unchanged SUPPORT')
        write(out/'result-availability.json',{'status':'RESULT_AVAILABLE',
              'artifact_kind':'real_material_assembly','image':asset(out/'final-collage.png'),
              'qualification_status':'FAIL' if problems else 'AWAITING_FINAL_REVIEW',
              'issues':problems,'note':'Keep this render locally for review and record any qualification failures.'})
        if problems:raise ValueError('; '.join(problems))
        files={out/'final-collage.png',out/'layers.json',out/'validation.json',Path(plan_path),
               root/'reference-approved.png',Path(run['support_background']['path']),Path(plan['subject_mask'])}
        if contract:
            files.update([out/'preset-background.json',Path(contract['brief']['path']),root/'subject-brief.json'])
        files.update(Path(plan[k]['path']) for k in ['reference_production','source_records','material_candidate_record','material_candidate_review'])
        files.add(Path(plan['material_selection_decision']['path']))
        selected_record=read(plan['material_candidate_record']['path'])
        files.update(Path(selected_record['trial_review'][key]['path']) for key in ('request','binding','assessment'))
        files.add(Path(selected_record['proposal_report']['path']))
        proposal_report=read(selected_record['proposal_report']['path'])
        files.update(Path(row['path']) for row in proposal_report['proposals'].values())
        files.update(Path(p[k]) for p in pieces for k in ['visible_mask','full_mask'])
        files.update([Path(run['approved_guide_reference']['path']),Path(run['guide_review']['path']),root/'guide-record.json'])
        from reference_guides import reviewed_attempt
        guide_item=reviewed_attempt(root,run);guide_req=guide_item['request']
        files.update(Path(run[k]['path']) for k in ('reference_selection','guide_selection') if run.get(k))
        files.update([Path(guide_item['image']['path']),Path(guide_item['comparison']['path']),
                      root/'guide-request.json',Path(guide_req['prompt']).parent/'request.json'])
        files.update([Path(guide_req['prompt']),Path(guide_req['guide_spec_record']['path'])])
        files.update(Path(row['path']) for row in guide_req['images'])
        for l in layers:
            files.update(Path(l[k]) for k in ['piece','ungraded_piece','paper_mask','ink_mask','cut_mask','visible_mask'])
            files.update([Path(l['shadow']['file']),Path(l['source']['path']),Path(l['source']['original_path'])])
        write(out/'asset-hashes.json',[asset(p) for p in sorted(files)])
        write(out/'status.json',{'status':'AWAITING_FINAL_REVIEW'});run.update(status='AWAITING_FINAL_REVIEW',current_version=str(out));write(root/'run.json',run)
        return {'status':'AWAITING_FINAL_REVIEW','version':str(out),'final':str(out/'final-collage.png'),
                'render_cache':cache.stats.copy(),'canvas':assembly['canvas'],'placement':assembly['placement']}
    except Exception as exc:
        failure={'status':'FAILED','error':str(exc)}
        if (out/'final-collage.png').is_file():
            failure['available_result']=asset(out/'final-collage.png')
            write(out/'result-availability.json',{'status':'RESULT_AVAILABLE',
                  'artifact_kind':'real_material_assembly','image':failure['available_result'],
                  'qualification_status':'FAIL','issues':[str(exc)],
                  'note':'Qualification failed. Keep the render and its issues locally for repair.'})
        write(out/'status.json',failure)
        event=checkpoint(root,run,'diagnostic-assembly' if diagnostic else 'fine-assembly',[str(exc)],
                         report=out/'status.json',image=out/'final-collage.png' if (out/'final-collage.png').exists() else None)
        if diagnostic:return {**event,'status':'DIAGNOSTIC_UNVERIFIED' if failure.get('available_result') else event['status'],
                              'version':str(out),'final':str(out/'final-collage.png') if failure.get('available_result') else None,
                              'qualification_status':'FAIL','next_step':event['next_action']}
        raise


def _new_version(root):
    versions = root / 'versions'
    versions.mkdir(exist_ok=True)
    number = max((int(p.name[1:]) for p in versions.glob('v*') if p.name[1:].isdigit()), default=0)
    while True:
        number += 1
        out = versions / f'v{number:02d}'
        try:
            out.mkdir()
        except FileExistsError:
            continue
        return out


@operation('reframe', 'run_path')
def reframe(run_path, version=None, *, orientation=None, scale=None, offset=(0, 0)):
    """Create a reviewable placement revision while reusing the original cut assets."""
    from assembly_core import _compose
    from composition_integrity import preset_background_report
    from delivery_framing import place

    root, run = load(run_path)
    base = version or run.get('current_version')
    if not base:
        raise ValueError('assemble a version before reframing')
    base = (root / base).resolve()
    if base.parent != root / 'versions' or not (base / 'asset-hashes.json').is_file():
        raise ValueError('reframe needs a mechanically valid assembly version from this run')
    assets = read(base / 'asset-hashes.json')
    if any(sha256(row['path']) != row['sha256'] for row in assets):
        raise ValueError('assembly evidence changed since render')
    assembly = read(base / 'layers.json')
    plan = read(assembly['piece_plan']['path'])
    orientation = orientation or assembly.get('placement', {}).get('orientation', run['orientation'])
    assembly = place(assembly, plan, orientation, scale=scale, offset=offset)
    image, subject, plain, _ = _compose(assembly)
    if plain.getbbox() is None:
        raise ValueError('delivery scale leaves no visible paper')
    validation = read(base / 'validation.json')
    validation['preset_background'] = preset_background_report(assembly, run['support_background'], image, subject)
    if validation['preset_background']['status'] != 'PASS':
        raise ValueError('reframed image failed preset background verification')
    out = _new_version(root)
    try:
        write(out / 'layers.json', assembly)
        image.save(out / 'final-collage.png')
        subject.save(out / 'subject.png')
        plain.save(out / 'subject-no-shadow.png')
        write(out / 'validation.json', validation)
        write(out / 'preset-background.json', validation['preset_background'])
        shutil.copytree(base / 'source-evidence', out / 'source-evidence')
        for name in ('coverage.json', 'rendered-features.json', 'rendered-piece-survival.json'):
            shutil.copyfile(base / name, out / name)
        revised = ('layers.json', 'final-collage.png', 'validation.json', 'preset-background.json')
        replaced = {base / name for name in revised}
        write(out / 'asset-hashes.json', [row for row in assets if Path(row['path']) not in replaced]
              + [asset(out / name) for name in revised])
        availability = read(base / 'result-availability.json')
        write(out / 'result-availability.json', {**availability, 'image': asset(out / 'final-collage.png')})
        write(out / 'status.json', {'status': 'AWAITING_FINAL_REVIEW'})
        _, run = load(root)
        run.update(status='AWAITING_FINAL_REVIEW', current_version=str(out))
        write(out / '.run.json', run)
        (out / '.run.json').replace(root / 'run.json')
    except Exception:
        shutil.rmtree(out)
        raise
    return {'status': 'AWAITING_FINAL_REVIEW', 'version': str(out), 'final': str(out / 'final-collage.png'),
            'canvas': assembly['canvas'], 'placement': assembly['placement']}


@operation('review-final', 'run_path')
@timed('assembly.final_validation')
def finish(run_path,assessment):
    from assembly_core import _compose
    from composition_policy import CANVASES
    from iteration_workflow import repair_next_action
    root,run=load(run_path);r=read(assessment);out=Path(r.get('version',run.get('current_version',''))).resolve()
    variations=r.get('accepted_variations',[])
    if not isinstance(variations,list) or any(not isinstance(v,str) or not v.strip() for v in variations):
        raise ValueError('accepted_variations must be a list of nonblank strings')
    r['accepted_variations']=variations
    contract=_composition_contract(root,run)
    if out.parent!=root/'versions':raise ValueError('review must bind an existing run version')
    if r.get('image_sha256')!=sha256(out/'final-collage.png') or r.get('layers_sha256')!=sha256(out/'layers.json'):raise ValueError('final review stale')
    accepted=((out/'final-review.json').exists()
              and read(out/'status.json').get('status') in ('PASS','COMPLETED_WITH_ISSUES'))
    if accepted and (r.get('decision')=='REVISE' or r.get('select_as_best') is not True):
        raise ValueError('an accepted version is immutable; preserve the best and create a new revision')
    if accepted and variations!=read(out/'final-review.json').get('accepted_variations',[]):
        raise ValueError('accepted variation notes are immutable; preserve the accepted review')
    checks=r.get('checks',{})
    if run.get('reference_qualification') in ('CONTINUE_WITH_ISSUES','BUDGET_SELECTED_WITH_ISSUES'):
        resolutions=r.get('reference_issue_resolution',[])
        if len(resolutions)!=len(run.get('reference_remaining_issues',[])) or any(
            x.get('issue')!=issue or x.get('status') not in ('resolved','unresolved') or not x.get('observation')
            for x,issue in zip(resolutions,run.get('reference_remaining_issues',[]))):
            raise ValueError('reassess each carried reference issue on the actual assembly')
        r['remaining_issues']=list(dict.fromkeys(r.get('remaining_issues',[])+[x['issue'] for x in resolutions if x['status']=='unresolved']))
        if r.get('decision')=='ACCEPT' and any(x['status']!='resolved' for x in resolutions):
            raise ValueError('unresolved reference issues cannot become final PASS')
    required=['material_clarity','critical_details','overlap_and_coverage','paper_edges','overall']
    if contract:
        from composition_policy import COMPOSITION_REVIEW_CHECKS, FINAL_READING_CHECKS
        required.extend(COMPOSITION_REVIEW_CHECKS)
        required.extend(FINAL_READING_CHECKS)
        if read(contract['brief']['path']).get('subject_selection', {}).get('interaction_if_moved'):
            required.append('object_interaction')
    if contract and 'input_roles' in read(root/'generation-request.json'):
        from art_direction import REVIEW_CHECKS
        required.extend(REVIEW_CHECKS)
        required.append('theme_and_originality')
    if run.get('artwork_route') == 'album-v2':
        from blind_reading import check_reading
        from thin_structures import check_appearance
        check_reading(r)
        check_appearance(run.get('geometry_review'), r)
        required.extend(['colour_harmony', 'texture_suitability'])
    for key in required:
        if not checks.get(key,{}).get('observation') or checks[key].get('status') not in ['pass','fail','uncertain']:raise ValueError('located visual checks required: '+key)
    if ('object_interaction' in required and checks['object_interaction']['status'] != 'pass'
            and r.get('decision') in ('ACCEPT', 'ACCEPT_WITH_ISSUES')):
        raise ValueError('selected objects and their interaction must read in the final thumbnail; revise the composition')
    comparison=r.get('comparison',{})
    if comparison.get('reference_sha256')!=sha256(root/'reference-approved.png') or not comparison.get('observation'):
        raise ValueError('final review requires a located comparison with the approved reference')
    if not {'thumbnail','delivery','detail'}<=set(comparison.get('inspected_scales',[])):
        raise ValueError('compare the whole fine assembly at thumbnail, delivery and detail scale')
    if r.get('decision') not in ('ACCEPT','ACCEPT_WITH_ISSUES','REVISE'):
        raise ValueError('explicit final ACCEPT, ACCEPT_WITH_ISSUES or REVISE required')
    best=run.get('best_valid_version')
    if best and Path(best).resolve()!=out:
        if comparison.get('previous_best_image_sha256')!=sha256(Path(best)/'final-collage.png'):
            raise ValueError('compare this version with the retained best valid image')
    integrity=read(out/'validation.json');assembly=read(out/'layers.json')
    if assembly['canvas'] != CANVASES.get(assembly.get('placement', {}).get('orientation')):
        raise ValueError('reframe the collage on the standard delivery canvas before final review')
    if contract:
        from composition_integrity import preset_background_report
        background=preset_background_report(assembly,run['support_background'],Image.open(out/'final-collage.png'))
        if background['status']!='PASS' or integrity.get('preset_background',{}).get('status')!='PASS':
            raise ValueError('preset background cannot be certified. Use share-result to export the render locally with its failed checks')
    availability=read(out/'result-availability.json') if (out/'result-availability.json').exists() else {}
    if availability.get('qualification_status')=='FAIL':
        raise ValueError('version cannot be certified. Use share-result to export the render locally with its failed checks')
    from material_selection import validate_selection
    validate_selection(read(assembly['piece_plan']['path']), run)
    for row in read(out/'asset-hashes.json'):
        if sha256(row['path'])!=row['sha256']:raise ValueError('delivered asset changed: '+row['path'])
    if integrity['coverage']['status']!='PASS' or integrity['source_issues']:raise ValueError('version cannot be certified. Use share-result to export the render locally with its failed checks')
    if not np.array_equal(np.asarray(Image.open(out/'final-collage.png')),np.asarray(_compose(assembly)[0])):raise ValueError('final layers changed')
    for l in assembly['layers']:
        source=l['source']
        if sha256(source['path'])!=source['sha256'] or sha256(source['original_path'])!=source['original_sha256']:raise ValueError('source changed')
    if r.get('decision')!='REVISE' and checks['material_clarity']['status']!='pass':
        event=checkpoint(root,run,'material-clarity',[checks['material_clarity']['observation']],report=assessment,image=out/'final-collage.png')
        return {**event,'qualification_status':'FAIL','version':str(out),'next_step':event['next_action']}
    if r['decision']=='REVISE':
        if not r.get('remaining_issues') or not r.get('actions'):
            raise ValueError('visual rejection needs located issues and corrective actions')
        write(out/'final-review.json',r);write(out/'status.json',{'status':'NEEDS_FINE_REVISION'})
        # A rejected render cannot replace the delivery or the previous best.
        run['status']='NEEDS_FINE_REVISION';write(root/'run.json',run)
        return {'status':'NEEDS_FINE_REVISION','version':str(out),'report':str(out/'final-review.json'),
                'remaining_issues':r['remaining_issues'],'best_valid_version':run.get('best_valid_version'),
                'next_step':('Repair the located source choices on the locked masks, reassemble and obtain a fresh blind reading.'
                             if run.get('artwork_route') == 'album-v2' else repair_next_action('final-review'))}
    status='PASS' if all(v['status']=='pass' for v in checks.values()) and not integrity.get('material_issues') else 'COMPLETED_WITH_ISSUES'
    if r['decision']=='ACCEPT' and (status!='PASS' or r.get('remaining_issues')):
        raise ValueError('unresolved visual issues cannot be accepted as PASS')
    if r['decision']=='ACCEPT_WITH_ISSUES':status='COMPLETED_WITH_ISSUES'
    if not isinstance(r.get('select_as_best'),bool):raise ValueError('explicit select_as_best required')
    if not run.get('best_valid_version') and not r['select_as_best']:
        raise ValueError('choose an initial best valid version explicitly')
    delivered = assembly if r['select_as_best'] else read(Path(best)/'layers.json')
    if delivered['canvas'] not in CANVASES.values():
        raise ValueError('select a reviewed version on the standard delivery canvas')
    if r['select_as_best'] and not r.get('selection_reason'):
        raise ValueError('best version selection needs a visual comparison reason')
    if status!='PASS' and not r.get('remaining_issues'):raise ValueError('unresolved visual issues must be disclosed')
    r['remaining_issues']=list(dict.fromkeys(r.get('remaining_issues',[])+integrity.get('material_issues',[])))
    if accepted:
        old_review=read(out/'final-review.json')
        if status!=read(out/'status.json')['status'] or r['remaining_issues']!=old_review.get('remaining_issues',[]):
            raise ValueError('accepted visual review is immutable; reselect it without changing its status/issues')
    else:
        write(out/'final-review.json',r);write(out/'status.json',{'status':status})
    history=read(root/'version-selection.json') if (root/'version-selection.json').exists() else {'versions':[]}
    history['versions'].append({'version':str(out),'status':status,'review':asset(out/'final-review.json'),
                               **({'reselection':True,'comparison':r['comparison'],'reason':r['selection_reason']} if accepted else {})})
    # Selection is explicit: no latest-version auto promotion over a better valid result.
    select=r.get('select_as_best',run.get('best_valid_version') is None)
    if select:
        if not r.get('selection_reason'):raise ValueError('best version selection needs visual reason')
        run['best_valid_version']=str(out);history['selected']=str(out);history['reason']=r['selection_reason']
    write(root/'version-selection.json',history)
    best=Path(run['best_valid_version']);best_status=read(best/'status.json')['status']
    manifest={'status':best_status,'rules_version':run['rules_version'],'workflow':WORKFLOW,'canvas':delivered['canvas'],
              'final_image':asset(best/'final-collage.png'),
              'layers':asset(best/'layers.json'),'reference':asset(root/'reference-approved.png'),
              'integrity':asset(best/'validation.json'),'visual_review':asset(best/'final-review.json'),'selection':asset(root/'version-selection.json'),
              'remaining_issues':read(best/'final-review.json').get('remaining_issues',[]),
              'accepted_variations':read(best/'final-review.json').get('accepted_variations',[])}
    write(root/'delivery-manifest.json',manifest);run['status']=best_status;write(root/'run.json',run)
    manifest['viewer']=str(write_viewer(root,best));write(root/'delivery-manifest.json',manifest)
    if best_status!='PASS':
        event=checkpoint(root,run,'final-review',manifest['remaining_issues'],report=assessment,image=best/'final-collage.png')
        return {**manifest,'status':event['status'],'version_status':best_status,'next_step':event['next_action']}
    return manifest

def write_viewer(root,best):
    import os,html
    root=Path(root);best=Path(best);a=read(best/'layers.json');rv=read(best/'final-review.json');w,h=a['canvas']
    relative=lambda p:os.path.relpath(p,root)
    rows=[{'id':l['id'],'family':l['family'],'src':relative(l['piece']),'evidence':relative(best/'source-evidence'/f"{l['id']}.png")} for l in a['layers']]
    final=relative(best/'final-collage.png');ref='reference-approved.png';issues=''.join('<li>'+html.escape(s)+'</li>' for s in rv.get('remaining_issues',[]))
    variations=''.join('<li>'+html.escape(s)+'</li>' for s in rv.get('accepted_variations',[]))
    variations=('<section><h2>可接受差异（不影响通过）</h2><ul>'+variations+'</ul></section>') if variations else ''
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>拼贴 · 参考与真实素材</title><style>body{max-width:1240px;margin:30px auto;padding:0 24px;background:#f5f1e8;color:#302e29;font:16px/1.7 system-ui}h1{font-size:28px}img{max-width:100%;height:auto}.grid{display:grid;grid-template-columns:1fr 1fr;gap:22px}.scroll{overflow:auto}.native{max-width:none}select,button{font:inherit;padding:6px 10px}a{color:#72512d}@media(max-width:760px){.grid{grid-template-columns:1fr}}</style><h1>参考与真实素材拼贴</h1><p>__COUNT__ 片独立纸片 · __WIDTH__ × __HEIGHT__ · 可逐片查看素材</p><div class="grid"><div><img src="__REF__"><p>细描边模型参考</p></div><div><a href="__FINAL__"><img src="__FINAL__"></a><p>真实素材精拼</p></div></div><p><a href="__FINAL__">原尺寸成品</a> · <a href="delivery-manifest.json">交付与完整性记录</a> · <a href="prompt.txt">生成提示词</a> · <a href="generation-request.json">实际输入</a></p><ul>__ISSUES__</ul>__VARIATIONS__<h2>原尺寸查看</h2><button id="fit">适应宽度</button> <button id="native">100%</button><div class="scroll"><img id="art" src="__FINAL__" width="__WIDTH__" height="__HEIGHT__"></div><h2>逐片素材</h2><select id="pick"><option value="">选择纸片</option></select><div class="scroll"><img id="evidence" class="native" hidden></div><script>const rows=__ROWS__,pick=document.getElementById('pick'),ev=document.getElementById('evidence'),art=document.getElementById('art');for(const r of rows)pick.add(new Option(r.id+' · '+r.family,r.id));pick.onchange=()=>{const r=rows.find(r=>r.id===pick.value);ev.hidden=!r;if(r)ev.src=r.evidence};document.getElementById('fit').onclick=()=>art.classList.remove('native');document.getElementById('native').onclick=()=>art.classList.add('native');</script></html>'''
    if a.get('reference_route',{}).get('mode')=='art-then-guide':
        page=page.replace('细描边模型参考','参考原画（无分割线）')
        page=page.replace('<h2>原尺寸查看</h2>',
            '<details><summary>模型补线图 · 仅用于分片</summary><img src="guide-reference-approved.png">'
            '<p><a href="guide-request.json">补线实际输入</a> · '
            '<a href="guide-record.json">补线与审核记录</a></p></details><h2>原尺寸查看</h2>')
    for key,val in {'__COUNT__':len(rows),'__WIDTH__':w,'__HEIGHT__':h,'__REF__':ref,'__FINAL__':final,'__ISSUES__':issues,'__VARIATIONS__':variations,'__ROWS__':json.dumps(rows)}.items():page=page.replace(key,str(val))
    (root/'index.html').write_text(page);(root/'viewer-check.js').write_text(page.split('<script>')[1].split('</script>')[0]);return root/'index.html'
