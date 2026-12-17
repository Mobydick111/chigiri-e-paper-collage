"""Subject-relative hand-torn paper and exposed pulp, with v5 replay support.

One renderer is shared by assembly and frozen-layer revision. Geometry samples
never contribute RGB. Width is independent of outer retreat and lower support.
"""
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import sys
from datetime import datetime, timezone
import cv2
import numpy as np
from PIL import Image

PROFILE = Path(__file__).resolve().parents[1]/'assets/presets/paper314-contours.json'
INDEPENDENT_PULP = 'independent-fracture-v1'


def _execution_success(stage, seed, shape, configuration, record):
    """Report completed engine work; never infer execution from a preset label."""
    event = dict(event='paper_edge_execution', status='SUCCESS',
                 stage=stage, completed_at=datetime.now(timezone.utc).isoformat(),
                 seed=int(seed), mask_shape=list(shape), configuration=configuration)
    # Snapshot parameters so later caller mutations cannot rewrite this evidence.
    encoded = json.dumps(event, sort_keys=True)
    if record is not None:
        record.update(json.loads(encoded))
    print(encoded, file=sys.stderr, flush=True)


def topology(a):
    _, h = cv2.findContours(np.uint8(a), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    return cv2.connectedComponents(np.uint8(a))[0]-1, 0 if h is None else int((h[0,:,3]>=0).sum())


class ContourGeometry:
    """One arc-length coordinate system and nearest-boundary map per cut.

    Measured paper, fracture events and reviewed accents use the same paths.
    No subject labels, source RGB or canvas dimensions enter this geometry.
    """
    def __init__(self, cut):
        self.shape = cut.shape
        contours, _ = cv2.findContours(np.uint8(cut), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        self.boundary = np.ones(cut.shape, np.uint8)
        self.paths = []
        for contour in contours:
            xy = contour[:, 0, :]
            steps = np.linalg.norm(np.roll(xy, -1, axis=0) - xy, axis=1)
            arc = np.r_[0, np.cumsum(steps[:-1])]
            self.paths.append((xy, arc, max(1., float(steps.sum()))))
            self.boundary[xy[:, 1], xy[:, 0]] = 0
        _, self.labels = cv2.distanceTransformWithLabels(
            self.boundary, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)

    def extend(self, values):
        """Extend boundary values normally inward, including around holes."""
        lookup = np.zeros((int(self.labels.max()) + 1, *values.shape[2:]), np.float32)
        boundary = self.boundary == 0
        lookup[self.labels[boundary]] = values[boundary]
        return lookup[self.labels]


def boundary_samples(cut, seed, subject_span, profile=None, *, geometry=None):
    """Walk a measured strip along arc length; reflect ends, never stretch to fit."""
    data=json.loads(Path(profile or PROFILE).read_text())
    width=np.asarray(data['relative_width'],np.float32)
    outer=np.asarray(data['outer_residual'],np.float32)
    if len(width)<32 or len(width)!=len(outer) or not np.isfinite([width,outer]).all():
        raise ValueError('invalid measured contour profile')
    geometry = geometry or ContourGeometry(cut)
    values=np.zeros((*cut.shape,2),np.float32)
    rng=np.random.default_rng(seed)
    for xy, arc, _ in geometry.paths:
        # One specimen pixel corresponds to .00048 of the subject long side.
        u=arc/max(subject_span*data['sample_pitch_ratio'],.01)+rng.integers(len(width))
        period=2*(len(width)-1);u=u%period;u=np.minimum(u,period-u)
        values[xy[:,1],xy[:,0],0]=np.interp(u,np.arange(len(width)),width)
        values[xy[:,1],xy[:,0],1]=np.interp(u,np.arange(len(width)),outer)
    extended = geometry.extend(values)
    return extended[...,0], extended[...,1]


def _unit_control(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not np.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f'{name} must be between 0 and 1')
    return float(value)


def context_fields(options,canvas,box,subject_span):
    from coupled_edges import region_fields
    options=dict(options or {});accents=options.pop('contour_accents',[]);strength=options.pop('tear_strength',1.)
    local_exposure=options.pop('exposure_scale',None)
    noise=_unit_control('edge_noise_scale',options.pop('edge_noise_scale',1.))
    if local_exposure is not None:local_exposure=_unit_control('exposure_scale',local_exposure)
    if not isinstance(strength,(int,float)) or not np.isfinite(strength) or not 0<=strength<=2:raise ValueError('tear_strength must be between 0 and 2')
    result=region_fields(options,canvas,box,subject_span/1000)
    normalized=[]
    for a in accents:
        if set(a)!={'at','radius_ratio','extra_ratio'} or len(a['at'])!=2:
            raise ValueError('contour accent requires normalized at, radius_ratio, extra_ratio')
        vals=[*a['at'],a['radius_ratio'],a['extra_ratio']]
        if not np.isfinite(vals).all() or min(vals)<0 or max(a['at'])>1 or a['radius_ratio']<=0:
            raise ValueError('invalid contour accent')
        normalized.append({'at':[a['at'][0]*canvas[0]-box[0],a['at'][1]*canvas[1]-box[1]],
                           'radius':a['radius_ratio']*subject_span,'extra':a['extra_ratio']*subject_span})
    result['contour_accents']=normalized
    result['tear_strength']=strength
    result['edge_noise_scale']=noise
    if local_exposure is not None:result['exposure_scale']=local_exposure
    return result


def contour_accents(cut, accents, *, geometry=None):
    geometry = geometry or ContourGeometry(cut)
    values=np.zeros(cut.shape,np.float32)
    if not geometry.paths:
        return values
    for a in accents:
        candidates=[np.linalg.norm(xy-a['at'],axis=1) for xy,_,_ in geometry.paths]
        ci=int(np.argmin([d.min() for d in candidates]));xy,arc,length=geometry.paths[ci]
        anchor=int(np.argmin(candidates[ci]));delta=np.abs(arc-arc[anchor]);delta=np.minimum(delta,length-delta)
        t=np.clip(1-delta/a['radius'],0,1);t=t*t*(3-2*t)
        values[xy[:,1],xy[:,0]]=np.maximum(values[xy[:,1],xy[:,0]],t*a['extra'])
    return geometry.extend(values)


def torn_contour_fields(cut,seed,span,settings, *, geometry=None):
    """Irregular fracture events in arc length, not uniform waves or a stroke.

    Each event has independent spacing, rise/fall lengths and depth. Broad
    delamination, shorter print tongues, and actual contour bites are distinct.
    """
    rng=np.random.default_rng(seed+9187)
    geometry = geometry or ContourGeometry(cut)
    values=np.zeros((*cut.shape,2),np.float32)
    unit=span/1000
    for xy, arc, length in geometry.paths:
        def fractures(gap,extent,depth):
            out=np.zeros(len(xy),np.float32);position=0.
            while position<length:
                center=(position+rng.uniform(0,gap[0])*unit)%length
                left=rng.uniform(*extent)*unit;right=rng.uniform(*extent)*unit
                delta=(arc-center+length/2)%length-length/2
                t=np.clip(1-np.where(delta<0,-delta/max(left,.01),delta/max(right,.01)),0,1)
                # Unequal piecewise slopes retain a fracture corner, not a sine wave.
                pulse=t**rng.uniform(.6,1.8)*rng.uniform(*depth)*unit
                out=np.maximum(out,pulse)
                position+=rng.uniform(*gap)*unit
            return out
        peel=fractures((10,39),(3,25),(.4,settings['peel_peak_px_at_1000']))
        tongues=fractures((2,8),(.35,3),(.1,1.6))
        # Frequent quiet runs alternate with broad ripped fiber bundles.
        exposure=np.maximum(.04*unit,peel-tongues)
        bites=fractures((2,8),(.35,3),(.3,settings['tooth_depth_px_at_1000']))
        drift=fractures((18,53),(5,24),(0,settings['drift_depth_px_at_1000']))
        retreat=.08*unit+bites+drift
        values[xy[:,1],xy[:,0],0]=exposure;values[xy[:,1],xy[:,0],1]=retreat
    extended = geometry.extend(values)
    return extended[...,0], extended[...,1]


def _validate_config(cfg):
    common = {'algorithm', 'accent_width_ratio', 'max_width_ratio',
              'max_retreat_ratio', 'family_width_multipliers'}
    legacy = {'quiet_width_ratio', 'variation_width_ratio', 'retreat_ratio', 'fracture_ratio'}
    algorithm = cfg.get('algorithm')
    if algorithm not in {'sampled-dual-boundary-v5', 'torn-fiber-v6'}:
        raise ValueError('unsupported paper edge algorithm')
    hand_tear = algorithm == 'torn-fiber-v6'
    allowed = common | legacy | ({'hand_tear', 'exposure_scale', 'pulp_model'} if hand_tear else set())
    # Frozen early v6 presets contain unused v5 keys; accept them for replay.
    # The active preset contains only controls actually used by v6.
    required = {'accent_width_ratio', 'max_width_ratio', 'max_retreat_ratio'}
    required |= {'hand_tear'} if hand_tear else legacy
    if set(cfg) - allowed or required - set(cfg):
        raise ValueError('unknown or missing edge parameters')
    if cfg.get('family_width_multipliers'):
        raise ValueError('use reviewed local contour accents, not family width multipliers')
    ratios = [value for key, value in cfg.items() if key.endswith('_ratio')]
    if not np.isfinite(ratios).all() or min(ratios) < 0:
        raise ValueError('edge ratios must be finite and nonnegative')
    if hand_tear:
        if 'pulp_model' in cfg and cfg['pulp_model'] != INDEPENDENT_PULP:
            raise ValueError('unsupported pulp_model')
        ht = cfg['hand_tear']
        expected = {'peel_peak_px_at_1000', 'tooth_depth_px_at_1000', 'drift_depth_px_at_1000'}
        if not isinstance(ht, dict) or set(ht) != expected:
            raise ValueError('invalid hand_tear configuration')
        if not np.isfinite(list(ht.values())).all() or min(ht.values()) < 0:
            raise ValueError('tear depths must be finite and nonnegative')
        if ht['peel_peak_px_at_1000'] < .4 or ht['tooth_depth_px_at_1000'] < .3:
            raise ValueError('tear peak depths must cover the fracture event minimum')
    scale = cfg.get('exposure_scale', 1.)  # Missing key replays the original width.
    if not isinstance(scale, (int, float)) or not np.isfinite(scale) or not 0 <= scale <= 1:
        raise ValueError('exposure_scale must be between 0 and 1')
    return hand_tear, scale


def _base_fields(cut, seed, span, cfg, context, geometry, hand_tear):
    measured, fracture = boundary_samples(cut, seed, span, geometry=geometry)
    if hand_tear:
        width, retreat = torn_contour_fields(cut, seed, span, cfg['hand_tear'], geometry=geometry)
        strength = context.get('tear_strength', 1.)
        width = width * (.65 + .35 * np.clip(measured, 0, 2))
        # Frozen v6 presets without a model retain their original coupled width.
        # New presets reserve tear_strength for physical contour recession.
        if cfg.get('pulp_model') != INDEPENDENT_PULP:
            width *= strength
        retreat = np.minimum((retreat + np.maximum(fracture, 0) * span * .00007) * strength,
                             span * cfg['max_retreat_ratio'])
    else:
        # Historical v5 formula: it is never evaluated then overwritten by v6.
        width = span * (cfg['quiet_width_ratio'] + cfg['variation_width_ratio'] * np.clip(measured, 0, 2.5))
        retreat = span * np.clip(cfg['retreat_ratio'] + fracture * cfg['fracture_ratio'],
                                0, cfg['max_retreat_ratio'])
    return width, retreat


def calibrated_fields(cut, seed, subject_span, cfg, context=None, *, execution_record=None, report_execution=True):
    """Compile geometry once; keep pulp exposure independent of physical tears.

    Width reduction happens AFTER accents, caps and thin-part protection. The
    independent model fixes the editable corridor at the maximum allowed width,
    so exposure changes cannot alter paper geometry. Legacy models retain their
    original width-based corridor. Explicit fields are already calibrated;
    render_masks must not apply the preset's exposure_scale a second time.
    """
    if execution_record is not None:
        execution_record.clear()
    if not np.isfinite(subject_span) or subject_span <= 0:
        raise ValueError('subject_span must be positive')
    hand_tear, exposure_scale = _validate_config(cfg)
    context = context or {}
    if 'exposure_scale' in context:
        if not hand_tear:raise ValueError('local exposure_scale requires v6')
        exposure_scale = _unit_control('exposure_scale', context['exposure_scale'])
    cut = np.asarray(cut, bool)
    geometry = ContourGeometry(cut)
    width, retreat = _base_fields(cut, seed, subject_span, cfg, context, geometry, hand_tear)
    wide = np.asarray(context.get('wide_regions', np.zeros(cut.shape)), np.float32)
    if cfg.get('pulp_model') == INDEPENDENT_PULP:
        extra = subject_span * cfg['accent_width_ratio'] * wide
        if context.get('contour_accents'):
            extra += contour_accents(cut, context['contour_accents'], geometry=geometry)
        # Accents strengthen existing delamination, never add a continuous base
        # stroke. Quiet runs remain unchanged even for canvas-wide selections.
        # Bound extra BEFORE modulation so oversized accents cannot flatten the
        # rhythm by driving every nonzero sample into the width cap.
        cap = subject_span * cfg['max_width_ratio']
        phase = np.clip((width / max(cap, 1e-6) - .08) / .32, 0, 1)
        rhythm = phase * phase * (3 - 2 * phase)
        width += np.minimum(extra, np.maximum(0, cap - width)) * rhythm
    else:
        # Preserve the operation order for historical pixel-exact replay.
        width += subject_span * cfg['accent_width_ratio'] * wide
        if context.get('contour_accents'):
            width += contour_accents(cut, context['contour_accents'], geometry=geometry)
    width = np.minimum(width, subject_span * cfg['max_width_ratio'])
    d = cv2.distanceTransform(np.uint8(cut), cv2.DIST_L2, 5)
    reach = max(3, int(round(subject_span * .006)) | 1)
    thickness = cv2.dilate(d, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach, reach)))
    retreat *= np.clip((thickness - 1.5) / max(subject_span * .003, 1), 0, 1)
    if hand_tear:
        # A wider normal corridor permits broad pulp without erasing thin parts.
        reach = max(3, int(round(subject_span * cfg['max_width_ratio'] * 3)) | 1)
        thickness = cv2.dilate(d, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach, reach)))
    width = np.minimum(width, np.maximum(.25, thickness * .65))
    protect = np.asarray(context.get('protected_regions', np.zeros(cut.shape))) >= .5
    corridor_width = subject_span * cfg['max_width_ratio'] if cfg.get('pulp_model') == INDEPENDENT_PULP else width
    editable = cut & (d <= corridor_width + retreat + max(2., subject_span * .003)) & ~protect
    result = editable, np.float32(width * exposure_scale), np.float32(retreat)
    if report_execution or execution_record is not None:
        _execution_success('paper_edges.calibrated_fields', seed, cut.shape,
                           dict(algorithm=cfg['algorithm'], effective_edge=cfg,
                                subject_span_px=float(subject_span),
                                effective_exposure_scale=float(exposure_scale),
                                tear_strength=float(context.get('tear_strength', 1.))), execution_record)
    return result


@lru_cache(maxsize=1)
def _simple_point_table():
    """Immutable local topology lookup, shared across pieces and revisions."""
    lookup=np.zeros(256,bool)
    offsets=tuple((y,x) for y in range(3) for x in range(3) if (y,x)!=(1,1))
    for code in range(256):
        fg=np.zeros((3,3),np.uint8)
        for bit,(y,x) in enumerate(offsets):fg[y,x]=(code>>bit)&1
        if cv2.connectedComponents(fg,connectivity=8)[0]-1!=1:continue
        bg=1-fg;bg[1,1]=0
        _,labels=cv2.connectedComponents(bg,connectivity=4)
        adjacent={labels[y,x] for y,x in ((0,1),(1,0),(1,2),(2,1)) if labels[y,x]}
        lookup[code]=len(adjacent)==1
    lookup.flags.writeable=False
    return lookup, offsets


def protect_topology_locally(old_paper, candidate):
    """Apply only topology-preserving pixel toggles; never undo a whole tear.

    8-connected paper / 4-connected background simple-point test. Local bridge
    pixels survive, while unrelated teeth and notches keep their new shape.
    """
    lookup, offsets = _simple_point_table()
    original=np.asarray(old_paper)>127;target=np.asarray(candidate)>127
    current=np.pad(np.uint8(original),1);wanted=np.pad(np.uint8(target),1)
    ys,xs=np.where(current!=wanted)
    depth=cv2.distanceTransform(np.uint8(original),cv2.DIST_L2,5)
    order=np.argsort(depth[ys-1,xs-1]);pending=[(int(ys[j]),int(xs[j])) for j in order]
    while pending:
        next_pending=[];changed=0
        for y,x in pending:
            code=sum(int(current[y+dy-1,x+dx-1])<<bit for bit,(dy,dx) in enumerate(offsets))
            if lookup[code]:current[y,x]=wanted[y,x];changed+=1
            else:next_pending.append((y,x))
        if not changed:break
        pending=next_pending
    accepted=current[1:-1,1:-1]>0;out=np.asarray(candidate).copy()
    keep=accepted!=target;out[keep]=np.asarray(old_paper)[keep]
    if topology(out>127)!=topology(original):
        # Unexpected digital-topology mismatch remains explicit and conservative.
        return np.asarray(old_paper).copy()
    return out


def render_masks(cut, old_paper, old_ink, editable, exposure, retreat, seed, supersample=4, detail_scale=1., hand_tear=False, *, edge_noise_scale=1., expose_core=True, execution_record=None, report_execution=True):
    """Render absolute widths in local pixels. Preserve every unselected pixel."""
    if execution_record is not None:
        execution_record.clear()
    edge_noise_scale = _unit_control('edge_noise_scale', edge_noise_scale)
    if not isinstance(expose_core, bool):raise ValueError('expose_core must be boolean')
    cut=np.asarray(cut,bool);editable=np.asarray(editable,bool)&cut
    for a in (old_paper,old_ink,editable,exposure,retreat):
        if np.asarray(a).shape!=cut.shape:raise ValueError('edge fields must match local asset size')
    for a in (exposure,retreat):
        if not np.isfinite(a).all() or np.min(a)<0:raise ValueError('edge distances must be finite and nonnegative')
    if not np.isfinite(detail_scale) or detail_scale<=0:raise ValueError('detail_scale must be finite and positive')
    if np.any(np.asarray(old_ink)>old_paper):raise ValueError('baseline ink exceeds paper coverage')
    h,w=cut.shape;ss=supersample;size=(w*ss,h*ss)
    up=lambda a:cv2.resize(np.float32(a),size,interpolation=cv2.INTER_LINEAR)
    hi=cv2.resize(np.uint8(cut),size,interpolation=cv2.INTER_NEAREST)
    # Explicit zero padding is essential for masks touching the asset box.
    d=cv2.distanceTransform(np.pad(hi,1),cv2.DIST_L2,5)[1:-1,1:-1]/ss-.5/ss
    rng=np.random.default_rng(seed)
    fine=cv2.GaussianBlur(rng.uniform(-1,1,hi.shape).astype(np.float32),(0,0),max(.4,ss*.16*detail_scale))
    inner=cv2.GaussianBlur(rng.uniform(-1,1,hi.shape).astype(np.float32),(0,0),max(.4,ss*.25*detail_scale))
    # Texture affects only the fracture lip; solid pulp stays opaque.
    if hand_tear:
        # Short filaments follow the normal, so lips don't become rounded noise.
        gy,gx=np.gradient(d);norm=np.maximum(np.hypot(gx,gy),.01);gx/=norm;gy/=norm
        yy,xx=np.indices(d.shape,dtype=np.float32)
        inner=(inner+cv2.remap(inner,xx+gx*ss*detail_scale,yy+gy*ss*detail_scale,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT))/2
    edge=d-up(retreat)+fine*(1.2 if hand_tear else .65)*detail_scale*edge_noise_scale
    paper_hi=np.clip(edge/max(.28*detail_scale,.05)+.5,0,1)*hi
    ink_hi=paper_hi*np.clip((edge-up(exposure)+inner*(2.8 if hand_tear else .65)*detail_scale*edge_noise_scale)/max(.36*detail_scale,.05)+.5,0,1) if expose_core else paper_hi
    def down(a):
        return np.asarray(Image.fromarray(np.uint8(np.clip(a,0,1)*255)).resize((w,h),Image.Resampling.LANCZOS)).copy()
    paper=down(paper_hi);ink=np.minimum(paper,down(ink_hi))
    paper[~editable]=old_paper[~editable];ink[~editable]=old_ink[~editable]
    paper[~cut]=0;ink[~cut]=0
    guarded=topology(paper>127)!=topology(np.asarray(old_paper)>127)
    if guarded:
        # Restore the silhouette only; keep independent printed-edge recession.
        paper=protect_topology_locally(old_paper,paper) if hand_tear else np.asarray(old_paper).copy()
        ink=np.minimum(paper,ink)
        ink[~editable]=old_ink[~editable]
    if not expose_core:
        # Zero pulp means print reaches paper alpha, including AA and guarded
        # pixels. Residual inner noise must not reintroduce a pale halo.
        ink[editable]=paper[editable]
    if report_execution:
        _execution_success('paper_edges.render_masks', seed, cut.shape,
                           dict(algorithm='torn-fiber-v6' if hand_tear else 'sampled-dual-boundary-v5',
                                supersample=int(supersample), detail_scale=float(detail_scale),
                                edge_noise_scale=edge_noise_scale, expose_core=expose_core,
                                hand_tear=bool(hand_tear)), execution_record)
    return paper,ink,guarded


def edge_masks(mask,seed,family,preset,spatial_scale=1.,context=None,record=None):
    if record is not None:
        record.pop('execution', None)
    context=context or {};cut=np.asarray(mask)>0
    span=context.get('subject_span_px',max(cut.shape))
    execution = {'calibration': {}, 'render': {}}
    editable,width,retreat=calibrated_fields(cut,seed,span,preset['edge'],context,execution_record=execution['calibration'])
    base=np.uint8(cut)*255
    exposure_scale=context.get('exposure_scale',preset['edge'].get('exposure_scale',1.))
    paper,ink,guard=render_masks(cut,base,base,editable,width,retreat,seed,preset['supersample'],max(span/1000,.2),hand_tear=bool(preset['edge'].get('hand_tear')),edge_noise_scale=context.get('edge_noise_scale',1.),expose_core=exposure_scale!=0,execution_record=execution['render'])
    if record is not None:
        record.update(execution=execution,algorithm=preset['edge']['algorithm'],subject_span_px=float(span),
            exposure_scale=float(exposure_scale),edge_noise_scale=float(context.get('edge_noise_scale',1.)),
            max_retreat_px=float(retreat[editable].max()) if editable.any() else 0.,
            contour_profile_sha256=hashlib.sha256(PROFILE.read_bytes()).hexdigest(),
            requested_width_quantiles_px=np.quantile(width[editable],[.1,.5,.9]).tolist() if editable.any() else [],
            topology_guard_applied=guard,visual_status='NEEDS_AGENT_REVIEW')
    return Image.fromarray(paper),Image.fromarray(ink)
