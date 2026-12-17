"""Lay out photo cuts on indexed stock before paying for native samples.

The reduced masks here are disposable planning hints. Only original-resolution
footprints from search_candidates can enter the material report.
"""
from collections import defaultdict
from dataclasses import dataclass
import math

import cv2
import numpy as np

import material_candidates as mc
from material_groups import windows
from photo_planning import cost
from programmatic_render import MAX_L_SHIFT, MAX_AB_SHIFT, sampling_support_radius


@dataclass
class Job:
    piece: dict
    cut: np.ndarray
    visible: np.ndarray
    box: list
    reference: object
    role: dict
    config: dict
    grade: dict
    stats: dict
    limit: int = 12
    final_scale: float = 1.
    phase: int = 0
    important: bool = False
    reservation: object = None

    def prepare(self):
        self.cut = np.asarray(self.cut) > 0
        self.visible = np.asarray(self.visible) > 0
        if self.cut.shape != self.visible.shape or not self.cut.any() or not self.visible.any():
            raise ValueError('invalid cut/visible masks')
        if not isinstance(self.reference, mc.SearchReference):
            self.reference = mc.SearchReference(self.reference)
        self.area = int(self.visible.sum())
        self.sampling = self.piece.get('sampling_algorithm', self.config.get('sampling_algorithm','bicubic-v1'))
        self.angles = self.config.get('rotations', [0., -20., 20., 90.])
        self.marked = windows(self.role)
        self.hints = self.role.get('candidate_positions', [])
        _, _, target, samples, grade, _ = mc.local_target(
            self.visible, self.box, self.reference, self.role, self.grade)
        self.goal = np.median(samples, axis=0)
        self.target = target
        self.range = np.ptp(np.percentile(samples[:, 0], [10,90]))
        self.strength = grade.get('grading_strength', 1.)
        self.points = np.argwhere(self.visible)[:, ::-1] + .5
        self.centre = self.points.mean(axis=0)
        # Anchor motifs inside the visible shape, even for crescents.
        self.anchor = self.points[np.argmin(((self.points-self.centre)**2).sum(1))]
        self.outline = cv2.convexHull(np.argwhere(self.cut)[:, ::-1].astype('float32'))[:, 0] + .5
        self.stats.update(proposal_count=0, exact_proposals_checked=0, rough_conflicts=0,
                          native_resolution_rejections=0, shape_fit_rejections=0,
                          locked_conflicts=0, physical_rejections=0, grading_rejections=0,
                          role_rejections=0, important=self.important, layout='indexed-photo-v1')


def _maps(entry):
    """Shared thumbnail plus a stratified lookup of colour and local structure."""
    if '_photo_map' in entry:
        return entry['_photo_map']
    w, h = entry['effective_size']
    ratio = min(1., 640/max(w, h))
    size = max(1, round(w*ratio)), max(1, round(h*ratio))
    rgb = cv2.resize(entry['_rgb'], size, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype('float32')
    light = lab[:, :, 0]
    edges = np.abs(cv2.GaussianBlur(light, (0, 0), .8) - cv2.GaussianBlur(light, (0, 0), 3.))
    detail = cv2.blur(edges, (7, 7))
    # Several different sites per colour, even on repeated waves or plumage.
    step = max(1, max(size)//64)
    y, x = np.mgrid[step//2:size[1]:step, step//2:size[0]:step]
    y, x = y.ravel(), x.ravel()
    if not len(x):
        x = y = np.array([0])
    unit = np.asarray([w, h])/size
    points = np.column_stack([x+.5, y+.5])*unit
    good = np.ones(len(points), bool)
    if entry.get('_valid') is not None:
        good &= entry['_valid'][points[:, 1].astype(int), points[:, 0].astype(int)]
    for a, b, c, d in entry['unavailable_xyxy']:
        good &= ~((points[:, 0]>=a) & (points[:, 0]<c) & (points[:, 1]>=b) & (points[:, 1]<d))
    result = lab, unit, points[good], lab[y, x][good], detail[y, x][good]
    entry['_photo_map'] = result
    return result


def _centres(entry, job, crop, refine=False):
    lab, unit, points, colours, detail = _maps(entry)
    if refine:
        # Offset and densify the spatial index only for problematic pieces.
        step = max(1, max(lab.shape[:2])//(100 if refine=='wider' else 128))
        offset = min(1, min(lab.shape[:2])-1) if refine=='wider' else 0
        y, x = np.mgrid[offset:lab.shape[0]:step, offset:lab.shape[1]:step]
        x,y = x.ravel(),y.ravel()
        points = np.column_stack([x+.5,y+.5])*unit
        colours = lab[y,x]
        detail = np.zeros(len(x))
    diff = colours - job.goal
    diff[:, 0] *= .4
    dist = np.sqrt((diff**2).sum(1)) - np.minimum(12., detail)*.6
    # One match per spatial cell, supplemented with high-quality local peaks.
    cell = np.floor(points/entry['effective_size'] * 12).astype(int)
    order = np.argsort(dist, kind='stable')
    _, first = np.unique((cell[:, 0]+12*cell[:, 1])[order], return_index=True)
    take = np.unique(np.r_[order[np.sort(first)[:64]], order[:12]])
    marked = []
    for window in job.marked:
        if window['source_crop_id'] == crop:
            a, b, c, d = window['box']
            marked.append([(a+c)*.5, (b+d)*.5])
    if refine and refine!="wider":
        take = np.unique(np.r_[order[np.sort(first)[:128]],order[:240:2]])
    centres = points[take]
    if marked:
        centres = np.vstack([np.asarray(marked)*entry['effective_size'], centres])
    return centres, len(marked)


@dataclass
class Site:
    hint: dict
    value: float
    error: float
    hull: np.ndarray
    sheet: str
    scout: bool = False


def _estimate(job, lab, unit, points, shifts, linear, marked, fraction):
    # Measure contrast and colour after minification on the actual visible
    # shape. A few off-palette samples must not masquerade as texture.
    xy = ((points @ linear.T + shifts[:, None, :])/unit).astype(np.int32)
    ink = lab[xy[:, :, 1], xy[:, :, 0]]
    return _rank_ink(job, ink, marked, fraction)


def _rank_ink(job, ink, marked, fraction):
    med = np.median(ink, axis=1)
    delta = job.goal - med
    ratio = np.maximum(abs(delta[:, 0])/MAX_L_SHIFT, np.linalg.norm(delta[:, 1:], axis=1)/MAX_AB_SHIFT)
    strength = np.minimum(job.strength, 1./np.maximum(.001, ratio))
    adjusted = ink + (delta*strength[:,None])[:,None,:]
    spread = np.ptp(np.percentile(ink[:,:,0], [10,90],axis=1),axis=0)
    gain = np.clip(job.range/np.maximum(spread,1.), .8,1.25)
    adjusted[:,:,0] += ((gain-1.)*strength)[:,None]*(ink[:,:,0]-med[:,None,0])
    rgb = cv2.cvtColor(np.clip(adjusted,0,255).astype('uint8'),cv2.COLOR_LAB2RGB)
    clip = ((rgb<5)|(rgb>250)).any(2).mean(1)
    delta[:, 0] *= 100/255
    missed = np.linalg.norm(delta, axis=1)*(job.strength-strength)
    chroma = ((ink[:, :, 1:]-med[:, None, 1:])**2).sum(2)
    missed += 35.*np.maximum(0., (chroma>18**2).mean(1)-.03)*job.strength
    contrast = ink[:, :, 0].std(1)
    context = math.log(min(1., fraction/.004))
    structure = np.minimum(contrast, 23.)/23.
    distance = np.linalg.norm((med-job.target)*[.4, 1., 1.], axis=1)
    score = (.31*context + 1.65*structure - .016*distance
             - .14*missed - .38*np.maximum(0., missed-7))
    score -= 1.8*np.minimum(1., clip*36.) + 18.*clip
    score[:marked] += 1.2 if job.important else .35
    return score, missed + 60.*clip


# One cell covers eight physical pixels. Occupancy is shared across crop aliases.
CELL = 8


def _sites(job, index, *, refine=False, larger_than=0.):
    out = []
    points = job.points[np.linspace(0, len(job.points)-1, min(41,len(job.points)), dtype=int)]
    sources = job.role.get('source_crop_ids', list(index))
    configured = job.role.get('sampling_scales', job.config.get('scales'))
    if not isinstance(job.hints, list) or len(job.hints)>256:
        raise ValueError('candidate positions must be a bounded list')
    if any(not isinstance(h,dict) or h.get('source_crop_id') not in sources for h in job.hints):
        raise ValueError('candidate position violates allowed source, scale or rotation')
    for crop in sources:
        if crop not in index:
            raise ValueError('unknown source crop: '+crop)
        entry = index[crop]
        scales = configured if configured is not None else (
            mc._photo_scales(entry, job.cut.shape, job.area)
            if job.sampling=='area-lanczos-v1' else mc.DEFAULT_SCALES)
        if not scales or any(not math.isfinite(s) or s<=0 for s in scales):
            raise ValueError('sampling_scales must contain finite positive values')
        hints = [h for h in job.hints if h['source_crop_id']==crop]
        for h in hints:
            if (any(not isinstance(h.get(k),(int,float)) or not math.isfinite(h[k])
                    for k in ('scale','rotation_degrees','x','y'))
                    or h['scale'] not in scales or h['rotation_degrees'] not in job.angles):
                raise ValueError('candidate position violates allowed source, scale or rotation')
        centres, marked = _centres(entry, job, crop, refine)
        lab, unit = _maps(entry)[:2]
        size = np.asarray(entry['effective_size'])
        x,y,w,h = entry['source']['source_bbox']
        inventory = np.array(entry['_inventory_size'])
        origin = np.rint(inventory*[x,y])
        factor = np.rint(inventory*[w,h])/size
        for scale in scales:
            if refine is True and scale>max(3.,min(scales)):
                continue
            fraction = mc._photo_fraction(entry, job.area, scale)
            if fraction<=larger_than:
                continue
            for j,angle in enumerate(job.angles):
                rad = math.radians(angle)
                linear = scale*np.array([[math.cos(rad),-math.sin(rad)],[math.sin(rad),math.cos(rad)]])
                matrix = np.c_[linear, [0.,0.]]
                if mc.native_density(entry, matrix, max(1.,job.final_scale))<1.-1e-6:
                    job.stats['native_resolution_rejections'] += 1
                    continue
                hull = job.outline @ linear.T
                radius = sampling_support_radius(matrix, job.sampling) if scale>1. and job.sampling=='area-lanczos-v1' else 2
                lo = radius+1.5-hull.min(0)
                hi = size-radius-1.5-hull.max(0)
                if (hi<lo).any():
                    job.stats['shape_fit_rejections'] += 1
                    continue
                # Spread rotations across sites. Preserve marked positions at every angle.
                subset = np.r_[centres[:marked], centres[marked+j::len(job.angles)]]
                shifts = subset - linear @ job.anchor
                scouts = [v for v in hints if v['rotation_degrees']==angle and v['scale']==scale]
                if scouts:
                    shifts = np.vstack([shifts, [[v['x'], v['y']] for v in scouts]])
                if not len(shifts):
                    continue
                shifts = np.clip(shifts, lo, hi)
                values, errors = _estimate(job, lab, unit, points, shifts, linear, marked, fraction)
                job.stats['proposal_count'] += len(shifts)
                # Keep a cheap small-scale fallback at multiple locations.
                take = list(np.argsort(-values)[:(32 if refine is True else 12 if scale<=2 else 6)])
                if scouts:
                    take.append(len(subset))
                for i in dict.fromkeys(take):
                    dx,dy = shifts[i]
                    hint = dict(source_crop_id=crop, rotation_degrees=angle, scale=scale,
                                x=float(dx), y=float(dy))
                    polygon = np.floor(((hull+shifts[i])*factor+origin)/CELL).astype('int32')
                    value = float(values[i])
                    if job.reservation:
                        point = (job.anchor@linear.T+shifts[i])*factor+origin
                        tier = mc._stock_bucket(entry,point,job.reservation)[0]
                        value += .25*(2-tier)
                    out.append(Site(hint, value, float(errors[i]), polygon,
                                    entry['_inventory_identity'], bool(scouts and i==len(subset))))
    return sorted(out, key=lambda s:-s.value)


class Occupancy:
    """Small count maps let a piece release its own reservation before moving."""
    def __init__(self, index, footprints):
        self.maps = {}
        for entry in index.values():
            w,h = entry['_inventory_size']
            key = entry['_inventory_identity']
            if key not in self.maps:
                self.maps[key] = np.zeros((math.ceil(h/CELL),math.ceil(w/CELL)),np.int32)
        for foot in footprints:
            self.add(foot)

    def add(self, foot, sign=1):
        a,b,c,d = foot['bbox']
        board = self.maps[foot['identity']]
        y,x = np.nonzero(foot['_mask'])
        board[(b+y)//CELL,(a+x)//CELL] += sign

    def patch(self, site):
        a,b,w,h = cv2.boundingRect(site.hull)
        patch = np.zeros((h,w), np.uint8)
        cv2.fillConvexPoly(patch,site.hull-[np.int32(a),np.int32(b)],1)
        return self.maps[site.sheet][b:b+h,a:a+w], patch

    def free(self, site):
        cells, patch = self.patch(site)
        return not np.any(cells[patch>0])

    def reserve(self, site, sign):
        cells, patch = self.patch(site)
        cells += sign*patch.astype('int32')


def _probe(job, sites, index):
    """Sample sparse native colours before committing any high-res filter work."""
    groups = defaultdict(list)
    for site in sites:
        groups[site.hint['source_crop_id']].append(site)
    pts = job.points[np.linspace(0, len(job.points)-1, min(220,len(job.points)), dtype=int)]
    for crop, rows in groups.items():
        entry = index[crop]
        transforms = []
        for site in rows:
            h = site.hint
            a = math.radians(h['rotation_degrees'])
            transforms.append([[math.cos(a)*h['scale'],-math.sin(a)*h['scale'],h['x']],
                               [math.sin(a)*h['scale'], math.cos(a)*h['scale'],h['y']]])
        xy = (np.c_[pts,np.ones(len(pts))] @ np.asarray(transforms).transpose(0,2,1)).astype(int)
        pixels = entry['_rgb'][xy[:,:,1],xy[:,:,0]]
        ink = cv2.cvtColor(pixels, cv2.COLOR_RGB2LAB).astype('float32')
        values, errors = _rank_ink(job, ink, 0, .004)
        for site,value,error in zip(rows,values,errors):
            # Keep the scale, motif and minified structure terms from the
            # thumbnail, but guard against colours hidden by downsampling.
            site.value += .5*float(value) - .15*max(0.,float(error)-5)
            site.error = max(site.error, float(error))
    return sorted(sites,key=lambda s:-s.value)


def _shortlist(job, sites, board, index):
    available = []
    for site in sites:
        if board.free(site):
            available.append(site)
            if len(available)>=48:
                break
        else:
            job.stats['rough_conflicts'] += 1
    if not available:
        return []
    available = _probe(job, available, index)
    board.reserve(available[0], 1)
    return available


def weak(candidate):
    """Trigger another local comparison, not an acceptance decision."""
    features = candidate['features']
    return (features['photo_colour_risk']>1. or features['visible_source_fraction']<.0001
            or features['structure_contrast']<4.
            or candidate['grading_diagnostics']['graded_highpass_mean']<1.5)


def _evaluate(job,index,locks,hint):
    st = job.stats
    diag = {}
    rows = mc.search_candidates(job.piece,job.cut,job.visible,job.box,job.reference,index,
        job.role,final_scale=job.final_scale,limit=1,locked_footprints=locks,
        config=job.config,diagnostics=diag,grading_config=job.grade,positions=[hint])
    for k,n in diag.items():
        if k.endswith('_rejections') or k in ('exact_proposals_checked','locked_conflicts'):
            st[k] = st.get(k, 0) + n
    return rows


def _refine(job, sites, planned, index, board, occupied, locks):
    first = planned[0] if planned else None
    st = job.stats
    if first:
        board.reserve(first, -1)
    # Include supplied starting points for comparison. They never override a lock.
    anchor = next((s for s in sites if s.scout), None)
    queue = [s for s in (first, anchor) if s]
    if anchor and first and first.hint['scale']==anchor.hint['scale']:
        wider = next((s for s in sites if s.hint['scale']>anchor.hint['scale'] and board.free(s)),None)
        if wider:
            queue.append(wider)
    pool, free, seen = [], [], set()
    budget = min(job.config.get('max_exact_proposals',64), 28 if job.important else 22)
    desired = 3 if job.important else 2
    def attempt(site):
        hint = site.hint
        token = tuple(hint.values())
        if token in seen:
            return
        seen.add(token)
        rows = _evaluate(job,index,locks,hint)
        if not rows:
            return
        row = rows[0]
        # Preserve alternatives for exchanges. Evict the worst if a repair
        # reaches the pool cap, never the only currently usable window.
        pool.append(row)
        if not any(mc.footprints_overlap(row['footprint'], f) for f in occupied):
            free.append(row)
        if len(pool) > job.limit:
            protected = min(free,key=cost) if free else None
            drop = max((x for x in pool if x is not protected),key=cost)
            pool[:] = [x for x in pool if x is not drop]
            free[:] = [x for x in free if x is not drop]

    def safe():
        return [r for r in free if r['features']['photo_colour_risk']<=1.]

    for site in queue + planned:
        if st['exact_proposals_checked']>=min(6,budget):
            break
        if site is not first and site is not anchor and not board.free(site):
            continue
        attempt(site)
        if safe() and (len(safe())>=desired or st['exact_proposals_checked']>=5):
            break
    if not safe() and st['exact_proposals_checked']<budget:
        st['local_repair'] = True
        fresh = _sites(job,index,refine=True)
        alternatives = []
        for site in fresh:
            if board.free(site):
                alternatives.append(site)
                if len(alternatives)>=160:
                    break
        # Final fallback tests the true masks if reduced hulls were too strict.
        for site in _probe(job,alternatives,index) + planned + sites:
            if safe() or st['exact_proposals_checked']>=budget:
                break
            attempt(site)
    if safe() and st['exact_proposals_checked']<budget:
        picked = min(safe(),key=cost)
        if weak(picked) or (job.important and not picked.get('motif_coverage')):
            st['wider_check'] = True
            count = 0
            for site in planned:
                if (site.hint['scale']<=picked['scale'] or tuple(site.hint.values()) in seen
                        or not board.free(site)):
                    continue
                attempt(site)
                count += 1
                if count>=3 or st['exact_proposals_checked']>=budget:
                    break
    if free:
        picked = min(free,key=cost)
        board.add(picked['footprint'])
        occupied.append(picked['footprint'])
    st.update(retained_count=len(pool), colour_safe_count=sum(r['features']['photo_colour_risk']<=1. for r in pool),
              retained_source_count=len({r['source_crop_id'] for r in pool}))
    return sorted(pool,key=cost), picked if free else None


def arrange(jobs, index, *, locks=(), neighbours=()):
    """Plan ALL cheap positions, then refine. Always recheck exact stock later."""
    board = Occupancy(index, [*locks,*neighbours])
    occupied = list(neighbours)
    sites = {}
    for key,job in jobs.items():
        job.prepare()
        sites[key] = _sites(job,index)
    def priority(key):
        job = jobs[key]
        scarce = sum(s.error<8 for s in sites[key])<16
        return not scarce, not job.important, -job.area, str(key)
    order = sorted(jobs,key=priority)
    planned = {k:_shortlist(jobs[k],sites[k],board,index) for k in order}
    pools, chosen = {}, {}
    for k in order:
        pools[k], chosen[k] = _refine(jobs[k],sites[k],planned[k],index,board,occupied,locks)
    # A final offset pass tests empty space released when rough placements
    # moved. Keep the complete incumbent available to the conflict solver.
    for k in order:
        job, pick = jobs[k], chosen[k]
        if not pick or not (weak(pick) or job.important):
            continue
        remaining = min(4,job.config.get('max_exact_proposals',64)-job.stats['exact_proposals_checked'],
                        job.limit-len(pools[k]))
        if remaining<=0:
            continue
        board.add(pick['footprint'],-1)
        options = []
        for site in _sites(job,index,refine='wider',larger_than=pick['features']['visible_source_fraction']):
            if board.free(site):
                options.append(site)
                if len(options)>=48:
                    break
        board.add(pick['footprint'])
        job.stats['wider_check'] = True
        known = {q['id'] for q in pools[k]}
        for site in _probe(job,options,index)[:remaining]:
            for row in _evaluate(job,index,locks,site.hint):
                if row['id'] not in known and cost(row)<cost(pick):
                    known.add(row['id'])
                    pools[k].append(row)
        pools[k].sort(key=cost)
        job.stats.update(retained_count=len(pools[k]),
                         colour_safe_count=sum(r['features']['photo_colour_risk']<=1. for r in pools[k]),
                         retained_source_count=len({r['source_crop_id'] for r in pools[k]}))
    return pools
