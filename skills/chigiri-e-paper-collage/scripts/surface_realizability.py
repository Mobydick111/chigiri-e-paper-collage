"""Located reference-effect provenance; pixel fidelity remains a visual judgment."""
import math

POLICY = 'surface_realizability_policy_version'
CHECK = 'surface_realizability'

PROMPT = """SURFACE AND LIGHT REALISATION
Each paper is a flat, rigid 2D crop of its assigned source. Existing printed shading, relief, reflections or gradients may remain, with their original spatial relationships; cropping, rotation, uniform scaling and bounded nonspatial grading do not bend or re-light that print. State only source features actually observed at a located patch. Sparse scratches do not authorize an all-over crackle pattern, and irregular ribs do not authorize newly regularized or fanned rays.
Express new object form or colour changes with separately cut source-supported papers. Do not add within-paper volume shading, concavity lightmaps, highlights, folds or texture to make a depicted object look round, glossy or deep. A genuine source gradient is valid without extra grain or a blanket flat-colour treatment.
New paper-core exposure belongs only to real cut edges. New contact/cast shadows must be reproducible from declared paper or paper-group alpha contours under a consistent light direction, with recorded offset, blur and strength. They describe layer overlap, not new curvature, curled paper or object-volume lighting. Keep source-internal shading distinct from these renderer-added effects.
The supplied artwork is a design reference, not extra stock or proof that its surfaces are realizable. Remove existing unsupported marks, gradients and shadows identified by the repair feedback; 'preserve unaffected areas' never protects a named defect."""


def check_version(record):
    """Every current run and frozen request records this marker."""
    if record.get(POLICY) != 1 or type(record.get(POLICY)) is not int:
        raise ValueError('surface realizability policy differs from the frozen request')


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label+' required')


def _box(value, label):
    if (not isinstance(value, list) or len(value) != 4
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in value)):
        raise ValueError(label+' must be normalized [x,y,w,h]')
    x, y, w, h = value
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > 1 or y+h > 1:
        raise ValueError(label+' outside image')


def validate(review, brief, sources, evidence_regions=None):
    """Reject missing provenance or unsupported renderer operations before guides.

    Inspect every material region, including effects absent from its trial crop.
    An empty effects list is valid for an inspected region with no salient effect;
    neither an empty list nor these structural checks certify visual accuracy.
    """
    check = review.get('checks', {}).get(CHECK, {})
    if check.get('status') not in ('pass', 'fail', 'uncertain'):
        raise ValueError('located reference observations required: '+CHECK)
    _text(check.get('observation'), CHECK+' observation')
    assignments = {r['id']: r['source_crop_id'] for r in brief['material_regions']}
    evidence_regions = (evidence_regions if evidence_regions is not None else
                        [dict(group=k,material_region_id=k) for k in assignments])
    group_ids = {r['group']:r.get('material_region_id',r['group']) for r in evidence_regions}
    if len(group_ids) != len(assignments) or set(group_ids.values()) != set(assignments):
        raise ValueError('surface evidence must bind every assigned material region')
    rows = review.get('material_regions', [])
    if (len(rows) != len(assignments)
            or {r.get('group') for r in rows} != set(group_ids)):
        raise ValueError('surface review must inspect every assigned material region')
    passed = check['status'] == 'pass'
    shadow_direction = None
    for row in rows:
        region = group_ids[row['group']]
        _text(row.get('surface_observation'), 'full-region surface observation: '+region)
        effects = row.get('surface_effects')
        if not isinstance(effects, list):
            raise ValueError('surface_effects list required: '+region)
        for effect in effects:
            if not isinstance(effect, dict):
                raise ValueError('surface effect must be an object')
            _text(effect.get('appearance'), 'surface effect appearance')
            _text(effect.get('observation'), 'surface effect realization observation')
            _box(effect.get('artwork_bbox'), 'surface effect artwork_bbox')
            status = effect.get('status')
            if status not in ('pass', 'fail', 'uncertain'):
                raise ValueError('surface effect status required')
            passed = passed and status == 'pass'
            kind = effect.get('kind')
            if kind == 'source_print':
                crop = effect.get('source_crop_id')
                if crop != assignments[region] or crop not in sources:
                    raise ValueError('surface effect must use its assigned source crop')
                _box(effect.get('source_bbox'), 'surface effect source_bbox')
            elif kind == 'cut_arrangement':
                if effect.get('operation') != 'separate_flat_cuts':
                    raise ValueError('new form/colour requires separate_flat_cuts')
                ids = effect.get('region_ids')
                if (not isinstance(ids, list) or not ids or region not in ids
                        or any(k not in assignments for k in ids)):
                    raise ValueError('cut arrangement must name its assigned material regions')
            elif kind == 'paper_edge':
                if effect.get('operation') != 'v6_paper_edge':
                    raise ValueError('paper effect requires v6_paper_edge')
            elif kind == 'contact_shadow':
                if effect.get('operation') != 'alpha_contact_shadow':
                    raise ValueError('shadow must use alpha_contact_shadow, not volume lighting')
                ids = effect.get('caster_region_ids')
                if (not isinstance(ids, list) or not ids
                        or any(k not in assignments for k in ids)):
                    raise ValueError('shadow must name declared caster material regions')
                direction = effect.get('shadow_direction')
                if (not isinstance(direction, list) or len(direction) != 2
                        or any(type(v) not in (int, float) or not math.isfinite(v) for v in direction)
                        or math.hypot(*direction) == 0):
                    raise ValueError('shadow_direction must be a finite nonzero [dx,dy]')
                length = math.hypot(*direction)
                unit = [v/length for v in direction]
                if shadow_direction is not None and sum(a*b for a,b in zip(unit,shadow_direction)) < .999:
                    raise ValueError('renderer-added shadows require one consistent direction')
                shadow_direction = unit
            elif kind == 'unsupported':
                if status == 'pass':
                    raise ValueError('unsupported surface effects cannot pass')
            else:
                raise ValueError('unknown surface realization kind')
            if status != 'pass':
                _text(effect.get('required_change'), 'remove/replace the existing unsupported effect')
    return passed
