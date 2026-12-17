# Eye expression in human and animal subjects

Use these observations when planning the eyes and when reviewing each rendition. Judge the expression against the subject photo or supplied close-up, or against the intended pose and expression for an imagined subject. During assembly, compare the paper cuts with the approved unlined artwork to see where a feature changed. If the same discrepancy is already visible in the artwork, return to the subject or brief to guide the repair.

- **Opening and contour.** Follow the visible stretch of each lid. A closed eye can be read from its lid arc. In profile or partial occlusion, use the exposed contour. Compare tilt, opening height and side-to-side differences with the head angle. A half-closed eye may carry its expression almost entirely in that one arc.
- **Socket and lid line.** Observe where brow, cheek or fur meets the lids, which stretches of the lash line appear dark, where the line tapers or disappears, and how much iris the upper lid covers. In paper, an overlap and a small change of value can show this depth. An even dark ring or a broad pale rim can turn a softly shaded eye into a staring one.
- **Gaze.** Where a pupil is discernible, locate it relative to the visible lids and corners. Compare any exposed iris, white or catchlight with the reference. When both sightlines are visible, judge them together with the head turn. A small pupil shift can redirect attention even when each outline is convincing on its own.
- **Repair in paper.** If a relaxed face looks alarmed, compare aperture, lid overlap and pupil placement first. If the socket looks hollow, check the area and contrast of the surrounding dark paper. Preserve the observed eye shape through the larger arcs while allowing short irregular tears and visible native print. Check again in the whole face at normal viewing size.

## Local paper repair

Read when segmentation or the first fine assembly loses an eye's pupil, highlight,
iris, rim or other expression-bearing detail. A single physical paper in the
reference need not remain one production cut: its native print may be impossible
to find in the allowed sources. The Agent may repair the eye autonomously after
whole-image assembly, within the existing fine revision budget.

### Locate details lost between the approved artwork and the assembly

Inspect the unlined original eye and actual assembled eye at matching delivery
size, with native-size crops for diagnosis. Locate the eye outline, pupil/gaze,
light/dark arrangement and any meaningful highlight or rim. Keep those that shape
the expression. Do not add a generic white dot to every eye or invent realistic
iris anatomy when the reference uses a simple dark mark.

A missing guide cell is not proof that a detail is absent. Small eye details may
be restored from original-art evidence without another model call or guide-edit
attempt. This local exception does not permit unrelated pose or anatomy drift.

First inspect the selected native cut. Keep it if its print already makes the eye
convincing. Otherwise choose either a small real-paper overlay for the missing
pupil/highlight/detail, or a local repartition of the eye into suitable papers.
Choose whichever preserves the expression with less visual clutter; no fixed
number of eye pieces is required. A highlight is pale material, not a SUPPORT
hole; a pupil is dark material, not a painted dot.

## Shape precision without losing material

Trace the original eye's actual tilt, asymmetry, pupil silhouette and highlight
shape/offset. Inspect the visible masks together before material selection.
Correct guide-stroke spikes, stray micro-islands, stair-step notches and merged
light/dark corners against the original; do not keep them merely because a
detector produced them. Do not replace an irregular eye with concentric circles,
inflate its pale ring, or enlarge a light spot simply to make it survive.
Correct ownership before the initial geometry acceptance. Avoid extra render noise or a painted patch. Preserve the local visible union, surrounding silhouette and
gaze; record changed neighbours and revalidate their full cuts as usual.

Let the original artwork determine the eye's texture, contrast and degree of
simplification. If it has visible texture, choose native source marks with a
compatible scale and character; do not flatten them merely for readability.
If it uses flat colour, near-uniform paper or simple black/white shapes, those
are valid targets, not defects to reject or reasons to add texture. Select quiet
real-source material and use the existing bounded grading path where appropriate;
source authenticity still applies. Judge pale markings, tonal extremes and
simplification against the reference and surrounding collage, not a universal
preference for textured or graphic eyes. Inspect the actual cuts at native size
and the eye's integration at delivery size.

## Local edge controls (v6)

Pupil and highlight cuts default to **no exposed pale paper core**. An actual pale
rim in the artwork remains its own textured paper; it is not a renderer-added
white border around every nested cut. Start these small details with a modest
reduction in physical tearing and edge noise, for example:

```json
"edge_options": {
  "exposure_scale": 0,
  "tear_strength": 0.2,
  "edge_noise_scale": 0.25
}
```

`exposure_scale` is a per-piece absolute override in 0..1, not a multiplier of the
whole-plan `paper_finish` setting. Zero keeps ink coverage equal to paper coverage
including antialias pixels, so residual inner noise cannot create a white halo.
With the current `independent-fracture-v1` pulp model, `tear_strength` reduces
only physical bites/drift (0..2, default 1), leaving pulp width unchanged;
`edge_noise_scale` reduces fine contour/ink-edge jitter (0..1, default 1).
Neither edits source RGB, grading or native surface texture. These values are
starting points, not mandatory constants; preserve a slight hand-cut asymmetry
without letting full-subject-scale teeth eat tiny features. Reduce the eye base's
tearing too if needed, but decide its core exposure from the actual artwork.
Do not apply these eye settings globally or infer them from a material-family
name. Explicit piece options keep unrelated cuts and historical replays intact.

Prefer a new fine assembly for eye changes. The local edge-revision compiler also
carries the noise/no-core controls; for zero-width detail revisions record
`allow_subpixel_reason` explaining the intentionally absent pale border.
Unselected pixels remain frozen, so an editable mask must include any old halo
that is to be removed. Check ownership artifacts before geometry acceptance. After acceptance protect the expression using existing material and edge controls.

## Prepare expression details before the first mask approval

- During the initial geometry review, on the original-canvas labels, split
  only the affected parent paper(s) into an eye/base remainder and detail regions.
  Their visible union must equal the previous ownership; keep silhouette and true
  holes unchanged. Each positive region remains a physical paper.
- Eyes and expression are protected. For all v2 routes, split eye
  details during geometry review with a `geometry-fix` `assign` entry to a new
  ID; once locked, improve the eye only through material, grading and edge options.
  Order children so base paper is below pupil/detail paper and a highlight is
  above its supporting paper. A visual overlay is represented by a new visible
  owner plus the builder's real lower-paper underlap, not a post-render sticker.
- Update `critical_features` IDs, bounds, located evidence and useful minimum
  visible area for each expression-bearing detail. A whole-eye feature alone
  cannot prove that its pupil or highlight survives. Keep unrelated features.
- Search/select real allowed source cuts for changed pieces. Reuse only pieces
  with unchanged visible and full masks; a base with a changed full mask
  needs current material evidence too. Charge all full cuts/underlaps to the same
  finite stock. Tiny targets need an evidenced light/dark grading fallback when
  original-art samples are insufficient; guide-colour pixels are never a target.
- Rerender through the official assembly. If tearing eats the detail, first
  correct its size, position or local edge protection; keep its observed shape
  and avoid a thick white halo. Never paint or paste onto the flattened output.

Compare the affected cuts before and after repair for contrast, detail size, placement and material integration. Judge the expression of the whole face at delivery size against the subject photo or intended expression.
Check pupil/highlight borders for unwanted pale halos and excessive teeth at
native size; at thumbnail size compare readability and style with the original.
Accept graphic simplicity or visible texture according to that reference, and
report any remaining shape or texture mismatch rather than calling readability
alone a pass.
Actual paper survival and recomposition must pass alongside visual review. Record
the repair reason, changed IDs and remaining differences in the final assessment.
If it still loses a defining detail, revise or disclose it as unresolved; do not
approve it merely because a generic eye region survived. Preserve the best valid
version; at a workflow quota select the best existing result and continue downstream or deliver it honestly, without asking for more quota.
