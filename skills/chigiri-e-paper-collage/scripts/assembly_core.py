"""Shared source-aware geometry, rendering, and independent layer composition.

No run state machine or model calls. Historical orchestration is supplied by
its frozen snapshot; v15 imports this core directly.
"""
from __future__ import annotations
from workflow_timing import timed, annotate
import math
import copy
from workflow_metrics import measure
from render_cache import RenderCache, pixels
import json
import warnings
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from source_workflow import sha256
from programmatic_render import (load_preset, PRESET_PATH, LEGACY_PRESET_PATH, disk,
                                 refine_regions, full_piece_masks, sample_source,
                                 grade_photos, edge_masks, paper_core, contact_shadow)


def rgb(path):
    with Image.open(path) as image: return image.convert('RGB')


def asset(path):
    path=Path(path).resolve()
    return dict(path=str(path),sha256=sha256(path))


def _resolve(root,value):
    path=Path(value); return path if path.is_absolute() else root/path


def _read_mask(root,path,size):
    with Image.open(_resolve(root,path)) as im:
        if im.size!=size: raise ValueError(f'mask must use full reference canvas: {path}')
        return np.asarray(im.convert('L'))>127


def _geometry(root,plan,reference,preset):
    ordered=plan.get('overlap_policy')=='ordered-underlap-v1'
    if ordered:
        for path,binding in [(plan['subject_mask'],plan.get('subject_mask_sha256'))]+[(p[name],p.get(name+'_sha256')) for p in plan['pieces'] for name in ['visible_mask','full_mask']]:
            if not binding or sha256(_resolve(root,path))!=binding:
                raise ValueError('reviewed geometry mask changed; reimport the outline plan')
    size=tuple(plan['canvas']); target=_read_mask(root,plan['subject_mask'],size)
    pieces=sorted(plan['pieces'],key=lambda item:item['z']); labels=np.zeros(target.shape,dtype='int32')
    ids=[str(p['id']) for p in pieces]
    if len(set(ids))!=len(ids) or len({p['z'] for p in pieces})!=len(pieces):
        raise ValueError('piece ids and z indices must be unique')
    original={}; numeric={key:index+1 for index,key in enumerate(ids)}
    for p in pieces:
        key=str(p['id']); mask=_read_mask(root,p['visible_mask'],size)
        if not mask.any() or (mask&~target).any(): raise ValueError(f'piece {key} empty or outside silhouette')
        if (mask&(labels>0)).any(): raise ValueError('visible masks overlap; edit the plan before assembly')
        labels[mask]=numeric[key]
        if p.get('full_mask'): original[key]=_read_mask(root,p['full_mask'],size)
    if (target&(labels==0)).any(): raise ValueError('piece plan leaves unintended uncovered silhouette pixels')
    if plan.get('refine_seams'): labels=refine_regions(labels,target,reference,preset,plan['spatial_scale'])
    visible={key:labels==numeric[key] for key in ids}
    if ordered:
        if set(original)!=set(ids):raise ValueError("ordered underlap requires every full mask")
        full={key:np.uint8(original[key])*255 for key in ids}
        for key in ids:
            if (visible[key]&~original[key]).any() or (original[key]&~target).any():raise ValueError("invalid ordered underlap mask")
        composed=np.zeros_like(labels)
        for key in ids:composed[original[key]]=numeric[key]
        if not np.array_equal(composed,labels):raise ValueError('ordered full cuts change reviewed visible ownership')
    else:
        full=full_piece_masks(visible,ids,target,preset,plan['spatial_scale'],original)
    for key in ids:
        if not visible[key].any(): raise ValueError(f'piece {key} vanished; correct segmentation')
    return pieces,target,visible,full


def _local_affine(global_affine,box):
    matrix=np.asarray(global_affine,dtype=float).reshape(2,3).copy()
    matrix[:,2]+=matrix[:,:2]@np.float64(box[:2])
    return matrix.ravel().tolist()


@timed('assembly.source_footprints')
def _source_footprints(records,source_images,local_transforms,masks,boxes,sampling_algorithms=None):
    """Conservative physical cut cells and Pillow filter support.

    Footprints are projected to the original inventory cells. Reservation boxes
    may intersect when the masks do not; equivalent photos share one occupancy.
    """
    from material_candidates import index_sources, conservative_footprint, footprints_overlap
    unique={}; keys={}
    for key,rec in records.items():
        ident=json.dumps(rec,sort_keys=True)
        if ident not in unique:unique[ident]=rec
        keys[key]=ident
    image_pool={Path(records[key]['path']).resolve():image for key,image in source_images.items()}
    entries=index_sources(unique,image_pool=image_pool,derive_texture=False); used=[]; issues=[]; footprints=[]
    for key,rec in records.items():
        box=boxes[key];mask=masks[key][box[1]:box[3],box[0]:box[2]]
        sampling=(sampling_algorithms or {}).get(key,'bicubic-v1')
        try:foot=conservative_footprint(entries[keys[key]],mask,local_transforms[key],sampling)
        except ValueError as exc:
            issues.append(f'{key}: {exc}');continue
        if any(footprints_overlap(foot,prior) for prior in used):issues.append(f'source footprint reused: {key}')
        used.append(foot)
        footprints.append(dict(piece=key,source_id=rec['source_id'],identity=foot['identity'],conservative=True,
                               footprint_rule=foot['footprint_rule'],
                               crop_support_bbox=foot['crop_support_bbox'],support_radius=foot['support_radius']))

    return footprints,issues


def _paper_box(mask, size, margin):
    ys,xs=np.where(mask>0)
    return [max(0,int(xs.min())-margin),max(0,int(ys.min())-margin),
            min(size[0],int(xs.max())+margin+1),min(size[1],int(ys.max())+margin+1)]


def _subject_span(target):
    ys,xs=np.where(target)
    return max(int(xs.max()-xs.min()+1),int(ys.max()-ys.min()+1))


def production_preset(plan):
    from programmatic_render import load_preset
    preset=load_preset()
    preset['lab']['algorithm']='bounded-median-v1'
    finish=plan.get('paper_finish',{})
    if set(finish)-{'exposure_scale'}:
        raise ValueError('paper_finish only accepts reviewed exposure_scale')
    if 'exposure_scale' in finish:
        scale=finish['exposure_scale']
        if not isinstance(scale,(int,float)) or not 0<=scale<=1:
            raise ValueError('paper exposure_scale must be in 0..1')
        preset['edge']['exposure_scale']=scale
    return preset


def _piece_edges(p, plan, preset, cut, box, lower_alpha, span):
    family=p['material_family']
    a,b,c,d=box
    coupled=preset['edge'].get('algorithm') in {'coupled-tear-v4','sampled-dual-boundary-v5','torn-fiber-v6'}
    edge_record=dict(algorithm=preset['edge'].get('algorithm','legacy-'+preset['name']),
                     preset=preset['name'],preset_source=plan.get('preset_source','supplied'),
                     edge_seed=p['edge_seed'],spatial_scale=plan['spatial_scale'],
                     family=family,family_multiplier=preset['edge'].get('family_width_multipliers',{}).get(family,1.),
                     multiplier_source='family_override' if family in preset['edge'].get('family_width_multipliers',{}) else 'generic_default',
                     effective_edge=copy.deepcopy(preset['edge']),edge_options=copy.deepcopy(p.get('edge_options',{})))
    context=None
    if coupled:
        from coupled_edges import region_fields
        if preset['edge'].get('algorithm') in {'sampled-dual-boundary-v5','torn-fiber-v6'}:
            from paper_edges import context_fields
            context=context_fields(p.get('edge_options'),plan['canvas'],box,span)
        else:
            context=region_fields(p.get('edge_options'),plan['canvas'],box,plan['spatial_scale'])
        context['lower_alpha']=lower_alpha[b:d,a:c]
        context['subject_span_px']=span
    elif p.get('edge_options'):
        raise ValueError(f"piece {p['id']}: edge_options requires a v4 or v5 preset")
    paper,ink=edge_masks(cut,p['edge_seed'],family,preset,plan['spatial_scale'],context=context,record=edge_record)
    return paper,ink,edge_record


def _edge_products(cache, p, plan, preset, cut, box, lower, span):
    deps = dict(cut=pixels(cut), box=box, canvas=plan['canvas'], span=span,
                scale=plan['spatial_scale'], seed=p['edge_seed'], family=p['material_family'],
                options=p.get('edge_options',{}), config=preset['edge'], name=preset['name'],
                source=plan.get('preset_source','supplied'), supersample=preset['supersample'])
    if preset['edge'].get('algorithm') == 'coupled-tear-v4':
        # v4 protects unsupported seams. v5 and v6 never sample lower alpha.
        x,y,x2,y2 = box
        deps['lower'] = pixels(lower[y:y2,x:x2])

    def render():
        paper, ink, record = _piece_edges(p,plan,preset,cut,box,lower,span)
        return dict(paper=paper, ink=ink), record
    return cache.obtain('edge',deps,('paper','ink'),render)


def _finished_piece(stock, paper, ink, graded, straight):
    if straight:
        # Ink is coverage within paper, not an independent opacity layer.
        pa = np.asarray(paper,dtype='float32')/255
        ia = np.asarray(ink,dtype='float32')/255
        ratio = np.divide(ia,pa,out=np.zeros_like(ia),where=pa>0)
        mix = Image.fromarray(np.uint8(np.clip(ratio,0,1)*255))
        layer = Image.composite(graded.convert('RGB'),stock.convert('RGB'),mix).convert('RGBA')
        layer.putalpha(paper)
    else:
        layer = stock.convert('RGBA')
        layer.putalpha(paper)
        photo = graded.convert('RGBA')
        photo.putalpha(ink)
        layer = Image.alpha_composite(layer,photo)
    return dict(piece=layer), {}


def _paper_products(cache, p, plan, preset, support, support_hash, edges, raw, graded, source, transform):
    paper, ink = edges.image('paper'), edges.image('ink')
    paper_id, ink_id = pixels(paper), pixels(ink)
    scale = plan['spatial_scale']
    seed = p['paper_seed']
    straight = preset.get('straight_alpha_layers',False)

    def core():
        image, record = paper_core(paper.size,seed,support,preset)
        return dict(core=image), record

    def shadow():
        image, record = contact_shadow(paper,preset,scale)
        return dict(shadow=image), record

    def original():
        layer = raw.convert('RGBA')
        layer.putalpha(ink)
        return dict(ungraded=layer), {}

    sheet = dict(size=paper.size,seed=seed,support=support_hash,config=preset['paper_core'])
    stock = cache.obtain('core',sheet,('core',),core)
    shade = cache.obtain('shadow',dict(paper=paper_id,config=preset['shadow'],scale=scale),
                         ('shadow',),shadow)
    # The raw and graded pixels have already been independently replayed and
    # compared with the selected evidence. No cache entry can approve them.
    sample = dict(ink=ink_id,raw=pixels(raw),source=source.get('sha256'),
                  original=source.get('original_sha256'),affine=transform,
                  sampler=p.get('frozen_material',{}).get('sampling_algorithm',
                          p.get('sampling_algorithm',plan.get('sampling_algorithm','bicubic-v1'))))
    ungraded = cache.obtain('ungraded',sample,('ungraded',),original)
    finished = cache.obtain('piece',dict(sample=sample,grade=pixels(graded),paper=paper_id,
                            straight=straight,sheet=sheet),('piece',),
                            lambda: _finished_piece(stock.image('core'),paper,ink,graded,straight))
    return stock.record, shade, ungraded, finished


@timed('assembly.coverage_precheck')
def coverage_precheck(plan,preset,pieces,target,visible,full,*,cache=None):
    from outline_workflow import coverage_report
    cache = cache or RenderCache(None)
    margin=max(1,round(preset['geometry']['asset_margin_px']*plan['spatial_scale']))
    span=_subject_span(target)
    lower=np.zeros(target.shape,np.float32)
    labels=np.zeros(target.shape,np.int32)
    masks={};boxes={}
    for piece in sorted(pieces,key=lambda item:item['z']):
        key=str(piece['id']); owner=int(key)
        box=_paper_box(full[key],plan['canvas'],margin)
        a,b,c,d=box
        paper=_edge_products(cache,piece,plan,preset,full[key][b:d,a:c],box,lower,span).image('paper')
        mask=np.asarray(paper)
        alpha=mask.astype(np.float32)/255
        lower[b:d,a:c]=alpha+lower[b:d,a:c]*(1-alpha)
        labels[visible[key]]=owner
        masks[owner]=mask
        boxes[owner]=box
    cache.report()
    return coverage_report(labels,masks,plan['overlap_budget']['max_retreat_px'],antialias_px=3.,paper_boxes=boxes)


@timed('assembly.render_pieces')
def _render_pieces(out,plan,reference,support,preset,source_records,source_images,pieces,target,visible,full,*,require_review=True,cache=None):
    cache = cache or RenderCache(None)
    support_hash = pixels(support)
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    for folder in ('pieces','ungraded-pieces','masks','shadows'): (out/folder).mkdir(exist_ok=True)
    boxes={}; transforms={}; textures={}; families={}
    margin=max(1,round(preset['geometry']['asset_margin_px']*plan['spatial_scale']))
    for p in pieces:
        key=str(p['id']); box=_paper_box(full[key],reference.size,margin)
        boxes[key]=box; transforms[key]=_local_affine(p['source_from_canvas_affine'],box)
        sampling=p.get("frozen_material",{}).get("sampling_algorithm",p.get("sampling_algorithm",plan.get("sampling_algorithm","bicubic-v1")))
        textures[key]=sample_source(source_images[key],(box[2]-box[0],box[3]-box[1]),transforms[key],sampling)
        families[key]=p['material_family']
    cropped_visible={key:Image.fromarray(np.uint8(v[boxes[key][1]:boxes[key][3],boxes[key][0]:boxes[key][2]])*255) for key,v in visible.items()}
    grading_groups={str(p['id']):p.get('grading_group') or p['material_family'] for p in pieces}
    from material_candidates import validate_material_plan
    frozen=validate_material_plan(plan,reference,source_records,visible,full,boxes,require_review=require_review)
    if frozen:
        from programmatic_render import apply_grade, grade_diagnostics
        graded={};profiles={}
        for key,contract in frozen.items():
            profile=copy.deepcopy(contract['grading_profile']);cfg=contract['grading_config']
            raw=textures[key]
            with Image.open(contract['evidence']['raw']['path']) as expected:
                if not np.array_equal(np.asarray(raw),np.asarray(expected.convert('RGB'))):
                    raise ValueError(f'piece {key} sampled cut differs from reviewed raw candidate')
            graded[key]=apply_grade(raw,profile)
            with Image.open(contract['evidence']['graded']['path']) as expected:
                if not np.array_equal(np.asarray(graded[key]),np.asarray(expected.convert('RGB'))):
                    raise ValueError(f'piece {key} graded cut differs from reviewed candidate')
            v=np.asarray(cropped_visible[key])>0
            core=cv2.erode(np.uint8(v),disk(cfg.get('interior_erode_px',2)))>0
            if core.sum()<cfg.get('min_core_pixels',20):core=v
            diagnostics=grade_diagnostics(raw,graded[key],core,profile,cfg)
            if diagnostics['issues']:
                raise ValueError(f'piece {key} frozen grading rejected: '+ '; '.join(diagnostics['issues']))
            profile['piece_diagnostics']={key:diagnostics}
            profile['frozen_candidate_id']=contract['candidate_id']
            profiles['candidate-'+key]=profile
    else:
        graded,profiles=grade_photos(textures,cropped_visible,boxes,families,reference,preset,plan.get('palette_filters'),grading_groups)
    grade_issues=[f"{key}: {issue}" for profile in profiles.values()
                  for key,diagnostic in profile.get('piece_diagnostics',{}).items()
                  for issue in diagnostic.get('issues',[])]
    if grade_issues:
        raise ValueError('source grading rejected; select a different material: '+'; '.join(grade_issues))
    layers=[]
    lower_alpha=np.zeros(target.shape,np.float32)
    count=np.zeros(target.shape,np.uint16)
    span=_subject_span(target)
    config_warnings=[]
    for family in preset['edge'].get('family_width_multipliers',{}):
        if family not in families.values():
            message=f"preset {preset['name']}: edge.family_width_multipliers.{family} matches no material_family in piece-plan"
            config_warnings.append(message); warnings.warn(message,UserWarning,stacklevel=2)
    for p in sorted(pieces,key=lambda item:item['z']):
        key=str(p['id']); a,b,c,d=boxes[key]
        cut=full[key][b:d,a:c]
        count[b:d,a:c] += cut > 0
        edges=_edge_products(cache,p,plan,preset,cut,boxes[key],lower_alpha,span)
        paper,edge_record=edges.image('paper'),edges.record
        alpha=np.asarray(paper,dtype=np.float32)/255
        lower_alpha[b:d,a:c]=alpha+lower_alpha[b:d,a:c]*(1-alpha)
        stock_record,shade,ungraded,finished=_paper_products(
            cache,p,plan,preset,support,support_hash,edges,textures[key],graded[key],
            source_records[key],transforms[key])
        shadow_record=shade.record
        paths={'piece':out/'pieces'/f'{key}.png','ungraded_piece':out/'ungraded-pieces'/f'{key}.png',
               'paper_mask':out/'masks'/f'{key}-paper.png','ink_mask':out/'masks'/f'{key}-ink.png',
               'cut_mask':out/'masks'/f'{key}-cut.png','visible_mask':out/'masks'/f'{key}-visible.png',
               'shadow':out/'shadows'/f'{key}.png'}
        with measure('evidence_io'):
            finished.export('piece',paths['piece'])
            ungraded.export('ungraded',paths['ungraded_piece'])
            edges.export('paper',paths['paper_mask'])
            edges.export('ink',paths['ink_mask'])
            shade.export('shadow',paths['shadow'])
            Image.fromarray(cut).save(paths['cut_mask'])
            cropped_visible[key].save(paths['visible_mask'])
        dx,dy=shadow_record['relative_offset_xy']
        layers.append(dict(id=key,z=p['z'],family=families[key],grading_group=grading_groups[key],source=source_records[key],
                           source_from_canvas_affine=p['source_from_canvas_affine'],source_from_local_affine=transforms[key],
                           destination_xy=[a,b],size=[c-a,d-b],edge_seed=p['edge_seed'],paper_seed=p['paper_seed'],
                           paper_core=stock_record,edge_render=edge_record,**{k:str(v.resolve()) for k,v in paths.items() if k!='shadow'},
                           shadow={**shadow_record,'file':str(paths['shadow'].resolve()),'destination_xy':[a+dx,b+dy]}))
    union=lower_alpha
    permitted_outer=max([2.]+[l.get('edge_render',{}).get('max_retreat_px',0)+1 for l in layers]) if preset['edge'].get('hand_tear') else 2.
    interior=cv2.distanceTransform(np.uint8(target),cv2.DIST_L2,5)>permitted_outer
    validation=dict(interior_uncovered_pixels=int(np.count_nonzero(interior&(union<.95))),
                    interior_multi_layer_pixels=int(np.count_nonzero(interior&(count>=2))),
                    silhouette_iou=float(np.count_nonzero(target&(union>.5))/np.count_nonzero(target|(union>.5))),
                    configuration_warnings=config_warnings,
                    note='silhouette agreement is mask-derived, not an independent visual accuracy score')
    cache.report()
    return layers,profiles,validation,boxes,transforms


def _exact_origin(start, stop, q, translation):
    """Shift an affine axis only when its sample arithmetic stays identical.

    Pillow evaluates q*(x+0.5)+translation in double precision. If either
    product or the origin shift could round, retain the global origin for
    that axis. A one-ulp phase change can flip a bicubic byte at a tie.
    """
    if start and (q.as_integer_ratio()[0] * (2*stop+1)).bit_length() <= 53:
        offset = start*q
        if math.fsum((translation, offset, -(translation+offset))) == 0:
            return start
    return 0


def _placed_asset(image, origin, size, transform, work=None):
    """Clip the destination, never the source or its bicubic sampling support."""
    scale, tx, ty = transform
    ox, oy = origin
    q = 1 / scale
    cx, cy = -tx / scale - ox, -ty / scale - oy
    width, height = size
    left, top, right, bottom = 0, 0, width, height
    if (scale > 0 and all(math.isfinite(v) for v in (scale, tx, ty, cx, cy, q))
            and max(abs(tx), abs(ty), (abs(ox)+image.width)*scale,
                    (abs(oy)+image.height)*scale) < 2**48):
        # The complete image (including the shadow's own padding) is sampled.
        # Round outwards with a guard for endpoint and half-pixel rounding.
        left = max(0, math.floor(ox * scale + tx) - 2)
        top = max(0, math.floor(oy * scale + ty) - 2)
        right = min(width, math.ceil((ox + image.width) * scale + tx) + 2)
        bottom = min(height, math.ceil((oy + image.height) * scale + ty) + 2)
        if right <= left or bottom <= top:
            return None, (0, 0)
    x0 = _exact_origin(left, right, q, cx)
    y0 = _exact_origin(top, bottom, q, cy)
    matrix = (q, 0, cx + x0*q, 0, q, cy + y0*q)
    # Same premultiplied filter as Pillow RGBA.transform. For a retained
    # origin trim the empty prefix before converting back to straight alpha.
    warped = image.convert('RGBa').transform((right-x0, bottom-y0), Image.Transform.AFFINE,
                                              matrix, Image.Resampling.BICUBIC)
    if work is not None:
        work['warp_pixels'] += warped.width * warped.height
    if (x0,y0) != (left,top):
        warped = warped.crop((left-x0, top-y0, right-x0, bottom-y0))
    return warped.convert('RGBA'), (left, top)


@timed('assembly.compose')
def _compose(assembly,transform=None,canvas_size=None):
    size=tuple(canvas_size or assembly['canvas']); background=rgb(assembly['support']['path']).resize(size,Image.Resampling.LANCZOS).convert('RGBA')
    subject=Image.new('RGBA',size); plain_subject=Image.new('RGBA',size)
    if transform is None and (placement := assembly.get('placement')):
        transform = (placement['scale'], *placement['translation_pixels'])
        if transform == (1, 0, 0):
            transform = None
    scale=1.; tx=ty=0.
    if transform: scale,tx,ty=transform
    transformed=[]
    work = dict(warp_pixels=0, composite_pixels=0)
    for layer in sorted(assembly['layers'],key=lambda l:l['z']):
        x,y=layer['destination_xy']
        for path, origin, is_paper in ((layer['shadow']['file'], layer['shadow']['destination_xy'], False),
                                       (layer['piece'], (x,y), True)):
            with Image.open(path) as source:
                placed = source.convert('RGBA')
            if transform:
                placed, origin = _placed_asset(placed, origin, size, transform, work)
                if placed is None:
                    continue
            work['composite_pixels'] += placed.width * placed.height
            subject.alpha_composite(placed, tuple(origin))
            if is_paper:
                plain_subject.alpha_composite(placed, tuple(origin))
        transformed.append(dict(id=layer['id'],scale=scale,destination_xy=[x*scale+tx,y*scale+ty]))
    annotate(**work, full_warp_pixels=(2*len(transformed)*size[0]*size[1] if transform else 0))
    background=Image.alpha_composite(background,subject)
    stamp=assembly.get('stamp')
    if stamp:
        im=Image.open(stamp['path']).convert('RGBA'); x,y=stamp['destination_xy']
        if canvas_size:
            x=round(x*size[0]/assembly['canvas'][0]); y=round(y*size[1]/assembly['canvas'][1])
        background.alpha_composite(im,(x,y))
    return background.convert('RGB'),subject,plain_subject,transformed


def _run_preset_path(run):
    name=run.get('render_preset_default',LEGACY_PRESET_PATH.name)
    if name not in {f'accepted-paper-v{v}.json' for v in (1,2,3,4,5,6)}:
        raise ValueError('unknown run render_preset_default')
    return PRESET_PATH.with_name(name)


def _assembly_preset(root,run,plan):
    # Explicit edits win; otherwise replay the frozen snapshot before considering
    # the creation-time default. A historical run without either stays on v3.
    if plan.get('preset'):
        path=_resolve(root,plan['preset']); source='piece_plan'
    elif (root/'programmatic/render-preset.json').is_file():
        path=root/'programmatic/render-preset.json'; source='recorded_snapshot'
    else:
        path=_run_preset_path(run)
        source='run_creation_default' if 'render_preset_default' in run else 'legacy_v3_fallback'
    preset=load_preset(path)
    # Creation-time grading policy is independent of the paper-edge preset.
    # A recorded snapshot remains replayable; an explicit plan can opt into the
    # new algorithm when revising a historical assembly.
    algorithm=plan.get('grading_algorithm')
    if algorithm is None and source!='recorded_snapshot':
        algorithm=run.get('grading_algorithm')
    if algorithm is not None:
        if algorithm not in {'bounded-median-v1','legacy-quantiles'}:
            raise ValueError('unknown grading_algorithm')
        if algorithm=='bounded-median-v1':preset['lab']['algorithm']=algorithm
        else:preset['lab'].pop('algorithm',None)
    return preset,source
