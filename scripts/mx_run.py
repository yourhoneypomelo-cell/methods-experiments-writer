"""One command for the whole pipeline: prepare -> audit -> finalize -> validate.

Prints a short summary (status, contract fields filled, audit counts, facts/conflicts/gaps, draft
sections, the next action) and writes the same block to <work>/summary.txt. A weak model needs one
tool call and one readable outcome instead of four chained commands.

Usage:
    python mx_run.py [--input /input] [--work /app/work] [--out /app/output]
Exit 0 when result.json is valid and the audit has no errors.
"""
from __future__ import annotations

import argparse
import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

# never leave __pycache__ inside the skill folder: binary .pyc files fail the platform preflight
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import configure_cli_output, default_dirs, parse_number, read_json, read_text, write_text  # noqa: E402


def revision_issue_line(issue, facts_by_id, conflicted_fields):
    claim = " ".join(issue.get("draft_text", "").split())[:120]
    location = f"{issue['draft']}: {claim}"
    sources = [" ".join(source.split())[:160] for source in issue.get("material", [])]
    if issue["type"] == "draft_derived_claim":
        unique_operands = {}
        for source in sources:
            fact = facts_by_id.get(source.partition("=")[0])
            if not fact:
                continue
            metric = fact["name"].split(":", 1)[-1]
            name = f"{fact['scope']} {metric}" if fact.get("scope") else metric
            key = (fact["file"], fact["line"], metric, fact["value"])
            unique_operands.setdefault(key, f"{name} {source}")
        inputs = " | ".join(list(unique_operands.values())[:3]) or "no sourced operands shown"
        return (f"  [Recalculate] {location} — comparison inputs only: {inputs}. "
                "Use two comparable cited metric values; mark for confirmation if missing.")

    if not sources:
        return f"  [Confirm] {location} — no independent evidence; mark this claim for author confirmation."

    field = issue.get("name")
    first_fact = facts_by_id.get(sources[0].partition("=")[0], {})
    if (issue["type"] == "draft_mismatch" and first_fact and field == first_fact["name"]
            and parse_number(str(first_fact["value"])) is not None
            and field not in conflicted_fields and len(sources) == 1):
        return f"  [Same field] {location} — candidate value (confirm same run): {sources[0]}."
    return f"  [Review scope] {location} — related evidence: {' | '.join(sources[:2])}. Check applicability."


def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=d["input"])
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--out", default=d["out"])
    ap.add_argument("--lang", default=None)
    ap.add_argument("--materials", action="append", default=[])
    args = ap.parse_args(argv)
    inp, work, out = Path(args.input), Path(args.work), Path(args.out)

    import mx_prepare
    import mx_audit
    import mx_finalize
    import mx_validate

    prepare_argv = ["--input", str(inp), "--work", str(work), "--out", str(out)]
    if args.lang:
        prepare_argv += ["--lang", args.lang]
    for m in args.materials:
        prepare_argv += ["--materials", m]
    with redirect_stdout(io.StringIO()) as prepare_output:
        p_rc = mx_prepare.main(prepare_argv)
    if p_rc:
        print("STATUS: FAILED\nPreparation could not finish.")
        print(prepare_output.getvalue().strip())
        return p_rc
    meta = read_json(work / "case_meta.json", {}) or {}
    draft_path = work / "draft.md"
    draft = read_text(draft_path) if draft_path.is_file() else ""
    markdown_pending = ""
    if meta.get("markdown_revision"):
        changes_path = work / "changes.md"
        changes = read_text(changes_path) if changes_path.is_file() else ""
        _, markdown_pending = mx_finalize.markdown_edits(work, meta["markdown_revision"], draft, changes)
    if markdown_pending:
        a_rc, f_rc = 1, 0
    else:
        with redirect_stdout(io.StringIO()):
            a_rc = mx_audit.main(["--work", str(work), "--input", str(inp)])
            f_rc = mx_finalize.main(["--work", str(work), "--out", str(out)])
    problems = mx_validate.validate(work, out) if f_rc == 0 else ["Finalization failed. See the error above."]

    facts = read_json(work / "facts.json", []) or []
    analysis = read_json(work / "analysis.json", {}) or {}
    audit = {} if markdown_pending else read_json(work / "audit.json", {}) or {}
    result = read_json(out / "result.json", {}) or {}
    fields = meta.get("contract_fields", []) or []
    filled = sum(1 for f in fields if f in result and result.get(f) not in (None, "", [], {}))
    sections = [ln.lstrip("# ").strip() for ln in draft.splitlines() if ln.startswith("### ")]
    gaps = sum(1 for c in analysis.get("coverage", []) if c.get("status") == "missing")
    errors = audit.get("errors")
    ok = a_rc == 0 and not problems
    status = result.get("status", "partial")
    task_text = (meta.get("task_text") or "").strip()[:500]
    lines = [
        f"STATUS: {'OK' if ok else ('FAILED' if problems else 'PARTIAL')}",
        f"result_status: {status}",
        f"task: {task_text}" if task_text else "task: (no task text found)",
        f"contract: {filled}/{len(fields)} fields" + ("" if filled == len(fields) else " (missing: " +
                                                       ", ".join(f for f in fields if f not in result) + ")"),
        f"audit: {errors if errors is not None else 'not run'} error(s), {audit.get('warnings', 0)} warning(s)",
        f"facts: {len(facts)} | conflicts: {len(analysis.get('conflicts', []))} | gaps: {gaps} | "
        f"questions: {len(analysis.get('questions', []))}",
        f"draft: {len(draft.splitlines())} lines, {meta.get('language', 'en')}; sections: " +
        (", ".join(sections[:8]) if sections else "none"),
        f"output: {out}/result.json, {result.get('main_result', {}).get('manuscript_file', 'no manuscript')}"
        if (out / "result.json").exists() else
        f"output: nothing written to {out}",
    ]
    if problems:
        lines.extend(f"contract issue: {problem}" for problem in problems[:5])
    if markdown_pending:
        lines.append("first: open work/draft.md. Use work/revision_plan.md to inspect the matching source lines, "
                     "then save the first verified edits to work/draft.md and work/changes.md.")
        plan = ["# Revision plan", "", "Patch the existing paragraphs first. For each applied edit record the old text, "
                "new text, and source file:line [F###]. Mark unsupported details for author confirmation.", "",
                "Check that the candidate evidence belongs to the same run, dataset, or comparison as the draft. "
                "Preserve quotations and historical comparisons that describe another source.", ""]
        issues = analysis.get("draft_issues", [])
        if issues:
            plan.append("Priority edits from the source comparison:")
            facts_by_id = {fact["id"]: fact for fact in facts}
            conflicted_fields = {conflict["name"] for conflict in analysis.get("conflicts", [])}
            plan.extend("- " + revision_issue_line(issue, facts_by_id, conflicted_fields).strip()
                        for issue in issues[:8])
        write_text(work / "revision_plan.md", "\n".join(plan) + "\n")
        lines.append("next: run mx_check.py with the same --input, --work and --out. "
                     "Use work/unused_facts.md or exact source lines for the gaps identified by that check.")
    elif not problems:
        if audit.get("draft_file") == "revised.tex":
            if errors:
                lines.extend(f"TeX issue: {item['message']}" for item in audit.get("findings", [])
                             if item.get("severity") == "error")
            lines.append("next: revise work/revised.tex with evidence comments, then run mx_check.py")
        elif errors:
            fixes = [f"line {f.get('line', '-')}: {f['type']}" for f in audit.get("findings", [])
                     if f.get("severity") == "error"][:3]
            lines.append("next: fix " + "; ".join(fixes) + " and run mx_check.py")
        elif not (out / "result.json").exists():
            lines.append("next: run mx_finalize.py --work <work> --out <out>")
        elif (not meta.get("markdown_revision") and status in {"completed", "completed_with_open_questions"}
              and audit.get("warnings") == 0 and all(item.get("status") == "pass"
                                                    for item in result.get("verification", []))
              and (result.get("main_result", {}).get("manuscript_file") or "")
              and (out / result["main_result"]["manuscript_file"]).is_file()):
            lines.append(f"next: read {out / result['main_result']['manuscript_file']} against task.md. "
                         "If it meets the request, finish. If an edit is needed, save it in work/draft.md "
                         "and run mx_check.py.")
        else:
            lines.append("next: edit work/draft.md for the requested manuscript, then run mx_check.py. "
                         "Preserve material unknowns and the recorded author questions. After PASS, inspect "
                         "the delivered manuscript against the task and finish when it meets the request.")
    summary = "\n".join(lines) + "\n"
    print(summary, end="")
    write_text(work / "summary.txt", summary)
    return 0 if ok else 1


if __name__ == "__main__":
    configure_cli_output()
    sys.exit(main())
