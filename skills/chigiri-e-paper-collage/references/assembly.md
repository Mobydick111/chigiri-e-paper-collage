# Fine assembly

Formal assembly uses the geometry committed by successful material selection. Preserve the reviewed source assignments, masks and underlaps. A [focused trial](materials.md#comparing-trials) omits finishing and has no production status. Correct located coverage problems with permitted edge protection before spending a formal attempt.

Read for `assemble`. Use the intended final size and reviewed allocated plan. The official renderer replays exact raw samples and bounded profiles against frozen evidence, then adds independent v6 paper/ink/shadow layers. Reference pixels, synthetic texture and unrecorded painting cannot enter material layers.

Preserve actual preset, exposure, edge options, seeds, canvas scale and transforms. Keep the v6 starting defaults `tear_strength: 1.0`, `edge_noise_scale: 1.0` and exposed-pulp scale `0.35`; a reviewed `paper_finish.exposure_scale` may set 0..1 under the conditions below. Keep prior versions independently. Cache reuse preserves original execution evidence and records reuse; it does not pretend to be a new execution.

## Reuse during a repair

`choose-materials` and `preflight-coverage` retain the actual paper and ink masks
in `RUN/.render-cache/`. Each `assemble` checks every source sample and graded
candidate against its frozen evidence. A matching cache entry can supply the
physical masks, paper core, shadow, ungraded layer or finished paper. For example,
choosing a different patch on the same cut usually preserves its masks, core and
shadow. The cached masks carry their original calibration and render records.

Each formal attempt still counts against the assembly budget. It writes its own
layers, checks the exported masks, verifies all stock reservations and recomposes
the entire stack in order. A preflight pass cannot qualify a version. Every new
version requires visual review. Keep the existing geometry and material approval
rules, including the limits on [local comparisons](geometry.md#material-led-local-comparison).

Use [final placement](geometry.md#final-placement) for a change to the group's
scale or offset. It uses the verified original version's layers and preserves
their working coordinates. All placements share the global sampling transform.
The renderer clips each paper and shadow separately, retaining the original
sampling origin where moving it could round a pixel differently. Delivery and
source tracing remain usable if the render cache is deleted.

## Preserve tearing and edge-noise defaults

Do not reduce tearing or edge noise across the work to make paper look quieter, flatter, smoother or more refined, or to avoid an unobserved failure. Plan underlap and source allocation for the intended default finish; do not make the stock/overlap budget easier by suppressing the paper effect.

A local reduction is justified by the actual delivery-size geometry of a genuinely tiny/narrow cut (for example, the Sevilla collage's small golden choke slivers), a located rendered break/noise defect, or an explicit user request for a softer finish. Reduce only the affected paper or boundary and inspect its surviving shape and connection. A fragile small detail does not justify reducing neighbouring broad papers or an entire colour/material group. Existing eye-detail exceptions remain local. In the Sevilla example, the green bracts, stalks, pale heart and ordinary inner leaves did not justify lowered tearing/noise; the tiny golden cuts did. Record that distinction rather than copying the run's reduced values into a general preset.

## White-core exposure

The current preset records `edge.pulp_model: independent-fracture-v1`.
`tear_strength` controls only physical contour recession; it no longer scales
exposed-pulp width. Set width with `paper_finish.exposure_scale` or a per-piece
`edge_options.exposure_scale` (an absolute override, not a second multiplier).
Frozen presets without `pulp_model` retain their original coupled behavior for
replay; adopting the new model is an explicit preset change requiring review.

For weak white edges, adjust exposure first and compare at delivery size.
Do not compensate with canvas-wide `wide_regions`, oversized `contour_accents`
or constant pixel-width fields. These controls are for evidenced local tears:
select a small region or short contour segment. In the current model, additions
strengthen existing wide tears while preserving quiet runs, even when a region
is too broad. Review the visible boundary after overlap: it must alternate
narrow/near-absent edges and occasional wider tears, not form a continuous white
network. A successful render or a median pixel width alone is not visual approval.

For ordinary material papers, consider exposure below `0.35` only when the actual paper reads genuinely near-black and the rendered pale seams visibly overpower it at thumbnail and delivery size, or when the user explicitly requests less white core. Do not pre-emptively reduce exposure because a subject is green, olive, blue-green, moderately dark, or simply darker than SUPPORT. The Sevilla artichoke's greens were not black enough to warrant reduction. Keep `0.35` as the starting value for such papers; an explicit request for stronger white core may increase it.

Tear strength, edge noise and white-core width are independent controls. A justified white-core reduction does not authorize lower tearing/noise. Record the affected papers, actual near-black appearance and observed seam problem (or the user's explicit request), then inspect the revised whole image. No automatic hue category or reduced coefficient establishes a visual pass. Small graphic eye details retain their separate controls in [eye-details.md](eye-details.md).

## Contact shadows and local white edges

When a final subject blends into its container or neighbouring material, use
the [readability review](joint-review.md#subject-readability-after-assembly) to
decide whether grading, a shadow or local paper-core exposure will help. Work
from the current independent layers; do not paint contrast onto the flattened
image. Preserve the preset SUPPORT colour and texture.

Generate shadows with the official `contact_shadow` function from actual rendered
paper alpha. Adjust strength, spread and offset for the observed contact; no
single shadow setting fits every composition. For a grouped subject, a shadow
from the union of its member paper alphas may clarify the outer silhouette while
leaving internal joins quiet. Record member IDs, the bound union mask, shadow
parameters and placement, with the shadow below the subject and above the
receiving material. Do not let group shadows change paper coverage or invent
missing parts. Recompose from the recorded layers with the official functions.

Use existing local v6 edge controls for selective white-edge changes. Increase
exposure on an evidenced ambiguous boundary; reductions follow the near-black
or explicit-user-request conditions above. Keep quiet stretches and the subject's
larger colour masses. Recheck pale-edge prominence after a grading change; a
darker green result alone is not a reason to reduce it.
Bind changed grading, shadows and edge assets to fresh evidence. Unchanged cuts
may retain their verified source reservations; reused masks retain their actual
execution records rather than claiming a new edge render.

Inspect the recomposed whole image at thumbnail and delivery size and the changed
regions at native size. Confirm improved separation, surviving source detail and
thin matte paper character before selecting the version; preserve the previous
best during repair.

## Verification and delivery

Machine gates verify current hashes, source occupancy/filter support, bounded grading, part/connection/hole topology, no internal/shared-seam SUPPORT gaps, ink within paper, paper within cut and exact independent-layer recomposition. Shadows cannot count as paper. Exterior tear allowance cannot excuse an enclosed hole or broken connector. Check geometry before acceptance. Preserve selected cuts and never repair the flattened PNG. Mechanical integrity does not establish subject readability; finish with the visual checks in [joint-review.md](joint-review.md).

For small eye details, use explicit per-piece `edge_options.exposure_scale` and
`edge_noise_scale` alongside `tear_strength`; see [eye-details.md](eye-details.md).
Pupil/highlight exposure normally starts at zero, with reduced tearing/noise.
Do not lower whole-image exposure or flatten source texture to fix these cuts.

Qualification does not decide whether the user may see a result. After actual
layers are rendered, save `layers.json`, `final-collage.png`, the checks and
`result-availability.json` before returning a failed gate. Preserve the failure
and repair within budget, retaining the best related result locally regardless of gate
status. A subpixel/low-opacity seam deficit must be described with its measured
extent, not automatically called a visible hole. If there is no assembly image,
retain existing relevant model artwork with its unfinished stage recorded.
