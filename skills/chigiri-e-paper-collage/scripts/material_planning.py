"""Bounded whole-subject planning. Proposals never grant visual approval."""
from __future__ import annotations
from workflow_timing import timed

from workflow_metrics import measured
import math
import random
import time

import numpy as np
from material_candidates import footprints_overlap, allocate_candidates
from photo_planning import joint_photos, cost, plan_cost


class _SearchExpired(Exception):
    pass


@measured('search_allocation')
@timed('materials.allocation')
def plan_candidates(pool, *, seconds=15., steps=30000, seed=0, locked=None, max_solutions=3, beam_width=32, focus=()):
    """Use one search deadline, then independently validate retained solutions.

    The search budget includes filtering, ordering and the fast allocator. Exact
    final validation is mandatory and reported separately from that budget.
    """
    if not math.isfinite(seconds) or seconds <= 0 or steps < 1 or not 1 <= max_solutions <= 3:
        raise ValueError('positive finite time and step budgets required')
    started = time.monotonic()
    deadline = started + seconds
    rng = random.Random(seed)
    locked = dict(locked or {})
    locks = list(locked.values())
    choices, solutions, cache = {}, {}, {}
    keys, empty, conflict_keys = [], [], []
    tested_keys = set()
    blocked_by_locks = set()
    used = restarts = 0
    minimum = None
    quick = None
    photos = False
    joint = False
    stop_reason = 'solutions_retained'

    def guard():
        if time.monotonic() >= deadline:
            raise _SearchExpired

    def overlap(a, b):
        guard()
        return footprints_overlap(a['footprint'], b['footprint'])

    def remember(selected):
        signature = tuple(sorted((str(k), c['id']) for k, c in selected.items()))
        solutions[signature] = dict(selected=dict(selected), score=sum(c['score'] for c in selected.values()))
        ranked = sorted(solutions.items(), key=lambda row: (
            plan_cost(row[1]['selected'].values()) if photos else -row[1]['score'], row[0]))
        solutions.clear()
        solutions.update(ranked[:1 if focus else max_solutions])

    def conflict(i, a, j, b):
        guard()
        if i > j:
            i, a, j, b = j, b, i, a
        token = (i, a, j, b)
        if token not in cache:
            cache[token] = overlap(choices[keys[i]][a], choices[keys[j]][b])
        return cache[token]

    def focused_options():
        # A stays fixed. Try the best marked crop, then another physical
        # position or backing material. Never move stock outside the focus.
        nonlocal used
        baseline = dict(next(iter(solutions.values()))['selected'])
        # The fast allocator can favour free space over fit. Once all cuts
        # fit, prefer main stock and improve the score within each stock tier
        # without moving neighbours or changing any locked choice.
        # A later substitution may free a better window for an earlier
        # piece. Only accept strict improvements within the same search budget.
        improved = not joint
        while improved:
            improved = False
            for key in keys:
                row = baseline[key]
                preferred = row.get('role', {}).get('preferred_source_crop_ids', [])
                def rank(candidate):
                    if photos:
                        return tuple(-n for n in cost(candidate))
                    return (candidate.get('source_crop_id') in preferred, candidate['score'])
                for other in sorted(choices[key], key=rank, reverse=True):
                    guard()
                    if rank(other) <= rank(row):
                        break
                    if used >= steps:
                        return
                    used += 1
                    if not any(overlap(other, c) for k,c in baseline.items() if k != key):
                        baseline[key] = other
                        improved = True
                        break
            if improved:
                solutions.clear()
                remember(baseline)
        for variant in range(1, max_solutions):
            trial = dict(baseline)
            for key in focus or keys:
                if key in locked:
                    continue
                seen = [s['selected'][key] for s in solutions.values()]
                def priority(row):
                    other = all(row['footprint']['identity'] != c['footprint']['identity'] for c in seen)
                    return (row.get('motif_coverage', 0) if variant == 1 else other, row['score'])
                for row in sorted(choices[key], key=priority, reverse=True):
                    guard()
                    if used >= steps:
                        return
                    if joint and not focus and cost(row)[:2] > cost(baseline[key])[:2]:
                        continue
                    pixels = row.get('evidence', {}).get('graded', {}).get('sha256')
                    if any(row['id'] == c['id'] or (pixels and pixels ==
                           c.get('evidence', {}).get('graded', {}).get('sha256')) for c in seen):
                        continue
                    used += 1
                    if any(overlap(row, c) for k, c in trial.items() if k != key):
                        continue
                    trial[key] = row
                    break
            signature = tuple(sorted((str(k), c['id']) for k, c in trial.items()))
            if signature not in solutions:
                solutions[signature] = dict(selected=trial, score=sum(c['score'] for c in trial.values()))

    try:
        for i, row in enumerate(locks):
            for other in locks[:i]:
                if overlap(row, other):
                    raise ValueError('locked pieces reuse original paper')
        ranks = {}
        for key, rows in pool.items():
            guard()
            if key in locked:
                continue
            accepted, identities, area = [], set(), 0
            for candidate in rows:
                guard()
                if any(overlap(candidate, other) for other in locks):
                    blocked_by_locks.add(key)
                    continue
                accepted.append(candidate)
                photos |= 'photo_colour_risk' in candidate.get('features', {})
                identities.add(candidate['footprint']['identity'])
                area = max(area, int(np.count_nonzero(candidate['footprint']['_mask'])))
            choices[key] = accepted
            ranks[key] = (len(accepted), len(identities), -area, str(key))
        keys = sorted(choices, key=ranks.__getitem__)
        empty = [k for k in keys if not choices[k]]
        target = 1
        for rows in choices.values():
            guard()
            target = min(max_solutions, target * len({c['id'] for c in rows}))
        if focus:
            target = 1
        if photos and not empty and steps >= len(keys):
            # Leave time and nodes for general feasibility if the restricted
            # colour domains cannot produce a whole, non-overlapping plan.
            class _PhotoBudget(Exception):
                pass
            def photo_guard():
                guard()
                if not solutions and time.monotonic()-started > seconds*.4:
                    raise _PhotoBudget
            def tick():
                nonlocal used
                photo_guard()
                if used >= (steps*9//10 if solutions else steps//3):
                    return False
                used += 1
                return True
            def keep(selected):
                nonlocal joint, minimum
                solutions.clear()
                remember({**locked, **selected})
                joint, minimum = True, 0
            try:
                joint_photos(choices, photo_guard, tick, keep)
            except _PhotoBudget:
                pass
            if joint:
                target = 1
        remaining = deadline - time.monotonic()
        if not joint and not empty and remaining > 0:
            quick = allocate_candidates(pool, locked, beam_width,
                seconds=min(seconds * .25, remaining), node_limit=max(1, steps // 2))
            used += quick['steps']
            if quick.get('selected'):
                remember(quick['selected'])
                minimum = 0
        if not keys and not empty:
            remember(locked)
        stale = 0
        while not empty and len(solutions) < target and used < steps:
            guard()
            progress = [(signature, row['score']) for signature, row in solutions.items()]
            current = []
            for key in keys:
                guard()
                current.append(rng.randrange(len(choices[key])) if restarts else
                               max(range(len(choices[key])), key=lambda a: choices[key][a]['score']))
            restarts += 1
            for _ in range(max(60, 15 * len(keys))):
                guard()
                if used >= steps:
                    break
                used += 1
                counts = [0] * len(keys)
                for i in range(len(keys)):
                    for j in range(i):
                        if conflict(i, current[i], j, current[j]):
                            counts[i] += 1
                            counts[j] += 1
                total = sum(counts) // 2
                tested_keys.update(keys)
                if minimum is None or total < minimum:
                    minimum = total
                    conflict_keys = [k for k, count in zip(keys, counts) if count]
                if total == 0:
                    found = dict(locked)
                    found.update({k: choices[k][current[i]] for i, k in enumerate(keys)})
                    remember(found)  # Keep a legal solution before any timed improvement.
                    improved = False
                    for i, key in enumerate(keys):
                        guard()
                        for a in sorted(range(len(choices[key])), key=lambda a: -choices[key][a]['score']):
                            guard()
                            if choices[key][a]['score'] <= choices[key][current[i]]['score']:
                                break
                            if not any(conflict(i, a, j, current[j]) for j in range(len(keys)) if j != i):
                                current[i] = a
                                improved = True
                                break
                    found = dict(locked)
                    found.update({k: choices[k][current[i]] for i, k in enumerate(keys)})
                    remember(found)
                    if not improved:
                        break
                    continue
                i = rng.choice([i for i, n in enumerate(counts) if n])
                costs = [sum(conflict(i, a, j, current[j]) for j in range(len(keys)) if j != i)
                         for a in range(len(choices[keys[i]]))]
                low = min(costs)
                alternatives = [a for a, cost in enumerate(costs) if cost == low]
                current[i] = (rng.randrange(len(costs)) if rng.random() < .18 else
                    rng.choice(alternatives) if rng.random() < .35 else
                    max(alternatives, key=lambda a: choices[keys[i]][a]['score']))
            current_progress = [(signature, row['score']) for signature, row in solutions.items()]
            stale = stale + 1 if progress == current_progress else 0
            if solutions and stale >= 8:
                stop_reason = 'stalled_after_solution'
                break
        if (focus or joint) and solutions:
            focused_options()
        if empty:
            stop_reason = 'empty_candidates'
        elif used >= steps:
            stop_reason = 'step_limit'
    except _SearchExpired:
        stop_reason = 'time_limit'

    search_finished = time.monotonic()
    # This verification is never skipped when the search deadline expires.
    for solution in solutions.values():
        if set(solution['selected']) != set(pool) | set(locked):
            raise AssertionError('planner retained incomplete paper allocation')
        rows = list(solution['selected'].values())
        if any(footprints_overlap(row['footprint'], other['footprint'])
               for i, row in enumerate(rows) for other in rows[:i]):
            raise AssertionError('planner retained overlapping paper')
    finished = time.monotonic()
    best = next(iter(solutions.values()), None)
    if best:
        conflict_keys = []
    unchecked = ([] if best else [k for k in pool
        if k not in locked and k not in empty and k not in tested_keys])
    return dict(status='NEEDS_VISUAL_REVIEW' if best is not None else 'NEEDS_CANDIDATE_EXPANSION',
        selected=best['selected'] if best else {}, score=best['score'] if best else None,
        algorithm='photo-conflict-graph-v1' if joint else 'shared-deadline-whole-stock-v3', steps=used,
        alternatives=list(solutions.values()), solution_count=len(solutions),
        quick_allocation={k: v for k, v in quick.items() if k != 'selected'} if quick else None,
        restarts=restarts, minimum_conflict_pairs=minimum, empty_piece_ids=empty,
        conflicting_piece_ids=conflict_keys, unchecked_piece_ids=unchecked,
        lock_blocked_piece_ids=sorted(k for k in blocked_by_locks if k in empty),
        seed=seed, seconds_budget=seconds,
        step_budget=steps, stop_reason=stop_reason,
        search_seconds=search_finished-started, validation_seconds=finished-search_finished,
        elapsed_seconds=finished-started,
        note='Tentative complete allocation only; inspect actual cuts, then choose exact IDs. '
             'The search deadline excludes mandatory final stock validation; failure does not prove infeasibility.')
