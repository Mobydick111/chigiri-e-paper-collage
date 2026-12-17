"""Agent-owned v16 material choices; allocation may reject, never substitute.

Search evidence remains immutable. A decision binds its exact report and every
chosen candidate; numeric ranking alone cannot freeze a production selection.
"""
from __future__ import annotations
from workflow_timing import timed

from workflow_metrics import measured, operation
import copy
import json
from contextlib import nullcontext
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from assembly_core import asset, _geometry
from material_cache import PIECE_CACHE_VERSION
from material_candidates import (index_sources, conservative_footprint, footprints_overlap,
                                 check_recorded_grades, incompatible_grade_ids,
                                 allocate_candidates, _candidate_sheet,
                                 _freeze_material, _public, _checked_asset, FOOTPRINT_RULE,
                                 index_candidate_ids, _array_hash)
from source_workflow import read_json as read, write_json as write, sha256


def _grade_summary(selected):
    fits={key:row['grade_fit'] for key,row in selected.items()}
    limited=sorted((k for k,fit in fits.items() if fit['limited']),
                   key=lambda k:(-fits[k]['delta_e76'],k))
    return dict(grade_fit=fits, limited_piece_ids=limited)


def _photo_comparisons(selected, proposals, locked):
    """Find one independently usable, wider view on the same stock per cut."""
    comparisons = {}
    for key, row in selected.items():
        if key in locked or row.get('role', {}).get('texture_class') != 'photo':
            continue
        detail = row['grading_diagnostics']['graded_highpass_mean']
        for other in sorted(proposals[key], key=lambda r: -r['score']):
            if (other['source_crop_id'] != row['source_crop_id'] or
                    other['scale'] <= row['scale'] or
                    other.get('features', {}).get('photo_colour_risk', 0.) > 1. or
                    other['grading_diagnostics']['graded_highpass_mean'] <= detail or
                    other['grade_fit']['delta_e76'] > row['grade_fit']['delta_e76'] + 3 or
                    other.get('motif_coverage', 0) < row.get('motif_coverage', 0)):
                continue
            if any(footprints_overlap(other['footprint'], c['footprint'])
                   for k, c in selected.items() if k != key):
                continue
            comparisons[key] = dict(candidate_id=other['id'],
                area_ratio=(other['scale']/row['scale'])**2,
                graded_detail=[detail, other['grading_diagnostics']['graded_highpass_mean']],
                delta_e76=[row['grade_fit']['delta_e76'], other['grade_fit']['delta_e76']],
                sheet=other['evidence']['sheet'])
            break
    return comparisons


def validate_selection(plan, run=None):
    """A v16 render must replay an explicit, exact Agent selection."""
    record = read(_checked_asset(plan['material_candidate_record']))
    if record.get('decision_contract_version') != 2:
        raise ValueError('v16 requires choose-materials, not an automatic allocation')
    report = read(_checked_asset(record['proposal_report']))
    decision_asset = plan.get('material_selection_decision')
    if decision_asset != record.get('selection_decision'):
        raise ValueError('material selection binding changed')
    decision = read(_checked_asset(decision_asset))
    if decision.get('report_sha256') != record['proposal_report']['sha256']:
        raise ValueError('material proposal decision stale')
    if decision.get('decision') != 'SELECT' or decision.get('native_size_inspected') is not True:
        raise ValueError('material choices were not selected by Agent inspection')
    selected = record['allocation']['selected']
    if report.get('trial_board') or report.get('grouping', {}).get('directed_piece_ids'):
        if report.get('trial_board'):
            _checked_asset(report['trial_board'])
        _checked_asset(report['selection_preview'])
        if decision.get('native_preview'):
            exact = read(_checked_asset(decision['native_preview']))
            _checked_asset(exact['canvas_image'])
            if exact.get('candidate_ids') != {k:row['id'] for k,row in selected.items()}:
                raise ValueError('native preview bindings changed')
    if set(selected) != set(decision.get('pieces', {})):
        raise ValueError('material selection piece identities changed')
    for key, candidate in selected.items():
        if decision['pieces'][key].get('candidate_id') != candidate['id']:
            raise ValueError('allocated material differs from the Agent choice')
        if candidate.get('agent_frame') != decision['pieces'][key].get('agent_frame'):
            raise ValueError('allocated frame differs from the Agent choice')
    from trial_review import validate_receipt
    validate_receipt(record, decision, run)
    return selected


def preflight_material_binding(plan, reference, preset, pieces, visible, full):
    """Check assembly's reviewed material contract after a coverage repair."""
    from assembly_core import _paper_box
    from material_candidates import validate_material_plan
    ids = [str(piece['id']) for piece in pieces]
    try:
        invalid = incompatible_grade_ids(validate_selection(plan))
        if invalid:
            return dict(status='NEEDS_MATERIAL_REVISION', affected_piece_ids=invalid,
                        issues=['Refit cuts that exceed automatic grading limits.'])
        records = read(_checked_asset(plan['source_records']))
        sources = {str(piece['id']): records[piece['source_crop_id']] for piece in pieces}
        margin = max(1, round(preset['geometry']['asset_margin_px'] * plan['spatial_scale']))
        boxes = {key: _paper_box(full[key], reference.size, margin) for key in ids}
    except (OSError, ValueError, KeyError) as error:
        return dict(status='NEEDS_MATERIAL_REVISION', affected_piece_ids=ids, issues=[str(error)])
    try:
        validate_material_plan(plan, reference, sources, visible, full, boxes)
    except (OSError, ValueError, KeyError) as error:
        affected = []
        for key in ids:
            try:
                validate_material_plan(plan, reference, sources, visible, full, boxes,
                                       require_review=False, retained_ids={key})
            except (OSError, ValueError, KeyError):
                affected.append(key)
        return dict(status='NEEDS_MATERIAL_REVISION', affected_piece_ids=affected or ids,
                    issues=[str(error)])
    return dict(status='VALID', affected_piece_ids=[], issues=[])


def source_context(candidate, source_index, full, box, output):
    """Overview of the actual footprint, in addition to native-size cut evidence."""
    existing = candidate.get('evidence', {}).get('source_context')
    if existing:
        # Cached candidates are dependency-bound and re-filtered by search;
        # verify the actual evidence bytes instead of redrawing the same image.
        _checked_asset(existing)
        return
    entry = source_index[candidate['source_crop_id']]
    if '_overview' not in entry:
        overview = entry['_image'].copy()
        overview.thumbnail((600, 400))
        entry['_overview'] = overview
    image = entry['_overview'].copy()
    ratio = np.divide(image.size, entry['_image'].size)
    draw = ImageDraw.Draw(image)
    a, b, c, d = box
    contours, _ = cv2.findContours(np.uint8(full[b:d, a:c]), cv2.RETR_LIST,
                                  cv2.CHAIN_APPROX_SIMPLE)
    matrix = np.asarray(candidate['source_from_local_affine']).reshape(2, 3)
    for contour in contours:
        xy = (np.c_[contour[:, 0, :] + .5, np.ones(len(contour))] @ matrix.T)*ratio
        if len(xy) > 1:
            draw.line([tuple(v) for v in np.vstack([xy, xy[:1]])],
                      fill=(255, 90, 0), width=2)
    path = Path(output) / (candidate['id'] + '-source-context.png')
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, compress_level=1)
    candidate.setdefault('evidence', {})['source_context'] = asset(path)


def planning_dependencies(root, plan, records):
    """Verify real files without decoding images or rebuilding geometry.

    The report/preset/ledger hashes bind metadata. These transitive dependencies
    bind the original stock, effective files and reviewed geometry pixels.
    """
    dependencies = {}
    def add(path, expected):
        path = Path(path)
        if not path.is_absolute():
            path = Path(root)/path
        if not expected:
            raise ValueError('missing planning dependency hash: '+str(path))
        row = dict(path=str(path.resolve()), sha256=expected)
        if not path.is_file() or sha256(path) != expected:
            raise ValueError('planning source/geometry dependency hash changed: '+str(path))
        dependencies[row['path']] = row
    for rec in records.values():
        add(rec['original_path'], rec['original_sha256'])
        add(rec['path'], rec['sha256'])
        if rec.get('valid_mask'):
            add(rec['valid_mask']['path'], rec['valid_mask']['sha256'])
    if plan.get('overlap_policy') != 'ordered-underlap-v1':
        raise ValueError('cached planning requires reviewed ordered geometry')
    add(plan['subject_mask'], plan['subject_mask_sha256'])
    for piece in plan['pieces']:
        for name in ('visible_mask', 'full_mask'):
            add(piece[name], piece[name+'_sha256'])
    for name in ('outline_plan', 'labels'):
        if plan.get(name):
            add(plan[name]['path'], plan[name]['sha256'])
    return [dependencies[key] for key in sorted(dependencies)]


@measured('evidence_io')
@timed('materials.selection_canvas')
def selection_canvas(out, root, selected, visible, boxes, size, previous_previews):
    """Preview actual graded pieces together at delivery size, before finishing."""
    support = read(root/'run.json')['support_background']
    crops = {}
    for key in selected:
        a, b, c, d = boxes[key]
        crops[key] = np.uint8(visible[key][b:d, a:c])*255
    binding = dict(canvas=list(size), support=support['sha256'], pieces={
        key: dict(box=list(boxes[key]), visible=_array_hash(crops[key]),
                  graded=row['evidence']['graded']['sha256'])
        for key, row in selected.items()})
    reuse = None
    for previous in previous_previews:
        try:
            record = read(_checked_asset(previous))
            if record.get('canvas_binding') == binding:
                _checked_asset(record['canvas_image'])
                return record['canvas_image'], binding
            old = record.get('canvas_binding', {})
            if (old.get('canvas') == binding['canvas'] and old.get('support') == binding['support']
                    and old.get('pieces', {}).keys() == binding['pieces'].keys()
                    and all((old['pieces'][k]['box'], old['pieces'][k]['visible']) ==
                            (r['box'], r['visible']) for k,r in binding['pieces'].items())):
                unchanged = {k for k,r in binding['pieces'].items() if old['pieces'][k] == r}
                if unchanged and (not reuse or len(unchanged) > len(reuse[1])):
                    reuse = _checked_asset(record['canvas_image']), unchanged
        except (OSError, ValueError, KeyError):
            continue
    with Image.open(reuse[0] if reuse else _checked_asset(support)) as background:
        preview = background.convert('RGB').resize(size, Image.Resampling.LANCZOS)
    for key, row in selected.items():
        if reuse and key in reuse[1]:
            continue
        # The selection step has already checked and decoded these exact candidates.
        loaded = row.get('_graded')
        with (nullcontext(loaded) if loaded is not None else Image.open(_checked_asset(row['evidence']['graded']))) as graded:
            mask = Image.fromarray(crops[key])
            if graded.size != mask.size:
                raise ValueError(f'Material preview crop dimensions differ from its mask: {key}')
            preview.paste(graded, tuple(boxes[key][:2]), mask)
    path = out/'selection-canvas.png'
    preview.save(path, compress_level=1)
    return asset(path), binding


def save_search(out, root, plan, proposals, diagnostics, index, full, boxes,
                preset, locked=None, *, visible, previous_previews=(), allocation=None, packing=None, compact=False,
                grouping=None, parent=None):
    """Save proposals, not an allocated/frozen production plan."""
    out = Path(out)
    (out / 'proposal-records').mkdir(parents=True, exist_ok=True)
    for key, candidates in proposals.items():
        indexed = index_candidate_ids(candidates)
        path = out / 'proposal-records' / f'{key}.json'
        if path.exists():
            record = read(path)
        else:
            record = {'piece_id': key, 'binding': {}, 'diagnostics': diagnostics[key]}
        raw_candidates = index_candidate_ids(record.get('raw_candidates', []))
        for candidate_id, candidate in indexed.items():
            source_context(candidate, index, full[key], boxes[key], out / 'proposal-evidence' / key)
            if candidate_id in raw_candidates:
                raw_candidates[candidate_id].setdefault('evidence', {})['source_context'] = candidate['evidence']['source_context']
        record['candidates'] = _public(candidates)
        write(path, record, compact=compact)
    clean = copy.deepcopy(plan)
    for field in ('material_candidate_record', 'material_candidate_review',
                  'material_selection_decision'):
        clean.pop(field, None)
    for piece in clean['pieces']:
        piece.pop('frozen_material', None)
    clean['rules_version'] = 16
    write(out / 'proposal-piece-plan.json', clean)
    empty = [key for key, candidates in proposals.items() if not candidates]
    grouping = grouping or {}
    report = {
        'grouping': grouping, 'local_comparison': parent,
        'version': 3, 'footprint_rule':FOOTPRINT_RULE, 'candidate_policy':PIECE_CACHE_VERSION,
        'status': 'NEEDS_MATERIAL_REVISION' if empty else 'AWAITING_MATERIAL_SELECTION',
        'inputs': {'piece_plan': asset(out / 'proposal-piece-plan.json'),
                   'reference': asset(out / 'reference-production.png'),
                   'source_ledger': asset(out / 'sources.json'),
                   'preset': asset(out / 'render-preset.json')},
        'proposals': {key: asset(out / 'proposal-records' / f'{key}.json')
                      for key in proposals},
        'locked_piece_ids': sorted(locked or {}), 'diagnostics': diagnostics,
        'failed_piece_ids': empty,
        'note': 'Scores are search hints. Choose candidate IDs, or reject all. '
                'No production material is selected or approved by this report.'}
    from material_planning import plan_candidates
    if allocation is None:
        allocation=plan_candidates(proposals,locked=locked or {})
    if packing is not None:
        write(out/'stock-packing.json',packing)
        report['stock_packing']=asset(out/'stock-packing.json')
        allocation['stock_packing']=report['stock_packing']
    selected=allocation.pop('selected')
    alternatives=allocation.pop('alternatives',[])
    allocation.update(**_grade_summary(selected),candidate_ids={key:row['id'] for key,row in selected.items()},
        inputs=report['inputs'],proposals=report['proposals'],
        dependencies=planning_dependencies(root, clean, read(out/'sources.json')),
        selected_evidence={key:row['evidence'] for key,row in selected.items()},
        alternatives=[{'score':row['score'],'candidate_ids':{key:c['id'] for key,c in row['selected'].items()}}
                      for row in alternatives])
    if selected:
        focus={str(piece_id) for feature in clean.get('critical_features',[]) for piece_id in feature.get('ids',[])}
        preview={}
        for key,row in selected.items():
            preview[key]={name:row.get(name) for name in ('id','agent_frame','source_crop_id','rotation_degrees','scale',
                          'native_source_pixels_per_final_pixel','evidence','grade_fit')}
            for name in ('visible_source_fraction', 'photo_colour_risk',
                         'off_palette_fraction', 'largest_off_palette_fraction', 'largest_lightness_island'):
                if name in row.get('features', {}):
                    preview[key][name] = row['features'][name]
        canvas, binding = selection_canvas(out, root, selected, visible, boxes, tuple(clean['canvas']),
                                           previous_previews)
        from material_trials import board
        from material_groups import review_reasons
        trial = board(out, root, clean, grouping, alternatives, canvas, boxes, visible,
                      previous_previews, parent)
        if trial:
            report['trial_board'] = trial['trial_board']
        comparisons = _photo_comparisons(selected, proposals, locked or {})
        flags = review_reasons(clean, grouping, selected, visible,
                               parent['changed_piece_ids'] if parent else (), comparisons)
        from material_framing import comparisons as framing_comparisons
        frames = framing_comparisons(out, canvas, proposals, selected, visible, boxes)
        write(out/'selection-preview.json',dict(framing=frames, critical_piece_ids=sorted(focus),pieces=preview,
              wider_photo_options=comparisons,
              limited_piece_ids=allocation['limited_piece_ids'],
              individual_review=flags, grouping=grouping, **trial,
              canvas_image=canvas, canvas_binding=binding,
              note='Inspect the whole native-size canvas for interacting stock issues, then confirm the affected raw and graded cuts. Collect related fixes before another search. This preview uses reviewed visible masks before paper edges and shadows.'))
        report['selection_preview']=asset(out/'selection-preview.json')
    write(out/'allocation-precheck.json',allocation)
    if not empty and allocation['status'] == 'NEEDS_CANDIDATE_EXPANSION':
        report['status'] = 'NEEDS_CANDIDATE_EXPANSION'
    report['allocation_precheck']=asset(out/'allocation-precheck.json')
    write(out / 'material-search.json', report)
    return {'status': report['status'],
            'piece_plan': str(out / 'proposal-piece-plan.json'),
            'report': str(out / 'material-search.json'),
            'allocation_precheck':report['allocation_precheck'],
            **({'selection_preview':report['selection_preview']} if selected else {}),
            **({'trial_board':report['trial_board']} if 'trial_board' in report else {}),
            'allocation_status':allocation['status'],
            'directed_piece_ids':grouping.get('directed_piece_ids', []),
            'limited_piece_ids':allocation['limited_piece_ids'],
            'solution_count':allocation['solution_count'],
            'empty_piece_ids':allocation['empty_piece_ids'],
            'conflicting_piece_ids':allocation['conflicting_piece_ids'],
            'unchecked_piece_ids':allocation['unchecked_piece_ids'],
            'lock_blocked_piece_ids':allocation['lock_blocked_piece_ids'],
            'packing_unresolved_piece_ids':packing['unresolved_piece_ids'] if packing else [],
            **({'stock_packing':report['stock_packing']} if packing else {}),
            'cache_hits':sum(bool(row.get('cache_hit')) for row in diagnostics.values()),
            'searched_piece_count':sum(row.get('cache_hit') is False or bool(row.get('lock_expansion'))
                                       or bool(row.get('packing_evaluations'))
                                       for row in diagnostics.values()),
            'next_step': ('Inspect framing, native cuts, the whole canvas and wider_photo_options. Confirm exact IDs and frame numbers or adjust the affected material group.'
                if selected else
                'Repair the empty candidate lists first; other unchecked pieces are not confirmed conflicts. Retain their candidates and locked stock.' if allocation['empty_piece_ids'] else
                'Inspect the unresolved stock-packing pieces and rejection diagnostics; adjust only their allowed crops, directions or grading, then search again. Retain locked stock; do not repeat the unchanged search.' if packing else
                'Expand candidates for the located conflicts; unchecked pieces have no confirmed conflict. Use search-materials with stock_packing settings for bounded full-cut repair within the approved geometry.')}


@operation('plan-materials', 'root')
@measured('search_allocation')
@timed('materials.plan')
def plan_materials(root, search_report, output_dir, seconds=15., seed=0, preview_choices=None):
    """Propose a complete stock-safe choice; never freeze or approve it."""
    from material_planning import plan_candidates
    root, out = Path(root), Path(output_dir).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh material-planning folder')
    report_path = Path(search_report).resolve()
    report = read(report_path)
    if report.get('version') != 3:
        raise ValueError('plan-materials requires a v16 proposal report')
    if report.get('footprint_rule')!=FOOTPRINT_RULE:
        raise ValueError('footprint rule changed; search materials again before planning')
    if report.get('candidate_policy')!=PIECE_CACHE_VERSION:
        raise ValueError('Candidate ranking changed. Search materials again before planning.')
    for row in [*report['inputs'].values(), *report['proposals'].values()]:
        _checked_asset(row)
    plan = read(report['inputs']['piece_plan']['path'])
    if sha256(root/'reference-approved.png') != plan['reference']['sha256']:
        raise ValueError('planner is not bound to this approved reference')
    from material_cache import cache_home
    run=read(root/'run.json')
    records = read(report['inputs']['source_ledger']['path'])
    from album_workflow import check_geometry
    use_cache = report.get('allocation_precheck') and seconds==15. and seed==0 and not preview_choices
    if not use_cache:
        check_geometry(run, plan, report['inputs']['piece_plan']['path'])
    if preview_choices:
        return preview_exact(root, report_path, report, plan, out, read(preview_choices))
    if use_cache:
        cached=read(_checked_asset(report['allocation_precheck']))
        if cached.get('inputs') != report['inputs'] or cached.get('proposals') != report['proposals']:
            raise ValueError('cached precheck binding differs from this search')
        if cached.get('dependencies') != planning_dependencies(root, plan, records):
            raise ValueError('cached precheck dependencies changed')
        check_geometry(run, plan, report['inputs']['piece_plan']['path'], cached=True)
        if cached.get('status')=='NEEDS_VISUAL_REVIEW' and set(cached.get('candidate_ids',{}))!=set(report['proposals']):
            raise ValueError('cached precheck is not a complete allocation')
        for evidence in cached.get('selected_evidence',{}).values():
            for row in evidence.values():_checked_asset(row)
        for key,cid in cached.get('candidate_ids',{}).items():
            candidates=read(report['proposals'][key]['path'])['candidates']
            if cid not in index_candidate_ids(candidates):
                raise ValueError('cached allocation candidate changed')
        out.mkdir(parents=True,exist_ok=True)
        write(out/'material-plan.json',{**cached,'proposal_report':asset(report_path),
            'reused_precheck':report['allocation_precheck']})
        return {'status':cached['status'],'report':str(out/'material-plan.json'),'reused_precheck':True,
                'limited_piece_ids':cached['limited_piece_ids']}
    index=index_sources(records,require_resolution_metadata=True,disk_cache=cache_home(root,run),derive_texture=False)
    reference = Image.open(report['inputs']['reference']['path']).convert('RGB')
    preset = read(report['inputs']['preset']['path'])
    pieces, _, _, full = _geometry(root, plan, reference, preset)
    margin = max(1, round(preset['geometry']['asset_margin_px'] * plan['spatial_scale']))
    pool = {}
    for piece in pieces:
        key = str(piece['id'])
        ys, xs = np.where(full[key])
        a, b = max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin)
        c, d = min(reference.width, int(xs.max()) + margin + 1), min(reference.height, int(ys.max()) + margin + 1)
        pool[key] = read(report['proposals'][key]['path'])['candidates']
        for candidate in index_candidate_ids(pool[key]).values():
            for evidence in candidate['evidence'].values():
                _checked_asset(evidence)
            candidate['footprint'] = conservative_footprint(
                index[candidate['source_crop_id']], full[key][b:d, a:c],
                candidate['source_from_local_affine'], candidate['sampling_algorithm'])
    # Locked proposal pools must contain the exact retained reservation.
    locked = {}
    for key in report.get('locked_piece_ids', []):
        if len(pool[key]) != 1:
            raise ValueError('locked piece must have one exact retained candidate')
        locked[key] = pool[key][0]
    result = plan_candidates(pool, seconds=seconds, seed=seed, locked=locked,
                             focus=report.get('grouping', {}).get('focus_piece_ids', []))
    selected = result.pop('selected')
    alternatives=result.pop('alternatives',[])
    result['alternatives']=[{'score':row['score'],'candidate_ids':{key:c['id'] for key,c in row['selected'].items()}}
                            for row in alternatives]
    result.update(**_grade_summary(selected), proposal_report=asset(report_path),
                  wider_photo_options=_photo_comparisons(selected, pool, locked),
                  candidate_ids={key: row['id'] for key, row in selected.items()},
                  selected_evidence={key: row['evidence'] for key, row in selected.items()})
    out.mkdir(parents=True, exist_ok=True)
    write(out / 'material-plan.json', result)
    response = {'status': result['status'], 'report': str(out / 'material-plan.json'),
                'limited_piece_ids':result['limited_piece_ids']}
    from iteration_workflow import checkpoint
    run = read(root/'run.json')
    if not selected:
        response['repair_checkpoint'] = checkpoint(root, run, 'material-allocation',
            ['No complete legal allocation in this bounded search. Expand the permitted material alternatives.'],
            report=out/'material-plan.json')
        response['next_step'] = response['repair_checkpoint']['next_action']
    return response


@operation('choose-materials', 'root')
@timed('materials.select')
def choose(root, search_report, decisions, output_dir):
    """Freeze exact Agent choices only if their combined physical stock is legal."""
    root, out = Path(root), Path(output_dir).resolve()
    report_path = Path(search_report).resolve()
    report, decision = read(report_path), read(decisions)
    if report.get('version') != 3:
        raise ValueError('choose-materials requires a v16 proposal report')
    if report.get('footprint_rule')!=FOOTPRINT_RULE:
        raise ValueError('footprint rule changed; search materials again before selecting')
    if report.get('candidate_policy')!=PIECE_CACHE_VERSION:
        raise ValueError('Candidate ranking changed. Search materials again before selection.')
    if decision.get('report_sha256') != sha256(report_path):
        raise ValueError('material selection decision is stale')
    if not isinstance(decision.get('reviewer'), str) or not decision['reviewer'].strip():
        raise ValueError('material selection requires an Agent reviewer')
    for row in report['inputs'].values():
        _checked_asset(row)
    for row in report['proposals'].values():
        _checked_asset(row)
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh material-selection folder')
    if decision.get('decision') in ('REVISE', 'REJECT'):
        if not decision.get('issues') or not decision.get('actions'):
            raise ValueError('rejected materials need located issues and corrective actions')
        out.mkdir(parents=True, exist_ok=True)
        write(out / 'selection-decision.json', decision)
        return {'status': 'NEEDS_MATERIAL_REVISION',
                'report': str(out / 'selection-decision.json')}
    if decision.get('decision') != 'SELECT' or decision.get('native_size_inspected') is not True:
        raise ValueError('explicit SELECT and native-size inspection required')
    if set(decision.get('pieces', {})) != set(report['proposals']):
        raise ValueError('choose one exact candidate for every piece, or reject the search')
    plan = read(report['inputs']['piece_plan']['path'])
    reference = Image.open(report['inputs']['reference']['path']).convert('RGB')
    if sha256(root / 'reference-approved.png') != plan['reference']['sha256']:
        raise ValueError('selection is not bound to this approved reference')
    records = read(report['inputs']['source_ledger']['path'])
    index = index_sources(records, require_resolution_metadata=True, derive_texture=False)
    preset = read(report['inputs']['preset']['path'])
    pieces, target, visible, full = _geometry(root, plan, reference, preset)
    margin = max(1, round(preset['geometry']['asset_margin_px'] * plan['spatial_scale']))
    boxes, pool = {}, {}
    for piece in pieces:
        key = str(piece['id'])
        ys, xs = np.where(full[key])
        box = [max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin),
               min(reference.width, int(xs.max()) + margin + 1),
               min(reference.height, int(ys.max()) + margin + 1)]
        boxes[key] = box
        row = decision['pieces'][key]
        proposals = read(report['proposals'][key]['path'])
        candidates = index_candidate_ids(proposals['candidates'])
        cid = row.get('candidate_id')
        if cid not in candidates:
            raise ValueError(f'{key}: unknown or rejected candidate ID')
        candidate = copy.deepcopy(candidates[cid])
        if row.get('agent_frame') != candidate.get('agent_frame'):
            raise ValueError(f'{key}: confirm the inspected agent_frame for the chosen candidate')
        for evidence in candidate['evidence'].values():
            _checked_asset(evidence)
        a, b, c, d = box
        candidate['_raw'] = Image.open(candidate['evidence']['raw']['path']).convert('RGB')
        candidate['_graded'] = Image.open(candidate['evidence']['graded']['path']).convert('RGB')
        candidate['_reference'] = reference.crop(box)
        candidate['_visible'] = visible[key][b:d, a:c]
        candidate['footprint'] = conservative_footprint(
            index[candidate['source_crop_id']], full[key][b:d, a:c],
            candidate['source_from_local_affine'], candidate['sampling_algorithm'])
        pool[key] = [candidate]
    from material_groups import expand_evidence, review_reasons
    grouping = report.get('grouping', {})
    parent = report.get('local_comparison')
    picks = {key: rows[0] for key, rows in pool.items()}
    check_recorded_grades(picks)
    assigned = read(root/'run.json').get('material_lock', {})
    if assigned and {k: c['source_crop_id'] for k,c in picks.items()} != assigned:
        raise ValueError('preserve assigned paper sources during reselection')
    changed = set(parent['changed_piece_ids'] if parent else [])
    preview = read(_checked_asset(report['selection_preview'])) if report.get('selection_preview') else {}
    # Alternatives were checked against the stock of the exact preview.
    different = {k for k in picks if preview and preview['pieces'][k]['id'] != picks[k]['id']}
    changed.update(different)
    wider = {} if different else preview.get('wider_photo_options', {})
    if report.get('trial_board') or grouping.get('directed_piece_ids'):
        if report.get('trial_board'):
            _checked_asset(report['trial_board'])
        if decision.get('native_preview') or different:
            if not decision.get('native_preview'):
                raise ValueError('inspect this combination via plan-materials --preview-choices and bind native_preview')
            inspected = read(_checked_asset(decision['native_preview']))
            if (inspected.get('proposal_report') != asset(report_path)
                    or inspected.get('candidate_ids') != {k: c['id'] for k, c in picks.items()}):
                raise ValueError('native_preview differs from selected material choices')
            _checked_asset(inspected['canvas_image'])
        else:
            _checked_asset(preview['canvas_image'])
    if parent and (not isinstance(decision.get('comparison_evidence'), str)
                   or not decision['comparison_evidence'].strip()):
        raise ValueError('describe why the local comparison improves the actual collage')
    if parent:
        from material_revision import check_choices
        check_choices(parent, picks)
    expand_evidence(decision, grouping, review_reasons(plan, grouping, picks, visible, changed, wider))
    # Singleton choices: the allocator cannot silently substitute a numeric winner.
    allocation = allocate_candidates(pool, beam_width=32)
    if allocation['selected']:
        from trial_review import require_review
        receipt, pending = require_review(root, read(root/'run.json'), report_path, decision['reviewer'],
                                          allocation['selected'], plan, visible, boxes, index)
        if pending:
            return pending
    out.mkdir(parents=True, exist_ok=True)
    write(out / 'selection-decision.json', decision)
    if not allocation['selected']:
        result = {'status': 'ALLOCATION_CONFLICT', 'allocation': _public(allocation),
                  'actions': ['Choose different candidate IDs, change allowed source regions, '
                              'or revise the material group; no fallback was selected.']}
        write(out / 'selection-conflict.json', result)
        return {'status': result['status'], 'report': str(out / 'selection-conflict.json')}
    selected = allocation['selected']
    from assembly_core import coverage_precheck, production_preset
    from render_cache import RenderCache
    cache=RenderCache(root)
    early_coverage=coverage_precheck(plan,production_preset(plan),pieces,target,visible,full,cache=cache)
    write(out/'coverage-precheck.json',early_coverage)
    for piece in pieces:
        key = str(piece['id'])
        candidate = selected[key]
        _candidate_sheet([candidate], out / 'evidence')
        source_context(candidate, index, full[key], boxes[key], out / 'evidence')
        piece.update(source_crop_id=candidate['source_crop_id'],
                     source_from_canvas_affine=candidate['source_from_canvas_affine'],
                     grading_group=candidate['grading_group'])
        candidate['frozen_material'] = _freeze_material(
            piece, candidate, root, records[candidate['source_crop_id']], reference,
            visible[key], full[key], boxes[key])
        piece['frozen_material'] = candidate['frozen_material']
    record = {'version': 2, 'decision_contract_version': 2,
              'status': 'AGENT_SELECTED', 'inputs': report['inputs'],
              'proposal_report': asset(report_path),
              'trial_review': receipt,
              'selection_decision': asset(out / 'selection-decision.json'),
              'reference_sha256': report['inputs']['reference']['sha256'],
              'allocation': _public(allocation), 'diagnostics': report['diagnostics']}
    write(out / 'material-candidates.json', record)
    # Reuse the existing exact per-piece integrity contract, not synthetic auto-PASS.
    review = {'status': 'PASS', 'report_sha256': sha256(out / 'material-candidates.json'),
              'reviewer': decision['reviewer'], 'native_size_inspected': True,
              'pieces': {key: {'candidate_id': item['id'], 'status': 'PASS',
                               'evidence': decision['pieces'][key]['evidence']}
                         for key, item in selected.items()}}
    write(out / 'material-review.json', review)
    plan.update(material_candidate_record=asset(out / 'material-candidates.json'),
                material_candidate_review=asset(out / 'material-review.json'),
                material_selection_decision=asset(out / 'selection-decision.json'),
                source_records=report['inputs']['source_ledger'])
    write(out / 'allocated-piece-plan.json', plan)
    return {'status': 'READY_FOR_ASSEMBLY' if early_coverage['status']=='PASS' else 'NEEDS_GEOMETRY_REVISION',
            'piece_plan': str(out / 'allocated-piece-plan.json'),
            'report': str(out / 'material-candidates.json'),
            'render_cache':cache.stats.copy(),
            'coverage_precheck':asset(out/'coverage-precheck.json'),
            'coverage_precheck_status':early_coverage['status'],
            'issue_count':len(early_coverage['gaps']),
            'next_step':('Inspect located coverage deficits before spending an assembly; adjust edge protection on the reviewed cuts.'
                         if early_coverage['status']!='PASS' else 'Assemble the reviewed material selection.')}


def preview_exact(root, report_path, report, plan, out, choices):
    """Render a requested combination at native size without sampling or approval."""
    from assembly_core import _paper_box
    from material_groups import review_reasons
    if choices.get('report_sha256') != sha256(report_path):
        raise ValueError('preview choices are stale')
    ids = choices.get('candidate_ids')
    moves = set()
    if 'replace' in choices:
        if ids is not None or not report.get('selection_preview'):
            raise ValueError('replace requires a complete baseline preview and no candidate_ids')
        preview = read(_checked_asset(report['selection_preview']))
        ids = {k:v['id'] for k,v in preview['pieces'].items()}
        replacements = choices['replace']
        allowed = choices.get('allow_moves', [])
        if (not isinstance(replacements, dict) or not replacements or not isinstance(allowed, list)
                or not all(isinstance(k, str) for k in allowed)):
            raise ValueError('specify exact replacements and optional allow_moves list')
        moves = set(allowed)
        if (moves & (set(replacements) | set(report['grouping'].get('directed_piece_ids', [])))
                or (moves | set(replacements)) & set(report['locked_piece_ids'])
                or (moves | set(replacements)) - ids.keys()):
            raise ValueError('can only move named, ordinary, unlocked neighbours')
        ids.update(replacements)
    elif 'allow_moves' in choices:
        raise ValueError('allow_moves requires replace')
    if not isinstance(ids, dict) or ids.keys() != report['proposals'].keys():
        raise ValueError('preview needs one exact candidate ID for each piece')
    records = read(report['inputs']['source_ledger']['path'])
    index = index_sources(records, require_resolution_metadata=True, derive_texture=False)
    with Image.open(report['inputs']['reference']['path']) as reference:
        preset = read(report['inputs']['preset']['path'])
        _, _, visible, full = _geometry(root, plan, reference, preset)
    margin = max(1, round(preset['geometry']['asset_margin_px']*plan['spatial_scale']))
    boxes, pool = {}, {}
    for key, cid in ids.items():
        rows = index_candidate_ids(read(report['proposals'][key]['path'])['candidates'])
        if cid not in rows:
            raise ValueError(f'{key}: unknown or rejected candidate ID')
        a,b,c,d = boxes[key] = _paper_box(full[key], tuple(plan['canvas']), margin)
        pool[key] = [rows[cid]]
        if key in moves:
            pool[key].extend(row for other,row in rows.items() if other != cid)
        for row in pool[key]:
            for item in row['evidence'].values():
                _checked_asset(item)
            row['footprint'] = conservative_footprint(index[row['source_crop_id']], full[key][b:d,a:c],
                row['source_from_local_affine'], row['sampling_algorithm'])
    fixed = {k:rows[0] for k,rows in pool.items() if k not in moves}
    conflicts = [(k,j) for k in fixed for j in fixed if k < j and
                 footprints_overlap(fixed[k]['footprint'],fixed[j]['footprint'])]
    if conflicts:
        raise ValueError(f'preview choices reuse original stock: {conflicts}')
    selected = {key: rows[0] for key, rows in pool.items()}
    obstructing = {k for k in moves if any(
        footprints_overlap(selected[k]['footprint'], row['footprint']) for row in fixed.values())}
    if obstructing:
        # Permission to move a neighbour isn't a request to rerank it.
        pins = {k:row for k,row in selected.items() if k not in obstructing}
        selected = allocate_candidates(pool, locked=pins, beam_width=32)['selected']
        if not selected and obstructing != moves:
            selected = allocate_candidates(pool, locked=fixed, beam_width=32)['selected']
        if not selected:
            raise ValueError('no allocation found within allow_moves')
    moved = sorted(k for k in moves if selected[k]['id'] != ids[k])
    ids = {k:r['id'] for k,r in selected.items()}
    out.mkdir(parents=True, exist_ok=True)
    base = report.get('selection_preview')
    canvas, binding = selection_canvas(out, root, selected, visible, boxes,
                                       tuple(plan['canvas']), [base] if base else [])
    changed = set((report.get('local_comparison') or {}).get('changed_piece_ids', []))
    wider = {}
    if base:
        preview = read(_checked_asset(base))
        different = {k for k in ids if preview['pieces'][k]['id'] != ids[k]}
        changed.update(different)
        if not different:
            wider = preview.get('wider_photo_options', {})
    flags = review_reasons(plan, report.get('grouping', {}), selected, visible, changed, wider)
    path = out/'material-plan.json'
    grades = _grade_summary(selected)
    write(path, dict(**grades, status='NEEDS_VISUAL_REVIEW', proposal_report=asset(report_path),
                     candidate_ids=ids, moved_piece_ids=moved, canvas_image=canvas, canvas_binding=binding,
                     wider_photo_options=wider, individual_review=flags,
                     selected_evidence={k:c['evidence'] for k,c in selected.items()}))
    return dict(status='NEEDS_VISUAL_REVIEW', report=str(path), native_preview=asset(path), moved_piece_ids=moved,
                limited_piece_ids=grades['limited_piece_ids'],
                canvas_image=canvas, next_step='Inspect the exact canvas, raw cuts, grades and source context before SELECT.')
