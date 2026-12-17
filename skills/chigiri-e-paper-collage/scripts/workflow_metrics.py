"""Exclusive stage timings and explicit external intervals for current runs.

Inter-command silence is never counted as Agent review or model work. External
intervals need explicit timing and evidence; absent measurements stay absent.
"""
from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import hashlib
import json
import math
import sys
from pathlib import Path
import time
import fcntl
from datetime import datetime, timezone
from run_recording import mode_for_init, mode_for_run

_ACTIVE = contextvars.ContextVar('collage_metrics', default=None)
_STACK = contextvars.ContextVar('collage_metric_stack', default=())
CATEGORIES = ('search_allocation', 'assembly_checks', 'evidence_io', 'model_wait', 'agent_review')


def append(root, row):
    root = Path(root)
    if root.is_file():
        root = root.parent
    if not (root/'run.json').is_file():
        return
    with (root/'performance.jsonl').open('a', encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False)+'\n')
        stream.flush()
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def measure(category):
    session = _ACTIVE.get()
    if session is None:
        yield
        return
    if category not in CATEGORIES:
        raise ValueError('unknown performance category: '+category)
    frame = dict(start=time.perf_counter(), children=0.)
    stack = _STACK.get()
    token = _STACK.set(stack+(frame,))
    try:
        yield
    finally:
        elapsed = time.perf_counter()-frame['start']
        session['seconds'][category] = session['seconds'].get(category, 0.)+max(0., elapsed-frame['children'])
        if stack:
            stack[-1]['children'] += elapsed
        _STACK.reset(token)


def measured(category):
    def decorate(function):
        @functools.wraps(function)
        def execute(*args, **kwargs):
            with measure(category):
                return function(*args, **kwargs)
        return execute
    return decorate


def operation(command, root_parameter):
    """Collect direct API work too; nested calls share the existing session."""
    import inspect
    def decorate(function):
        signature = inspect.signature(function)
        @functools.wraps(function)
        def execute(*args, **kwargs):
            if _ACTIVE.get() is not None:
                return function(*args, **kwargs)
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            root = bound.arguments[root_parameter]
            enabled = (mode_for_init(bound.arguments['recording'], bound.arguments['continue_case']) == 'full'
                       if command == 'init' else mode_for_run(root) == 'full')
            with collect(command, root, enabled=enabled):
                return function(*args, **kwargs)
        return execute
    return decorate


@contextlib.contextmanager
def collect(command, root=None, *, enabled=True):
    if not enabled:
        yield
        return
    row = dict(version=1, kind='command', command=command, seconds={}, status='SUCCESS',
               at=datetime.now(timezone.utc).isoformat())
    token = _ACTIVE.set(row)
    stack = _STACK.set(())
    started = time.perf_counter()
    try:
        yield row
    except BaseException:
        row['status'] = 'FAILED'
        raise
    finally:
        row['total_seconds'] = time.perf_counter()-started
        row['unattributed_seconds'] = max(0., row['total_seconds']-sum(row['seconds'].values()))
        row['unmeasured_categories'] = [key for key in CATEGORIES if key not in row['seconds']]
        _STACK.reset(stack)
        _ACTIVE.reset(token)
        if root is not None:
            try:
                append(root, row)
            except (OSError, ValueError, TypeError) as error:
                # Observation failures must preserve both successful results
                # and the original stage exception, including settled budgets.
                try:
                    print('Performance log incomplete: '+type(error).__name__, file=sys.stderr)
                except OSError:
                    pass


def record_interval(root, category, seconds, evidence, *, note=None):
    if category not in ('model_wait', 'agent_review') or not math.isfinite(seconds) or seconds < 0:
        raise ValueError('external interval needs a model_wait/agent_review category and finite nonnegative seconds')
    path = Path(evidence).resolve()
    row = dict(version=1, kind='external_interval', category=category, seconds=seconds,
               evidence=dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    if note:
        row['note'] = note
    append(root, row)
    return row


def summarize(root):
    root = Path(root)
    if root.is_file():
        root = root.parent
    seconds = {}
    commands = []
    path = root/'performance.jsonl'
    for line in path.read_text().splitlines() if path.is_file() else []:
        row = json.loads(line)
        if row['kind'] == 'command':
            commands.append(row)
            for key, value in row['seconds'].items():
                seconds[key] = seconds.get(key, 0.)+value
        elif row['kind'] == 'external_interval':
            key = row['category']
            seconds[key] = seconds.get(key, 0.)+row['seconds']
    # Shared task accounting contains actual started calls, including failed
    # calls. Do not infer model time from request preparation or quiet periods.
    run = json.loads((root/'run.json').read_text())
    calls = []
    if run.get('case_budget_record'):
        budget = json.loads(Path(run['case_budget_record']['path']).read_text())
        for event in budget['events']:
            request = event.get('request', {})
            if event['field'] in ('artwork_calls', 'guide_calls') and request.get('path'):
                if Path(request['path']).is_relative_to(root.resolve()):
                    calls.append(event)
    timed=[]
    if calls:
        from workflow_timing import report
        actual={row['call_id']:row['tool_wall_seconds'] for row in report(root)['model_calls']}
        timed=[actual[event['id']] for event in calls if actual.get(event['id']) is not None]
        if timed:
            seconds['model_wait']=sum(timed)
    return dict(seconds=seconds, commands=commands, measured_model_calls=len(timed),
        unmeasured_model_calls=len(calls)-len(timed),
        accounted_model_call_wall_seconds=sum(event.get('elapsed_seconds',0.) for event in calls),
        unmeasured_categories=[key for key in CATEGORIES if key not in seconds],
        model_time_scope='Observed tool interval linked by call ID. Accounting time may include recording and review.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--report', action='store_true')
    parser.add_argument('--category', choices=('agent_review',))
    parser.add_argument('--seconds', type=float)
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    root = args.run.parent if args.run.is_file() else args.run
    if not (root/'run.json').is_file():
        parser.error('--run must identify an existing run')
    if args.report:
        print(json.dumps(summarize(root), ensure_ascii=False, indent=2))
        return
    if args.category is None or args.seconds is None or args.evidence is None:
        parser.error('recording an interval requires --category, --seconds and --evidence')
    print(json.dumps(record_interval(root, args.category, args.seconds, args.evidence), ensure_ascii=False))


if __name__ == '__main__':
    main()
