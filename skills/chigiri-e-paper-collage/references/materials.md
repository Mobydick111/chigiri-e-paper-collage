# Materials: proposals and visual decisions

Read for `search-materials`, `plan-materials` and `choose-materials`. Use fresh search/planning/selection directories and the imported piece plan. Inspect the compact piece index and relevant native images; all retained proposals and bindings remain on disk. Scores rank candidates and cannot approve them. The goal is a visually interesting whole collage whose concrete observation, paper ingenuity and Kimura colour relationships survive real-source assembly. After geometry review passes, read all six [illustrated observations](kimura-observation.md) before writing the [material plan](album-v2.md#五逐片找料试贴正式贴). Follow that plan when choosing cuts. Routes with a frozen brief also use its selection basis, detail realisations and colour plan. Legal colour matches alone do not justify artistic selection.

## Controlled heterogeneity

Use the planned hue families and light/dark relationships to hold the subject together. Build tension with papers from different visual systems, such as a black-and-white photograph, a printed text column, a halftone, a package pattern or a nearly plain sheet. Materials can differ in precision, scale, perspective and pattern while each finished cut still serves its part's colour role.

- Choose each group's material system and the native property it lends to the object's structure, such as line spacing for scale rhythm or photographed stripes for pleats. Name only properties visible in the actual source.
- Plan where adjoining groups differ: precision, scale, perspective, chroma or temperature. Place the deliberate clashes at one or two locations that matter, usually the feature most worth seeing or its boundary.
- Let a dominant group hold the form and palette together. Quiet supporting areas do not need a clash.
- When the mapping depends on arrangement (layering, a spiral, scale rows, alternation), plan the path the group follows along the form and the pieces that carry it. On the trial canvas, reject a group that stock and window positions have clustered into one patch; it reads as a pasted photograph fragment rather than structure. Adjust windows or rotation. Keep the reviewed boundaries fixed.
- For each defining plane, search permitted stock for native colour and lightness close to its role in the approved reference or colour plan. Estimate the correction at the planned strength against [both limits](#automatic-grading-limits) before narrowing `source_crop_ids`. Include quiet near-colour windows and alternatives with similar marks. Use `texture_class` and `motif_px_range` to express the material intent. Keep `selection_target_lab` within the intended hue and lightness range of the part when varying the ranking target.
- Use a reduced `strength` when it preserves a cut's native identity and the finished cut still serves its approved colour role. See [grading intent](#grading-intent).

Judge the plan on the trial canvas. Reject a selection whose smooth colour matching erases the identity of the source materials, even when every technical check passes. Equally reject differences spread evenly across the whole picture that compete with one another and break the subject's form.


## Agent-directed framing

After geometry approval, run `material-atlas --run RUN --output-dir ATLAS` on the registered ledger. Inspect the numbered sheets together and the promising crops at native size using the paths in `atlas.json`. Pick the material for each defining plane, expression detail and accent before search. Identify what belongs there and what would spoil the reading. Delegate supporting cuts through the groups below. Record the visual intention even for regions that should remain calm.

For example, this entry in `ROLES.json` places two small waterbirds together inside a breast feather. Use coordinates observed in the current sources.

```json
{
  "pieces": {
    "51": {
      "source_crop_ids": ["lake"],
      "texture_class": "photo",
      "frames": [{
        "source_crop_id": "lake", "center": [0.614, 0.277],
        "at": [0.47, 0.48], "rotation_degrees": 0, "scales": [5, 4.7, 4.05],
        "keep": [[0.573, 0.237, 0.605, 0.286], [0.628, 0.273, 0.655, 0.318]],
        "reason": "Keep both birds on the level sunset water across the breast."
      }],
      "avoid_windows": [{"source_crop_id": "lake", "box": [0, 0, 0.1, 0.25]}]
    }
  }
}
```

- `center` is the point on the registered effective crop that meets `at` in the visible paper bounding box. Both use fractions from top left, x then y. The default anchor is the midpoint. Rotation maps the paper into the source. Boxes give left, top, right and bottom in crop fractions.
- Each frame tests its largest listed scale first and keeps the first feasible cut before joint allocation. Give a separate frame for a smaller alternative worth comparing. Each optional `keep` box must survive in visible ink, including around holes. Role-level `avoid_windows` exclude even sampler support across overlapping crops of the same original. `motif_windows` only guide ordinary search.
- Use one to 24 frames within the configured candidate and exact trial limits. Omit `candidate_positions` on directed roles. Source assignments, masks, sampling, grading and stock rules still apply. Read `diagnostics.<id>.agent_trials` for rejected trials. If none fit, supply another view. The allocator cannot invent one for this piece.
- Inspect `selection-preview.json` under `framing` and `framing/ID.jpg` for the source location, graded cut, context and blocking IDs. Each row tests one change against the initial preview. Check the raw and graded files and canvas at native size.
- For a switch, pass e.g. `{"report_sha256":"…","replace":{"3":"candidate-id"},"allow_moves":["83"]}` to `plan-materials --preview-choices` as a JSON file. IDs refer to this search's initial complete preview. Include all intended replacements together. Other pieces stay fixed. Only explicitly listed ordinary unlocked neighbours may move. Review `moved_piece_ids` and every new cut. Bind the returned `native_preview` to SELECT for a changed combination.
- In `choose-materials` provide each directed piece's exact `candidate_id`, one-based `agent_frame` and individual visual `evidence` after inspection. Always compare the whole expression, small marks, retained motif and surrounding colour before sign-off. Keep the original piece plan throughout.

## Creative selection and groups

Use this stage for `album`, `text`, `ref` and `direct` after the two mask checks. The artwork supplies the composition. Inspect actual photographs at a useful scale and let the cuts supply the ideas. In the group's notes consider five questions together.

- Which native colour already belongs on this plane?
- Can existing light, shade or a reflection turn the form without painting it?
- Does a line, vein, fold or edge follow the shape?
- Can an identifiable pattern stay legible inside the visible cut?
- Can a thing in the photograph play another role, such as a glazed bead becoming a seed or a radiating ornament becoming the existing sun?

A complete little object, printed symbol, logo or local view can work if it reads first as part of the host. Check both scales. Reject an independent photographed scene, a new protagonist or a mark that changes identity or expression. Never paste an entire source photo over the composition. Do not invent motifs to meet a quota. Keep the approved pose, relative sizes, major contours, negative space, occlusions and visual centre.

Plan a main material for continuity, supporting materials for plane changes or stock and accents for selected discoveries. These are visual roles. There is no source-count or area quota. One photograph can supply many different cuts when every original-coordinate footprint is disjoint. Describe the path, highlight side, texture direction, scale and rhythm once per repeated group. Assign IDs in that order and mark exceptions. The workflow expands group settings and samples each real mask separately. It never duplicates a crop or creates new object positions.

The following example assumes three existing pieces and previously registered native sources. Other pieces need their own eligible sources. In `ROLES.json` use string piece IDs, unique across groups. `reason` records the group intention. Optional `role` holds ordinary search and grading settings shared by members.

```json
{
  "material_groups": {
    "seeds": {
      "piece_ids": ["21", "22", "23"],
      "primary_source_crop_ids": ["red-glaze"],
      "backup_source_crop_ids": ["ruby-cloth"],
      "accent_piece_ids": ["22"],
      "reason": "Follow the crescent from left to right. Keep the high side bright and preserve one complete floral mark.",
      "role": {"texture_class": "photo", "direction_degrees": 25}
    }
  },
  "pieces": {
    "22": {
      "source_crop_ids": ["red-glaze", "ruby-cloth", "flower"],
      "motif_windows": [
        {"source_crop_id": "flower", "box": [0.31, 0.2, 0.53, 0.49], "reason": "The flower can read as a complete small seed."}
      ]
    }
  },
  "trial_focus": {"group_id": "seeds", "piece_ids": ["22"]}
}
```

Hard source assignments always win. For unassigned members the primary and backup lists form the search pool. Primary stock receives preference, backups stay available. Individual `pieces` entries override group defaults field by field, within the hard limits. After the first successful selection each piece keeps its assigned crop ID on every repair. Keep optional alternatives in roles before selection. Do not bake tentative choices into the outline.

Mark up to eight observed `motif_windows` per piece, in a group role or a piece override. The normalized box is **left, top, right, bottom within the effective crop**. Registration uses a different coordinate convention, **x, y, width, height in the original**. Windows propose additional centres within the normal exact-sampling budget. The visible-mask estimate `motif_coverage` helps retain a promising placement alongside ordinary alternatives when capacity and stock allow. Check the actual mark, surrounding context, raw and graded detail. A rectangle score cannot tell whether the motif works.

## Comparing trials

Run `search-materials --run RUN --piece-plan PLAN --roles ROLES.json --output-dir SEARCH`. Specify one focus group, a list of pieces, or a subset of that group. With no explicit focus, directed pieces take priority, followed by accents, marked pieces and the first group. A search without groups, frames, windows or focus uses whole-stock planning. Changing only the focus or explanatory reasons reuses valid candidate pools. Sampling previously unevaluated positions uses the existing search budget.

- Read `selection-preview.json` and open `material-trials.png` when present. Each column shows the same delivery frame at a 640-pixel long edge and the same enlarged local region. A is the legal baseline. B prioritizes another placement of the marked motif. C explores another source or physical position. Only the focus may differ. A local geometry comparison instead keeps the original search's A and shows up to two alternatives for the reviewed branch. Read `trial_binding.options` for the exact candidate map, changed IDs, sources and baseline association. Keep one or two columns when further legal choices are unavailable.
- These views reuse actual graded candidates and visible masks. They omit paper edges and shadows and spend no assembly attempts. Review colour structure, the material idea and its effect on surrounding pieces. Do not compare proposal scores as aesthetic grades.
- In `selection-preview.json`, check `wider_photo_options` for larger windows with stronger graded detail, at most 3 extra ΔE76 and no reduction in motif coverage. Each option fits individually beside the other preview choices. Several replacements may compete for the same pixels. Preview the exact combination together. Explain flagged choices individually, including a specific visual reason when a smaller window works better.
- Start with `limited_piece_ids`, ordered by the remaining colour difference. The command summary shows up to 20 IDs and a count. Read `pieces.<id>.grade_fit` in the preview or `grade_fit.<id>` in the allocation or exact plan. Generated trial options carry the same measurements for their focus pieces. Check the combination you intend to select. At thumbnail size, look for merged planes and lost subject contrast. At native size, check key details such as eyes against neighbouring pieces and compare the original marks with the graded cuts. If the effect fails, try a closer permitted window or source and compare that combination on the canvas. A reduced strength alone calls for no extra approval.
- Inspect `canvas_image` at native working size with the selected raw, graded and source-context evidence. For a different combination on a comparison board, copy its complete `candidate_ids` map into a JSON file with `report_sha256` of this search. Run `plan-materials --run RUN --search-report SEARCH/material-search.json --preview-choices IDS.json --output-dir NATIVE`. Inspect that exact canvas and bind the returned `native_preview` asset (path and SHA-256 of `NATIVE/material-plan.json`) in the decision. This also works for a manual combination from the same pool. It checks physical stock without resampling or choosing for you.
- For the current geometry's visible [thin structures](geometry.md#thin-structures), compare each front with the exposed side on the selected cuts. At `choose-materials` SELECT include top-level `thin_structures` with each recorded part name and a located observation, e.g. `{"镜框下弧":{"status":"pass","observation":"正面金色亮纹与下方窄褐带在接头前仍能分辨。"}}`. If a single sheet carries both faces, check its own printed shading at the two sampled locations. Reselect if the turn disappears.
- Give every piece its exact `candidate_id` in `pieces`. An ordinary repeated member may share a concrete visual reason in `group_evidence` keyed by group ID. Separate `pieces.<id>.evidence` takes priority. Use individual evidence for accents, identity and critical parts, large planes (automatically flagged at 10% of visible subject area), selected marks, local changes, suspicious blur, conflicts or visual exceptions. Inspect the `individual_review` list for the chosen combination and flag anything else you notice. The software expands shared reasons only after an explicit reviewed SELECT. No group or board grants approval.
- If a motif cannot fit, change framing or choose another permitted motif within the same cut. Confirm production coverage, stock and traceability.

## Independent trial art review

All routes require a fresh visual critic before the first lock and for any new selection. The coordinator inspects native cuts and submits a draft SELECT with its own agent identifier in `reviewer`. Use the CLI in `scripts/orchestrate_generation.py`.

```sh
python3 scripts/orchestrate_generation.py choose-materials --run RUN --search-report SEARCH/material-search.json --decisions CHOICES.json --output-dir SELECTED
```

At `AWAITING_TRIAL_REVIEW`, the proposed cuts remain unlocked and SELECTED remains unused. The CLI prepares evidence locally. **The coordinator must actually spawn a new agent** with no conversation history (`fork_turns="none"` in Codex). Use a different agent from the selector, the reference reader and every earlier critic. In Codex set the task name to `trial_critic_` followed by the first twelve digest characters. Include that assigned name so the critic never needs to enumerate agents or see their messages.

> Your host task name is TASK_NAME. Independently follow the visual review in REQUEST_PATH. Its request_sha256 is REQUEST_SHA256. Inspect only the images it names. Submit your own verdict with the specified review-trial command. If direct submission is unavailable, return the requested JSON verbatim.

Use `result_paths.request` and `request_sha256` from the summary. Omit the title, search scores, selection notes, desired verdict and prior conversation. The packet contains the clean reference, actual graded trial of **these** candidate IDs, numbered regions, available stock sheets and the corresponding original photos. Judge the colour relationships, hierarchy, transitions, expressive use of native marks, detail and missed opportunities at both scales. Local surprises can work. Reject a collapsed gradient or an incoherent subject even when every grade is legal. Strong colour matching alone cannot rescue a lifeless arrangement.

The critic writes its own response and runs the command below with its host agent identifier. The coordinator runs `inspect --run RUN status` after the critic returns and checks the request digest, `reader_id` and recorded result against the actual handoff. If the host only permits a read-only critic, save the exact JSON from its final reply in a fresh file and submit it once with the agent ID returned by the host. Use the host transcript when available. Never fill in, rewrite or discard the verdict. If the critic cannot view the evidence, keep the review pending. For a malformed reply, request a format correction from the same critic preserving its findings. The reference and final blind readings cannot substitute for this comparison.

```sh
python3 scripts/orchestrate_generation.py review-trial --run RUN --reader-id AGENT_ID --assessment CRITIQUE.json
```

- **NEEDS_MATERIAL_REVISION** requires action by the coordinator. Read the complete critique at `result_paths.report`. For each issue inspect the indicated pieces and their neighbours. Preserve successful parts. Change windows, candidates, allowed stock, direction or bounded grading within the approved shapes and any existing source locks. Record the specific changes in `run.md`. Preview alternatives with `plan-materials` or sample new ones with `search-materials`. Inspect the result, submit the new SELECT and send the new packet to a fresh critic. It includes the previous trial and issues for a comparison of each repair. Every issue must have a visible change in at least one indicated cut. Renaming a candidate, changing an explanation or adjusting an unrelated piece cannot resolve it.
- **TRIAL_APPROVED** permits repeating the original `choose-materials` command with the same inputs and still-empty destination. Check coverage afterwards. New choices need their own review. A rejection cannot be overridden by reusing a previous approval or by `select-best`.
- **TRIAL_REVIEW_EXHAUSTED** follows a third rejection. Keep the best trial and the unresolved critique locally and report the incomplete stage in text. Never deliver a rejected trial as a finished collage. The [repair allowance](iteration.md#continue-rather-than-abandon) belongs to the task.

## Reservations, early allocation and incremental work

Source occupancy follows [the physical-cell and Pillow-support rule](footprint-rules.md),
shared by search and assembly. Occupancy rule changes invalidate prior candidate
cache keys and frozen material bindings; search and review again under the new
rule before continuing production.

After both geometry reviews pass, use `add-material-sources` to register native crop windows from the material album. Supply eligible crop IDs through group defaults, individual roles or existing assignments. Search against the reviewed full cuts, including hidden underlap and sampling support. Use the actual search report and `allocation_precheck` to compare candidate cuts. Overlapping crops and reuploads share the same original-coordinate stock. Failed or capped searches retain the reviewed geometry and concrete diagnostics.

Use the reviewed working cuts for allocation. Sampling scale controls how source pixels and marks fill each cut within native-detail limits. Resolve allocation failures within the working geometry and source stock. [Final placement](geometry.md#final-placement) controls the scale of the assembled group on the delivery canvas.

Photo search indexes colour and local structure once per effective source image. For new photo jobs it lays out the whole group on reduced maps of original stock before native sampling. It considers scarce options, marked motifs, critical parts, trial focus, accents and large visible areas. Count maps share physical stock across overlapping crops. These temporary reservations are estimates. Every returned cut must pass the native sampler, grading and full physical footprint checks.

Use `motif_windows` to locate actual features in crop coordinates. Coverage is measured on the visible mask and rewarded only for colour-safe proposals. A marked window is neither a lock nor proof that a viewer can recognize the source. The planner checks a small shortlist against native colours, expands locally if no colour-safe window survives, then checks wider alternatives where a piece is important or weak. In the search diagnostics, `proposal_count` counts cheap position estimates and `exact_proposals_checked` counts expensive native evaluations. Include stock-repair attempts separately and exclude cache hits when measuring work. Inspect the review flags even on a successful allocation.

The planner builds a conflict graph from actual original-pixel footprints. It assigns scarce options first and can move a cut and up to two direct competitors together. The search favours fewer colour exceptions and lower severity before comparing material preference and quality. Small windows receive a penalty that falls to zero at 0.02% of the original photo's area visible through the cut. If the narrow colour ranges cannot fit, only the affected group widens its search. With budget left, the planner tries a second ordering by quality and retains improvements per group. The general allocator remains available within the shared deadline. No tentative allocation grants approval.

In `selection-preview.json`, `photo_colour_risk` above 1 calls for a visual check. The diagnostic compares median ΔE76 to 10, the largest connected off-palette mark to 5% of the visible area, and all such marks to 14%. It allows broader reference colours, small pixel counts and deliberate partial grades. Inspect the exact raw and graded marks in context, especially on identity features. These thresholds only guide selection and do not change the automatic grading limits.

Use `texture_class` of `photo` for recognizable photographic structure and retain `quiet` for purposeful smooth transitions. A 2× scale takes four times the original area at the same paper size. The area sampler tries 1, 1.5, 2 and 3× and can extend to 4, 6, 8 and 12× for small visible cuts on large originals, subject to filter cost and stock. Explicit `sampling_scales` or search `scales` restrict that range. The preview reports `visible_source_fraction` relative to the complete original. Ranking rewards coherent detail that survives grading, with diminishing benefit for larger areas. Inspect the specific feature and the surrounding composition before selecting.

`search-materials` now invokes joint planning by default, within one 15-second/30,000-step budget, retaining up to three distinct complete legal solutions. The default exact ceiling is 64 per piece. Photo searches stop early, reserving additional checks for local repair and wider alternatives. Other searches start with a six-step grid. A complete incumbent survives later failed exploration. `plan-materials` with default settings reuses this bound precheck rather than running a duplicate solver; explicit settings request fresh bounded planning. No solution within the budget means candidate expansion is needed, not proven physical impossibility.

When a newly computed candidate pool has no complete allocation, search automatically tries bounded full-cut stock repair. It packs larger cuts first, reuses accepted candidates, and on a blocked piece tries moving its direct conflict neighbours in groups of up to three, preserving exact locks, assigned sources, permitted sampling scales/rotations, native detail and the confirmed canvas geometry. Overlapping crops and aliases share original-coordinate occupancy. Proposed positions pass the ordinary candidate sampling, grading and exact footprint checks; a complete proposal receives final overlap validation and still requires visual inspection and `choose-materials`. No complete incumbent is replaced by this fallback.

The repair has a separate default 30-second search budget and 12 position trials per piece, recorded in `stock-packing.json`; it is not part of the 15-second candidate-combination solver. Mandatory final validation is timed separately. In ROLES.json, `"stock_packing": {"seconds": 30, "trials_per_piece": 12}` explicitly requests repair even for a cached pool; `"enabled": false` disables it. Seconds are bounded to (0,120] and trials to [1,64]. New sampling uses the existing material-search quota, with no extra quota inside one command. An unchanged cache-only rerun does not repeat the default repair. Partial repairs retain actual candidate evidence and list unresolved pieces; neither timeout nor rejection proves stock infeasibility. Adjust the reported source crop, direction or grading issue before another search.

Use the official repair through `search-materials --roles ROLES.json`. A role's `candidate_positions` accepts a bounded list of `{source_crop_id, scale, rotation_degrees, x, y}` in effective-source translation pixels. Photo roles treat supplied positions as scouts and also search the shared index within the same budget. Other roles and the low-level `positions` argument to `search_candidates` test only the supplied transforms. All suggestions undergo the same source, scale, rotation and material checks.

Read diagnostics literally: `empty_piece_ids` have no accepted candidate, `lock_blocked_piece_ids` have all candidates blocked by fixed stock, and `conflicting_piece_ids` were observed overlapping during combination search. `unchecked_piece_ids` have not received a complete conflict assessment; never describe all of them as conflicting. Resolve empty lists first. After stock repair, use its `unresolved_piece_ids` and per-piece `packing_rejections` to locate the remaining work.

Source-derived RGB/features are cached in the external case folder and still checked against actual source hashes. Candidate reuse is automatic within the same task/explicit continuation, keyed by local reference pixels, visible/full masks, sampling, grading, source and validity dependencies and the relevant reservation. Explanatory `reason` strings do not invalidate generation; current role explanations remain in the proposal record. Actual target Lab values, source validity, geometry and position changes still invalidate affected candidates. Cache raw physically legal candidates before current locks, then re-filter current occupancy on every use; moving or releasing a lock must not leave stale exclusions. Identical cached searches do not spend a new search quota; newly sampled candidates do. Cache entries never carry visual PASS.

Within one search command, share one reference RGB array and lazily compute the
full-canvas guide exclusion once per guide specification, including stock-repair
trials. Fully cached searches verify evidence hashes and current occupancy without
decoding candidate images; choosing materials loads only the selected cuts for
pixel operations. Printed-texture hard checks apply to each sampled raw cut
before grading, not to the whole source sheet. Assembly shares one RGB decode
per resolved source path; sampling does not modify these source images.

Geometry revisions retain only mechanically unchanged selected cuts, including full hidden underlap, and revalidate them. Only changed pieces and necessary conflict neighbours should be searched again. Source identity, clarity, stock, topology and final recomposition gates remain mandatory. At a quota autonomously choose the best existing result and continue; never request more calls.

Source metadata records actual dimensions, hashes, original coordinates, `source_resolution` and physical-sheet identity. Declared dimensions never add detail. Preserve the original coordinate convention; EXIF rotation requires coordinate remapping. Crops, reuploads and treatments share one physical inventory.

Roles may set piece/source limits, grading/search config, valid masks, locked piece IDs and prior candidate directories. In v16, every assigned `source_crop_id` is a hard source binding, without a `required` flag. Additional `required_source_crop_ids` and role `source_crop_ids` may narrow but never broaden an inherited assignment. `preferred_source_crop_ids` is only for genuinely unassigned planning alternatives; it cannot replace an existing assignment. Keep the approved reference's part-to-source mappings in geometry, including split descendants. Adjust crop, rotation, scale and bounded grading within the assigned material; do not replace the source even if another source scores better. An impossible assignment needs a design repair within its stock or explicit user authorization to replace the source. An optional source `valid_mask` limits eligible material; exclude only located unsuitable regions for the intended role. Recognizable imagery may survive inside its host plane under the visual criteria above. Do not mask all text, quiet areas or sky indiscriminately.

Reuse requires geometry, source pixels, roles, config and relevant locked stock to match. Keep unchanged selections locked during local repair; unlock before changing crop transforms, role, geometry or grading. Unlocking a selection does not unlock its assigned source. Compare both visible and full cuts when determining affected neighbours.

Existing limits remain: at most 24 candidates, beam width 32, caps 6/12/24 and bounded forward checking within the shared 15-second/30,000-step planning budget. Search exhaustion never proves impossibility. No grid filling, repeated stock or unrelated sources. Full-cut footprints include filter support and hidden overlap; `area-lanczos-v1` cannot create missing detail.

Inspect source context, raw/graded sample and reference at native and delivery size. Apply the clarity gate below before selecting cuts. Judge major groups together: motif direction and scale, colour/value hierarchy, rhythm and subject form. A clear but inappropriate crop is still a bad choice. For each key expressive part, record in the existing selection `evidence` what observed feature the crop realizes, how native mark size/direction or gradient and cut arrangement produce that reading, and how adjoining papers support it. Secondary supporting cuts need only explain their role; do not invent a trick for every piece. Inspect key combinations together, not just individual swatches. Apply both checks even when the technical checks pass. The native feature must support the part's form or material intent, and the graded hue and lightness must read as that part in context. For key expressive parts, record both judgments in the existing selection evidence. Look for an observed native feature that strengthens the existing form without altering the composition.

Direction is part of form, not a colour-match score. For a fin, leaf, wing or tail, inspect its attachment/root and tip/rim, and choose native rays, pleats, veins or type that follow the observed gesture. Rotate/reselect the actual source cut or split along form when necessary; do not fake direction by drawing texture over the finished piece. Use the original artwork for this judgment, not the technical guide edit.

The optional `direction_degrees` score measures the dominant image gradient; on stripes or veins it may be perpendicular to the visible motif's flow. Inspect the actual native cut rather than equating that number with root-to-tip direction or accepting its highest-ranked candidate.

## Clarity gate before selection

Complete this check on proposed materials **before `choose-materials` and fine assembly**; do not defer an obvious defect until final review or user feedback. For each selected broad paper, and any suspicious smaller cut, compare its original source context, exact raw sample and exact graded sample at the intended delivery scale. Open actual-size detail crops when a tool shrinks a sheet or whole image; a fitted contact sheet alone is not native-size inspection.

Start with the raw candidate in position. Check whether its native marks support the part and estimate how much the visible cut needs to change to reach the part's colour role. Inspect the graded trial with its neighbours at delivery size. A pale grey source can carry white plumage when the trial reads white and the source remains recognisable. A window line cannot qualify a cut that still reads mid-grey. If available windows still fail either check within the [automatic grading limits](#automatic-grading-limits), look for closer windows in permitted stock or change the material choice. If no suitable option fits, follow the route's design or stock repair steps with the colour mismatch recorded.

Compare the original photo with its sampling frame, the raw cut and the graded cut side by side. For broad and visually important pieces, confirm that the original colour family and lightness character are still recognisable. Find the same seam, letter, grain pattern or colour transition inside the visible cut and the marked area of the original. If the match becomes hard to see with the frame in view, lower the grade if the colour role still holds, or choose a closer source and repeat the trial before approving the cut. Record the matching feature in the existing selection evidence.

Require positive, located evidence that the intended native material survives at delivery size: grain, pores, veins, letter edges, other marks, or an intentionally smooth native printed colour transition with a stated expressive role. For a gradient, compare the original region with the raw and graded cut: its colour direction, range and continuity must survive at the chosen scale. Existing sheen/roundness/colour transitions may be used; do not generate extra highlights or grain. Native smoothness is not defocus or enlargement, and every paper need not have high-frequency texture. For a textured source, inspect the smoothest area too; an isolated sharp corner, speck or edge remnant cannot approve a mostly blurred plane. Sparse, subtle detail is enough; dense or high-contrast texture is not required. Compare adjoining planes too: a smooth patch that looks like a blurred enlargement among resolved papers fails even when its outline and colour match. Rendered tears, pale paper core, shadows and SUPPORT texture do not count as source detail.

Reject defocused material, smeared or enlarged grain, broken print, and featureless sky/bokeh used as a substitute for the planned textured surface. Allow genuinely smooth native printed gradients when the observed transition has a particular expressive purpose and sampling preserves it; colour match alone cannot justify an anonymous smooth fill. Do not describe these as "quiet paper", "clean colour" or an acceptable minor variation to bypass repair. A quiet material still needs source-to-cut evidence of its intended native marks or purposeful smooth transition. Reference-supported small graphic details, such as a simple pupil or highlight, may be flat or nearly flat; judge their shape, gaze and contrast as described in [eye-details.md](eye-details.md). The tiny-detail exception does not excuse blur on broad head/body/wing planes; a documented native-gradient use is assessed separately by the original-to-cut comparison above.

Diagnose and repair the actual cause while retaining unaffected cuts and stock reservations:

- **Original lacks detail or is out of focus:** choose another allowed original region or source with visible material. Colour grading cannot recover missing information.
- **Source is clear but the sampled cut loses detail.** Change crop, direction or actual sampling scale within the effective-resolution budget. Preserve the approved shape. Preserve delivery size.
- **Raw cut is clear but grading flattens it:** revise the grading intent to preserve native contrast, reduce clipping or choose material closer to the desired colour. Inspect the new graded evidence before freezing it; a stronger contrast setting alone is not proof of repair.

Do not substitute sharpening, upscaling, generated grain or painted texture for missing source detail. Use fresh search/selection evidence for changed materials; no old approval carries over to a different cut or profile. Reject unsuitable proposals with `REVISE` and located issues/actions, then repair in a fresh evidence directory. Follow the shared task budget and [v2 repairs](iteration.md#current-v2-routes).

Record the actual visible mark or intended native transition and its location in each relevant selection `evidence`, including whether it survives grading. Generic family-level praise, "native resolution" or "quiet" is insufficient. `native_size_inspected: true`, effective source pixels per final pixel, high-pass/structure scores and bounded-grading checks cannot establish visual clarity. A missing texture ratio on a near-flat raw cut means this luminance high-pass check has insufficient signal to compare, not successful texture preservation; inspect visible colour structure as well.

When recognizable source imagery is part of the brief, try a defining detail or complete small motif inside the **visible** paper silhouette and inspect the neighbours that overlap it. A machine’s eye and jaw may identify it inside a tapered lock. A figure seen from behind may need the head, shoulders and a strip of scenery. Follow the host plane’s light-to-dark direction when framing the source. If a bright shirt opens a hole in a shadow mass, try another position within the assigned stock. [framing checks](knowledge/entries/KC-crop-light.md).

## Explicit choices and autonomous repair

After artwork generation and geometry review, plan the whole subject before freezing individual cuts. The default search precheck already prioritizes scarce pieces and checks global stock. For a saved proposal report use `plan-materials --run RUN --search-report SEARCH/material-search.json --output-dir FRESH --seconds 15 --seed 0`. When a new solve is requested, it recomputes actual full-cut footprints, repairs conflicting choices within a finite budget, and retains a complete legal allocation when available and limits focused substitutions to the requested area. Later failed exploration cannot erase it. `material-plan.json` binds tentative IDs and real evidence; it never freezes a choice or grants visual PASS. Inspect those cuts, then explicitly choose the exact IDs. Locks retain unchanged reservations.

Before the first official assembly, open the native-size `canvas_image` from
`selection-preview.json` and compare related cuts in their actual layout.
Inspect the affected raw and graded crops to identify the cause. Collect fixes
that affect one visual relationship in a single selection or local revision.
Keep unaffected selections and stock. The canvas uses reviewed visible masks
and actual graded pixels before paper-edge and shadow rendering.

With the default budget and seed, `plan-materials` reuses the bound automatic precheck after checking real original/effective sources, valid masks, reviewed geometry masks and selected evidence hashes. It skips source decoding, feature extraction and geometry rebuilding. Changed files reject reuse. Unchanged cached candidates also reuse verified source-context images. A custom budget/seed performs a new solve.

The search deadline includes filtering, scarcity ordering and the fast allocator. Long search loops check the same deadline and pass only remaining time downstream. `search_seconds`, `validation_seconds`, `elapsed_seconds` and `stop_reason` distinguish search from mandatory final stock validation; the search budget is not a hard limit on the whole function. Every returned complete alternative still receives exact overlap validation after search stops.

If the planner needs candidate expansion, locate the conflicts and expand permitted original regions, directions or sampling choices. Keep unaffected reservations. A bounded failure does not prove infeasibility. Never move the subject or split papers simply to bypass a stock limit.

Preserve a complete feasible allocation while improving it. Keep the current result and failures when no qualified choice exists. On the committed geometry only, an optional budgeted diagnosis can render complete provisional real cuts. Keep it unverified. When a piece lacks real material, retain the actual artwork and expand the permitted search. See [iteration.md](iteration.md#current-v2-routes).

v16 search writes `material-search.json`, `proposal-piece-plan.json` and per-piece proposal evidence. For a complete proposed allocation, `selection-preview.json` prioritizes critical pieces and links native-size raw, graded and source-context evidence for orientation, blur and scene-residue inspection. The search leaves the production selection open. Use `choose-materials --search-report ... --decisions ... --output-dir FRESH`. Decisions bind `report_sha256`, `reviewer`, `decision: "SELECT"`, `native_size_inspected: true`, and each exact candidate ID with individual or eligible shared evidence as described [above](#comparing-trials). The allocator checks combined finite stock before [independent trial art review](#independent-trial-art-review). It returns `ALLOCATION_CONFLICT` instead of silently substituting another candidate. Use new decision/output files when reselecting.

Reject proposals with `decision: "REVISE"` or `"REJECT"`, located issues and actions, even when they are technically legal. Try another authorized region, direction or sampling scale. Do not use grids, enlarged blurry patches, repeated stock or a smaller subject to fill a difficult shape.

If the initial crop itself was too narrow or unsuitable, use `add-material-sources --crops CROPS.json --output-dir FRESH`. Supply a list (or `source_crops` list) of fresh IDs, authorized `source_id`, normalized `bbox`, and a concrete `purpose`/`reason`, plus optional binary `valid_mask`. This crops the actual original at native resolution and binds a new `run.material_sources` ledger; it does not modify frozen generation inputs or prior search evidence. Excluded sources, the subject blueprint, optional `brief.allowed_source_ids` and inherited piece constraints still apply. New crops and old crops consume the same original stock, never extra sheets. Search automatically reads the new ledger.

Inspect the first official fine assembly against the reference at matched scale. Repair within the chosen geometry and assigned sources. Keep failed revisions, respect the task budget and select the best valid result.

## Grading intent

Colour matching is a starting point. Preserve the brief's Kimura colour roles: dominant/supporting areas, deep/light anchors, warm/cool/chroma differences, transitions and accents, including the colours of native letters/motifs. Check both discordant competing patches and near-uniform colours that erase structure or interest; do not equate hue similarity with harmony. Same-hue works remain valid with purposeful internal distinctions. Default reference-distribution grading reproduces the reference's decisions; it cannot certify that those decisions were artistically good.
Even clear, correctly sampled papers can merge into their neighbours when value,
hue and texture character are too similar. If the assembled subject or a defining
part disappears, an intentional palette change may separate coherent subject
groups from their container or surroundings. Keep defining hue families and their
light/dark relationships legible. Record the override against the unchanged artwork.
Reinspect native marks and clipping after grading, and judge the resulting
separation in the actual composite through the
[subject readability review](joint-review.md#subject-readability-after-assembly).

For v16, `selection_target_lab` influences ranking only. Default `grading_target: {"mode":"reference_distribution"}` uses the actual corresponding reference distribution, excluding the reserved guide and its AA neighbourhood. Keep structural light/dark groups rather than forcing all planes in one family toward a single flat colour. Tiny regions without clean reference pixels need a documented group/fallback, not guide or SUPPORT samples.

Both modes accept `"strength"` in [0, 1], default 1. It moves the cut only part of the way from its native median toward the target, and pulls the luminance gain and any family chroma cap toward identity by the same fraction. `0` keeps the source colour exactly. A requested value below 1 requires a `reason` naming the planned role, for example a black-and-white photograph that must stay achromatic beside coloured prints, or printed ink whose original colour carries the reading. Start from the raw appearance and use the least strength that makes the cut work in the composition. Review the actual shift for the dominant group as well. Even partial strength can change a cut substantially when its native and target colours are far apart. A second legitimate use is clipping headroom: when a bright native cut fails the clipping check because the full grade lifts it too far, a strength just below 1 keeps its highlights inside the range. State that purpose in the `reason`, and first check whether another window of similar colour fits without the reduction. Judge on the trial canvas whether the cut still reads as light as its role requires. Clipping and texture-ratio checks still apply. An ungraded cut's fit with its neighbours is judged on the trial canvas and in the final review, not assumed.

An intentional palette change may use `grading_target: {"mode":"palette_median","lab":[...],"contrast_policy":"preserve_source","reason":"..."}`. A median-only target preserves source contrast by default; it must not masquerade as a zero-variance target image. True flat reference regions are a different case. Use this mode within the approved colour roles and automatic grading limits below. v15 retains its frozen target semantics.

### Automatic grading limits

The Agent’s automatic grader compares the Lab channel medians of each cut on the same visible interior before and after grading. Both target modes enforce **|ΔL\*| ≤ 16** on the 0–100 scale (40.8 in 8-bit Lab) and **√(Δa\*² + Δb\*²) ≤ 20**. Each member of a shared grading group must fit both limits.

The program lowers the requested strength along the same colour direction, including contrast and family chroma adjustments. It checks the rendered RGB result and reduces strength again if conversion or rounding would cross either limit. When reduced, the profile records `requested_grading_strength` and the applied `grading_strength`. These limits are fixed in the program. No role settings or review decisions can raise them.

Search first estimates how far the requested correction would exceed the limits. After sampling each candidate, it replaces that estimate with a measurement from the rendered RGB pixels on the visible interior. The intended median is the native median plus the **requested** fraction of the difference to the clean reference or palette median. Deliberately keeping some native colour therefore carries no penalty for the unused fraction. `selection_target_lab` still ranks the native material separately.

`grade_fit` records requested and applied strengths, whether the program reduced them, intended and actual 8-bit Lab medians, signed `lightness_error` (actual minus intended in L*), `ab_error` and the remaining `delta_e76`. Every 30 units of remaining ΔE76 subtract one score point alongside native colour, texture, direction and marks. This is a ranking weight. It neither sets a new rejection threshold nor certifies that a colour works. The focused baseline favours primary stock and compares feasible scores within each tier while keeping neighbours in place.

Rerun search if the candidate ranking policy changed. For repairs, the program lists locked pieces whose recorded pixels exceed the limits before reusing them. Keep the other reservations. Refit only the listed cuts within their assigned sources and inspect the new trial. Preserve the original artwork.

If the result misses its intended colour role, choose a closer source. Existing clipping and texture checks still apply. The source-return viewer starts from the recorded grade. Manual edits, saved adjustments and PNG exports stay independent of these limits.
