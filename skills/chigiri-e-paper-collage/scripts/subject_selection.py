"""Photo-grounded original selection with independent material evidence.

This checks declared objects and intent, not semantic recognition of photos.
The Agent must inspect the original photos and normalize equivalent object names.
"""
POLICY = 'subject_selection_policy_version'
REVIEW_CHECK = 'theme_and_originality'
OBSERVATION_PROMPT = (
    'Prioritize the visual interest of specific everyday observations and their inventive realization in actual paper. '
    'An ordinary subject needs no symbolic story. Let its shape, state, texture, relationships and the selected '
    'native marks or cut arrangements make it worth looking at. Atmosphere is optional context. '
    'Different observations of the same subject are possible when they reveal materially different structures '
    'or paper expressions, not merely another placement or a slightly different angle. '
    'Material photos supply paper colours and unchanged native print, not photographed objects or scenes to recreate. '
    'Do not replace the selected observation with an object from a material photo. '
    'Only an explicitly quoted user request permits reproducing a specified subject or blueprint.')


VERSION = 3


def check_version(record):
    """Every current run and frozen request records photo-grounded joint selection."""
    if record.get(POLICY) != VERSION or type(record.get(POLICY)) is not int:
        raise ValueError('subject selection policy differs from the frozen request')


def _text(value,name):
    if not isinstance(value,str) or not value.strip():raise ValueError(name+' must be nonempty text')
    return ' '.join(value.split()).casefold()


def _objects(value,name,empty=False):
    if not isinstance(value,list) or (not empty and not value):raise ValueError(name+' must list observed/depicted object identities')
    result=[_text(x,name) for x in value]
    if len(set(result))!=len(result):raise ValueError(name+' must not repeat object identities')
    return set(result)


def available_sources(manifest, constraints):
    available = {s['id'] for s in manifest['source_images']}
    if constraints.get('allowed_source_ids') is not None:
        available &= set(constraints['allowed_source_ids'])
    available -= {r['source_id'] for r in constraints.get('excluded_sources', []) if isinstance(r, dict)}
    if constraints.get('reference_image'):
        available.discard(constraints['reference_image']['source_id'])
    return available


def validate(brief,run,manifest):
    check_version(run)
    mode=brief.get('selection_mode')
    if mode != 'reference_subject':
        raise ValueError('the blueprint workflow requires a designated reference_subject')
    plan=brief.get('subject_selection')
    if not isinstance(plan,dict):raise ValueError('subject_selection must record the selected observation and its origin')
    if 'atmosphere' in plan and not isinstance(plan['atmosphere'], str):
        raise ValueError('subject_selection.atmosphere must be text when provided')
    chosen=_text(plan.get('chosen_concept'),'subject_selection.chosen_concept')
    chosen_objects=_objects(plan.get('chosen_objects'),'subject_selection.chosen_objects')
    available=available_sources(manifest,brief)
    observations=plan.get('source_observations')
    if not isinstance(observations,list):raise ValueError('source_observations must inspect original material photos')
    seen=set()
    for row in observations:
        if not isinstance(row,dict) or row.get('source_id') not in available or row['source_id'] in seen:
            raise ValueError('source_observations must cover each available original once')
        seen.add(row['source_id'])
        _objects(row.get('depicted_objects'),'source_observations.depicted_objects',empty=True)
        if 'atmosphere' in row and not isinstance(row['atmosphere'], str):
            raise ValueError('source_observations.atmosphere must be text when provided')
    if seen!=available:raise ValueError('source_observations must cover all available originals, not just selected crops')
    quote = plan.get('user_request_quote')
    _text(quote, 'subject_selection.user_request_quote')
    if quote != run.get('requested_subject'):
        raise ValueError('specified subject requires the actual user request quote recorded at init')
    if not brief.get('reference_image'):
        raise ValueError('reference subject requires a designated blueprint')
    matched=False
    for candidate in brief['composition_candidates']:
        concept=_text(candidate.get('concept'),'composition_candidates.concept')
        objects=_objects(candidate.get('subject_objects'),'composition_candidates.subject_objects')
        if concept==chosen and objects==chosen_objects:matched=True
    if not matched:raise ValueError('chosen concept/objects must match a reviewed candidate')
