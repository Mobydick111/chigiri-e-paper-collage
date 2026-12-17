# Developer validation

Run these checks from the repository root with the project dependencies installed.
Use fresh output directories for each run. For performance comparisons see the
[benchmark instructions](../benchmarks/README.md) and [timing rules](../skills/chigiri-e-paper-collage/references/timing.md).

## Freeze a replay environment

Before baseline and candidate runs, export the environment into a fresh directory
outside the skill package:

```bash
python3 skills/chigiri-e-paper-collage/scripts/freeze_environment.py --output-dir /absolute/task/replay-environment
python3 skills/chigiri-e-paper-collage/scripts/freeze_environment.py --check /absolute/task/replay-environment/runtime.json
```

This exports an exact `requirements.txt`, `.python-version`, and a runtime
fingerprint. To rebuild, provision that Python version on the same platform,
create an isolated virtual environment, then install the exported requirements
with `python -m pip install -r /absolute/task/replay-environment/requirements.txt`.
Run `--check` using the rebuilt interpreter before replaying. A different Python
build, platform, architecture, dependency version or recorded OpenCV backend state
is rejected. The installation requirements pin the four Python dependencies.
For exact replay, also compare the interpreter build, platform and OpenCV runtime
state captured by this command. Recapture older snapshots with the original
interpreter and intended settings if the recorded environment is incomplete.

## Verify material occupancy

See the [production occupancy rules](../skills/chigiri-e-paper-collage/references/footprint-rules.md) for the coordinate and inventory conventions.

`test_material_footprint_exact.py` compares against the independent specification,
including the three recorded Linux failure inputs in `tests/fixtures/footprint-inputs`.
Those files retain their provenance hashes; they contain inputs, not golden
OpenCV outputs. `test_material_sampling_support.py` independently probes real
Pillow filter influence with floating-point source impulses, including negative
and sub-byte lobes, rotation, shrinkage, holes, both sampling paths and inventory
resizes. The recorded rotating-cut tap at `(17,11)` must be occupied and must
trigger valid-mask, unavailable-region and stock-reuse rejection.

To inspect a historical OpenCV difference without using it as a pass/fail gate:

```bash
python3 tools/diagnose_footprint.py \
  --input-dir tests/fixtures/footprint-inputs/boundary \
  --output-dir /absolute/task/fresh-footprint-diagnostic
```

The command saves both masks and a report with input hashes, build metadata and
actual runtime backend states. A difference is not by itself proof of missing
physical material. Full kernel dispatch is not traced. Run regression and
sampling-support tests in each supported target environment; local passing
tests do not establish an untested operating system or Pillow build as verified.
