"""Bounded joint choice of already sampled windows on shared photographic stock."""
from collections import defaultdict
from itertools import product

from material_candidates import footprints_overlap


def colour_excess(row):
    return max(0., row.get('features', {}).get('photo_colour_risk', 0.) - 1.)


def cost(row):
    """Lexicographic: colour exceptions, severity, secondary stock, then quality."""
    excess = colour_excess(row)
    main = row.get('role', {}).get('preferred_source_crop_ids', ())
    fraction = row.get('features', {}).get('visible_source_fraction')
    # Taper the penalty down to zero at 0.02% of a photo. A small window
    # is still preferable to violating colour or consuming reserved stock.
    tiny = 1.5 * max(0., 1 - fraction / .0002) if fraction is not None else 0.
    return (int(excess > 0), excess, int(bool(main) and row.get('source_crop_id') not in main),
            tiny - row['score'])


def plan_cost(rows):
    return tuple(map(sum, zip(*(cost(row) for row in rows))))


def _scout_plan(keys, domains, rows, blocked):
    """Try the supplied first positions together. They grant no reservation."""
    picked = {}
    for key in keys:
        for i in domains[key]:
            row = rows[i]
            hints = row.get('role', {}).get('candidate_positions')
            if not hints:
                continue
            hint = hints[0]
            if (row['source_crop_id'] == hint['source_crop_id']
                    and row['scale'] == hint['scale']
                    and row['rotation_degrees'] == hint['rotation_degrees']
                    and abs(row['source_from_local_affine'][2]-hint['x']) < 1e-6
                    and abs(row['source_from_local_affine'][5]-hint['y']) < 1e-6
                    and blocked[i].isdisjoint(picked.values())):
                picked[key] = i
                break
        else:
            return None
    return picked


def _conflicts(rows, owner, guard):
    # Sweep bounding boxes before intersecting exact support masks. Crop aliases
    # use the same original inventory, including across candidate source IDs.
    blocked = [set() for _ in rows]
    stock = defaultdict(list)
    for i, row in enumerate(rows):
        stock[row['footprint']['identity']].append(i)
    for indices in stock.values():
        indices.sort(key=lambda i: rows[i]['footprint']['bbox'][0])
        active = []
        for i in indices:
            guard()
            foot = rows[i]['footprint']
            active = [j for j in active if rows[j]['footprint']['bbox'][2] > foot['bbox'][0]]
            for j in active:
                guard()
                if owner[i] != owner[j] and footprints_overlap(foot, rows[j]['footprint']):
                    blocked[i].add(j)
                    blocked[j].add(i)
            active.append(i)
    return blocked


def _components(domains, owner, blocked, guard):
    """Only split pieces when no choice can compete across the split."""
    unseen = set(domains)
    for first in domains:
        if first not in unseen:
            continue
        unseen.remove(first)
        group = [first]
        for key in group:
            guard()
            for i in domains[key]:
                for j in blocked[i]:
                    if owner[j] in unseen:
                        unseen.remove(owner[j])
                        group.append(owner[j])
        yield group


def _assign(domains, blocked, costs, tick, protect_scarce=True):
    # Start with every piece's best achievable colour band. Loosen only the
    # connected group that cannot fit. Bound each attempt so it cannot starve
    # the other sheets. An explicit stack supports large collages.
    floor = {k:min(costs[i][1] for i in options) for k,options in domains.items()}
    def branches(remaining, picked):
        # Domains retain their cost order. Break ties by protecting the
        # piece whose last resort loses the most usable detail or area.
        key = min(remaining, key=lambda k: (
            len(remaining[k]), -costs[remaining[k][-1]][3], str(k)))
        # Losing one of two usable windows matters more than losing one of
        # twelve. Count only alternatives still available in this branch.
        def order(i):
            bad, excess, backup, quality = costs[i]
            if not protect_scarce:
                return bad, excess, backup, quality + .05 * len(blocked[i])
            pressure = sum((len(blocked[i].intersection(options))/len(options))**2
                           for k, options in remaining.items() if k != key)
            return bad, excess, backup, pressure, quality
        for i in sorted(remaining[key], key=order):
            rest = {}
            for k, options in remaining.items():
                if k == key:
                    continue
                viable = [j for j in options if j not in blocked[i]]
                if not viable:
                    break
                rest[k] = viable
            else:
                yield rest, {**picked, key:i}
                continue
            yield None

    previous = None
    for slack in (0., .1, .5, 1., float('inf')):
        allowed = {k:[i for i in options if costs[i][1] <= floor[k]+slack]
                   for k,options in domains.items()}
        if allowed == previous:
            continue
        previous = allowed
        stack = [branches(allowed, {})]
        for _ in range(max(64, len(domains)*8)):
            if not stack:
                break
            if not tick():
                return None
            try:
                child = next(stack[-1])
            except StopIteration:
                stack.pop()
                continue
            if child is None:
                continue
            remaining, picked = child
            if not remaining:
                return picked
            stack.append(branches(remaining, picked))
    return None


def joint_photos(choices, guard, tick, save):
    """Keep a complete solution before improving it by moves of up to three cuts."""
    rows, owner, domains = [], [], {}
    for key, options in choices.items():
        domains[key] = []
        for row in sorted(options, key=cost):
            domains[key].append(len(rows))
            owner.append(key)
            rows.append(row)
    blocked = _conflicts(rows, owner, guard)
    costs = [cost(row) for row in rows]
    chosen = {}
    groups = list(_components(domains, owner, blocked, guard))
    for keys in groups:
        initial = _scout_plan(keys, domains, rows, blocked)
        part = _assign({k:domains[k] for k in keys}, blocked, costs, tick)
        if initial and (not part or plan_cost(rows[i] for i in initial.values()) <
                        plan_cost(rows[i] for i in part.values())):
            part = initial
        if not part:
            return
        chosen.update(part)
    def publish():
        save({k:rows[i] for k,i in chosen.items()})
    publish()
    _improve(chosen, domains, rows, costs, blocked, owner, guard, tick, publish)

    # With the same graph and remaining budget, try prioritising quality
    # over flexibility. Keep only complete improvements per component.
    for keys in groups:
        if len(keys) == 1:
            continue
        local = {k:domains[k] for k in keys}
        other = _assign(local, blocked, costs, tick, False)
        if not other or all(other[k] == chosen[k] for k in keys):
            continue
        _improve(other, local, rows, costs, blocked, owner, guard, tick, lambda: None)
        if plan_cost(rows[other[k]] for k in keys) < plan_cost(rows[chosen[k]] for k in keys):
            chosen.update(other)
            publish()


def _improve(chosen, domains, rows, costs, blocked, owner, guard, tick, publish):
    occupied = set(chosen.values())
    for _ in range(6):
        changed = False
        for key in sorted(domains, key=lambda k: costs[chosen[k]], reverse=True):
            for i in domains[key]:
                guard()
                if costs[i] >= costs[chosen[key]]:
                    break
                neighbours = sorted(blocked[i] & occupied)
                if len(neighbours) > 2:
                    continue
                old = [chosen[key], *neighbours]
                fixed = occupied.difference(old)
                best, move = plan_cost(rows[j] for j in old), None
                # Remove infeasible neighbour positions before taking a product.
                options = [[v for v in domains[owner[j]]
                            if v not in blocked[i] and blocked[v].isdisjoint(fixed)]
                           for j in neighbours]
                for replacements in product(*options):
                    if not tick():
                        if changed:
                            publish()
                        return
                    proposed = (i, *replacements)
                    if len(replacements)==2 and replacements[0] in blocked[replacements[1]]:
                        continue
                    value = plan_cost(rows[j] for j in proposed)
                    if value < best:
                        best, move = value, proposed
                if move:
                    occupied.difference_update(old)
                    occupied.update(move)
                    chosen.update((owner[j], j) for j in move)
                    changed = True
                    break
        if not changed:
            break
        publish()
