---
name: methods-experiments-writer
description: 方法与实验章节写作 / Methods and Experiments section writing. Produce or revise an editable section from code, configs, logs, notes, tables, PDFs or an author draft. Extract evidence, audit numeric claims and carry conflicts and author questions into the result.
---

# Methods and Experiments Section Writer

## When to use

Use this Skill to write or revise a methods or experiments section from supplied records. Read
`/input/task.md` and `/input/case.json` first. Identify the scope, language, audience, requested revisions,
editable format and exact `output_contract` fields and types.

`$SKILL` is the folder holding this file (in the evaluator `/skills/weekly-skill`). The core runs on
Python 3.8+. Optional document tools may improve extraction and previews.

## Step 1. Save an initial result

```bash
python $SKILL/scripts/mx_run.py --input /input --work /app/work --out /app/output
```

This prepares and audits the draft, writes the result and checks its structure. Run it early to preserve a
usable result or an honest partial. For revision tasks, `STATUS: PARTIAL` with the editable source and a
`next:` instruction means preparation succeeded. For Markdown revision, open `work/draft.md` and
`work/revision_plan.md`. Confirm the source applies to the passage, then save the first verified edits
and their sources in `work/draft.md` and `work/changes.md`. Run Step 3 before reviewing the full
evidence pack. When the summary asks you to read the delivered manuscript, check that file against
the task first. Finish if it meets the request. For a needed change, read the relevant evidence,
edit the working copy, and run Step 3.

## Step 2. Write or revise the requested manuscript

- **New section.** Edit `/app/work/draft.md`. Describe the relevant procedure, settings, parameters, data and
  splits, controls, reproducibility and limitations. Use the task's scope and headings. Keep evidence
  indexes, detailed author questions and revision records with the delivery.
- **Existing manuscript.** Work on the author's text. Keep supported wording, order, labels and references.
  When asked to preserve wording or structure, first patch the affected sentences within their original
  paragraphs. Add the needed evidence once in prose or in a requested table. Keep earlier unsupported values
  and detailed author questions in the edit record. In the manuscript, say which detail is unknown at the
  affected passage. Attach a confirmation marker to that specific claim. For a named Markdown
  revision, `draft.md` starts with the original. The revision plan lists candidate evidence and inputs that require
  recalculation. Check the metric and comparison conditions before computing a difference. Use `unused_facts.md` to fill requested
  gaps in the affected passages. Keep supporting tables and detailed questions in the accompanying records
  when the task asks to preserve the manuscript's structure. For a supplied LaTeX revision, edit
  `revised.tex`, preserving `\num{...}`, `\SI{...}{...}` and labels. Include each explicitly requested table
  and row. Put `% [F012]` or `% [relative/material/path:12]` at the end of the
  physical line after all of its visible text. Keep uncertainty in the affected visible text, table or caption.
  When saving the revision, also save `/app/work/changes.md` with each applied edit, its source and any
  unresolved request. Check the saved manuscript and revision diff before delivery. A value quoted from the
  author's draft documents the earlier claim.
  Verify it against an independent material before using it as an experimental result.
- **Match the conditions.** Give each result its evidenced run or treatment, split, metric, unit and aggregation.
  Pair each metric with the split its source identifies. If a table omits a split or budget, describe its reported values and
  flag that comparison limit. If the materials give one row per method, report the row and separately
  identify any unknown repetition count and aggregation. Use the same evidence standard in the change
  record. An incomplete or failed run
  supports only the recorded result and its failure context. For Boolean settings, verify the flag's meaning
  and polarity in code or documented configuration before attaching a human-readable treatment label. When
  those are unknown, report the literal key/value and mark the named condition for confirmation.
  A launch command shows what was requested. Check code and run output for which options took effect.
  Report the observed interval between timestamped entries only for those events. Describe the evaluation
  scope documented by the materials and identify unknown settings without assuming which tests were run.
- **Keep each claim traceable.** Attach a separate fact tag to each value, for example
  `training 800 [F012] and test 200 [F013]`. Check the original material for claims
  the extracted facts miss and provide a file and line. For incompatible sources, show the competing values
  with their contexts and `[CONFLICTING SOURCES - TO CONFIRM](C01)`. Use `[TO CONFIRM][Q03]` or
  `【待作者确认】[Q03]` for material gaps, including unknown units. For a requested derived quantity, show the
  operation and units next to the two cited inputs, as in `0.91 [F011] - 0.89 [F012] = 2 percentage points`.

## Step 3. Check the delivery

```bash
python $SKILL/scripts/mx_check.py --input /input --work /app/work --out /app/output
```

Run the check after a coherent set of edits. It audits, finalizes and validates in one call. After a failure,
fix the reported lines together and check again. Cite the correct evidence, show a conflict in place or mark an
unsupported item for confirmation. The check fills and validates recognized contract fields. For a field
reported as unresolved, put its evidence-backed value under the exact field name in
`/app/work/contract_values.json`. If a repair cannot be verified, preserve the last
usable result and describe the remaining limit.

## Step 4. Inspect the artifact and finish

After `PASS`, fix any flagged evidence assertion in the manuscript. For a scope warning on a preservation
task, remove repeated material or move an editorial note to the change record before the last check.
Inspect the main artifact against the task once, including the prose, requested format and any
rendered preview. For TeX, compare `tex_revision.diff` with the requested edits and check compilation when
available. For requested editable Office output, include a real PDF or PNG preview when the tools support it.
Record any unavailable preview or compilation. The check already validates `result.json`. Repeat it only
after another substantive edit. `completed_with_open_questions` means the recorded uncertainties remain
for the author. Finish once the requested files are saved, with their paths and any material author decisions.
Prioritize delivery within 64 requests, 900 seconds and 16,384 tokens per response.

## Failure modes

With a persistent launch failure, use file tools to save an editable draft and partial `result.json` with known
sources and the reason for partial status. For unreadable material, identify the missing evidence and its
effect. Try the available OCR tool for a scanned source.

See `$SKILL/README.md` for usage, `$SKILL/docs/METHOD.md` for the method, `$SKILL/examples/minimal/` for
a labelled example and `$SKILL/rules/writing_rules.md` for detailed writing and source-handling rules.
