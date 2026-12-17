# Task timing and performance comparisons

## Automatic local measurements

Automatic timing and delivery exports apply to tasks started with `init --recording full`.
Model-call budget accounting applies in either recording mode.

`orchestrate_generation.py` records mutating commands automatically. Nested spans
separate reference/atlas/trial preparation, geometry extraction/build, source
indexing, candidate search, whole-stock allocation, material selection, paper
rendering, composition, source-footprint checks and final validation.

Records are append-only `timing/events.jsonl` beside the shared case-budget record
(`RUN/run.json.case_budget_record.path`). Child rounds and `--continue-case` use
the same task ledger; every event retains its originating run and command.
Independent creations have independent ledgers. No run/approval/budget record is
rewritten by timing. Direct Python callers can opt in with
`with workflow_timing.capture_run(run, 'custom.operation'):`.

Each completed script span records monotonic elapsed time, local process CPU,
CPU of waited-for children, and the process memory high-water mark at span end.
Session metadata includes the interpreter, platform and loaded Pillow/NumPy/OpenCV
versions, plus OpenCV build text/hash, CPU features, optimization state, thread
count, IPP version/state/NotExact state and OpenCL availability/state. These are
actual reported settings, not a trace of each operation's dispatched kernel.
Cache-hit/search counts and allocation-precheck reuse are recorded when
returned by the actual operation. Errors retain their exception type without
logging prompts, credentials, source text or exception messages. Timing I/O failure
emits `Timing incomplete` on stderr and preserves the workflow result/error.
The separate `performance.jsonl` writer likewise reports `Performance log
incomplete` without changing a successful result or masking a stage exception.
Both directory and `run.json` paths are supported by `capture_run`; nested
captures retain their ancestry, including child rounds sharing the same ledger.
Span starts record the full ancestor ID chain, so reentering task A through an
independent task B still counts A's inclusive CPU only once. Each report uses
only completed ancestors in its own ledger; independent task logs and budgets
remain separate. Completed children of interrupted ancestors remain measured.

CLI startup timing begins before workflow imports. `inspect`, `--help`, and the
read-only timing report do not append timing events. A rejected re-init does not
write into an existing run. An init failure before a task association exists has
no task ledger to receive measurements.

### Reading assembly measurements

- `assembly.coverage_precheck` measures the physical masks for selection or
  preflight. `assembly.render_pieces` measures replay and layer export. Each
  records `edge`, `core`, `shadow`, `piece` and `ungraded` counts with suffixes
  `_hits` and `_misses`. A stage that did not request a product records zero for
  both. `piece_misses` counts actual finished papers rebuilt, including a first
  render. `render_cache_errors` counts detected corruption or I/O errors.
- `assembly.paper_reports` covers survival, critical features and coverage from
  the delivered local masks. Global transmission and background connectivity
  are retained for true holes and exterior gaps.
- `assembly.compose` records `warp_pixels` for actual bicubic work, including any
  prefix needed for exact sampling, and `full_warp_pixels` for the corresponding
  full canvases. Both are zero when placement needs no transform.
  `composite_pixels` counts placed asset areas once per paper and shadow.
  A formal assembly includes both the first composition and the independent
  replay. Report a single placement separately from whole-assembly time.

## Model tools and Agent work

For built-in calls, start accounting and timing together with the
frozen request. Save the returned `call_id`, invoke the image tool immediately,
and stop the tool timer before opening or reviewing the result.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/orchestrate_generation.py start-call --request REQUEST.json
# Invoke the frozen tool immediately.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/workflow_timing.py stop --run RUN --span-id CALL_ID
```

Use `--outcome failure` or `interrupted` when observed. Record the actual image
or failure afterward with the production command. The OpenAI API adapter records
the network interval automatically under its budget call ID. The timing report
shows tool wall time and the separate accounting interval for each call. The
accounting interval can include handoff, inspection and registration. Missing
tool stops remain unmeasured.

Use `--kind agent` with stages such as `agent.planning`, `agent.reference_review`,
`agent.material_review`, `agent.final_review` or `agent.independent_review` around
actual inspection/decision work. These are observed work intervals, potentially
including tools, not a measurement of hidden reasoning tokens or server CPU.
Use `--kind external` for other known external operations. External timers store
wall intervals with null CPU/RSS. Their UTC duration includes the caller's timing
boundary overhead; exact server-only latency remains unknown. Never backfill an
estimated duration. Interrupted/abandoned spans stay open until an observed stop
can truthfully be recorded with `--outcome interrupted`.

## Export and interpret

At delivery export into the current task's output directory:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/workflow_timing.py report \
  --run RUN --output RUN/timing-summary.json
```

Without `--output`, the report only reads and prints JSON. It includes all measured
rounds of the task. Existing tasks without timing records report no measurements;
no historical timings are inferred or rewritten.

- `stages`: count, execution failures (exceptions or explicitly failed external
  intervals), inclusive wall/CPU totals, process memory high-water marks and cache
  counters. Returned workflow states are separate `result_status_counts`; an
  executed review requesting revision is not mislabeled a script crash. Parent spans include child work: **do not add
  parent and child totals**. CPU includes local native-library threads.
- `measured_wall_union_seconds`: union of completed intervals. Nested/parallel
  intervals are counted once, including completed children of interrupted parents.
- `script_cpu_seconds`: highest completed script spans, avoiding nested CPU double
  counting. If a parent was interrupted, available child CPU is a lower bound.
- `unattributed_gap_seconds`: unmeasured time within the observed timing window.
  It is not automatically model wait, Agent reasoning or idle time. The window
  starts at the first timing start and ends at the latest recorded start/end,
  including a later incomplete start. `observed_start_at` / `observed_end_at`
  expose those boundaries; it is not a timer running through report/export time.
- `incomplete_spans`: starts without a stop; no completed duration is invented.
- Memory is a **process-lifetime high-water mark**, not an independently sampled
  per-stage peak or allocation delta. Never sum RSS across spans.

Use `report --run CURRENT --compare-to BASELINE` to require matching recorded Python, Pillow, NumPy, OpenCV and backend. Compare the same source/geometry/selection fixture,
backend, concurrency and cache state. Separate cold/warm executions and report
repeats. Real-task wall time also includes design complexity and retries; it does
not by itself establish an algorithmic CPU/memory speedup.
