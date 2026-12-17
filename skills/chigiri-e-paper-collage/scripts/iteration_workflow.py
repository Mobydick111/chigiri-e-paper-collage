"""Carry real imperfect results into fresh, traceable repair rounds.

No provider calls, automatic visual approval, or qualification relaxation.
"""
from pathlib import Path
import copy
from PIL import Image
from assembly_core import asset
from source_workflow import read_json as read, write_json as write, sha256, now_iso


def available_images(root, run):
    paths = []
    if run.get('iteration_checkpoint'):
        row = read(run['iteration_checkpoint']['path']).get('image')
        if row:
            paths.append(Path(row['path']))
    paths.extend(p/'final-collage.png' for p in sorted((root/'versions').glob('v*'),
                 key=lambda p: int(p.name[1:]) if p.name[1:].isdigit() else -1, reverse=True))
    if run.get('best_valid_version'):
        paths.append(Path(run['best_valid_version'])/'final-collage.png')
    paths.append(root/'reference-approved.png')
    paths.extend(sorted(root.glob('reference-attempt-*.png'),
                 key=lambda p: int(p.stem.rsplit('-', 1)[-1]), reverse=True))
    paths.extend(sorted(root.glob('guide-attempt-*.png'),
                 key=lambda p: int(p.stem.rsplit('-', 1)[-1]), reverse=True))
    return list(dict.fromkeys(p.resolve() for p in paths if p.is_file()))


G9_REPAIR_STAGES = {'final-review', 'material-clarity'}


def repair_next_action(stage):
    if stage in G9_REPAIR_STAGES:
        return ('Diagnose the main cause and repair locally: bounded grading for colour/value; '
                'reselect source crop/scale/direction for motif or source problems; '
                'official edge/core/shadow controls for finish; local material/value/geometry '
                'repair for unreadable details. Preserve the best result and compare before/after. '
                'Use next-round only for a fundamental subject pose, silhouette, composition '
                'or material-feasibility problem, explaining that cause in the repair assessment.')
    return ('Repair the current selection/geometry, or next-round with concrete issues/actions '
            'and the saved image; regenerate or locally edit with the image model.')


def checkpoint(root, run, stage, issues, *, report=None, image=None):
    """A failed check is a repair checkpoint, never an artistic terminal result."""
    folder = root/'iteration-events'
    folder.mkdir(exist_ok=True)
    path = folder/f'event-{len(list(folder.glob("event-*.json")))+1:04d}.json'
    images = available_images(root, run)
    image = Path(image) if image else (images[0] if images else None)
    event = {'status': 'NEEDS_NEXT_ROUND', 'stage': stage, 'issues': list(issues),
             'created_at': now_iso(), 'image': asset(image) if image and image.is_file() else None,
             'report': asset(report) if report else None,
             'next_action': repair_next_action(stage)}
    if run.get('artwork_route') == 'album-v2':
        fine = stage in G9_REPAIR_STAGES or stage == 'fine-assembly'
        event.update(status='NEEDS_FINE_REVISION' if fine else 'NEEDS_MATERIAL_REVISION',
            next_action='Keep the reviewed artwork and repair locally on the locked masks. '
                        'Compare the affected crops, bounded grades and edge protection. '
                        'Use only remaining attempts or select the best available evidence at quota.')
    write(path, event)
    run['iteration_checkpoint'] = asset(path)
    run['status'] = event['status']
    write(root/'run.json', run)
    return event


def _fresh_output(output):
    output = Path(output).resolve()
    skill = Path(__file__).resolve().parents[1]
    if output == skill or skill in output.parents:
        raise ValueError('round and diagnostic outputs must stay outside the skill repository')
    if output.exists() and any(output.iterdir()):
        raise ValueError('use a fresh output directory; preserve earlier rounds')
    return output


def _reference_trial_images(continuation):
    """Resolve only comparison images bound to the failed artwork's review."""
    from reference_feedback import _checked
    feedback = read(_checked(continuation['reference_feedback']))
    artwork = feedback['artwork']
    _checked(artwork)
    _checked(feedback['brief'])
    review = read(_checked(feedback['reference_review']))
    if review.get('image_sha256') != artwork['sha256']:
        raise ValueError('trial feedback review belongs to another artwork')
    if continuation.get('recognition_repair_of') == feedback['reference_review']:
        return []  # The first blind reading precedes stock trials.
    evidence = read(_checked(review.get('material_evidence')))
    ledger = evidence.get('source_ledger')
    _checked(ledger)
    if evidence.get('artwork') != artwork:
        raise ValueError('trial material evidence belongs to another artwork')
    record = read(_checked(evidence.get('trials')))
    if (record.get('artwork') != artwork or record.get('source_ledger') != ledger
            or record.get('brief') != feedback['brief']):
        raise ValueError('trial feedback differs from the reviewed artwork, sources or brief')
    _checked(record['trial_plan'])
    rows = record.get('trials')
    if not isinstance(rows, list):
        raise ValueError('reviewed reference trial records required')
    images = []
    for row in rows:
        group = row.get('material_region_id')
        if not isinstance(group, str) or not group.strip():
            raise ValueError('trial comparison needs its material_region_id')
        comparison = row.get('comparison')
        with Image.open(_checked(comparison)) as image:
            image.verify()
        images.append(dict(comparison, material_region_id=group))
    return images


def _trial_contact_sheet(rows):
    """Pack diagnostic comparisons at native pixels, with reproducible padding."""
    import math
    from material_candidates import _checked_asset
    originals = []
    for row in rows:
        with Image.open(_checked_asset(row)) as image:
            originals.append(image.convert('RGBA'))
    width = max(image.width for image in originals)
    height = max(image.height for image in originals)
    columns = max(1, min(len(rows), round(math.sqrt(len(rows)*height/width))))
    lines = math.ceil(len(rows)/columns)
    gap = 24
    sheet_width, sheet_height = columns*(width+gap)+gap, lines*(height+gap)+gap
    # Wide comparison strips remain unscaled; padding bounds transport aspect.
    sheet_width = max(sheet_width, math.ceil(sheet_height/2))
    sheet_height = max(sheet_height, math.ceil(sheet_width/2))
    sheet = Image.new('RGBA', (sheet_width, sheet_height), '#f2eee6')
    tiles = []
    for index, (row, image) in enumerate(zip(rows, originals)):
        left, top = gap+(index % columns)*(width+gap), gap+(index // columns)*(height+gap)
        sheet.paste(image, (left, top))
        tiles.append(dict(material_region_id=row['material_region_id'],
                          comparison=asset(row['path']),
                          pixel_bbox=[left, top, left+image.width, top+image.height]))
    return sheet, tiles


def _checked_carried_trials(data, expected):
    """Verify copied comparisons or replay the one native contact sheet."""
    from material_candidates import _checked_asset
    images = data.get('trial_images', [])
    if not isinstance(images, list):
        raise ValueError('carried trial images must be a list')
    if len(images) == 1 and images[0].get('tiles') is not None:
        packed = images[0]
        tiles = packed['tiles']
        if not isinstance(tiles, list) or len(tiles) != len(expected) or len(expected) < 2:
            raise ValueError('packed trial comparisons differ from reviewed evidence')
        copies = []
        for tile, original in zip(tiles, expected):
            comparison = tile.get('comparison', {})
            if (comparison.get('sha256') != original['sha256']
                    or tile.get('material_region_id') != original['material_region_id']):
                raise ValueError('packed trial comparisons differ from reviewed evidence')
            copies.append(dict(comparison, material_region_id=tile['material_region_id']))
        sheet, replayed_tiles = _trial_contact_sheet(copies)
        if (tiles != replayed_tiles or packed.get('size') != list(sheet.size)
                or packed.get('material_region_ids') != [row['material_region_id'] for row in expected]):
            raise ValueError('packed trial manifest differs from native replay')
        with Image.open(_checked_asset(packed)) as actual:
            if actual.mode != sheet.mode or actual.size != sheet.size or actual.tobytes() != sheet.tobytes():
                raise ValueError('packed trial pixels differ from native replay')
        return images
    if (len(images) != len(expected)
            or any(row.get('sha256') != original['sha256']
                   or row.get('material_region_id') != original['material_region_id']
                   for row, original in zip(images, expected))):
        raise ValueError('carried trial images differ from reviewed reference evidence')
    for image in images:
        _checked_asset(image)
    return images


def _prevent_repeated_failure(root, before, after, assessment, mode, annotations):
    """Require a changed repair input for an identical, twice-reviewed defect."""
    from reference_feedback import _checked, _normalized
    run=read(root/'run.json')
    if not run.get('parent_round'):
        return
    def reviewed(folder):
        ledger=read(folder/'generation-record.json')['attempts']
        if not ledger or not ledger[-1].get('review'):
            return None
        return read(_checked(ledger[-1]['review']))
    latest=reviewed(root)
    previous=reviewed(Path(run['parent_round']))
    if not latest or not previous:
        return
    old_obs={r['group']:r for r in previous.get('material_regions',[])}
    old_regions={r['id']:r for r in before['material_regions']}
    new_regions={r['id']:r for r in after['material_regions']}
    old_crops={r['id']:r for r in before['source_crops']}
    new_crops={r['id']:r for r in after['source_crops']}
    for observation in latest.get('material_regions',[]):
        key=observation['group'];prior=old_obs.get(key,{})
        if observation.get('status')=='pass' or prior.get('status')=='pass' or not prior:
            continue
        fields=('observation','feasibility_observation','trial_observation','surface_effects')
        if _normalized({k:observation.get(k) for k in fields})!=_normalized({k:prior.get(k) for k in fields}):
            continue  # Different located findings need their own repair judgment.
        if _normalized(old_regions.get(key))!=_normalized(new_regions.get(key)):
            continue
        crop=old_regions[key]['source_crop_id']
        if old_crops.get(crop)!=new_crops.get(crop):
            continue
        if _normalized(before.get('visual_plan'))!=_normalized(after.get('visual_plan')):
            continue
        # Editing strategy is an explicit located action, not an unrelated note.
        if _normalized(assessment.get('actions'))!=_normalized(latest.get('actions')):
            continue
        prior_annotations=None
        if run.get('continuation'):
            continuation=read(_checked(run['continuation']))
            if continuation.get('edit_annotations'):
                prior_annotations=read(_checked(continuation['edit_annotations']))
        if annotations is not None and annotations != prior_annotations:
            continue
        raise ValueError('repeated failure without a targeted repair change; choose the best existing result or change the located repair strategy: '+key)


def next_round(run_path, assessment, output_dir, mode='regenerate', image=None, brief=None, edit_annotations=None):
    """Fork a fresh default-policy round without rewriting the parent run."""
    import joint_workflow as j
    root, parent = j.load(run_path)
    if parent.get('artwork_route') == 'album-v2':
        raise ValueError('v2 repairs use the current run: prepare a local artwork edit before approval, or reselect material on the locked geometry')
    import case_budget as budget
    budget.check_artwork_path(root,parent)
    if parent.get('reference_qualification') == 'SUBJECT_REJECTED':
        raise ValueError('the corrected subject is still unreadable; a replacement subject is required')
    if (root/'generation-request.json').is_file():
        j._composition_contract(root,parent)
    if mode not in ('regenerate', 'edit'):
        raise ValueError('round mode must be regenerate or edit')
    assessment = Path(assessment).resolve()
    review = read(assessment)
    for field in ('issues', 'actions'):
        if not isinstance(review.get(field), list) or not review[field] or any(not isinstance(x, str) or not x.strip() for x in review[field]):
            raise ValueError('next-round requires concrete nonempty issues and actions')
    if not review.get('stage'):
        raise ValueError('name the failed stage in the next-round assessment')
    images = available_images(root, parent)
    if image:
        image = Path(image).resolve()
    else:
        image = next((p for p in images if sha256(p) == review.get('image_sha256')), images[0] if images else None)
    if image:
        if review.get('image_sha256') != sha256(image):
            raise ValueError('next-round assessment must bind the actual carried image')
        with Image.open(image) as im:
            im.verify()
    elif mode == 'edit':
        raise ValueError('local editing needs an existing image; use regenerate after a no-image provider failure')
    manifest = Path(parent['material_manifest'])
    if sha256(manifest) != parent['material_manifest_sha256']:
        raise ValueError('parent material manifest changed')
    old_brief = read(root/'subject-brief.json')
    new_brief = read(brief) if brief else copy.deepcopy(old_brief)
    protected = ['selection_mode', 'reference_image', 'excluded_sources', 'allowed_source_ids']
    if old_brief.get('selection_mode') in ('user_subject','reference_subject'):
        protected.append('chosen_subject')
    for field in protected:
        if new_brief.get(field) != old_brief.get(field):
            raise ValueError('next-round cannot change the user/source restriction: '+field)
    from source_bindings import preserve_brief_sources
    preserve_brief_sources(old_brief,new_brief,preserve_targets=True)
    if new_brief.get('chosen_subject')!=old_brief.get('chosen_subject') and mode!='regenerate':
        raise ValueError('subject replacement requires regenerate')
    old_canvas = old_brief.get('visual_plan', {}).get('composition', {}).get('canvas')
    new_canvas = new_brief.get('visual_plan', {}).get('composition', {}).get('canvas')
    if old_canvas != new_canvas:
        raise ValueError('next-round must preserve the requested delivery canvas')
    from reference_feedback import POLICY, check_version as check_development, validate_revision
    check_development(parent)
    reference_repair = validate_revision(root, parent, assessment, review, mode, new_brief)
    annotations = None
    if mode == 'edit':
        if not edit_annotations:
            raise ValueError('edit mode requires --edit-annotations')
        from edit_annotations import load as load_annotations
        annotations = load_annotations(edit_annotations, new_canvas)
    elif edit_annotations:
        raise ValueError('edit annotations belong to edit mode')
    _prevent_repeated_failure(root,old_brief,new_brief,review,mode,annotations)
    trial_sources = _reference_trial_images(reference_repair) if reference_repair else []
    if sha256(parent['support_background']['path']) != parent['support_background']['sha256']:
        raise ValueError('parent SUPPORT changed')
    out = _fresh_output(output_dir)
    child = j.init(manifest, out, parent.get('requested_subject'), backend=parent['backend'],
                   orientation=parent.get('orientation', 'auto'),
                   learning_parent=root,continue_case=root)
    child['prompt_max_chars']=parent['prompt_max_chars']
    from surface_realizability import check_version as check_surface
    check_surface(parent)
    from subject_selection import check_version as check_subject
    check_subject(parent)
    # New policy contracts never migrate into a historical repair implicitly.
    if POLICY in parent:
        child[POLICY] = parent[POLICY]
    else:
        child.pop(POLICY, None)
    child['support_background'] = copy.deepcopy(parent['support_background'])
    if sha256(child['support_background']['path']) != child['support_background']['sha256']:
        raise ValueError('parent SUPPORT changed')
    write(out/'subject-brief.json', new_brief)
    carry = out/'continuation-inputs'
    carry.mkdir()
    import shutil
    shutil.copyfile(assessment, carry/'assessment.json')
    carry_image = None
    if image:
        target = carry/('previous-result'+image.suffix.lower())
        shutil.copyfile(image, target)
        carry_image = asset(target)
    continuation = {'version': 1, 'mode': mode, 'parent_run': asset(root/'run.json'),
                    'assessment': asset(carry/'assessment.json'), 'image': carry_image,
                    'stage': review['stage'], 'issues': review['issues'], 'actions': review['actions'],
                    'previous_best': asset(Path(parent['best_valid_version'])/'final-collage.png') if parent.get('best_valid_version') else None,
                    'source_inventory': parent.get('material_sources'),
                    'note': 'Prior pixels are a repair/reference input only, never new physical stock or qualified material.'}
    if reference_repair:
        continuation.update(reference_repair)
        continuation['trial_images'] = []
        for index, row in enumerate(trial_sources, 1):
            source = Path(row['path'])
            target = carry/(f'trial-{index}'+source.suffix.lower())
            shutil.copyfile(source, target)
            continuation['trial_images'].append(dict(asset(target), material_region_id=row['material_region_id']))
        if parent['backend'] == 'chatgpt-imagegen' and len(continuation['trial_images']) > 1:
            sheet, tiles = _trial_contact_sheet(continuation['trial_images'])
            path = carry/'trial-comparisons.png'
            sheet.save(path)
            continuation['trial_images'] = [dict(asset(path), size=list(sheet.size), tiles=tiles,
                material_region_ids=[row['material_region_id'] for row in trial_sources])]
    if annotations is not None:
        from edit_annotations import freeze
        continuation.update(freeze(edit_annotations, carry_image['path'], new_canvas, carry))
        continuation['annotation_regions'] = annotations['regions']
    continuation['repair_change']={'mode':mode,'actions':review['actions'],
                                   'assessment':continuation['assessment'],'brief':asset(out/'subject-brief.json'),
                                   **({'edit_annotations':continuation['edit_annotations']} if annotations is not None else {})}
    write(out/'continuation.json', continuation)
    child['continuation'] = asset(out/'continuation.json')
    child['parent_round'] = str(root)
    write(out/'run.json', child)
    request = j.prepare(out)
    return {'status': 'AWAITING_REFERENCE', 'run': str(out), 'request': request,
            'budget':budget.snapshot(child),
            'continuation': asset(out/'continuation.json'), 'next_step': 'Execute the frozen image-model request, inspect it, then record-image and review; continue through fresh guide/geometry/material checks.'}


def prepare_model_input(root, run, prompt, images):
    """Freeze the carried image and concrete feedback into the next model call."""
    if not run.get('continuation'):
        return prompt, images, None
    from material_candidates import _checked_asset
    row = run['continuation']
    data = read(_checked_asset(row))
    _checked_asset(data['assessment'])
    images = list(images)
    target = data.get('image')
    if target:
        _checked_asset(target)
        if data['mode'] == 'edit':
            from edit_annotations import validate
            validate(data)
            images.insert(0, data['annotated_image'])
        else:
            images.insert(len(images)-1, target)  # SUPPORT must remain last.
    expected = _reference_trial_images(data) if data.get('reference_feedback') else []
    trial_images = _checked_carried_trials(data, expected)
    for trial in trial_images:
        images.insert(len(images)-1, trial)
    feedback = '\n\nREPAIR ROUND — CARRY FORWARD THE ACTUAL IMPERFECT RESULT\n'
    if data['mode'] == 'edit':
        feedback += ('Use case: precise-object-edit. Input image 1 is the artwork with numbered circles/freehand outlines, not a source sheet. '
                     'These edit instructions override any generic request to generate a new composition. Make the located corrections below, preserving unaffected design and the requested canvas. '
                     'Follow each numbered instruction and remove every circle, number and diagnostic stroke. Return the complete clean artwork; no output area will be pasted back from the original.\n')
    elif target:
        feedback += ('The previous_result image before the trial comparisons is the previous imperfect result: use it to understand the failures, then redesign a source-feasible unlined artwork.\n'
                     if trial_images else 'The image immediately before SUPPORT is the previous imperfect result: use it to understand the failures, then redesign a source-feasible unlined artwork.\n')
    if trial_images:
        feedback += ('The real_material_trial images show actual source-cut feasibility for the named material regions. '
                     'They are diagnostic comparisons, not extra stock or style targets. Preserve the current brief and correct the located material failures.\n')
    if data['mode']=='regenerate':
        before=read(Path(data['parent_run']['path']).parent/'subject-brief.json')
        after=read(root/'subject-brief.json')
        if before.get('chosen_subject')!=after.get('chosen_subject'):
            feedback += 'SUBJECT REPLACEMENT: New chosen subject: '+after['chosen_subject']+'. The previous subject must NOT be retained; the previous image is failure context only.\n'
    feedback += 'Previous output pixels are NEVER additional source inventory. The original atlases remain the only material references. '
    feedback += 'Follow the current brief subject/blueprint identity (including an explicit replacement above), authorized sources and SUPPORT.\n'
    feedback += 'Observed issues:\n'+'\n'.join('- '+x for x in data['issues'])
    feedback += '\nRequired changes:\n'+'\n'.join('- '+x for x in data['actions'])
    if data.get('reference_feedback'):
        from reference_feedback import _checked
        _checked(data['reference_feedback'])
        feedback += '\nReviewed reference repair: '+data['repair_kind']+'.\n'
        if data.get('brief_changes'):
            import json
            feedback += ('RECOMPOSED BRIEF DECISIONS (apply the current decisions; old artwork is failure context):\n'
                         +json.dumps([{key:value for key,value in change.items()
                                      if key not in ('before','before_exists')}
                                     for change in data['brief_changes']], ensure_ascii=False))
    return prompt+feedback, images, row


def assemble_diagnostic(run_path, search_report, output_dir, choices=None):
    """Render real provisional cuts even when global allocation cannot qualify."""
    import joint_workflow as j
    import assembly_core as core
    import material_candidates as mc
    import numpy as np
    root, run = j.load(run_path)
    import case_budget as budget
    budget.check(root,run,'diagnostic_assemblies')
    report_path = Path(search_report).resolve()
    report = read(report_path)
    if report.get('version') != 3:
        raise ValueError('diagnostic assembly needs a real v16 candidate proposal report')
    for row in [*report['inputs'].values(), *report['proposals'].values()]:
        mc._checked_asset(row)
    pool = {key: read(row['path'])['candidates'] for key, row in report['proposals'].items()}
    missing = [key for key, rows in pool.items() if not rows]
    if missing:
        event = checkpoint(root, run, 'diagnostic-materials', ['No actual candidate for pieces: '+', '.join(missing)], report=report_path)
        return {**event, 'next_step': event['next_action']}
    requested = read(choices) if choices else {}
    requested = requested.get('candidate_ids', requested)
    if requested and set(requested) != set(pool):
        raise ValueError('diagnostic choices must cover every piece exactly')
    selected = {}
    for key, rows in pool.items():
        selected[key] = next((copy.deepcopy(c) for c in rows if c['id'] == requested[key]), None) if requested else copy.deepcopy(max(rows, key=lambda c: c['score']))
        if selected[key] is None:
            raise ValueError('unknown actual diagnostic candidate for piece '+key)
    plan = copy.deepcopy(read(report['inputs']['piece_plan']['path']))
    if plan['reference']['sha256'] != sha256(root/'reference-approved.png'):
        raise ValueError('diagnostic report belongs to a different approved artwork')
    reference = Image.open(report['inputs']['reference']['path']).convert('RGB')
    sources = read(report['inputs']['source_ledger']['path'])
    preset = read(report['inputs']['preset']['path'])
    pieces, _, visible, full = core._geometry(root, plan, reference, preset)
    margin = max(1, round(preset['geometry']['asset_margin_px']*plan['spatial_scale']))
    for piece in pieces:
        key = str(piece['id']); candidate = selected[key]
        ys, xs = np.where(full[key])
        box = [max(0, int(xs.min())-margin), max(0, int(ys.min())-margin),
               min(reference.width, int(xs.max())+margin+1), min(reference.height, int(ys.max())+margin+1)]
        piece.update(source_crop_id=candidate['source_crop_id'], source_from_canvas_affine=candidate['source_from_canvas_affine'],
                     grading_group=candidate['grading_group'], sampling_algorithm=candidate['sampling_algorithm'])
        candidate['frozen_material'] = mc._freeze_material(piece, candidate, root, sources[candidate['source_crop_id']], reference, visible[key], full[key], box)
        piece['frozen_material'] = candidate['frozen_material']
    out = _fresh_output(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    record = {'version': 2, 'decision_contract_version': 0, 'status': 'DIAGNOSTIC_UNVERIFIED',
              'inputs': report['inputs'], 'proposal_report': asset(report_path),
              'reference_sha256': report['inputs']['reference']['sha256'],
              'allocation': {'status': 'DIAGNOSTIC_UNVERIFIED', 'selected': mc._public(selected)},
              'note': 'Provisional real candidates; no SELECT or visual/material approval, and no legal-stock claim.'}
    write(out/'diagnostic-candidates.json', record)
    plan.update(material_candidate_record=asset(out/'diagnostic-candidates.json'),
                reference_production=report['inputs']['reference'], source_records=report['inputs']['source_ledger'])
    for field in ('material_candidate_review', 'material_selection_decision'):
        plan.pop(field, None)
    write(out/'diagnostic-piece-plan.json', plan)
    return j.assemble(root, out/'diagnostic-piece-plan.json', diagnostic_output=out)
