"""Bounded full-cut placement proposals; every placement uses normal validation.

One occupancy raster per physical sheet accounts for aliases and overlapping
crops. This is a repair heuristic, never a proof of stock infeasibility or an
automatic visual selection.
"""
from __future__ import annotations

import math
import time

import cv2
import numpy as np

from material_candidates import (_local_source_footprint, footprints_overlap,
                                 native_density, sampling_support_radius)
from workflow_metrics import measured


@measured('search_allocation')
def expand_stock(jobs, source_index, evaluate, *, locked=None, existing=None,
                 preserve_existing=(), seconds=30., trials_per_piece=12):
    """Find free full-cut positions and pass them through ``evaluate(key, hint)``.

    Jobs specify cut, allowed source IDs/scales/rotations and sampling algorithm.
    Hints use effective-source pixels: source_crop_id, scale, rotation_degrees,
    x and y. The callback returns ordinary validated candidate rows, or [].
    Partial progress is retained as proposals; only a complete exact allocation
    is returned as selected. Locks are immutable original-coordinate footprints.
    Mechanically unchanged pools in preserve_existing are tried before new
    positions; only necessary conflict neighbours need expansion.
    """
    if not math.isfinite(seconds) or not 0 < seconds <= 120:
        raise ValueError('stock packing seconds must be finite and in (0, 120]')
    if not isinstance(trials_per_piece, int) or not 1 <= trials_per_piece <= 64:
        raise ValueError('stock packing trials_per_piece must be in [1, 64]')
    start = time.monotonic()
    deadline = start + seconds
    occupied, selected, added = {}, dict(locked or {}), {}
    attempted = 0
    stop = 'complete'
    rejected = []
    local_repairs = []
    for job in jobs.values():
        if (not np.asarray(job['cut']).any() or not job['source_crop_ids'] or
                any(key not in source_index for key in job['source_crop_ids']) or not job['scales'] or
                any(not math.isfinite(scale) or scale <= 0 for scale in job['scales']) or
                not job['rotations'] or any(not math.isfinite(angle) for angle in job['rotations'])):
            raise ValueError('stock packing requires a nonempty cut and allowed sources/scales/rotations')

    class Expired(Exception):
        pass

    def guard():
        if time.monotonic() >= deadline:
            raise Expired

    def commit(candidate):
        foot = candidate['footprint']
        identity = foot['identity']
        entry = source_index[candidate['source_crop_id']]
        if identity not in occupied:
            w, h = entry['_inventory_size']
            occupied[identity] = np.zeros((h, w), np.uint8)
        a, b, c, d = foot['bbox']
        occupied[identity][b:d, a:c] |= np.uint8(foot['_mask'])

    def free(candidate):
        return not any(footprints_overlap(candidate['footprint'], other['footprint'])
                       for other in selected.values())

    def effective_occupancy(entry):
        sw, sh = entry['_image'].size
        result = np.zeros((sh, sw), np.uint8)
        sheet = occupied.get(entry['_inventory_identity'])
        if sheet is not None:
            ow, oh = entry['_inventory_size']
            x, y, w, h = entry['source']['source_bbox']
            a, b, cw, ch = round(x*ow), round(y*oh), max(1, round(w*ow)), max(1, round(h*oh))
            # Area projection is a conservative search hint. Exact footprint
            # validation below remains authoritative after resize/rounding.
            result |= np.uint8(cv2.resize(sheet[b:b+ch, a:a+cw].astype(np.float32),
                                         (sw, sh), interpolation=cv2.INTER_AREA) > 0)
        if entry.get('_valid') is not None:
            result |= np.uint8(~entry['_valid'])
        for a, b, c, d in entry['unavailable_xyxy']:
            result[b:d, a:c] = 1
        return result.astype(np.float32)

    def positions(job):
        cut = np.uint8(job['cut'])
        ys, xs = np.where(cut)
        points = np.c_[xs+.5, ys+.5]
        options = []
        for source in job['source_crop_ids']:
            guard()
            entry = source_index[source]
            stock = effective_occupancy(entry)
            sh, sw = stock.shape
            for scale in sorted(set(job['scales'])):
                for angle in job['rotations']:
                    guard()
                    rad = math.radians(angle)
                    linear = scale*np.array([[math.cos(rad), -math.sin(rad)],
                                             [math.sin(rad), math.cos(rad)]])
                    matrix = np.c_[linear, np.zeros(2)]
                    if native_density(entry, matrix, 1.) < 1.-1e-6:
                        continue
                    support = sampling_support_radius(matrix, job['sampling_algorithm'])
                    matrix[:, 2] = support+3-(points@linear.T-.5).min(0)
                    footprint, origin = _local_source_footprint(cut, matrix, (sw, sh), job['sampling_algorithm'])
                    # Extra stock guard absorbs translation rounding differences.
                    guard_mask = cv2.dilate(np.pad(np.uint8(footprint), 2), np.ones((5, 5), np.uint8))
                    h, w = guard_mask.shape
                    if h > sh or w > sw:
                        continue
                    # Search top-to-bottom strips, avoiding a full-frame
                    # correlation when the first free strip already suffices.
                    for top in range(0, sh-h+1, 64):
                        guard()
                        rows = min(64, sh-h+1-top)
                        scores = cv2.matchTemplate(stock[top:top+h+rows-1],
                                                  guard_mask.astype(np.float32), cv2.TM_CCORR)
                        yy, xx = np.where(scores < .25)
                        if len(xx):
                            for at in np.linspace(0,len(xx)-1,min(len(xx),trials_per_piece),dtype=int):
                                x, y = int(xx[at]), top+int(yy[at])
                                translation = matrix[:, 2]+[x+2-origin[0], y+2-origin[1]]
                                hint = dict(source_crop_id=source, scale=scale,
                                            rotation_degrees=angle, x=float(translation[0]),
                                            y=float(translation[1]))
                                options.append(((y+h, x+w, scale, source, angle, x, y), hint))
                            break
        return [hint for _, hint in sorted(options, key=lambda row: row[0])]

    def candidates(key):
        return (existing or {}).get(key, [])

    def retained(key):
        return next((row for row in candidates(key) if free(row)), None)

    def search_positions(key):
        nonlocal attempted
        if jobs[key].get('directed'):
            return None
        for hint in positions(jobs[key])[:trials_per_piece]:
            guard()
            attempted += 1
            row = next((row for row in evaluate(key, hint) if free(row)), None)
            if row is not None:
                return row
        return None

    def rebuild_occupancy():
        occupied.clear()
        for row in selected.values():
            commit(row)

    def move_conflicting_neighbors(key):
        proposals = []
        for candidate in candidates(key):
            guard()
            conflicts = tuple(other for other, row in selected.items()
                              if footprints_overlap(candidate['footprint'], row['footprint']))
            if 0 < len(conflicts) <= 3 and not any(other in (locked or {}) for other in conflicts):
                proposals.append((conflicts, candidate))
        for conflicts, candidate in sorted(proposals, key=lambda pair: len(pair[0]))[:trials_per_piece]:
            guard()
            previous = dict(selected)
            for other in conflicts:
                del selected[other]
            selected[key] = candidate
            rebuild_occupancy()
            moved = {}
            try:
                for other in conflicts:
                    replacement = retained(other) or search_positions(other)
                    if replacement is None:
                        break
                    selected[other] = moved[other] = replacement
                    commit(replacement)
                else:
                    for other, replacement in moved.items():
                        if any(replacement is row for row in candidates(other)):
                            added.pop(other, None)
                        else:
                            added[other] = replacement
                    local_repairs.append(dict(piece_id=key, released_piece_ids=list(conflicts)))
                    return
            finally:
                if len(moved) != len(conflicts):
                    selected.clear()
                    selected.update(previous)
                    rebuild_occupancy()

    # Bad locks are an error, never silently moved or replaced.
    locks = list(selected.values())
    if any(footprints_overlap(row['footprint'], other['footprint'])
           for i, row in enumerate(locks) for other in locks[:i]):
        raise ValueError('locked pieces reuse original paper')
    try:
        for candidate in locks:
            guard()
            commit(candidate)
        ordered = sorted(jobs, key=lambda key: (not jobs[key].get('directed'), -np.count_nonzero(jobs[key]['cut']), str(key)))
        for key in ordered:
            if key in selected:
                continue
            guard()
            candidate = retained(key) if key in preserve_existing else None
            if candidate is None:
                candidate = search_positions(key)
                if candidate is not None:
                    added[key] = candidate
                else:
                    candidate = retained(key)
            if candidate is None:
                rejected.append(key)
            else:
                selected[key] = candidate
                commit(candidate)
        for key in rejected:
            move_conflicting_neighbors(key)
        if any(key not in selected for key in rejected):
            stop = 'no_qualified_position'
    except Expired:
        stop = 'time_limit'
    searched = time.monotonic()
    complete = set(selected) == set(jobs) | set(locked or {})
    # Mandatory final validation is separate from the proposal-search budget.
    if complete:
        rows = list(selected.values())
        if any(footprints_overlap(row['footprint'], other['footprint'])
               for i, row in enumerate(rows) for other in rows[:i]):
            raise AssertionError('stock packing retained overlapping paper')
    return dict(selected=selected if complete else {}, added=added,
                report=dict(method='full-cut-stock-repair-v1', status='COMPLETE_PROPOSAL' if complete else 'PARTIAL_PROPOSALS',
                    stop_reason=stop, seconds_budget=seconds, trials_per_piece=trials_per_piece,
                    evaluated_positions=attempted, placed_piece_ids=list(selected),
                    unresolved_piece_ids=[k for k in jobs if k not in selected], local_repairs=local_repairs,
                    search_seconds=searched-start, validation_seconds=time.monotonic()-searched,
                    note='Normal material checks applied; inspect cuts before exact-ID selection. '
                         'Incomplete packing does not prove stock infeasibility.'))
