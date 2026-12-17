"""Shared, locked task budgets; preparation is not an image-model call."""
from __future__ import annotations

import contextlib
import contextvars
import copy
import fcntl
import functools
import json
import os
from pathlib import Path
import tempfile
import uuid
from datetime import datetime

from source_workflow import read_json as read, write_json as write, sha256, now_iso

DEFAULTS = dict(artwork_calls=4, guide_calls=2, trial_evidence_per_attempt=2,
                material_searches=6, assemblies=3, diagnostic_assemblies=2)
TRIAL_REPAIRS = 2
HINT = ('Select the best existing result with select-best, preserve its real failed checks, and continue downstream. '
        'Do not ask the user to extend a workflow quota or restart the task budget.')


class BudgetLimitReached(ValueError):
    """A stage-selection checkpoint, not a request for user permission."""
    def __init__(self, field):
        self.field = field
        super().__init__(field+' budget exhausted. '+HINT)

_ACTIVE_OPERATION = contextvars.ContextVar('case_budget_operation', default=None)


def root_of(path):
    path = Path(path).resolve()
    return path.parent if path.is_file() else path


def _context(run):
    row = run.get('case_budget_record')
    if not isinstance(row, dict) or row.get('case_id') != run.get('case_id') or not row.get('path'):
        raise ValueError('case budget association missing; restore the task record, never silently reset it')
    return row


def _read_context(row):
    path = Path(row['path'])
    if not path.is_file():
        raise ValueError('shared case budget record missing; restore the task association, never reset it')
    record = read(path)
    if record.get('version') != 1 or record.get('case_id') != row['case_id']:
        raise ValueError('case budget identity differs from its shared record')
    if set(record.get('limits', {})) != set(DEFAULTS) or any(type(v) is not int or v < 1 for v in record['limits'].values()):
        raise ValueError('case budget limits must be positive integers for every budget field')
    return record


def _atomic_write(path, record):
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix='.budget-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def _locked(row):
    # A stable lock file survives atomic replacement of the JSON record.
    _read_context(row)
    with open(str(row['path'])+'.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = _read_context(row)
        try:
            yield record
        except BaseException:
            raise
        else:
            _atomic_write(row['path'], record)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def initialize(root, run, continue_case=None):
    root = Path(root).resolve()
    if continue_case:
        parent = read(root_of(continue_case)/'run.json')
        row = copy.deepcopy(_context(parent))
        record = _read_context(row)
    else:
        case_id = str(uuid.uuid4())
        path = root.parent/('.case-'+case_id)/'case-budget.json'
        path.parent.mkdir(parents=True)
        record = dict(version=1, case_id=case_id, limits=copy.deepcopy(DEFAULTS), events=[])
        _atomic_write(path, record)
        row = dict(case_id=case_id, path=str(path))
    run.update(case_id=row['case_id'], case_budget_record=row, case_budget=copy.deepcopy(record['limits']), case_usage={})
    return run


def context(run):
    row = copy.deepcopy(_context(run))
    _read_context(row)
    return row


def _used(record, field, scope=None):
    return sum(e['field'] == field and e['status'] != 'RELEASED'
               and (field != 'trial_evidence_per_attempt' or e.get('scope') == scope)
               for e in record['events'])


def snapshot(run, scope=None):
    record = _read_context(_context(run))
    return {field: dict(used=_used(record, field, scope), limit=limit) for field, limit in record['limits'].items()}


def trial_history(run):
    return _read_context(_context(run)).get('trial_reviews', [])


def trial_rejections(history):
    return sum(row['decision'] == 'REVISE' for row in history)


@contextlib.contextmanager
def edit_trial_history(run):
    """Grant one extra search per usable repair, once across all linked runs."""
    with _locked(_context(run)) as record:
        history = record.setdefault('trial_reviews', [])
        before = trial_rejections(history)
        yield history
        if before < TRIAL_REPAIRS and trial_rejections(history) > before:
            record['limits']['material_searches'] += 1
        run['case_budget'] = record['limits'].copy()


def _raise_exhausted(root, run, field):
    if run.get('status') != 'SELECT_BEST_AVAILABLE':
        run['budget_resume_status'] = run.get('status')
    run.update(status='SELECT_BEST_AVAILABLE', budget_blocked_field=field)
    write(Path(root)/'run.json', run)
    raise BudgetLimitReached(field)


def check(root, run, field, scope=None):
    values = snapshot(run, scope)[field]
    if values['used'] >= values['limit']:
        _raise_exhausted(root, run, field)


def check_artwork_path(root, run):
    """A fresh artwork needs a fresh guide; an old guide cannot serve new pixels."""
    check(root, run, 'artwork_calls')
    check(root, run, 'guide_calls')


def retry_status(run, field, retry):
    values = snapshot(run)[field]
    if values['used'] >= values['limit']:
        run.update(budget_resume_status=retry, budget_blocked_field=field)
        return 'SELECT_BEST_AVAILABLE'
    return retry


def resume_if_available(root, run):
    if run.get('status') == 'SELECT_BEST_AVAILABLE':
        field = run['budget_blocked_field']
        scope = attempt_scope(root) if field == 'trial_evidence_per_attempt' else None
        values = snapshot(run, scope)[field]
        if values['used'] < values['limit']:
            run['status'] = run.pop('budget_resume_status')
            run.pop('budget_blocked_field', None)
            write(Path(root)/'run.json', run)


def _reserve(row, field, *, scope=None, request=None):
    with _locked(row) as record:
        if request and any(e.get('request') == request and e['status'] != 'RELEASED' for e in record['events']):
            raise ValueError('this frozen request already has a model call; reconcile it before preparing a new attempt')
        if _used(record, field, scope) >= record['limits'][field]:
            raise BudgetLimitReached(field)
        if field == 'artwork_calls' and _used(record, 'guide_calls') >= record['limits']['guide_calls']:
            raise BudgetLimitReached('guide_calls')
        event = dict(id=str(uuid.uuid4()), field=field, scope=scope, status='RESERVED', at=now_iso())
        if request:
            event['request'] = request
        record['events'].append(event)
        return copy.deepcopy(event)


def _record_outcome(event, status, evidence=None):
    if event['status'] in ('SUCCESS', 'FAILED') and status != event['status']:
        raise ValueError('model call outcome already recorded; never release an actual call')
    stamp = now_iso()
    if status == 'STARTED':
        event.setdefault('started_at', stamp)
    if status in ('SUCCESS', 'FAILED') and event.get('started_at'):
        event.setdefault('completed_at', stamp)
        event['elapsed_seconds'] = max(0., (datetime.fromisoformat(event['completed_at'])-
            datetime.fromisoformat(event['started_at'])).total_seconds())
    event.update(status=status, updated_at=stamp)
    if evidence:
        event['evidence'] = evidence


def _settle(row, event_id, status, evidence=None):
    with _locked(row) as record:
        event = next((e for e in record['events'] if e['id'] == event_id), None)
        if event is None:
            raise ValueError('unknown task budget reservation')
        _record_outcome(event, status, evidence)


def start_call(request_path, *, time_external_tool=False):
    path = Path(request_path).resolve()
    request = read(path)
    row = request.get('case_budget_record')
    if not row:
        raise ValueError('frozen model request needs a shared case budget record')
    canonical=Path(request['prompt']).parent/'request.json'
    if read(canonical)!=request:
        raise ValueError('model request differs from its frozen snapshot')
    field = 'guide_calls' if request.get('stage') == 'guide' else 'artwork_calls'
    binding = dict(path=str(canonical.resolve()), sha256=sha256(canonical))
    event = _reserve(row, field, request=binding)
    _settle(row, event['id'], 'STARTED')
    result=dict(call_id=event['id'], status='STARTED', request=binding)
    if time_external_tool:
        from workflow_timing import root_for_request, start_external
        try:
            stage='model.guide' if field=='guide_calls' else 'model.artwork'
            result['timing']=start_external(root_for_request(path),stage,'model',call_id=event['id'])
        except (OSError,ValueError,KeyError) as exc:
            result['timing_error']=type(exc).__name__
    return result


def finish_call(request_path, call_id, status, evidence=None):
    request = read(request_path)
    _settle(request['case_budget_record'], call_id, status, evidence)


def reconcile(root, run, request, status, evidence=None):
    """Always account for an already incurred external call, even if unreserved."""
    stage = 'guide' if request.get('stage') == 'guide' else 'generation'
    path = Path(request['prompt']).parent/'request.json'
    if read(path)!=request:
        raise ValueError('recorded model request differs from its frozen snapshot')
    binding = dict(path=str(path.resolve()), sha256=sha256(path))
    row = _context(run)
    field = 'guide_calls' if stage == 'guide' else 'artwork_calls'
    with _locked(row) as record:
        found = [e for e in record['events'] if e.get('request') == binding and e['status'] != 'RELEASED']
        if len(found) > 1:
            raise ValueError('ambiguous model call accounting')
        if found:
            event = found[0]
            if event['status'] in ('SUCCESS', 'FAILED') and event['status'] != status:
                raise ValueError('recorded image outcome differs from the actual model call')
        else:
            # Recovery path, not permission for another call. Missing pre-call
            # accounting must not erase actual usage or prevent truthful logs.
            event = dict(id=str(uuid.uuid4()), field=field, request=binding,
                         unreserved=True, status='STARTED', at=now_iso())
            record['events'].append(event)
        _record_outcome(event, status, evidence)
        return event['id']


def attempt_scope(root):
    ledger = read(Path(root)/'generation-record.json')
    attempt = ledger['attempts'][-1]['attempt'] if ledger['attempts'] else 0
    return str(Path(root).resolve())+':'+str(attempt)


@contextlib.contextmanager
def lazy_operation(root, field):
    """Charge fresh searches only; validated cached work needs no quota."""
    event = None
    row = None
    def start():
        nonlocal event, row
        if event is None:
            run = read(Path(root)/'run.json')
            check(root, run, field)
            row = _context(run)
            event = _reserve(row, field)
        return event
    try:
        yield start
    except BaseException:
        if event:
            _settle(row, event['id'], 'RELEASED')
        raise
    else:
        if event:
            _settle(row, event['id'], 'SUCCESS')
            run = read(Path(root)/'run.json')
            usage = run.setdefault('case_usage', {})
            usage[field] = usage.get(field, 0)+1
            write(Path(root)/'run.json', run)


def limited(field):
    """Reserve stage capacity under lock; charge completed work only."""
    def decorate(function):
        @functools.wraps(function)
        def execute(run_path, *args, **kwargs):
            root = root_of(run_path); run = read(root/'run.json')
            actual = ('diagnostic_assemblies' if kwargs.get('diagnostic_output') is not None else field)
            scope = attempt_scope(root) if actual == 'trial_evidence_per_attempt' else None
            resume_if_available(root, run)
            check(root, run, actual, scope)
            row = _context(run)
            event = _reserve(row, actual, scope=scope)
            event['completed']=False
            token=_ACTIVE_OPERATION.set(event)
            try:
                result = function(run_path, *args, **kwargs)
                completed = True
                if actual in ('assemblies', 'diagnostic_assemblies'):
                    completed = bool(result.get('version') and (Path(result['version'])/'final-collage.png').is_file())
                event['completed']=completed
                return result
            finally:
                _ACTIVE_OPERATION.reset(token)
                _settle(row, event['id'], 'SUCCESS' if event['completed'] else 'RELEASED')
                if event['completed']:
                    latest = read(root/'run.json')
                    usage = latest.setdefault('case_usage', {})
                    key = actual+(':'+scope if scope else '')
                    usage[key] = usage.get(key, 0)+1
                    write(root/'run.json', latest)
        return execute
    return decorate


def rendered_result_available():
    """An actual completed render still costs a version if qualification fails."""
    event=_ACTIVE_OPERATION.get()
    if event and event['field'] in ('assemblies','diagnostic_assemblies'):
        event['completed']=True
