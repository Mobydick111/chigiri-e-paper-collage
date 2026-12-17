# Optional work

These capabilities are conditional, not mandatory stages of ordinary generation.
Use the same source identity, current hashes, independent layers and finite task
scope as the main workflow. Inspect each script's `--help` and version checks
before applying it to a run; a legacy-only utility is not a current-run bypass.

## Matte-print material treatment

Use only when real photographic gloss or harsh tonal modeling prevents the intended
flat paper medium. Clear source material needs no treatment. Prefer better crop
selection and bounded grading when sufficient.

Preserve geometry, lettering, faces/motifs and all protected material content;
retain original, treated effective file, transformation request and comparison.
Use the selected image backend for model-based treatment, following SKILL.md.
Do not replace the source photograph with generated texture, invent print or
restore gloss removed by an approved treatment. Raw and treated versions share
one original inventory and the lower effective detail budget.

Require a located original/effective visual check before the treated material is
used. If treatment fails, retain the failure evidence and use the clear original
where viable. An optional treatment failure alone need not stop the collage.
Do not silently increase treatment attempts or make every run read a treatment
manual. Treatment artifacts from older runs belong to those runs' git snapshots, not the current scripts.

## Local v6 edge revision

Use after an actual fine-rendered defect: overly broad core, smooth artificial
outline, broken narrow connector or an interior seam with inadequate overlap.
First establish whether the problem is source, geometry/coverage or edge fields;
an edge change must not camouflage a missing piece or blurry material.

Keep the default `tear_strength: 1.0` and `edge_noise_scale: 1.0` on ordinary
papers. Tiny/narrow structures such as small golden slivers may need local
reductions to preserve their actual shape; this does not justify reducing the
rest of the work. Follow [assembly.md](assembly.md) for the local exception.

Keep ordinary-paper white-core exposure at its `0.35` starting value. A lower
value needs genuinely near-black material with observed overpowering pale seams,
or the user's explicit request for less white core. Green/olive/blue-green
papers such as the Sevilla artichoke are not sufficient grounds. Record any
justified override in a new piece-plan, preserve the physical cuts and frozen
source samples, then recheck actual coverage and appearance at delivery size.

For weak core, increase exposure before adding local accents; see the independent
width/contour controls in [assembly.md](assembly.md). Do not force every boundary
to a minimum 2–3 pixels or use full-canvas wide regions and long accents to meet
a median-width target. Keep narrow/near-absent runs between wider tears. Frozen
presets and already compiled NPZ fields keep their old behavior: to adopt the
new pulp model, copy the preset with `edge.pulp_model: independent-fracture-v1`
and compile fresh fields into a new revision, then review the result.

The maintained helpers are `prepare_edge_revision.py` and `revise_paper_edges.py`.
Prepare a new revision directory with immutable baseline, located affected piece
IDs, allowed local region, actual placement scale, requested paper/ink contour
changes and expected preservation. Let the official renderer calibrate/render.
Never repair the flattened PNG or hand-author engine success events.

Two boundaries matter independently: the physical paper silhouette and printed
ink edge. Irregular white paint inside a smooth unchanged alpha is not a torn
paper outline. Keep quiet stretches, tapering pulp peaks, teeth and fibers without
forcing a wide white stroke everywhere. A real thin tip can need topology
protection without replacing its entire silhouette by a clean mask.

Local revisions preserve material transform, raw pixels and bounded grading unless
those are explicitly the diagnosed change. If geometry/overlap changes, rebuild
full-cut occupancy and candidate evidence. Compare before/after at actual final
size, inspect both exterior and internal joins, and rerun coverage/recomposition.
A render success record proves execution only; keep the visual observation.

## Additional provenance maps

The normal package already includes per-layer source evidence and credits. Make an
extra numbered source map when the user asks or when it clarifies a disputed cut.
Use recorded original coordinates, correct EXIF convention, actual layer IDs and
source crop bounds; a rounded screenshot rectangle is not ownership evidence.

Keep map annotations and HTML/SVG/JSON/CSV exports in a task-local provenance folder.
Map overlays are diagnostic pixels and never enter final material or generation
inputs. Ensure numbered regions point to the current selected version and hashes.
Do not fake old run fields to make an older provenance utility accept new output. Use current layer records or an explicit adapter.

## Post-delivery stamp

Finish the unsigned collage, its review, source-return page (or documented
fallback). In full recording include the report and timing export. Show the collage and delivery links first.
At the end of that message, ask once in the user's language, for example:

> 要给这张拼贴加一枚带手写日期的印章吗？想加的话，请告诉我你的名字或想刻的字，我会取第一个字或字母入印。

A decline or silence leaves the delivered task complete. A reply containing a
name or inscription in answer to the offer is sufficient to proceed. If the
user answers only “yes”, ask just for the name or text. Use the supplied text,
preserving the case of its first letter. `山海` yields `山` and `jing` yields `j`.
This applies equally to names and requested inscriptions. Take the date from
when the unsigned collage finished in the user's local time zone and format it
as `YYYY.MM.DD`, even when the user replies on a later day.

Apply the [same backend priority](image-backends.md#post-delivery-stamp-generation)
when preparing a raw stamp. Use the run that owns the delivered version and pass
`--backend` if the selected backend differs from the one recorded in the run:

```bash
python3 scripts/orchestrate_generation.py prepare-stamp --run RUN --text '山海' --date 2026.11.23
```

Send the frozen prompt to the selected image model.
Generate an original small vermilion seal on the left and the full handwritten
date in fine charcoal ink immediately to its right. Read them together as a
single horizontal line. Leave a narrow gap and align the middle of the seal
with the body of the writing. Its height should match the numerals or rise just
slightly above them. The date occupies most of the line. Ask for both elements
together on an empty ground, using the user's glyph and the actual date.

For the seal's scale and placement, see the [linked Kimura works](kimura-observation.md).
In the goldfish picture the compact red seal sits just below the right fins;
in the fish-scale picture it occupies the open paper below the rear body.
Kimura's watermelon and blue soda float show a short handwritten date directly
to the right of the seal, near its lower edge. The pair sits at the lower left
of the watermelon and the lower right of the soda. [Published examples from the artist's account](https://www.shoppingdesign.com.tw/post/view/5008).
For this workflow, use the requested nearly equal seal and numeral heights.
Keep generation text-only and use the user's glyph for the original mark.

Inspect the actual model return for the exact glyph, every date digit and the
left-to-right arrangement. If the mark is oversize, the date is on a second
line, or the lettering is wrong, retain that output in its attempt. Run
`prepare-stamp` again with the same run, text and date to obtain a new request,
then make a new model call and inspect its result. Each model return belongs
to its own immutable attempt. A placement-only adjustment to a successful mark
can reuse its original request and returned pixels.

Inspect the delivered canvas and choose a size and position in its available
space. Balance the subject visually, keep the date legible and clear of both
the subject and the canvas edge. Supply the upper-left coordinates and width
of the complete trimmed mark in delivery-canvas pixels:

```bash
python3 scripts/orchestrate_generation.py apply-stamp --run RUN --request REQUEST --image IMAGE --xy X Y --width WIDTH
```

The workflow removes the background, retains the independent transparent stamp
and records its source and placement. Inspect the signed PNG at thumbnail and
delivery size for ink legibility, halos and visual balance. Adjust the placement
with the same model image if needed. Deliver the signed copy with its own
original-size PNG link and source-return HTML link. The stamp fades in at its recorded position after the last paper settles.
On reverse playback it fades out before the first paper lifts. If page construction
reports an error, repair it when possible. For an unrecoverable source-return
failure, deliver the signed PNG, label the fallback page as the original
production record, and disclose the limitation. The signed follow-up completes
the stamp request.

## Placement and reflow

Follow [final placement](geometry.md#final-placement) to set the assembled group's
scale and position on the standard delivery canvas. Reframe an assembled version
for a composition or bottom-paper issue, or for a user-requested layout change.
Check the actual paper layers for thin parts and identity details after reduction,
and for native material clarity after enlargement.

Retain source contracts where transforms are unchanged. Changed scale or geometry
requires updated footprint/evidence and paper-edge calibration at the actual
placement. Verify whole-subject position, blank space, coverage and exact layer
recomposition again. Preserve the previous selected result until the new one is
valid and visually better for the user's requested layout.
