"""Structure-coupled paper edges. No source sampling or photo grading here.

Regions are reviewed design hints, never inferred from a material-family name.
The workflow supplies actual lower-layer coverage, in bottom-to-top order.
"""
from __future__ import annotations
import copy
import math
import cv2
import numpy as np
from PIL import Image


def smoothstep(x):
    x = np.clip(x, 0, 1)
    return x*x*(3-2*x)


def region_fields(options, canvas, box, scale):
    """Rasterize normalized full-canvas boxes with soft, inward-tapered ends."""
    options = options or {}
    if not isinstance(options, dict) or set(options)-{'wide_regions', 'protected_regions'}:
        raise ValueError('edge_options accepts only wide_regions and protected_regions')
    a,b,c,d = box
    yy,xx = np.mgrid[b:d,a:c].astype('float32')
    xx += .5; yy += .5
    result = {}
    for name in ('wide_regions', 'protected_regions'):
        field = np.zeros(xx.shape, np.float32)
        regions = options.get(name, [])
        if not isinstance(regions, list):
            raise ValueError(f'edge_options.{name} must be a list of normalized boxes')
        for bbox in regions:
            if not isinstance(bbox, (list,tuple)) or len(bbox) != 4:
                raise ValueError(f'invalid edge_options.{name} bbox')
            x,y,w,h = bbox
            if (any(not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) for v in bbox)
                    or min(x,y)<0 or min(w,h)<=0 or x+w>1.000001 or y+h>1.000001):
                raise ValueError(f'invalid edge_options.{name} normalized bbox')
            left,top,width,height = x*canvas[0],y*canvas[1],w*canvas[0],h*canvas[1]
            if name == 'protected_regions':
                # Protection includes the box and softly releases outside it.
                distance = np.maximum.reduce([left-xx,xx-left-width,top-yy,yy-top-height])
                value = 1-smoothstep(distance/max(2*scale,.1))
            else:
                distance = np.minimum.reduce([xx-left,left+width-xx,yy-top,top+height-yy])
                value = smoothstep(distance/max(.1,min(8*scale,width/3,height/3)))
            field = np.maximum(field,value)
        result[name] = field
    return result


def boundary_rhythm(mask, seed, spacing):
    """Smooth periodic signal in contour arc length, extended along normals."""
    contours,_ = cv2.findContours(np.uint8(mask),cv2.RETR_LIST,cv2.CHAIN_APPROX_NONE)
    boundary = np.ones(mask.shape,np.uint8)
    values = np.zeros(mask.shape,np.float32)
    rng = np.random.default_rng(seed)
    for contour in contours:
        xy = contour[:,0,:]
        if not len(xy):
            continue
        steps = np.linalg.norm(np.roll(xy,-1,axis=0)-xy,axis=1)
        arc = np.r_[0,np.cumsum(steps[:-1])]
        length = max(1,float(steps.sum()))
        n = max(3,math.ceil(length/max(spacing,1)))
        controls = rng.uniform(0,1,n)
        phase = arc/length*n
        idx = np.floor(phase).astype(int)%n
        t = smoothstep(phase-np.floor(phase))
        signal = controls[idx]*(1-t)+controls[(idx+1)%n]*t
        boundary[xy[:,1],xy[:,0]] = 0
        values[xy[:,1],xy[:,0]] = signal
    if not contours:
        return values
    _,labels = cv2.distanceTransformWithLabels(boundary,cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    lookup = np.zeros(int(labels.max())+1,np.float32)
    lookup[labels[boundary==0]] = values[boundary==0]
    return lookup[labels]


def coupled_edge_masks(mask, seed, family, preset, spatial_scale, context=None, record=None):
    from programmatic_render import noise_field, disk
    cfg = preset['edge']; ss = preset['supersample']; scale = spatial_scale
    context = context or {}
    binary = np.uint8(mask>0); h,w = binary.shape
    if not binary.any():
        raise ValueError('empty paper mask')
    if not math.isfinite(scale) or scale<=0:
        raise ValueError('invalid edge spatial scale')
    shape = (w*ss,h*ss)
    def up(a):
        return cv2.resize(np.float32(a),shape,interpolation=cv2.INTER_LINEAR)
    hi = cv2.resize(binary,shape,interpolation=cv2.INTER_NEAREST)
    # Distance to the cell boundary rather than to the next cell center.
    inside = cv2.distanceTransform(hi,cv2.DIST_L2,5)/ss
    outside = cv2.distanceTransform(1-hi,cv2.DIST_L2,5)/ss
    signed = np.where(hi>0,inside-.5/ss,-outside+.5/ss)
    rhythm = smoothstep((boundary_rhythm(binary,seed,cfg['rhythm_spacing_px']*scale)-.18)/.72)
    wide = np.float32(context.get('wide_regions',np.zeros((h,w))))
    protected = np.float32(context.get('protected_regions',np.zeros((h,w))))
    # Keep narrow limbs/tips intact. A nearby thick body cannot enable erosion
    # farther than this small local neighborhood.
    depth = cv2.distanceTransform(binary,cv2.DIST_L2,5)
    local_depth = cv2.dilate(depth,disk(max(1,math.ceil(4*scale))))
    thickness = smoothstep((local_depth/scale-cfg['protect_thin_px'])/2)
    permission = thickness*(1-protected)
    lower = context.get('lower_alpha')
    if lower is not None:
        lower = np.float32(lower)
        if lower.shape != binary.shape:
            raise ValueError('lower paper coverage dimensions differ')
        # Never infer support from the binary plan: real alpha is authoritative.
        supported = cv2.erode(np.uint8(lower>=.995),disk(max(1,math.ceil(scale))))
        permission *= supported
    permitted = up(permission)
    rhythm_hi = up(rhythm)
    rng = np.random.default_rng(seed+170003)
    tooth = noise_field((w,h),cfg['tooth_spacing_px']*scale,rng,ss)
    # The same loss controls the physical contour and the broad pulp exposure.
    loss = (cfg['quiet_retreat_px']+cfg['wide_retreat_px']*up(wide))*rhythm_hi
    loss += cfg['tooth_depth_px']*np.clip((tooth+1)/2,0,1)
    loss *= permitted*scale
    edge = signed-loss
    transition = cfg['transition_px']*scale
    paper = np.clip(edge/transition+.5,0,1)
    multiplier = cfg.get('family_width_multipliers',{}).get(family,1.)
    if not isinstance(multiplier,(int,float)) or not math.isfinite(multiplier) or multiplier<0:
        raise ValueError(f'invalid edge family multiplier: {family}')
    thin = scale*(cfg['quiet_core_px']+cfg['quiet_core_variation_px']*rhythm_hi)
    width = (thin+cfg['core_per_retreat']*loss)*multiplier
    width = np.minimum(width,cfg['max_white_core_px']*scale)
    # Protection suppresses broad pulp too, without removing the quiet seam.
    width *= 1-.85*up(protected)
    ratio = np.clip((edge-width)/transition+.5,0,1)

    # Ink residue belongs to the printed face, not across the entire white core.
    frng = np.random.default_rng(seed+310003)
    clump = np.clip((noise_field((w,h),cfg['print_fibers']['clump_spacing_px']*scale,frng,ss)+1)/2,0,1)
    grain = noise_field((w,h),cfg['print_fibers']['grain_spacing_px']*scale,frng,ss)
    gy,gx = np.gradient(cv2.GaussianBlur(signed,(0,0),max(.1,scale*ss)))
    norm = np.maximum(np.hypot(gx,gy),.001); gx/=norm; gy/=norm
    yy,xx = np.indices(hi.shape,dtype=np.float32)
    strands = grain.copy()
    for offset in (.6,1.2,1.8):
        strands += cv2.remap(grain,xx+gx*offset*scale*ss,yy+gy*offset*scale*ss,
                            cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT)
    strands /= 4
    near_print = np.exp(-np.maximum(width-edge,0)/max(.01,cfg['print_fibers']['depth_px']*scale))
    residual = np.clip(.08+.38*clump+.25*strands,0,.65)*near_print
    ratio += (1-ratio)*residual*np.clip(edge/max(.01,scale),0,1)
    fiber = cfg.get('fiber')
    if fiber:
        # Independent stream: changing opacity cannot change loss/core rhythm.
        arng = np.random.default_rng(seed+900001)
        density = np.clip((noise_field((w,h),fiber['spacing_px']*scale,arng,ss)+1)/2,0,1)
        outer = fiber['minimum_opacity']+(1-fiber['minimum_opacity'])*density
        paper *= outer+(1-outer)*smoothstep(np.maximum(edge,0)/(fiber['depth_px']*scale))
    ink = ratio*paper
    def finish(a):
        return np.asarray(Image.fromarray(np.uint8(np.clip(a,0,1)*255)).resize((w,h),Image.Resampling.LANCZOS)).copy()
    pa,ia = finish(paper),finish(ink)
    pa[binary==0]=0; ia[binary==0]=0
    # No alpha loss on protected contours or unsupported interior. Preserve ink
    # fraction when restoring paper coverage; never silently lose the white core.
    old_pa = pa.astype(np.float32)
    floor = np.uint8(binary*255*(1-permission))
    pa = np.maximum(pa,floor)
    ink_fraction = np.divide(ia,old_pa,out=np.ones_like(old_pa),where=old_pa>0)
    ia = np.minimum(pa,np.uint8(np.clip(ink_fraction*pa,0,255)))
    def topology(a):
        contours,hierarchy=cv2.findContours(np.uint8(a),cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
        holes=0 if hierarchy is None else int(np.count_nonzero(hierarchy[0,:,3]>=0))
        return cv2.connectedComponents(np.uint8(a))[0]-1,holes
    if topology(binary)!=topology(pa>127):
        # Find pixels whose removal disconnects material or joins a hole to
        # background. Protect only their neighborhood, then recompute contour
        # AND pulp. A tiny raster spur must not suppress a whole petal's edge.
        attempt=context.get('_topology_guard',0)
        if attempt>=3:
            raise ValueError('paper topology could not be preserved')
        safe=np.pad(binary,1);blocked=np.zeros_like(binary)
        for y,x in zip(*np.where((binary>0)&(pa<=127))):
            patch=safe[y:y+3,x:x+3].copy()
            background_components=cv2.connectedComponents(1-patch,connectivity=4)[0]-1
            patch[1,1]=0
            foreground_components=cv2.connectedComponents(patch,connectivity=8)[0]-1
            if background_components==1 and foreground_components==1:
                safe[y+1,x+1]=0
            else:
                blocked[y,x]=1
        if attempt==2 or not blocked.any():
            guard=np.ones((h,w),np.float32)
        else:
            guard=cv2.dilate(blocked,disk(max(2,math.ceil(2*scale)))).astype(np.float32)
        guarded=dict(context,protected_regions=np.maximum(protected,guard),_topology_guard=attempt+1)
        result=coupled_edge_masks(mask,seed,family,preset,scale,guarded,record)
        if record is not None:
            record['topology_guard_applied']=True
            record['topology_guard_pixels']=int(np.count_nonzero(guard))
        return result
    if record is not None:
        record.update(algorithm='coupled-tear-v4',edge_seed=seed,spatial_scale=scale,
                      effective_edge=copy.deepcopy(cfg),family=family,family_multiplier=multiplier,
                      multiplier_source='family_override' if family in cfg.get('family_width_multipliers',{}) else 'generic_default',
                      lower_coverage_checked=lower is not None,
                      wide_region_pixels=int(np.count_nonzero(wide)),
                      protected_region_pixels=int(np.count_nonzero(protected)),
                      max_contour_retreat_px=float(loss.max()),max_core_width_px=float(width.max()),
                      alpha_expansion_pixels=int(np.count_nonzero(pa[binary==0])))
        record.setdefault('topology_guard_applied',False)
    return Image.fromarray(pa),Image.fromarray(ia)
