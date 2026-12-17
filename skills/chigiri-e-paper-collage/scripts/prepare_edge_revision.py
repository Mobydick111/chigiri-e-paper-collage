"""Compile a reviewed subject-relative edge plan to placement-bound fields.

Usage: --plan edge-plan.json --output fresh-folder; then revise_paper_edges.py
--config fresh-folder/config.json --output another-fresh-folder.
"""
import argparse,json
from pathlib import Path
import cv2,numpy as np
from PIL import Image
from paper_edges import calibrated_fields,context_fields,PROFILE
from revise_paper_edges import digest,resolve


def prepare(plan_path,output):
    path=Path(plan_path).resolve();plan=json.loads(path.read_text());root=path.parent
    output=Path(output).resolve()
    if output.exists() and any(output.iterdir()):raise ValueError('output must be fresh')
    manifest=resolve(root,plan['layers']);doc=json.loads(manifest.read_text())
    placement_path=resolve(root,plan['placement_record']);placement=json.loads(placement_path.read_text())
    if placement['assembly_manifest_sha256']!=digest(manifest):raise ValueError('stale placement manifest')
    scale=float(placement['scale'])
    if not np.isfinite(scale) or scale<=0:raise ValueError('invalid placement scale')
    preset_path=resolve(root,plan['preset']);preset=json.loads(preset_path.read_text())
    if preset['edge']['algorithm'] not in {'sampled-dual-boundary-v5','torn-fiber-v6'}:raise ValueError('requires v5 or v6 preset')
    if not plan.get('reference_observation'):raise ValueError('record reviewed reference edge style')
    ids={l['id'] for l in doc['layers']}
    if not plan['pieces'] or set(plan['pieces'])-ids:raise ValueError('invalid piece selection')
    # Physical cut union, independent of existing broken alpha or surrounding whitespace.
    union=np.zeros((doc['canvas'][1],doc['canvas'][0]),np.uint8)
    for l in doc['layers']:
        m=np.asarray(Image.open(resolve(manifest.parent,l['cut_mask'])))>127;x,y=l['destination_xy'];h,w=m.shape
        union[y:y+h,x:x+w]|=np.uint8(m)
    yy,xx=np.where(union);span=max(int(xx.max()-xx.min()+1),int(yy.max()-yy.min()+1))
    output.mkdir(parents=True,exist_ok=True)
    cfg={k:str(resolve(root,plan[k])) for k in ('layers','grading','preset','placement_record')}
    cfg.update(distance_space='final_output_pixels',pieces={},supporting_inputs=[str(path),str(PROFILE)])
    measurements={};executions={}
    for l in doc['layers']:
        key=l['id']
        if key not in plan['pieces']:continue
        opt=plan['pieces'][key];cut=np.asarray(Image.open(resolve(manifest.parent,l['cut_mask'])))>127
        x,y=l['destination_xy'];w,h=l['size'];context=context_fields(opt.get('edge_options'),doc['canvas'],[x,y,x+w,y+h],span)
        executions[key]={}
        editable,width,retreat=calibrated_fields(cut,l['edge_seed'],span,preset['edge'],context,execution_record=executions[key])
        if opt.get('editable_mask'):
            editable&=np.asarray(Image.open(resolve(root,opt['editable_mask'])))>127
            cfg['supporting_inputs'].append(str(resolve(root,opt['editable_mask'])))
        field=output/f'{key}.npz';np.savez_compressed(field,editable=editable,exposure_px=width*scale,retreat_px=retreat*scale)
        cfg['pieces'][key]={'fields':str(field),'edge_kind':opt['edge_kind'],'reason':opt['reason']}
        if 'edge_noise_scale' in (opt.get('edge_options') or {}):
            cfg['pieces'][key]['edge_noise_scale']=context['edge_noise_scale']
        if context.get('exposure_scale',preset['edge'].get('exposure_scale',1.))==0:
            cfg['pieces'][key]['expose_core']=False
        boundary=cut&(cv2.distanceTransform(np.uint8(cut),cv2.DIST_L2,5)<=1.5)&editable
        if opt.get('allow_subpixel_reason'):cfg['pieces'][key]['allow_subpixel_reason']=opt['allow_subpixel_reason']
        measurements[key]={'final_width_p10_p50_p90':np.quantile((width*scale)[boundary],[.1,.5,.9]).tolist() if boundary.any() else [],'editable_pixels':int(editable.sum())}
    (output/'config.json').write_text(json.dumps(cfg,indent=2))
    (output/'edge-execution.json').write_text(json.dumps(executions,indent=2))
    (output/'calibration.json').write_text(json.dumps({'status':'MEASURED_NOT_VISUALLY_APPROVED','subject_span_local_px':span,'subject_span_final_px':span*scale,'canvas_final':placement['canvas'],'placement_scale':scale,'profile_sha256':digest(PROFILE),'reference_observation':plan['reference_observation'],'exposure_scale':preset['edge'].get('exposure_scale',1.),'widths':measurements},indent=2))
    return cfg

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--plan',required=True);p.add_argument('--output',required=True);a=p.parse_args();prepare(a.plan,a.output)
