"""Audit + finalize, then print PASS or a short list of lines to fix.

The repair loop of SKILL.md Step 3 needs one call and one readable outcome: what to change, not a
full audit report. Full reports stay in <work>/audit.json and <out>/result.json.

Usage:
    python mx_check.py [--work /app/work] [--out /app/output]
Exit 0 on PASS (audit has no errors and result.json is valid).
"""
from __future__ import annotations

import argparse
import io
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

# never leave __pycache__ inside the skill folder: binary .pyc files fail the platform preflight
sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import configure_cli_output, default_dirs, read_json, read_text  # noqa: E402


def change_log_line_reviews(work, input_dir):
    """Check explicit line numbers on inventoried plain-text material files."""
    changes = work / "changes.md"
    if not changes.is_file():
        return []
    meta = read_json(work / "case_meta.json", {}) or {}
    case_file = meta.get("case_file")
    if not input_dir and not case_file:
        return []
    root = Path(input_dir or Path(case_file).parent).resolve()
    paths = {entry["file"] for entry in meta.get("materials", [])
             if entry.get("reader") == "text" and entry.get("kind") != "control"}
    if not paths:
        return []
    path_pattern = "|".join(re.escape(path) for path in sorted(paths, key=lambda path: (-len(path), path)))
    span = r"[0-9]{1,10}(?:[ \t]*[-–—][ \t]*[0-9]{1,10})?"
    location = re.compile(rf"(?<![\w./\\:%@~-])(?P<path>{path_pattern}):(?P<lines>{span}"
                          rf"(?:[ \t]*[,，、][ \t]*{span})*)(?!\d)")
    counts = {}
    reviews = []
    for number, line in enumerate(read_text(changes).splitlines(), 1):
        for match in location.finditer(line):
            filename = match["path"]
            if filename not in counts:
                counts[filename] = None
                source = (root / filename).resolve()
                if root in source.parents:
                    try:
                        with source.open("rb") as stream:
                            raw = stream.read(8_000_001)
                        if len(raw) <= 8_000_000 and b"\x00" not in raw[:4096]:
                            counts[filename] = len(raw.splitlines())
                    except OSError:
                        pass
            count = counts[filename]
            line_numbers = [int(value) for value in re.findall(r"[0-9]+", match["lines"])]
            if count is not None and any(n < 1 or n > count for n in line_numbers):
                reviews.append((number, match[0], count))
    return reviews


def show_range_reviews(audit, work):
    ranges = [finding for finding in audit.get("findings", []) if finding["type"] == "unsupported_citation_range"]
    for finding in ranges[:3]:
        print(f"  Review line {finding['line']}: {finding['type']}: {finding['message']}")
    if len(ranges) > 3:
        print(f"  ... and {len(ranges) - 3} more fact-ID range(s) in {work / 'audit.json'}.")


def show_evidence_reviews(audit, work, input_dir):
    show_range_reviews(audit, work)
    relevant_types = {"comparison_split_unverified", "replication_unverified", "evaluation_scope_unverified"}
    review = dict.fromkeys(
        (f["line"], f["type"], f["message"]) for f in audit.get("findings", []) if f["type"] in relevant_types
    )
    for number, kind, message in list(review)[:3]:
        print(f"  Review line {number}: {kind}: {message}")
    changes = work / "changes.md"
    if not changes.is_file():
        return
    from mx_audit import REPLICATION_REVIEW, change_log_replication_lines

    facts = read_json(work / "facts.json", []) or []
    meta = read_json(work / "case_meta.json", {}) or {}
    lines = list(change_log_replication_lines(read_text(changes), facts, meta))
    for number in lines[:3]:
        print(f"  Review changes.md line {number}: replication_unverified: {REPLICATION_REVIEW}")
    if len(lines) > 3:
        print(f"  ... and {len(lines) - 3} more run-count claims to verify in changes.md.")
    locations = list(dict.fromkeys(change_log_line_reviews(work, input_dir)))
    for number, location, count in locations[:3]:
        print(f"  Review changes.md line {number}: {location} refers outside the material's {count} physical lines. "
              "Check the source and correct the line reference.")
    if len(locations) > 3:
        print(f"  ... and {len(locations) - 3} more out-of-range references in changes.md.")


def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--out", default=d["out"])
    ap.add_argument("--input", default=None)
    args = ap.parse_args(argv)
    work, out = Path(args.work), Path(args.out)

    import mx_audit
    import mx_finalize
    import mx_validate

    with redirect_stdout(io.StringIO()):
        a_rc = mx_audit.main(["--work", str(work)] + (["--input", args.input] if args.input else []))

    audit = read_json(work / "audit.json", {}) or {}
    errors = [f for f in audit.get("findings", []) if f.get("severity") == "error"]
    if a_rc == 0 and not errors:
        with redirect_stdout(io.StringIO()):
            final_rc = mx_finalize.main(["--work", str(work), "--out", str(out)])
        if final_rc:
            print("FAIL: could not finalize the edited draft. See the error above.")
            show_evidence_reviews(audit, work, args.input)
            return final_rc
        problems = mx_validate.validate(work, out)
        if problems:
            print("FAIL: result.json does not meet the output contract:")
            for problem in problems[:5]:
                print(f"  {problem}")
            show_evidence_reviews(audit, work, args.input)
            return 1
        print(f"PASS: audit 0 errors, {audit.get('warnings', 0)} warning(s); result.json valid")
        show_evidence_reviews(audit, work, args.input)
        result = read_json(out / "result.json", {}) or {}
        for finding in result.get("markdown_revision", {}).get("review", []):
            print(f"  Review line {finding['line']}: {finding['type']}: {finding['message']}")
        return 0
    if not errors:
        print(f"FAIL: could not audit the edited draft. See {work / 'audit.json'}.")
        show_evidence_reviews(audit, work, args.input)
        return 1
    print(f"AUDIT: {len(errors)} error(s); fix these lines, then run mx_check.py again:")
    for f in errors[:5]:
        hint = ""
        if f.get("suggest"):
            hint = f" (suggest {', '.join(f['suggest'][:3])})"
        print(f"  line {f.get('line', '-')}: {f['type']}: {f.get('message', '')[:120]}{hint}")
    if len(errors) > 5:
        print(f"  ... and {len(errors) - 5} more in {work}/audit.json")
    show_evidence_reviews(audit, work, args.input)
    meta = read_json(work / "case_meta.json", {}) or {}
    changes = work / "changes.md"
    if meta.get("markdown_revision") and (not changes.is_file() or not read_text(changes).strip()):
        print("  Also write work/changes.md with each applied revision and its source before checking again.")
    return 1


if __name__ == "__main__":
    configure_cli_output()
    sys.exit(main())
