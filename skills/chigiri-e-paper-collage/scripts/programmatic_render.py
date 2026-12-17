"""Source-pixel rendering primitives, extracted from the accepted Spain study.

All spatial arguments are in the rendering workspace. Reflow applies a single
transform to pristine exported layers, so it never accumulates resampling.
"""
from __future__ import annotations
import json
import math
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

PRESET_PATH = Path(__file__).resolve().parents[1] / 'assets/presets/accepted-paper-v6.json'
LEGACY_PRESET_PATH = PRESET_PATH.with_name('accepted-paper-v3.json')
HISTORICAL_PRESET_PATH = Path(__file__).resolve().parents[1] / 'assets/presets/accepted-paper-v1.json'


def load_preset(path=None):
    return json.loads(Path(path or PRESET_PATH).read_text())


def disk(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius*2+1, radius*2+1))


def noise_field(size, spacing, rng, supersample=3):
    # Pillow float BICUBIC and this grid size are part of the accepted effect.
    width, height = size
    grid = rng.uniform(-1, 1, (max(2, math.ceil(height/spacing)),
                              max(2, math.ceil(width/spacing)))).astype('float32')
    return np.asarray(Image.fromarray(grid).resize((width*supersample, height*supersample),
                                                  Image.Resampling.BICUBIC))


def edge_masks(mask, seed, family, preset, spatial_scale=1., *, context=None, record=None):
    if preset['edge'].get('algorithm') in {'sampled-dual-boundary-v5','torn-fiber-v6'}:
        from paper_edges import edge_masks as sampled_edges
        return sampled_edges(mask, seed, family, preset, spatial_scale, context, record)
    if preset['edge'].get('algorithm') == 'coupled-tear-v4':
        from coupled_edges import coupled_edge_masks
        return coupled_edge_masks(mask, seed, family, preset, spatial_scale, context, record)
    h, w = mask.shape
    cfg = preset['edge']; ss = preset['supersample']
    rng = np.random.default_rng(seed)
    hi = cv2.resize(np.uint8(mask), (w*ss, h*ss), interpolation=cv2.INTER_NEAREST)
    inside = cv2.distanceTransform(np.uint8(hi > 0), cv2.DIST_L2, 5)/ss
    outside = cv2.distanceTransform(np.uint8(hi == 0), cv2.DIST_L2, 5)/ss
    signed = inside-outside
    fields = [noise_field((w,h), spacing*spatial_scale, rng, ss)
              for spacing in cfg['noise_spacing_px']]
    fine, micro, medium = fields
    gains = cfg['noise_gain']
    edge = signed+spatial_scale*(gains[0]*fine+gains[1]*micro+gains[2]*medium)
    # A correlated outer tug makes the paper edge itself wander at a larger
    # scale. It is deliberately much smaller than the white-core range, so it
    # reads as a torn contour rather than a second halo.
    tear_spacing=cfg.get('tear_spacing_px')
    if tear_spacing:
        tear=noise_field((w,h),tear_spacing*spatial_scale,rng,ss)
        edge += spatial_scale*cfg.get('tear_amplitude_px',0.0)*tear
    transition = spatial_scale*(cfg['transition_base']+cfg['transition_medium_gain']*np.clip((medium+1)/2,0,1))
    paper = np.clip(edge/transition+.5,0,1)
    exposure = np.clip((noise_field((w,h),cfg['exposure_spacing_px']*spatial_scale,rng,ss)-cfg['exposure_threshold'])*cfg['exposure_gain'],0,1)
    if 'width_macro_spacing_px' not in cfg:
        # Keep the v1 regression byte-stable. Historical runs explicitly load
        # this preset and must not consume any additional random fields.
        width = exposure*(cfg['width_base_px']+cfg['width_variation_px']*np.clip((noise_field((w,h),cfg['width_spacing_px']*spatial_scale,rng,ss)+1)/2,0,1))*spatial_scale
    else:
        # Use a slow field for the tear's broad width rhythm and a faster field
        # for local breakup. This produces long quiet runs, occasional expanded
        # cores, and tapered transitions instead of a uniformly thin outline.
        macro= np.clip((noise_field((w,h),cfg['width_macro_spacing_px']*spatial_scale,rng,ss)+1)/2,0,1)
        micro= np.clip((noise_field((w,h),cfg['width_spacing_px']*spatial_scale,rng,ss)+1)/2,0,1)
        macro_gain=cfg.get('width_macro_gain',0.5)
        micro_gain=cfg.get('width_micro_gain',1.0-macro_gain)
        width_factor=np.clip(macro_gain*macro+micro_gain*micro,0,1)
        width = exposure*(cfg['width_base_px']+cfg['width_variation_px']*width_factor)*spatial_scale
    width = np.minimum(width,cfg['max_white_core_px']*spatial_scale)
    width *= cfg['family_width_multipliers'].get(family,1.)
    ink = np.minimum(paper,np.clip((edge-width)/transition+.5,0,1))
    fiber=cfg.get('fiber')
    if fiber:
        # Separate RNG: changing translucency must not change tear geometry or width.
        frng=np.random.default_rng(seed+900001)
        density=np.clip((noise_field((w,h),fiber['spacing_px']*spatial_scale,frng,ss)+1)/2,0,1)
        depth=fiber['depth_px']*spatial_scale
        inward=np.clip(np.maximum(edge,0)/depth,0,1)
        inward=inward*inward*(3-2*inward)
        outer=fiber['minimum_opacity']+(1-fiber['minimum_opacity'])*density
        opacity=outer+(1-outer)*inward
        paper*=opacity
        ink=np.minimum(paper,ink*opacity)
    def finish(a):
        return Image.fromarray(np.uint8(a*255)).resize((w,h),Image.Resampling.LANCZOS)
    paper_image,ink_image=finish(paper),finish(ink)
    if fiber:
        ink_image=Image.fromarray(np.minimum(np.asarray(ink_image),np.asarray(paper_image)))
    return paper_image,ink_image


def paper_core(size, seed, support, preset):
    cfg=preset['paper_core']; rng=np.random.default_rng(seed)
    width,height=size
    sample_w=min(support.width,max(width,round(width*cfg['texture_scale'])))
    sample_h=min(support.height,max(height,round(height*cfg['texture_scale'])))
    x=int(rng.integers(0,support.width-sample_w+1)); y=int(rng.integers(0,support.height-sample_h+1))
    box=(x,y,x+sample_w,y+sample_h)
    sample=np.asarray(support.crop(box).resize(size,Image.Resampling.LANCZOS),dtype='float32')
    centered=sample-np.median(sample,axis=(0,1))
    luminance=centered@np.float32(cfg['luminance_weights'])
    variation=luminance[:,:,None]*cfg['luminance_gain']+(centered-luminance[:,:,None])*cfg['chroma_gain']
    palette=cfg.get('sheet_palette_rgb')
    base_rgb=palette[int(rng.integers(len(palette)))] if palette else cfg['base_rgb']
    base=np.float32(base_rgb)+float(rng.uniform(*cfg['sheet_offset_range']))
    if 'texture_limit_rgb' in cfg:
        variation=np.clip(variation,-cfg['texture_limit_rgb'],cfg['texture_limit_rgb'])
    return Image.fromarray(np.uint8(np.clip(base+variation,0,255))),dict(
        source='SUPPORT',sample_xyxy=box,neutral_pulp_base_rgb=base.tolist(),seed=seed,
        luminance_variation_gain=cfg['luminance_gain'],chroma_variation_gain=cfg['chroma_gain'])


def contact_shadow(alpha,preset,spatial_scale=1.):
    cfg=preset['shadow']; padding=max(1,math.ceil(cfg['padding_px']*spatial_scale))
    a=np.pad(np.asarray(alpha,dtype='float32')/255,padding)
    cast=cv2.GaussianBlur(a,(0,0),cfg['cast_sigma_px']*spatial_scale)
    dx,dy=[v*spatial_scale for v in cfg['offset_px']]
    cast=cv2.warpAffine(cast,np.float32([[1,0,dx],[0,1,dy]]),(a.shape[1],a.shape[0]),
                       flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    contact=cv2.GaussianBlur(a,(0,0),cfg['contact_sigma_px']*spatial_scale)
    opacity=np.clip((cast*cfg['cast_strength']+contact*cfg['contact_strength'])*(1-a),0,1)
    shadow=Image.new('RGBA',(a.shape[1],a.shape[0]),tuple(cfg['color_rgb'])+(0,))
    shadow.putalpha(Image.fromarray(np.uint8(opacity*255)))
    return shadow,dict(cfg,relative_offset_xy=[-padding,-padding],spatial_scale=spatial_scale)


# Agent grades use OpenCV's 8-bit Lab. L* alone is scaled from 0..100.
MAX_L_SHIFT = 16. * 255 / 100
MAX_AB_SHIFT = 20.


def grade_shift_ratio(delta):
    return max(abs(float(delta[0])) / MAX_L_SHIFT, math.hypot(*delta[1:]) / MAX_AB_SHIFT)


def bounded_strength(requested, delta):
    """One strength for all channels, shared by scouting and actual fitting."""
    return min(requested, 1. / max(1., grade_shift_ratio(delta)))


def _graded_lab(lab, profile):
    predicted=lab.copy()
    predicted[...,0]=np.interp(lab[...,0],np.arange(256),profile['luminance_lut'])
    centered=lab[...,1:]-np.float32(profile['source_chroma_mean'])
    predicted[...,1:]=centered*np.float32(profile['chroma_scale'])+np.float32(profile['target_chroma_mean'])
    return predicted


def _lab_to_rgb(lab):
    return cv2.cvtColor(np.uint8(np.clip(lab,0,255)),cv2.COLOR_LAB2RGB)


def bounded_grade_profile(source_lab, target_lab, config=None, *, chroma_cap=1., piece_sizes=None):
    """Fit an automatic grade on visible interiors, limiting each cut's median shift."""
    cfg=config or {}; src=np.asarray(source_lab,dtype='float32').reshape(-1,3)
    dst=np.asarray(target_lab,dtype='float32').reshape(-1,3)
    if not len(src) or not len(dst) or not np.isfinite(src).all() or not np.isfinite(dst).all():
        raise ValueError('bounded grading requires finite nonempty Lab samples')
    sm=np.median(src,axis=0); tm=np.median(dst,axis=0)
    lo,hi=cfg.get('luminance_gain_bounds',[.8,1.25])
    if not (.8 <= lo <= hi <= 1.25):
        raise ValueError('bounded luminance gain must remain within [0.8, 1.25]')
    source_spread=float(np.percentile(src[:,0],90)-np.percentile(src[:,0],10))
    target_spread=float(np.percentile(dst[:,0],90)-np.percentile(dst[:,0],10))
    contrast_mode=cfg.get('luminance_contrast_mode','target_distribution')
    if contrast_mode not in ('target_distribution','preserve_source'):
        raise ValueError('unknown luminance_contrast_mode')
    # A palette median specifies a colour, not a zero-contrast distribution.
    # Historical callers still default to fitting the actual target spread.
    if contrast_mode=='preserve_source' and not lo<=1.<=hi:
        raise ValueError('preserve_source requires luminance gain bounds containing 1.0')
    gain=1. if contrast_mode=='preserve_source' else float(np.clip(target_spread/max(source_spread,1.),lo,hi))
    requested=float(cfg.get('grading_strength',1.))
    if not np.isfinite(requested) or not 0.<=requested<=1.:
        raise ValueError('grading strength must be within [0, 1]')
    # One strength preserves the direction of the requested colour change.
    delta=tm-sm
    strength=bounded_strength(requested,delta)

    def profile_at(amount):
        if amount<1. and not lo<=1.<=hi:
            raise ValueError('partial grading strength requires luminance gain bounds containing 1.0')
        target=sm+amount*delta
        # Round a boundary value toward the source if float32 rounded it out.
        if grade_shift_ratio(target.astype(float)-sm)>1.:
            target=np.nextafter(target,sm)
        slope=1.+amount*(gain-1.)
        lut=(np.arange(256)-sm[0])*slope+target[0]
        profile=dict(algorithm='bounded-median-v1', luminance_lut=lut.tolist(),
                     luminance_gain=slope, luminance_gain_bounds=[lo,hi],
                     source_lab_median=sm.tolist(),target_lab_median=target.tolist(),
                     source_chroma_mean=sm[1:].tolist(),target_chroma_mean=target[1:].tolist(),
                     chroma_scale=[1.-amount*(1.-chroma_cap)]*2,
                     method='median Lab shift + bounded linear L gain; no sharpening or spatial target RGB',
                     luminance_contrast_mode=contrast_mode,source_luminance_p90_p10=source_spread,
                     target_luminance_p90_p10=target_spread)
        if amount<1.: profile['grading_strength']=amount
        if amount<requested: profile['requested_grading_strength']=requested
        return profile

    # Test the same 8-bit RGB conversion used for rendering. A shared profile
    # must fit every member, even when their shifts cancel in the pooled median.
    splits=np.cumsum(piece_sizes)[:-1] if piece_sizes is not None else []
    medians=[np.median(part,axis=0) for part in np.split(src,splits)] if len(splits) else [sm]

    def within_limits(profile):
        rgb=_lab_to_rgb(_graded_lab(src[None,:,:],profile))
        rendered=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB)[0]
        return all(grade_shift_ratio(np.median(part,axis=0)-before)<=1.
                   for part,before in zip(np.split(rendered,splits),medians))

    profile=profile_at(strength)
    if strength==0. or within_limits(profile):
        return profile
    # Rounding or gamut conversion crossed a boundary. Keep only tested
    # strengths, with exact native RGB (zero) as the safe starting point.
    low,high=0.,strength
    for _ in range(8):
        mid=(low+high)/2
        if within_limits(profile_at(mid)): low=mid
        else: high=mid
    return profile_at(low)


def grade_diagnostics(texture, graded, core, profile, config=None):
    """Measure source texture and grading damage on visible interiors only."""
    cfg=config or {}; mask=np.asarray(core)>0
    if not mask.any(): raise ValueError('grading diagnostics require visible interior')
    raw=cv2.cvtColor(np.asarray(texture.convert('RGB')),cv2.COLOR_RGB2LAB).astype('float32')
    out=cv2.cvtColor(np.asarray(graded.convert('RGB')),cv2.COLOR_RGB2LAB).astype('float32')
    predicted=_graded_lab(raw,profile)
    old_clip=np.any((raw<=0)|(raw>=255),axis=2)
    new_clip=np.any((predicted<0)|(predicted>255),axis=2)&~old_clip
    raw_hp=np.abs(raw[:,:,0]-cv2.GaussianBlur(raw[:,:,0],(0,0),1.))
    out_hp=np.abs(out[:,:,0]-cv2.GaussianBlur(out[:,:,0],(0,0),1.))
    raw_detail=float(raw_hp[mask].mean()); output_detail=float(out_hp[mask].mean())
    ratio=output_detail/raw_detail if raw_detail>.25 else None
    added=float(new_clip[mask].mean())
    raw_rgb=np.asarray(texture.convert('RGB')); out_rgb=np.asarray(graded.convert('RGB'))
    raw_saturated=np.any((raw_rgb<=1)|(raw_rgb>=254),axis=2)
    new_saturated=np.any((out_rgb<=1)|(out_rgb>=254),axis=2)&~raw_saturated
    rgb_added=float(new_saturated[mask].mean())
    issues=[]
    if added>cfg.get('max_new_clipping_fraction',.02): issues.append('grading introduces excessive clipping; choose another source')
    if rgb_added>cfg.get('max_new_clipping_fraction',.02): issues.append('grading introduces excessive RGB gamut clipping; choose another source')
    if ratio is not None and not cfg.get('texture_ratio_bounds',[.65,1.5])[0] <= ratio <= cfg.get('texture_ratio_bounds',[.65,1.5])[1]:
        issues.append('grading changes native texture contrast excessively; choose another source')
    raw_median=np.median(raw[mask],axis=0);out_median=np.median(out[mask],axis=0)
    shift=out_median-raw_median
    if grade_shift_ratio(shift)>1.:
        issues.append('automatic grade exceeds median shift limits; refit the source cut')
    return dict(new_clipping_fraction=added,new_rgb_saturation_fraction=rgb_added,raw_luma_std=float(raw[:,:,0][mask].std()),
                graded_luma_std=float(out[:,:,0][mask].std()),raw_highpass_mean=raw_detail,
                graded_highpass_mean=output_detail,texture_ratio=ratio,
                raw_lab_median=raw_median.tolist(),graded_lab_median=out_median.tolist(),
                median_luminance_shift=float(shift[0]),median_chroma_shift=shift[1:].tolist(),
                median_chroma_shift_magnitude=math.hypot(*shift[1:]),issues=issues,
                status='REJECT_SOURCE' if issues else 'NEEDS_VISUAL_REVIEW')


def apply_grade(texture,profile):
    # An identity grade must preserve source RGB exactly. A quantized Lab
    # round trip can clip saturated native ink even when no change was asked.
    if (np.allclose(profile['luminance_lut'], np.arange(256), rtol=0, atol=1e-7)
            and np.allclose(profile['chroma_scale'], [1., 1.], rtol=0, atol=1e-7)
            and np.allclose(profile['source_chroma_mean'], profile['target_chroma_mean'],
                            rtol=0, atol=1e-7)):
        return texture.convert('RGB').copy()
    lab=cv2.cvtColor(np.asarray(texture),cv2.COLOR_RGB2LAB).astype('float32')
    return Image.fromarray(_lab_to_rgb(_graded_lab(lab,profile)))


def grade_photos(textures,visible,boxes,families,reference,preset,filters=None,grading_groups=None):
    stats={}; graded={}; cfg=preset['lab']; q=np.array(cfg['quantiles'])
    reference_lab=cv2.cvtColor(np.asarray(reference),cv2.COLOR_RGB2LAB).astype('float32')
    labs={key:cv2.cvtColor(np.asarray(im),cv2.COLOR_RGB2LAB).astype('float32') for key,im in textures.items()}
    groups=grading_groups or families
    for family in sorted(set(groups.values())):
        keys=[key for key in textures if groups[key]==family]; src=[]; dst=[]
        material_families={families[key] for key in keys}
        cores={}
        for key in keys:
            a,b,c,d=boxes[key]; v=np.asarray(visible[key])>0
            core=cv2.erode(np.uint8(v),disk(cfg['interior_erode_px']))>0
            if core.sum()<cfg['min_core_pixels']: core=v
            if not core.any(): raise ValueError(f'piece {key} has no visible statistics')
            cores[key]=core
            src.append(labs[key][core]); dst.append(reference_lab[b:d,a:c][core])
        piece_sizes=[len(part) for part in src]
        src=np.concatenate(src); dst=np.concatenate(dst)
        criteria=(filters or {}).get(family)
        if criteria is None and len(material_families)==1:
            criteria=(filters or {}).get(next(iter(material_families)))
        if criteria:
            valid=np.ones(len(dst),dtype=bool)
            for channel,(low,high) in enumerate(criteria):
                if low is not None: valid &= dst[:,channel]>low
                if high is not None: valid &= dst[:,channel]<high
            if valid.any(): dst=dst[valid]
            else: raise ValueError(f'{family} palette filter rejected every sample; revise the preset')
        if cfg.get('algorithm')=='bounded-median-v1':
            caps=[cfg.get('family_chroma_caps',{}).get(f,1.) for f in material_families]
            profile=bounded_grade_profile(src,dst,cfg,chroma_cap=min([1.]+caps),piece_sizes=piece_sizes)
            profile['piece_diagnostics']={}
            for key in keys:
                graded[key]=apply_grade(textures[key],profile)
                profile['piece_diagnostics'][key]=grade_diagnostics(textures[key],graded[key],cores[key],profile,cfg)
            stats[family]=profile
            continue
        s=np.percentile(src[:,0],q); t=np.percentile(dst[:,0],q)
        unique=np.r_[True,np.diff(s)>cfg['unique_knot_delta']]; s=s[unique]; t=t[unique]
        lut=np.interp(np.arange(256),s,t)
        sm=np.mean(src[:,1:],axis=0); tm=np.mean(dst[:,1:],axis=0)
        scale=np.clip(np.std(dst[:,1:],axis=0)/np.maximum(np.std(src[:,1:],axis=0),1),*cfg['chroma_scale_clip'])
        caps=[cfg['family_chroma_caps'][f] for f in material_families if f in cfg['family_chroma_caps']]
        if caps: scale=np.minimum(scale,min(caps))
        profile=dict(luminance_source_knots=s.tolist(),luminance_target_knots=t.tolist(),luminance_lut=lut.tolist(),
                     source_chroma_mean=sm.tolist(),target_chroma_mean=tm.tolist(),chroma_scale=scale.tolist(),
                     method='global material luminance quantiles + chroma affine; no spatial target RGB')
        stats[family]=profile
        for key in keys: graded[key]=apply_grade(textures[key],profile)
    return graded,stats


def nearest_fill(labels,valid):
    missing=(labels==0)&valid
    if not missing.any(): return labels.copy()
    if not (labels>0).any(): raise ValueError('segmentation has no seeds')
    _,ids=cv2.distanceTransformWithLabels(np.uint8(labels==0),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    lookup=np.zeros(int(ids.max())+1,dtype='int32'); lookup[ids[labels>0]]=labels[labels>0]
    out=labels.copy(); out[missing]=lookup[ids[missing]]
    return out


def refine_regions(labels,target,reference,preset,spatial_scale=1.):
    cfg=preset['geometry']; labels=nearest_fill(labels,target)
    keys=[int(k) for k in np.unique(labels) if k>0]
    markers=np.zeros_like(labels); markers[~target]=1
    for key in keys:
        mask=np.uint8(labels==key)
        seeds=cv2.erode(mask,disk(max(1,round(cfg['seed_erode_px']*spatial_scale))))
        if not seeds.any():
            distance=cv2.distanceTransform(mask,cv2.DIST_L2,5)
            seeds=np.uint8(distance>=max(cfg['narrow_min_distance_px']*spatial_scale,float(distance.max())*cfg['narrow_distance_fraction']))
        markers[seeds>0]=key+1
    smooth=cv2.GaussianBlur(np.asarray(reference),(0,0),cfg['reference_sigma_px']*spatial_scale)
    refined=cv2.watershed(smooth.copy(),markers)-1
    refined[(~target)|(refined<1)]=0; refined=nearest_fill(refined,target)
    for key in keys:
        distance=cv2.distanceTransform(np.uint8(labels!=key),cv2.DIST_L2,5)
        bad=(refined==key)&(distance>cfg['max_movement_px']*spatial_scale); refined[bad]=labels[bad]
    score=np.zeros(labels.shape,dtype='float32'); result=np.zeros_like(labels)
    for key in keys:
        value=cv2.GaussianBlur(np.float32(refined==key),(0,0),cfg['vote_sigma_px']*spatial_scale)
        win=value>score; result[win]=key; score[win]=value[win]
    result[~target]=0
    return result


def full_piece_masks(visible,z_order,target,preset,spatial_scale=1.,polygons=None):
    full={}; higher=np.zeros(target.shape,dtype=bool)
    radius=max(1,round(preset['geometry']['hidden_collar_px']*spatial_scale))
    for key in reversed(z_order):
        v=visible[key]
        collar=cv2.dilate(np.uint8(v),disk(radius))>0
        original=(polygons or {}).get(key,np.zeros_like(v))
        full[key]=np.uint8(v|((collar|original)&higher&target))*255
        higher |= v
    return full


def _sampling_matrix(affine, sampling_algorithm):
    if sampling_algorithm not in ('bicubic-v1', 'area-lanczos-v1'):
        raise ValueError(f'unknown source sampling algorithm: {sampling_algorithm}')
    m=np.asarray(affine,dtype=float).reshape(2,3)
    if not np.isfinite(m).all(): raise ValueError('nonfinite source transform')
    gram=m[:,:2].T@m[:,:2]
    if np.linalg.det(m[:,:2])<=0 or not np.allclose(gram,np.eye(2)*gram[0,0],rtol=1e-5,atol=1e-6):
        raise ValueError('source transform must use isotropic scaling and rotation without reflection')
    return m


def _support_scale(m):
    """Largest singular value without platform-dispatched linear algebra."""
    a,b,c,d=float(m[0,0]),float(m[0,1]),float(m[1,0]),float(m[1,1])
    xx=a*a+c*c;yy=b*b+d*d;xy=a*b+c*d
    return math.sqrt(.5*(xx+yy+math.hypot(xx-yy,2*xy)))


def sampling_support_radius(affine, sampling_algorithm='bicubic-v1'):
    """Conservative source-pixel reservation, including the resampling filter."""
    m=_sampling_matrix(affine,sampling_algorithm)
    scale=_support_scale(m)
    if sampling_algorithm=='area-lanczos-v1' and scale>1.+1e-6-1e-12:
        # A three-output-pixel Lanczos lobe plus the first bicubic sample.
        # Rotation projects a square output support onto both source axes.
        return math.ceil(3.*math.sqrt(2.)*scale)+2
    return max(2,math.ceil(scale*.72)+2)


def sampling_support_rectangles(mask, affine, sampling_algorithm='bicubic-v1'):
    """Half-open integer source support for each used output pixel center.

    BICUBIC uses floor(center)-1 through floor(center)+2 per axis. The
    minification path reserves a square containing the projected Lanczos lobe
    and its initial bicubic taps. Occupancy is independent of OpenCV dispatch.
    """
    m=_sampling_matrix(affine,sampling_algorithm)
    ys,xs=np.where(np.asarray(mask)>0)
    if not len(xs):raise ValueError('empty physical cut')
    # Fixed operation order avoids BLAS/FMA dispatch changing a half-pixel tie.
    x=xs.astype(np.float64)+.5;y=ys.astype(np.float64)+.5
    points=np.column_stack((m[0,0]*x+m[0,1]*y+m[0,2]-.5,
                            m[1,0]*x+m[1,1]*y+m[1,2]-.5))
    if sampling_algorithm=='area-lanczos-v1' and _support_scale(m)>1.+1e-6-1e-12:
        pad=sampling_support_radius(m,sampling_algorithm)
        lo=np.floor(points).astype(np.int64)-pad
        hi=np.floor(points).astype(np.int64)+pad+1
    else:
        lo=np.floor(points).astype(np.int64)-1
        hi=np.floor(points).astype(np.int64)+3
        # A physical cut owns its whole transformed pixel cell, including the
        # unsampled space between bicubic taps during strong minification.
        for axis in (0,1):
            a,b,c=map(float,m[axis])
            low=a*(xs+(a<0))+b*(ys+(b<0))+c
            high=a*(xs+(a>0))+b*(ys+(b>0))+c
            lo[:,axis]=np.minimum(lo[:,axis],np.floor(low).astype(np.int64))
            hi[:,axis]=np.maximum(hi[:,axis],np.ceil(high).astype(np.int64))
    return lo,hi


def sampling_support_bbox(mask, affine, sampling_algorithm='bicubic-v1'):
    """Bounding box of the same support reserved by material occupancy."""
    lower,upper=sampling_support_rectangles(mask,affine,sampling_algorithm)
    lo=lower.min(0);hi=upper.max(0)
    return [int(lo[0]),int(lo[1]),int(hi[0]),int(hi[1])]


def sample_source(source,size,affine,sampling_algorithm='bicubic-v1'):
    """Sample an immutable material image; opt-in minification is area filtered.

    Pillow's affine BICUBIC operation alone is not a minification low-pass.
    The new path samples at least once per native pixel, then downsamples with
    LANCZOS. A three-pixel output collar keeps filter support independent of the
    asset box. There is no sharpening, denoising or generated texture. Legacy
    calls retain exactly their old pixels until a new candidate is reviewed.
    """
    m=_sampling_matrix(affine,sampling_algorithm)
    scale=float(np.linalg.norm(m[:,:2],ord=2))
    if sampling_algorithm=='bicubic-v1' or scale<=1.+1e-6:
        return source.transform(size,Image.Transform.AFFINE,tuple(m.ravel()),Image.Resampling.BICUBIC)
    factor=math.ceil(scale); border=3
    padded=(int(size[0])+border*2,int(size[1])+border*2)
    high_size=(padded[0]*factor,padded[1]*factor)
    if high_size[0]*high_size[1]>64_000_000:
        raise ValueError('source sampling exceeds 64M working pixels; prepare a recorded area-downsampled effective crop')
    high_m=m.copy()
    high_m[:,2]-=m[:,:2]@np.array([border,border])
    high_m[:,:2]/=factor
    high=source.transform(high_size,Image.Transform.AFFINE,tuple(high_m.ravel()),Image.Resampling.BICUBIC)
    filtered=high.resize(padded,Image.Resampling.LANCZOS)
    return filtered.crop((border,border,border+size[0],border+size[1]))
