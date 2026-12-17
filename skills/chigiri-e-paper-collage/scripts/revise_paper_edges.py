"""Revise selected frozen paper layers using reviewed dual-boundary fields.

No downloads, model calls, source resampling, grading changes or old-run writes.
All input paths resolve relative to their containing JSON file. See
references/optional-capabilities.md for the field contract and review gate.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from programmatic_render import apply_grade, paper_core, contact_shadow
from assembly_core import _compose


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve(base, value):
    p=Path(value)
    return (base/p).resolve() if not p.is_absolute() else p.resolve()


from paper_edges import topology, render_masks


def revise(config_path, output):
    config_path=Path(config_path).resolve();root=config_path.parent
    cfg=json.loads(config_path.read_text());output=Path(output).resolve()
    allowed={'layers','grading','preset','pieces','supporting_inputs','distance_space','placement_record'}
    if set(cfg)-allowed:raise ValueError('unknown revision config keys')
    manifest_path=resolve(root,cfg['layers']);grading_path=resolve(root,cfg['grading']);preset_path=resolve(root,cfg['preset'])
    baseline=json.loads(manifest_path.read_text());doc=copy.deepcopy(baseline)
    profiles=json.loads(grading_path.read_text());preset=json.loads(preset_path.read_text())
    distance_space=cfg.get('distance_space')
    if distance_space not in {'final_output_pixels','local_asset_pixels'}:
        raise ValueError('distance_space must be final_output_pixels or local_asset_pixels')
    placement=None;placement_path=None;placement_scale=1.;detail_scale=1.
    if distance_space=='final_output_pixels':
        if not cfg.get('placement_record'):raise ValueError('final_output_pixels requires placement_record')
        placement_path=resolve(root,cfg['placement_record']);placement=json.loads(placement_path.read_text())
        placement_scale=placement.get('scale')
        if (placement.get('method')!='programmatic_layer_reflow' or placement.get('run_id')!=baseline.get('run_id')
                or not isinstance(placement_scale,(int,float)) or isinstance(placement_scale,bool)
                or not np.isfinite(placement_scale) or placement_scale<=0):
            raise ValueError('placement_record is not a compatible programmatic placement')
        if placement.get('assembly_manifest_sha256')!=digest(manifest_path):
            raise ValueError('placement_record does not bind the supplied layer manifest')
        translation=placement.get('translation_pixels');canvas=placement.get('canvas')
        if (not isinstance(translation,list) or len(translation)!=2 or not all(isinstance(v,(int,float)) and np.isfinite(v) for v in translation)
                or not isinstance(canvas,list) or len(canvas)!=2 or not all(isinstance(v,int) and not isinstance(v,bool) and v>0 for v in canvas)):
            raise ValueError('placement_record transform is invalid')
        detail_scale=1./placement_scale
    elif cfg.get('placement_record'):
        raise ValueError('placement_record is only valid with final_output_pixels')
    if not isinstance(cfg['pieces'],dict) or not cfg['pieces']:raise ValueError('select at least one piece')
    unknown=set(cfg['pieces'])-{l['id'] for l in doc['layers']}
    if unknown:raise ValueError(f'unknown piece IDs: {sorted(unknown)}')
    inputs={config_path,manifest_path,grading_path,preset_path}
    if placement_path:inputs.add(placement_path)
    inputs.update(resolve(root,p) for p in cfg.get('supporting_inputs',[]))
    for key in ('support','reference','stamp'):
        if doc.get(key):
            doc[key]['path']=str(resolve(manifest_path.parent,doc[key]['path']));inputs.add(Path(doc[key]['path']))
    for l in doc['layers']:
        for key in ('piece','ungraded_piece','cut_mask','visible_mask','paper_mask','ink_mask'):
            l[key]=str(resolve(manifest_path.parent,l[key]));inputs.add(Path(l[key]))
        for key in ('path','original_path'):
            if l['source'].get(key):
                l['source'][key]=str(resolve(manifest_path.parent,l['source'][key]));inputs.add(Path(l['source'][key]))
        l['shadow']['file']=str(resolve(manifest_path.parent,l['shadow']['file']));inputs.add(Path(l['shadow']['file']))
    for opt in cfg['pieces'].values():
        if set(opt)-{'fields','edge_kind','reason','allow_subpixel_reason','edge_noise_scale','expose_core'}:raise ValueError('unknown per-piece fields')
        if opt.get('edge_kind') not in ('interior','exterior','mixed'):raise ValueError('edge_kind is required')
        if not opt.get('reason'):raise ValueError('record the reviewed visual reason')
        inputs.add(resolve(root,opt['fields']))
    for p in inputs:
        if p==output or output in p.parents:raise ValueError('output may not contain or overwrite an input')
    if output.exists() and any(output.iterdir()):raise ValueError('output must be fresh and empty')
    hashes={str(p):digest(p) for p in inputs}
    for l in doc['layers']:
        expected=l['source'].get('sha256')
        if expected and hashes[l['source']['path']]!=expected:raise ValueError('source hash differs from frozen manifest')
    output.mkdir(parents=True,exist_ok=True)
    support=Image.open(doc['support']['path']).convert('RGB');rows=[];max_retreat=0.
    _,_,old_subject,_=_compose(doc)
    for l in doc['layers']:
        key=l['id']
        if key not in cfg['pieces']:
            rows.append({'id':key,'changed':False});continue
        opt=cfg['pieces'][key];folder=output/'layers'/key;folder.mkdir(parents=True)
        cut=np.asarray(Image.open(l['cut_mask']))>127
        oldp=np.asarray(Image.open(l['paper_mask']));oldi=np.asarray(Image.open(l['ink_mask']));oldpiece=np.asarray(Image.open(l['piece']).convert('RGBA'))
        with np.load(resolve(root,opt['fields']),allow_pickle=False) as fields:
            if set(fields.files)!={'editable','exposure_px','retreat_px'}:raise ValueError('NPZ requires editable, exposure_px, retreat_px')
            editable=np.asarray(fields['editable'],bool)&cut
            requested_exposure=np.asarray(fields['exposure_px'],np.float32);requested_retreat=np.asarray(fields['retreat_px'],np.float32)
            boundary=editable&(cv2.distanceTransform(np.uint8(cut),cv2.DIST_L2,5)<=1.5)
            if distance_space=='final_output_pixels' and boundary.any() and np.median(requested_exposure[boundary])<.5 and not opt.get('allow_subpixel_reason'):
                raise ValueError(f'piece {key}: median final white edge below 0.5px; revise calibration or document a reviewed quiet edge with allow_subpixel_reason')
            local_exposure=requested_exposure/placement_scale;local_retreat=requested_retreat/placement_scale
            execution={}
            paper,ink,guarded=render_masks(cut,oldp,oldi,editable,local_exposure,local_retreat,l['edge_seed'],detail_scale=detail_scale,hand_tear=bool(preset['edge'].get('hand_tear')),edge_noise_scale=opt.get('edge_noise_scale',1.),expose_core=opt.get('expose_core',True),execution_record=execution)
            max_retreat=max(max_retreat,float(local_retreat[editable].max()) if editable.any() else 0.)
        raw=Image.open(l['ungraded_piece']).convert('RGB')
        graded=np.asarray(apply_grade(raw,profiles[l.get('grading_group',l['family'])])).copy()
        full=(oldi==255)&(oldp==255);graded[full]=oldpiece[:,:,:3][full]
        stock,stock_record=paper_core(raw.size,l['paper_seed'],support,preset)
        fraction=np.divide(ink.astype(float),paper,out=np.zeros(cut.shape),where=paper>0)
        rgb=np.uint8(np.clip(graded*fraction[:,:,None]+np.asarray(stock)*(1-fraction[:,:,None]),0,255))
        rgba=np.dstack([rgb,paper]);rgba[~editable]=oldpiece[~editable]
        piece=Image.fromarray(rgba);raw=raw.convert('RGBA');raw.putalpha(Image.fromarray(ink))
        shadow_scale=l.get('edge_render',{}).get('spatial_scale',1.)
        shadow,record=contact_shadow(Image.fromarray(paper),preset,shadow_scale)
        for field,im in [('piece',piece),('ungraded_piece',raw),('paper_mask',Image.fromarray(paper)),('ink_mask',Image.fromarray(ink))]:
            path=folder/(field+'.png');im.save(path);l[field]=str(path)
        shadow.save(folder/'shadow.png');x,y=l['destination_xy'];dx,dy=record['relative_offset_xy'];l['shadow']={**record,'file':str(folder/'shadow.png'),'destination_xy':[x+dx,y+dy]}
        requested=lambda a:{'min':float(a[editable].min()),'max':float(a[editable].max())} if editable.any() else {'min':0.,'max':0.}
        l['paper_core']=stock_record;l['edge_render']={'algorithm':preset['edge']['algorithm']+'-revision','edge_kind':opt['edge_kind'],'reason':opt['reason'],
            'preset':preset['name'],'effective_edge':copy.deepcopy(preset['edge']),'execution':{'render':execution},
            'fields_path':str(resolve(root,opt['fields'])),'fields_sha256':digest(resolve(root,opt['fields'])),'topology_guard_applied':guarded,
            'distance_space':distance_space,'distance_units':'final output pixels' if distance_space=='final_output_pixels' else 'local asset pixels',
            'placement_scale':placement_scale if placement else None,'placement_record_sha256':digest(placement_path) if placement_path else None,
            'requested_exposure_px':requested(requested_exposure),'requested_retreat_px':requested(requested_retreat),
            'local_exposure_px':requested(local_exposure),'local_retreat_px':requested(local_retreat),'detail_scale':detail_scale,'spatial_scale':shadow_scale}
        assert np.array_equal(rgba[~editable],oldpiece[~editable])
        assert not paper[~cut].any() and np.all(ink<=paper)
        rows.append({'id':key,'changed':True,'changed_pixels':int(np.any(rgba!=oldpiece,axis=2).sum()),'outside_editable_changed_pixels':0,'alpha_expansion_pixels':0,
                     'topology_guard_applied':guarded,'distance_space':distance_space,'placement_scale':placement_scale if placement else None})
    final,subject,plain,_=_compose(doc)
    before_alpha=np.asarray(old_subject)[:,:,3]>250
    interior=cv2.erode(np.uint8(before_alpha),np.ones((5,5),np.uint8))>0
    permitted_outer=max_retreat+1.5*detail_scale if preset['edge'].get('hand_tear') else 2.
    if preset['edge'].get('hand_tear'):
        interior=cv2.distanceTransform(np.uint8(before_alpha),cv2.DIST_L2,5)>max(2.,permitted_outer)
    exterior_retreat_pixels=int((before_alpha&~interior&(np.asarray(plain)[:,:,3]<250)).sum())
    holes=int((interior&(np.asarray(plain)[:,:,3]<250)).sum())
    if holes:raise ValueError(f'revision exposes {holes} previously covered interior pixels; repair fields')
    doc['experimental_status']='LOCAL_REVISION_REQUIRES_VISUAL_REVIEW';doc['revision_baseline']={'path':str(manifest_path),'sha256':hashes[str(manifest_path)]}
    for k in ('assets','inputs','output'):doc.pop(k,None)
    (output/'layers.json').write_text(json.dumps(doc,indent=2))
    final.save(output/'final-collage.png');subject.save(output/'subject-with-shadows.png');plain.save(output/'subject.png')
    placed_hash=None
    if placement:
        transform=(placement_scale,*placement['translation_pixels'])
        placed,placed_subject,placed_plain,_=_compose(doc,transform,placement['canvas'])
        placed.save(output/'placed-final-collage.png');placed_subject.save(output/'placed-subject-with-shadows.png');placed_plain.save(output/'placed-subject.png')
        placed_hash=digest(output/'placed-final-collage.png')
    rebuilt,*_=_compose(json.loads((output/'layers.json').read_text()));assert rebuilt.tobytes()==final.tobytes()
    assert all(digest(p)==h for p,h in hashes.items())
    report={'status':'MACHINE_CHECKS_PASS_VISUAL_REVIEW_REQUIRED','input_hashes':hashes,'history_inputs_unchanged':True,'frozen_source_allocation':True,
            'permitted_outer_tear_depth_local_px':permitted_outer,'exterior_retreat_pixels':exterior_retreat_pixels,
            'grading_unchanged':True,'exact_layer_reconstruction':True,'interior_uncovered_pixels':holes,'distance_space':distance_space,
            'placement_scale':placement_scale if placement else None,'placement_record_sha256':digest(placement_path) if placement_path else None,
            'final_sha256':digest(output/'final-collage.png'),'placed_final_sha256':placed_hash,'layers':rows}
    (output/'validation.json').write_text(json.dumps(report,indent=2));return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=revise(args.config,args.output);print(json.dumps({'output':str(args.output),'status':result['status']}))
