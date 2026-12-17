"""Export pinned replay dependencies and verify the exact local runtime."""
from __future__ import annotations

import argparse
from importlib import metadata
import json
from pathlib import Path
import platform

import cv2
import numpy
import PIL

from workflow_timing import environment


def snapshot():
    providers = []
    for name in ('opencv-python-headless', 'opencv-python', 'opencv-contrib-python', 'opencv-contrib-python-headless'):
        try:
            metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        providers.append(name)
    if len(providers) != 1:
        raise ValueError('replay requires one installed OpenCV distribution')
    packages = ['Pillow', 'numpy', providers[0], 'fonttools']
    return dict(version=2, python_version=platform.python_version(), machine=platform.machine(),
                runtime=environment(), requirements=[name+'=='+metadata.version(name) for name in packages])


def freeze(output_dir):
    record = snapshot()
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'requirements.txt').write_text('\n'.join(record['requirements'])+'\n')
    (folder/'.python-version').write_text(record['python_version']+'\n')
    (folder/'runtime.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    return dict(status='ENVIRONMENT_FROZEN', directory=str(folder.resolve()))


def check(record_path):
    expected = json.loads(Path(record_path).read_text())
    if expected.get('version') != 2 or expected.get('runtime',{}).get('opencv') is None:
        raise ValueError('recapture the replay environment with version 2 OpenCV backend metadata')
    actual = snapshot()
    # Interpreter location and lifetime memory metadata do not identify a build.
    def identity(record):
        runtime = record['runtime']
        return (record['version'], record['python_version'], record['machine'],
                runtime['python'], runtime['platform'], runtime['packages'], runtime['opencv'], record['requirements'])
    if identity(expected) != identity(actual):
        raise ValueError('replay requires the frozen Python build, platform, dependency versions and OpenCV backend state')
    return dict(status='ENVIRONMENT_MATCH')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output-dir', type=Path, help='new directory for immutable replay pins')
    group.add_argument('--check', type=Path, help='runtime.json from the frozen environment')
    args = parser.parse_args()
    try:
        result = check(args.check) if args.check else freeze(args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, str(error)+'\n')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
