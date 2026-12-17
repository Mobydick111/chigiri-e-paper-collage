# Repair loops, model editing and honest interim results

Read when any artwork, guide, geometry, material or final-quality gate fails,
or when the current design is hard to realize from real sources.

## Current v2 routes

For album, text, designated reference and direct artwork, stay in this run and respect the shared budgets below. Use [v2 production](album-v2-production.md) for artwork and guide retries. Keep approved artwork immutable after the two geometry checks. A search failure or an exhausted stock position calls for targeted source alternatives, never a model redraw. A specific motif may qualify for a [separate local comparison](geometry.md#material-led-local-comparison) before successful material selection, except on direct artwork. Preserve the locked geometry and assigned sources in every subsequent repair.

After missing or conflicting stock, follow the recorded material diagnostics and [selection procedure](materials.md#comparing-trials). After a final failure, keep the best version, adjust the affected material, bounded grade or edge treatment, and compare at matched sizes. The v2 repair states are NEEDS_MATERIAL_REVISION and NEEDS_FINE_REVISION. A focused board and exact preview use no assembly attempts. Newly sampled candidates spend the existing search budget. Use the quota procedure here when required.

For a tracing error, retry the guide against the selected artwork. For poor candidates, try a different crop, direction, sampling scale or bounded grade within the assigned stock. For competing cuts, expand spatially distinct options. Re-cropping never creates extra stock. Replacing an assigned source requires an explicit user instruction, even across runs. Follow [cause-based local repair and accepted variations](joint-review.md#g9-repair-the-cause-accept-harmless-differences) for the final assembly.

## Continue rather than abandon

A failed quality check rejects the current proposal or its qualification, not the
user's task. Carry the actual imperfect result, failure evidence and concrete
changes into the next iteration. Keep interim images in the run and give brief
text updates on meaningful progress. FAILED, COMPLETED_WITH_ISSUES or an
allocation conflict calls for diagnosis; the task budget below limits further
operations without turning an imperfect result into a qualified one.

Task budgets initially allow 4 artwork calls, 2 guide calls, 6 material searches,
3 assemblies and 2 diagnostic assemblies. The shared ledger also tracks up to
2 successful trial-evidence preparations per artwork attempt where applicable.
V2 moves from reference review to tracing without a preselection trial.
After geometry review, the [independent trial art review](materials.md#independent-trial-art-review)
allows two repairs across the case. Each of the first two recorded REVISE verdicts
adds one material search, even if the initial six were spent. Replanning from existing
cuts and reviewing the trial spend no searches or assemblies. A third REVISE
returns `TRIAL_REVIEW_EXHAUSTED`. Preserve the trials and critique locally and
report the unfinished stage. No quota selection can approve a failed trial.
`case_id` and shared `case-budget.json` persist across linked runs;
same materials or sibling folders do not merge independent creations. Continue an
existing task with `init --continue-case RUN`; missing shared records must be restored,
never silently reset. `inspect status` shows `{used, limit}` for each budget.

Preparation freezes a request without spending a call. API transport atomically
accounts just before sending; for built-in, run `start-call --request REQUEST.json`
immediately before invoking the model. Started failures count, and pending calls
occupy capacity even before `record-image`. Record every outcome; repeated recording
does not charge twice. An actual unreserved call is still recorded truthfully and
flagged for accounting recovery, never used to excuse a new over-budget call.
Numerical searches retain their per-search computational limits as well.

Before preparing fresh artwork, the program checks remaining artwork and guide capacity. Actual artwork-call reservation rechecks both under the shared lock. A new artwork cannot borrow an old guide bound to different pixels. If guides are exhausted, keep working from an existing reviewed guide/geometry/assembly in its owning run, or retain the best available result locally and record its unfinished stage. Do not spend a leftover artwork call on a new version with no guide path. This checks available capacity, not a guarantee that the next guide will succeed.

## Select the best and continue at any quota

Every workflow quota is a stage-selection checkpoint, not a permission request.
At `SELECT_BEST_AVAILABLE`, stop retrying that category, visually compare the
existing results, select the best one and continue the available downstream work.
Do not ask the user to add calls, extend a quota, confirm continuation or choose
among retries. Do not reset the shared case, increase counters or silently make
another call in the capped category. Per-search numerical bounds remain finite.

At the artwork quota compare all available topics and attempts, including those that were misidentified. Choose the best working reference and carry the reader's actual observation into production. For album runs, selecting an earlier topic restores its frozen brief along with the image.

Use the existing result's own run so its brief, sources and hashes remain bound:

```sh
python3 scripts/orchestrate_generation.py select-best --run RUN --assessment BEST.json
```

The Agent writes `BEST.json` after inspection, for example:

```json
{
  "field": "artwork_calls",
  "selected": {"path": "/absolute/run/reference-attempt-1.png", "sha256": "ACTUAL_HASH"},
  "inspected": true,
  "inspected_scales": ["thumbnail", "normal", "detail"],
  "selection_reason": "Compared all available attempts. This one preserves the complete leaf crown while the others duplicate the cut face.",
  "remaining_issues": ["The generated red crackle lacks an actual source."],
  "actions": ["Keep the composition and replace that surface with independent cuts from the assigned real stock."]
}
```

Apply the same rule to every category:

- `artwork_calls`: choose the best reviewed art, then guide and assemble it. Failed
  reference judgments stay failed; `BUDGET_SELECTED_WITH_ISSUES` records this working
  choice separately. Repair its material/surface problems with actual sources and
  explicitly reassess each carried issue at final review.
- `guide_calls`: choose the best existing reviewed guide for the same clean art;
  repair tracing/ownership against that original during geometry work. Preserve
  failed guide judgments and verify final coverage, connections and holes.
- `material_searches`: choose the best actual search report and continue whole-stock
  planning, native-cut inspection and exact material selection from its candidates.
- `assemblies` or `diagnostic_assemblies`: choose the best existing actual image,
  review it and record its actual qualification and stage. A selection never
  certifies a failed source, stock, clarity, topology or recomposition check.

Choose by concrete visual merit and usable verified evidence, not by recency or
score. Preserve a previously accepted solution. If no legal downstream operation
remains, follow [final delivery](joint-review.md#delivery) for
the selected real-material collage or a text status if only interim evidence
exists. If a provider failed, preserve earlier results and explain the concrete
capability that was unavailable.

Repeated identical located failures require a targeted change appropriate to the
current stage, respecting locked geometry and source bindings. Merely changing demand numbers or unrelated notes
does not count; a correct design need not change just because model execution failed.

Complete with an acceptable result. Respect an explicit user stop, budget or
deadline. A concrete provider, tool, permission or service blocker can suspend
work: save the related image and checkpoint locally, state the blocker in text
and resume when it clears. Unresolved artistic quality or a difficult material
allocation is not such an external blocker. Do not invent a successful result or
claim to have made an unavailable model call.

## Keep an imperfect actual assembly when possible

If every paper has real candidates but allocation/visual selection cannot
qualify, render a provisional assembly before carrying it onward:

```sh
python3 scripts/orchestrate_generation.py assemble-diagnostic --run RUN --search-report SEARCH/material-search.json --output-dir FRESH_DIAGNOSTIC
```

Optionally pass `--choices CHOICES.json`, containing exact actual candidate IDs
for every piece (`{"candidate_ids":{"1":"1-0001"}}`). Otherwise provisional
ranked choices are used, explicitly without Agent approval. This command uses
official geometry, real-source sampling, bounded recorded grading and v6 paper,
ink, shadow and composition functions. It omits only qualified-selection review;
actual evidence/source/geometry bindings and sampled pixels are still checked.
Stock reuse, holes, broken connections and all other failures stay in the saved
reports. It cannot create a verified version, change best_valid_version or write
a passing delivery. Keep the exported image labelled unverified in the run, then
use its located defects to repair the current material choices within the remaining budget.

When a paper has no actual candidate, do not fill it with synthetic or reference
pixels. The command checkpoints the missing pieces and actual model artwork;
use the missing piece IDs to target the next search within the locked geometry and remaining budget.
If sampling/gradation itself fails before a diagnostic image can be produced,
carry the available related artwork and exact error instead. Never stop simply
because that particular render is unavailable.

`ACCEPT_WITH_ISSUES` keeps an interim result. If the selected best version
still has issues, the run returns NEEDS_FINE_REVISION. A failed native clarity check stays
unqualified. At exhausted workflow categories, follow
[final delivery](joint-review.md#delivery) with the actual qualification.
