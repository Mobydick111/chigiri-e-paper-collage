# Review and result delivery

Read this file for `review` and `review-final`. Machine checks establish integrity;
visual review establishes whether the collage is actually convincing.

## Independent reference reading

After each `record-image`, give the unannotated **recorded attempt PNG** to a fresh vision-capable subagent with no inherited conversation (in Codex, `spawn_agent` with `fork_turns="none"`). Do this before material trials, reference-only delivery or tracing. Copy the image to a neutral temporary directory and filename such as `image.png`. Give the reader only that copy. Ask “What do you see at first glance? Which shapes or relationships suggest that? What are you unsure of?” Keep the title, brief, candidate list, intended answer and earlier readings out of the reader's context.

The coordinator compares the reply with the frozen subject and the objects or relationships essential to its scene. Accept ordinary names and equivalent descriptions. Count an ambiguous guess, a different subject or a missing defining object as a miss. Keep the reader's own words in the artwork assessment's `blind_reading` with the recorded PNG's `image_sha256`, the actual agent identifier in `reader_id`, `independent: true`, `first_impression` (including visible cues), `uncertainty` and the coordinator's boolean `identified_as_intended`. If a reader is unavailable, keep the reading pending while calls remain. At the artwork quota record the actual limitation with `independent: false` and `unavailable_reason`.

On a miss submit `decision: REVISE`, record the confusing part and dispatch a new reader for the next version. The [album route](album-v2-production.md) changes topic after a second miss. For a [designated subject image](designated-reference.md#验收与返修), keep the same subject and use `retry_from: original` for shape or occlusion errors or `retry_from: artwork` with a located correction for a local issue. When the artwork quota is reached, compare all available versions, including earlier topics and unsuccessful blind readings. Select the strongest working image, preserve its review and carry any identity issue through tracing, material selection, assembly and final inspection.

## Reference review

For current artwork, follow [the album review](album-v2.md#三生成并交付参考图) or
[the designated image review](designated-reference.md#验收与返修) and the
independent reading above. Pick up at [model-guide edit review](#model-guide-edit-review)
after selecting a version. Record the actual `image_sha256`, `blind_reading`,
`decision` (ACCEPT or REVISE) and a located `observation`. Follow the
[retry and selection steps](album-v2-production.md) for the chosen route.

Inspect the whole unlined image at thumbnail and normal size, then critical
details at native size. Check silhouette, gesture, viewpoint, colour grouping,
paper character and the connections or occlusions that make the scene read.
Trace thin parts through bends and joints to see which faces convey thickness.
For local edits, name the existing defect to remove and what must stay unchanged.
Check the whole returned image again. Keep each attempt and review separately.

The working image in `reference-approved.png` may be a quota selection.
Keep its actual `reference_qualification` and issues. A passing guide confirms
tracing fidelity only. Repair guide defects against the original without
spending another artwork attempt. Never use model pixels as stock.

## Model-guide edit review

Compare the actual edit with selected original art, not just its detected regions.
`review-guide` requires both `image_sha256` (recorded guide attempt) and
`artwork_sha256` (selected original), `inspected_scales:
["thumbnail","normal","detail"]`, and these `checks` with located observations:

- `art_preservation`: same canvas, pose, silhouette, arrangement and colour masses;
- `physical_boundaries`: traces paper ownership rather than native text, veins,
  pleats or rays; identify any invented cuts or missing connections;
- `guide_readability`: chosen colour contrasts on both light/dark papers, continuous
  single shared seams, no native detector collisions, heavy strokes or gutters;
- `critical_details`: retain every specified eye, tip, fin, leg, hole and attachment.

Each check uses `status: pass|fail|uncertain` plus `observation`. The command carries
the exact optional `corrections: {check_name: "located repair instructions"}`
from a failed review into the next guide prompt, including coordinates and
instructions for parts that must stay unchanged. Prefer these explicit repairs;
generic tracing rules only fill missing corrections. Feedback stays hash-bound
to the reviewed guide and original artwork. The command writes
`guide-comparison-N.json` with canvas and off-guide RGB drift diagnostics. Inspect
the subject itself: unchanged background can dilute whole-image statistics, and
the edit may change pixels well beyond its strokes. Reject design/anatomy drift;
record only small, located repairable boundary defects for geometry review. Never
replace original art with this edit for grading or material comparison. A passing
check is not a claim that extraction or cell ownership is already correct.

## Fine review

### Composition and visual evidence

Start with the [final blind reading](album-v2-production.md) of the actual PNG.
Hide the title and explanation. At viewing size locate the relationship promised
by the selection reason in the shapes, gaps or material. If it disappeared,
locate the change in the cuts, placement or grading and repair it there.
For designated images, judge fidelity to the requested identity, composition
and reproduction permissions. No thematic link to the material photos is required.

Use a specific `observation` and `status: pass|fail|uncertain` for each active
entry in `checks`. Review the composition on the assembled delivery canvas.

- `object_interaction` applies to the final assembly of a selected combination (the frozen `subject_selection` has `interaction_if_moved`). Inspect the untitled thumbnail. Name the participating objects and locate the defining relationship you actually see. If a participant disappears or the relationship has become unreadable, mark fail or uncertain and revise. Both acceptance decisions require this check to pass.
- `composition`: observed state, internal structure or object relationships,
  viewpoint, hierarchy, placement and intended framing are realized. A single
  object and several objects are equally valid; extra complexity earns no credit.
  Locate the specific observation that makes the picture
  worth looking at and how viewpoint, size, occlusion and voids reveal it.
  Recognizability, an explainable story and extra props alone cannot establish interest.
- `style_preservation`: broad flat colour masses, real printed marks and thin
  matte papers organize a developed observation with convincing object form,
  native motif rhythm and defining details. Thin, flat-adhered paper need not
  flatten the depicted object into an icon. Locate arbitrary block assembly,
  erased internal structure, fabricated photographic texture, thick paper relief,
  decorative page layout or environment drift rather than praising the theme alone.
- `preset_background_and_space`: the supplied preset paper is visibly exposed,
  its apparent colour and texture are preserved, and exterior breathing space
  remains. No full-canvas collage or expanded table/room/window background. Check
  declared local frame contacts without requiring equal margins or an arbitrary
  exposed-area percentage.

Check subject size, position and exterior space on the assembled standard canvas
at thumbnail and delivery size. In `composition`, describe how scale and position
serve the subject hierarchy. In `preset_background_and_space`, locate the tightest
outer margins and judge the distribution of bottom paper around the entire
group. Use [`reframe`](geometry.md#final-placement) when the subject feels crowded
or sits awkwardly. It places the independent layers together over the preset
bottom paper, preserving aspect ratio, relative placement, occlusion and
intentional holes. Inspect small details after reduction and texture clarity
after enlargement.

Improved final composition cannot compensate for a failed style or background
check. The bound preset remains the required assembly background; a generated
scene attached to the subject remains a subject/style defect. Final assembly
separately verifies the bound preset file
hash and pixel equality outside paper/shadow contributions against the
size-adapted preset. Missing or failed background integrity blocks qualification.
The integrity report records the paper/shadow/stamp occupied bounding box and the
count/fraction of untouched preset pixels as review evidence. Neither value uses
an arbitrary whitespace threshold or replaces visual judgment.

Use [the illustrated observations](kimura-observation.md) to compare the
reference and final work at thumbnail, viewing and detail scales. Name
the part, material effect and whether it works. Record `colour_harmony` and
`texture_suitability` on every v2 route. For texture, locate where the planned
contrast between visual systems survives or competes with the main subject.

- `colour_harmony`: compare the whole palette with the planned value, temperature/chroma, accents and SUPPORT relationships. Explicitly assess Kimura colour relationships: unequal dominant/supporting areas, deep/light anchors, accents, transitions/echoes, and native ink colours. Locate competing unrelated hues, equally loud patches, or near-identical colour throughout that erases structure and visual interest; a same-hue work with purposeful differences can pass. Do not impose a fixed hue count or muted palette; do not declare harmony from individually legal sources, automatic colour scores or a generic desaturation filter.

When the frozen request includes `input_roles`, also record these checks.

- `observed_detail_and_rhythm`: compare the frozen composition development with the actual picture. Inspect the selected object-feature → native material feature → cut use → intended reading in the actual image. Locate the material discovery and its supporting areas; a real gradient or an inventive cut arrangement is as valid as lettering/pattern use. Check why fragment scales/densities differ rather than praising fine fragmentation everywhere. Locate surviving protected details, internal structure, relationships and paper/motif rhythm at thumbnail, normal/delivery and detail scales. More pieces alone do not pass; fewer pieces, easy assembly and exterior whitespace cannot excuse missing observation.
- `subject_colour_accuracy`: compare the actual subject or blueprint, frozen observed/target colours and actual whole-object colour reading. Check characteristic colour-patch placement and light/dark proportions, not just recognizability of the silhouette. Native material variation may enrich the object without changing its defining hue families. Distinguish legitimate print variation from unrelated coloured planes.
- `theme_and_originality`: locate the evidence in the picture, including what changed relative to the source photos where relevant.

Material clarity cannot excuse lost anatomy, wrong object colour or an
underdeveloped picture. Do not record these as harmless `accepted_variations`.

### G9: repair the cause, accept harmless differences

Judge the actual work against the user's request first: identity, pose, proportions,
critical details/readability, composition and the intended thin matte paper style.
Use the approved artwork and colour plan to verify defining hue families and
light/dark relationships. Allow variation in shades, lettering and motif placement
within those roles. A user-supplied blueprint and explicit user constraints remain
binding.

Use this cause-to-action routing for defects in the actual final composite:

| Observed main cause | Preferred local repair |
|---|---|
| Clear material with a colour or lightness mismatch | Trial a grade that preserves the source and restores the planned colour role. Reselect if grading cannot satisfy both checks |
| Unsuitable motif scale or direction | Reselect actual source position, sampling scale or direction |
| Blurred material or dominant photographic scenes, folds or reflections | Reselect within assigned stock or revise cuts; source replacement requires explicit user instruction. Never conceal it with blur, white rims or shadows |
| Distracting tears, exposed core or contact shadow | Official local edge/core/shadow controls |
| Defining parts merge into neighbouring material | Local material or value separation within the selected cuts |

Use existing `actions` and `comparison` records to locate the defect, explain its
main cause, describe the actual change and its observed before/after effect.
For a planned repair record the intended action; after rendering record what was
actually done and whether it improved the image. Retain unchanged choices and the
previous best. Do not infer improvement from changed parameters or version count.
If a repair does not help, reconsider the cause or choose another local method;
keep the reviewed geometry and assigned stock. Follow the remaining task
budget and [v2 repair steps](iteration.md#current-v2-routes).

Record harmless differences in optional `accepted_variations: list[str]`. Each
nonblank string locates the difference from internal artwork and explains why it
does not impair the user's goal, form, readability, style or colour hierarchy.
Examples include changed text placement, a different motif arrangement, or small
colour/direction/scale changes that do not damage the work. No universal colour
or pixel threshold or keyword classifier establishes harmlessness: inspect it.

Keep genuine unresolved defects in `remaining_issues` and truthful fail/uncertain
checks. Never move blur, photographic dominance, lost anatomy, a user-constraint
violation or any source/stock/coverage/recomposition failure into variations.
All required checks and mechanical qualification must still pass for `ACCEPT`.
If only harmless variations remain, use passing checks, empty `remaining_issues`,
and `ACCEPT`: variations are information, not issues or a reason to continue.
They appear in the final review, delivery manifest and a separate viewer section.
A review without the field means no recorded variations; never rewrite an
accepted review to add them.

### Local revisions to a preferred version

Compare the candidate with the version the user chose at the same size. At thumbnail scale, check the expression or gesture they wanted to keep. For a lighting or layering request, compare the two in grayscale and follow a lit plane into its shadow and behind the next overlap. Return to colour at delivery resolution to see which source details survive the cut and whether any stray mark crosses a form. If a motif becomes clearer while the host form becomes harder to read, restore that cut and try a different framing.

A dark printed shape can describe the iris while a similar bar across the cheek interrupts the warm shadow toward the jaw. Preserve the eye cuts and reframe the cheek within the assigned source. [Framing checks](knowledge/entries/KC-crop-light.md).

### Subject readability after assembly

Inspect the actual final composite and repeat the check after each revision.
Hide the title at thumbnail size, name what you see, and compare it with the
intended subject. Check that each subject's silhouette and its relationship to
neighbouring objects read at that size. At delivery size, inspect the defining
parts in the approved brief. Follow handles, rims and frames along their length.
Check that they retain a readable width at turns and joints, and that visible
front, side or end faces remain distinct enough to show thickness. Record
where a part flattens into a line, or loses an outline, overlap or contact
against the neighbouring paper, container or exposed SUPPORT.

Resolved source texture is a separate requirement: sharp papers can still merge
when their value, hue and texture character are too similar. For example, a fish
belly and fin can disappear into a plate made from similarly light, grainy stock.
Conversely, strong patterns on every paper can obscure the larger form. Diagnose
the specific boundary or colour mass; do not maximize contrast at every seam.

When light clothing merges into warm-white backing, follow the shoulder, glove and thigh at matched thumbnail size. Locate the fading boundary and try cooler whites and grey-violet folds inside the garment. At delivery size, recheck paper texture and readable folds.

Use the appropriate repair, alone or in combination:

- **Grading:** intentionally separate adjoining value or colour groups with
  bounded, recorded profiles. Keep related subject parts coherent; changing the
  subject's lightness or colour temperature may be enough. Keep defining colour
  roles within the [automatic grading limits](materials.md#automatic-grading-limits).
  Avoid default whole-subject darkening or changes to the supplied SUPPORT.
- **Contact shadows:** strengthen a needed subject/container or overlap boundary
  with a restrained, recorded shadow generated from actual paper alpha. Where
  an object consists of many papers, a grouped silhouette shadow can establish
  its outline without turning every internal seam into a dark line. Keep thin
  matte paper contact rather than floating cutouts or thick relief; see
  [assembly.md](assembly.md#contact-shadows-and-local-white-edges).
- **Local white edges:** adjust exposed paper core only along boundaries that
  need clarification. A short, selective pale edge may recover a dark part;
  excessive white seams may instead need reduction to reunite a colour mass.
  Reassess exposure after darkening materials. Do not add a continuous bright
  outline around every piece or use white edges to cover a geometry gap.

If unsuitable motif scale, direction, missing native detail or wrong geometry is
the cause, review source selection and geometry against the locked baseline. Colour, shadows and paper core
cannot repair those defects. Preserve real source ownership and never paint the
flattened image.

Record `checks.subject_readability` with `status: pass|fail|uncertain` and a
located observation of the actual subject/part and its neighbouring material.
For a repair, record the chosen action and its observed before/after effect.
Compare the corrected whole image at matched thumbnail and delivery scales,
then inspect native details for texture loss, halos and obscured identity parts.
Rerun the relevant grading, source, coverage and recomposition checks against
current bindings; neither stronger parameters nor mechanical PASS proves a
visual improvement.

### Value structure after assembly

Record `checks.value_structure` with `status: pass|fail|uncertain` and a located
observation. Compare grayscale thumbnails of the actual final composite and
the approved artwork at the same size. Check the planned light and dark anchors
in `colour_plan.value_structure` and how the whole subject separates from
SUPPORT. Follow adjoining light and shadow planes, rims, inner walls and
openings. A recessed opening should read deeper than its lit rim. Check whether
a native highlight or dark band crosses a plane in a way that weakens the
intended form. Inspect the affected paper at delivery size to locate the cause.

Mark a change that weakens the form or its readability as a failure. Use bounded
grading when it can recover the intended lightness while keeping the source
recognisable. If the stock cannot achieve that or a mark causes the problem,
try another window or cut within the permitted stock. If overlap needs
more depth, use a contact shadow generated from the actual paper alpha. Return
to geometry if a necessary face or opening is missing. Compare before and
after in grayscale at the same size, then record the new result.

A failed or uncertain readability or value-structure check blocks `ACCEPT`
and calls for a focused repair. Record the affected parts and keep the best
related image locally using `ACCEPT_WITH_ISSUES` or `share-result`, then continue
the repair loop. Follow the stricter qualification rule below for failures of
native material clarity.

### Material, geometry and finish checks

Judge the actual cut in context. Fragments of people, buildings or scenes
can serve the host form. Reject a competing subject. Vary fragment scale,
visible native marks and exposed paper core independently. Keep identity-bearing
details such as toes, leaf tips and flower centres distinct.

Genuine source shading, smooth printed gradients and reflected marks are allowed
when carried intact by a flat crop. Do not ban them simply because they suggest
volume. Reject newly generated within-paper relighting, concavity maps, folds,
regularized ribs or all-over marks without source support. Verify the extent
and direction of a mark against its original patch. Only actual cut edges
and layer contours can produce new paper core and contact shadows.

Inspect the delivered canvas and original-size details. Check:

- subject readability, gesture, proportions, intentional holes and critical connections;
- native lettering, veins, weave and motif scale without blurry enlargement or a competing scene. A small intact motif may serve its host part;
- thin irregular paper edges with quiet stretches, tapering pulp, selective fibres and tight contact shadows;
- shared seams and internal coverage: no SUPPORT cracks, no exposed background in ordinary joins;
- coherent colour/value hierarchy, matte flat paper character and a restrained seam network;
- independent paper, ink, shadow and source records, exact recomposition and unchanged hashes.

Designed spaces between separate objects may expose SUPPORT; ordinary adjacent
paper joins may not. For declared edge crops, compare an independently reviewed
subject mask with the original artwork so frame-touching paper is not discarded
as exterior background. Report ambiguous ownership or leakage and repair it; do
not quietly complete the cropped shape or absorb background into a paper region.

Repeat the [material clarity gate](materials.md#clarity-gate-before-selection) on the actual final assembly, inspecting broad, low-contrast and suspicious planes at 100% delivery size. Compare their source context, raw/graded cuts and neighbouring papers; sharp torn edges cannot excuse a blurred or featureless interior. Compare broad and visually important cuts with the original photo and its sampling frame. Verify that the same native colour character and distinct seam, letter, pattern or transition remain recognisable in the finished piece. In `material_clarity`, locate the inspected regions or piece IDs and name the feature and colour that match. If a defect appears, repair the source choice, sampling or grading and inspect matched before/after crops before acceptance. Mechanical PASS and a completed selection checklist do not establish clarity.

An unresolved failure of native material clarity is a failed qualification, not an artistic imperfection to relabel as `ACCEPT_WITH_ISSUES`. Use `share-result` to preserve the best related result locally with the failed or unverified clarity check recorded, then use the [v2 repair steps](iteration.md#current-v2-routes) with that image and problem list; never turn a repeated failure into a clarity PASS or task abandonment. Reference-supported flat eye details remain subject to the exception in the material clarity gate.

For paper edges, apply the default-preservation and local-exception guidance in [assembly.md](assembly.md). Check that ordinary papers retain default tearing/noise; a genuinely tiny/narrow shape such as the small golden slivers may justify local protection, without softening the rest of the work. Ordinary-paper exposure below `0.35` needs actual near-black material with observed overpowering pale seams, or an explicit user request for less white core. The Sevilla artichoke greens are not that case. Inspect thumbnail and delivery-size appearance; neither a lower coefficient nor a mechanical PASS proves improvement.

For visible eyes, compare aligned crops of the assembly and the approved
unlined artwork at matching delivery size. Use the subject photo or supplied
close-up to judge the intended expression, or the brief for an imagined subject.
Follow each visible eye contour through the lids and corners. Check each
discernible pupil's position relative to the lids, along with any highlight or
rim that affects the expression. Then look at the whole face at thumbnail size
and compare the direction of both visible sightlines with the head turn. Record
any located change in `critical_details` and use the
[local paper repair](eye-details.md#local-paper-repair) before accepting a revision.

Compare the reference and first official fine assembly at matched scale, including
thumbnail, delivery size and native details. For dominant or suspicious regions,
open source context, raw and graded evidence. Identify the main artistic failures
and take an action: reject/reselect a candidate within its assigned material, change crop/direction/
scale, adjust edge protection or regrade. Do not replace this with a batch of
family-level praise or mechanically generated PASS rows. Per-piece selection
bindings can be concise; whole-image judgment cannot be inferred from them.

### Final assessment

Bind `image_sha256` and `layers_sha256` to the actual version. Include
`material_clarity`, `critical_details`, `overlap_and_coverage`, `paper_edges`
and `overall` alongside the composition, readability, value, colour and
texture checks above. Include the final `blind_reading` as specified in
[v2 production](album-v2-production.md).

For `BUDGET_SELECTED_WITH_ISSUES` or `CONTINUE_WITH_ISSUES`, reassess each
`reference_remaining_issues` item on the actual assembly in its original order.
Use `reference_issue_resolution: [{"issue":"EXACT_CARRIED_ISSUE","status":"resolved|unresolved","observation":"Located actual assembly evidence"}]`.
Cuts from assigned stock may resolve a mismatch. Keep the original review
intact. Unresolved issues block `ACCEPT` and require further local repair
within budget.

v16 `review-final` requires `decision` (`ACCEPT`, `ACCEPT_WITH_ISSUES` or `REVISE`),
the usual located checks, and `comparison` with `reference_sha256`,
`inspected_scales: ["thumbnail","delivery","detail"]` and a specific `observation`.
For either acceptance decision, [recheck each recorded visible thin structure](geometry.md#thin-structures) on the actual assembly. Use the exact part names from the selected geometry review in top-level `thin_structures`. If the side disappears in the real materials, choose `REVISE`.
When a best valid version already exists, bind `previous_best_image_sha256` too.
`REVISE` needs located `remaining_issues` and corrective `actions`; it cannot
replace the delivery or promote itself to best. Acceptance requires explicit
`select_as_best` and a comparison-based `selection_reason` when selected.

Reviews and focused revisions are Agent work; do not pause for routine user
quality approval. Retain the best valid version through failed attempts. V2
reports NEEDS_FINE_REVISION for unresolved final checks, including a mechanically
valid interim version accepted with issues. Use the remaining budget for
localized corrections on the selected cuts. Never treat an unverified diagnosis
as a final assembly.

At completion or a workflow quota, follow [final delivery](#delivery) and save
the report. Respect explicit user stops/limits and concrete external blockers.
Quality failure and lack of a complete allocation alone are not external blockers. See
[iteration.md](iteration.md). Qualification of stock, holes and recomposition
remains strict; never manufacture passing records to keep the loop moving.
If no independent reader is available for the final image, record
`independent: false` with the actual `unavailable_reason` and perform the
comparison yourself. The [reference reading](#independent-reference-reading)
has its own availability and quota rules.

## Delivery

Deliver the selected real-material collage once the task is complete. Use the
selected version's original-size PNG. A mechanically verified assembly chosen
as the terminal deliverable may carry disclosed artistic issues. While repairs
continue, or if the task stops with only a draft or unverified assembly, keep
the image locally and give a text status with the actual stage and limitation.
Skip the browser step in those cases.

Use `share-result --image IMAGE --assessment REVIEW.json --output-dir FRESH`
to preserve an unverified assembly or model artwork as a local checkpoint.
Bind `image_sha256`, `artifact_kind` (`real_material_assembly`, `model_artwork`
or `diagnostic_recomposition`), `inspected: true`, `related_to_request: true`,
a specific `observation` and an `issues` list. The command copies the inspected
pixels and writes a local viewing page and `result-manifest.json` with the recorded
checks. Qualification stays with `review-final` and `delivery-manifest.json`.
Keep attempts, evidence and source credits in the run. Describe nearly opaque
seam deficits in proportion to their visible impact. Verify engine evidence
for any claimed v6 render.

### Interactive source-return page

When a supplied figure guides the pose and separate photos supply the paper, a side-by-side figure comparison lets viewers inspect the expression. Keep the cut-to-photo interaction available for tracing the printed fragments. See the [portrait comparison checks](knowledge/entries/KC-portrait-view.md).

Build this page by default from the terminal deliverable. Write `story-text.json`
in the selected run with the work's `title` (up to 24 characters), `lede` (up to
90), and slider labels `start`, `middle` and `end` (up to 28 each). Use plain
text without digits.

```bash
python3 scripts/orchestrate_generation.py source-return --run RUN --text RUN/story-text.json
```

Use the run that owns the selected final image. The command uses its selected
best version. For a specific version, pass `--version VERSION` with the version
directory bound to that same final PNG. Use the returned `result_paths.viewer`.
The shareable output is `VERSION/source-return/index.html`. It embeds the photos, cuts, title, styles and animation runtime so it can be opened offline or sent as a single file. The mapping audit stays in the export folder. The command reuses a matching page package and keeps earlier
packages if a new one is needed.

The paper-texture template in `assets/source-return` is the default for every case, including signed versions. It frames the native canvas. On signed pieces the seal fades in after assembly and appears at full opacity in the exported PNG. The original photos keep their proportions and receive a lightly randomized arrangement per visit. Each torn tape number uses a representative ink sampled from its own photo. The paper control strip contains the reversible playback button, progress slider, count and CMYK controls. On entry and refresh, the pieces fly from their original photos into the collage. The slider measures assembly from empty to full, and the count shows how many pieces have arrived. Dragging stops playback, and reduced-motion mode opens on the completed work. Export renders the full collage at the work’s native resolution with the current sampling, appearance and screen settings.

While any paper is away from the collage, a dashed line matching the rectangular paper frame’s border color marks the final silhouette beneath the pieces. It follows the combined cuts, including openings and separate shapes, without tracing seams. The guide disappears when the last piece settles and returns on reverse playback. Keep it out of the detail view and exported PNG.

On desktop, the two-column photo layout keeps at least 90% of its width-based scale. When the photos exceed the available height, scroll the right column to see the remaining originals. Hovering, playback and the progress slider leave the scroll position unchanged. Closing the detail drawer returns to the same position.

In both directions, the departing paper peels far enough to reveal its back. Its trailing edge stays curved throughout the flight. At touchdown the leading edge holds its position while the remaining curve progressively presses flat, with the printed face visible. The viewer uses the bundled Paperlab lift and sticker behavior with WebGL and uses Canvas 2D when WebGL is unavailable.

Generate the heading from the title and the original photos of this run. The builder reads the actual glyph outlines from the bundled OFL-licensed Child Fun Sans (游趣体) font. For this regular-weight face, the title renderer slightly expands the paper strokes inside the SVG. English words use the bundled Tape Flow face in its original weight, with letter spacing and flourishes preserved across each phrase. Select another covering TTF/OTF with `NEWSPAPER_TITLE_FONT`. The generated SVGs embed the cut textures, so viewers do not need that font installed. Stroke guides for the calibrated glyphs are keyed to the exact font file. Other glyphs are partitioned along their own ink contours and stroke directions. Apply the torn-fiber renderer to individual stroke cuts. At display size some seams should reveal warm paper core, with quieter stretches between the tears. Keep counters open, joins legible and thin marks intact. Use dark, recognizable strokes to anchor several contrasting hues from the case’s material. Inspect the rendered heading at 44 px desktop and 34 px mobile, including punctuation or uncommon characters. If textures obscure a character, correct its cuts or material selection and regenerate before delivery.

For a glyph that needs art direction, put `title-strokes.json` beside the input `story-text.json`. Use `{"font_sha256":"…","glyphs":{"字":[[[x,y],[x,y],[x,y]]]}}` with numeric coordinates. Supply one polygon per intended stroke, in layering order, in the glyph’s tight 0–100 bounding box (top-left origin). The builder intersects each polygon with the font outline, so the same stroke can turn or hook. The file is optional and its contents participate in export reuse.

The page animates each recorded cut back to its exact location
in the original photo. In the built viewer, open the source views for the main
cuts and any other cuts whose native marks are hard to recognise.
Use the displayed sampling frame to compare
the original area with the finished cut. A viewer should be able to match their
colour character and the same seam, letters, pattern or visible transition. If
that match is hard to see, revisit the selection or grade and check the updated
piece in context. If a changed,
missing or treated source, or an invalid cut, prevents exact tracing,
use the existing per-piece production record from the selected run's
`delivery-manifest.json` (`viewer`) and briefly state why the animation could
not be generated. Keep the selected PNG available. With local Chrome and Node,
`node scripts/check_source_return.mjs PAGE 1440x900` checks the interactive page.

Click a paper to open the viewer drawer. Move, rotate or scale the sampling
frame on the source photo to preview a new texture on the same paper. The
preview applies the paper's recorded color grade to the new sample. The
browser saves each adjustment locally for the exported version and uses it
when the paper returns. The header's 撤销 and 重做 controls step through gestures
across papers until the page reloads. Buttons and shortcuts work with the
drawer open or closed. The resulting sample is saved like any other adjustment.
Local adjustments do not change the PNG or the mapping audit.

The 调色 drawer opens on the selected piece’s recorded grade. It shows the original and graded Lab coordinates, and expresses the grade as equivalent lightness, contrast, saturation and hue values. The original strength blends the recorded grade. Manual slider edits are saved separately and reset to the original grade. The Agent’s automatic grading limits do not apply to manual adjustments, reloading saved edits or exporting the edited PNG.

The control strip’s CMYK 网点 switch applies one screen in the assembled collage’s
canvas coordinates. It covers fully inked paper interiors and preserves original
photos, torn edges, paper fibers, shadows, backing paper and the seal. The 网点
panel adjusts frequency, output DPI, angle, tone, sampling size and strength.
Sampling and appearance edits update the composite and its protection masks.
The preview starts off and uses the same screen as the PNG export.

For full recording, save the run report and timing export. Then open the selected HTML once in the
default browser before sending the final reply. On macOS use
`/usr/bin/open "/absolute/path/to/index.html"` with the required GUI permission.
On Linux with a desktop, use `xdg-open` if available. When launch is unavailable or fails, provide the local HTML link and briefly
state that it was not opened. The final reply contains the title, one embedded
final collage and text links to the original PNG and the HTML. Leave all
earlier preview images and preview links in the progress updates.

End the unsigned delivery message with one optional question about adding a
personalized stamp and handwritten date. Ask for the user's name or desired
inscription in that question. A selected version can still be under repair;
only ask when the finished collage and its links have actually been presented.
Treat an answer requesting a stamp as a follow-up to that delivery. Follow the
[post-delivery stamp workflow](optional-capabilities.md#post-delivery-stamp).
