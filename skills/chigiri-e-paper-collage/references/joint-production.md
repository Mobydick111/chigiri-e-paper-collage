# Production routing

Use [v2 production](album-v2-production.md) for album and text-subject artwork, or [designated-reference production](designated-reference.md) for artwork from a user image. After selection or [direct registration](designated-reference.md#直接登记用户提供的无标注定稿), all four routes use a separate guide edit, two geometry checks, material search and final review. Keep the best usable result and the evidence from each repair.

Use `python3 scripts/orchestrate_generation.py --help` or subcommand help. Commands return bounded summaries by default. Request full JSON with `--output full` only when needed. Use read-only `inspect status --run RUN`, `inspect pieces --run RUN` (20 per page, with optional `--filter` and `--page`) or `inspect piece --run RUN --piece-id ID`. For multiple search revisions, specify `--piece-plan`.

## Material manifest and crop windows

Before `init`, scan the input photos into a new manifest outside the input directory. For an album of user originals, use

```sh
python3 scripts/inspect_sources.py --input ALBUM --output TASK/album.json --file-kind user_original
python3 scripts/orchestrate_generation.py init --material-manifest TASK/album.json --output-dir TASK/run
```

Include any route-specific options at initialization. The scanner records IDs, paths, pixel dimensions and SHA-256. The flag applies to every file. For mixed inputs omit it and fill in each row's `source_resolution` before initialization, for example `{"file_kind":"preview","file_size":[800,600]}`. Use measured dimensions and the actual kind (`user_original`, `original`, `provider_thumbnail`, `preview` or `high_resolution_crop`). Preserve any lower detail limits and [shared stock identity](materials.md). Never infer original quality from the path. Keep the frozen manifest and its binding in `run.json` unchanged.

After both geometry checks and the material plan, use the manifest IDs in `TASK/crops.json`. Each window uses normalized `[x, y, width, height]` in the unrotated source. The full image always spans `[0, 0, 1, 1]` regardless of pixel dimensions. Include only authorized material sources.

```json
[{"id":"paper1","source_id":"source_001","bbox":[0,0,1,1],"purpose":"Compare the light and dark bands across the main plane."}]
```

```sh
python3 scripts/orchestrate_generation.py add-material-sources --run TASK/run --crops TASK/crops.json --output-dir TASK/stock
python3 scripts/orchestrate_generation.py material-atlas --run TASK/run --output-dir TASK/atlas
```

## Two-stage reference commands

Confirm the subject mask and cut geometry on the reference canvas before material allocation. Check and adjust the composition on the [standard delivery canvas](geometry.md#final-placement) after assembly.

Use absolute task paths and the attempt number in each frozen request. For both artwork and guides, follow [backend execution](image-backends.md) before making a call. Built-in calls require `start-call --request REQUEST.json` immediately beforehand. API transport accounts automatically.

For generated references, send the exact prompt and ordered images from `generation-request.json` written by `prepare`. Record the result, obtain the [independent reading](joint-review.md#independent-reference-reading), then submit the review. Only prepare a guide once the artwork is selected. For direct registration, skip artwork calls and start at `prepare-guide`.

```sh
python3 scripts/orchestrate_generation.py record-image --run RUN --image IMAGE --attempt 1
python3 scripts/orchestrate_generation.py review --run RUN --assessment ART_REVIEW.json
```

At `READY_FOR_GUIDE` or `RETRY_GUIDE`, run `python3 scripts/orchestrate_generation.py prepare-guide --run RUN` once per attempt. Read `guide-request.json` and use its exact prompt to trace the selected artwork, the sole image input. Match the original dimensions. After the edit, record and review the result.

```sh
python3 scripts/orchestrate_generation.py record-guide --run RUN --image EDITED_IMAGE --attempt 1
python3 scripts/orchestrate_generation.py review-guide --run RUN --assessment GUIDE_REVIEW.json
```

At `READY_FOR_OUTLINE`, read the seven phases in `quick_reference` once. This also applies to `select-best` for a guide. Always apply the expanded thickness rule before partitioning. When resuming without that output, use [the sheet](knowledge/quick-reference.md) and [the mandatory entry](knowledge/entries/KC-thickness.md).

```sh
python3 scripts/orchestrate_generation.py outline-extract --run RUN --subject-mask ORIGINAL_ART_MASK --output-dir FRESH
```

Use `record-guide-failure --run RUN --attempt N --evidence FAILURE.json` only for actual call failures. It records the real failed guide call, leaving the approved artwork intact; retry while the shared guide budget remains (initially 2 calls). Existing calls can still be recorded and reviewed at a quota; autonomously select the best reviewed guide with `select-best` and repair its geometry against the clean artwork, without asking for more calls. `review-guide` rejects mismatched dimensions rather than resizing geometry silently. A passing guide enables `READY_FOR_OUTLINE`. The CLI automatically extracts from `guide-reference-approved.png`; the reviewed outline plan's `reference` MUST still bind `reference-approved.png`, not the edited image. Build/review the independent subject mask against that original. See [guide review](joint-review.md#model-guide-edit-review) for assessment fields.

Read only the relevant stage:

- [geometry.md](geometry.md): reserved-colour extraction, independent completeness, safe splits, physical underlap and final placement.
- [materials.md](materials.md): aesthetic authority, bounded proposals, explicit candidate choices and grading intent.
- [assembly.md](assembly.md): official fine rendering, cache evidence and machine gates.

`prepare` freezes prompt and ordered image copies. Transport retries reuse them. `record-failure` requires actual-call evidence with `model_call_started: true` and `error`; a permission denial before a model call consumes no attempt. Never backfill success or edit status to bypass missing evidence.

After `outline-import`, use `review-geometry` to record the reference overlay, stacked masks and [thin structures](geometry.md#thin-structures). Upon approval, complete the [reading and material plan](album-v2.md#五逐片找料试贴正式贴). Register original source windows with `add-material-sources`, then inspect `material-atlas` and choose [explicit views for key pieces](materials.md#agent-directed-framing) before `search-materials`. Keep reviewed boundaries fixed. Inspect the actual candidates and the returned `allocation_precheck`. Use the existing candidate pool if the search inputs are unchanged. See [incremental material planning](materials.md#reservations-early-allocation-and-incremental-work).

Use `choose-materials` to submit the exact trial for [independent art review](materials.md#independent-trial-art-review). Record the fresh agent's critique with `review-trial`, repair every rejected area and obtain a fresh reading. Repeat the matching `choose-materials` only after `TRIAL_APPROVED`.

After the approved selection, read `coverage-precheck.json` before requesting a
formal version. It uses the production paper masks and the same coverage
threshold, and locates deficit bounds, minimum alpha and nearby piece IDs.
After a local edge-protection edit, recheck with
`preflight-coverage --run RUN --piece-plan PLAN --output-dir FRESH`.
This command checks the locked geometry and the reviewed material bindings. The compact
selection summary includes the number of located coverage gaps.
A coverage preflight does not use an assembly slot. Final qualification and
full visual review still run on the actual layer render.

Guide retries automatically include the latest reviewed failures for the same clean artwork, their located observations, correction requirements and successful checks to preserve. The frozen retry binds the actual prior guide, review and comparison hashes. Provider-only failures add no invented visual feedback. Review each new output normally; carrying feedback is not evidence that correction succeeded.
