#!/usr/bin/env python3
"""Create a model-generation manifest for the ten paper backgrounds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--palette", default="skills/chigiri-e-paper-collage/assets/paper-palette.json")
    parser.add_argument("--prompts", default="skills/chigiri-e-paper-collage/assets/paper-background-prompts.json")
    parser.add_argument("--output", required=True, help="Background generation manifest JSON")
    parser.add_argument("--output-dir", default="assets/paper-backgrounds")
    args = parser.parse_args()

    palette = json.loads(Path(args.palette).read_text(encoding="utf-8"))
    prompt_data = json.loads(Path(args.prompts).read_text(encoding="utf-8"))
    suffixes = {item["id"]: item["prompt_suffix"] for item in prompt_data["backgrounds"]}
    backgrounds = []
    for index, color in enumerate(palette["colors"], 1):
        color_id = color["id"]
        backgrounds.append(
            {
                "id": color_id,
                "palette_hex": color["hex"],
                "role": "SUPPORT",
                "path": f"{args.output_dir}/{color_id}.png",
                "prompt": f"{prompt_data['instructions']} {suffixes[color_id]}.",
                "seed": 1200 + index,
                "status": "PENDING_MODEL_RENDER",
            }
        )

    output = {"version": 1, "total_colors": len(backgrounds), "backgrounds": backgrounds}
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"backgrounds": len(backgrounds), "manifest": str(destination)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
