"""Versioned planning contract for composition; no aesthetic scoring or mutation."""
from __future__ import annotations


COMPOSITION_POLICY_VERSION = 1
COMPOSITION_REVIEW_CHECKS = (
    "composition", "style_preservation", "preset_background_and_space",
)
FINAL_LAYOUT_CHECKS = ("composition", "preset_background_and_space")
# Judged on the actual assembled collage; a fail or uncertain blocks ACCEPT and
# routes to a located repair before delivery.
FINAL_READING_CHECKS = ("subject_readability", "value_structure")
REFERENCE_COMPOSITION_REVIEW_CHECKS = ("style_preservation", "subject_readability")
CANVASES = {"landscape": [1536, 1024], "portrait": [1024, 1536]}
FRAME_SIDES = {"left", "right", "top", "bottom"}


def reference_checks(checks: dict) -> dict:
    """Canvas placement and SUPPORT space are judged on the real assembly."""
    return {key: row for key, row in checks.items() if key not in FINAL_LAYOUT_CHECKS}


def check_version(run: dict) -> None:
    """Every current run records this marker; anything else is not a current run."""
    version = run.get("composition_policy_version")
    if type(version) is not int or version != COMPOSITION_POLICY_VERSION:
        raise ValueError(f"unsupported composition_policy_version: {version!r}")


def _text(value, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def validate_spatial_plan(composition):
    relations = composition.get("spatial_relationships")
    if not isinstance(relations, list) or not 2 <= len(relations) <= 3:
        raise ValueError("composition.spatial_relationships needs two or three defining spatial relationships")
    for relation in relations:
        _text(relation, "composition.spatial_relationships entry")
    if len({relation.strip().casefold() for relation in relations}) != len(relations):
        raise ValueError("composition.spatial_relationships must be distinct")


def validate_spatial_review(structure, planned):
    """Require a located visual judgment for each relationship in the frozen plan."""
    relations = structure.get("relations")
    if not isinstance(relations, dict) or len(relations) < 2:
        raise ValueError("subject_and_structure.relations needs at least two observed spatial relationships")
    if not set(planned).issubset(relations):
        raise ValueError("subject_and_structure.relations must cover each planned spatial relationship")
    for relation, result in relations.items():
        _text(relation, "spatial relationship")
        if not isinstance(result, dict) or result.get("status") not in ("pass", "fail", "uncertain"):
            raise ValueError("each spatial relationship needs a visual review status")
        _text(result.get("observation"), "spatial relationship observation")
        if structure["status"] == "pass" and result["status"] != "pass":
            raise ValueError("subject_and_structure cannot pass with an unresolved spatial relationship")


def validate_composition_brief(brief: dict, run: dict) -> dict:
    """Validate planning completeness, never infer quality from object counts."""
    check_version(run)
    candidates = brief.get("composition_candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("composition_candidates must be a non-empty list")
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"composition_candidates[{index}] must be an object")
        _text(candidate.get("summary"), f"composition_candidates[{index}].summary")
    _text(brief.get("composition_selection_reason"), "composition_selection_reason")

    visual = brief.get("visual_plan")
    composition = visual.get("composition") if isinstance(visual, dict) else None
    if not isinstance(composition, dict):
        raise ValueError("visual_plan.composition must be an object")
    for field in ("state", "structure_or_relationship", "viewpoint", "placement", "support_space"):
        _text(composition.get(field), f"visual_plan.composition.{field}")
    validate_spatial_plan(composition)
    if composition.get("background_policy") != "preset_only":
        raise ValueError("visual_plan.composition.background_policy must be preset_only")

    framing = composition.get("framing")
    if not isinstance(framing, dict):
        raise ValueError("visual_plan.composition.framing must be an object")
    _text(framing.get("description"), "visual_plan.composition.framing.description")
    contacts = framing.get("frame_contacts")
    if not isinstance(contacts, list) or any(not isinstance(side, str) or side not in FRAME_SIDES for side in contacts):
        raise ValueError("frame_contacts must be a list of left, right, top or bottom")
    if len(set(contacts)) != len(contacts):
        raise ValueError("frame_contacts must not repeat a side")

    canvas = composition.get("canvas")
    if (not isinstance(canvas, list) or len(canvas) != 2
            or any(type(value) is not int for value in canvas)
            or canvas not in CANVASES.values()):
        raise ValueError("composition canvas must be [1536, 1024] or [1024, 1536]")
    delivery_canvas = visual.get("delivery_canvas")
    if delivery_canvas is not None and delivery_canvas != canvas:
        raise ValueError("visual_plan.delivery_canvas must match visual_plan.composition.canvas")
    orientation = "landscape" if canvas[0] > canvas[1] else "portrait"
    requested = run.get("requested_orientation", run.get("orientation", "auto"))
    if requested not in {"auto", "landscape", "portrait"}:
        raise ValueError("orientation must be auto, portrait, or landscape")
    if requested != "auto" and requested != orientation:
        raise ValueError("composition canvas conflicts with explicitly requested orientation")
    return {"canvas": list(canvas), "orientation": orientation,
            "frame_contacts": list(contacts)}
