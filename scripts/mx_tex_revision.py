"""Audit a source-preserving LaTeX revision without executing TeX."""
from __future__ import annotations

import difflib
import hashlib
import re
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from mx_common import decimals_of, iter_numbers, normalize_numbers, number_matches, read_json

WORK_NAME = "revised.tex"
DIFF_NAME = "tex_revision.diff"
LIMIT = 500_000
TEX_FIELD = re.compile(r"(?:^|[_. -])(?:latex|tex)(?:$|[_. -])", re.I)
REVISION_TASK = re.compile(r"\brevis\w+|\bedit\w*|\bcorrect\w*|\bupdate\w*|修订|改稿|修改|订正", re.I)
TASK_TEX_PATH = re.compile(r"[^\s'`<>\u2018\u2019\u201c\u201d():]+\.tex\b", re.I)
REFERENCE = re.compile(r"\\(?:label|ref|eqref|pageref|autoref|cref|Cref|cite|citep|citet)\*?"
                       r"(?:\[[^\[\]]*\]){0,2}\s*\{[^{}]*\}")
ENVIRONMENT = re.compile(r"\\(begin|end)\{([A-Za-z0-9*]+)\}")
LABEL = re.compile(r"\\label\s*\{([^{}]+)\}")
PROSE_BOUNDARY = re.compile(r"^\s*\\(?:begin|end|section|subsection|subsubsection|paragraph|caption|item)\b")
COMMAND = re.compile(r"\\([A-Za-z]+|.)")
ALIGNMENT_TOKEN = re.compile(ENVIRONMENT.pattern + "|" + COMMAND.pattern + r"|[{}&]")
SIMPLE_TABULAR_FORMAT = re.compile(r"\s*(?:\[[tbc]\]\s*)?\{([lcr| \t]+)\}")
ROW_TERMINATORS = {"\\", "tabularnewline", "cr", "crcr"}
TABLE_RULES = {"hline", "toprule", "midrule", "bottomrule", "cmidrule", "cline"}
SI = re.compile(r"\\(?:SI|qty)\s*\{([^{}]+)\}\s*\{([^{}]+)\}")
NUM = re.compile(r"\\num\s*\{([^{}]+)\}")
TAG = re.compile(r"\bF\d{3,}\b")
LOCATION = re.compile(r"\[([^][:\r\n]+):([1-9]\d*)\]")
FORMATTING = frozenset(r"""
    section subsection subsubsection paragraph subparagraph documentclass usepackage
    textbf textit emph texttt textnormal textrm textsf textsc underline
    hline toprule midrule bottomrule cmidrule cline tabularnewline cr crcr centering caption
    multicolumn multirow item noindent par small normalsize footnotesize
    LaTeX TeX ldots textbackslash textasciitilde textasciicircum
""".split())
DIMENSIONS = {"hour": "h", "second": "s", "minute": "min", "percent": "%",
              "millisecond": "ms", "meter": "m", "metre": "m", "kilogram": "kg"}
PLAIN_ENVIRONMENTS = {"document", "table", "table*", "tabular", "tabular*", "tabularx", "longtable",
                      "figure", "figure*", "center", "itemize", "enumerate", "description", "quote"}
SOURCE_KINDS = {"config", "log", "code", "environment", "table", "notes", "pdf"}
EXTERNAL_OR_DYNAMIC = {"input", "include", "includegraphics", "bibliography", "openout", "read", "write",
                       "directlua", "catcode", "def", "edef", "gdef", "csname", "newcommand", "renewcommand"}
UNIT_SPELLINGS = {"h": r"h(?:ours?)?", "s": r"s(?:ec(?:onds?)?)?", "min": r"min(?:utes?)?",
                  "ms": r"ms|milliseconds?", "%": r"%|percent", "m": r"m|met[er]{2}s?", "kg": r"kg|kilograms?"}


def is_tex_field(name: str) -> bool:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    return bool(TEX_FIELD.search(name))


def revision_target(meta, input_dir=None):
    if not any(is_tex_field(field) for field in meta.get("contract_fields", [])):
        return None, ""
    case_file = meta.get("case_file")
    if input_dir is None and not case_file:
        return None, ""
    root = Path(input_dir or Path(case_file).parent).resolve()
    candidates = set()
    for material in meta.get("materials", []):
        name = material.get("file", "")
        path = (root / name).resolve()
        if path.suffix.lower() == ".tex" and root in path.parents:
            candidates.add(path)
    task = f"{meta.get('task_text', '')}\n{meta.get('case_instruction') or ''}".replace("\\", "/")
    requested = {m.group(0).lstrip("./").lower() for m in TASK_TEX_PATH.finditer(task)}
    exact = [path for path in candidates if any(path.as_posix().lower().endswith("/" + req) for req in requested)]
    if len(exact) == 1:
        return exact[0], ""
    if REVISION_TASK.search(task):
        if len(candidates) == 1 and not requested:
            return next(iter(candidates)), ""
        if requested or candidates:
            return None, "the task does not select one readable TeX source from the input materials"
    return None, ""


def source_bytes(path):
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT or b"\x00" in data:
        raise ValueError(f"{path.name} is too large or not a text file")
    return data


def prepare_revision(work, meta):
    """Start from the supplied source and preserve any existing work copy."""
    original, _ = revision_target(meta)
    revised = work / WORK_NAME
    if original and not revised.exists():
        revised.write_bytes(source_bytes(original))
    return original


def split_comment(line):
    """Find the first percent sign that is not escaped by an odd number of backslashes."""
    for match in re.finditer(r"(\\*)%", line):
        if len(match[1]) % 2 == 0:
            return line[:match.end() - 1], line[match.end():]
    return line, ""


def project_line(line):
    """Project a limited LaTeX subset into visible text without interpreting macros."""
    from mx_audit import mask_spans

    line = REFERENCE.sub(" ", line)
    commands = [m[2] for m in ENVIRONMENT.finditer(line) if m[2] not in PLAIN_ENVIRONMENTS]
    line = ENVIRONMENT.sub(" ", line)
    units = []
    def quantity(match):
        raw_unit = match[2].strip().lstrip("\\")
        unit = DIMENSIONS.get(raw_unit, raw_unit)
        units.append((match[1], unit, raw_unit in DIMENSIONS))
        return match[1] + ("%" if unit == "%" else " " + unit)
    line = SI.sub(quantity, line)
    line = NUM.sub(r"\1", line)
    commands.extend(m[1] for m in COMMAND.finditer(line) if len(m[1]) > 1 and m[1] not in FORMATTING)
    line = COMMAND.sub(lambda m: m[1] if len(m[1]) == 1 and m[1] != "\\" else " ", line)
    line = re.sub(r"[{}~]", " ", line)
    return mask_spans(normalize_numbers(line)), units, commands


def tokens(text):
    for match, value, percent in iter_numbers(normalize_numbers(text)):
        yield match[0].strip(), value, percent, decimals_of(match["num"])


def same_value(value, percent, decimal_places, evidence_text):
    return any(number_matches(value, percent, decimal_places, other, other_percent)
               for _, other, other_percent, _ in tokens(evidence_text))


def find_line_source(root, filename, line):
    path = (root / filename).resolve()
    if root not in path.parents or path.suffix.lower() == ".tex":
        return None
    try:
        content = source_bytes(path).decode("utf-8-sig").splitlines()
    except (OSError, ValueError):
        return None
    if line > len(content):
        return None
    return content[line - 1]


def unit_follows_value(value, percent, precision, unit, evidence):
    for matched, other, other_percent in iter_numbers(normalize_numbers(evidence)):
        if not number_matches(value, percent, precision, other, other_percent):
            continue
        if unit == "%" and other_percent:
            return True
        suffix = normalize_numbers(evidence)[matched.end():]
        if re.match(r"\s*(?:" + UNIT_SPELLINGS[unit] + r")(?![A-Za-z])", suffix, re.I):
            return True
    return False


def syntax_findings(lines, add):
    stack = []
    braces = 0
    for number, raw in enumerate(lines, 1):
        code, _ = split_comment(raw)
        for marker in re.finditer(r"\\(?:[A-Za-z]+|.)|[{}]", code):
            if marker[0] == "{":
                braces += 1
            elif marker[0] == "}":
                braces -= 1
                if braces < 0:
                    add("tex_structure", "unmatched closing brace", number)
                    return
        for match in ENVIRONMENT.finditer(code):
            if match[1] == "begin":
                stack.append((match[2], number))
            elif not stack or stack[-1][0] != match[2]:
                add("tex_structure", f"unmatched end of {match[2]} environment", number)
                return
            else:
                stack.pop()
    if braces:
        add("tex_structure", f"{braces} unmatched opening brace(s)")
    for environment, number in stack:
        add("tex_structure", f"{environment} environment is not closed", number)


@dataclass
class AlignmentScope:
    environment: str
    group_depth: int
    columns: int
    separators: int = 0


def alignment_findings(lines, add):
    """Check top-level row boundaries in tabular environments with simple column formats."""
    scopes = []
    group_depth = 0
    for number, raw in enumerate(lines, 1):
        code, _ = split_comment(raw)
        for token in ALIGNMENT_TOKEN.finditer(code):
            action, environment, command = token.groups()
            if action == "begin":
                fmt = SIMPLE_TABULAR_FORMAT.match(code, token.end()) if environment == "tabular" else None
                columns = sum(column in "lcr" for column in fmt[1]) if fmt else 0
                scopes.append(AlignmentScope(environment, group_depth, columns))
                continue
            if action == "end":
                if not scopes or scopes[-1].environment != environment:
                    return  # The syntax check reports the unmatched environment.
                scopes.pop()
                continue
            if token[0] == "{":
                group_depth += 1
            elif token[0] == "}":
                group_depth -= 1
            if not scopes or not scopes[-1].columns or scopes[-1].group_depth != group_depth:
                continue
            scope = scopes[-1]
            if command in ROW_TERMINATORS:
                scope.separators = 0
            elif token[0] == "&":
                scope.separators += 1
                if scope.separators == scope.columns:
                    add("tex_table_alignment", "too many column separators in a tabular row; "
                        r"check for a missing \\ before a source comment", number)
            elif command in TABLE_RULES and 0 < scope.separators < scope.columns:
                add("tex_table_alignment", r"end the tabular row with \\ before the horizontal rule", number)


def shared_split_findings(prose, evidence_lines):
    from mx_audit import SHARED_SPLIT_RE, asserted_phrases, shared_split_finding

    text = "\n".join(prose)
    breaks = [match.start() for match in re.finditer("\n", text)]
    findings = []
    for match in asserted_phrases(text, SHARED_SPLIT_RE):
        first = bisect_left(breaks, match.start())
        last = bisect_left(breaks, match.end() - 1)
        if evidence_lines.isdisjoint(range(first, last + 1)):
            findings.append(shared_split_finding(first + 1))
    return findings


def audit_revision(work, input_dir=None):
    """Return a TeX audit or None so the caller can use its Markdown path."""
    from mx_audit import (
        REPLICATION_REVIEW, SENT_SPLIT_RE, SHARED_SPLIT_RE, asserts_phrase, replication_assertions,
        run_count_facts, unsupported_replication,
    )

    meta = read_json(work / "case_meta.json", {}) or {}
    original, target_problem = revision_target(meta, input_dir)
    if original is None and not target_problem:
        return None
    revised = work / WORK_NAME
    findings, source_map, cited = [], [], set()
    metadata = {"draft_file": WORK_NAME, "original_file": original.name if original else None,
                "scope": "changed values and source structure"}

    def add(kind, message, line=None, severity="error"):
        findings.append({"type": kind, "severity": severity, "message": message, "line": line})

    def report():
        errors = sum(finding["severity"] == "error" for finding in findings)
        return {**metadata, "status": "fail" if errors else "pass", "errors": errors,
                "warnings": len(findings) - errors, "findings": findings, "source_map": source_map,
                "numbers_checked": len(source_map),
                "numbers_supported": sum(entry["status"] == "supported" for entry in source_map),
                "citations_used": sorted(cited), "confirm_markers": 0}

    if target_problem:
        add("tex_source_unresolved", target_problem)
        return report()
    try:
        original_bytes = source_bytes(original)
        revised_bytes = source_bytes(revised)
        prior = original_bytes.decode("utf-8-sig").splitlines()
        current = revised_bytes.decode("utf-8-sig").splitlines()
    except (OSError, ValueError) as exc:
        add("tex_source_unreadable", f"unable to read both TeX sources: {type(exc).__name__}")
        return report()
    metadata["draft_sha256"] = hashlib.sha256(revised_bytes).hexdigest()
    metadata["original_sha256"] = hashlib.sha256(original_bytes).hexdigest()
    diff = difflib.unified_diff(prior, current, fromfile=original.name, tofile=WORK_NAME, lineterm="")
    (work / DIFF_NAME).write_text("\n".join(diff) + "\n", encoding="utf-8")
    old_code = [split_comment(line)[0].strip() for line in prior]
    new_code = [split_comment(line)[0].strip() for line in current]
    changed = set()
    for operation, _, _, start, stop in difflib.SequenceMatcher(None, old_code, new_code).get_opcodes():
        if operation != "equal":
            changed.update(range(start, stop))
    metadata["changed_source_lines"] = len(changed)
    if old_code == new_code:
        add("tex_revision_pending", f"edit work/{WORK_NAME} to address the requested revision, then check it")
    if not any(new_code):
        add("tex_structure", "the work copy has no manuscript content")
    syntax_findings(current, add)
    alignment_findings(current, add)
    removed_labels = Counter(LABEL.findall("\n".join(old_code))) - Counter(LABEL.findall("\n".join(new_code)))
    if removed_labels:
        add("tex_labels_removed", "original labels were removed: " + ", ".join(sorted(removed_labels)))

    root = Path(input_dir or Path(meta["case_file"]).parent).resolve()
    files = {m["file"] for m in meta.get("materials", []) if m.get("kind") in SOURCE_KINDS}
    facts = {f["id"]: f for f in read_json(work / "facts.json", []) or []
             if f.get("source_kind") in SOURCE_KINDS and f.get("file") in files}
    count_facts = run_count_facts(facts.values(), meta)
    prose, evidence_lines = [], set()
    for index, raw in enumerate(current):
        number = index + 1
        code, comment = split_comment(raw)
        projected, quantities, unparsed = project_line(code)
        visible = projected.strip()
        if PROSE_BOUNDARY.match(code) or (not visible and not raw.lstrip().startswith("%")):
            visible = ". " + visible
        prose.append(visible)
        dynamic = EXTERNAL_OR_DYNAMIC.intersection(unparsed)
        if dynamic:
            add("tex_scope_unverified", "cannot check external or dynamic TeX commands: " + ", ".join(sorted(dynamic)),
                number)
        if index in changed:
            unsupported = set(unparsed) - dynamic
            if unsupported or re.search(r"(?<!\\)\$", code):
                summary = ", ".join(sorted(unsupported)) if unsupported else "math delimiters"
                add("tex_scope_unverified", "changed line uses unchecked TeX syntax: " + summary, number)
            for value, unit, known in quantities:
                if not known:
                    add("tex_scope_unverified", f"cannot check the unit {unit!r} for {value}", number)
        candidates = []
        for fid in dict.fromkeys(TAG.findall(comment)):
            fact = facts.get(fid)
            if fact:
                evidence = find_line_source(root, fact["file"], fact["line"])
                candidates.append((fid, f"{fact['file']}:{fact['line']}", str(fact["value"]), evidence or ""))
                cited.add(fid)
            else:
                add("tex_unknown_source", f"{fid} does not identify evidence outside the author draft", number)
        for filename, location in LOCATION.findall(comment):
            if filename in files:
                evidence = find_line_source(root, filename, int(location))
                if evidence is not None:
                    candidates.append((None, f"{filename}:{location}", evidence, evidence))
                    continue
            add("tex_unknown_source", f"{filename}:{location} is not a readable evidence line", number)
        if any(asserts_phrase(candidate[3], SHARED_SPLIT_RE) for candidate in candidates):
            evidence_lines.add(index)
        explicit_counts = {count for candidate in candidates for count, _ in replication_assertions(candidate[3])}
        if any(unsupported_replication(sentence, count_facts, comment, direct_counts=explicit_counts)
               for sentence in SENT_SPLIT_RE.split(visible)):
            add("replication_unverified", REPLICATION_REVIEW, number, "warning")
        if index not in changed and not candidates:
            continue
        for raw_value, unit, known in quantities:
            parsed = list(tokens(raw_value + ("%" if unit == "%" else "")))
            if known and len(parsed) == 1:
                _, value, percent, precision = parsed[0]
                if not any(unit_follows_value(value, percent, precision, unit, entry[3]) for entry in candidates):
                    add("tex_unit_unverified", f"{raw_value} {unit} needs evidence for its unit on this line", number)
        for text, value, percent, precision in tokens(projected):
            match = next((entry for entry in candidates if same_value(value, percent, precision, entry[2])), None)
            if match:
                fact, location, _, _ = match
                source_map.append({"line": number, "number": text, "status": "supported",
                                   "fact": fact, "source": location})
            else:
                source_map.append({"line": number, "number": text, "status": "unsupported"})
                add("tex_value_unverified", f"{text} needs matching evidence in a comment on this line", number)
    findings.extend(shared_split_findings(prose, evidence_lines))
    return report()
