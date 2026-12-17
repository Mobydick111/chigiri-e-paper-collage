"""Task-scoped timing. Observations only: never change workflow/budget evidence."""
from __future__ import annotations

import argparse
import contextlib
import contextvars
from datetime import datetime, timezone
import fcntl
import functools
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import sys
import time
import uuid

_ACTIVE = contextvars.ContextVar('collage_timing', default=None)
_PARENT = contextvars.ContextVar('collage_timing_parent', default=None)
_ANCESTORS = contextvars.ContextVar('collage_timing_ancestors', default=())
_DETAILS = contextvars.ContextVar('collage_timing_details', default=None)
COUNTERS = {'cache_hits', 'searched_piece_count', 'reused_precheck', 'solution_count',
            'minimum_conflict_pairs', 'allocation_status', 'workflow_status', 'status',
            'warp_pixels', 'full_warp_pixels', 'composite_pixels', 'render_cache_errors'}
COUNTERS.update(kind+suffix for kind in ('edge','shadow','core','piece','ungraded')
                for suffix in ('_hits','_misses'))


def annotate(**values):
    details = _DETAILS.get()
    if details is not None:
        details.update({key: value for key, value in values.items() if key in COUNTERS
                        and isinstance(value, (int, float, bool, str))})


def stamp():
    return datetime.now(timezone.utc).isoformat()


def sample():
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(at=stamp(), monotonic_ns=time.perf_counter_ns(), cpu_ns=time.process_time_ns(),
                waited_child_cpu_seconds=child.ru_utime + child.ru_stime)


def ledger_for(run_path):
    root = Path(run_path).resolve()
    if root.name == 'run.json':
        root = root.parent
    run = json.loads((root / 'run.json').read_text())
    row = run['case_budget_record']
    budget = Path(row['path'])
    record = json.loads(budget.read_text())
    if row['case_id'] != run['case_id'] or record['case_id'] != run['case_id']:
        raise ValueError('timing task identity differs from budget association')
    return root, run, budget.parent / 'timing' / 'events.jsonl'


@contextlib.contextmanager
def locked(path, create=True):
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+', encoding='utf-8') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield stream
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def append_rows(path, rows):
    with locked(path) as stream:
        stream.seek(0, 2)
        stream.write(''.join(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n' for row in rows))
        stream.flush()


def read_rows(path):
    if not path.is_file():
        return []
    # Readers do not create directories, lock files or a missing ledger.
    with path.open(encoding='utf-8') as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        try:
            return [json.loads(line) for line in stream if line.strip()]
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def opencv_environment():
    cv2 = sys.modules.get('cv2')
    if cv2 is None:
        return None
    build = cv2.getBuildInformation()
    def value(namespace, name):
        function = getattr(namespace, name, None)
        return function() if function else None
    return dict(build_information=build, build_sha256=hashlib.sha256(build.encode()).hexdigest(),
                optimized=cv2.useOptimized(), threads=cv2.getNumThreads(),
                cpu_features=value(cv2, 'getCPUFeaturesLine'),
                ipp_version=value(getattr(cv2, 'ipp', None), 'getIppVersion'),
                ipp_enabled=value(getattr(cv2, 'ipp', None), 'useIPP'),
                ipp_not_exact_enabled=value(getattr(cv2, 'ipp', None), 'useIPP_NotExact'),
                opencl_available=value(getattr(cv2, 'ocl', None), 'haveOpenCL'),
                opencl_enabled=value(getattr(cv2, 'ocl', None), 'useOpenCL'))


def environment():
    return dict(python=sys.version, executable=sys.executable, platform=platform.platform(),
                packages={name: getattr(sys.modules[name], '__version__', None)
                          for name in ('PIL', 'numpy', 'cv2') if name in sys.modules},
                opencv=opencv_environment(),
                peak_rss_scope='process lifetime high-water mark at span end, not per-stage allocation')


class Recorder:
    def __init__(self, root, command):
        self.root = Path(root).resolve()
        if self.root.name == 'run.json':
            self.root = self.root.parent
        self.command = command
        self.session = str(uuid.uuid4())
        self.pending = []
        self.path = None
        self.run = None
        # A rejected re-init must not alter the existing run's telemetry.
        self.disabled = command == 'cli.init' and (self.root / 'run.json').exists()
        self.write_errors = set()

    def emit(self, row):
        if self.disabled:
            return
        self.pending.append(dict(version=1, session_id=self.session, pid=os.getpid(),
                                 run_dir=str(self.root), command=self.command, **row))
        try:
            if self.path is None:
                if not (self.root / 'run.json').is_file():
                    return
                self.root, self.run, self.path = ledger_for(self.root)
                meta = dict(version=1, event='session', session_id=self.session,
                            case_id=self.run['case_id'], run_id=self.run.get('run_id'),
                            run_dir=str(self.root), pid=os.getpid(), at=stamp(),
                            command=self.command, backend=self.run.get('backend'), environment=environment())
                append_rows(self.path, [meta] + self.pending)
            else:
                append_rows(self.path, self.pending)
            self.pending.clear()
        except (OSError, ValueError, KeyError) as error:
            # Telemetry is not a quality gate. A failure is visible, never
            # allowed to change the actual stage exception or result.
            self.write_errors.add(type(error).__name__)


@contextlib.contextmanager
def span(stage, *, initial=None, kind='script', call_id=None):
    recorder = _ACTIVE.get()
    if recorder is None:
        yield
        return
    sid = call_id or str(uuid.uuid4())
    begin = initial or sample()
    parent = _PARENT.get()
    ancestors = _ANCESTORS.get()
    # Intermediate tasks write to independent ledgers. Keep the entire ID
    # chain so a later reentry can still find its own task's outer span.
    recorder.emit(dict(event='start', span_id=sid, parent_id=parent, stage=stage,
                       ancestor_ids=list(ancestors), kind=kind, at=begin['at']))
    token = _PARENT.set(sid)
    ancestors_token = _ANCESTORS.set(ancestors+(sid,))
    details = {}
    details_token = _DETAILS.set(details)
    outcome, error_type = 'success', None
    try:
        yield
    except BaseException as error:
        outcome = 'interrupted' if isinstance(error, KeyboardInterrupt) else 'failure'
        error_type = type(error).__name__
        raise
    finally:
        end = sample()
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        recorder.emit(dict(event='end', span_id=sid, parent_id=parent, stage=stage,
                           kind=kind, at=end['at'], outcome=outcome, error_type=error_type,
                           wall_seconds=(end['monotonic_ns'] - begin['monotonic_ns']) / 1e9,
                           cpu_seconds=(end['cpu_ns'] - begin['cpu_ns']) / 1e9 if kind == 'script' else None,
                           waited_child_cpu_seconds=max(0., end['waited_child_cpu_seconds'] - begin['waited_child_cpu_seconds']) if kind == 'script' else None,
                           process_peak_rss_bytes=int(rss if sys.platform == 'darwin' else rss * 1024) if kind == 'script' else None,
                           counters=details))
        _DETAILS.reset(details_token)
        _ANCESTORS.reset(ancestors_token)
        _PARENT.reset(token)


@contextlib.contextmanager
def capture_run(root, command, *, initial=None):
    """Measure CLI work; programmatic callers may explicitly use this context."""
    recorder = Recorder(root, command)
    token = _ACTIVE.set(recorder)
    # Preserve nested capture ancestry. Shared-ledger reports can then exclude
    # a child's inclusive CPU even when each capture has its own session.
    try:
        with span(command, initial=initial):
            yield
    finally:
        _ACTIVE.reset(token)
        if recorder.write_errors:
            try:
                print('Timing incomplete: ' + ', '.join(sorted(recorder.write_errors)), file=sys.stderr)
            except OSError:
                pass


def timed(stage):
    """No-op outside capture_run; instrument mechanics without changing returns."""
    def decorate(function):
        @functools.wraps(function)
        def wrapped(*args, **kwargs):
            with span(stage):
                result = function(*args, **kwargs)
                if isinstance(result, dict):
                    annotate(**{k:v for k,v in result.items() if k in COUNTERS})
                return result
        return wrapped
    return decorate


def root_for_request(request_path):
    request_path = Path(request_path).resolve()
    request = json.loads(request_path.read_text())
    association = request.get('case_budget_record')
    roots = list(request_path.parents) + list(Path(request['prompt']).resolve().parents)
    for root in dict.fromkeys(roots):
        run_file = root / 'run.json'
        if run_file.is_file():
            run = json.loads(run_file.read_text())
            if association and association == run.get('case_budget_record'):
                return root
    raise ValueError('no matching run for timed image request')


def start_external(run_path, stage, kind, *, call_id=None):
    if kind not in ('model', 'agent', 'external') or not stage.strip():
        raise ValueError('nonempty stage and model/agent/external kind required')
    root, run, path = ledger_for(run_path)
    sid = call_id or str(uuid.uuid4())
    append_rows(path, [dict(version=1, event='start', span_id=sid, parent_id=None,
        session_id=sid, run_dir=str(root), case_id=run['case_id'], stage=stage,
        kind=kind, at=stamp(), pid=os.getpid(), backend=run.get('backend'))])
    return dict(status='TIMING_STARTED', span_id=sid, ledger=str(path))


def stop_external(run_path, span_id, outcome='success'):
    if outcome not in ('success', 'failure', 'interrupted'):
        raise ValueError('invalid timing outcome')
    _, _, path = ledger_for(run_path)
    if not path.is_file():
        raise ValueError('timing span not found')
    with locked(path, create=False) as stream:
        stream.seek(0)
        rows = [json.loads(line) for line in stream if line.strip()]
        starts = [r for r in rows if r.get('span_id') == span_id and r['event'] == 'start']
        if len(starts) != 1 or starts[0]['kind'] == 'script':
            raise ValueError('external timing span not found')
        if any(r.get('span_id') == span_id and r['event'] == 'end' for r in rows):
            raise ValueError('external timing span already stopped')
        start = starts[0]
        end = stamp()
        elapsed = (datetime.fromisoformat(end) - datetime.fromisoformat(start['at'])).total_seconds()
        if elapsed < 0:
            raise ValueError('wall clock moved backwards; external timing remains open')
        row = dict(start, event='end', at=end, outcome=outcome, wall_seconds=elapsed,
                   cpu_seconds=None, waited_child_cpu_seconds=None, process_peak_rss_bytes=None,
                   duration_basis='observed UTC wall interval; remote CPU and model-only latency unknown')
        stream.seek(0, 2)
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        stream.flush()
    return dict(status='TIMING_STOPPED', span_id=span_id, wall_seconds=elapsed)


def _union(intervals):
    total = 0.
    right = None
    for left, end in sorted(intervals):
        total += max(0., end - max(left, right if right is not None else left))
        right = max(right if right is not None else end, end)
    return total


def report(run_path):
    _, run, path = ledger_for(run_path)
    rows = read_rows(path)
    starts = {r['span_id']: r for r in rows if r['event'] == 'start'}
    ends = {r['span_id']: r for r in rows if r['event'] == 'end'}
    stages, intervals = {}, []
    for sid, end in ends.items():
        start = starts.get(sid)
        if start is None:
            continue
        left = datetime.fromisoformat(start['at']).timestamp()
        right = datetime.fromisoformat(end['at']).timestamp()
        intervals.append((left, right))
        key = (start['kind'], start['stage'])
        aggregate = stages.setdefault(key, dict(kind=key[0], stage=key[1], count=0,
            failures=0, wall_seconds_inclusive=0., cpu_seconds_inclusive=None if key[0] != 'script' else 0.,
            process_peak_rss_bytes=None, waited_child_cpu_seconds_inclusive=0. if key[0] == 'script' else None, counters={}, result_status_counts={}))
        aggregate['count'] += 1
        aggregate['failures'] += end['outcome'] != 'success'
        aggregate['wall_seconds_inclusive'] += end['wall_seconds']
        for name, value in end.get('counters', {}).items():
            if isinstance(value, (int, float)):
                aggregate['counters'][name] = aggregate['counters'].get(name, 0) + value
            elif isinstance(value, str):
                values = aggregate['result_status_counts'].setdefault(name, {})
                values[value] = values.get(value, 0) + 1
        if key[0] == 'script':
            aggregate['cpu_seconds_inclusive'] += end['cpu_seconds']
            aggregate['waited_child_cpu_seconds_inclusive'] += end.get('waited_child_cpu_seconds', 0.)
            aggregate['process_peak_rss_bytes'] = max(aggregate['process_peak_rss_bytes'] or 0, end['process_peak_rss_bytes'])
    first = min((datetime.fromisoformat(s['at']).timestamp() for s in starts.values()), default=None)
    last = max((datetime.fromisoformat(row['at']).timestamp()
                for row in rows if row['event'] in ('start', 'end')), default=first)
    window = max(0., last - first) if first is not None else 0.
    covered = _union(intervals)
    def has_closed_script_ancestor(sid):
        # Only closed script ancestors present in this task's ledger cover its
        # CPU. Other tasks' spans and incomplete ancestors must not suppress it.
        if any(ancestor in ends and starts.get(ancestor, {}).get('kind') == 'script'
               for ancestor in starts[sid].get('ancestor_ids', [])):
            return True
        seen = set()
        parent = starts[sid].get('parent_id')
        while parent and parent not in seen:
            seen.add(parent)
            if parent in ends and starts.get(parent, {}).get('kind') == 'script':
                return True
            parent = starts.get(parent, {}).get('parent_id')
        return False

    budget=json.loads(Path(run['case_budget_record']['path']).read_text())
    calls=[]
    budget_counts={}
    for event in budget['events']:
        field_counts=budget_counts.setdefault(event['field'],{})
        field_counts[event['status']]=field_counts.get(event['status'],0)+1
        if event['field'] not in ('artwork_calls','guide_calls') or event['status']=='RELEASED':
            continue
        sid=event['id']
        start,end=starts.get(sid),ends.get(sid)
        calls.append(dict(call_id=sid,stage=event['field'],status=event['status'],
                          request_sha256=(event.get('request') or {}).get('sha256'),
                          tool_started_at=start['at'] if start else None,
                          tool_ended_at=end['at'] if end else None,
                          tool_wall_seconds=end['wall_seconds'] if end else None,
                          accounting_wall_seconds=event.get('elapsed_seconds')))

    return dict(status='TIMING_REPORT', case_id=run['case_id'], ledger=str(path),
        observed_start_at=datetime.fromtimestamp(first, timezone.utc).isoformat() if first is not None else None,
        observed_end_at=datetime.fromtimestamp(last, timezone.utc).isoformat() if last is not None else None,
        observed_window_seconds=window, measured_wall_union_seconds=covered,
        unattributed_gap_seconds=max(0., window - covered),
        script_cpu_seconds=sum(e['cpu_seconds'] for sid, e in ends.items()
                               if starts.get(sid, {}).get('kind') == 'script' and not has_closed_script_ancestor(sid)),
        stages=[stages[key] for key in sorted(stages)], model_calls=calls, budget_counts=budget_counts,
        incomplete_spans=[s for sid, s in starts.items() if sid not in ends],
        session_count=sum(r['event'] == 'session' for r in rows),
        environments=list({json.dumps(r['environment'], sort_keys=True):r['environment']
                           for r in rows if r['event'] == 'session'}.values()),
        interpretation=dict(stages='Inclusive nested measurements; do not sum parent and child stages.',
            wall='Union of completed intervals, including children of incomplete parents; nested/parallel wall time is not added twice.',
            window='First recorded start through latest recorded start/end, not task creation through report time.',
            gaps='Unmeasured intervals; not inferred model latency or agent reasoning.',
            cpu='Local process CPU of highest completed script spans; incomplete parents make this a lower bound. External/agent/model CPU is null.',
            rss='Process-lifetime high-water mark, not stage-specific peak; never sum RSS.',
            failures='Exceptions or explicitly failed external spans; returned workflow states are separate result_status_counts.',
            incomplete='Open spans are not treated as completed durations or failures.'))


def compare_runs(baseline, current):
    first,second=report(baseline),report(current)
    required={'PIL','numpy','cv2'}
    def runtime(row):
        keys={(env['python'],env['platform'],tuple(sorted((name,version)
              for name,version in env['packages'].items() if name in required)),
              json.dumps(env.get('opencv'),sort_keys=True))
              for env in row['environments'] if required <= env['packages'].keys() and env.get('opencv') is not None}
        if len(keys)!=1:
            raise ValueError('comparison requires one recorded Python/Pillow/NumPy/OpenCV environment per run')
        return keys.pop()
    if runtime(first)!=runtime(second):
        raise ValueError('comparison requires the same Python/Pillow/NumPy/OpenCV environment')
    if ledger_for(baseline)[1].get('backend')!=ledger_for(current)[1].get('backend'):
        raise ValueError('comparison requires the same image backend')
    return dict(status='TIMING_COMPARISON',before=first,after=second)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('start', 'stop', 'report'):
        p = sub.add_parser(action)
        p.add_argument('--run', type=Path, required=True)
        if action == 'start':
            p.add_argument('--stage', required=True)
            p.add_argument('--kind', choices=['agent', 'external'], required=True)
        elif action == 'stop':
            p.add_argument('--span-id', required=True)
            p.add_argument('--outcome', choices=['success', 'failure', 'interrupted'], default='success')
        else:
            p.add_argument('--output', type=Path, help='optional report JSON; default stdout is read-only')
            p.add_argument('--compare-to', type=Path, help='baseline run with a matching recorded runtime')
    args = parser.parse_args(argv)
    if args.action == 'start':
        result = start_external(args.run, args.stage, args.kind)
    elif args.action == 'stop':
        result = stop_external(args.run, args.span_id, args.outcome)
    else:
        result = compare_runs(args.compare_to,args.run) if args.compare_to else report(args.run)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
