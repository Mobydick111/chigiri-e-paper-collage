"""Offline readiness check. Does not read keys, install packages or contact services."""
from importlib import import_module, metadata
from pathlib import Path
import sys


def main():
    print("Python", sys.version.split()[0], sys.executable)
    failed = sys.platform == "win32"
    if failed:
        print("Use Linux under WSL or macOS. Native Windows lacks fcntl and resource.")
    root = Path(__file__).resolve().parents[1]
    modules = {"Pillow": "PIL.Image", "numpy": "numpy", "opencv-python-headless": "cv2",
               "fonttools": "fontTools.ttLib"}
    for line in (root / "requirements.txt").read_text().splitlines():
        package, expected = line.split("==")
        try:
            actual = metadata.version(package)
            import_module(modules[package])
        except (metadata.PackageNotFoundError, ImportError, OSError) as exc:
            print(package, "unavailable:", exc)
            failed = True
            continue
        print(package, actual, "" if actual == expected else f"(tested with {expected})")
    if failed:
        print("Use a Python 3.12 virtual environment and run python -m pip install -r requirements.txt")
        return 1
    from knowledge_brief import guide_brief
    guide_brief()
    print("Local dependencies and knowledge handoff available. Check image tools separately.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
