"""Native-source proposal search and bounded, original-pixel-aware allocation.

Scores rank proposals, never approve material. Every exported plan still needs
native-size source evidence and the ordinary assembly provenance gate.
"""
from __future__ import annotations
from workflow_metrics import measured
from workflow_timing import timed
import copy
import hashlib
import json
import math
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from programmatic_render import (apply_grade, bounded_grade_profile, bounded_strength, disk,
                                 grade_shift_ratio,
                                 grade_diagnostics, sample_source,
                                 sampling_support_bbox, sampling_support_radius,
                                 sampling_support_rectangles)

FOOTPRINT_RULE = 'pillow-support-cells-v1'


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n')


def _asset(path):
    return {'path':str(Path(path).resolve()),'sha256':_hash(path)}


def _checked_asset(row):
    path=Path(row['path'])
    if not path.is_file() or _hash(path)!=row['sha256']:
        raise ValueError(f'material candidate asset changed: {path}')
    return path


def _array_hash(array):
    a=np.ascontiguousarray(array)
    return hashlib.sha256(str((a.shape,str(a.dtype))).encode()+a.tobytes()).hexdigest()


def _public(value):
    if isinstance(value, dict): return {k:_public(v) for k,v in value.items() if not k.startswith('_')}
    if isinstance(value, list): return [_public(v) for v in value]
    return value


def index_candidate_ids(candidates):
    """Reject ambiguous IDs before resolving a proposal or its evidence."""
    indexed = {}
    for candidate in candidates:
        key = candidate['id']
        if key in indexed:
            raise ValueError(f'duplicate material candidate ID: {key}')
        indexed[key] = candidate
    return indexed


def texture_features(rgb, mask=None):
    """Proposal features, not a substitute for seeing actual printed motifs."""
    rgb=np.asarray(rgb,dtype=np.uint8)
    lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB).astype('float32')
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY).astype('float32')
    core=np.ones(gray.shape,bool) if mask is None else np.asarray(mask)>0
    if not core.any(): raise ValueError('empty texture feature mask')
    highpass=np.abs(gray-cv2.GaussianBlur(gray,(0,0),1.))
    dx=cv2.Sobel(gray,cv2.CV_32F,1,0,ksize=3); dy=cv2.Sobel(gray,cv2.CV_32F,0,1,ksize=3)
    xx=float(np.mean(dx[core]**2)); yy=float(np.mean(dy[core]**2)); xy=float(np.mean(dx[core]*dy[core]))
    angle=.5*math.degrees(math.atan2(2*xy,xx-yy))
    coherence=math.sqrt((xx-yy)**2+4*xy**2)/max(xx+yy,1e-6)
    binary=np.uint8((gray<np.percentile(gray[core],35))&core)
    n,_,stats,_=cv2.connectedComponentsWithStats(binary,8)
    largest_mark_fraction=float(stats[1:,4].max()/max(1,core.sum())) if len(stats)>1 else 0.
    components=stats[1:]; components=components[(components[:,4]>=2)&(components[:,4]<max(4,core.sum()*.1))]
    motif=float(np.median(np.sqrt(components[:,4]))) if len(components) else None
    std=float(lab[:,:,0][core].std()); detail=float(highpass[core].mean())
    broad=cv2.GaussianBlur(gray,(0,0),2.)
    structure=float(np.std(broad[core]))
    return dict(lab_median=np.median(lab[core],axis=0).tolist(),luma_std=std,
                chroma_std=np.std(lab[core,1:],axis=0).tolist(),
                highpass_mean=detail,motif_px=motif,largest_mark_fraction=largest_mark_fraction,direction_degrees=angle,
                structure_contrast=structure,fine_to_structure_ratio=detail/max(structure,.25),
                direction_coherence=coherence,feature_class='quiet' if detail<1. else 'detailed',
                note='statistical proposal features; text size and texture class need visual confirmation')


def source_resolution(record, require_metadata=False, actual_size=None):
    """Measured detail budget and an explicit acquisition claim, never inferred.

    ``original_path`` historically named the uploaded parent, even when that
    parent was a provider thumbnail. Metadata does not grant additional pixels:
    declared original dimensions are descriptive; detail_size can only lower
    the measured file's budget (e.g. an already enlarged provider preview).

    ``actual_size`` is an internal command-scoped decode-cache hint.  Passing it
    avoids reopening the same original parent while preserving the standalone
    function's historical behavior when omitted.
    """
    if actual_size is None:
        with Image.open(record['original_path']) as image: actual=list(image.size)
    else:
        actual=list(actual_size)
    metadata=copy.deepcopy(record.get('source_resolution',{}))
    kind=metadata.get('file_kind','unknown')
    if kind not in ('original','user_original','provider_thumbnail','preview','high_resolution_crop','unknown'):
        raise ValueError(f'unknown material file_kind: {kind}')
    if require_metadata and kind=='unknown':
        raise ValueError('source_resolution.file_kind is required; original_path alone does not prove an original file')
    if metadata.get('file_size',actual)!=actual:
        raise ValueError('source_resolution.file_size differs from the actual parent file')
    detail=metadata.get('detail_size',actual)
    original=metadata.get('original_size')
    for name,dimensions in [('detail_size',detail),('original_size',original)]:
        if dimensions is not None and (len(dimensions)!=2 or any(not isinstance(n,(int,float)) or not math.isfinite(n) or n<=0 for n in dimensions)):
            raise ValueError(f'invalid source_resolution.{name}')
    if any(d>a for d,a in zip(detail,actual)):
        raise ValueError('source_resolution.detail_size cannot invent pixels beyond the actual parent file')
    pre_enhancement=metadata.get('pre_enhancement_size')
    if pre_enhancement is not None:
        if (not isinstance(pre_enhancement,list) or len(pre_enhancement)!=2
                or any(type(n) is not int or n<=0 for n in pre_enhancement)):
            raise ValueError('invalid source_resolution.pre_enhancement_size')
        detail=[min(d,n) for d,n in zip(detail,pre_enhancement)]
    if kind in ('original','user_original') and original is not None and list(original)!=actual:
        raise ValueError('declared original dimensions differ from this file; use provider_thumbnail or preview')
    if metadata.get('evidence'):_checked_asset(metadata['evidence'])
    return {**metadata,'file_kind':kind,'file_size':actual,'detail_size':list(detail),
            'original_size':original,
            'warning':('parent is a provider derivative; prefer the original and inspect native detail'
                       if kind in ('provider_thumbnail','preview') else
                       'parent acquisition is unknown; pixel ratio is not clarity approval' if kind=='unknown' else None)}


def _canonical_inventory(index):
    """Unify physical sheets without changing source records or frozen bindings."""
    parent={key:key for key in index};owners={};sizes={}
    def root(key):
        while parent[key]!=key:
            parent[key]=parent[parent[key]];key=parent[key]
        return key
    for key,entry in index.items():
        rec=entry['source'];tokens=[('sha256',rec['original_sha256'])]
        sheet=rec.get('physical_sheet_id')
        if sheet is not None:
            if not isinstance(sheet,str) or not sheet.strip():raise ValueError('physical_sheet_id must be a nonempty string')
            tokens.append(('sheet',sheet))
        size=rec.get('inventory_size',entry['original_raw_size'])
        if not isinstance(size,(list,tuple)) or len(size)!=2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<1 or int(v)!=v for v in size):
            raise ValueError('inventory_size must contain two positive integer dimensions')
        sizes[key]=tuple(map(int,size))
        for token in tokens:
            if token in owners:parent[root(key)]=root(owners[token])
            else:owners[token]=key
    groups={}
    for key in index:groups.setdefault(root(key),[]).append(key)
    for keys in groups.values():
        dimensions={sizes[key] for key in keys}
        if len(dimensions)!=1:
            raise ValueError('inconsistent physical inventory dimensions for equivalent originals; declare one common inventory_size')
        identity=min(index[key]['source']['original_sha256'] for key in keys)
        size=list(next(iter(dimensions)))
        for key in keys:
            index[key]['_inventory_identity']=identity
            index[key]['_inventory_size']=size


def _runtime_cache(cache=None):
    """Return a command-scoped cache without retaining state between commands.

    The cache is deliberately a plain dictionary so callers can create one at
    the command boundary and pass it to multiple indexing calls.  Entries are
    invalidated when filesystem identity or metadata changes; the first read also
    computes a content hash used by proposal bindings.
    """
    if cache is None:
        cache={}
    if not isinstance(cache,dict):
        raise TypeError('runtime_cache must be a dict when provided')
    for name in ('hashes','images','originals','valid_masks'):
        cache.setdefault(name,{})
    return cache


def _file_fingerprint(path):
    stat=Path(path).stat()
    return (stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)


def _cached_hash(path, cache):
    path=Path(path).resolve();fingerprint=_file_fingerprint(path)
    row=cache['hashes'].get(path)
    if row is None or row['fingerprint']!=fingerprint:
        row={'fingerprint':fingerprint,'sha256':_hash(path)}
        cache['hashes'][path]=row
    return row['sha256']


def _cached_image(path, cache, image_pool=None, *, derive_texture=True):
    """Decode one effective source path once and share derived features."""
    path=Path(path).resolve();fingerprint=_file_fingerprint(path)
    def compute(arr):
        grey=cv2.cvtColor(arr,cv2.COLOR_RGB2GRAY).astype('float32')
        return dict(features=texture_features(arr),highpass=np.abs(grey-cv2.GaussianBlur(grey,(0,0),1.)))
    row=cache['images'].get(path)
    if row is None or row['fingerprint']!=fingerprint:
        actual_hash=_cached_hash(path,cache)
        if cache.get('disk_cache') is not None and derive_texture:
            from material_cache import source_derivatives
            derived=source_derivatives(cache['disk_cache'],path,expected_sha256=actual_hash,compute=compute)
            arr=derived['rgb'];image=Image.fromarray(arr)
        else:
            if image_pool is not None and path in image_pool:
                image=image_pool[path]
            else:
                with Image.open(path) as opened:image=opened.convert('RGB')
            arr=np.asarray(image)
            derived=compute(arr) if derive_texture else {'features': None, 'highpass': None}
        row={'fingerprint':fingerprint,'sha256':actual_hash,
             'image':image,'size':list(image.size),'rgb':arr,
             'features':derived['features'],'highpass':derived['highpass']}
        cache['images'][path]=row
    elif derive_texture and row['features'] is None:
        row.update(compute(row['rgb']))
    return row


def _cached_original(path, cache, image_pool=None):
    """Read an original parent hash and dimensions once per command."""
    path=Path(path).resolve();fingerprint=_file_fingerprint(path)
    row=cache['originals'].get(path)
    if row is None or row['fingerprint']!=fingerprint:
        image=cache['images'].get(path)
        if image is not None and image['fingerprint']==fingerprint:
            size=image['size']
        elif image_pool is not None and path in image_pool:
            size=list(image_pool[path].size)
        else:
            with Image.open(path) as opened: size=list(opened.size)
        row={'fingerprint':fingerprint,'sha256':_cached_hash(path,cache),'size':list(size)}
        cache['originals'][path]=row
    return row


def _cached_valid_mask(path, expected_size, cache):
    path=Path(path).resolve();fingerprint=_file_fingerprint(path)
    row=cache['valid_masks'].get(path)
    if row is None or row['fingerprint']!=fingerprint:
        with Image.open(path) as valid_image:
            if valid_image.size!=expected_size:
                raise ValueError('valid_mask must use effective crop dimensions')
            pixels=np.asarray(valid_image.convert('L'))>0
        if not pixels.any():raise ValueError('valid_mask is empty')
        row={'fingerprint':fingerprint,'sha256':_cached_hash(path,cache),
             'pixels':pixels,'size':(pixels.shape[1],pixels.shape[0])}
        cache['valid_masks'][path]=row
    if row['size']!=expected_size:
        raise ValueError('valid_mask must use effective crop dimensions')
    return row


@timed('materials.source_index')
def index_sources(records, annotations=None, require_resolution_metadata=False, runtime_cache=None, disk_cache=None,
                  image_pool=None, *, derive_texture=True):
    """Keep original resolution separate from treated/effective crop resolution.

    ``runtime_cache`` is command-scoped.  Repeated records that point at the
    same source path reuse one decode, hash, feature vector, and high-pass
    field while retaining independent metadata and physical ownership entries.
    An assembly can supply its command-local resolved-path RGB image pool;
    actual file hashes are still verified before those decoded pixels are used.
    """
    result={}; annotations=annotations or {};cache=_runtime_cache(runtime_cache)
    if disk_cache is not None:cache['disk_cache']=disk_cache
    for key,rec in records.items():
        original=Path(rec['original_path']).resolve()
        original_info=_cached_original(original,cache,image_pool)
        if rec['original_sha256']!=original_info['sha256']:
            raise ValueError(f'original source hash differs from the actual file: {key}')
        needs_detail = key in derive_texture if isinstance(derive_texture, set) else derive_texture
        decoded=_cached_image(rec['path'],cache,image_pool,derive_texture=needs_detail)
        if rec.get('sha256') and rec['sha256']!=decoded['sha256']:
            raise ValueError(f'effective source hash differs from the actual file: {key}')
        image=decoded['image'];ow,oh=original_info['size']
        resolution=source_resolution(rec,require_resolution_metadata,actual_size=original_info['size'])
        x,y,w,h=rec['source_bbox']; native=[max(1,round(w*ow)),max(1,round(h*oh))]
        if x<0 or y<0 or w<=0 or h<=0 or x+w>1.000001 or y+h>1.000001:
            raise ValueError(f'invalid original source bbox: {key}')
        # A larger treated image contains no more source information. Keep each
        # axis so rotated candidates can use the conservative singular value.
        native_per_effective=[native[0]/image.width,native[1]/image.height]
        detail_per_effective=[w*resolution['detail_size'][0]/image.width,h*resolution['detail_size'][1]/image.height]
        arr=decoded['rgb']
        metadata=annotations.get(key,{})
        valid_asset=None;valid_pixels=None
        validity=metadata.get('valid_mask',rec.get('valid_mask'))
        if validity:
            valid_path=_checked_asset(validity) if isinstance(validity,dict) else Path(validity)
            valid_info=_cached_valid_mask(valid_path,image.size,cache)
            valid_pixels=valid_info['pixels']
            valid_asset={'path':str(valid_path.resolve()),'sha256':valid_info['sha256']}
        unavailable=[]
        for box in metadata.get('unavailable_xyxy',[]):
            if len(box)!=4 or not(0<=box[0]<box[2]<=image.width and 0<=box[1]<box[3]<=image.height):
                raise ValueError(f'invalid unavailable region for {key}')
            unavailable.append(list(box))
        result[key]=dict(crop_id=key,source=copy.deepcopy(rec),effective_size=list(image.size),
                         original_raw_size=[ow,oh],native_crop_size=native,
                         native_per_effective=native_per_effective,detail_per_effective=detail_per_effective,
                         source_resolution=resolution,
                         treatment_upscaled=any(v<.999 for v in native_per_effective),
                         texture_class=metadata.get('texture_class','unclassified'),
                         valid_mask=valid_asset,validity_policy='full_filter_support' if valid_asset else None,
                         unavailable_xyxy=unavailable,features=copy.deepcopy(decoded['features']),
                         _image=image,_rgb=arr,_valid=valid_pixels,
                         _highpass=decoded['highpass'],
                         _effective_sha256=decoded['sha256'],_original_sha256_actual=original_info['sha256'])
    _canonical_inventory(result)
    return result


def native_density(index, affine, final_scale=1.):
    if final_scale<=0: raise ValueError('final_scale must be positive')
    m=np.asarray(affine,dtype=float).reshape(2,3)[:,:2]
    # Upsampling cannot invent detail; downsampling has already discarded it.
    # The available information is bounded by both original and sampled pixels.
    detail_per_effective=np.minimum(np.asarray(index.get('detail_per_effective',index['native_per_effective'])),1.)
    return float(np.linalg.svd(np.diag(detail_per_effective)@m,compute_uv=False).min()/final_scale)


def _local_source_footprint(mask, affine, image_size, sampling_algorithm='bicubic-v1'):
    """Union forward filter-support rectangles in a compact source raster."""
    lower,upper=sampling_support_rectangles(mask,affine,sampling_algorithm)
    lower=np.maximum(lower,0);upper=np.minimum(upper,image_size)
    lo=lower.min(0);hi=upper.max(0)
    if (hi<=lo).any():return np.zeros((0,0),bool),(0,0)
    valid=np.all(upper>lower,axis=1)
    lower=lower[valid]-lo;upper=upper[valid]-lo
    delta=np.zeros((int(hi[1]-lo[1])+1,int(hi[0]-lo[0])+1),np.int64)
    for x,y,sign in ((lower[:,0],lower[:,1],1),(upper[:,0],lower[:,1],-1),
                     (lower[:,0],upper[:,1],-1),(upper[:,0],upper[:,1],1)):
        np.add.at(delta,(y,x),sign)
    source=delta.cumsum(0).cumsum(1)[:-1,:-1]>0
    return source,(int(lo[0]),int(lo[1]))


def _resize_local_footprint(source, origin, image_size, parent_size):
    """Reserve every inventory pixel cell intersecting an occupied source cell.

    Integer rational boundaries avoid platform-specific nearest-neighbor ties
    and preserve small islands even when the inventory is lower resolution.
    """
    ys,xs=np.where(source)
    if not len(xs):raise ValueError('physical source footprint vanished')
    left,top=origin; width,height=image_size;pw,ph=parent_size
    a,b,c,d=int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)
    x0=(left+a)*pw//width;x1=((left+c)*pw+width-1)//width
    y0=(top+b)*ph//height;y1=((top+d)*ph+height-1)//height
    x=np.arange(x0,x1,dtype=np.int64);y=np.arange(y0,y1,dtype=np.int64)
    sx0=np.clip(x*width//pw-left,0,source.shape[1])
    sx1=np.clip(((x+1)*width+pw-1)//pw-left,0,source.shape[1])
    sy0=np.clip(y*height//ph-top,0,source.shape[0])
    sy1=np.clip(((y+1)*height+ph-1)//ph-top,0,source.shape[0])
    integral=np.pad(source.astype(np.int64),((1,0),(1,0))).cumsum(0).cumsum(1)
    parent=(integral[sy1[:,None],sx1]-integral[sy0[:,None],sx1]
            -integral[sy1[:,None],sx0]+integral[sy0[:,None],sx0])>0
    ys,xs=np.where(parent)
    if not len(xs):raise ValueError('physical source footprint vanished')
    a,b,c,d=int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)
    return parent[b:d,a:c],[int(x0+a),int(y0+b),int(x0+c),int(y0+d)]


def conservative_footprint(index, cut, local_affine, sampling_algorithm='bicubic-v1'):
    """Pillow support cells shared by candidate and assembly stock validation.

    Compact original-coordinate masks permit collision checks without allocating
    a full original photo for every candidate or beam state.
    """
    rec=index['source']; image=index['_image']; m=np.asarray(local_affine,dtype=float).reshape(2,3)
    mask=np.asarray(cut,dtype=np.uint8); ys,xs=np.where(mask>0)
    if not len(xs): raise ValueError('empty physical cut')
    # Reuse renderer validation of similarity transforms.
    linear=m[:,:2]; gram=linear.T@linear
    if not np.isfinite(m).all() or np.linalg.det(linear)<=0 or not np.allclose(gram,np.eye(2)*gram[0,0],rtol=1e-5,atol=1e-6):
        raise ValueError('source transform must use isotropic scaling and rotation without reflection')
    bounds=sampling_support_bbox(mask,m,sampling_algorithm)
    lo=np.array(bounds[:2]);hi=np.array(bounds[2:])
    if (lo<0).any() or hi[0]>image.width or hi[1]>image.height: raise ValueError('source sampling support is outside crop')
    radius=sampling_support_radius(m,sampling_algorithm)
    source,(source_left,source_top)=_local_source_footprint(mask,m,image.size,sampling_algorithm)
    source_right=source_left+source.shape[1];source_bottom=source_top+source.shape[0]
    if index.get('_valid') is not None and np.any(source&~index['_valid'][source_top:source_bottom,source_left:source_right]):
        raise ValueError('source sampling support leaves the valid material mask')
    for a,b,c,d in index['unavailable_xyxy']:
        x0,y0,x1,y1=max(a,source_left),max(b,source_top),min(c,source_right),min(d,source_bottom)
        if x1>x0 and y1>y0 and source[y0-source_top:y1-source_top,x0-source_left:x1-source_left].any():
            raise ValueError('source footprint intersects unavailable region')
    inventory=index.get('_inventory_size',rec.get('inventory_size',index['original_raw_size']))
    ow,oh=map(int,inventory); x,y,bw,bh=rec['source_bbox']
    pw,ph=max(1,round(bw*ow)),max(1,round(bh*oh))
    left=round(x*ow); top=round(y*oh)
    if left+pw>ow or top+ph>oh: raise ValueError('source bbox rounding outside original')
    parent,(a,b,c,d)=_resize_local_footprint(source,(source_left,source_top),image.size,(pw,ph))
    return dict(identity=index.get('_inventory_identity',rec.get('physical_sheet_id',rec['original_sha256'])),bbox=[left+a,top+b,left+c,top+d],
                footprint_rule=FOOTPRINT_RULE,
                crop_support_bbox=[int(v) for v in [*lo,*hi]],support_radius=radius,
                _mask=parent)


def _footprint_binding(footprint):
    """Compact, deterministic identity for a reserved physical source cut."""
    mask=np.asarray(footprint['_mask'])
    bbox=[int(v) for v in footprint['bbox']]
    return {'identity':str(footprint['identity']),'bbox':bbox,
            'mask_shape':list(mask.shape),'mask_sha256':_array_hash(mask),
            'occupied_pixels':int(np.count_nonzero(mask))}


def _locked_footprint_summary(locked):
    """Stable summary used to invalidate proposal caches when locks move."""
    return [dict(piece_id=str(key),**_footprint_binding(candidate['footprint']))
            for key,candidate in sorted(locked.items(),key=lambda row:str(row[0]))]


def footprints_overlap(first, second):
    if first['identity']!=second['identity']: return False
    a,b,c,d=first['bbox']; e,f,g,h=second['bbox']; x0,y0,x1,y1=max(a,e),max(b,f),min(c,g),min(d,h)
    if x1<=x0 or y1<=y0: return False
    return bool(np.any(first['_mask'][y0-b:y1-b,x0-a:x1-a]&second['_mask'][y0-f:y1-f,x0-e:x1-e]))


def footprint_overlap_fraction(first, second):
    if first['identity']!=second['identity']:return 0.
    a,b,c,d=first['bbox'];e,f,g,h=second['bbox'];x0,y0,x1,y1=max(a,e),max(b,f),min(c,g),min(d,h)
    if x1<=x0 or y1<=y0:return 0.
    common=np.count_nonzero(first['_mask'][y0-b:y1-b,x0-a:x1-a]&second['_mask'][y0-f:y1-f,x0-e:x1-e])
    return float(common/max(1,min(np.count_nonzero(first['_mask']),np.count_nonzero(second['_mask']))))


def _range_penalty(value, limits):
    if limits is None or value is None: return 0.
    lo,hi=limits
    if lo<=value<=hi:return 0.
    return min(abs(value-lo),abs(value-hi))/max(hi-lo,1.)


# A soft ranking cost, independent of the hard limits on source colour changes.
COLOUR_ERROR_PER_POINT = 30.
DEFAULT_SCALES = (1., 1.5, 2., 3.)


def _photo_colour(graded, visible, fit, radius):
    """Measure stray ink on visible paper, including islands outside the core."""
    # Partial grades deliberately preserve more of the original palette.
    lab = cv2.cvtColor(np.asarray(graded), cv2.COLOR_RGB2LAB)
    delta = lab[visible, 1:].astype('float32') - np.asarray(fit['intended_lab8'][1:], 'float32')
    stray = np.zeros(visible.shape, dtype=np.uint8)
    stray[visible] = (delta*delta).sum(axis=1) > radius**2
    total = int(stray.sum())
    largest = 0
    if total:
        _, _, stats, _ = cv2.connectedComponentsWithStats(stray, connectivity=8)
        largest = int(stats[1:, cv2.CC_STAT_AREA].max())
    area = int(visible.sum())
    light = lab[:,:,0].astype('float32')
    extreme = visible & (np.abs(light-np.median(light[visible]))>60)
    island = 0
    if extreme.any():
        parts = cv2.connectedComponentsWithStats(extreme.astype('uint8'), connectivity=8)[2]
        island = int(parts[1:,cv2.CC_STAT_AREA].max())
    # Never mistake a single stray pixel on a very small cut for a large mark.
    chroma = max(largest/max(4., .05*area), total/max(8., .14*area))
    risk = max(fit['delta_e76']/10., chroma*fit['requested_strength'])
    return dict(photo_colour_risk=risk, off_palette_fraction=total/area,
                largest_lightness_island=island/area if island>=4 else 0.,
                largest_off_palette_fraction=largest/area, photo_chroma_radius=radius)


def _photo_scales(entry, shape, visible_area):
    """Extend small cuts on large originals, with bounded filter/footprint work."""
    h, w = shape
    # Stop once the visible paper samples about 0.4% of its original. This
    # limits exploration only; no minimum area is imposed on a selection.
    fraction = _photo_fraction(entry, visible_area, 1.)
    scales = list(DEFAULT_SCALES)
    for scale in (4., 6., 8., 12.):
        if scales[-1]**2 * fraction >= .004 or (w+6)*(h+6)*scale**2 > 800_000:
            break
        scales.append(scale)
    return scales


def _photo_fraction(entry, visible_area, scale):
    _, _, w, h = entry['source']['source_bbox']
    cw, ch = entry['effective_size']
    return float(visible_area * scale**2 * w * h / (cw * ch))


def _photo_bonus(features, report, fraction, error):
    """Reward readable structure surviving grading, with diminishing returns."""
    # Scale alone, a smooth gradient alone, or isolated high-frequency noise
    # must not win. Saturate the benefit before strong edges dominate the host.
    structure = min(1., features['structure_contrast']/9., report['graded_luma_std']/10.)
    detail = min(1., report['graded_highpass_mean']/3.)
    context = min(1., math.sqrt(fraction/.0025))
    coherence = 1./max(1., features['fine_to_structure_ratio'])
    fit = max(0., 1.-error/12.)
    return .65 * structure * math.sqrt(detail*context) * coherence * fit


def _delta_e76(delta_lab8):
    return math.hypot(float(delta_lab8[0])*100/255, *delta_lab8[1:])


def grade_fit(profile, diagnostics, goal=None):
    """Compare actual ink with the requested partial grade, in CIE Lab units."""
    if goal is None:
        # A lock carries its own intent, independent of later group defaults.
        target=profile['grading_target']
        intent=target['intent']
        goal=(intent.get('lab',intent.get('target_lab')) if target['mode']=='palette_median'
              else target['reference_lab_median'])
    applied=profile.get('grading_strength',1.)
    requested=profile.get('requested_grading_strength',applied)
    raw=np.asarray(diagnostics['raw_lab_median'],dtype=float)
    intended=raw+requested*(np.asarray(goal)-raw)
    actual=diagnostics['graded_lab_median']
    delta=actual-intended
    return dict(requested_strength=requested, applied_strength=applied, limited=applied<requested,
                intended_lab8=intended.tolist(), actual_lab8=actual,
                lightness_error=float(delta[0])*100/255, ab_error=math.hypot(*delta[1:]),
                delta_e76=_delta_e76(delta))


def incompatible_grade_ids(selected):
    """Check recorded measurements without unlocking or recolouring approved pixels."""
    invalid=[]
    for key,row in selected.items():
        diag=row['grading_diagnostics']
        if grade_shift_ratio(np.subtract(diag['graded_lab_median'],diag['raw_lab_median']))>1.:
            invalid.append(str(key))
    return sorted(invalid)


def check_recorded_grades(selected):
    invalid=incompatible_grade_ids(selected)
    if invalid:
        raise ValueError('Recorded cuts exceed automatic grading limits. Unlock and refit only these '
                         'pieces in a new search, keeping the other reservations: '+', '.join(invalid))


def _candidate_score(features, role, target):
    # A quiet role has a finite variation band; it never minimizes variance.
    kind=role.get('texture_class','any')
    ranges={'quiet':([1.,20.],[.25,5.]),'printed':([7.,45.],[1.5,12.]),
            'textile':([5.,55.],[1.,15.]),'photo':([4.,65.],[.6,18.]),
            'any':([1.,70.],[.25,20.])}
    std,hp=ranges.get(kind,ranges['any'])
    penalties=2*_range_penalty(features['luma_std'],role.get('luma_std_range',std))
    penalties+=2*_range_penalty(features['highpass_mean'],role.get('highpass_range',hp))
    penalties+=2*_range_penalty(features['motif_px'],role.get('motif_px_range'))
    # Whole veins/print forms and fine grain are separate signals. These are
    # optional, role-specific rankings, never an automatic clarity approval.
    penalties+=2*_range_penalty(features.get('structure_contrast'),role.get('structure_contrast_range'))
    if role.get('fine_to_structure_max') is not None:
        ceiling=float(role['fine_to_structure_max'])
        if ceiling<=0:raise ValueError('fine_to_structure_max must be positive')
        penalties+=max(0.,features.get('fine_to_structure_ratio',0.)/ceiling-1.)
    if role.get('chroma_std_max') is not None:
        penalties+=2*max(0,max(features['chroma_std'])-role['chroma_std_max'])/max(role['chroma_std_max'],1)
    if features['motif_px'] is None and role.get('motif_px_range'): penalties+=2
    delta=np.abs(np.asarray(features['lab_median'])-np.asarray(target))
    penalties+=float(delta[0]/70+np.linalg.norm(delta[1:])/90)
    if role.get('max_mark_fraction') is not None:
        penalties+=4*max(0.,features['largest_mark_fraction']/max(float(role['max_mark_fraction']),.001)-1.)
    direction=role.get('direction_degrees')
    if direction is not None:
        delta=abs((features['direction_degrees']-direction+90)%180-90)
        penalties+=features['direction_coherence']*delta/90
    return -float(penalties)


def _translation_grid(entry, low, high, start, stop, margin, cfg, role):
    """Keep the global grid and add a bounded grid inside valid material islands.

    These are search proposals only. A component's bounding box does not prove
    that a rotated cut fits its shape; the exact filter-support and occupancy
    checks remain mandatory. Private component statistics never enter a frozen
    material contract or alter any previously selected source transform.
    """
    nx=min(cfg.get('grid_steps',12),max(1,int((stop[0]-start[0])/12)+1))
    ny=min(cfg.get('grid_steps',12),max(1,int((stop[1]-start[1])/12)+1))
    positions=[(float(x),float(y),-1) for y in np.linspace(start[1],stop[1],ny)
               for x in np.linspace(start[0],stop[0],nx)]
    if (cfg.get('clarity_policy')!='coherent-features-v1' or
            not role.get('valid_component_grid',cfg.get('valid_component_grid',True)) or
            entry.get('_valid') is None):
        return positions
    # Hard ceilings keep work finite even for a noisy mask with many islands.
    steps=min(17,max(1,int(role.get('component_grid_steps',cfg.get('component_grid_steps',5)))))
    limit=min(4096,max(0,int(role.get('max_component_translations',cfg.get('max_component_translations',256)))))
    max_components=min(256,max(0,int(role.get('max_valid_components',cfg.get('max_valid_components',64)))))
    if not limit or not max_components:return positions
    if '_valid_components' not in entry:
        _,_,stats,_=cv2.connectedComponentsWithStats(np.uint8(entry['_valid']),8)
        entry['_valid_components']=stats[1:]
    components=[]
    before,after=margin
    for label,(left,top,width,height,area) in enumerate(entry['_valid_components']):
        local_start=np.maximum(start,np.array([left,top])+before-low)
        local_stop=np.minimum(stop,np.array([left+width,top+height])-after-high)
        if (local_stop<local_start).any():continue
        components.append((int(area),label,local_start,local_stop))
    components.sort(key=lambda row:(-row[0],row[1]))
    grids=[]
    for _,label,lo,hi in components[:max_components]:
        # Center first; then spread out symmetrically. A one-position grid must
        # sample the island interior, not np.linspace's lower boundary.
        axes=[np.array([(a+b)/2]) if steps==1 or b-a<1e-6 else np.linspace(a,b,steps)
              for a,b in zip(lo,hi)]
        grid=[(float(x),float(y),label) for y in axes[1] for x in axes[0]]
        mid=(lo+hi)/2; extent=np.maximum(hi-lo,1.)
        grid.sort(key=lambda p:(((np.array(p[:2])-mid)/extent)**2).sum())
        grids.append(grid)
    seen={(round(x,6),round(y,6)) for x,y,_ in positions}; added=0
    # Round robin prevents one large leaf from using every local proposal.
    for rank in range(max((len(grid) for grid in grids),default=0)):
        for grid in grids:
            if rank>=len(grid):continue
            x,y,label=grid[rank]; key=(round(x,6),round(y,6))
            if key in seen:continue
            seen.add(key);positions.append((x,y,label));added+=1
            if added>=limit:return positions
    return positions


def _stock_position(entry, point):
    """Map effective crop coordinates into the shared physical original."""
    width,height=entry['_inventory_size'];x,y,w,h=entry['source']['source_bbox']
    ew,eh=entry['effective_size']
    return (x*width+float(point[0])*w*width/ew,
            y*height+float(point[1])*h*height/eh)


def _stock_bucket(entry, point, reservation=None):
    x,y=point;width,height=entry['_inventory_size']
    tier=2
    if reservation and reservation.get('identity')==entry['_inventory_identity']:
        for number,field in enumerate(('priority_regions','shared_backup_regions')):
            if any(a<=x<c and b<=y<d for a,b,c,d in reservation.get(field,[])):
                tier=number;break
    return (tier,entry['_inventory_identity'],min(5,max(0,int(6*x/width))),min(5,max(0,int(6*y/height))))


def _spatial_round_robin(buckets, phase):
    """Visit distinct original positions before revisiting a preferred patch.

    Rotating each tier by a stable piece phase gives repeated leaves different
    starting positions.  Soft reservations only order proposals: every tier
    remains reachable and physical validity is still checked on exact cuts.
    """
    groups={}
    for key,rows in buckets.items():groups.setdefault(key[0],[]).append(key)
    tiers=[]
    for tier in sorted(groups):
        keys=sorted(groups[tier]);offset=int(phase)%len(keys)
        tiers.append(keys[offset:]+keys[:offset])
    # Interleave tiers so a finite exact-evaluation budget cannot accidentally
    # turn a large preferred area into a hard exclusion of the backup stock.
    keys=[group[i] for i in range(max((len(group) for group in tiers),default=0))
          for group in tiers if i<len(group)]
    return [buckets[key][rank] for rank in range(max((len(v) for v in buckets.values()),default=0))
            for key in keys if rank<len(buckets[key])]


def _proposal_schedule(proposals, source_index, center, reservation, phase):
    buckets={}
    for proposal in proposals:
        _,crop,scale,angle,x,y,linear,component=proposal
        entry=source_index[crop]
        point=_stock_position(entry,linear@center+[x,y])
        location=_stock_bucket(entry,point,reservation)
        # Per-scale and valid-island alternatives remain represented, while
        # source crop aliases share one physical position bucket.
        buckets.setdefault((*location,scale,component),[]).append(proposal)
    return _spatial_round_robin(buckets,phase)


def _candidate_schedule(candidates, source_index, reservation, phase):
    buckets={}
    for candidate in candidates:
        entry=source_index[candidate['source_crop_id']]
        a,b,c,d=candidate['footprint']['bbox']
        key=_stock_bucket(entry,((a+c)/2,(b+d)/2),reservation)
        buckets.setdefault(key,[]).append(candidate)
    return _spatial_round_robin(buckets,phase)


def grading_intent(role):
    """Validate current intent even when its computed candidate can be reused."""
    intent=copy.deepcopy(role.get('grading_target',{'mode':'reference_distribution'}))
    if not isinstance(intent,dict):raise ValueError('grading_target must be an object')
    mode=intent.get('mode','reference_distribution')
    if mode not in ('reference_distribution','palette_median'):raise ValueError('unknown grading_target mode')
    median=None;contrast=None
    if mode=='palette_median':
        median=np.asarray(intent.get('lab',intent.get('target_lab')),dtype='float32')
        if median.shape!=(3,) or not np.isfinite(median).all() or np.any((median<0)|(median>255)):
            raise ValueError('palette_median lab must contain three finite Lab values in 0..255')
        if not isinstance(intent.get('reason'),str) or not intent['reason'].strip():
            raise ValueError('palette_median artistic override requires a reason')
        contrast=intent.get('contrast_policy',intent.get('contrast_mode','preserve_source'))
        if contrast not in ('preserve_source','reference_distribution'):
            raise ValueError('palette_median contrast_policy must be preserve_source or reference_distribution')
    strength=intent.get('strength',1.)
    if isinstance(strength,bool) or not isinstance(strength,(int,float)) or not np.isfinite(strength) or not 0<=strength<=1:
        raise ValueError('grading_target strength must be a number within [0, 1]')
    if strength<1 and (not isinstance(intent.get('reason'),str) or not intent['reason'].strip()):
        raise ValueError('partial grading strength requires a reason')
    return intent,mode,median,contrast


def grading_targets(reference_rgb, core, role=None, grading_config=None, *, reference_exclusion=None):
    """Separate proposal colour from grading intent; preserve frozen v15 semantics.

    A v16 palette median has no implied luminance spread. Reference samples are
    taken only from the visible interior minus observed guide and AA pixels.
    No fallback may silently put rejected guide pixels back into that sample.
    """
    role=role or {};cfg=copy.deepcopy(grading_config or {})
    rgb=np.asarray(reference_rgb,dtype=np.uint8);interior=np.asarray(core)>0
    lab=cv2.cvtColor(rgb,cv2.COLOR_RGB2LAB).astype('float32')
    if cfg.get('grading_semantics_version',1)==1:
        target=np.asarray(role.get('target_lab',np.median(lab[interior],axis=0)),dtype='float32')
        samples=lab[interior] if 'target_lab' not in role else np.tile(target,(max(1,int(interior.sum())),1))
        return target,samples,cfg,{'mode':'legacy-v15','reference_sample_pixels':int(interior.sum())}
    if cfg.get('grading_semantics_version')!=2:
        raise ValueError('unknown grading_semantics_version')
    exclusion=np.zeros(interior.shape,bool) if reference_exclusion is None else np.asarray(reference_exclusion)>0
    if exclusion.shape!=interior.shape:raise ValueError('reference exclusion dimensions differ from visible interior')
    clean=interior&~exclusion
    intent,mode,median,contrast=grading_intent(role)
    if not clean.any() and not (mode=='palette_median' and contrast=='preserve_source'):
        raise ValueError('no clean reference interior remains after guide exclusion; use a reviewed explicit palette median or revise geometry/reference')
    samples=lab[clean];reference_median=np.median(samples,axis=0) if clean.any() else None
    ranking_default=reference_median if reference_median is not None else median
    target=np.asarray(role.get('selection_target_lab',role.get('target_lab',ranking_default)),dtype='float32')
    if target.shape!=(3,) or not np.isfinite(target).all() or np.any((target<0)|(target>255)):
        raise ValueError('selection_target_lab must contain three finite Lab values in 0..255')
    cfg.pop('luminance_contrast_mode',None)
    cfg['grading_strength']=float(intent.get('strength',1.))
    if mode=='reference_distribution':
        cfg['luminance_contrast_mode']='target_distribution'
    elif mode=='palette_median':
        if contrast=='preserve_source':
            samples=median.reshape(1,3);cfg['luminance_contrast_mode']='preserve_source'
        elif contrast=='reference_distribution':
            samples=samples-reference_median+median;cfg['luminance_contrast_mode']='target_distribution'
    return target,samples,cfg,dict(mode=mode,intent=intent,
                                 reference_lab_median=reference_median.tolist() if reference_median is not None else None,
                                 reference_sample_pixels=int(clean.sum()),excluded_interior_pixels=int((interior&exclusion).sum()),
                                 reference_sample_fallback='Explicit palette median; preserve source contrast, no reference pixels sampled.' if not clean.any() else None)


class SearchReference:
    """Command-local RGB pixels and lazy full-canvas guide exclusions.

    Keep detection global so antialiased lines retain anchors outside a piece's
    box. Cache by guide specification, never across search commands or images.
    """
    def __init__(self, reference):
        if isinstance(reference, Image.Image):
            self.rgb=np.asarray(reference if reference.mode=='RGB' else reference.convert('RGB'))
        else:
            self.rgb=np.array(reference,copy=True)
        if self.rgb.ndim!=3 or self.rgb.shape[2]!=3:
            raise ValueError('search reference must be full-canvas RGB')
        self.rgb.setflags(write=False)
        self._exclusions={}
        self.ownership_changes=None

    def changed_region(self,box):
        if self.ownership_changes is not None:
            a,b,c,d = box
            changed = self.ownership_changes[b:d,a:c]
            if changed.any():
                return changed

    def exclusion(self, grading_config):
        spec=grading_config.get('guide_spec')
        if grading_config.get('grading_semantics_version')!=2 or not spec:
            return None
        key=json.dumps(spec,sort_keys=True)
        if key not in self._exclusions:
            from guide_spec import guide_lines
            mask=cv2.dilate(np.uint8(guide_lines(self.rgb,spec)),np.ones((3,3),np.uint8))>0
            mask.setflags(write=False)
            self._exclusions[key]=mask
        return self._exclusions[key]


def local_target(visible, box, reference, role, grade_cfg):
    """Use identical guide exclusions and ownership changes for both passes."""
    core=cv2.erode(np.uint8(visible),disk(grade_cfg.get('interior_erode_px',2)))>0
    if core.sum()<grade_cfg.get('min_core_pixels',20):core=visible
    reference=reference if isinstance(reference,SearchReference) else SearchReference(reference)
    a,b,c,d=box;target_rgb=reference.rgb[b:d,a:c]
    exclusion=reference.exclusion(grade_cfg)
    if exclusion is not None:exclusion=exclusion[b:d,a:c]
    changed=reference.changed_region(box)
    if changed is not None:
        exclusion=changed if exclusion is None else (exclusion | changed)
    return core, target_rgb, *grading_targets(target_rgb,core,role,grade_cfg,reference_exclusion=exclusion)


@timed('materials.candidates')
def search_candidates(piece, cut, visible, box, reference, source_index, role=None,
                      final_scale=1., limit=12, locked_footprints=(), config=None, diagnostics=None,
                      grading_config=None, reservation=None, piece_phase=0, positions=None, *, _frame_trial=False):
    """Search deterministic translation/rotation/scale proposals, then exact cuts.

    Native pixel checks and exact conservative reservations are hard filters.
    Appearance statistics only rank; an Agent still reviews all retained cuts.
    """
    stats=diagnostics if diagnostics is not None else {}
    stats.update(native_resolution_rejections=0,shape_fit_rejections=0,grading_rejections=0,role_rejections=0,physical_rejections=0,locked_conflicts=0,
                 global_translation_count=0,component_translation_count=0)
    role=role or {}; cfg=config or {}; grade_cfg=grading_config or {}; key=str(piece['id']); cut=np.asarray(cut)>0; visible=np.asarray(visible)>0
    sampling=piece.get('sampling_algorithm',cfg.get('sampling_algorithm','bicubic-v1'))
    # Validate even when no source proposal fits, rather than silently return
    # NO_CANDIDATES for a misspelled sampler.
    sampling_support_radius([1,0,0,0,1,0],sampling)
    if cfg.get('clarity_policy')=='coherent-features-v1' and role.get('texture_class')=='photo':
        role={'structure_contrast_range':[2.,65.],'fine_to_structure_max':1.5,**role}
    if cut.shape!=visible.shape or not cut.any() or not visible.any(): raise ValueError('invalid cut/visible masks')
    from material_framing import validate, trials, excluded
    if not _frame_trial:
        validate(role)
    if 'frames' in role and not _frame_trial:
        if positions is not None:
            raise ValueError('cannot substitute arbitrary positions for Agent frames')
        return trials(piece, cut, visible, box, reference, source_index, role, cfg, grade_cfg,
                      stats, final_scale, locked_footprints, limit)
    if role.get('texture_class')=='photo' and positions is None:
        from photo_layout import Job, arrange
        job = Job(piece, cut, visible, box, reference, role, cfg, grade_cfg, stats,
                  limit, final_scale, piece_phase, important=True, reservation=reservation)
        return arrange({key:job}, source_index, locks=locked_footprints)[key]
    core,target_rgb,target,target_samples,fit_grade_cfg,target_report=local_target(
        visible, box, reference, role, grade_cfg)
    a,b,c,d=box
    geometry_binding = dict(box=list(box), cut=_array_hash(cut), visible=_array_hash(visible),
                            reference=_array_hash(target_rgb), sampling=sampling)
    grade_goal=np.median(target_samples,axis=0)
    requested=fit_grade_cfg.get('grading_strength',1.)
    ys,xs=np.where(cut); cut_points=np.c_[xs+.5,ys+.5]
    cy,cx=np.where(core); stride=max(1,len(cx)//800); sample=np.c_[cx[::stride]+.5,cy[::stride]+.5]
    proposals=[]; source_ids=role.get('source_crop_ids',list(source_index))
    from material_groups import windows, motif_translations, coverage
    marked = windows(role)
    if marked:
        center = sample[np.argmin(np.linalg.norm(sample-sample.mean(axis=0), axis=1))]
    photo = role.get('texture_class') == 'photo'
    if photo:
        spread = np.linalg.norm(target_samples[:, 1:] - grade_goal[1:], axis=1)
        # A genuinely multicoloured reference allows more variation than a flat one.
        chroma_radius = max(18., float(np.percentile(spread, 95)) + 6.)
    visible_area = int(visible.sum())
    schedule_center = (cut_points.min(0)+cut_points.max(0))/2
    # Explicit calls from packing must test only the requested transform.
    # A photographic role's colour scouts are starting points, not locks.
    positions = role.get('candidate_positions') if positions is None else positions
    configured = role.get('sampling_scales', cfg.get('scales'))
    scales_by_crop = {}
    for crop_id in source_ids:
        if crop_id not in source_index: raise ValueError(f'unknown source crop: {crop_id}')
        scales = configured if configured is not None else (
            _photo_scales(source_index[crop_id], cut.shape, visible_area)
            if photo and sampling=='area-lanczos-v1' else DEFAULT_SCALES)
        if not scales or any(not math.isfinite(s) or s<=0 for s in scales):
            raise ValueError('sampling_scales must contain finite positive values')
        scales_by_crop[crop_id] = scales
    if positions is not None:
        angles = cfg.get('rotations', [0., -20., 20., 90.])
        if not isinstance(positions, list) or len(positions) > 256:
            raise ValueError('candidate positions must be a bounded list')
        for hint in positions:
            if (not isinstance(hint, dict) or hint.get('source_crop_id') not in source_ids or
                    any(not isinstance(hint.get(k), (int, float)) or not math.isfinite(hint[k])
                        for k in ('scale', 'rotation_degrees', 'x', 'y')) or
                    hint['scale'] not in scales_by_crop[hint['source_crop_id']] or hint['rotation_degrees'] not in angles):
                raise ValueError('candidate position violates allowed source, scale or rotation')
    for crop_id, scales in scales_by_crop.items():
        entry=source_index[crop_id]; arr=entry['_rgb']; sh,sw=arr.shape[:2]
        for scale in scales:
            for angle in cfg.get('rotations',[0.,-20.,20.,90.]):
                if positions is not None and not any(
                        r['source_crop_id']==crop_id and r['scale']==scale and
                        r['rotation_degrees']==angle for r in positions):
                    continue
                rad=math.radians(angle); linear=scale*np.array([[math.cos(rad),-math.sin(rad)],[math.sin(rad),math.cos(rad)]])
                m=np.c_[linear,np.zeros(2)]
                if native_density(entry,m,max(1.,final_scale))<1.-1e-6:
                    stats['native_resolution_rejections']+=1;continue
                points=cut_points@linear.T-.5; low=points.min(0); high=points.max(0)
                if sampling=='area-lanczos-v1' and scale>1.+1e-6:
                    support=sampling_support_radius(m,sampling)
                    start=support+1-low; stop=np.array([sw-support-2,sh-support-2])-high
                    margin=(support+1,support+2)
                else:
                    start=3-low; stop=np.array([sw-4,sh-4])-high
                    margin=(3,4)
                if not _frame_trial and (stop<start).any():
                    stats['shape_fit_rejections']+=1;continue
                transformed=sample@linear.T-.5
                translations = [(v['x'],v['y'],-1) for v in positions or ()
                                if v['source_crop_id']==crop_id and v['rotation_degrees']==angle and v['scale']==scale]
                if positions is None:
                    translations.extend(_translation_grid(entry,low,high,start,stop,margin,cfg,role))
                    if marked:
                        translations.extend(motif_translations(marked, crop_id, [sw, sh], center, linear))
                for x,y,component in translations:
                    if _frame_trial:
                        # The grid's conservative margin can reject legal edge placements.
                        # Use the sampler's actual support, then validate the full footprint below.
                        bounds = sampling_support_bbox(cut, np.c_[linear, [x,y]], sampling)
                        if min(bounds[:2]) < 0 or bounds[2] > sw or bounds[3] > sh:
                            stats['shape_fit_rejections'] += 1
                            continue
                    elif (np.array([x,y]) < start).any() or (np.array([x,y]) > stop).any():
                        stats['shape_fit_rejections'] += 1
                        continue
                    stats['global_translation_count' if component<0 else 'component_translation_count']+=1
                    xy=np.rint(transformed+[x,y]).astype(int)
                    if entry.get('_valid') is not None and not entry['_valid'][xy[:,1],xy[:,0]].all():continue
                    if _frame_trial or (photo and positions is not None):
                        proposals.append((0.,crop_id,scale,angle,x,y,linear,component))
                        continue
                    values=arr[xy[:,1],xy[:,0]]; lab=cv2.cvtColor(values[None],cv2.COLOR_RGB2LAB)[0]
                    med=np.median(lab,axis=0); std=float(lab[:,0].std())
                    target_std=role.get('luma_std_range',[7,45] if role.get('texture_class')=='printed' else [1,70])
                    detail=float(entry['_highpass'][xy[:,1],xy[:,0]].mean())
                    if role.get('chroma_std_max') is not None and max(np.std(lab[:,1:].astype(float),axis=0))>role['chroma_std_max']:continue
                    hp_range=role.get('highpass_range',[1.5,12.] if role.get('texture_class')=='printed' else [.25,20.])
                    preliminary=-float(np.abs(med[0]-target[0])/70+np.linalg.norm(med[1:]-target[1:])/90+2*_range_penalty(std,target_std)+2*_range_penalty(detail,hp_range))
                    # Estimate only the unreachable part before the exact sampling budget.
                    delta=grade_goal-med
                    missed=requested-bounded_strength(requested,delta)
                    preliminary-=missed*_delta_e76(delta)/COLOUR_ERROR_PER_POINT
                    proposals.append((preliminary,crop_id,scale,angle,x,y,linear,component))
    proposals.sort(key=lambda p:(-p[0],p[1],p[3],p[4],p[5]))
    if cfg.get('clarity_policy')=='coherent-features-v1':
        # Source-space high-pass scores cannot predict the appearance after
        # minification. Reserve exact evaluations for each physical scale and
        # valid island, including the global grid for cuts spanning islands.
        proposals=_proposal_schedule(proposals,source_index,schedule_center,reservation,piece_phase)
    if marked and positions is None:
        # Share the exact evaluation budget with the ordinary, diverse grid.
        quota = max(1, cfg.get('max_exact_proposals', 256)//3)
        special = sorted((r for r in proposals if r[-1] < -1), key=lambda r: -r[0])
        ordinary = [r for r in proposals if r[-1] >= -1]
        proposals = special[:quota] + ordinary + special[quota:]
    # Retain spatially diverse candidates before costly exact footprint building.
    retained=[]; checked=0; examined=[]
    budget = cfg.get('max_exact_proposals',256)
    for _,crop_id,scale,angle,x,y,linear,_ in proposals:
        if checked>=budget:break
        if any(crop_id==p[0] and abs(scale-p[1])<.15 and abs(angle-p[2])<15 and np.linalg.norm(np.array([x,y])-p[3])<max(8,min(cut.shape)*scale*.35) for p in examined):continue
        examined.append((crop_id,scale,angle,np.array([x,y])));checked+=1
        entry=source_index[crop_id]; m=np.c_[linear,[x,y]]
        # Canonicalize through the public canvas affine before sampling. Small
        # floating-point cancellation otherwise changes a few bicubic pixels
        # when the renderer converts this global transform back to local space.
        global_m=m.copy();global_m[:,2]-=linear@np.array([a,b])
        m=global_m.copy();m[:,2]+=linear@np.array([a,b])
        raw=sample_source(entry['_image'],(cut.shape[1],cut.shape[0]),m.ravel(),sampling)
        features=texture_features(np.asarray(raw),core)
        if role.get('chroma_std_max') is not None and max(features['chroma_std'])>role['chroma_std_max']:
            stats['role_rejections']+=1;continue
        # Reject insufficient texture in this sampled raw cut before fitting
        # its grade. Other cuts/scales from the same source remain eligible.
        if role.get('texture_class')=='printed' and (features['luma_std']<role.get('luma_std_range',[7,45])[0] or features['highpass_mean']<role.get('highpass_range',[1.5,12])[0]):
            stats['role_rejections']+=1;continue
        cap=min(1.,grade_cfg.get('family_chroma_caps',{}).get(piece['material_family'],1.))
        profile=bounded_grade_profile(cv2.cvtColor(np.asarray(raw),cv2.COLOR_RGB2LAB)[core],
                                      target_samples,fit_grade_cfg,chroma_cap=cap)
        if grade_cfg.get('grading_semantics_version')==2:
            profile['grading_semantics_version']=2
            profile['grading_target']=copy.deepcopy(target_report)
        graded=apply_grade(raw,profile); grade_report=grade_diagnostics(raw,graded,core,profile,grade_cfg)
        if grade_report['issues']:
            stats['grading_rejections']+=1;continue
        # Replace the estimate with the measured result, including RGB quantization.
        fit=grade_fit(profile,grade_report,grade_goal)
        score=_candidate_score(features,role,target)-fit['delta_e76']/COLOUR_ERROR_PER_POINT
        if photo:
            fraction = _photo_fraction(entry, visible_area, scale)
            colour = _photo_colour(graded, visible, fit, chroma_radius)
            features.update(colour)
            risk = colour['photo_colour_risk']
            bonus = _photo_bonus(features, grade_report, fraction, fit['delta_e76'])
            if risk > 1.:
                bonus = 0.
            features.update(visible_source_fraction=fraction, photo_bonus=bonus)
            # Diminishing returns for context and detail, no reward for an
            # isolated colour edge. Retain risky options for tight inventories.
            context = math.log(min(1., fraction/.0025))
            detail = min(3., grade_report['graded_highpass_mean'])
            score += bonus - max(0.,risk-1.) - .02*fit['delta_e76']
            if risk <= 1.:
                score += .25*(context + detail)
        try:foot=conservative_footprint(entry,cut,m,sampling)
        except ValueError:
            stats['physical_rejections']+=1;continue
        if excluded(role.get('avoid_windows', ()), source_index, foot):
            stats['avoid_rejections'] = stats.get('avoid_rejections', 0) + 1
            continue
        source = entry['source']
        binding = dict(geometry_binding, piece=key, source_crop=crop_id,
                       original=source['original_sha256'], effective=entry['_effective_sha256'],
                       inventory=foot['identity'], source_bbox=source['source_bbox'],
                       footprint_bbox=foot['bbox'],
                       canvas_affine=global_m.ravel().tolist(), local_affine=m.ravel().tolist(),
                       grade=profile)
        fingerprint = hashlib.sha256(json.dumps(binding, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        candidate=dict(id=f'{key}-{fingerprint[:24]}',piece_id=key,score=score,source_crop_id=crop_id,
                       source_from_canvas_affine=global_m.ravel().tolist(),source_from_local_affine=m.ravel().tolist(),
                       grading_group=piece.get('grading_group') or f"{piece['material_family']}-{key}",
                       native_source_pixels_per_final_pixel=native_density(entry,m,final_scale),
                       native_source_pixels_per_preview_pixel=native_density(entry,m,1.),
                       sampling_algorithm=sampling,source_resolution=entry['source_resolution'],
                       valid_mask=entry.get('valid_mask'),
                       native_sample_bbox=foot['bbox'],
                       rotation_degrees=angle,scale=scale,features=features,grading_profile=profile,
                       grading_diagnostics=grade_report,grade_fit=fit,grading_config=copy.deepcopy(grade_cfg),
                       role=copy.deepcopy(role),footprint=foot,_raw=raw,_graded=graded,
                       _reference=Image.fromarray(target_rgb),_visible=visible)
        if marked:
            candidate.update(coverage(marked, crop_id, entry['_image'].size, m, visible))
            if photo and risk <= 1.:
                candidate['score'] += 2.5 * candidate['motif_coverage']
        retained.append(candidate)
    def quality(row):
        risk = row['features'].get('photo_colour_risk', 0.)
        return (max(0., risk-1.), -row['score'], row['source_crop_id'])
    retained.sort(key=quality)
    source_choices = []
    if grade_cfg.get('grading_semantics_version')==2:
        # Keep an actual choice of material, not twelve near-ties from one
        # statistically convenient source. Preferences reserve proposals, never
        # approve a crop or create extra physical stock.
        preferred=set(role.get('preferred_source_crop_ids',[]))
        representatives={}
        for candidate in retained:
            representatives.setdefault(candidate['source_crop_id'],candidate)
        source_choices=sorted(representatives.values(),key=lambda row:(row['source_crop_id'] not in preferred,-row['score'],row['source_crop_id']))
        first_ids={row['id'] for row in source_choices}
        retained=source_choices+[row for row in retained if row['id'] not in first_ids]
    if cfg.get('clarity_policy')=='coherent-features-v1':
        retained=_candidate_schedule(retained,source_index,reservation,piece_phase)
    if marked and retained:
        best = max(retained, key=lambda r: (r['motif_coverage'], r['score']))
        ordinary = max(retained, key=lambda r: (r['motif_coverage'] == 0, r['score']))
        first = [best] if best['id'] == ordinary['id'] else [best, ordinary]
        retained = first + [r for r in retained if r['id'] not in {v['id'] for v in first}]
    diverse=[]
    for candidate in retained:
        # Different crop IDs of the same original do not count as distinct stock.
        foot=candidate['footprint']
        if any(footprints_overlap(foot,l) for l in locked_footprints):
            stats['locked_conflicts']+=1;continue
        if cfg.get('clarity_policy')=='coherent-features-v1' and any(
                footprint_overlap_fraction(foot,p['footprint'])>.45 for p in diverse):continue
        if any(foot['identity']==p['footprint']['identity'] and footprints_overlap(foot,p['footprint']) and
               abs(candidate['rotation_degrees']-p['rotation_degrees'])<30 and abs(candidate['scale']-p['scale'])<.3 for p in diverse):continue
        diverse.append(candidate)
        if len(diverse)>=limit:break
    if photo:
        stats['colour_safe_count'] = sum(c['features']['photo_colour_risk'] <= 1. for c in diverse)
    if grade_cfg.get('grading_semantics_version')==2:
        diverse.sort(key=quality)
        stats['retained_source_count']=len({row['source_crop_id'] for row in diverse})
    stats.update(proposal_count=len(proposals),exact_proposals_checked=checked,retained_count=len(diverse))
    return diverse


class _AllocationExpired(Exception):
    pass


def _deadline_overlap(first, second, deadline):
    if time.monotonic() >= deadline:
        raise _AllocationExpired
    return footprints_overlap(first, second)


def _allocate_forward_checking(pool, order, locked, seconds=15., node_limit=30000):
    """Bounded fallback on the same retained cuts, using exact source collisions."""
    started=time.monotonic();deadline=started+seconds;nodes=0;cache={}
    choices=[pool[key] for key in order];count=len(order)
    def expired():return time.monotonic()>=deadline
    def bits(mask):
        while mask:
            bit=mask&-mask;yield bit.bit_length()-1;mask^=bit
    def size(mask):return bin(mask).count('1')
    def result(selected,reason):
        return dict(selected=selected,algorithm='bounded-MRV-forward-checking-v1',nodes=nodes,
                    stop_reason=reason,seconds_budget=seconds,node_budget=node_limit,
                    elapsed_seconds=time.monotonic()-started)
    try:
        domains=[]
        for rows in choices:
            mask=0
            for a,candidate in enumerate(rows):
                if expired():return result({},'time_limit')
                if not any(_deadline_overlap(candidate['footprint'],v['footprint'],deadline) for v in locked.values()):mask|=1<<a
            domains.append(mask)
        # Iterative DFS avoids a Python recursion limit for finely divided subjects.
        stack=[(domains,{})]
        while stack:
            if expired():return result({},'time_limit')
            if nodes>=node_limit:return result({},'node_limit')
            dom,assigned=stack.pop();nodes+=1
            free=[i for i in range(count) if i not in assigned]
            if not free:
                selected=dict(locked);selected.update({order[i]:choices[i][a] for i,a in assigned.items()})
                values=list(selected.values())
                for i,c in enumerate(values):
                    if any(footprints_overlap(c['footprint'],v['footprint']) for v in values[:i]):
                        raise AssertionError('forward checking selected overlapping source cuts')
                return result(selected,'solved')
            if any(not dom[i] for i in free):continue
            i=min(free,key=lambda q:(size(dom[q]),q));variants=[]
            for a in bits(dom[i]):
                nd=dom.copy();remaining=0.;valid=True
                for j in free:
                    if j==i:continue
                    key=(i,a,j)
                    if key not in cache:
                        mask=0
                        for b,c in enumerate(choices[j]):
                            if expired():return result({},'time_limit')
                            if _deadline_overlap(choices[i][a]['footprint'],c['footprint'],deadline):mask|=1<<b
                        cache[key]=mask
                    nd[j]&=~cache[key]
                    if not nd[j]:valid=False;break
                    remaining+=math.log2(size(nd[j]))
                if valid:variants.append((-remaining,-float(choices[i][a]['score']),a,nd))
            # Preserve more options first, then prefer the higher material score.
            for _,__,a,nd in sorted(variants,key=lambda v:v[:3],reverse=True):
                child=assigned.copy();child[i]=a;stack.append((nd,child))
        return result({},'retained_candidates_exhausted')
    except _AllocationExpired:
        return result({},'time_limit')


def _allocate_candidate_component(candidates_by_piece, order, locked, beam_width, deadline, work):
    """The bounded beam for one connected physical-inventory component."""
    attempts=[]
    caps=(6,12,24) if any(len(candidates_by_piece[k])>12 for k in order) else (6,12)
    for cap in caps:
        beam=[(0.,dict(locked))]; failed=[]; pruned=0
        for key in order:
            if key in locked:continue
            next_beam=[]
            for score,selection in beam:
                for candidate in candidates_by_piece[key][:cap]:
                    if time.monotonic()>=deadline or work['used']>=work['limit']:
                        return dict(status='SEARCH_EXHAUSTED',selected={},attempts=attempts,
                            beam_width=beam_width,piece_order=order,
                            fallback=dict(stop_reason='time_limit' if time.monotonic()>=deadline else 'node_limit',nodes=0))
                    work['used']+=1
                    if any(_deadline_overlap(candidate['footprint'],other['footprint'],deadline) for other in selection.values()):continue
                    next_beam.append((score+candidate['score'],dict(selection,**{str(key):candidate})))
            if not next_beam:
                failed.append(str(key));beam=[];break
            next_beam.sort(key=lambda item:(-item[0],tuple(sorted((k,c['id']) for k,c in item[1].items()))))
            pruned+=max(0,len(next_beam)-beam_width)
            beam=next_beam[:beam_width]
        attempts.append(dict(candidate_cap=cap,failed_piece_ids=failed,complete=bool(beam),pruned_states=pruned))
        if beam:return dict(status='NEEDS_VISUAL_REVIEW',selected=beam[0][1],score=beam[0][0],attempts=attempts,beam_width=beam_width,piece_order=order)
    fallback=_allocate_forward_checking(candidates_by_piece,order,locked,
        seconds=max(0.,deadline-time.monotonic()),node_limit=max(0,work['limit']-work['used']))
    work['used']+=fallback['nodes']
    chosen=fallback.pop('selected')
    if chosen:
        return dict(status='NEEDS_VISUAL_REVIEW',selected=chosen,score=sum(c['score'] for c in chosen.values()),
                    attempts=attempts,beam_width=beam_width,piece_order=order,fallback=fallback)
    return dict(status='SEARCH_EXHAUSTED',selected={},attempts=attempts,beam_width=beam_width,piece_order=order,fallback=fallback,
                note='Bounded search found no allocation within retained candidates; this does not prove source infeasibility.')


def allocate_candidates(candidates_by_piece, locked=None, beam_width=32, *, seconds=15., node_limit=30000):
    """Solve independent inventories with a beam and bounded exact-cut fallback.

    Pieces sharing *any* candidate identity belong to the same component.
    Cross-source alternatives therefore connect inventories; material families,
    crop IDs, and filenames never certify independence. Locked pieces reserve
    their actual footprint and are preserved exactly in the combined selection.
    """
    if beam_width<1:raise ValueError('beam_width must be positive')
    started=time.monotonic();deadline=started+max(0.,seconds)
    work={'used':0,'limit':max(0,node_limit)}
    def guard():
        if time.monotonic() >= deadline:
            raise _AllocationExpired
    order=[]
    try:
        locked=locked or {}
        def scarcity(key):
            guard()
            choices=candidates_by_piece[key]
            identities=set();areas=[]
            for candidate in choices:
                guard()
                identities.add(candidate['footprint']['identity'])
                areas.append(np.count_nonzero(candidate['footprint']['_mask']))
            area=float(np.median(areas)) if areas else 0.
            return len(choices),len(identities),-area,str(key)
        order=sorted(candidates_by_piece,key=scarcity)
        empty=[key for key in order if key not in locked and not candidates_by_piece[key]]
        if empty:
            return dict(status='NO_CANDIDATES',selected={},attempts=[],beam_width=beam_width,piece_order=order,failed_piece_ids=empty)
        locks=list(locked.values())
        for i,c in enumerate(locks):
            if any(_deadline_overlap(c['footprint'],other['footprint'],deadline) for other in locks[:i]):
                raise ValueError('locked pieces already reuse original source pixels')
        free=[key for key in order if key not in locked]
        parent={key:key for key in free};owners={}
        def root(key):
            while parent[key]!=key:
                parent[key]=parent[parent[key]];key=parent[key]
            return key
        for key in free:
            for candidate in candidates_by_piece[key]:
                guard()
                identity=candidate['footprint']['identity']
                if identity in owners:parent[root(key)]=root(owners[identity])
                else:owners[identity]=key
        groups={}
        for key in free:groups.setdefault(root(key),[]).append(key)
        selected=dict(locked);score=0.;attempts=[];components=[];failed=[]
        for number,keys in enumerate(groups.values()):
            guard()
            identities={c['footprint']['identity'] for key in keys for c in candidates_by_piece[key]}
            component_locks={key:c for key,c in locked.items() if c['footprint']['identity'] in identities}
            result=_allocate_candidate_component(candidates_by_piece,keys,component_locks,beam_width,deadline,work)
            components.append(dict(component=number,piece_ids=list(keys),source_identities=sorted(identities),
                                   locked_piece_ids=list(component_locks),status=result['status'],
                                   attempts=result['attempts'],score=result.get('score')))
            if 'fallback' in result:components[-1]['fallback']=result['fallback']
            attempts.extend(dict(row,component=number) for row in result['attempts'])
            if result['status']=='NEEDS_VISUAL_REVIEW':
                selected.update(result['selected']);score+=result['score']
            else:
                failed.extend(sorted({key for row in result['attempts'] for key in row['failed_piece_ids']} or set(keys)))
        common=dict(attempts=attempts,beam_width=beam_width,piece_order=order,components=components,
                    steps=work['used'],seconds_budget=seconds,step_budget=node_limit,
                    elapsed_seconds=time.monotonic()-started)
        if failed:
            return dict(status='SEARCH_EXHAUSTED',selected={},failed_piece_ids=failed,**common,
                        note='Bounded search found no allocation within retained candidates; this does not prove source infeasibility.')
        return dict(status='NEEDS_VISUAL_REVIEW',selected=selected,score=score,**common)
    except _AllocationExpired:
        return dict(status='SEARCH_EXHAUSTED', selected={}, attempts=[],
            beam_width=beam_width, piece_order=order, failed_piece_ids=list(candidates_by_piece),
            steps=work['used'], stop_reason='time_limit', seconds_budget=seconds,
            elapsed_seconds=time.monotonic()-started)


@measured('evidence_io')
def _candidate_sheet(candidates, output_dir):
    out=Path(output_dir);out.mkdir(parents=True,exist_ok=True)
    images=[]
    for c in index_candidate_ids(candidates).values():
        raw=c['_raw'].convert('RGBA'); raw.putalpha(Image.fromarray(np.uint8(c['_visible'])*255))
        graded=c['_graded'].convert('RGBA');graded.putalpha(raw.getchannel('A'))
        reference=c['_reference'].convert('RGBA');reference.putalpha(raw.getchannel('A'))
        w,h=raw.size; sheet=Image.new('RGB',(w*3,max(h+25,45)),(242,239,230)); draw=ImageDraw.Draw(sheet)
        for i,image in enumerate((reference,raw,graded)):sheet.paste(image,(i*w,25),image)
        draw.text((2,4),c['id']+' / ref | raw | graded',fill='black')
        path=out/(c['id']+'.png');sheet.save(path);c['evidence_path']=str(path.resolve());images.append(path)
        evidence={'sheet':_asset(path)}
        for name,image in (('raw',c['_raw']),('graded',c['_graded']),('reference',c['_reference'])):
            p=out/(c['id']+'-'+name+'.png');image.convert('RGB').save(p);evidence[name]=_asset(p)
        if c.get('evidence',{}).get('source_context'):
            evidence['source_context']=c['evidence']['source_context']
        c['evidence']=evidence
    return images


def _reference_target_binding(reference, box):
    """Bind the actual local grading target and guide detector neighbourhood."""
    rgb=np.asarray(reference.convert('RGB'));a,b,c,d=map(int,box)
    x0,y0,x1,y1=max(0,a-2),max(0,b-2),min(rgb.shape[1],c+2),min(rgb.shape[0],d+2)
    return dict(canvas=[rgb.shape[1],rgb.shape[0]],box=[a,b,c,d],
                pixels_sha256=_array_hash(rgb[b:d,a:c]),halo_box=[x0,y0,x1,y1],
                halo_sha256=_array_hash(rgb[y0:y1,x0:x1]))


def _freeze_material(piece, candidate, root, source, reference, visible, full, box):
    def mask_asset(value):
        path=Path(value);return _asset(path if path.is_absolute() else root/path)
    binding=dict(footprint_rule=FOOTPRINT_RULE,source_crop_id=candidate['source_crop_id'],source=_asset(source['path']),
                 original=_asset(source['original_path']),source_bbox=source['source_bbox'],
                 physical_sheet_id=source.get('physical_sheet_id'),inventory_size=source.get('inventory_size'),
                 source_from_canvas_affine=candidate['source_from_canvas_affine'],
                 material_family=piece['material_family'],grading_group=candidate['grading_group'],
                 visible_mask=mask_asset(piece['visible_mask']),
                 full_mask=mask_asset(piece['full_mask']) if piece.get('full_mask') else None,
                 visible_pixels_sha256=_array_hash(np.uint8(visible>0)),
                 full_pixels_sha256=_array_hash(np.uint8(full>0)),box=box,
                 reference_target=_reference_target_binding(reference,box))
    sampling=candidate.get('sampling_algorithm','bicubic-v1')
    binding['sampling_algorithm']=sampling
    binding['source_resolution']=source_resolution(source)
    if candidate.get('valid_mask'):binding['valid_mask']=copy.deepcopy(candidate['valid_mask'])
    return dict(version=1,candidate_id=candidate['id'],binding=binding,sampling_algorithm=sampling,
                grading_profile=copy.deepcopy(candidate['grading_profile']),
                grading_config=copy.deepcopy(candidate['grading_config']),
                role=copy.deepcopy(candidate.get('role',{})),evidence=copy.deepcopy(candidate['evidence']))


def validate_material_plan(plan, reference, source_records, visible, full, boxes, require_review=True,
                           retained_ids=None):
    """Reject stale candidate evidence before any final output is replaced.

    Old plans without a candidate contract are unchanged. Candidate plans must
    bind each exact sampled cut/profile and a separate visual selection review.
    Proposal search alone may restrict current geometry checks to retained locks;
    the complete old report, input assets and review still have to be intact.
    Rendering always uses the default full validation.
    """
    record=plan.get('material_candidate_record')
    frozen={str(p['id']):p.get('frozen_material') for p in plan['pieces']}
    if not record:
        if any(frozen.values()):raise ValueError('frozen material profiles require their candidate record')
        return {}
    report=json.loads(_checked_asset(record).read_text())
    if report.get('version')!=2:raise ValueError('material candidate record requires bound version2 evidence')
    for row in report['inputs'].values():_checked_asset(row)
    if report.get('reference_sha256')!=report['inputs']['reference']['sha256']:
        raise ValueError('candidate reference binding mismatch')
    selected=report['allocation']['selected']
    if set(selected)!=set(frozen):raise ValueError('candidate selection does not match piece identities')
    checked_ids=set(frozen) if retained_ids is None else set(retained_ids)
    if checked_ids-set(frozen):raise ValueError('unknown retained material piece')
    for piece in plan['pieces']:
        key=str(piece['id']);contract=frozen[key]
        if key not in checked_ids:continue
        if not contract or contract!=selected[key].get('frozen_material'):
            raise ValueError(f'piece {key} differs from frozen reviewed candidate/profile')
        binding=contract['binding'];source=source_records[key]
        if binding.get('footprint_rule')!=FOOTPRINT_RULE:
            raise ValueError(f'piece {key} footprint rule changed; search and review its materials again')
        for name in ('source','original','visible_mask'):_checked_asset(binding[name])
        if binding.get('valid_mask'):_checked_asset(binding['valid_mask'])
        if binding.get('full_mask'):_checked_asset(binding['full_mask'])
        for row in contract['evidence'].values():_checked_asset(row)
        for field in ('source_crop_id','source_from_canvas_affine','material_family','grading_group'):
            actual=piece.get(field) or (piece['material_family'] if field=='grading_group' else None)
            if actual!=binding[field]:raise ValueError(f'piece {key} candidate {field} changed')
        if source.get('physical_sheet_id')!=binding.get('physical_sheet_id') or source.get('inventory_size')!=binding.get('inventory_size'):
            raise ValueError('physical source inventory identity changed')
        if source['source_bbox']!=binding['source_bbox'] or _asset(source['path'])!=binding['source'] or _asset(source['original_path'])!=binding['original']:
            raise ValueError(f'piece {key} candidate source changed')
        if 'source_resolution' in binding and source_resolution(source)!=binding['source_resolution']:
            raise ValueError(f'piece {key} candidate source resolution metadata changed')
        expected_sampling=binding.get('sampling_algorithm','bicubic-v1')
        actual_sampling=piece.get('sampling_algorithm',plan.get('sampling_algorithm',contract.get('sampling_algorithm','bicubic-v1')))
        if contract.get('sampling_algorithm','bicubic-v1')!=expected_sampling or actual_sampling!=expected_sampling:
            raise ValueError(f'piece {key} candidate sampling algorithm changed; review new raw material evidence')
        if (_array_hash(np.uint8(visible[key]>0))!=binding['visible_pixels_sha256'] or
                _array_hash(np.uint8(full[key]>0))!=binding['full_pixels_sha256'] or
                boxes[key]!=binding['box'] or
                _reference_target_binding(reference,boxes[key])!=binding['reference_target']):
            raise ValueError(f'piece {key} candidate cut geometry/reference changed')
    if require_review:
        review_asset=plan.get('material_candidate_review')
        if not review_asset:raise ValueError('material candidates require explicit native-size visual selection review')
        review=json.loads(_checked_asset(review_asset).read_text())
        allowed={'PASS','ACCEPTED_WITH_ISSUES'} if plan.get('workflow')=='joint-outline-reference' else {'PASS'}
        if (review.get('status') not in allowed or review.get('report_sha256')!=record['sha256'] or
                not review.get('reviewer') or review.get('native_size_inspected') is not True or
                set(review.get('pieces',{}))!=set(selected)):
            raise ValueError('material candidate review must bind this exact report and every piece')
        for key,candidate in selected.items():
            row=review['pieces'][key]
            if row.get('status') not in allowed or row.get('candidate_id')!=candidate['id'] or not row.get('evidence','').strip():
                raise ValueError(f'piece {key} candidate has no passing located visual evidence')
            if row.get('status')=='ACCEPTED_WITH_ISSUES':
                if review.get('status')!='ACCEPTED_WITH_ISSUES' or not isinstance(row.get('remaining_issues'),list) or not row['remaining_issues'] or any(not isinstance(s,str) or not s.strip() for s in row['remaining_issues']):
                    raise ValueError('accepted material issues require located disclosure and an issue-level overall review')
        if review.get('status')=='ACCEPTED_WITH_ISSUES' and not any(r.get('status')=='ACCEPTED_WITH_ISSUES' for r in review['pieces'].values()):
            raise ValueError('material issue review needs affected piece evidence')
    return {key:frozen[key] for key in checked_ids}
