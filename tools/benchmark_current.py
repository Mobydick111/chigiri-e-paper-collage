#!/usr/bin/env python3
"""Current workflow benchmark using synthetic stock and local model stand-ins.

No backend is called and no historical run is modified. These measurements
cover programmatic work only; model and Agent times are explicitly unmeasured.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import hashlib
import json
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import time
import tracemalloc
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'chigiri-e-paper-collage' / 'scripts'
sys.path.insert(0, str(SCRIPTS))


def memory_probe(pieces, width=256, height=256):
    import numpy as np
    from outline_workflow import rendered_feature_report
    labels = np.broadcast_to((np.arange(width)*pieces//width+1)[None, :], (height, width)).copy()
    masks, boxes, features = {}, {}, []
    for i in range(1, pieces+1):
        columns = np.flatnonzero(labels[0] == i)
        boxes[i] = [int(columns[0]), 0, int(columns[-1])+1, height]
        masks[i] = np.full((height, len(columns)), 255, np.uint8)
        features.append(dict(id=str(i), kind='part', ids=[i], bbox=boxes[i]))
    tracemalloc.start()
    started = time.perf_counter()
    report = rendered_feature_report(labels, masks, list(masks), features, paper_boxes=boxes)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return dict(pieces=pieces, canvas=[width, height], status=report['status'],
                seconds=time.perf_counter()-started, incremental_peak_traced_bytes=peak,
                local_mask_bytes=sum(m.nbytes for m in masks.values()), dense_mask_bytes=pieces*width*height,
                scope='Function allocations only; input masks already allocated, not whole-process RSS.')


def sample():
    sys.path.insert(0, str(ROOT/'tests'))
    from current_fixture import reviewed_choice, CurrentRunFixture
    import joint_workflow as j
    from material_selection import plan_materials
    from workflow_metrics import collect
    from unittest.mock import patch

    class Fixture(CurrentRunFixture, unittest.TestCase):
        recording = "full"

    fixture = Fixture()
    stages = {}
    def timed(name, function):
        with collect(name) as row:
            result = function()
        stages[name] = row
        return result
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            fixture.setUp()
            search = j.search
            def initial_search(*args, **kwargs):
                return timed('initial_search', lambda: search(*args, **kwargs))
            # The current workflow reviews masks and registers source windows first.
            with patch.object(j, 'search', initial_search):
                plan, roles = fixture.ready_for_materials()
            root, base = fixture.root, fixture.base
            report = plan.parent/'material-precheck/material-search.json'
            planned = timed('cached_plan', lambda: plan_materials(root, report, base/'cached-plan'))
            reused = timed('cached_search', lambda: j.search(root, plan, base/'cached-search', roles))
            proposal = j.read(report)
            ids = j.read(proposal['allocation_precheck']['path'])['candidate_ids']

            def select(name, choices):
                decision = fixture.put(name+'.json', dict(report_sha256=j.sha256(report),
                    reviewer='synthetic benchmark fixture', native_size_inspected=True, decision='SELECT',
                    pieces={key:dict(candidate_id=cid, evidence='Synthetic benchmark fixture selection.')
                            for key, cid in choices.items()}))
                return timed(name, lambda: reviewed_choice(root, report, decision, base/name))

            selected = select('selection', ids)
            path = selected['piece_plan']
            preflight = timed('preflight', lambda: j.preflight_coverage(root, path, base/'preflight'))
            first = timed('assembly', lambda: j.assemble(root, path))
            repeat = timed('repeat_assembly', lambda: j.assemble(root, path))

            # Keep the approved reference, geometry, sheet and second cut fixed.
            pool = {k:j.read(row['path'])['candidates'] for k,row in proposal['proposals'].items()}
            fixed = next(c for c in pool['2'] if c['id'] == ids['2'])
            def disjoint(candidate):
                a,b,c,d = candidate['native_sample_bbox']
                e,f,g,h = fixed['native_sample_bbox']
                return c<=e or g<=a or d<=f or h<=b
            other = next(c for c in pool['1'] if c['id'] != ids['1'] and disjoint(c))
            revised = select('single_piece_selection', {**ids,'1':other['id']})
            local = timed('single_piece_revision', lambda: j.assemble(root, revised['piece_plan']))
            frame = timed('reframe', lambda: j.reframe(root, scale=.75, offset=(-11.25,16.75)))
        cache = {name:row['render_cache'] for name,row in (
            ('selection', selected), ('preflight', preflight), ('assembly', first),
            ('repeat_assembly', repeat), ('single_piece_selection', revised), ('single_piece_revision', local))}
        outputs = [j.sha256(r['final']) for r in (first,repeat,local,frame)]
        if not (planned['reused_precheck'] and reused['searched_piece_count'] == 0 and
                cache['preflight']['edge_hits'] == cache['assembly']['edge_hits'] == 2 and
                cache['repeat_assembly']['piece_hits'] == 2 and
                cache['single_piece_revision']['piece_hits'] == cache['single_piece_revision']['piece_misses'] == 1 and
                cache['single_piece_revision']['edge_hits'] == cache['single_piece_revision']['shadow_hits'] == 2 and
                outputs[0] == outputs[1] != outputs[2] != outputs[3]):
            raise AssertionError('current benchmark did not exercise its declared scenarios')
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return dict(status='PASS', stages=stages, cache_hits=reused['cache_hits'], render_cache=cache,
            peak_rss_bytes=rss if sys.platform == 'darwin' else rss*1024,
            external_seconds=dict(model_wait=None, agent_review=None))
    finally:
        fixture.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--large-memory', action='store_true')
    args = parser.parse_args()
    if args.worker:
        args.output.write_text(json.dumps(sample(), indent=2)+'\n')
        return
    if args.repeats < 3:
        parser.error('use at least three repetitions')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    scenarios = {}
    for kind in ('cold_subprocess', 'warm_process'):
        rows = []
        for i in range(args.repeats):
            started = time.perf_counter()
            if kind == 'cold_subprocess':
                path = out/f'cold-{i+1}.json'
                result = subprocess.run([sys.executable, __file__, '--worker', '--output', str(path)],
                                        capture_output=True, text=True)
                if result.returncode:
                    raise RuntimeError(result.stderr)
                row = json.loads(path.read_text())
            else:
                row = sample()
            row['sample_total_seconds'] = time.perf_counter()-started
            rows.append(row)
        scenarios[kind] = dict(samples=rows,
            median_sample_total_seconds=statistics.median(r['sample_total_seconds'] for r in rows),
            median_stage_seconds={name: statistics.median(r['stages'][name]['total_seconds'] for r in rows)
                                  for name in rows[0]['stages']})
    source_files = sorted(SCRIPTS.glob('*.py')) + [Path(__file__).resolve(), ROOT / 'tests/current_fixture.py']
    source_digest = hashlib.sha256()
    for path in source_files:
        source_digest.update(str(path.relative_to(ROOT)).encode()+b'\0'+path.read_bytes())
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    report = dict(source_revision=revision, source_files_sha256=source_digest.hexdigest(), kind='CURRENT_SYNTHETIC_PROGRAMMATIC_BENCHMARK', rules_version=16,
        workflow='joint-outline-programmatic', python=sys.version, platform=platform.platform(),
        repeats=args.repeats, scenarios=scenarios,
        memory=[memory_probe(n) for n in (16, 64)],
        limitations=['Synthetic two-piece run, not a representative complex artwork.',
            'Model and Agent work are not measured. Sample total includes synthetic fixture setup.',
            'Warm RSS is a process lifetime high-water mark; it is not incremental memory.',
            'Cold subprocess does not flush operating-system file caches.'])
    if args.large_memory:
        report['memory'].append(memory_probe(100, 1536, 1024))
    (out/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    lines = ['# Current programmatic benchmark', '',
        'Local fixtures exclude image backend calls and Agent review time.', '',
        '| Stage | Cold median (s) | Warm median (s) |', '|---|---:|---:|']
    for name, seconds in scenarios['cold_subprocess']['median_stage_seconds'].items():
        lines.append(f"| {name} | {seconds:.4f} | {scenarios['warm_process']['median_stage_seconds'][name]:.4f} |")
    lines += ['', 'Each sample checks two repeated cuts, one replacement and two reused shadows.',
              'Memory measures incremental allocations inside the feature checker and excludes input masks.', '',
              '| Pieces / canvas | Peak MiB |', '|---|---:|']
    lines += [f"| {r['pieces']} / {r['canvas'][0]}×{r['canvas'][1]} | {r['incremental_peak_traced_bytes']/1024**2:.2f} |"
              for r in report['memory']]
    lines += ['', *report['limitations']]
    (out/'report.md').write_text('\n'.join(lines)+'\n')
    print(out/'report.md')


if __name__ == '__main__':
    main()
