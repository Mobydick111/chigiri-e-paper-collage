"""Freeze v2 artwork requests, then review the paper geometry before sourcing."""
from pathlib import Path
import shutil

from PIL import Image, ImageOps
from composition_policy import CANVASES

import case_budget as budget
from assembly_core import asset
from artistic_reference import checked
from geometry_revision import _geometry_digest
from source_workflow import read_json as read, resolve_source, write_json as write, sha256


REFERENCES = Path(__file__).resolve().parents[1] / 'references'


def fixed_style():
    document = REFERENCES / 'album-v2.md'
    section = document.read_text().split('## 二、', 1)[1].split('## 三、', 1)[0]
    style, = [line[2:] for line in section.splitlines() if line.startswith('> ')]
    return style


def designated_prompt(subject):
    if not isinstance(subject, str) or not subject.strip() or len(subject.splitlines()) != 1 or '〔主体〕' in subject:
        raise ValueError('chosen_subject must be a short, single-line name for the designated subject')
    document = (REFERENCES / 'designated-reference.md').read_text(encoding='utf-8')
    section = document.split('## 首轮生图', 1)[1].split('## 验收与返修', 1)[0]
    paragraphs = [line.removeprefix('>').removeprefix(' ') for line in section.splitlines() if line.startswith('>')]
    return '\n'.join(paragraphs).replace('〔主体〕', subject.strip())


def _original_image(manifest_path, reference):
    if not isinstance(reference, dict) or not reference.get('source_id'):
        raise ValueError('reference_subject requires reference_image.source_id')
    manifest = read(manifest_path)
    source = next((row for row in manifest['source_images'] if row['id'] == reference['source_id']), None)
    if source is None:
        raise ValueError('the designated subject image must name an original in the manifest')
    path = resolve_source(source, manifest_path, manifest)
    if source.get('sha256') and sha256(path) != source['sha256']:
        raise ValueError('designated subject image changed')
    return path


def validate_prompt(prompt):
    if not isinstance(prompt, str):
        raise ValueError('artwork_prompt must contain the two paragraphs shown to the user')
    scene, separator, style = prompt.partition('\n\n')
    if not scene.strip() or not separator or style != fixed_style() or '\r' in prompt:
        raise ValueError('preserve the complete scene, one blank line and the exact v2 style paragraph')


def check_new_topic(attempts, brief):
    scene = ' '.join(brief['artwork_prompt'].split())
    for row in attempts:
        if row['status'] != 'SUBJECT_REJECTED':
            continue
        rejected = read(checked(row['request']['brief']))
        if brief['selection_mode'] == 'agent_selected':
            if ' '.join(brief['selected_candidate'].split()) == ' '.join(rejected['selected_candidate'].split()):
                raise ValueError('choose a different subject or scene')
        if scene == ' '.join(rejected['artwork_prompt'].split()):
            raise ValueError('write the artwork prompt for the new subject or scene')


def prepare(root, run, brief):
    reselect = run['status'] == 'RESELECT_SUBJECT'
    if not reselect and run['status'] not in ('AWAITING_SUBJECT_BRIEF', 'RETRY_REFERENCE'):
        raise ValueError('prepare artwork only before its approval')
    designated = brief['selection_mode'] == 'reference_subject'
    ledger = read(root / 'generation-record.json')
    prior = ledger['attempts'][-1] if ledger['attempts'] else None
    if not designated and brief.get('reference_image'):
        raise ValueError('a designated subject image requires reference_subject')
    if designated:
        if prior:
            first = ledger['attempts'][0]['request']
            prompt = checked({'path': first['prompt'], 'sha256': first['prompt_sha256']}).read_text(encoding='utf-8')
        else:
            prompt = designated_prompt(brief.get('chosen_subject'))
        if 'artwork_prompt' in brief and brief['artwork_prompt'] != prompt:
            raise ValueError('preserve the exact designated-reference prompt with only the subject name substituted')
    elif brief['selection_mode'] == 'user_subject':
        if not run.get('requested_subject') or brief.get('user_request_quote') != run['requested_subject']:
            raise ValueError('user_subject requires the original user request quote')
    else:
        candidates = brief.get('candidates')
        if (not isinstance(candidates, list) or len(candidates) != 2 or
                not all(isinstance(c, str) and c.strip() for c in candidates) or
                candidates[0] == candidates[1] or brief.get('selected_candidate') not in candidates):
            raise ValueError('record two distinct v2 candidates and the selected candidate')
    if not designated:
        prompt = brief.get('artwork_prompt')
        validate_prompt(prompt)
    if sha256(run['material_manifest']) != run['material_manifest_sha256']:
        raise ValueError('material manifest changed')
    attempt = len(ledger['attempts']) + 1
    bundle = root / 'generation-inputs' / f'attempt-{attempt}'
    original = None
    if prior:
        contract(root, run, reselect=reselect)
        if designated:
            original = checked(prior['request']['subject_original'])
    elif designated:
        original = _original_image(run['material_manifest'], brief.get('reference_image'))
    orientation = run['requested_orientation']
    if orientation == 'auto':
        orientation = brief.get('orientation', 'landscape')
        if original and 'orientation' not in brief:
            with Image.open(original) as image:
                width, height = image.size
                if image.getexif().get(274) in (5, 6, 7, 8):
                    width, height = height, width
            orientation = 'portrait' if height > width else 'landscape'
    if orientation not in ('landscape', 'portrait'):
        raise ValueError('choose landscape or portrait')
    images = [prior['request']['subject_original']] if designated and prior else []
    repair_of = None
    if reselect:
        check_new_topic(ledger['attempts'], brief)
        run.pop('reference_qualification', None)
    elif prior and prior['status'] == 'FAILED':
        # A failed model call produced no new picture or visual verdict.
        failed_request = prior['request']
        images = failed_request['images']
        for image in images:
            checked(image)
        prompt = Path(failed_request['prompt']).read_text()
        repair_of = failed_request.get('recognition_repair_of')
    elif prior and prior['status'] == 'REVISE':
        review = read(checked(prior['review']))
        if not designated or review['retry_from'] == 'artwork':
            checked(prior['image'])
            prompt = review['correction']
            images = [prior['image']]
        if not review.get('blind_reading', {}).get('identified_as_intended') or designated:
            repair_of = prior['review']
    if designated and not prior:
        with Image.open(original) as image:
            image_format = image.format.lower()
            image.verify()
    bundle.mkdir(parents=True)
    if designated and not prior:
        frozen_image = bundle / f'subject-original.{image_format}'
        shutil.copyfile(original, frozen_image)
        images = [asset(frozen_image)]
    (bundle / 'prompt.txt').write_bytes(prompt.encode('utf-8'))
    shutil.copyfile(root / 'subject-brief.json', bundle / 'subject-brief.json')
    req = dict(stage='artwork', route='album-v2', attempt=attempt, backend=run['backend'],
               model=run.get('model'), model_operation='edit' if images else 'generate',
               prompt=str(bundle / 'prompt.txt'), prompt_sha256=sha256(bundle / 'prompt.txt'),
               brief=asset(bundle / 'subject-brief.json'), images=images, quality='high',
               size='x'.join(map(str, CANVASES[orientation])),
               output=str(root / 'output/imagegen' / f'reference-{attempt}.png'),
               case_budget_record=budget.context(run), budget=budget.snapshot(run))
    if repair_of:
        req['recognition_repair_of'] = repair_of
    if designated:
        req['subject_original'] = prior['request']['subject_original'] if prior else images[0]
    write(bundle / 'request.json', req)
    write(root / 'generation-request.json', req)
    if not (root / 'sources.json').exists():
        write(root / 'sources.json', {})
    run.update(artwork_route='album-v2', orientation=orientation, status='AWAITING_REFERENCE')
    write(root / 'run.json', run)
    return req


def register_reference(root, run, brief):
    """Freeze an explicitly supplied artwork without creating a model attempt."""
    request_path = root / 'generation-request.json'
    if run['status'] != 'AWAITING_SUBJECT_BRIEF' or request_path.exists():
        raise ValueError('register the supplied reference in a fresh run before preparing artwork')
    if brief.get('selection_mode') != 'reference_subject':
        raise ValueError('set selection_mode to reference_subject and name the reference_image.source_id')
    if sha256(run['material_manifest']) != run['material_manifest_sha256']:
        raise ValueError('material manifest changed')
    original = _original_image(run['material_manifest'], brief.get('reference_image'))
    contacts = brief.get('frame_contacts', [])
    if (not isinstance(contacts, list) or any(side not in ('left', 'right', 'top', 'bottom') for side in contacts)
            or len(set(contacts)) != len(contacts)):
        raise ValueError('frame_contacts must name distinct sides of the supplied artwork canvas')
    approved = root / 'reference-approved.png'
    with Image.open(original) as image:
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('register a single-frame reference image')
        canvas = ImageOps.exif_transpose(image).convert('RGBA')
        if canvas.getchannel('A').getextrema() != (255, 255):
            raise ValueError('register an opaque reference with its intended background')
        w, h = canvas.size
        orientation = run['requested_orientation']
        if orientation == 'auto':
            orientation = brief.get('orientation', 'landscape' if w >= h else 'portrait')
        if orientation not in CANVASES:
            raise ValueError('choose landscape or portrait')
        canvas.convert('RGB').save(approved, icc_profile=image.info.get('icc_profile'))
    folder = root / 'reference-inputs'
    folder.mkdir(exist_ok=True)
    source = folder / ('original' + original.suffix)
    shutil.copyfile(original, source)
    shutil.copyfile(root / 'subject-brief.json', folder / 'subject-brief.json')
    artwork = asset(approved)
    request = dict(stage='reference-import', route='album-v2', brief=asset(folder / 'subject-brief.json'),
                   subject_original=asset(source), artwork=artwork, canvas=[w, h], frame_contacts=contacts)
    write(request_path, request)
    write(root / 'sources.json', {})
    run.update(artwork_route='album-v2', reference_import=asset(request_path),
               orientation=orientation, pixel_size=[w, h], status='READY_FOR_GUIDE',
               approved_artwork=artwork, working_artwork=artwork, reference_qualification='USER_SUPPLIED')
    write(root / 'run.json', run)
    return dict(status=run['status'], image=artwork, request=run['reference_import'])


def contract(root, run, *, reselect=False):
    request_path = root / 'generation-request.json'
    imported = run.get('reference_import')
    if imported:
        if asset(request_path) != imported:
            raise ValueError('registered reference record changed')
        req = read(request_path)
        if req['artwork'] != run.get('working_artwork'):
            raise ValueError('registered reference artwork binding changed')
        checked(req['artwork'])
    else:
        req = read(request_path)
        if req != read(Path(req['prompt']).parent / 'request.json') or req['prompt_sha256'] != sha256(req['prompt']):
            raise ValueError('v2 artwork request or prompt changed')
        attempts = read(root / 'generation-record.json')['attempts']
        if req['attempt'] <= len(attempts) and req != attempts[req['attempt'] - 1]['request']:
            raise ValueError('v2 artwork request differs from the recorded call')
        for image in req['images']:
            checked(image)
    if req['brief']['sha256'] != sha256(req['brief']['path']):
        raise ValueError('frozen v2 brief changed')
    if req.get('subject_original'):
        checked(req['subject_original'])
    if sha256(run['support_background']['path']) != run['support_background']['sha256']:
        raise ValueError('preset SUPPORT changed')
    if req['brief']['sha256'] != sha256(root / 'subject-brief.json'):
        current = read(root / 'subject-brief.json')
        frozen = read(req['brief']['path'])
        current.pop('guide', None)
        frozen.pop('guide', None)
        if reselect:
            for key in ('selection_mode', 'user_request_quote', 'allowed_source_ids', 'excluded_sources'):
                if current.get(key) != frozen.get(key):
                    raise ValueError('reselection must preserve the user and source restrictions: ' + key)
        elif current != frozen:
            raise ValueError('v2 brief changed after prompt freeze')
    if run.get('working_artwork'):
        if imported:
            return dict(brief=req['brief'], canvas=req['canvas'], frame_contacts=req['frame_contacts'])
        with Image.open(run['working_artwork']['path']) as image:
            return dict(brief=req['brief'], canvas=list(image.size), frame_contacts=[])
    return None


def validate_retry(item, review):
    if item['request'].get('subject_original'):
        if review.get('retry_from') not in ('original', 'artwork'):
            raise ValueError('choose retry_from original for a shape/occlusion error or artwork for a local repair')
        if review['retry_from'] == 'original':
            return
    if not isinstance(review.get('correction'), str) or not review['correction'].strip():
        raise ValueError('a local repair requires a concrete correction')


def review_reference(root, run, ledger, review, assessment):
    item = ledger['attempts'][-1]
    if review.get('decision') not in ('ACCEPT', 'REVISE') or not review.get('observation'):
        raise ValueError('record the visual observation and ACCEPT or REVISE')
    if review['decision'] == 'REVISE':
        run['status'] = budget.retry_status(run, 'artwork_calls', 'RETRY_REFERENCE')
        if run['status'] == 'RETRY_REFERENCE':
            validate_retry(item, review)
        item['status'] = 'REVISE'
    else:
        shutil.copyfile(item['image']['path'], root / 'reference-approved.png')
        art = asset(root / 'reference-approved.png')
        with Image.open(art['path']) as image:
            run['pixel_size'] = list(image.size)
        run.update(status=budget.retry_status(run, 'artwork_calls', 'READY_FOR_GUIDE'),
                   working_artwork=art, approved_artwork=art,
                   reference_qualification='PASS')
        item['status'] = 'PASS'
    item['review'] = asset(assessment)
    write(root / 'generation-record.json', ledger)
    write(root / 'run.json', run)
    return dict(status=run['status'])


def review_geometry(root, run, assessment):
    pending = run.get('pending_geometry')
    if not pending and run['status'] != 'AWAITING_V2_MASK_REVIEW':
        raise ValueError('build the v2 masks before reviewing them')
    review = read(assessment)
    plan_asset = pending['candidate'] if pending else run['geometry_candidate']
    if asset(plan_asset['path']) != plan_asset or review.get('piece_plan_sha256') != plan_asset['sha256']:
        raise ValueError('geometry review must bind the current masks')
    for key in ('reference_overlay', 'stacked_masks'):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError('record both visual geometry checks: ' + key)
    plan = read(plan_asset['path'])
    base = Path(plan_asset['path']).parent
    digest = _geometry_digest(plan, base)
    if review.get('decision') == 'ACCEPT':
        from thin_structures import check_masks
        check_masks(run, review, plan, base)
    if pending:
        if run.get('material_lock') or run.get('reference_import'):
            raise ValueError('local comparison window is closed')
        if review.get('decision') == 'ACCEPT':
            from material_revision import validate_branch
            branch = dict(pending, digest=digest, review=asset(assessment))
            validate_branch(branch)
            run['trial_geometry'] = branch
        elif review.get('decision') == 'REVISE':
            plan_asset = run['geometry_candidate']
        else:
            raise ValueError('geometry review requires ACCEPT or REVISE')
        run.pop('pending_geometry')
        run['status'] = 'READY_FOR_MATERIAL_SEARCH'
        write(root/'run.json',run)
        return dict(status=run['status'], piece_plan=plan_asset['path'])
    if review.get('decision') == 'REVISE':
        run['status'] = 'AWAITING_GEOMETRY_REVIEW'
    elif review.get('decision') == 'ACCEPT':
        run.update(status='READY_FOR_MATERIAL_SEARCH', locked_geometry=digest,
                   geometry_plan=plan['outline_plan'])
    else:
        raise ValueError('geometry review requires ACCEPT or REVISE')
    run['geometry_review'] = asset(assessment)
    write(root / 'run.json', run)
    return dict(status=run['status'], piece_plan=plan_asset['path'])


def _cached_digest(run, plan):
    # planning_dependencies has already checked every mask hash. Compare
    # their identities with the reviewed plan without decoding the masks.
    def identity(item):
        fields = ('reference','outline_plan','canvas','labels','subject_mask_sha256',
                  'overlap_budget','spatial_scale','reference_to_canvas_scale','critical_features')
        return ([item[k] for k in fields], sorted((str(p['id']),p['z'],
                 p['visible_mask_sha256'],p['full_mask_sha256']) for p in item['pieces']))
    selected = run.get('selected_revision')
    original = selected['candidate'] if selected else run['geometry_candidate']
    if identity(plan) == identity(read(checked(original))):
        return run['locked_geometry']
    trial = run.get('trial_geometry')
    if trial and identity(plan) == identity(read(checked(trial['candidate']))):
        return trial['digest']


def check_geometry(run, plan, path, *, production=False, cached=False):
    if run.get('artwork_route') == 'album-v2':
        if plan.get('refine_seams') or (production and plan.get('overlap_policy') != 'ordered-underlap-v1'):
            raise ValueError('use the reviewed masks and ordered underlap for v2 production')
        digest = None
        if run.get('locked_geometry'):
            digest = _cached_digest(run,plan) if cached else _geometry_digest(plan, Path(path).resolve().parent)
        trial = run.get('trial_geometry')
        if (trial and not production and not run.get('reference_import') and not run.get('material_lock')
                and digest == trial['digest']):
            from material_revision import validate_branch
            validate_branch(trial)
            return trial['parent']
        if not digest or digest != run['locked_geometry']:
            raise ValueError('v2 material production requires the unchanged reviewed geometry')
        if run.get('selected_revision'):
            from material_revision import validate_branch
            validate_branch(run['selected_revision'])
        assigned = run.get('material_lock', {})
        for row in plan['pieces']:
            if str(row['id']) in assigned and row.get('source_crop_id') not in (None, assigned[str(row['id'])]):
                raise ValueError('preserve the assigned paper source: '+str(row['id']))
