> EXAMPLE OUTPUT from the fictional input in ../input.

# Deliverable map (for review)

Skill `methods-experiments-writer` v1.4.11; case `example-001`; status **completed_with_open_questions**.

This file maps each review component to where the deliverable satisfies it. It is generated from the same data as `result.json`.

| Component | Where | Count / state |
| --- | --- | --- |
| Task completion | `methods_experiments_section.md` | 3073 characters, completed_with_open_questions |
| Six elements | `coverage.elements` in result.json; `parameter_and_checklist_tables.md` | 18/37 checklist items present |
| Correctness of numbers | `sources.number_trace` in result.json | 43/43 traced to a file:line |
| Conflicts and gaps | `author_confirmation`, `uncertainty` in result.json | 14 question(s), 1 conflict(s) |
| Reproducibility | Section 6 of the manuscript; tables file | checklist + command + versions |
| Self-check | `verification` in result.json | 7/8 checks pass |

## Verification checks

- **pass** `case_id_preserved` — example-001
- **pass** `every_number_traced` — 43/43 checked values have linked evidence, 0 marked for confirmation
- **pass** `conflicts_shown_not_resolved` — 1 conflict(s), each with an author question
- **fail** `gaps_have_questions` — 18 missing item(s), 14 question(s)
- **pass** `artifacts_present_and_readable` — 6 artifact(s) with sha256
- **pass** `status_honest` — status=completed_with_open_questions; 18 missing item(s), 1 conflict(s)
- **pass** `six_element_coverage` — 18/37 checklist items present
- **pass** `contract_fields_present` — case_id, section_markdown, parameter_table, source_map, author_questions, status, uncertainty

## Files

- `methods_experiments_section.md` (manuscript, sha256 30efb9441b61)
- `parameter_and_checklist_tables.md` (tables, sha256 d9025b55fd13)
- `facts.json` (fact_store, sha256 f90a9ac756eb)
- `analysis.json` (analysis, sha256 4f9a0f550a51)
- `audit.json` (audit, sha256 099e39b3fcb4)
- `methods_experiments_section.html` (rendered_preview, sha256 feeb692a923f)
- `methods_experiments_section.clean.md` (clean_copy, sha256 fb7767fd161c)
