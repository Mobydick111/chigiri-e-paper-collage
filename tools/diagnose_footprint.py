"""Compare recorded inputs with historical OpenCV occupancy, for diagnosis only."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/chigiri-e-paper-collage/scripts'))

from freeze_environment import snapshot
from material_candidates import conservative_footprint
from programmatic_render import disk, sampling_support_radius


def historical_opencv(entry, cut, affine, sampling):
    """Historical full warp/dilate/nearest resize, never an acceptance oracle."""
    source = cv2.warpAffine(np.uint8(cut), np.float32(affine).reshape(2,3),
                            entry['_image'].size, flags=cv2.INTER_NEAREST)>0
    radius = sampling_support_radius(affine,sampling)
    source = cv2.dilate(np.uint8(source),disk(radius))>0
    if entry['_valid'] is not None and np.any(source&~entry['_valid']):
        raise ValueError('historical source support leaves valid material mask')
    for a,b,c,d in entry['unavailable_xyxy']:
        if source[b:d,a:c].any():
            raise ValueError('historical footprint intersects unavailable region')
    rec = entry['source'];ow,oh = rec['inventory_size']
    x,y,w,h = rec['source_bbox'];pw,ph = max(1,round(w*ow)),max(1,round(h*oh))
    parent = cv2.resize(np.uint8(source),(pw,ph),interpolation=cv2.INTER_NEAREST)>0
    ys,xs = np.where(parent)
    if not len(xs):
        raise ValueError('historical footprint vanished')
    a,b,c,d = int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)
    left,top = round(x*ow),round(y*oh)
    return dict(bbox=[left+a,top+b,left+c,top+d],_mask=parent[b:d,a:c])


def diagnose(input_dir, output_dir):
    folder = Path(input_dir);cfg = json.loads((folder/'input.json').read_text())
    cut = np.load(folder/'cut.npy',allow_pickle=False)
    affine = np.load(folder/'affine.npy',allow_pickle=False)
    valid = np.load(folder/cfg['valid_file'],allow_pickle=False) if cfg['valid_file'] else None
    entry = dict(_image=Image.new('RGB',tuple(cfg['source_size'])),source=cfg['source_record'],
                 original_raw_size=cfg['original_raw_size'],_valid=valid,
                 unavailable_xyxy=cfg['unavailable_xyxy'])
    out = Path(output_dir);out.mkdir(parents=True,exist_ok=False)
    report = dict(environment=snapshot(),
                  input_sha256={name:hashlib.sha256((folder/name).read_bytes()).hexdigest()
                                for name in ['input.json','cut.npy','affine.npy']+([cfg['valid_file']] if cfg['valid_file'] else [])},
                  interpretation='Historical OpenCV output is runtime-dependent diagnostic evidence, not a physical correctness oracle.')
    for name,function in [('canonical',conservative_footprint),('historical_opencv',historical_opencv)]:
        try:
            value = function(entry,cut,affine,cfg['sampling'])
        except ValueError as error:
            report[name] = dict(status='REJECTED',reason=str(error))
        else:
            np.save(out/(name+'.npy'),value['_mask'])
            report[name] = dict(status='CALCULATED',bbox=value['bbox'],
                                occupied_pixels=int(value['_mask'].sum()))
    (out/'diagnostic.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return dict(status='FOOTPRINT_DIAGNOSTIC',report=str((out/'diagnostic.json').resolve()),
                canonical=report['canonical'],historical_opencv=report['historical_opencv'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args = parser.parse_args()
    print(json.dumps(diagnose(args.input_dir,args.output_dir),ensure_ascii=False))


if __name__=='__main__':
    main()
