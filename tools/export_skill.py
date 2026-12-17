#!/usr/bin/env python3
"""Export just the committed Skill, independently of working tree contents."""
from __future__ import annotations

import argparse
import filecmp
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "chigiri-e-paper-collage"
FILES = ("SKILL.md", "requirements.txt", "LICENSE")
FOLDERS = ("agents", "assets", "references", "scripts")


def extract(root: Path, revision: str, destination: Path) -> int:
    """Read all paths from one Git snapshot, including executable bits."""
    count = 0
    with tempfile.TemporaryFile() as stream:
        subprocess.run(
            ["git", "archive", "--format=tar", f"{revision}:skills/{NAME}", "--", *FILES, *FOLDERS],
            cwd=root, stdout=stream, check=True,
        )
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:") as archive:
            for entry in archive:
                path = Path(entry.name)
                if (path.is_absolute() or ".." in path.parts or "\\" in entry.name
                        or (entry.name not in FILES and path.parts[0] not in FOLDERS)):
                    raise ValueError(f"Unexpected export path: {entry.name}")
                if entry.isdir():
                    continue
                if not entry.isfile():
                    raise ValueError(f"Only regular files can be exported: {entry.name}")
                if ("__pycache__" in path.parts or path.name == ".DS_Store"
                        or path.suffix in {".pyc", ".pyo"}):
                    continue
                if path.name.startswith(".env") or path.suffix in {".pem", ".key"}:
                    raise ValueError(f"Check possible local configuration: {entry.name}")
                output = destination / path
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(entry) as source, output.open("xb") as target:
                    shutil.copyfileobj(source, target)
                output.chmod(0o755 if entry.mode & 0o111 else 0o644)
                count += 1
    for name in (*FILES, "agents/openai.yaml", "scripts/orchestrate_generation.py",
                 "references/album-v2.md", "assets/paper-backgrounds/manifest.json"):
        if not (destination / name).is_file():
            raise ValueError(f"Missing required file in export: {name}")
    return count


def same_tree(staged: Path, target: Path) -> bool:
    """Keep repeated exports of an unchanged Skill from filling the archive."""
    def entries(folder):
        return {p.relative_to(folder): p.lstat().st_mode for p in folder.rglob("*")}

    expected = entries(staged)
    if expected != entries(target):
        return False
    return all(filecmp.cmp(staged / path, target / path, shallow=False)
               for path in expected if (staged / path).is_file())


def export_skill(root: Path) -> Path:
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=root, text=True
    ).strip()
    dist = root / "dist"
    target = dist / NAME
    if dist.is_symlink() or target.is_symlink():
        raise ValueError("Refusing to export through a symlink")
    dist.mkdir(exist_ok=True)
    if target.exists() and not (target / "SKILL.md").is_file():
        raise ValueError(f"Move the unrelated output aside first: {target}")

    with tempfile.TemporaryDirectory(dir=dist) as work:
        staged = Path(work) / NAME
        count = extract(root, revision, staged)
        previous = None
        if target.exists():
            if same_tree(staged, target):
                print(f"Already current at {revision[:12]} ({count} files): {target}")
                return target
            # A previous copy may contain work made directly in the exported Skill.
            backups = root / "local-archive" / "exports"
            if backups.parent.is_symlink() or backups.is_symlink():
                raise ValueError("Refusing to archive through a symlink")
            backups.mkdir(parents=True, exist_ok=True)
            previous = Path(tempfile.mkdtemp(dir=backups, prefix="previous-")) / NAME
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous is not None:
                previous.rename(target)
            raise
        if previous is not None:
            print(f"Previous export saved in {previous}")
    print(f"Exported {count} files from commit {revision[:12]} to {target}")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        export_skill(ROOT)
    except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Export failed: {error}\n")
