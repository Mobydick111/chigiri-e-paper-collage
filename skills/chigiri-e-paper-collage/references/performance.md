# Current workflow performance measurement

In full recording mode, production CLI mutations and public Python workflow operations append `RUN/performance.jsonl`. Direct `joint_workflow.search`, `assemble`, selection, geometry, reference and guide operations establish their own session. Nested calls reuse the active session. Each record includes total command time, exclusive measured categories and unattributed time. Nested categories subtract child time to avoid counting the same work twice:

- `search_allocation`: candidate search, dependency checks, source/geometry preparation and bounded allocation.
- `assembly_checks`: assembly and qualification work, excluding explicitly instrumented evidence operations.
- `evidence_io`: proposal evidence/context image generation, paper-layer asset writes and shared JSON writes. Other uninstrumented image I/O stays inside its enclosing stage; this is not a complete filesystem profiler.
- `model_wait`: tool intervals linked by call ID, captured by the API adapter or stopped immediately after a built-in tool returns. The separate accounting interval may include handoff or review.
- `agent_review`: explicitly measured review intervals bound to actual evidence. Never infer this from gaps between CLI commands.

```bash
python3 scripts/workflow_metrics.py --run RUN --report
python3 scripts/workflow_metrics.py --run RUN --category agent_review \
  --seconds MEASURED_SECONDS --evidence ACTUAL_REVIEW.json
```

A call with no explicit `start-call` has no trustworthy start time; accounting recovery must not invent a duration. Unknown categories and unmeasured calls remain explicit in the report. Recording or preparing a request does not establish model waiting time. Do not record the same model interval manually when it is already accounted automatically.

For task-specific work outside those entry points, use `with workflow_metrics.collect('meaningful-operation', RUN): ...`. Low-level functions without a run association cannot locate a metrics file automatically. Stock repair is included in `search_allocation` and also records its own search/validation times in `stock-packing.json`; do not add those times again to the command total. Agent review intervals still require actual explicit measurements.

## Render cache and checks

The per-run `RUN/.render-cache/` holds replaceable physical assets, separate from
the task's candidate search cache. The keys include the renderer version, code,
calibration and execution environment. Manifests and PNG bytes have independent
content hashes. Missing or corrupt entries are recomputed. A changed original or
reviewed evidence must still pass the normal binding checks. Neither visual
approval nor the final composite is cached.

| Product | Inputs that affect reuse |
|---|---|
| Paper and ink masks | Cut pixels and position, canvas, subject span, scale, seed, family, edge settings, and local lower alpha for algorithms that read it |
| Core | Support pixels, size, seed and core settings |
| Shadow | Actual paper alpha, spatial scale and shadow settings |
| Ungraded paper | Source identity, sampling transform and algorithm, replayed raw pixels and ink mask |
| Finished paper | Sample inputs, graded pixels, core inputs, paper alpha and compositing mode |

The CLI reports `render_cache` counts for selection with coverage, preflight and
assembly in both recording modes. See [timing](timing.md#automatic-local-measurements)
for per-stage measurements. Keep the run directory to reuse entries. If space is
needed, remove only its `.render-cache/` between commands. Keep the version
folders, original materials and review evidence.

## Interpreting measurements

The development repository's two-piece fixture measures programmatic stages using
synthetic stock. For artwork latency, model retries and Agent review, measure
real tasks and retain the evidence used for each review.
