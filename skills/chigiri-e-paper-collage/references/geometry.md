# Geometry: extraction and reviewed ownership

Read for `outline-extract` / `outline-import` / `outline-revise`. Extraction recognizes the approved attempt's frozen reserved colour, not generic photographic edges. Inspect raw labels, numbered regions, subject/line masks and unassigned pixels against the reference. Give each line pixel an owner; close interrupted guides only along evidenced paper boundaries, preserve raw extraction, and never blindly close all gaps or delete small cells. Do not replace a failed extraction with a greatly simplified subject polygon and call it equivalent.

Supply an independently reviewed subject mask to `outline-extract --subject-mask`. A mask inferred only from successful closed cells cannot prove completeness. Without an independent mask, v16 reports `UNKNOWN`/null instead of zero unassigned pixels. Inspect the silhouette, tiny identity parts and the intended holes against the reference before import; a large closed-cell count or coverage score alone is not approval.

In `art-then-guide`, extraction reads `guide-reference-approved.png` but the independent silhouette and plan `reference` bind the unmodified `reference-approved.png`. Compare alignment before ownership repair: model edits can drift or invent internal cuts. Raw closed cells are proposals, not unquestioned physical pieces. Tiny cells may be native-print artifacts OR real eyes/tips; inspect before merging. Preserve raw extraction, describe located fixes and review all original-art subject pixels including missed connectors. Do not inherit an extraction-generated guide-image `reference` into the final plan without rebinding and reviewing against the original art.

Measure the actual detected stroke width: a requested 2-pixel line can produce a wider core and AA neighbourhood. A thin-line prompt alone is not proof that a tiny eye, toe or connector survived. Inspect the width warning and those parts before importing ownership; never widen detector tolerances merely to increase cell count.

## Thin structures

Read the mandatory thickness rule returned with the approved guide before extraction. If that handoff is missing, read [the short sheet](knowledge/quick-reference.md) and [the thickness entry](knowledge/entries/KC-thickness.md). Check the depicted object's visible width. Keep each physical sheet flat.

Trace each narrow rim, handle, arm or rod around the bend to its end or joint. On the clean art and guide, find where a side, back or end becomes visible, narrows or disappears. Check **across** the edge on the reference overlay, then check the exposed faces in the stacked masks. Repair lost seams or wrong ownership before approval. Splitting only along the arc can leave both faces on one label.

On initial and local `review-geometry` ACCEPT, include top-level `thin_structures` in the same assessment as `piece_plan_sha256`, `reference_overlay` and `stacked_masks`. Name each location. Use the current plan's visible labels on its working canvas, with top-left origin, integer `[x,y,piece_id]` and one pair of distinct samples across each visible section. This example shows the form. Use the actual coordinates and IDs of your own plan.

```json
{
  "thin_structures": {
    "镜框下弧": {
      "mode": "separate",
      "front": [625, 667, 312],
      "side": [625, 683, 305],
      "observation": "下弧外侧露出暗面，到握柄根部收窄，叠放后仍连续。"
    }
  }
}
```

- `separate` requires distinct visible owners. Use `native` only where a single sheet's own printed light and dark can carry the turn without losing a true seam. Sample two positions on that sheet and describe where the turn must read. Verify it in the actual material trial.
- For `front_only`, `occluded` or intentionally `flat` parts, give the location and reason in `observation`. Omit sample points. Use `absent` alone only when there are no narrow parts, e.g. `{"thin_structures":{"主体":{"mode":"absent","observation":"正面实心圆片，周边没有框、柄或独立窄件。"}}}`.
- In a local comparison, keep previously visible locations by name and recheck their labels. Keep independently cut faces separate. Preserve the original review file and save the local assessment separately. `REVISE` remains available when a check fails.

Compare the two sides' actual values on adjacent trial cuts. At `choose-materials` SELECT and again at `review-final`, use the chosen geometry's part names for every `separate` or `native` location. For trials, describe the native light and dark on the selected cuts. For the final, inspect the silhouette at thumbnail size and continuity at the turn and joint in detail. Each approval requires a located pass for each such part, for example `{"thin_structures":{"镜框下弧":{"status":"pass","observation":"缩小仍能看出下沿厚度，放大看暗面在柄根连续收窄。"}}}`. If a side has vanished, revise the material within the allowed bindings. Never add a fake bevel or redraw a locked outline.

## Localized ownership corrections

Use the `reference-overlay.png` from `outline-extract` to locate corrections against the clean artwork. Use the SHA-256 of `outline-extraction.json` as `extraction_sha256` in the edit file.

```sh
python3 scripts/orchestrate_generation.py geometry-fix --run RUN --edits EDITS.json --output-dir FRESH
```

```json
{
  "extraction_sha256": "ACTUAL_REPORT_SHA256",
  "reason": "The two tiny cells follow the printed rim. The pale gap by the tip is inside the reviewed paper.",
  "discard": [7],
  "merge": [{"from": 12, "into": 8}],
  "fill_gaps": [[214, 90, 242, 113]]
}
```

Omit unused operations. `discard` clears an ID. `merge` transfers an entire ID into a surviving ID. To assign individual pixels or restore a missing paper, add `assign` entries with native `[x, y]` polygon points or a binary mask. For example, use `{"id": 31, "polygon": [[214, 97], [228, 89], [233, 102]]}` or `{"id": 31, "mask": {"path": "tip.png", "sha256": "ACTUAL_MASK_SHA256"}}`. Each assignment stays inside the independent subject mask. The fill operation assigns only still-empty subject pixels in the requested `[left, top, right, bottom]` boxes to their nearest surviving paper. Exterior and holes in the independent mask stay open. Describe and locate fixes against the reference before applying them. Inspect `unassigned.png` for any gaps still unresolved.

Each run of `geometry-fix` starts from the bound extraction. To iterate, adjust the cumulative edit file and use a fresh output directory. `geometry-fix.json` provides the `reference`, `labels`, `subject_mask` and region measurements for the plan. Check the numbered overlay and provide region descriptions, stacking order and critical feature observations in the reviewed plan. Use `outline-import` to generate the individual masks, a reference overlay and a same-colour stack of the actual full cuts in z order. Review the stack with the visible masks before `review-geometry`.

The reviewed outline plan records the approved reference, labels, subject mask, canvas, positive regions, z order, source roles, critical features and located review evidence. Every positive label has a unique ID, z and description; label zero is exterior or a true hole. Positive labels exactly cover the subject with no overlapping visible ownership. Feature kind is `part`, `connection` or `hole`; record expected IDs, bounds in the reference canvas, evidence and witness points for connections/holes. Inspect required features again at production size.

For v2, add per-piece source choices through material roles after `review-geometry`. If the frozen request already binds material assignments, each region must carry its `material_region_id` and exact `source_crop_id` for import and search.

## Final placement

Review geometry and allocate real stock on the reference's working canvas. After assembly the CLI places the entire group of papers on the skill's landscape `1536×1024` or portrait `1024×1536` canvas. Each paper and its shadow share one uniform scale and translation. The preset bottom paper fills the delivery canvas independently. The first preview centers the group and fits it within 68% of the canvas width and height.

Open the actual assembled PNG at thumbnail and delivery size. Judge the distances to all four edges, the distribution of the exposed bottom paper, the visual center and the readability of the smallest defining parts. Where the composition permits, aim for about 60–80% visibly open bottom paper by area. A thin silhouette can leave more paper, so also check how far the outermost pieces span the frame. Keep deliberate asymmetry where it gives the objects room in the direction they face or move. Adjust the initial placement to suit the actual picture.

If the placement needs work, create a new version from the assembled paper layers:

```sh
python3 scripts/orchestrate_generation.py reframe --run RUN --scale 0.78 --offset 0 -12
```

`--scale` is absolute relative to the original assembled papers. `--offset DX DY` is measured from the centered subject in delivery pixels. Omit `--scale` to use the initial fit. Use `--orientation portrait` or `--orientation landscape` when the delivery orientation needs to change. The CLI rejects any placement that cuts off a paper. Compare the new PNG with the previous placement and recheck recognizable details, connections, holes, paper edges and printed texture. Use the reviewed version for the final reading and `review-final`. The layer manifest records the transform and the PNG and source-return viewer use that same placement.

Keep stock allocation tied to the working cuts. Resolve allocation failures by reviewing source windows and crop choices. Choose export scale and position for the picture on its delivery canvas.

Visible ownership is not a full cut. Lower papers extend under higher neighbors without crossing unrelated owners or bridging holes. Record the overlap budget for v6 retreat and antialiasing. Clean full-cut recomposition must reproduce visible labels before tearing; hidden underlap consumes real stock. Thin connectors can need local topology protection, but never replace the whole contour with a clean geometric outline.

## Material-led local comparison

For all four v2 routes, correct tracing or ownership errors against the approved artwork with `geometry-fix` before acceptance. The two visual checks freeze the original partition. Never redraw the subject or compose a new scene during material selection. `direct` always uses this partition. In `ref`, mark identity-bearing regions, facial expression, characteristic colours and occluding objects with `"identity": true` or `"protected": true` on the original regions. Protect eyes, true holes, connecting anchors and other defining details on every route. In the original outline mark only genuinely independent, small, secondary objects eligible for contour adjustment with `"secondary_detail": true`.

In `album`, `text` or `ref`, only between original mask acceptance and the first successful material selection, try a separate comparison when a specific photographed motif warrants it. First test its [marked window](materials.md#creative-selection-and-groups) in place, varying source position, angle and scale. Inspect the legal baseline and explain what the current boundary loses. A shortage, a high score or a wish to recompose is insufficient.

Run `outline-revise --run RUN --parent-plan ORIGINAL-OUTLINE.json --revision LOCAL.json --output-dir FRESH`. The parent is the original outline recorded in `run.geometry_plan`. Use a fresh native-resolution integer label image and actual absolute asset paths with SHA-256 hashes.

```json
{
  "operation": "seam",
  "piece_id": "22",
  "labels": {"path": "/absolute/revised-labels.png", "sha256": "actual file hash"},
  "search_report": {"path": "/absolute/SEARCH/material-search.json", "sha256": "actual file hash"},
  "motif_window": 0,
  "motif": "A radiating gold ornament fits the existing sun.",
  "fit_problem": "The right rays are clipped at the shared seam even after rotating the crop.",
  "review_evidence": "Only the shared edge moves. The sun stays behind the building and both anchors remain visible."
}
```

The zero-based window belongs to the named paper in the parent report. Choose a single operation.

- `split` takes one connected child from inside a paper. Add `"child": {"id": 317, "description": "Small inner wedge"}`. The parent keeps its ID. Together they cover the same pixels and inherit the same external stacking and assigned stock.
- `seam` moves the common boundary of two existing neighbours within a narrow strip. Neither the outside silhouette nor ownership of protected anchors may change.
- `detail` adjusts one predeclared loose secondary outline against the background. A loose seed might reveal a complete tiny fruit in its place. Keep it separate, in position, with the same visual weight. Preserve the main silhouette, framing, true holes, components and object count.

The validator limits changed pixels to 8% of the subject, with a local span of at most 35% of the subject span (minimum allowance 8 pixels). A seam stays within 2.5% of that span from the shared edge (minimum 2 pixels). A loose detail must stay within 3% of subject area and 20% of subject span, retaining at least 70% overlap relative to the larger area. These are rejection limits. Review visual weight, pose, identity, light and occlusion even within them.

The builder recomputes all ordered underlaps and marks every changed visible or full cut. Review the new reference overlay and stacked masks with the usual `review-geometry` assessment. REVISE discards the pending proposal. ACCEPT opens a trial only. Run `search-materials` on the returned plan with the same marked window and roles for every affected paper, including new children. Unchanged cuts retain exact provisional stock reservations from the original baseline. No approval transfers. Changed ownership excludes former neighbours and backing from reference colour samples.

Compare the original and revised trials in the same frame. Select the original search if the change does not earn its place. To take the revision, select from its own report with a located `comparison_evidence` explaining the improvement and preservation of the composition. The triggering motif must actually be visible. Selection, stock and coverage must pass before promotion. The baseline remains usable on rejection or failure. Start any new comparison from that baseline. After selection, repair only material sampling within the assigned source, bounded grade or edge treatment on the chosen geometry. Use the ordinary formal render and independent checks.
