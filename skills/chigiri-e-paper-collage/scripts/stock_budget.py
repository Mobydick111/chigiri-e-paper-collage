"""Source-stock preflight: distinguish proven shortages from packing estimates."""
from __future__ import annotations

import math
import cv2
import numpy as np


# Initial planning estimate, not a measured packing law for arbitrary cut shapes.
PACKING_EFFICIENCY = .7
ANGLES = (0, 45, 90, 135)


def validate_demand(value):
    if not isinstance(value, dict):
        raise ValueError('material_regions.stock_demand is required')
    def size(values, name):
        if (not isinstance(values, list) or len(values) != 2
                or any(type(v) is not int or v <= 0 for v in values)):
            raise ValueError('stock_demand.'+name+' must be two positive pixel integers')
        return values
    width, height = size(value.get('extent_px'), 'extent_px')
    area = value.get('area_px')
    if type(area) not in (int, float) or not math.isfinite(area) or not 0 < area <= width*height:
        raise ValueError('stock_demand.area_px must be positive and within extent_px')
    if type(value.get('pieces')) is not int or value['pieces'] < 1:
        raise ValueError('stock_demand.pieces must be a positive integer')
    largest = value.get('largest_piece')
    if not isinstance(largest, dict) or largest.get('shape') not in ('rectangle', 'ellipse', 'triangle'):
        raise ValueError('stock_demand.largest_piece needs rectangle, ellipse or triangle')
    w, h = size(largest.get('size_px'), 'largest_piece.size_px')
    if w > width or h > height:
        raise ValueError('stock_demand.largest_piece must fit extent_px')
    trial = value.get('located_trial')
    if trial is not None:
        center = trial.get('center') if isinstance(trial, dict) else None
        angle = trial.get('rotation_degrees') if isinstance(trial, dict) else None
        if (not isinstance(center, list) or len(center) != 2
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in center)
                or type(angle) not in (int, float) or not -180 <= angle <= 180):
            raise ValueError('stock_demand.located_trial needs a normalized crop center and rotation in degrees')
    colour = value.get('stock_colour')
    if colour is not None:
        lab = colour.get('lab') if isinstance(colour, dict) else None
        if (not isinstance(lab, list) or len(lab) != 3
                or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 255 for v in lab)):
            raise ValueError('stock_demand.stock_colour.lab must use finite 8-bit Lab values')
        tolerance = colour.get('tolerance')
        if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError('stock_demand.stock_colour.tolerance must be positive Delta E76')
    return value


def standard_lab(encoded):
    result = np.asarray(encoded, dtype=np.float32).copy()
    result[..., 0] *= 100/255
    result[..., 1:] -= 128
    return result


def _usable(entry, demand):
    valid = np.ones(entry['_rgb'].shape[:2], bool)
    if entry.get('_valid') is not None:
        valid &= entry['_valid'] > 0
    for a,b,c,d in entry.get('unavailable_xyxy',[]):
        valid[b:d,a:c]=False
    colour = demand.get('stock_colour')
    if colour:
        lab = standard_lab(cv2.cvtColor(entry['_rgb'], cv2.COLOR_RGB2LAB))
        valid &= np.linalg.norm(lab-standard_lab(colour['lab']), axis=2) <= colour['tolerance']
    return valid


def _kernel(largest, scale, margin, q):
    # Scale the intended paper, keeping the physical overlap allowance fixed.
    width, height = [max(1, math.ceil(v*scale/q)) for v in largest['size_px']]
    pad = math.ceil(margin/q)
    shape = np.zeros((height, width), np.uint8)
    if largest['shape'] == 'rectangle':
        shape[:] = 1
    elif largest['shape'] == 'ellipse':
        cv2.ellipse(shape, ((width-1)//2, (height-1)//2),
                    (max(0, (width-1)//2), max(0, (height-1)//2)), 0, 0, 360, 1, -1)
    else:
        cv2.fillConvexPoly(shape, np.int32([[width//2, 0], [width-1, height-1], [0, height-1]]), 1)
    shape = np.pad(shape, pad)
    if pad:
        shape = cv2.dilate(shape, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*pad+1, 2*pad+1)))
    return shape


def located_trial(entry, demand, sampling_algorithm):
    """Sample the intended source location at the planned delivery size."""
    from PIL import Image
    from material_candidates import conservative_footprint, _footprint_binding
    from programmatic_render import sample_source

    largest = demand['largest_piece']
    width, height = largest['size_px']
    placement = demand.get('located_trial')
    center = placement['center'] if placement else [.5, .5]
    angle = placement['rotation_degrees'] if placement else 0
    detail = min(1., *entry['detail_per_effective'])
    radians = math.radians(angle)
    x_axis, y_axis = math.cos(radians)/detail, math.sin(radians)/detail
    linear = np.array([[x_axis, -y_axis], [y_axis, x_axis]])
    origin = np.asarray(center)*entry['effective_size'] - linear @ np.array([width/2, height/2])
    transform = np.column_stack((linear, origin)).ravel().tolist()
    report = dict(location='planned' if placement else 'crop_centre', center=center,
                  rotation_degrees=angle, shape=largest['shape'], actual_size_px=[width, height],
                  source_from_trial_affine=transform, sampling_algorithm=sampling_algorithm)
    # Avoid allocating a trial larger than can fit even along the crop diagonal.
    if max(width, height)/detail > math.hypot(*entry['effective_size']):
        return None, dict(report, status='NO_FIT', issue='Planned size exceeds the available native detail')
    mask = _kernel(largest, 1, 0, 1)
    try:
        footprint = conservative_footprint(entry, mask, transform, sampling_algorithm)
    except ValueError as exc:
        return None, dict(report, status='NO_FIT', issue=str(exc))
    image = sample_source(entry['_image'], (width, height), transform, sampling_algorithm).convert('RGBA')
    image.putalpha(Image.fromarray(mask*255))
    return image, dict(report, status='INSPECT', footprint=_footprint_binding(footprint))


def _fits(valid, largest, scale, margin, q):
    if max(largest['size_px'])*scale/q > math.hypot(*valid.shape):
        return False
    base = _kernel(largest, scale, margin, q)
    height, width = base.shape
    for angle in ANGLES:
        if angle == 0:
            kernel = base
        else:
            radians = math.radians(angle)
            w = math.ceil(abs(width*math.cos(radians))+abs(height*math.sin(radians)))+2
            h = math.ceil(abs(height*math.cos(radians))+abs(width*math.sin(radians)))+2
            transform = cv2.getRotationMatrix2D(((width-1)/2, (height-1)/2), angle, 1)
            transform[:, 2] += [(w-width)/2, (h-height)/2]
            kernel = cv2.warpAffine(base, transform, (w, h), flags=cv2.INTER_NEAREST)
        yy, xx = np.where(kernel)
        kernel = kernel[yy.min():yy.max()+1, xx.min():xx.max()+1]
        if kernel.shape[0] > valid.shape[0] or kernel.shape[1] > valid.shape[1]:
            continue
        eroded = cv2.erode(np.uint8(valid), kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
        if eroded.any():
            return True
    return False


def _single_piece(valid, largest, margin, q):
    fits = _fits(valid, largest, 1, margin, q)
    scale = 1.
    below = False
    if not fits:
        low, high = .1, 1.
        below = not _fits(valid, largest, low, margin, q)
        if below:
            scale = 0.
        else:
            for _ in range(7):
                middle = (low+high)/2
                if _fits(valid, largest, middle, margin, q):
                    low = middle
                else:
                    high = middle
            scale = low
    return dict(found=fits, searched_angles=list(ANGLES), search_lower_scale=.1,
                below_search_range=below, found_size_px=[math.floor(v*scale) for v in largest['size_px']],
                note='Approximate shape at sampled angles; not a global maximum or a simultaneous allocation.')


def _shared_shape_trial(members, width, height, margin):
    """Place representative largest cuts against the same coarse sheet map."""
    ratio=min(1.,384/max(width,height))
    dw,dh=max(1,round(width*ratio)),max(1,round(height*ratio))
    occupied=np.zeros((dh,dw),np.uint8)
    placed=[]; unresolved=[]
    order=sorted(members,key=lambda m:(not m[0]['single_piece']['found'],
        -math.prod(m[0]['limits']['largest_piece']['size_px'])/m[3]**2,m[0]['region']))
    for row,entry,valid,q in order:
        if not row['single_piece']['found']:
            unresolved.append(row['region']);continue
        x,y,w,h=entry['source']['source_bbox']
        left,top=round(x*dw),round(y*dh)
        right,bottom=min(dw,max(left+1,round((x+w)*dw))),min(dh,max(top+1,round((y+h)*dh)))
        area=occupied[top:bottom,left:right]
        if not area.size:
            unresolved.append(row['region']);continue
        usable=cv2.resize(valid.astype(np.float32),(area.shape[1],area.shape[0]),interpolation=cv2.INTER_AREA)
        blocked=np.uint8((usable<.999)|(area>0))
        shape=_kernel(row['limits']['largest_piece'],1,margin,q)
        shape=cv2.resize(shape,(max(1,math.ceil(shape.shape[1]*area.shape[1]/valid.shape[1])),
                                max(1,math.ceil(shape.shape[0]*area.shape[0]/valid.shape[0]))),
                         interpolation=cv2.INTER_NEAREST)
        if not shape.any():
            unresolved.append(row['region']);continue
        for turns in (0,1):
            cut=np.ascontiguousarray(np.rot90(shape,turns))
            if any(a>b for a,b in zip(cut.shape,area.shape)):
                continue
            scores=cv2.matchTemplate(blocked,cut,cv2.TM_CCORR)
            fits=np.flatnonzero(scores<.5)
            if len(fits):
                cy,cx=divmod(int(fits[0]),scores.shape[1]); ch,cw=cut.shape
                area[cy:cy+ch,cx:cx+cw]|=cut
                placed.append(row['region'])
                break
        else:
            unresolved.append(row['region'])
    return dict(status='RISK' if unresolved else 'ESTIMATE', placed_region_ids=placed,
                unresolved_region_ids=unresolved, grid_size=[dw,dh],
                note='Approximate joint trial of one largest cut per region. An unresolved trial does not prove shortage.')


def evaluate(brief, records, index, canvas, preset):
    margin = math.ceil(max(canvas)*preset['edge'].get('max_retreat_ratio', .0045)+3)
    rows, groups = [], {}
    for region in brief['material_regions']:
        demand = validate_demand(region.get('stock_demand'))
        entry = index[region['source_crop_id']]
        valid = _usable(entry, demand)
        q = min(1., *entry['detail_per_effective'])
        usable = float(valid.sum())*q*q
        n, area = demand['pieces'], demand['area_px']
        estimate = n*(math.sqrt(area/n)+2*margin)**2/PACKING_EFFICIENCY
        single = _single_piece(valid, demand['largest_piece'], margin, q)
        status = 'INSUFFICIENT' if area > usable else ('RISK' if estimate > usable or not single['found'] else 'PASS')
        row = dict(region=region['id'], source_crop_id=region['source_crop_id'], status=status,
                   visible_demand_px=area, estimated_demand_px=estimate, usable_px=usable,
                   capacity_shortfall_px=max(0.,area-usable),
                   margin_px=margin, single_piece=single,
                   limits=dict(pieces=n, extent_px=demand['extent_px'], largest_piece=demand['largest_piece']),
                   suggestion='Enlarge the same-photo window, adjust size/cut arrangement, or add crops only within user/source restrictions; fewer pieces do not necessarily save stock.')
        rows.append(row)
        groups.setdefault(entry['_inventory_identity'], []).append((row, entry, valid, q))
    shared = []
    for identity, members in groups.items():
        if len(members) < 2:
            continue
        width, height = members[0][1]['_inventory_size']
        union = np.zeros((height, width), np.float32)
        for row, entry, valid, q in members:
            x, y, w, h = entry['source']['source_bbox']
            left, top = math.floor(x*width), math.floor(y*height)
            right, bottom = min(width,math.ceil((x+w)*width)), min(height,math.ceil((y+h)*height))
            mapped = cv2.resize(np.float32(valid), (right-left, bottom-top), interpolation=cv2.INTER_AREA)
            # Charge a whole cell if any portion is eligible. Rounding a crop
            # inward or sampling a single pixel can turn a risk into a false
            # proof of shortage for an enhanced, resampled source.
            mapped = np.float32(mapped>0) * (valid.size*q*q/(w*width*h*height))
            target = union[top:bottom, left:right]
            np.maximum(target, mapped, out=target)
        usable = float(union.sum(dtype=np.float64))
        visible = sum(row['visible_demand_px'] for row, *_ in members)
        estimate = sum(row['estimated_demand_px'] for row, *_ in members)
        status = 'INSUFFICIENT' if visible > usable else ('RISK' if estimate > usable else 'PASS')
        trial=_shared_shape_trial(members,width,height,margin) if status!='INSUFFICIENT' else None
        if status=='PASS' and trial['status']=='RISK':
            status='RISK'
        shared.append(dict(identity=identity, regions=[row['region'] for row, *_ in members],
                           usable_px=usable, visible_demand_px=visible, estimated_demand_px=estimate,
                           capacity_shortfall_px=max(0.,visible-usable), status=status, joint_shape_trial=trial))
        if status != 'PASS':
            for row, *_ in members:
                if row['status'] != 'INSUFFICIENT':
                    row['status'] = status
    status = 'INSUFFICIENT' if any(r['status'] == 'INSUFFICIENT' for r in rows) else (
        'RISK' if any(r['status'] == 'RISK' for r in rows) else 'PASS')
    return dict(version=1, ok=status != 'INSUFFICIENT', status=status, regions=rows, shared_sheets=shared,
                required_trial_regions=[r['region'] for r in rows if r['status'] == 'RISK'])


def shortage_message(report):
    details = []
    for row in report['regions']:
        if row['status'] != 'INSUFFICIENT':
            continue
        details.append(f"{row['region']}: visible demand {row['visible_demand_px']}, estimated {row['estimated_demand_px']:.0f}, "
                       f"supply {row['usable_px']:.0f}, sampled single-piece fit {row['single_piece']['found_size_px']}; {row['suggestion']}")
    for row in report['shared_sheets']:
        if row['status']=='INSUFFICIENT':
            details.append(f"shared sheet ({', '.join(row['regions'])}): combined visible demand {row['visible_demand_px']}, union supply {row['usable_px']:.0f}")
    return 'stock budget insufficient: '+'; '.join(details)
