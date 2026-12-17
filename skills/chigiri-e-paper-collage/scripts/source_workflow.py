"""Current workflow source preparation, frozen artistic prompts, and shared I/O.

Contains no generation/review state machine. Historical run orchestration lives
in the frozen baseline snapshot, outside the active skill package.
"""
from __future__ import annotations
from workflow_metrics import measured
from workflow_timing import timed
import hashlib
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageOps
from composition_policy import COMPOSITION_POLICY_VERSION


# Shared run initialisation, source resolution and atlas building.
# Historical callers use the frozen archive and must not import this copy.
RULES_VERSION = 15


WORKFLOW = "joint-outline-programmatic"


REFERENCE_ATLAS_SIZE = (2048, 2048)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


@measured('evidence_io')
def write_json(path: Path | str, value, *, compact=False) -> None:
    formatting = {'separators': (',', ':')} if compact else {'indent': 2}
    Path(path).write_text(json.dumps(value, ensure_ascii=False, **formatting) + "\n", encoding="utf-8")


def sha256(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_source(item: dict, material_path: Path | str, material: dict | None = None) -> Path:
    material_path = Path(material_path).resolve()
    material = material or read_json(material_path)
    path = Path(item["path"])
    if path.is_absolute():
        return path.resolve()
    root = Path(material.get("input_root", "."))
    if not root.is_absolute():
        root = material_path.parent / root
    return (root / path).resolve()


BACKEND_ORDER = ("chatgpt-imagegen", "openai-api")


def choose_backend(requested: str, unavailable_backends=()) -> str:
    if requested not in {"auto", *BACKEND_ORDER}:
        raise ValueError("backend must be auto, chatgpt-imagegen, or openai-api")
    unavailable = set(unavailable_backends)
    if unavailable - set(BACKEND_ORDER):
        raise ValueError("unknown unavailable backend")
    if requested != "auto":
        if requested in unavailable:
            raise ValueError(f"explicitly selected backend is unavailable: {requested}")
        return requested
    for backend in BACKEND_ORDER:
        if backend not in unavailable:
            return backend
    raise ValueError("no image backend is available")


def _select_support_background(output_dir: Path, background: str) -> dict:
    asset_root = Path(__file__).resolve().parents[1]
    manifest = read_json(asset_root / "assets" / "paper-backgrounds" / "manifest.json")
    record = next((item for item in manifest.get("backgrounds", []) if item.get("id") == background), None)
    if not record:
        raise ValueError(f"unknown SUPPORT background: {background}")
    source = (asset_root / record["path"]).resolve()
    if not source.is_file():
        raise ValueError(f"SUPPORT background is missing: {source}")
    destination = output_dir / "background-used.png"
    shutil.copy2(source, destination)
    return {
        "paper_id": record["id"],
        "palette_hex": record.get("palette_hex"),
        "path": str(destination.resolve()),
        "source_path": str(source),
        "sha256": sha256(destination),
    }


def initialize_run(
    material_path: Path,
    output_dir: Path,
    subject: str | None,
    backend: str = "auto",
    orientation: str = "auto",
    background: str = "warm_white",
    unavailable_backends=(),
) -> dict:
    if orientation not in {"auto", "portrait", "landscape"}:
        raise ValueError("orientation must be auto, portrait, or landscape")
    material_path = material_path.resolve()
    material = read_json(material_path)
    sources = material.get("source_images")
    if not isinstance(sources, list) or not sources:
        raise ValueError("material manifest contains no source_images")
    if len({item.get("id") for item in sources}) != len(sources) or any(not item.get("id") for item in sources):
        raise ValueError("material manifest source ids must be unique and non-empty")
    for item in sources:
        if not resolve_source(item, material_path, material).is_file():
            raise ValueError(f"source image is missing: {item.get('path')}")

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    forbidden = ("run.json", "generation-record.json", "subject-brief.json", "manifest.json")
    if any((output_dir / name).exists() for name in forbidden):
        raise ValueError("run records already exist; choose a new output directory")

    selected_backend = choose_backend(backend, unavailable_backends)
    if selected_backend == "openai-api":
        from generate_openai_image import load_config
        api_config = load_config()
    support = _select_support_background(output_dir, background)
    run = {
        "version": 1,
        "rules_version": RULES_VERSION,
        "workflow": WORKFLOW,
        "run_id": f"collage-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "status": "AWAITING_SUBJECT_BRIEF",
        "routing_policy": "builtin-then-user-api",
        "backend_order": list(BACKEND_ORDER),
        "backend": selected_backend,
        "model": api_config["model"] if selected_backend == "openai-api" else None,
        "gateway": "OpenAI" if selected_backend == "openai-api" else None,
        "material_manifest": str(material_path),
        "material_manifest_sha256": sha256(material_path),
        "requested_subject": subject,
        "orientation": orientation,
        "requested_orientation": orientation,
        "pixel_size": None,  # Actual output dimensions, populated by record_image.
        "support_background": support,
        "render_preset_default": "accepted-paper-v6.json",
        "reference_patch_version": 1,
        "grading_algorithm": "bounded-median-v1",
        "current_attempt": 0,
        "composition_policy_version": COMPOSITION_POLICY_VERSION,
    }
    generation_record = {
        "version": 1,
        "rules_version": RULES_VERSION,
        "workflow": WORKFLOW,
        "status": "AWAITING_SUBJECT_BRIEF",
        "subject_brief": None,
        "subject_brief_sha256": None,
        "selected_sources": [],
        "excluded_sources": [],
        "reference_atlases": [],
        "image_inputs": [],
        "base_prompt": None,
        "current_prompt": None,
        "current_generation_mode": None,
        "current_edit_base_image": None,
        "current_annotated_reference": None,
        "current_repair_regions": [],
        "current_repair_assets": [],
        "ready_attempt": None,
        "attempts": [],
    }
    write_json(output_dir / "run.json", run)
    write_json(output_dir / "generation-record.json", generation_record)
    return run


def _crop_box(bbox: list[float], width: int, height: int, padding: float = 0.0) -> tuple[int, int, int, int]:
    x, y, box_width, box_height = bbox
    left = max(0, int((x - padding) * width))
    top = max(0, int((y - padding) * height))
    right = min(width, int((x + box_width + padding) * width + 0.999))
    bottom = min(height, int((y + box_height + padding) * height + 0.999))
    return left, top, max(left + 1, right), max(top + 1, bottom)


@timed('reference.atlases')
def build_reference_atlases(
    root: Path,
    brief: dict,
    material_path: Path,
    material: dict,
    *,
    prepared_crops: bool = False,
) -> list[dict]:
    """Render high-resolution, source-traceable crop atlases for generation."""
    crops_by_id = {crop["id"]: crop for crop in brief["source_crops"]}
    source_by_id = {item["id"]: item for item in material["source_images"]}
    atlas_plan = brief["reference_atlases"]
    atlas_dir = root / "raw-reference-atlases"
    crop_dir = root / "raw-crops"
    crop_dir.mkdir(parents=True, exist_ok=True)
    atlas_dir.mkdir(parents=True, exist_ok=True)
    source_paths = {}
    for source_id in {crop["source_id"] for crop in brief["source_crops"]}:
        source = source_by_id[source_id]
        source_path = resolve_source(source, material_path, material)
        if not source_path.is_file():
            raise ValueError(f"original source is missing: {source_id}")
        expected_hash = source.get("sha256")
        if expected_hash and sha256(source_path) != expected_hash:
            raise ValueError(f"original source changed after material indexing: {source_id}")
        source_paths[source_id] = source_path
    records = []
    for atlas in atlas_plan:
        crop_ids = atlas["crop_ids"]
        crop_sizes = []
        for crop_id in crop_ids:
            crop_spec = crops_by_id[crop_id]
            source = source_by_id[crop_spec["source_id"]]
            box = _crop_box(crop_spec["bbox"], source["width"], source["height"])
            crop_sizes.append((box[2] - box[0], box[3] - box[1]))
        columns, rows = _best_atlas_layout(crop_sizes)
        # Generation inputs must be material-only.  Earlier runs exposed the
        # crop id, purpose and priority as visible card captions; image models
        # copied those captions and the card layout into the finished image.
        # Keep the crop ledger in JSON for provenance, but make the pixels a
        # quiet unlabeled source sheet.
        canvas = Image.new("RGB", REFERENCE_ATLAS_SIZE, "#F6F2EA")
        margin = 28
        cell_width = (REFERENCE_ATLAS_SIZE[0] - margin * (columns + 1)) // columns
        cell_height = (REFERENCE_ATLAS_SIZE[1] - margin * (rows + 1)) // rows
        tiles = []
        for index, crop_id in enumerate(crop_ids):
            crop_spec = crops_by_id[crop_id]
            source = source_by_id[crop_spec["source_id"]]
            source_path = source_paths[crop_spec["source_id"]]
            original_crop = crop_dir / f"{crop_id}.png"
            if prepared_crops:
                with Image.open(original_crop) as opened:
                    tile = opened.convert("RGB")
                if tile.size != crop_sizes[index]:
                    raise ValueError(f"prepared material crop dimensions changed: {crop_id}")
            else:
                with Image.open(source_path) as opened:
                    image = opened.convert("RGB")
                    if image.size != (source.get("width"), source.get("height")):
                        raise ValueError(f"original source dimensions changed after indexing: {source['id']}")
                    box = _crop_box(crop_spec["bbox"], image.width, image.height)
                    tile = image.crop(box)
                    tile.save(original_crop)
            col, row = index % columns, index // columns
            row_start = row * columns
            row_count = min(columns, len(crop_ids) - row_start)
            row_offset = ((columns - row_count) * (cell_width + margin)) // 2 if row == rows - 1 else 0
            left = margin + row_offset + col * (cell_width + margin)
            top = margin + row * (cell_height + margin)
            image_area = (cell_width - 24, cell_height - 24)
            tile = ImageOps.contain(tile, image_area, method=Image.Resampling.LANCZOS)
            paste_x = left + (cell_width - tile.width) // 2
            paste_y = top + (cell_height - tile.height) // 2
            canvas.paste(tile, (paste_x, paste_y))
            tiles.append({"crop_id": crop_id, "source_id": crop_spec["source_id"],
                          "source_bbox": crop_spec["bbox"], "pixel_bbox": [paste_x, paste_y, paste_x + tile.width, paste_y + tile.height],
                          "original_crop": str(original_crop.resolve()), "original_crop_sha256": sha256(original_crop),
                          "source_sha256": sha256(source_path)})
        output = atlas_dir / f"{atlas['id']}.png"
        canvas.save(output, format="PNG")
        records.append({
            "id": atlas["id"],
            "path": str(output.resolve()),
            "sha256": sha256(output),
            "width": REFERENCE_ATLAS_SIZE[0],
            "height": REFERENCE_ATLAS_SIZE[1],
            "crop_ids": crop_ids,
            "tiles": tiles,
        })
    return records


def _best_atlas_layout(crop_sizes: list[tuple[int, int]]) -> tuple[int, int]:
    """Choose a simple grid that preserves the most source pixels in the atlas."""
    count = len(crop_sizes)
    best_layout = (1, count)
    best_score = -1.0
    margin = 28
    for columns in range(1, min(3, count) + 1):
        rows = math.ceil(count / columns)
        cell_width = (REFERENCE_ATLAS_SIZE[0] - margin * (columns + 1)) // columns
        cell_height = (REFERENCE_ATLAS_SIZE[1] - margin * (rows + 1)) // rows
        available_width = cell_width - 24
        available_height = cell_height - 24
        score = 0.0
        for width, height in crop_sizes:
            scale = min(1.0, available_width / width, available_height / height)
            score += width * height * scale * scale
        if score > best_score:
            best_layout = (columns, rows)
            best_score = score
    return best_layout
