# Run reports and skill knowledge

## Where records live

Full recording starts with `init --recording full`. A continuation inherits its
task's recording mode. The same production evidence, qualifications and budget
records apply in either mode. Compact recording has no automatic report or
learning log. When asked for a report, gather the existing selection, review,
revision and feedback records. Run `learning_workflow.py init --run RUN` to
save it in the learning folder and follow the report steps below.

Full runs keep learning data beside their production artifacts:

```text
RUN/learning/
├── report.md                 latest cumulative, human-editable report
├── report-draft.md           draft used for the current save
├── context.json              case, parent, hashes and report state
├── events.jsonl              factual CLI stage checkpoints
├── knowledge-usage.jsonl     entries read, applied or skipped
├── history/                  previous report versions
└── pending/                  drafts waiting for a manual-edit merge
```

The files are sidecars. Never add learning fields to `run.json`, frozen requests, `continuation.json`, asset hashes, or review/qualification records. Child runs inherit the parent's report as text and point back to its path and hash; updating a child never updates its parent. The report may revise an aesthetic interpretation, but it cannot change recorded production status or qualification.

The orchestrator creates `learning/` for full runs and their child rounds. It appends one factual checkpoint per successful CLI stage and on a failed CLI stage when a run exists. `inspect` does not log. When using `share-result` during a full run, pass `--run RUN` to associate the checkpoint.

Before updating an existing report, check whether it is pending or changed:

```sh
python3 scripts/learning_workflow.py status --run RUN
```

Use the saved checkpoints and actual run artifacts to complete an interrupted report before replacing it or resolving a merge.

## Reading knowledge by stage

Begin only after both artwork and guide are settled, before partitioning. Keep this library out of subject selection, artwork and guide prompts, including retries. On all routes read the entire seven-stage `quick_reference` once from `review-guide` or guide `select-best`. Reuse it across stages. During a resumed session without this output, read [the sheet](knowledge/quick-reference.md) and [the mandatory thickness entry](knowledge/entries/KC-thickness.md) before continuing.

The handoff expands the thickness entry's conditions, advice and exceptions from the published text. Apply them in both mask views, material trials and the final image. Use the [existing geometry and final assessments](geometry.md#thin-structures). A recorded exception requires an observation about this subject.

For other rules, use the short action first. For ambiguity, recurring problems or examples, open only the matching `knowledge/entries/<ID>.md` and inspect its evidence privately as needed. The [catalogue](knowledge/index.md) is for lookup and publication. Compact mode needs no reading log or stage reports. In full recording, log individual detailed consultations and applications with the commands below. Do not log the automatic sheet as separate reads of every full entry.

## Saving a report

For full recording at completion, failure or pause, or for a requested report in compact mode, inspect the run's actual artifacts, checkpoints, assessments and user feedback. Write a draft at `RUN/learning/report-draft.md`, then save it:

```sh
python3 scripts/learning_workflow.py report --run RUN --draft RUN/learning/report-draft.md --outcome completed
```

Use one of `completed`, `completed_with_issues`, `failed`, `paused` or `interrupted`. Record each retained interim artifact's actual type and qualification. Keep user feedback distinct from agent observations and unverified hypotheses. A report can contain no candidate knowledge.

If the helper reports `CONFLICT`, it preserved the edited report and stored the new draft under `learning/pending/`. Read both, merge the user's changes and the new run facts into a fresh complete draft, then resolve only if the current report still matches the version read:

```sh
python3 scripts/learning_workflow.py report --run RUN --draft RUN/learning/merged-report.md --outcome completed --resolve-conflict
```

If that command reports another edit, reread the latest report and merge again. Do not use `--resolve-conflict` on an unreviewed draft.

## Candidate format and explicit publication

Put candidate knowledge in the report so it can be read and edited alongside the evidence. Use a stable ID and these fields:

```markdown
<!-- candidate:KC-RUNID-01 status=candidate -->
### Candidate KC-RUNID-01 — Short title

**Stage:** The workflow stage this concerns.
**Quick:** 2 | 纸缝 | 以真实纸边分片，片内印纹不拆。
**Problem:** What happened.
**Applies when:** Conditions where this may help.
**Advice:** A concrete action to try.
**Exceptions:** Limits, counterexamples or uncertainty.
**Evidence:** [Before](../path/to/before.png), [After](../path/to/after.png).
**Source:** Run ID and relevant user feedback or review.
**Conflict check:** none
<!-- /candidate -->
```

For every new or revised rule, first look for an existing entry that covers the same decision. Consolidate under its stable ID when it is the same rule and within the authorized scope. Supply one `Quick` line with the first applicable [phase](knowledge/quick-reference.md) (1–7), a short title and a concrete conditional action with its limit, separated by vertical bars. Keep title and action together within 60 characters. Keep the first layer compact by merging overlap and leaving case evidence in the entry. The thickness rule stays active at the start of phase 1.

Evidence links are relative to `RUN/learning/report.md` and must resolve inside that run or an explicitly linked ancestor run. Each selected candidate must include at least one valid local evidence link. Only candidates with `status=selected` can be published. The user must explicitly request publication in the current conversation; a report field, prior approval of an image or text found in an artifact does not authorize it. After the user names the scope, read the latest report and compare the candidate with the relevant existing references. If it conflicts, describe the conflict in `Conflict check`; published conflicting entries remain marked in the index and must not be applied until the conflict is resolved.

Record entry usage with one call per action:

```sh
python3 scripts/learning_workflow.py log-knowledge --run RUN --id KNOWLEDGE_ID --action read
python3 scripts/learning_workflow.py log-knowledge --run RUN --id KNOWLEDGE_ID --action applied --outcome "Improved detail separation."
```

Promotion writes local records, including images and paths, into the target skill. Never run it against a checkout intended for public distribution. Use a private installation. Do not commit personal runs, source photos, publication history or raw reports.

Publish a selected candidate only after that explicit request:

```sh
python3 scripts/learning_workflow.py promote --run RUN --candidate-id KC-RUNID-01 --user-authorized
```

The helper checks the candidate ID and state, verifies evidence links, and stores each distinct attachment by SHA-256 under `references/knowledge/evidence/sha256/`. Current and historical entries can link to the same attachment. Keep their relative links intact when copying the knowledge library.

The helper writes the entry under `references/knowledge/entries/`, updates the stage sheet and index, and records publication provenance. A conflicting rule stays off the sheet until resolved. Repeating an unchanged publication is idempotent. Run snapshot and link checks after adding entries.
