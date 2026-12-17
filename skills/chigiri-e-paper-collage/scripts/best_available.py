"""Agent selection at a stage quota: continue without fabricating approval."""
from pathlib import Path
import shutil

from PIL import Image

from assembly_core import asset
from artistic_reference import checked
import case_budget as budget
from source_workflow import read_json as read, write_json as write


def _issues(review):
    issues = list(review.get('remaining_issues', [])) + list(review.get('issues', []))
    issues.extend(key+': '+row['observation'] for key, row in review.get('checks', {}).items()
                  if row.get('status') != 'pass' and row.get('observation'))
    issues.extend(row['group']+': '+row.get('observation', 'unresolved source correspondence')
                  for row in review.get('material_regions', []) if row.get('status') != 'pass')
    if review.get('decision') == 'REVISE' and review.get('observation'):
        issues.append(review['observation'])
    reading = review.get('blind_reading', {})
    if reading.get('identified_as_intended') is False:
        issues.append('Reference first impression: ' + reading['first_impression'] + ' / ' + reading['uncertainty'])
    elif reading.get('independent') is False and reading.get('unavailable_reason'):
        issues.append('Independent reference reading unavailable: ' + reading['unavailable_reason'])
    return list(dict.fromkeys(issues))


def select_best(run_path, assessment):
    """The Agent compares actual artifacts; numeric rank or recency never selects."""
    import joint_workflow as joint
    root, run = joint.load(run_path)
    choice = read(assessment)
    field = choice.get('field')
    if run.get('locked_geometry') and run.get('artwork_route') == 'album-v2' and field in ('artwork_calls', 'guide_calls'):
        raise ValueError('preserve the reviewed v2 artwork and guide after geometry approval')
    if field not in budget.DEFAULTS:
        raise ValueError('select-best needs a known workflow quota field')
    scope = budget.attempt_scope(root) if field == 'trial_evidence_per_attempt' else None
    values = budget.snapshot(run, scope)[field]
    if values['used'] < values['limit']:
        raise ValueError('select-best is for a reached workflow quota; continue the ordinary review otherwise')
    if choice.get('inspected') is not True or not choice.get('selection_reason'):
        raise ValueError('inspect and compare the existing results before choosing the best')
    selected = choice.get('selected')
    path = checked(selected)
    issues = list(choice.get('remaining_issues', []))
    updates = {}
    handoff = {}
    if field in ('artwork_calls', 'guide_calls'):
        if not {'thumbnail', 'normal', 'detail'} <= set(choice.get('inspected_scales', [])):
            raise ValueError('compare artwork or guides at thumbnail, normal and detail scale')
        guide = field == 'guide_calls'
        ledger = read(root/('guide-record.json' if guide else 'generation-record.json'))
        item = next((a for a in ledger['attempts'] if a.get('image') == selected), None)
        if item is None or not item.get('review'):
            raise ValueError('select a real recorded and reviewed image; preserve its original failed review')
        review = read(checked(item['review']))
        issues = list(dict.fromkeys(issues + _issues(review)))
        if item['status'] != 'PASS' and not issues:
            issues = ['Original review remains '+item['status']+'; reassess its located limitations downstream.']
        if issues and not choice.get('actions'):
            raise ValueError('carry located issues with concrete downstream repairs')
        request = item['request']
        with Image.open(path) as image:
            canvas = list(image.size)
        album = run.get('artwork_route') == 'album-v2'
        expected_canvas = run.get('pixel_size') if album else run['composition_contract']['canvas']
        if album and not guide:
            expected_canvas = None  # The chosen topic can have a different orientation.
        if expected_canvas and canvas != expected_canvas:
            raise ValueError('selected image must retain the delivery canvas')
        if guide:
            from artistic_reference import working_artwork
            from reference_guides import comparison
            if request['artwork'] != working_artwork(run):
                raise ValueError('selected guide belongs to a different artwork')
            checked(request['artwork'])
            if not comparison(request['artwork']['path'], path, request['guide_spec'])['canvas_match']:
                raise ValueError('selected guide canvas differs from the artwork')
            checked(item['comparison'])
            from knowledge_brief import guide_brief
            handoff['quick_reference'] = guide_brief()
            updates.update(status='READY_FOR_OUTLINE', approved_guide_spec=request['guide_spec'],
                           guide_review=item['review'], guide_qualification='BUDGET_SELECTED_WITH_ISSUES' if issues else 'PASS',
                           guide_remaining_issues=issues)
            destination = root/'guide-reference-approved.png'
            pointer = root/'guide-request.json'
            selection_key = 'guide_selection'
        else:
            before = read(checked(request['brief'] if album else request['composition_contract']['brief']))
            current = read(root/'subject-brief.json')
            before.pop('guide', None); current.pop('guide', None)
            if album:
                if before != current:
                    # Reselection keeps earlier topics in this run. Restore the
                    # chosen topic's own brief alongside its prompt and pixels.
                    from album_workflow import contract
                    contract(root, run)
                    shutil.copyfile(request['brief']['path'], root/'subject-brief.json')
                updates.update(pixel_size=canvas, orientation='landscape' if canvas[0] >= canvas[1] else 'portrait')
            else:
                if before != current:
                    raise ValueError('select the best artwork in its original run with its frozen brief')
                checked(request['reference_source_ledger'])
                updates['composition_contract'] = request['composition_contract']
            updates.update(status='READY_FOR_GUIDE',
                           current_attempt=item['attempt'], reference_qualification='BUDGET_SELECTED_WITH_ISSUES' if issues else 'PASS',
                           reference_remaining_issues=issues)
            destination = root/'reference-approved.png'
            pointer = root/'generation-request.json'
            selection_key = 'reference_selection'
        shutil.copyfile(path, destination)
        write(pointer, request)
        updates['approved_guide_reference' if guide else 'working_artwork'] = asset(destination)
        if not guide:
            if issues:
                run.pop('approved_artwork', None)
            else:
                updates['approved_artwork'] = asset(destination)
        choice['original_review'] = item['review']
        choice['original_status'] = item['status']
        next_step = ('Extract and repair geometry against the clean original; recheck all critical shapes and coverage.' if guide else
                     'Prepare the guide, then repair carried material/surface issues using actual assigned sources; reassess each issue on the final assembly.')
    elif field == 'trial_evidence_per_attempt':
        evidence = read(path)
        attempt = read(root/'generation-record.json')['attempts'][-1]
        if (evidence.get('artwork') != attempt.get('image')
                or evidence.get('source_ledger') != attempt['request']['reference_source_ledger']):
            raise ValueError('selected trial evidence belongs to another artwork')
        checked(evidence['source_ledger'])
        for row in evidence.get('regions', []):
            for key in ('source', 'original', 'comparison'):
                checked(row[key])
        updates.update(status='AWAITING_REFERENCE_REVIEW', working_reference_evidence=selected)
        selection_key = 'trial_selection'
        next_step = 'Reuse the selected existing evidence and review its actual source cuts; do not prepare another trial.'
    elif field == 'material_searches':
        report = read(path)
        if report.get('version') != 3 or 'proposals' not in report:
            raise ValueError('select an actual material-search report')
        for row in [*report['inputs'].values(), *report['proposals'].values()]:
            checked(row)
        if report['inputs']['reference']['sha256'] != asset(root/'reference-approved.png')['sha256']:
            raise ValueError('material candidates belong to another artwork')
        plan = read(report['inputs']['piece_plan']['path'])
        from album_workflow import check_geometry
        check_geometry(run, plan, report['inputs']['piece_plan']['path'])
        joint._validate_paper_assignments(root, run, plan['pieces'])
        updates.update(status=report['status'], working_material_search=selected)
        selection_key = 'material_search_selection'
        next_step = ('Inspect the selected candidate pool, plan whole-stock allocation and submit exact IDs '
                     'with choose-materials. Independent trial review is still required.')
    else:
        version = path.parent
        if path.name != 'final-collage.png' or not (version/'layers.json').is_file():
            raise ValueError('select an existing real assembly with its actual layers and checks')
        if field == 'assemblies' and version.parent != root/'versions':
            raise ValueError('qualified assembly selection needs an existing run version')
        layers = read(version/'layers.json')
        if (layers.get('reference', {}).get('sha256') != asset(root/'reference-approved.png')['sha256']
                or layers.get('support') != asset(checked(run['support_background']))):
            raise ValueError('selected assembly belongs to another artwork or SUPPORT')
        choice['layers'] = asset(version/'layers.json')
        updates.update(status='AWAITING_FINAL_REVIEW' if field == 'assemblies' else 'DIAGNOSTIC_UNVERIFIED',
                       current_version=str(version))
        selection_key = 'assembly_selection'
        next_step = 'Review the selected actual assembly and deliver its honest stage; selection does not grant final PASS or erase failed checks.'
    choice.update(remaining_issues=issues, user_input_required=False,
                  qualification_changed_to_pass=False, next_step=next_step)
    folder = root/'stage-selections'; folder.mkdir(exist_ok=True)
    record = folder/f'{len(list(folder.glob("*.json")))+1:04d}-{field}.json'
    write(record, choice)
    run.update(updates)
    run[selection_key] = asset(record)
    run.pop('budget_blocked_field', None); run.pop('budget_resume_status', None)
    write(root/'run.json', run)
    return dict(status=run['status'], selection=asset(record), remaining_issues=issues,
                reference_qualification=run.get('reference_qualification'),
                user_input_required=False, next_step=next_step, **handoff)
