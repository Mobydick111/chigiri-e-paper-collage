"""Frozen second-pass model annotation of an approved, unmodified artwork.

No provider calls here. Artwork remains the colour/geometry reference; edited
RGB is diagnostic evidence only. Extraction uses the recorded guide image.
"""
from pathlib import Path
import shutil
import cv2
import numpy as np
from PIL import Image
from assembly_core import asset
import case_budget as budget
from artistic_reference import working_artwork
from source_workflow import read_json as read, write_json as write, sha256
from guide_spec import select_guide_spec, guide_lines, guide_spec_sha256
from workflow_metrics import operation


MODE = 'art-then-guide'
GUIDE_PROMPT = '''Use case: precise-object-edit.
Input image 1 is the edit target, not a style reference. Add a technical tracing overlay to this exact existing paper collage. Preserve its canvas, framing, silhouette, paper shapes, colours, native printed patterns, texture, shadows and background. Do not redraw, redesign, recolour or rearrange the artwork.

Trace the EXISTING physical paper-piece boundaries with continuous, opaque, saturated {hex} lines, approximately {width:g} pixels wide on this {w}x{h} canvas. Trace the full exterior silhouette and internal shared paper edges. Shared edges use ONE line. Internal seams meet other seams or the exterior without gaps, closing each actual paper region. Preserve the small identity-bearing parts listed below.

Distinguish physical paper edges from native printed patterns: do not trace dye rays, veins, woven grids, letters, ink strokes, wrinkles or shadows as paper boundaries. Follow actual overlap edges and changes of paper sheet. Infer only short obscured continuations of evidenced seams. Do not add arbitrary cuts, impose a grid or target a piece count. Keep organic asymmetric edges rather than straightening them. Texture reaches both sides; lines are annotation, never gutters or missing paper.

IDENTITY DETAILS TO PRESERVE
{details}

Return only the original full-colour artwork with the thin technical tracing overlaid, at the exact same {w}x{h} dimensions. No numbers, labels, legend, border, second panel, glow, white gutters or new artwork. Outside the narrow tracing strokes keep the input unchanged.'''

GUIDE_RETRY_TOPOLOGY = '''SECOND-PASS TOPOLOGY CHECK
Trace only paper-piece boundaries that are already visibly present in the approved artwork; do not add, invent, split or extend cuts to create more regions. Close the existing outside boundary of each separate object independently. Every existing internal boundary must meet an existing outside boundary or another existing internal boundary at both ends; do not leave a dangling line or bridge across an intentional gap. Keep separate object contours separate. Preserve intentional open holes, including a handle hole, and keep all planned inter-object gaps open to the unchanged preset background. These are tracing-topology requirements only: do not alter the approved artwork, composition, paper style, colour, scale or background.'''


def _checked(row):
    path = Path(row['path'])
    if sha256(path) != row['sha256']:
        raise ValueError('reference/guide input changed: '+str(path))
    return path


def retry_feedback(ledger, artwork):
    """Carry the latest actual visual failure for this artwork, never invent one."""
    fixes = {
        'art_preservation': 'Keep the clean input artwork unchanged outside the tracing strokes.',
        'physical_boundaries': 'Repair only the located existing physical seams; preserve real holes and gaps.',
        'guide_readability': 'Use the requested opaque guide colour and width continuously at the located seams.',
        'critical_details': 'Trace the located small parts without changing their original shape or native print.',
    }
    for item in reversed(ledger['attempts']):
        if item['request']['artwork'] != artwork or not item.get('review'):
            continue
        review = read(_checked(item['review']))
        _checked(item['image'])
        diagnostics = read(_checked(item['comparison']))
        if (review['artwork_sha256'] != artwork['sha256'] or
                review['image_sha256'] != item['image']['sha256']):
            raise ValueError('guide retry feedback belongs to different pixels')
        failed = [dict(check=key, status=row['status'], observation=row['observation'],
                       correction=review.get('corrections', {}).get(key) or
                           fixes.get(key, 'Correct this located tracing issue without redesigning the artwork.'))
                  for key, row in review['checks'].items() if row['status'] != 'pass']
        if not diagnostics['canvas_match']:
            failed.append(dict(check='canvas_match', status='fail',
                observation='The previous guide canvas differed from the clean artwork.',
                correction='Return the exact input canvas dimensions; do not resize, crop or reframe.'))
        if not failed:
            return None
        return dict(artwork=artwork, prior_image=item['image'], review=item['review'],
            comparison=item['comparison'], failed_checks=failed,
            preserved_checks=[dict(check=key, observation=row['observation'])
                              for key, row in review['checks'].items() if row['status'] == 'pass'])
    return None


def _request(root, run):
    from joint_workflow import _composition_contract
    _composition_contract(root,run)
    request = read(root/'guide-request.json')
    if request.get('stage') != 'guide' or request['artwork'] != working_artwork(run):
        raise ValueError('guide request is not bound to the approved artwork')
    _checked(request['artwork'])
    if sha256(root/'reference-approved.png') != request['artwork']['sha256']:
        raise ValueError('guide request belongs to a different approved artwork')
    if sha256(request['prompt']) != request['prompt_sha256']:
        raise ValueError('guide prompt changed')
    if read(Path(request['prompt']).parent/'request.json') != request:
        raise ValueError('guide request differs from its frozen snapshot')
    if len(request['images']) != 1 or request['images'][0]['sha256'] != request['artwork']['sha256']:
        raise ValueError('guide edit requires only the exact approved artwork as input')
    for row in request['images']:
        _checked(row)
    if request.get('retry_feedback'):
        feedback = read(_checked(request['retry_feedback']))
        if feedback['artwork'] != request['artwork']:
            raise ValueError('guide retry feedback artwork changed')
        for key in ('artwork', 'prior_image', 'review', 'comparison'):
            _checked(feedback[key])
    if (sha256(request['guide_spec_record']['path']) != request['guide_spec_record']['sha256']
            or read(request['guide_spec_record']['path']) != request['guide_spec']):
        raise ValueError('guide spec changed')
    return request


@operation('prepare-guide', 'root')
def prepare(root, run):
    budget.resume_if_available(root,run)
    budget.check(root,run,'guide_calls')
    if run['status'] not in ('READY_FOR_GUIDE', 'RETRY_GUIDE'):
        raise ValueError('approve the artwork before preparing its guide edit')
    from joint_workflow import _composition_contract
    _composition_contract(root,run)
    art = asset(root/'reference-approved.png')
    if art != working_artwork(run):
        raise ValueError('approved artwork changed')
    ledger = read(root/'guide-record.json')
    attempt = len(ledger['attempts'])+1
    folder = root/'guide-inputs'/f'attempt-{attempt}'
    if folder.exists():
        raise ValueError('guide attempt already prepared; reuse its saved request for transport retry')
    brief = read(root/'subject-brief.json')
    choice = brief.get('guide', {})
    with Image.open(art['path']) as image:
        w, h = image.size
    # Check the actual newly generated art too: source palettes alone cannot
    # predict its colours or a rare native mark produced by the image model.
    records = {**read(root/'sources.json'), 'APPROVED_ARTWORK': art}
    spec = select_guide_spec(records, run['support_background'], requested=choice.get('color'),
        reason=choice.get('reason'), width_px=choice.get('width_px', 2.), reference_width=w)
    prompt = GUIDE_PROMPT.format(hex=spec['hex'], width=spec['width_px_at_reference_width'],
        w=w, h=h, details='\n'.join(brief.get('fine_detail_requirements', [])))
    feedback = retry_feedback(ledger, art)
    if feedback:
        prompt += '\n\nLOCATED FEEDBACK FROM THE PREVIOUS GUIDE REVIEW\n'
        for row in feedback['failed_checks']:
            prompt += f"- {row['check']} ({row['status']}): {row['observation']} Correction: {row['correction']}\n"
        prompt += 'Preserve the already successful tracing requirements and the clean input artwork.\n'
        for row in feedback['preserved_checks']:
            prompt += f"- Keep {row['check']}: {row['observation']}\n"
    if attempt >= 2:
        prompt += '\n\n' + GUIDE_RETRY_TOPOLOGY
    folder.mkdir(parents=True)
    shutil.copyfile(art['path'], folder/'artwork.png')
    (folder/'prompt.txt').write_text(prompt)
    write(folder/'guide-spec.json', spec)
    request = dict(stage='guide', attempt=attempt, backend=run['backend'], model=run.get('model'),
        case_budget_record=budget.context(run), budget=budget.snapshot(run),
        prompt=str(folder/'prompt.txt'), prompt_sha256=sha256(folder/'prompt.txt'),
        artwork=art, images=[asset(folder/'artwork.png')], size=f'{w}x{h}', quality='high',
        guide_spec=spec, guide_spec_record=asset(folder/'guide-spec.json'),
        output=str(root/'output/imagegen'/f'guide-{attempt}.png'))
    if feedback:
        write(folder/'retry-feedback.json', feedback)
        request['retry_feedback'] = asset(folder/'retry-feedback.json')
    write(folder/'request.json', request)
    write(root/'guide-request.json', request)
    run['status'] = 'AWAITING_GUIDE'
    write(root/'run.json', run)
    return request


@operation('record-guide', 'root')
def record(root, run, image, attempt, failure=None):
    if run['status'] != 'AWAITING_GUIDE' and not (run['status']=='SELECT_BEST_AVAILABLE' and run.get('budget_resume_status')=='AWAITING_GUIDE'):
        raise ValueError('prepare a current guide request first')
    req = _request(root, run)
    ledger = read(root/'guide-record.json')
    if attempt != req['attempt'] or attempt != len(ledger['attempts'])+1:
        raise ValueError('guide attempt mismatch')
    item = dict(attempt=attempt, request=req)
    if failure is not None:
        evidence = read(failure)
        if evidence.get('model_call_started') is not True or not evidence.get('error'):
            raise ValueError('record only an actual failed model call')
        item.update(status='FAILED', failure=asset(failure),call_id=budget.reconcile(root,run,req,'FAILED',asset(failure)))
        run['status'] = budget.retry_status(run,'guide_calls','RETRY_GUIDE')
    else:
        dest = root/f'guide-attempt-{attempt}.png'
        if dest.exists():
            raise ValueError('guide attempt already bound')
        with Image.open(image) as im:
            im.convert('RGB').save(dest)
        item.update(status='NEEDS_REVIEW', image=asset(dest),call_id=budget.reconcile(root,run,req,'SUCCESS',asset(image)))
        run['status'] = 'AWAITING_GUIDE_REVIEW'
    ledger['attempts'].append(item)
    write(root/'guide-record.json', ledger)
    write(root/'run.json', run)
    return dict(status=run['status'], **({'image': item['image']} if image is not None else {}))


def comparison(art, edited, spec):
    original = np.asarray(Image.open(art).convert('RGB'))
    marked = np.asarray(Image.open(edited).convert('RGB'))
    if original.shape != marked.shape:
        return dict(canvas_match=False, interpretation='Reject or regenerate; never silently resize guide geometry.')
    detected = guide_lines(marked, spec)
    corridor = cv2.dilate(np.uint8(detected), np.ones((7, 7), np.uint8)) > 0
    difference = np.max(np.abs(original.astype(np.int16)-marked.astype(np.int16)), axis=2)
    outside = difference[~corridor]
    return dict(canvas_match=True, detected_guide_pixels=int(detected.sum()),
        native_guide_colour_pixels=int(guide_lines(original, spec).sum()),
        off_guide_pixels=int(len(outside)),
        off_guide_maxchannel_difference_mean=float(outside.mean()) if len(outside) else None,
        off_guide_fraction_difference_over_20=float((outside > 20).mean()) if len(outside) else None,
        interpretation='Drift evidence for located visual review, not a pixel-lock guarantee or automatic aesthetic approval.')


def _post_extraction_review(root, run, item, req, review):
    if run['status'] != 'AWAITING_GEOMETRY_REVIEW':
        return False
    if any(run.get(key) for key in (
            'geometry_plan', 'current_version', 'best_valid_version', 'imported_geometry_record')):
        raise ValueError('guide review cannot reopen after geometry import')
    if (item.get('status') != 'PASS' and not run.get('guide_selection')) or not run.get('approved_guide_reference'):
        raise ValueError('post-extraction review requires the currently approved guide')
    if run['approved_guide_reference'].get('sha256') != item.get('image', {}).get('sha256'):
        raise ValueError('post-extraction review is not bound to the approved guide attempt')
    extraction = review.get('extraction')
    if not isinstance(extraction, dict) or not {'path', 'sha256'} <= set(extraction):
        raise ValueError('post-extraction review must bind the extraction report')
    extraction_path = _checked(extraction)
    if run.get('current_extraction') and run['current_extraction'] != extraction:
        raise ValueError('post-extraction review must use the current extraction report')
    report = read(extraction_path)
    if report.get('reference', {}).get('sha256') != item['image']['sha256']:
        raise ValueError('extraction report belongs to a different guide image')
    if report.get('guide_spec_sha256') != guide_spec_sha256(req['guide_spec']):
        raise ValueError('extraction report belongs to a different guide specification')
    subject_mask = report.get('subject_completeness', {}).get('independent_subject_mask')
    if subject_mask:
        _checked(subject_mask)
    return True


def reviewed_attempt(root, run):
    """Bind downstream work to the chosen guide, including an earlier attempt."""
    attempts = read(root/'guide-record.json')['attempts']
    if not run.get('guide_selection'):
        return attempts[-1]
    selection = read(_checked(run['guide_selection']))
    item = next((a for a in attempts if a.get('image') == selection['selected']), None)
    if item is None:
        raise ValueError('selected guide is no longer in its recorded attempts')
    return item


@operation('review-guide', 'root')
def review(root, run, assessment):
    if run['status'] not in ('AWAITING_GUIDE_REVIEW', 'AWAITING_GEOMETRY_REVIEW') and not (
            run['status']=='SELECT_BEST_AVAILABLE' and run.get('budget_resume_status') in ('AWAITING_GUIDE_REVIEW','AWAITING_GEOMETRY_REVIEW')):
        raise ValueError('record a guide image before reviewing it')
    ledger = read(root/'guide-record.json')
    chosen = reviewed_attempt(root, run)
    item = next(a for a in ledger['attempts'] if a['attempt'] == chosen['attempt'])
    req = _request(root, run); r = read(assessment)
    if req != item['request']:
        raise ValueError('guide request differs from the recorded model attempt')
    post_extraction = _post_extraction_review(root, run, item, req, r)
    _checked(item['image'])
    if r.get('image_sha256') != item['image']['sha256'] or r.get('artwork_sha256') != req['artwork']['sha256']:
        raise ValueError('guide review must bind both the edited image and original artwork')
    if not {'thumbnail', 'normal', 'detail'} <= set(r.get('inspected_scales', [])):
        raise ValueError('guide review requires thumbnail, normal and detail comparison')
    checks = r.get('checks', {})
    corrections = r.get('corrections', {})
    if not isinstance(corrections, dict) or any(
            key not in checks or not isinstance(value, str) or not value.strip()
            for key, value in corrections.items()):
        raise ValueError('guide corrections must map check names to nonempty repair instructions')
    for key in ('art_preservation', 'physical_boundaries', 'guide_readability', 'critical_details'):
        row = checks.get(key, {})
        if row.get('status') not in ('pass', 'fail', 'uncertain') or not row.get('observation'):
            raise ValueError('located guide comparison required: '+key)
    history = item.get('review_history', [])
    prior_reviews = len(history) if history else int(bool(item.get('review')))
    diagnostics = comparison(req['artwork']['path'], item['image']['path'], req['guide_spec'])
    comparison_path = (root/f'guide-comparison-{item["attempt"]}.json' if prior_reviews == 0 else
                       root/f'guide-comparison-{item["attempt"]}-review-{prior_reviews+1}.json')
    write(comparison_path, diagnostics)
    passed = diagnostics['canvas_match'] and all(row['status'] == 'pass' for row in checks.values())
    review_record = dict(stage='post_extraction' if post_extraction else 'before_extraction',
        review=asset(assessment), comparison=asset(comparison_path),
        status='PASS' if passed else 'REVISE')
    history = item.setdefault('review_history', [])
    if not history and item.get('review'):
        history.append(dict(stage='before_extraction', review=item['review'],
                            comparison=item.get('comparison'), status='PASS'))
    history.append(review_record)
    item.update(review=review_record['review'], comparison=review_record['comparison'],
                status=review_record['status'])
    handoff = {}
    if passed:
        if not post_extraction:
            from knowledge_brief import guide_brief
            handoff['quick_reference'] = guide_brief()
        dest = root/'guide-reference-approved.png'
        shutil.copyfile(item['image']['path'], dest)
        run.update(status='READY_FOR_OUTLINE', approved_guide_reference=asset(dest),
                   approved_guide_spec=req['guide_spec'], guide_review=asset(assessment),
                   guide_qualification='PASS', guide_remaining_issues=[])
    else:
        run['status'] = budget.retry_status(run,'guide_calls','RETRY_GUIDE')
        if post_extraction:
            run.pop('current_extraction', None)
    write(root/'guide-record.json', ledger); write(root/'run.json', run)
    return dict(status=run['status'], comparison=diagnostics, **handoff)


def extraction_reference(root, run):
    art = working_artwork(run)
    _checked(art)
    if sha256(root/'reference-approved.png') != art['sha256']:
        raise ValueError('unmodified artwork binding changed')
    _checked(run['guide_review'])
    req = _request(root, run)
    selection = run.get('guide_selection')
    item = reviewed_attempt(root, run)
    guide = run['approved_guide_reference']
    if ((item['status'] != 'PASS' and not selection) or item['request'] != req
            or item['image']['sha256'] != guide['sha256']
            or item['review'] != run['guide_review']
            or run['approved_guide_spec'] != req['guide_spec']):
        raise ValueError('approved guide no longer matches its reviewed attempt')
    _checked(item['image'])
    _checked(item['comparison'])
    return _checked(guide)
