"""Route reviewed reference failures back to actual brief or artwork repairs."""
import copy
import re
from pathlib import Path

from assembly_core import asset
from composition_policy import reference_checks
from source_workflow import read_json as read, sha256


POLICY = 'reference_development_policy_version'
RECOMPOSITION_CHECKS = ('observed_detail_and_rhythm', 'colour_harmony', 'theme_and_originality')
ART_FIELDS = frozenset({
    'chosen_subject', 'subject_structure', 'visual_plan', 'material_regions',
    'critical_features', 'fine_detail_requirements', 'global_value_structure',
    'global_light_logic', 'eye_plan', 'scene_exclusions', 'subject_selection',
})
NON_ART_FIELDS = frozenset({
    'guide', 'guide_spec', 'technical_guides', 'segmentation', 'target_piece_count',
    'generation_history', 'old_repair_history', 'audit_history',
    'source_evidence', 'material_opportunities', 'planning_audit', 'reference_risks', 'stock_demand',
    'source_observations', 'user_request_quote',
})
_MISSING = object()


def check_version(record):
    """Every current run and frozen request records this marker."""
    if record.get(POLICY) != 1 or type(record.get(POLICY)) is not int:
        raise ValueError('reference development policy differs from the frozen request')


def _checked(row):
    if not isinstance(row, dict) or not row.get('path') or not row.get('sha256'):
        raise ValueError('bound reference feedback asset required')
    path = Path(row['path'])
    if sha256(path) != row['sha256']:
        raise ValueError('reference feedback asset changed: '+str(path))
    return path


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label+' must be nonempty text')


def _field_parts(field):
    if not isinstance(field, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*(?:\.(?:[A-Za-z_][A-Za-z_0-9]*|[0-9]+))*', field):
        raise ValueError('brief feedback fields must be concrete dot paths')
    parts = field.split('.')
    if parts[0] not in ART_FIELDS or any(part in NON_ART_FIELDS for part in parts):
        raise ValueError('brief feedback must target artwork fields: '+field)
    if len(parts) == 1 and parts[0] in {'visual_plan', 'material_regions'}:
        raise ValueError('brief feedback must locate the affected artwork field: '+field)
    return parts


def _value(brief, field):
    value = brief
    for part in _field_parts(field):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return _MISSING
    return value


def _normalized(value):
    # Whitespace-only edits cannot stand in for a changed picture decision.
    if isinstance(value, str):
        return ' '.join(value.split())
    if isinstance(value, dict):
        return {k: _normalized(v) for k, v in value.items() if k not in NON_ART_FIELDS}
    if isinstance(value, list):
        return [_normalized(v) for v in value]
    return value


def validate_review(root, run, item, review, passed):
    """Return frozen repair intent; aesthetics still require an Agent judgment."""
    check_version(run);check_version(item['request'])
    if passed:
        return None
    if review.get('decision', 'REVISE') != 'REVISE':
        return None
    kind = review.get('repair_kind')
    if kind not in ('recompose_brief', 'edit_artwork'):
        raise ValueError('failed reference requires repair_kind recompose_brief or edit_artwork')
    failures = [key for key, row in reference_checks(review.get('checks', {})).items()
                if row.get('status') != 'pass']
    if any(key in failures for key in RECOMPOSITION_CHECKS) and kind != 'recompose_brief':
        raise ValueError('observed detail, originality or colour harmony failure must return to the brief')
    brief = item['request'].get('composition_contract', {}).get('brief')
    frozen = read(_checked(brief))
    feedback = review.get('brief_feedback', [])
    if kind == 'recompose_brief':
        if not isinstance(feedback, list) or not feedback:
            raise ValueError('recomposition requires located brief_feedback')
        for row in feedback:
            if not isinstance(row, dict):
                raise ValueError('brief_feedback entries must describe a located repair')
            for field in ('issue', 'required_change'):
                _text(row.get(field), 'brief_feedback.'+field)
            fields = row.get('fields')
            if (not isinstance(fields, list) or not fields
                    or any(not isinstance(field, str) for field in fields)
                    or len(set(fields)) != len(fields)):
                raise ValueError('brief_feedback.fields must name distinct affected artwork fields')
            for field in fields:
                _field_parts(field)
                # A missing leaf may be added, but not an invented planning root.
                if _value(frozen, field) is _MISSING and '.' not in field:
                    raise ValueError('brief feedback field does not exist: '+field)
    elif feedback:
        raise ValueError('brief defects require recompose_brief, not edit_artwork')
    return dict(version=1, repair_kind=kind, artwork=copy.deepcopy(item['image']),
                brief=copy.deepcopy(brief), failed_checks=failures,
                brief_feedback=copy.deepcopy(feedback))


def validate_revision(root, parent, assessment, review, mode, new_brief):
    """Bind a failed-reference retry to its reviewed route and changed decisions."""
    record_path = Path(root)/'generation-record.json'
    attempts = read(record_path).get('attempts', []) if record_path.exists() else []
    item = attempts[-1] if attempts else None
    check_version(parent)
    if item:check_version(item['request'])
    # Provider failures and downstream material/final repairs keep their own routes.
    if not item or item.get('status') != 'REVISE' or not item.get('review'):
        return None
    bound_review = item['review']
    reviewed = read(_checked(bound_review))
    reference = review.get('reference_review')
    if reference is None and asset(assessment) == bound_review:
        reference = bound_review
    if reference != bound_review:
        raise ValueError('reference retry must bind the actual failed reference_review')
    _checked(reference)
    if review.get('image_sha256') != item['image']['sha256']:
        raise ValueError('reference feedback must bind the reviewed artwork image')
    _checked(item['image'])
    feedback_asset = item.get('reference_feedback')
    feedback = read(_checked(feedback_asset))
    expected = validate_review(root, parent, item, reviewed, False)
    if expected is None or feedback != dict(expected, reference_review=bound_review):
        raise ValueError('reference feedback differs from the actual failed review')
    kind = feedback['repair_kind']
    if mode != ('regenerate' if kind == 'recompose_brief' else 'edit'):
        raise ValueError('next-round mode must follow reviewed repair_kind: '+kind)
    if review.get('repair_kind', kind) != kind:
        raise ValueError('next-round cannot change the reviewed repair_kind')
    before = read(_checked(feedback['brief']))
    changes = []
    if kind == 'recompose_brief':
        for row in feedback['brief_feedback']:
            for field in row['fields']:
                old, new = _value(before, field), _value(new_brief, field)
                if new is _MISSING or (old is not _MISSING and _normalized(old) == _normalized(new)):
                    raise ValueError('recomposition must change the targeted artwork field: '+field)
                change = dict(field=field, after=copy.deepcopy(new), issue=row['issue'],
                              required_change=row['required_change'])
                if old is not _MISSING:
                    change['before'] = copy.deepcopy(old)
                else:
                    change['before_exists'] = False
                changes.append(change)
    result = dict(reference_feedback=copy.deepcopy(feedback_asset), brief_changes=changes,
                  repair_kind=kind)
    if reviewed.get('blind_reading', {}).get('identified_as_intended') is False:
        result['recognition_repair_of'] = bound_review
    return result
