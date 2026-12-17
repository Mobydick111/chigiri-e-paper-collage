"""Require composition and colour decisions before asking the image model."""

REVIEW_CHECKS = ('observed_detail_and_rhythm', 'subject_colour_accuracy', 'colour_harmony')
REALISATION_METHODS = frozenset({
    'cut_shape', 'cut_arrangement', 'native_print', 'colour_relationship',
})


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(field+' must be nonempty text')


def validate(brief, run):
    """Check planning completeness and bindings, never assign an aesthetic score."""
    regions = brief.get('material_regions')
    if not isinstance(regions, list) or not regions:
        raise ValueError('material_regions must assign the observed parts before generation')
    assignments = {}
    for row in regions:
        if not isinstance(row, dict):
            raise ValueError('material_regions entries must bind parts to source crops')
        for field in ('id', 'target_region', 'source_crop_id'):
            _text(row.get(field), 'material_regions.'+field)
        if row['id'] in assignments:
            raise ValueError('material_regions must have unique IDs')
        from stock_budget import validate_demand
        validate_demand(row.get('stock_demand'))
        assignments[row['id']] = row['source_crop_id']
    visual = brief['visual_plan']
    development = visual.get('composition_development')
    if not isinstance(development, dict):
        raise ValueError('visual_plan.composition_development is required before generation')
    for field in ('observed_structure', 'internal_rhythm', 'selection_basis'):
        _text(development.get(field), 'composition_development.'+field)
    details = development.get('protected_details')
    if not isinstance(details, list) or not details:
        raise ValueError('composition_development.protected_details must name observed details')
    for detail in details:
        _text(detail, 'composition_development.protected_details item')
    simplifications = development.get('simplifications')
    if not isinstance(simplifications, list):
        raise ValueError('composition_development.simplifications must be a list; [] means none')
    for item in simplifications:
        if not isinstance(item, dict):
            raise ValueError('each simplification needs a located change and artistic reason')
        for field in ('change', 'artistic_reason', 'preserved_relationships'):
            _text(item.get(field), 'composition_development.simplifications.'+field)
    colour = visual.get('colour_plan')
    if not isinstance(colour, dict):
        raise ValueError('visual_plan.colour_plan is required before generation')
    for field in ('harmony', 'value_structure', 'temperature_and_chroma', 'accent_policy', 'support_relationship'):
        _text(colour.get(field), 'colour_plan.'+field)
    palettes = colour.get('subject_colours')
    if not isinstance(palettes, list) or not palettes:
        raise ValueError('colour_plan.subject_colours must describe actual subject colours')
    covered = set()
    for row in palettes:
        if not isinstance(row, dict):
            raise ValueError('subject_colours entries must bind observed and target colours to material regions')
        region = row.get('region_id')
        if region not in assignments or row.get('source_crop_id') != assignments[region]:
            raise ValueError('colour_plan must use each region\'s assigned source crop')
        covered.add(region)
        for field in ('observed', 'target', 'grading_intent'):
            _text(row.get(field), 'colour_plan.subject_colours.'+field)
    if covered != set(assignments):
        raise ValueError('colour_plan must cover every assigned material region')
    _validate_development(brief, assignments, development, details)


def _validate_development(brief, assignments, development, details):
    """Require source-aware alternatives and detail methods, not a quality score.

    Text and source bindings expose the Agent's reasoning for visual review.
    They cannot prove that a proposed mark or cut actually exists in a photo.
    """
    crops = {row['id'] for row in brief.get('source_crops', [])
             if isinstance(row, dict) and isinstance(row.get('id'), str)}
    for row in brief['material_regions']:
        risks = row.get('reference_risks')
        if (not isinstance(risks, dict)
                or any(type(risks.get(field)) is not bool
                       for field in ('large_plane', 'identity_detail', 'surface_risk'))):
            raise ValueError('material_regions.reference_risks must declare large_plane, identity_detail and surface_risk booleans')
        _text(risks.get('reason'), 'material_regions.reference_risks.reason')
    candidates = brief.get('composition_candidates')
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= 3:
        raise ValueError('composition_candidates requires 2–3 fixed-subject alternatives (one with limitation)')
    if len(candidates) == 1:
        _text(brief.get('composition_candidate_limitation'), 'composition_candidate_limitation')
    summaries = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError('composition_candidates entries must be objects')
        _text(candidate.get('summary'), 'composition_candidates.summary')
        summary = ' '.join(candidate['summary'].split()).casefold()
        if summary in summaries:
            raise ValueError('composition_candidates must describe distinct alternatives')
        summaries.add(summary)
        opportunities = candidate.get('material_opportunities')
        if not isinstance(opportunities, list) or not opportunities:
            raise ValueError('each composition candidate needs material_opportunities')
        for opportunity in opportunities:
            if not isinstance(opportunity, dict):
                raise ValueError('material_opportunities entries must bind an observed feature to a picture role')
            if (not isinstance(opportunity.get('source_crop_id'), str)
                    or opportunity['source_crop_id'] not in crops):
                raise ValueError('material_opportunities must use an existing source_crop_id')
            for field in ('observed_feature', 'picture_role'):
                _text(opportunity.get(field), 'material_opportunities.'+field)

    realisations = development.get('detail_realisation')
    if not isinstance(realisations, list) or not realisations:
        raise ValueError('composition_development.detail_realisation must cover protected_details')
    covered = set()
    region_risks = {row['id']: row['reference_risks'] for row in brief['material_regions']}
    for row in realisations:
        if not isinstance(row, dict) or row.get('detail') not in details:
            raise ValueError('detail_realisation.detail must name a protected detail')
        covered.add(row['detail'])
        regions = row.get('region_ids')
        if (not isinstance(regions, list) or not regions
                or any(not isinstance(region, str) or region not in assignments for region in regions)
                or len(set(regions)) != len(regions)):
            raise ValueError('detail_realisation.region_ids must name distinct assigned material regions')
        if any(region_risks[region]['identity_detail'] is not True for region in regions):
            raise ValueError('protected-detail material regions must declare reference_risks.identity_detail true')
        if not isinstance(row.get('method'), str) or row['method'] not in REALISATION_METHODS:
            raise ValueError('detail_realisation.method must be cut_shape, cut_arrangement, native_print or colour_relationship')
        evidence = row.get('source_evidence')
        if not isinstance(evidence, list) or not evidence:
            raise ValueError('detail_realisation.source_evidence must record observed native features')
        assigned_crops = {assignments[region] for region in regions}
        evidenced_crops = set()
        for item in evidence:
            if (not isinstance(item, dict) or not isinstance(item.get('source_crop_id'), str)
                    or item['source_crop_id'] not in assigned_crops):
                raise ValueError('detail_realisation.source_evidence must use the regions\' assigned source_crop_id')
            _text(item.get('observed_feature'), 'detail_realisation.source_evidence.observed_feature')
            evidenced_crops.add(item['source_crop_id'])
        if evidenced_crops != assigned_crops:
            raise ValueError('detail_realisation.source_evidence must cover every named region\'s source crop')
    if covered != set(details):
        raise ValueError('composition_development.detail_realisation must cover every protected detail')
