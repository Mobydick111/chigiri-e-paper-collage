"""Independent visual review of the proposed cuts, before the material lock."""
import json
from pathlib import Path
import sys
from uuid import uuid4

import numpy as np

import case_budget as budget
from assembly_core import asset
from material_candidates import _array_hash, _checked_asset
from material_framing import indexed_atlas
from source_workflow import read_json as read, write_json as write

CHECKS = {
    'hierarchy': 'At thumbnail size compare the focal point, main colour masses and light/dark order.',
    'transitions': 'Trace neighbouring hues, gradients, bands and value changes against the artwork.',
    'materials': 'Where do native photographic marks help the form or compete with it? Is the paper inventive?',
    'detail': 'At native size inspect defining details, accidental marks, quiet neighbours and repeated texture.',
    'opportunities': 'Compare the available album and crop sheets. Identify a specific useful motif or explain the trade-off.',
}

INSTRUCTIONS = """You are the independent art critic. Open the reference and trial at thumbnail and
native size, inspect the numbered overlay, every stock sheet and relevant originals. Judge the actual
graded cuts before torn edges. Allow surprising local colour when the whole still works. Reject lost
hierarchy, broken transitions, distracting motifs or a missed material opportunity that weakens the work.
Use only these images. Do not read the author's rationale. On repair also open the previous trial
and compare each prior issue in order. Prepare a JSON object with request_sha256 (provided
by the host), independent (true), decision (PASS or REVISE), checks (each named check maps to status
pass or revise and a distinct, located observation), issues (one object per failure with check,
piece_ids as strings from the overlay and a concrete action within the reviewed shapes), and on repair
reassessment (one distinct visual comparison string per prior issue, in order). If a problem remains,
mark that check revise again and locate the remaining problem. PASS requires all checks pass and issues [].
If you cannot inspect the images report that limitation instead of a decision.
Use your own host-assigned task name or ID from this invocation. Never list agents, read transcripts
or open other reviews to find it. With shared write access and a known ID, save your JSON at submission.reply and run
the skill's review-trial command yourself using submission.python, submission.cli, --run submission.run,
--assessment submission.reply and --reader-id YOUR_HOST_AGENT_ID. Do not change any other files.
Return the recorded status and reply path. If you cannot submit directly, return the unedited JSON
for the coordinator to record. Do not change the verdict to resolve a submission error."""


def _binding(run, report, author, picks):
    # Ignore candidate labels, hidden bleed and PNG metadata when checking a repair.
    return dict(run_id=run['run_id'], report=asset(report), author=author,
                support=run['support_background']['sha256'],
                candidate_ids={k: c['id'] for k, c in picks.items()},
                graded={k: c['evidence']['graded']['sha256'] for k, c in picks.items()},
                pixels={k: _array_hash(np.asarray(c['_graded'])[c['_visible']]) for k, c in picks.items()})


def _request(entry):
    request = read(_checked_asset(entry['request']))
    for row in [request['reference'], request['trial'], request['numbered'],
                *request['stock_sheets'], *request['originals'].values()]:
        _checked_asset(row)
    if 'previous_trial' in request:
        _checked_asset(request['previous_trial'])
    return request


def _result(entry, history):
    failures = budget.trial_rejections(history)
    # A REVISE opens the next repair. It is consumed when a new trial is submitted.
    used = failures - int(entry['decision'] == 'REVISE')
    result = dict(request=entry['request']['path'], request_sha256=entry['request']['sha256'],
                  repairs_remaining=max(0, budget.TRIAL_REPAIRS - used))
    if entry['decision'] == 'PENDING':
        return dict(result, status='AWAITING_TRIAL_REVIEW',
                    next_step='Give a fresh independent agent its own task name, request and request_sha256. '
                              'Have it submit review-trial, then inspect status before locking materials.')
    result['report'] = entry['assessment']['path']
    result['reader_id'] = entry['reader_id']
    if entry['decision'] == 'PASS':
        return dict(result, status='TRIAL_APPROVED',
                    next_step='Repeat choose-materials with the same report, choices and author to lock this trial.')
    issues = read(_checked_asset(entry['assessment']))['issues']
    result.update(issue_count=len(issues), issues=issues,
                  affected_piece_ids=sorted({key for issue in issues for key in issue['piece_ids']}, key=int))
    if failures > budget.TRIAL_REPAIRS:
        return dict(result, status='TRIAL_REVIEW_EXHAUSTED',
                    next_step='Keep the trials and unresolved critique locally. Report the unfinished stage. '
                              'No material lock, formal assembly or approval of a rejected trial.')
    return dict(result, status='NEEDS_MATERIAL_REVISION',
                next_step='Read the full critique. Change visible cuts in each flagged area, use plan-materials '
                          'or search-materials, then choose-materials for fresh independent review.')


def _repair(history, binding):
    """Require a visible change in each criticised area, even across new searches."""
    rejected = [row for row in history if row['decision'] == 'REVISE']
    if any(read(_checked_asset(row['binding']))['pixels'] == binding['pixels'] for row in rejected):
        raise ValueError('rejected trial pixels unchanged; reselect the affected cuts')
    if not history or history[-1]['decision'] != 'REVISE':
        return {}
    last = history[-1]
    old = read(_checked_asset(last['binding']))['pixels']
    changed = sorted(k for k, value in binding['pixels'].items() if value != old.get(k))
    review = read(_checked_asset(last['assessment']))
    issues = []
    for issue in review['issues']:
        if not set(changed).intersection(issue['piece_ids']):
            raise ValueError('change visible material in each rejected area: ' + ', '.join(issue['piece_ids']))
        issues.append(dict(issue, observation=review['checks'][issue['check']]['observation']))
    return dict(previous_trial=_request(last)['trial'], prior_issues=issues, changed_piece_ids=changed)


def require_review(root, run, report_path, author, picks, plan, visible, boxes, index):
    """Return an approved receipt, or hand off an exact trial without freezing anything."""
    from material_selection import selection_canvas

    binding = _binding(run, report_path, author, picks)
    with budget.edit_trial_history(run) as history:
        if budget.trial_rejections(history) > budget.TRIAL_REPAIRS:
            return None, _result(history[-1], history)
        last = history[-1] if history else None
        if last and last['decision'] in ('PENDING', 'PASS') and read(_checked_asset(last['binding'])) == binding:
            _request(last)
            if last['decision'] == 'PASS':
                _checked_asset(last['assessment'])
                return last, None
            return None, _result(last, history)
        if last and last['decision'] == 'PENDING':
            raise ValueError('finish the pending independent trial review before changing choices')
        repair = _repair(history, binding)
        out = root/'trial-reviews'/str(uuid4())
        out.mkdir(parents=True)
        # Compose from the checked candidates, including combinations other than the search winner.
        canvas, _ = selection_canvas(out, root, picks, visible, boxes, plan['canvas'], ())
        ledger = read(report_path)['inputs']['source_ledger']
        sheets = indexed_atlas(index, ledger, out/'stock')['sheets']
        originals = {row['source_id']: dict(path=row['original_path'], sha256=row['original_sha256'])
                     for row in read(_checked_asset(ledger)).values()}
        numbered = plan.get('review_images', {}).get('reference_overlay')
        if numbered:
            _checked_asset(numbered)
        else:
            labels = _checked_asset(plan['labels'])
            overlay = labels.with_name('reference-overlay.png')
            numbered = asset(overlay if overlay.is_file() else labels.with_name('numbered-regions.png'))
        submission = dict(python=sys.executable, cli=str(Path(__file__).resolve().with_name('orchestrate_generation.py')),
                          run=str(root), reply=str(out/'critic-reply.json'))
        request = dict(instructions=INSTRUCTIONS, checks=CHECKS, reference=asset(root/'reference-approved.png'),
                       trial=canvas, numbered=numbered, piece_ids=sorted(picks, key=int), originals=originals,
                       stock_sheets=sheets, submission=submission, **repair)
        write(out/'request.json', request)
        write(out/'binding.json', binding)
        entry = dict(request=asset(out/'request.json'), binding=asset(out/'binding.json'), decision='PENDING')
        history.append(entry)
        return None, _result(entry, history)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate(reply, request, binding):
    checks = reply.get('checks')
    if not isinstance(checks, dict) or set(checks) != set(CHECKS):
        raise ValueError('independent art review needs every named check')
    for key, row in checks.items():
        if (not isinstance(row, dict) or row.get('status') not in ('pass', 'revise')
                or not _text(row.get('observation'))):
            raise ValueError('supply a visual finding for ' + key)
    if len({r['observation'].strip() for r in checks.values()}) != len(CHECKS):
        raise ValueError('give distinct visual observations instead of a repeated sign-off')
    failed = {k for k, row in checks.items() if row['status'] == 'revise'}
    issues = reply.get('issues')
    if not isinstance(issues, list) or reply.get('decision') != ('REVISE' if failed else 'PASS'):
        raise ValueError('trial decision must agree with the visual checks and include issues')
    for issue in issues:
        ids = issue.get('piece_ids') if isinstance(issue, dict) else None
        if (not isinstance(ids, list) or not ids or not all(_text(k) and k in binding['pixels'] for k in ids)
                or not _text(issue.get('action')) or not _text(issue.get('check')) or issue['check'] not in failed):
            raise ValueError('locate each failure on real piece_ids and give a corrective action')
    if {issue['check'] for issue in issues} != failed:
        raise ValueError('give located issues for every failed check')
    if 'prior_issues' in request:
        comparisons = reply.get('reassessment')
        if (not isinstance(comparisons, list) or len(comparisons) != len(request['prior_issues'])
                or not all(map(_text, comparisons)) or len(set(map(str.strip, comparisons))) != len(comparisons)):
            raise ValueError('compare each prior issue against the repaired trial')


def record(root, run, assessment, reader_id):
    """Keep the independent reply verbatim. Only the coordinator supplies the host ID."""
    raw = Path(assessment).read_bytes()
    reply = json.loads(raw)
    with budget.edit_trial_history(run) as history:
        if not history or history[-1]['decision'] != 'PENDING':
            raise ValueError('no pending independent trial review')
        entry = history[-1]
        binding = read(_checked_asset(entry['binding']))
        if (binding['run_id'] != run['run_id'] or not isinstance(reply, dict)
                or reply.get('request_sha256') != entry['request']['sha256']):
            raise ValueError('stale or unrelated trial review request')
        prior_readers = {read(_checked_asset(item['review'])).get('blind_reading', {}).get('reader_id')
                         for item in read(root/'generation-record.json')['attempts'] if item.get('review')}
        if (reply.get('independent') is not True or not _text(reader_id) or reader_id.strip() in prior_readers
                or reader_id.strip() == binding['author'].strip()
                or any(row.get('reader_id') == reader_id.strip() for row in history)):
            raise ValueError('use a fresh independent agent for the trial review')
        request = _request(entry)
        _checked_asset(binding['report'])
        _validate(reply, request, binding)
        path = Path(entry['request']['path']).with_name('assessment.json')
        path.write_bytes(raw)
        entry.update(decision=reply['decision'], reader_id=reader_id.strip(), assessment=asset(path))
        result = _result(entry, history)
    run['trial_review'] = result
    run['status'] = result['status']
    write(root/'run.json', run)
    return result


def validate_receipt(record, decision, run=None):
    """Recheck the approved trial when replaying a selection or certifying an assembly."""
    entry = record.get('trial_review')
    if not isinstance(entry, dict) or entry.get('decision') != 'PASS':
        raise ValueError('material selection lacks independent trial approval')
    if run is None:
        run = read(Path(entry['request']['path']).parents[2]/'run.json')
    history = budget.trial_history(run)
    if entry not in history or history[-1]['decision'] != 'PASS':
        raise ValueError('unresolved independent trial review or unknown approval')
    binding = read(_checked_asset(entry['binding']))
    _request(entry)
    _checked_asset(entry['assessment'])
    selected = record['allocation']['selected']
    if (binding['run_id'] != run['run_id'] or binding['report'] != record['proposal_report']
            or binding['support'] != run['support_background']['sha256']
            or binding['author'] != decision['reviewer']
            or binding['candidate_ids'] != {k: c['id'] for k, c in selected.items()}
            or binding['graded'] != {k: c['evidence']['graded']['sha256'] for k, c in selected.items()}):
        raise ValueError('selection differs from the independently approved trial')
