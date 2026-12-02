# methods-experiments-writer

An Agent Skill that writes a traceable Methods and Experiments section from experiment materials. Built for the
Bohrium Playground challenge 写作09｜方法与实验章节写作 (product-arena-05).

中文简介：把散落的代码、配置、日志、环境文件、数据说明和结果表整理成方法与实验章节。脚本抽取每个参数、设置、数据划分和结果的
来源（文件:行号），发现材料间冲突和六类要素的缺口；Agent 按事实编号写作；审计脚本拒绝任何材料中找不到的数字。

## Contents

| Path | Purpose |
| --- | --- |
| `SKILL.md` | entry point for the agent: steps, rules, error handling |
| `scripts/mx_run.py` | one command: prepare, audit, finalize and validate, with a short summary and a scoped Markdown revision plan |
| `scripts/mx_check.py` | repair loop: audit + finalize, prints PASS or the few lines to fix |
| `scripts/mx_prepare.py` | step 1: inventory, fact extraction, conflicts, coverage, questions, tables, evidence pack |
| `scripts/mx_extract.py`, `scripts/mx_parsers.py` | file classification, synonyms, per-format parsers |
| `scripts/mx_render.py` | audit-clean first draft and author-draft revision table, built from facts only |
| `scripts/mx_audit.py` | numeric checks against cited facts and materials |
| `scripts/mx_finalize.py` | `result.json`, manuscript, tables, hashes, optional DOCX/PDF previews |
| `scripts/mx_validate.py` | self-check of the output folder |
| `scripts/mx_common.py` | shared helpers (number parsing, I/O, labels) |
| `rules/writing_rules.md` | writing rules, six-element checklist, change log format |
| `templates/section_outline.zh.md`, `.en.md` | section outlines |
| `docs/METHOD.md` | method, design reasons, known limits |
| `examples/minimal/` | fictional input case and labelled example output |

## Requirements

- Python 3.8 or newer, standard library only. Tested with Python 3.11.2 on Windows and the same scripts run on
  Linux paths.
- Optional, used when present: `pdftotext` or `pypdf` / `PyMuPDF` for PDFs; `pandoc`, LibreOffice and a LaTeX
  engine for DOCX/PDF previews.
- No network access, no credentials, no personal files.

## Install

Copy the folder. In the evaluator it is installed at `/skills/weekly-skill`. No build step.

## Run and revise

```bash
SKILL=/skills/weekly-skill
python $SKILL/scripts/mx_run.py --input /input --work /app/work --out /app/output
# Edit /app/work/draft.md, or /app/work/revised.tex for a supplied LaTeX source.
python $SKILL/scripts/mx_check.py --input /input --work /app/work --out /app/output
```

Paths default to `/input`, `/app/work`, `/app/output`; override with the flags or the environment variables
`MX_INPUT`, `MX_WORK`, `MX_OUT`. Extra material folders: `--materials DIR` (repeatable). Force a language:
`--lang zh|en`.

### Try the example locally

```bash
python scripts/mx_run.py --input examples/minimal/input --work /tmp/mx/work --out /tmp/mx/output
```

`mx_run.py` prints `STATUS: OK` and writes the example deliverables (see `example_output/`, labelled EXAMPLE).

The example materials contain a learning-rate conflict, gaps in dataset metadata and repetitions, and an
author TODO. The supplied example includes the numerical audit and shows which values still lack a cited
fact. Compare the revision with the case requirements before treating it as ready.

## Inputs

- `/input/case.json`: any JSON. The scripts look for `case_id` (or `id`), `output_contract` (JSON schema, list of
  names, or dict), task text (`task`, `instruction`, `prompt`) and `language`; any string value that is an
  existing path is added to the materials.
- `/input/task.md` (or `task.md` in the working directory): task text.
- All other files under `/input` and under referenced paths are materials.

## Outputs

`/app/output/result.json` fields:

| Field | Meaning |
| --- | --- |
| `case_id` | from case.json |
| `status` | `completed`, `completed_with_open_questions`, `partial` or `failed`, with `status_reason` |
| `main_result` | manuscript file name, language and full text |
| `sources.number_trace` | each number in the draft: line, value, status, fact ID, `file:line` |
| `sources.facts_cited` | cited facts with value and location |
| `uncertainty` | level, conflicts with locations, missing items, unreadable and binary files |
| `change_log` | edits to author text (`changes.md`) or a note that the section is new |
| `author_confirmation` | questions `Q##` with type, reference and priority |
| `gaps` | missing items, conflicts, input errors |
| `artifacts` | output files with SHA-256 and size |
| `audit` | audit status and counts |
| contract fields | every `output_contract` field; `field_mapping` says where each was filled from |

## Self-check

- `mx_validate.py` exit 0 means the result has the case fields, satisfies explicit contract types, enums and
  nested required fields, and has matching artifact hashes. For a task-specific field that could not be inferred
  from its name, put the source-backed value under that field in `work/contract_values.json` and rerun the check.
- For a supplied LaTeX manuscript, revise the prepared copy at `work/revised.tex`. For a new LaTeX
  section, edit `work/draft.md` and let the finalizer convert it. The finalizer flags direct edits to the
  published TeX before replacing it.
- For a Markdown revision that names one readable source file, `work/draft.md` starts with the
  author's text. Start with the priority edits, then check `work/unused_facts.md` for evidence needed at the
  affected passages. Record actual edits and their sources in `work/changes.md`. A checked revision also
  writes `markdown_revision.diff`.
- A successful `mx_check.py` run already validates the result. Then confirm task-specific edits, source
  conditions and the readability of the main artifact. Rerun the script after further substantive edits.
- `mx_audit.py` exit 0: no unsupported or mismatched numbers, no silently resolved conflicts.
- Tests (not part of the runtime): `python -m unittest discover -s tests -v` from the project root.

## What v1.3 adds

- `mx_run.py` (one command, one summary) and `mx_check.py` (PASS or the lines to fix), `summary.txt`.
- `verification` (8 executed checks with pass/fail) and `coverage.elements` (per element, with the
  standard that requires each item) in `result.json`; `answer.md` (rubric map) and `marker_legend.md`
  (every `[F###]`, `[Q##]`, `(C##)` with its file and line) in the output folder.
- `unused_facts.md`: facts the first draft does not cite, grouped by checklist element.
- Number normalisation (LaTeX `	imes10^{-4}`, Unicode `×10⁻⁴`, Fortran `D-08`, `\%`), a derived-value
  status in the audit, a qualitative lint (unknown entities, uncited comparative claims).
- 37-item checklist tagged with the reporting standard that requires it (NeurIPS, Pineau, ACL, Nature,
  ARRIVE, MIQE, REFORMS, ACS); domain-aware wording so a wet-lab protocol is not asked for a random seed.
- A LaTeX deliverable (`methods_revised.tex` + the `revised_tex` contract field) when the case asks for it.
- A clean citation copy (`[n]` + Sources table) beside the tagged master for readability.

## Limits

See `docs/METHOD.md`, "Known limits". In short: pattern-based extraction misses values written only in prose,
scanned PDFs need OCR, and the audit checks numbers, not qualitative claims.

## Maintenance

Version 1.4.15 (`scripts/mx_common.py` `VERSION`). To support a new parameter name, add it to `SYNONYMS` and
`CATEGORY` in `scripts/mx_extract.py`. To add a checklist item, extend `CHECKLIST` in `scripts/mx_prepare.py`.
License: MIT.
