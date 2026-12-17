#!/usr/bin/env python3
"""Create a lightweight manifest for original collage source images."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw

SUPPORTED = {".png", ".jpg", ".jpeg", ".webp"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_files(root: Path, inputs: list[str]) -> list[Path]:
    candidates = [root / item for item in inputs] if inputs else list(root.rglob("*"))
    return sorted({
        path.resolve()
        for path in candidates
        if path.is_file() and path.suffix.lower() in SUPPORTED
    })


def build_contact_sheet(paths: list[Path], root: Path, destination: Path) -> None:
    cell_width, cell_height, columns = 260, 220, 3
    rows = max(1, math.ceil(len(paths) / columns))
    sheet = Image.new("RGB", (columns * cell_width, rows * cell_height), "#F1ECE2")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(paths):
        with Image.open(path) as opened:
            image = opened.convert("RGB")
            image.thumbnail((cell_width - 20, cell_height - 48))
        x = (index % columns) * cell_width + (cell_width - image.width) // 2
        y = (index // columns) * cell_height + 8
        sheet.paste(image, (x, y))
        draw.text(
            ((index % columns) * cell_width + 8, cell_height * (index // columns) + cell_height - 32),
            str(path.relative_to(root)),
            fill="#252321",
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--file-kind",
        choices=("user_original", "original", "provider_thumbnail", "preview", "high_resolution_crop"),
        help="Declare the known origin of every input. Omit for inventory only or mixed origins.",
    )
    parser.add_argument("--contact-sheet", type=Path, help="Optional diagnostic contact sheet")
    parser.add_argument("paths", nargs="*", help="Optional relative image paths")
    args = parser.parse_args()

    root = args.input.resolve()
    paths = source_files(root, args.paths)
    if not paths:
        raise SystemExit("No supported PNG, JPG, JPEG, or WebP images found")

    seen = {}
    source_images = []
    for index, path in enumerate(paths, 1):
        digest = sha256(path)
        with Image.open(path) as image:
            source_images.append({
                "id": f"source_{index:03d}",
                "path": str(path.relative_to(root)),
                "media_type": Image.MIME.get(image.format, "application/octet-stream"),
                "width": image.width,
                "height": image.height,
                "sha256": digest,
                "duplicate_of": seen.get(digest),
            })
            if args.file_kind:
                source_images[-1]["source_resolution"] = {
                    "file_kind": args.file_kind,
                    "file_size": [image.width, image.height],
                }
        seen.setdefault(digest, f"source_{index:03d}")

    manifest = {
        "version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_root": str(root),
        "source_images": source_images,
    }
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    args.output.resolve().write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.contact_sheet:
        build_contact_sheet(paths, root, args.contact_sheet.resolve())
    print(json.dumps({"sources": len(source_images), "manifest": str(args.output.resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
