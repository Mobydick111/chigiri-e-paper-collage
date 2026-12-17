"""Actual source-footprint evidence and hash-bound per-piece visual decisions.

A candidate search never produces a pass. A failed raw crop cannot be approved
unchanged in a later assembly, even after different grading, edges or filenames.
"""
from pathlib import Path
from collections import Counter
import hashlib,json,math
import cv2,numpy as np
from PIL import Image,ImageDraw


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def fingerprint(layer):
    payload={'source':sha(layer['source']['path']),'affine':layer['source_from_local_affine'],'cut':sha(layer['cut_mask'])}
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()


def prepare(doc,output,scale=1.,*,image_pool=None):
    """Draw evidence on copies of a command's shared, unmodified source RGB."""
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    ref=Image.open(doc['reference']['path']).convert('RGB');records={}
    remaining=Counter(Path(l['source']['path']).resolve() for l in doc['layers']) if image_pool is None else None
    image_pool={} if image_pool is None else image_pool
    for l in doc['layers']:
        key=l['id'];path=Path(l['source']['path']).resolve()
        if path not in image_pool:
            with Image.open(path) as opened:image_pool[path]=opened.convert('RGB')
        # Retire locally loaded originals at last use. A caller's shared stock
        # always needs a copy before annotations and thumbnailing.
        if remaining is not None:remaining[path]-=1
        source=image_pool.pop(path) if remaining is not None and remaining[path]==0 else image_pool[path].copy()
        cut=np.asarray(Image.open(l['cut_mask']))>127
        contours,_=cv2.findContours(np.uint8(cut),cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        m=np.asarray(l['source_from_local_affine']).reshape(2,3);draw=ImageDraw.Draw(source)
        for c in contours:
            xy=c[:,0,:];xy=np.c_[xy,np.ones(len(xy))]@m.T
            if len(xy)>1:draw.line([tuple(v) for v in np.vstack([xy,xy[:1]])],fill=(255,50,0),width=2)
        source.thumbnail((460,300));x,y=l['destination_xy'];w,h=l['size']
        raw=Image.open(l['ungraded_piece']).convert('RGBA');raw.putalpha(Image.fromarray(np.uint8(cut)*255))
        graded=Image.open(l['piece']).convert('RGBA');reference=ref.crop((x,y,x+w,y+h)).convert('RGBA')
        # Never shrink a large piece silently: sheet expands to keep native final pixels.
        fw,fh=max(1,round(w*scale)),max(1,round(h*scale));colw=max(460,fw+12);height=340+fh
        sheet=Image.new('RGB',(colw*3,height),(235,231,219));d=ImageDraw.Draw(sheet)
        sheet.paste(source,(8,28));d.text((8,8),key+' SOURCE / red actual cut',fill='black')
        for col,(label,im) in enumerate([('RAW at final scale',raw),('GRADED at final scale',graded),('REFERENCE at same scale',reference)]):
            d.text((col*colw+8,312),label,fill='black');im=im.resize((fw,fh),Image.Resampling.LANCZOS);sheet.paste(im,(col*colw+8,334),im)
        path=output/f'{key}.png';sheet.save(path)
        records[key]={'fingerprint':fingerprint(l),'sheet':str(path.resolve()),'sheet_sha256':sha(path),'piece_sha256':sha(l['piece']),'final_scale':scale}
    record={'status':'NEEDS_AGENT_REVIEW','reference_sha256':sha(doc['reference']['path']),'pieces':records}
    (output/'index.json').write_text(json.dumps(record,indent=2));return record


def review(evidence,decisions,history_path):
    """Persist failures; return issues. No score or legal-allocation auto-pass."""
    history_path=Path(history_path)
    history=json.loads(history_path.read_text()) if history_path.exists() else []
    rejected={r['fingerprint'] for r in history if r['raw_readability'] in ('fail','uncertain')}
    issues=[]
    decisions=decisions if isinstance(decisions,dict) else {}
    for key,item in evidence['pieces'].items():
        d=decisions.get(key,{})
        if not isinstance(d,dict):d={}
        if not Path(item['sheet']).is_file() or sha(item['sheet'])!=item['sheet_sha256']:
            issues.append(f'{key}: evidence changed');continue
        if d.get('fingerprint')!=item['fingerprint'] or d.get('sheet_sha256')!=item['sheet_sha256']:
            issues.append(f'{key}: missing/stale individual material review');continue
        statuses=[d.get(k) for k in ('raw_readability','final_readability','reference_fit')]
        if any(v not in ('pass','fail','uncertain') for v in statuses) or not isinstance(d.get('observation'),str) or not d['observation'].strip():
            issues.append(f'{key}: incomplete visual observation');continue
        if item['fingerprint'] in rejected:
            issues.append(f'{key}: unchanged previously rejected raw crop; select new source footprint')
        if any(v!='pass' for v in statuses):issues.append(f'{key}: unresolved material readability/reference fit')
        row={'id':key,'fingerprint':item['fingerprint'],**{k:d[k] for k in ('raw_readability','final_readability','reference_fit','observation')}}
        if row not in history:history.append(row)
    history_path.parent.mkdir(parents=True,exist_ok=True);history_path.write_text(json.dumps(history,indent=2))
    return issues
