"""Step 3 of the Skill: check every number and citation in the draft against the materials.

Usage:
    python mx_audit.py [--work /app/work]

Reads work/draft.md (written by the agent, numbers followed by [F###] tags), work/facts.json,
work/analysis.json and the material files. Writes work/audit.json and prints a summary.

Finding types:
    unsupported      a number in the draft that appears nowhere in the materials (error)
    citation_mismatch  a number whose cited facts hold a different value (error)
    unknown_citation a [F###] tag that does not exist (error)
    uncited          a number found in the materials but not tagged (warning; the tag is suggested)
    conflict_resolved_silently  a conflicting parameter written as one value without a marker (error)
    element_missing  one of the six elements has no paragraph and no confirm marker (warning)
    value_in_marker  a number not in the materials written inside a confirmation sentence (warning)
    author_draft_only an original manuscript value presented without independent evidence or qualification (error)
    unsupported_citation_range  a range of fact IDs that cannot cite individual values (warning)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import (L10N, decimals_of, default_dirs, iter_numbers, normalize_numbers,
                       number_matches, parse_number, read_json,
                       read_text, write_json)  # noqa: E402
from mx_duration import TIME_TO_NS, configured_mdp_spans, mdp_key  # noqa: E402

CITE_RE = re.compile(r"\[(F\d{3}(?:\s*[,;，]\s*F\d{3})*)\]")
CITATION_RANGE = r"\s*[–—−-]\s*F\d{3,}"
CITATION_RANGE_RE = re.compile(
    rf"\[(?:F\d{{3,}}\s*[,;，]\s*)*F\d{{3,}}{CITATION_RANGE}"
    rf"(?:\s*[,;，]\s*F\d{{3,}}(?:{CITATION_RANGE})?)*\]"
)
QREF_RE = re.compile(r"\[(Q\d{2})\]")
CONFIRM_RE = re.compile(r"【待作者确认[^】]*】|【材料冲突[^】]*】|\[TO CONFIRM[^\]]*\]|\[CONFLICTING SOURCES[^\]]*\]")
QUESTION_HEADING_RE = re.compile(r"待作者确认|待确认事项|作者确认|questions? for the author|author confirmation|"
                                 r"open (?:items|questions)|to confirm", re.I)
QUOTE_HEADING_RE = re.compile(r"revision|修订|修改记录|change log|附录|appendix", re.I)
HEADING_NUM_RE = re.compile(r"^\s*#{1,6}\s*[\d.]+\s")
LIST_NUM_RE = re.compile(r"^\s*(\d+)[.)、]\s")
SENT_SPLIT_RE = re.compile(r"(?<=[。！？；!?;])|(?<=\.)\s+(?=[A-Z(\[])|\n")
OPERAND = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?"
COMPACT_UNIT = (r"(?:[kMGT]?Hz|[fpnµμum]?s|h|min|rpm|[nµμumck]?m(?:[23²³])?|"
                r"[µμumk]?g|[µμum]?L|[µμumk]?V|[µμum]?A|[mkMGT]?W|[hkMGT]?Pa|bar|atm|"
                r"[mkMGT]?eV|[kMGT]?J|[kMGT]i?B|[°º][CF])")
COMPACT_QUANTITY_RE = re.compile(rf"(?<![\w.-])(?:{OPERAND}\s*[-–]\s*)?{OPERAND}{COMPACT_UNIT}(?![\w])")
DIFFERENCE_RE = re.compile(
    rf"(?<![\w.])(?P<a>{OPERAND})\s*\[(?P<a_id>F\d{{3}})\]\s*(?:-|minus|减去)\s*"
    rf"(?P<b>{OPERAND})\s*\[(?P<b_id>F\d{{3}})\]\s*"
    rf"(?:=|equals?|得)\s*(?P<value>{OPERAND})(?!\d|\.\d)(?P<pp>\s*(?:percentage points?|个百分点))?", re.I,
)
PERCENTAGE_POINT_UNIT = r"(?:percentage\s+points?\b|个百分点)"
POINT_EQUIVALENCE_RE = re.compile(
    rf"(?<![\d.A-Za-z_])(?P<ratio>{OPERAND})(?!\d|\.\d)"
    r"\s*(?:(?P<boundary>[;；。]|\.(?=\s))\s*)?"
    r"(?:(?:[,，(（]\s*)?(?:即|也就是|相当于|等于|i\.e\.|that is\b|equivalent to\b|equivalently\b|or\b)"
    r"(?:\s*[,，:：])?\s*"
    rf"|[(（]\s*(?={OPERAND}\s*{PERCENTAGE_POINT_UNIT}\s*[)）]))"
    rf"(?P<points>{OPERAND})\s*{PERCENTAGE_POINT_UNIT}", re.I,
)
MDP_DURATION_RE = re.compile(
    rf"(?<![\d.])(?P<duration>{OPERAND})\s*(?P<duration_unit>[A-Za-z]+)\s*[(（]\s*"
    rf"(?:(?:time\s*step|dt|时间步长)\s*)?(?P<dt>{OPERAND})\s*(?P<dt_unit>[A-Za-z]+)\s*[×x*]\s*"
    rf"(?P<steps>\d{{1,3}}(?:,\d{{3}})+|\d+)\s*(?:steps?|步)\s*[)）]\s*"
    rf"\[(?P<dt_id>F\d{{3,}})\s*[,;，]\s*(?P<steps_id>F\d{{3,}})\]", re.I,
)

ELEMENT_WORDS = {
    "steps": r"步骤|流程|procedure|pipeline|workflow|step",
    "setup": r"实验设置|环境|硬件|软件|随机种子|setup|hardware|software|seed|environment",
    "parameters": r"参数|超参数|学习率|hyper-?parameter|learning rate|batch",
    "data": r"数据集|划分|预处理|dataset|split|preprocess",
    "controls": r"对照|基线|指标|比较|baseline|metric|comparison|ablation",
    "repro": r"复现|局限|限制|reproduc|limitation|failure",
}

PARAMETER_LABELS = {
    "batch_size": r"batch[ _-]size|批大小|批次大小",
    "seed": r"(?:random )?seed|随机种子",
    "learning_rate": r"learning[ _-]rate|学习率",
    "epochs": r"(?:training )?epochs|训练轮数",
    "gpu_count": r"gpu[ _-]count|number of gpus|gpu 数量|显卡数",
}
PARAMETER_PREFIXES = {
    name: re.compile(rf"(?:{label})\s*(?:(?:was|is|of|was set to|set to|为|是)\s*|[:=：]\s*)?$", re.I)
    for name, label in PARAMETER_LABELS.items()
}
GPU_COUNT_SUFFIX = re.compile(r"^\s*(?:(?:张|块)\s*)?(?:GPUs\b|GPU\b(?![-_])|显卡)", re.I)


def parameter_claim(line, start, end):
    """Identify explicit parameter labels next to a value in a prose sentence or table cell."""
    before = line[max(0, start - 48):start]
    for name, pattern in PARAMETER_PREFIXES.items():
        if pattern.search(before):
            return name
    if GPU_COUNT_SUFFIX.match(line[end:]):
        return "gpu_count"
    return None


def check_table_label(line, line_number, by_id, findings):
    """Check a cited row name as text while leaving numeric cells to the numeric audit."""
    cell = re.match(r"^\s*\|((?:\\.|[^|])*?)\|", line)
    if not cell:
        return
    cited = (fid.strip() for tag in CITE_RE.findall(cell[1]) for fid in re.split(r"[,;，]", tag))
    labels = [by_id[fid]["scope"] for fid in cited
              if fid in by_id and by_id[fid]["name"] == "result_row_label"]
    if not labels:
        return
    rendered = CITE_RE.sub("", cell[1]).strip()
    if rendered.startswith("`") and rendered.endswith("`"):
        rendered = rendered[1:-1]
    rendered = rendered.replace(r"\|", "|")
    if rendered not in labels:
        findings.append({"type": "table_row_label_mismatch", "severity": "error", "line": line_number,
                         "message": f"row label {rendered!r} does not match the cited identifier: {labels[0]!r}"})


def mask_spans(text: str) -> str:
    """Hide citation tags, markers, code spans, URLs and IDs from the number scanner."""
    def blank(m):
        return " " * (m.end() - m.start())
    text = CITE_RE.sub(blank, text)
    text = QREF_RE.sub(blank, text)
    def mask_code(match):
        content = match[0][1:-1]
        if (re.fullmatch(r"\s*[+-]?(?:\d+(?:,\d{3})*)(?:\.\d+)?(?:[eE][+-]?\d+)?\s*%?\s*", content)
                or COMPACT_QUANTITY_RE.fullmatch(content.strip())):
            return " " + content + " "
        return blank(match)
    text = re.sub(r"`[^`\n]*`", mask_code, text)
    text = re.sub(r"https?://\S+|doi:\S+|\b10\.\d{4,9}/\S+", blank, text)
    # file:line locations and file names (config.yaml:3, train_v2.py)
    text = re.sub(r"[\w./\\-]+\.(?:ya?ml|json|toml|ini|cfg|py|ipynb|log|txt|md|csv|tsv|sh|out|pdf|docx|xlsx)"
                  r"(?::\d+(?:-\d+)?)?", blank, text)
    # cross references: 3.3 节, Section 3.2, Table 1, 第 2 步
    text = re.sub(r"\d+(?:\.\d+)*\s*(?:节|章|小节)", blank, text)
    text = re.sub(r"(?:Section|Sec\.|§|Table|Fig\.?|Figure|Eq\.?|Appendix|表|图|式|附录|第)\s*\d+(?:\.\d+)*",
                  blank, text, flags=re.I)
    sci = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?[eE][-+]?\d+(?![\w.])")
    keep = {}

    def preserve(match):
        keep[match.start()] = match[0]
        return "\x00" * len(match[0])

    # Protect quantities before masking alphanumeric IDs, which would otherwise eat the fractional tail.
    text = COMPACT_QUANTITY_RE.sub(preserve, text)
    text = sci.sub(preserve, text)
    text = re.sub(r"\b[A-Za-z]+[-_]?\d+[A-Za-z\d\-_]*\b", blank, text)   # model names such as ResNet-50, A100
    text = re.sub(r"\b\d+[A-Za-z]+\w*\b", blank, text)                  # 3D, 2x, 7B, 2x2x2
    chars = list(text)
    for start, tok in keep.items():
        chars[start:start + len(tok)] = list(tok)
    return "".join(chars)


VERSION_TOKEN_RE = re.compile(r"(?<![\w.])[vV]?\d+\.\d+\.\d+(?:[.\-+][0-9A-Za-z]+)*(?![\w])")
AUTHOR_ATTRIBUTION_RE = re.compile(
    r"\b(?:the\s+)?(?:original|previous|author(?:'s)?)\s+(?:draft|manuscript|version)\s+"
    r"(?:claimed|stated|said|read|listed|reported)\b|"
    r"(?:作者原稿|原稿|原文|旧稿|初稿)\s*"
    r"(?:写道|写为|声称|称|列为|记为|记载|原写|所称|所述|所写)", re.I,
)
AUTHOR_DENIAL_RE = re.compile(
    r"(?:(?:不|不能|不宜|不应|无法)(?:据此|由此)(?:写成|写为|推断为|认定为)|"
    r"(?:不支持|不足以支持)(?:数据按|提升了?)?|"
    r"\b(?:cannot|does not|do not) support(?:\s+(?:an?|the)\s+(?:split|improvement)(?:\s+of)?)?)"
    r"\s*[:：]?\s*[“‘\"'`「『]?\s*$", re.I,
)
AUTHOR_TENTATIVE_BEFORE_RE = re.compile(
    r"是否|(?:无法|不能|尚未)(?:核实|确认|证实)|\b(?:whether|(?:may|might) (?:have|be)|"
    r"(?:could not|cannot) (?:verify|confirm))\b", re.I,
)
AUTHOR_TENTATIVE_AFTER_RE = re.compile(
    r"^\s*[(（]?\s*(?:是否(?:属实|准确|适用|有(?:独立|材料)依据)|"
    r"(?:尚|仍)?(?:待核实|待验证|未经独立(?:核实|证实|验证))|"
    r"\b(?:is|remains) (?:unverified|unconfirmed)\b)", re.I,
)
AUTHOR_CLAUSE_BOUNDARY_RE = re.compile(
    r"[,，、”’」』]|\b(?:and|but|however|whereas)\b|但是?|而(?:且)?|以及|同时"
    r"|并(?=且|实际|报告|汇报|统计|计算|采用|使用|记录|提供|得出|评估)", re.I,
)
AUTHOR_QUOTE_RE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"')


def author_value_status(entry, line, start, end, findings):
    left, right = claim_span(line, start, end)
    # Preserve a marked, explicitly cited author value as an editorial record. A number found
    # only by searching the original is a manuscript assertion unless the wording qualifies it.
    if entry.get("fact") in entry.get("cited", ()):
        for marker in CONFIRM_RE.finditer(line, left, right):
            between = line[marker.end():start] if marker.end() <= start else line[end:marker.start()]
            if not AUTHOR_CLAUSE_BOUNDARY_RE.search(CITE_RE.sub("", between)):
                return "marked-for-confirmation"
    for quoted in AUTHOR_QUOTE_RE.finditer(line):
        if quoted.start() < start < quoted.end():
            intro = line[:quoted.start()].rstrip(" \t,:：，")
            attribution = AUTHOR_ATTRIBUTION_RE.search(intro)
            if attribution and attribution.end() == len(intro):
                return "marked-for-confirmation"
    # Only words attached to this value qualify it. For a ratio, both parts share one prefix.
    prefix = AUTHOR_CLAUSE_BOUNDARY_RE.split(CITE_RE.sub("", line[left:start]))[-1]
    prefix = re.sub(r"\d+\s*[:：]\s*$", "", prefix)
    if AUTHOR_DENIAL_RE.search(prefix):
        return "marked-for-confirmation"
    suffix = AUTHOR_CLAUSE_BOUNDARY_RE.split(CITE_RE.sub("", line[end:right]), maxsplit=1)[0]
    suffix = re.sub(r"^(?:\s*[:：]\s*\d+)+", "", suffix)
    if (AUTHOR_TENTATIVE_BEFORE_RE.search(CONFIRM_RE.sub("", prefix))
            or AUTHOR_TENTATIVE_AFTER_RE.match(QREF_RE.sub("", CONFIRM_RE.sub("", suffix)))):
        return "marked-for-confirmation"
    attribution = AUTHOR_ATTRIBUTION_RE.search(prefix)
    if attribution:
        between = prefix[attribution.end():].lstrip(" :：\t“‘\"'`「『")
        if len(between) <= 48 and not re.search(r"[\d\"'`]", between):
            return "marked-for-confirmation"
    findings.append({**entry, "type": "author_draft_only", "severity": "error",
                     "message": "Only the original manuscript gives this value. Cite independent evidence, "
                                "state the uncertainty in this claim or attribute it to the original explicitly."})
    return "unsupported"


def claim_span(line, start, end):
    """Find the containing sentence or table cell without splitting decimal points."""
    boundary = r"[。；;!?！？|]|\.\s|\.$"
    left = 0
    for match in re.finditer(boundary, line[:start]):
        left = match.end()
    after = re.search(boundary, line[end:])
    return left, end + after.end() if after else len(line)


def check_versions(line, ln_no, cites, by_id, independent, findings, source_map):
    """Version strings (2.1.0) are compared as whole tokens, then hidden from the number scanner."""
    for m in VERSION_TOKEN_RE.finditer(line):
        tok = m.group(0).lstrip("vV")
        near = [fid for (start, end, ids) in cites if start >= m.end() for fid in ids if fid in by_id][:3]
        hit = next((fid for fid in near if fid in independent and tok in str(independent[fid]["value"])), None)
        status = "supported"
        if hit is None:
            other = next((fid for fid, f in independent.items() if tok in str(f["value"])), None)
            author_hit = next((fid for fid in near if fid not in independent and tok in str(by_id[fid]["value"])), None)
            if not near and other is None:
                author_hit = next((fid for fid, f in by_id.items()
                                   if fid not in independent and tok in str(f["value"])), None)
            if author_hit:
                f = by_id[author_hit]
                entry = {"line": ln_no, "number": tok, "cited": near, "fact": author_hit,
                         "source": f"{f['file']}:{f['line']}"}
                entry["status"] = author_value_status(entry, line, m.start(), m.end(), findings)
                source_map.append(entry)
                continue
            if other and near:
                findings.append({"type": "citation_mismatch", "severity": "error", "line": ln_no, "number": tok,
                                 "cited": near, "suggest": [other],
                                 "message": f"version {tok} does not match {', '.join(near)}"})
                status = "mismatch"
            elif other:
                findings.append({"type": "uncited", "severity": "warning", "line": ln_no, "number": tok,
                                 "suggest": [other], "message": f"version {tok} is in the materials but has no tag"})
                status = "found-uncited"
            else:
                findings.append({"type": "unsupported", "severity": "error", "line": ln_no, "number": tok,
                                 "message": f"version {tok} appears nowhere in the materials"})
                status = "unsupported"
            hit = other
        source_map.append({"line": ln_no, "number": tok, "cited": near, "status": status, "fact": hit,
                           "source": f"{by_id[hit]['file']}:{by_id[hit]['line']}" if hit in by_id else None})
    return VERSION_TOKEN_RE.sub(lambda m: " " * len(m.group(0)), line)


def trivial(token: str, value: float, line: str, start: int) -> bool:
    """Numbers that need no source: list and heading numbering, table/figure labels, 0 and 1 as words."""
    if HEADING_NUM_RE.match(line) and start < 12:
        return True
    lm = LIST_NUM_RE.match(line)
    if lm and start <= lm.end(1):
        return True
    before = line[max(0, start - 12):start]
    if re.search(r"(Table|Fig\.?|Figure|Eq\.?|Section|Sec\.|Step|表|图|式|节|步骤|第)\s*$", before, re.I):
        return True
    # a year inside a file or dataset name (产量_2023-2024.csv, run 2024-11-07) is part of the name
    if 1900 <= value <= 2100 and re.search(r"[\w\-_.]\s*$", before) and             re.match(r"[-\d_]", line[start:start + 1] or ""):
        return True
    if re.match(r"^\s*[\d.]+\s*$", line):
        return False
    return False


def material_index(meta, input_dir: Path):
    """Map of number value -> list of 'file:line' from all readable materials."""
    index = []
    for m in meta.get("materials", []):
        if m.get("kind") in ("control", "artifact") or not str(m.get("status", "")).startswith(("read", "too-large")):
            continue
        p = input_dir / m["file"]
        if not p.exists():
            p = Path(m["file"])
        try:
            text = read_text(p) if m.get("kind") != "pdf" else ""
        except OSError:
            continue
        if m.get("kind") == "pdf":
            cached = Path(meta.get("_work", ".")) / "pdf_text" / (Path(m["file"]).stem + ".txt")
            text = read_text(cached) if cached.exists() else ""
        for ln_no, ln in enumerate(text.splitlines(), 1):
            if len(ln) > 2000:
                ln = ln[:2000]
            for mt, val, pct in iter_numbers(normalize_numbers(ln)):
                index.append((val, pct, f"{m['file']}:{ln_no}", m.get("kind")))
    return index


def fact_numbers(fact):
    out = []
    for mt, val, pct in iter_numbers(normalize_numbers(str(fact["value"]))):
        out.append((val, pct))
    v = str(fact["value"]).strip().lower()
    if v in ("true", "false"):
        pass
    return out


def explicit_differences(line, by_id):
    """Bind an explicit comparison to the recorded operands and output units."""
    diffs = {}
    ratios = {}
    for match in DIFFERENCE_RE.finditer(line):
        a = by_id.get(match["a_id"])
        b = by_id.get(match["b_id"])
        if not a or not b or a["id"] == b["id"]:
            continue
        if a.get("category") != "results" or b.get("category") != "results":
            continue
        if a["name"].split(":", 1)[-1] != b["name"].split(":", 1)[-1]:
            continue
        if line[match.end():].lstrip().startswith(("%", "percent")):
            continue
        try:
            left, right, stated = (Decimal(match[k].replace(",", "")) for k in ("a", "b", "value"))
        except InvalidOperation:
            continue
        if any(abs(x.adjusted()) > 100 for x in (left, right, stated)):
            continue
        if not all(any(not pct and x == Decimal(str(raw)) for raw, pct in fact_numbers(fact))
                   for fact, x in ((a, left), (b, right))):
            continue
        fraction_operands = 0 <= left <= 1 and 0 <= right <= 1
        if match["pp"] and not fraction_operands:
            continue
        expected = (left - right) * (100 if match["pp"] else 1)
        if stated != expected:
            continue
        position = match.start("value")
        diffs[position] = {
            "status": "derived", "fact": a["id"], "match": "explicit_difference",
            "source": " + ".join(f"{f['file']}:{f['line']}" for f in (a, b)),
            "operands": [{"fact": f["id"], "source": f"{f['file']}:{f['line']}"} for f in (a, b)],
        }
        if not match["pp"] and fraction_operands:
            ratios[position] = stated
    return diffs, ratios


def percentage_point_equivalences(line, differences, ratios, line_no, findings):
    """Audit an adjacent restatement of a sourced ratio difference in percentage points."""
    entries = {}
    for match in POINT_EQUIVALENCE_RE.finditer(line):
        ratio_position = match.start("ratio")
        ratio = ratios.get(ratio_position)
        try:
            points = Decimal(match["points"].replace(",", ""))
        except InvalidOperation:
            points = None
        entry = {"line": line_no, "number": match["points"]}
        if ratio is not None and not match["boundary"] and points == ratio * 100:
            entry.update(differences[ratio_position], match="percentage_point_equivalence")
        else:
            entry["status"] = "mismatch"
            findings.append({
                **entry, "type": "percentage_point_equivalence_mismatch", "severity": "error",
                "message": "percentage points must be 100 times the cited ratio difference in the same clause",
            })
        entries[match.start("points")] = entry
    return entries


def explicit_mdp_durations(line, spans, mdp_operands, line_no, findings):
    """Bind duration and operands in a local expression to one .mdp configuration."""
    entries = {}
    for match in MDP_DURATION_RE.finditer(line):
        ids = (match["dt_id"], match["steps_id"])
        if mdp_operands.isdisjoint(ids):
            continue
        span = spans.get(ids)
        duration_unit = TIME_TO_NS.get(match["duration_unit"])
        dt_unit = TIME_TO_NS.get(match["dt_unit"])
        try:
            duration, elapsed_step = (Decimal(match[key].replace(",", "")) for key in ("duration", "dt"))
            steps = Decimal(match["steps"].replace(",", ""))
        except InvalidOperation:
            duration = None
        common = {"line": line_no, "number": match["duration"], "cited": list(ids)}
        valid = (
            span is not None and duration_unit is not None and dt_unit is not None
            and duration is not None and abs(duration.adjusted()) <= 120 and abs(elapsed_step.adjusted()) <= 100
            and elapsed_step * dt_unit == span.timestep_ps * TIME_TO_NS["ps"]
            and steps == span.steps
            and duration * duration_unit == span.duration_ns
        )
        if not valid:
            findings.append({
                **common, "type": "simulation_duration_mismatch", "severity": "error",
                "message": "duration and operands must match the units and settings in one cited .mdp file",
            })
            entries[match.start("duration")] = {**common, "status": "mismatch"}
            continue

        operands = [{
            "fact": fact["id"], "source": f"{fact['file']}:{fact['line']}",
        } for fact in (span.timestep_fact, span.steps_fact)]
        entries[match.start("duration")] = {
            **common, "status": "derived", "fact": span.timestep_fact["id"], "match": "configured_mdp_duration",
            "source": " + ".join(item["source"] for item in operands), "operands": operands,
        }
        for key, source in zip(("dt", "steps"), operands):
            entries[match.start(key)] = {
                "line": line_no, "number": match[key], "cited": [source["fact"]], **source,
                "status": "supported", "match": "exact",
            }
    return entries


ENTITY_RE = re.compile(r"\b(?:[A-Z][A-Za-z0-9]*[-_]?)+\d*[A-Za-z0-9]*\b")
OVERCLAIM_RE = re.compile(r"\b(outperform\w*|state[- ]of[- ]the[- ]art|SOTA|significantly|substantially|"
                          r"first (?:time|to)|novel|unprecedented|guarantee\w*|prove[sd]?)\b|"
                          r"显著(?:优于|提升|改善)|首次|领先|史无前例", re.I)
ATTRIB_RE = re.compile(r"\b(due to|because of|thanks to|caused by|由于|得益于)\b", re.I)
RUN_COUNT_WORDS = dict(zip("zero one two three four five six seven eight nine ten".split(), range(11)))
RUN_COUNT_WORDS.update(zip("零一二三四五六七八九十", range(11)))
RUN_COUNT_WORDS["两"] = 2
EN_RUN_COUNT = r"\d{1,9}|zero|one|two|three|four|five|six|seven|eight|nine|ten"
ZH_RUN_COUNT = r"\d{1,9}|[零一二两三四五六七八九十]"
REPLICATION_RE = re.compile(
    r"(?P<result_summary>(?:单|一)次(?:运行|实验|试验)?结果|\bsingle[- ]run results?\b(?![./\\_-]))|"
    r"\b(?:single (?:logged )?(?:runs?|replicates?|trials?)|ran once|run once|"
    r"(?:only (?:records?|reports?)|(?:records?|reports?) only)\s+one (?:run|trial)|"
    r"each row\s+(?:is|represents|corresponds to)\s+one (?:run|trial))\b|"
    r"单次运行|(?:仅|只)(?:记录|报告|有)(?:一|1)次(?:运行|实验|试验)|仅运行一次|只运行一次|"
    r"来自[^,，。;；\n]{0,60}?(?:一|1)次(?:运行|实验|试验)|"
    r"每行(?:都|均)?(?:是|代表|对应)(?:一|1)次(?:运行|实验|试验)|"
    rf"(?<![\w.])(?P<en_count>{EN_RUN_COUNT})\s+(?:independent\s+)?(?:runs?|replicates?|trials?)\b|"
    rf"(?<![\d.])(?P<zh_count>{ZH_RUN_COUNT})\s*次\s*(?:独立\s*)?(?:运行|实验|试验)|"
    rf"(?:运行|重复|执行)\s*(?P<zh_after>{ZH_RUN_COUNT})\s*次|"
    r"\b(?:ran|run|repeated)\s+(?P<twice>twice)\b", re.I,
)
SHARED_SPLIT_RE = re.compile(
    r"\b(?:same|identical)\s+(?:(?:data(?:set)?|train(?:ing)?|validation|test|evaluation)\s+)?"
    r"(?:splits?|partitions?|(?:training|validation|test) sets?|folds?)\b|"
    r"(?:同一|相同的?)\s*(?:数据(?:集)?划分|训练集|验证集|测试集|划分|分割)", re.I,
)
CLAIM_QUALIFICATION_RE = re.compile(
    r"\b(?:whether|unless|if|unknown|uncertain|unverified|not (?:confirmed|known|recorded|reported|specified)|"
    r"not (?:use|share)|cannot (?:confirm|tell|assume)|may have|might have)\b|是否|待确认|待核实|不清楚|尚不明确|"
    r"(?:并|尚)?未(?:明确|说明|报告|记录|验证|提供|使用)|(?:无法|不能)(?:确定|确认|推断)|不能据此|并非", re.I,
)
CLAUSE_BOUNDARY_RE = re.compile(r"[,，。；;!?！？]|\.(?=\s|$)")
SCOPE_ZH_TARGET = r"(?:数据集|领域|长度分布|语言|数据|队列|中心|场景|域)"
SCOPE_ZH_ALTERNATIVE = r"(?:其他|其它|外部|额外|不同|跨)(?:的)?"
SCOPE_ZH = (rf"{SCOPE_ZH_ALTERNATIVE}{SCOPE_ZH_TARGET}"
            rf"(?:(?:、|或|及|与|和)(?:{SCOPE_ZH_ALTERNATIVE})?{SCOPE_ZH_TARGET})*")
SCOPE_ZH_NEGATION = r"(?:未(?:经|曾|被|进行)?|没有(?:进行)?|从未)"
SCOPE_ZH_EVALUATION = r"(?:评估|评测|验证|测试|检验)"
# In target-first prose, require a predicate ending the clause. A noun like 测试集 or 验证结果
# can report a missing split or record without stating that evaluation did not happen.
SCOPE_ZH_PREDICATE = rf"{SCOPE_ZH_EVALUATION}(?=\s*(?:\Z|[【\[(（]))"
SCOPE_EN_TARGET = r"(?:(?:other|additional|external|different)\s+|cross[- ])(?:datasets?|domains?|cohorts?|sites?|languages?)"
SCOPE_EN_EVALUATION = r"(?:evaluat|validat|test)"
EVALUATION_SCOPE_RE = re.compile(
    rf"{SCOPE_ZH}[^()（）]{{0,36}}?{SCOPE_ZH_NEGATION}{SCOPE_ZH_PREDICATE}|"
    rf"{SCOPE_ZH_NEGATION}(?:在|对){SCOPE_ZH}[^()（）]{{0,20}}?{SCOPE_ZH_PREDICATE}|"
    rf"{SCOPE_ZH_NEGATION}{SCOPE_ZH_EVALUATION}{SCOPE_ZH}|"
    rf"\b{SCOPE_EN_TARGET}\b[^()（）]{{0,36}}?\b(?:(?:not|never)(?: been)? {SCOPE_EN_EVALUATION}ed?|untested)\b|"
    rf"\b(?:did|do|does|was|were|has|have|had) (?:not|never) (?:been )?{SCOPE_EN_EVALUATION}(?:e|ed)?\b"
    rf"[^()（）]{{0,24}}?\b{SCOPE_EN_TARGET}\b",
    re.I,
)
SCOPE_QUALIFICATION_RE = re.compile(
    r"是否|尚不明确|不清楚|不确定|并不意味着|不代表|(?:无法|不能)(?:判断|确定|确认|推断)|"
    r"(?:未|没有)(?:记录|报告|提供|收录|公开|描述|说明)|没有[^，。]{0,8}(?:证据|记录)(?:显示|表明)|"
    r"\b(?:whether|unclear|unknown|may|might|cannot (?:confirm|tell|infer)|"
    r"not (?:documented|reported|described|recorded|necessarily)|no evidence)\b",
    re.I,
)
EVALUATION_SCOPE_REVIEW = "Cite a record of the evaluation scope or say what the supplied materials report."
RESULT_EXPERIMENT_CONTEXT_RE = re.compile(
    r"实验|试验|种子|运行|结果表|汇总表|测试集|验证集|准确率|基线|消融|"
    r"\b(?:experiments?|trials?|seeds?|accuracy|baselines?|ablations?|training|evaluation|"
    r"test (?:sets?|metrics?)|validation)\b", re.I,
)
REPLICATION_CAVEAT_RE = re.compile(
    r"不是|不一定|不代表|未(?:经|能|得到)?(?:证实|确认)|不能(?:认定|视为|证明)|"
    r"\b(?:may|might) (?:represent|reflect|be)\b|\bnot (?:necessarily|established|verified)\b|"
    r"\bnot (?:an? )?single[- ]run\b|\b(?:does|do) not (?:establish|show|imply)\b", re.I,
)
RUN_COUNT_INTENT_RE = re.compile(
    r"\b(?:plan(?:s|ned)? to|intended to|will|should)\b|(?:拟|计划|将)(?:进行|运行|重复)", re.I,
)
DRAFT_COUNT_ATTRIBUTION_RE = re.compile(r"\b(?:the )?draft (?:also )?(?:says|states|claims)\b", re.I)
PARENTHETICAL_RE = re.compile(r"[(（][^()（）]*[)）]")
RUN_COUNT_FACTS = {"repeats", "replicates", "trial_count", "n_runs", "run_count", "result:n_runs", "result:run_count"}
REPLICATION_REVIEW = "Cite a run-count record or describe only the reported rows or values."
ORIGINAL_CHANGE_COLUMNS = {"original", "old", "before", "原文", "原稿", "初稿", "初稿原文", "修改前"}
SOURCE_CHANGE_COLUMNS = {"source", "sources", "evidence", "依据", "来源", "依据／来源"}


def asserted_phrases(text, pattern):
    for match in pattern.finditer(text):
        before = CLAUSE_BOUNDARY_RE.split(text[:match.start()])[-1]
        after = CLAUSE_BOUNDARY_RE.split(text[match.end():])[0]
        local = before + match[0] + after
        if not CLAIM_QUALIFICATION_RE.search(local) and not CONFIRM_RE.search(local):
            yield match


def asserts_phrase(text, pattern):
    return next(asserted_phrases(text, pattern), None) is not None


def replication_assertions(sentence):
    if sentence.rstrip().endswith(("?", "？")):
        return
    for clause in CLAUSE_BOUNDARY_RE.split(sentence):
        for match in REPLICATION_RE.finditer(clause):
            if match["result_summary"] and not RESULT_EXPERIMENT_CONTEXT_RE.search(clause):
                continue
            # A positive assertion inside parentheses does not inherit an outside caveat.
            local = next((p[0] for p in PARENTHETICAL_RE.finditer(clause)
                          if p.start() < match.start() < p.end()), clause)
            prefix = AUTHOR_CLAUSE_BOUNDARY_RE.split(clause[:match.start()])[-1]
            if (CLAIM_QUALIFICATION_RE.search(local) or CONFIRM_RE.search(local)
                    or REPLICATION_CAVEAT_RE.search(local) or RUN_COUNT_INTENT_RE.search(local)
                    or AUTHOR_ATTRIBUTION_RE.search(prefix) or DRAFT_COUNT_ATTRIBUTION_RE.search(prefix)):
                continue
            count = match["en_count"] or match["zh_count"] or match["zh_after"]
            if count is None:
                yield (2 if match["twice"] else 1), local
            else:
                yield (int(count) if count.isdecimal() else RUN_COUNT_WORDS[count.lower()]), local


def run_count_facts(facts, meta):
    by_count = {}
    for fact in facts:
        kind = fact.get("source_kind")
        if kind == "draft" or fact.get("file") == meta.get("markdown_revision"):
            continue
        if fact.get("name") in RUN_COUNT_FACTS:
            parsed = parse_number(str(fact["value"]))
            if parsed and not parsed[1] and parsed[0] >= 0 and parsed[0] == int(parsed[0]):
                by_count.setdefault(int(parsed[0]), []).append(fact)
        elif kind in {"notes", "log"}:
            evidence = str(fact.get("evidence", ""))
            counts = {count for sentence in SENT_SPLIT_RE.split(evidence) for count, _ in replication_assertions(sentence)}
            for count in counts:
                by_count.setdefault(count, []).append(fact)
    return by_count


def cited_fact_ids(sentence):
    return {fid for label in CITE_RE.findall(sentence) for fid in re.findall(r"F\d{3}", label)}


def separate_fact_tags(text):
    return CITE_RE.sub(lambda match: " ".join(f"[{fid}]" for fid in re.findall(r"F\d{3}", match[0])), text)


def unsupported_replication(sentence, count_facts, source="", line_ids=(), direct_counts=()):
    for count, clause in replication_assertions(sentence):
        if count in direct_counts:
            continue
        references = f"{clause} {source}"
        ids = cited_fact_ids(references)
        claim = clause.strip().casefold()
        if not any(
            fact["id"] in ids
            or (fact["id"] in line_ids and claim in fact.get("evidence", "").casefold())
            or re.search(rf"(?<![\w./\\-]){re.escape(fact['file'])}:{fact['line']}(?![\d-])", references)
            for fact in count_facts.get(count, ())
        ):
            return True
    return False


def change_log_replication_lines(text, facts, meta):
    supported = run_count_facts(facts, meta)
    prior_cells, original_columns, source_columns = (), set(), set()
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("|"):
            cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                original_columns = {i for i, cell in enumerate(prior_cells) if cell.casefold() in ORIGINAL_CHANGE_COLUMNS}
                source_columns = {i for i, cell in enumerate(prior_cells) if cell.casefold() in SOURCE_CHANGE_COLUMNS}
                continue
            prior_cells = cells
        else:
            prior_cells, original_columns, source_columns = (), set(), set()
            cells = [line]
        source = " ".join(cell for i, cell in enumerate(cells) if i in source_columns)
        if any(unsupported_replication(sentence, supported, source, cited_fact_ids(cell))
               for i, cell in enumerate(cells) if i not in original_columns | source_columns
               for sentence in SENT_SPLIT_RE.split(separate_fact_tags(cell))):
            yield number


def shared_split_finding(line):
    return {"type": "comparison_split_unverified", "severity": "warning", "line": line,
            "message": "Cite direct evidence of the shared split or identify the comparison limit."}


def evaluation_scope_assertions(sentence):
    if sentence.rstrip().endswith(("?", "？")):
        return
    for clause in CLAUSE_BOUNDARY_RE.split(separate_fact_tags(sentence)):
        plain = CITE_RE.sub(" ", clause)
        for match in EVALUATION_SCOPE_RE.finditer(plain):
            if SCOPE_QUALIFICATION_RE.search(plain[:match.end()]):
                continue
            prefix = plain[:match.start()]
            if AUTHOR_ATTRIBUTION_RE.search(prefix) or DRAFT_COUNT_ATTRIBUTION_RE.search(prefix):
                continue
            yield re.sub(r"[\W_]+", "", match[0]).casefold(), clause


def evaluation_scope_facts(facts, meta):
    supported = {}
    revision = meta.get("markdown_revision")
    for fact in facts:
        if fact.get("source_kind") in {"draft", "control"} or (revision and fact.get("file") == revision):
            continue
        for sentence in SENT_SPLIT_RE.split(str(fact.get("evidence", ""))):
            for phrase, _ in evaluation_scope_assertions(sentence):
                supported.setdefault(phrase, []).append(fact)
    return supported


def unsupported_evaluation_scope(sentence, supported):
    for phrase, clause in evaluation_scope_assertions(sentence):
        ids = cited_fact_ids(clause)
        if not any(
            fact["id"] in ids
            or re.search(rf"(?<![\w./\\-]){re.escape(fact['file'])}:{fact['line']}(?![\d-])", clause)
            for fact in supported.get(phrase, ())
        ):
            return True
    return False


def qualitative_lint(draft: str, facts, meta) -> list:
    """Warnings for claim types the numeric audit cannot see (HalluPeer/SciFactCheck error classes).

    (1) An entity (model, dataset, baseline, package name) written in the draft that appears in no
        material is a possible invention. (2) A comparative or causal claim with no citation in its
        sentence should cite the line that supports it or drop the claim. Never an error: a false
        positive must not block a run.
    """
    out = []
    count_facts = run_count_facts(facts, meta)
    scope_facts = evaluation_scope_facts(facts, meta)
    shared_split_facts = {f["id"] for f in facts
                          if f.get("source_kind") != "draft" and asserts_phrase(str(f.get("evidence", "")), SHARED_SPLIT_RE)}
    corpus = " ".join(str(f.get("value", "")) + " " + str(f.get("evidence", "")) for f in facts).lower()
    seen = set()
    for ln_no, line in enumerate(draft.splitlines(), 1):
        if line.lstrip().startswith(("|", "#", ">")) or re.match(r"^\s*[-*]\s*\[?Q\d{2}", line):
            continue
        line_ids = cited_fact_ids(line)
        for sentence in SENT_SPLIT_RE.split(separate_fact_tags(line)):
            ids = cited_fact_ids(sentence)
            if unsupported_replication(sentence, count_facts, line_ids=line_ids):
                out.append({"type": "replication_unverified", "severity": "warning", "line": ln_no,
                            "message": REPLICATION_REVIEW})
            if not shared_split_facts.intersection(ids) and asserts_phrase(sentence, SHARED_SPLIT_RE):
                out.append(shared_split_finding(ln_no))
            if unsupported_evaluation_scope(sentence, scope_facts):
                out.append({"type": "evaluation_scope_unverified", "severity": "warning", "line": ln_no,
                            "message": EVALUATION_SCOPE_REVIEW})
            if (OVERCLAIM_RE.search(sentence) or ATTRIB_RE.search(sentence)) and not ids:
                out.append({"type": "unsupported_claim", "severity": "warning", "line": ln_no,
                            "message": "comparative or causal claim has no cited fact in the sentence"})
        line = CITE_RE.sub(" ", line)
        line = re.sub(r"\bF\d{3}\b", " ", line)
        line = re.sub(r"\b[CQ]\d{2}\b", " ", line)
        line = CONFIRM_RE.sub(" ", line)
        for m in ENTITY_RE.finditer(line):
            tok = m.group(0)
            if len(tok) < 3 or tok.lower() in corpus or tok.lower() in NAMES_OK:
                continue
            if re.fullmatch(r"[A-Z]{2,6}", tok) or re.search(r"\d", tok):
                if tok.lower() not in seen:
                    seen.add(tok.lower())
                    out.append({"type": "unknown_entity", "severity": "warning", "line": ln_no, "entity": tok,
                                "message": f"'{tok}' appears in no material; confirm it is not an invented name"})
    return out


NAMES_OK = {"section", "table", "figure", "appendix", "supplementary", "methods", "results", "discussion",
            "introduction", "abstract", "references", "data", "code", "gpu", "cpu", "nvidia", "intel", "amd",
            "python", "linux", "windows", "ubuntu", "cuda", "pytorch", "tensorflow", "adam", "adamw", "sgd",
            "the", "this", "that", "all", "each", "both", "step", "the", "we", "our"}


def audit(work: Path, input_dir: Path | None = None):
    from mx_tex_revision import audit_revision

    tex_audit = audit_revision(work, input_dir)
    if tex_audit is not None:
        return tex_audit
    meta = read_json(work / "case_meta.json", {}) or {}
    meta["_work"] = str(work)
    facts = read_json(work / "facts.json", []) or []
    analysis = read_json(work / "analysis.json", {}) or {}
    lang = meta.get("language", "en")
    draft_path = work / "draft.md"
    if not draft_path.exists():
        return {"status": "no-draft", "errors": 1, "warnings": 0, "findings": [
            {"type": "no_draft", "severity": "error", "message": f"{draft_path} does not exist"}]}
    draft_bytes = draft_path.read_bytes()
    draft = draft_bytes.decode("utf-8-sig", errors="replace")
    if input_dir is None:
        case_file = meta.get("case_file")
        input_dir = Path(case_file).parent if case_file else Path(default_dirs()["input"])
    by_id = {f["id"]: f for f in facts}
    original = meta.get("markdown_revision")
    independent = {fid: f for fid, f in by_id.items() if not original or f["file"] != original}
    mdp_spans = {(s.timestep_fact["id"], s.steps_fact["id"]): s for s in configured_mdp_spans(facts)}
    mdp_operands = {f["id"] for f in facts if mdp_key(f) in {"dt", "nsteps"}}
    index = material_index(meta, input_dir)
    findings = []
    numbers_checked = 0
    cited_ids = set()
    source_map = []
    conflicts = {c["name"]: c for c in analysis.get("conflicts", []) if c.get("severity") != "check"}
    locally_reported = set()

    in_question_list = False
    in_quote_table = False
    for ln_no, line in enumerate(draft.splitlines(), 1):
        if re.match(r"^\s*#{1,6}\s", line):
            in_question_list = bool(QUESTION_HEADING_RE.search(line))
            in_quote_table = bool(QUOTE_HEADING_RE.search(line))
            continue
        if in_quote_table and line.lstrip().startswith("|"):
            # the appendix revision table quotes the author draft's wrong values with their locations
            continue
        check_table_label(line, ln_no, by_id, findings)
        original_line = line
        # one plain numeric form for the whole line, so citation offsets and number spans agree
        line = normalize_numbers(line)
        if line.strip().startswith("|") and re.match(r"^\|\s*:?-{3}", line.strip()):
            continue
        if in_question_list and re.match(r"^\s*[-*]\s*\[?Q\d{2}\]?", line):
            # the question list quotes material values with their locations by design
            for cm in CITE_RE.finditer(line):
                cited_ids.update(x.strip() for x in re.split(r"[,;，]", cm.group(1)))
            continue
        if line.lstrip().startswith(">"):
            continue
        for match in CITATION_RANGE_RE.finditer(original_line):
            reference = match[0]
            label = reference if len(reference) <= 54 else reference[:51] + "…"
            findings.append({"type": "unsupported_citation_range", "severity": "warning", "line": ln_no,
                             "ref": reference, "message": f"{label} is not a citation. Put a specific fact ID "
                                                          "beside each value, such as [F012]."})
        cites_in_line = []
        for cm in CITE_RE.finditer(line):
            ids = [x.strip() for x in re.split(r"[,;，]", cm.group(1))]
            for fid in ids:
                cited_ids.add(fid)
                if fid not in by_id:
                    findings.append({"type": "unknown_citation", "severity": "error", "line": ln_no, "ref": fid,
                                     "message": f"[{fid}] is not in facts.json"})
            cites_in_line.append((cm.start(), cm.end(), ids))
        masked = mask_spans(check_versions(line, ln_no, cites_in_line, by_id, independent, findings, source_map))
        differences, ratios = explicit_differences(line, independent)
        equivalences = percentage_point_equivalences(line, differences, ratios, ln_no, findings)
        durations = explicit_mdp_durations(line, mdp_spans, mdp_operands, ln_no, findings)
        numbers_checked += len(durations) + len(equivalences)
        source_map.extend(durations.values())
        source_map.extend(equivalences.values())
        for mt, val, pct in iter_numbers(masked):
            if mt.start() in durations or mt.start() in equivalences:
                continue
            token = mt.group("num")
            if trivial(token, val, line, mt.start()):
                continue
            numbers_checked += 1
            if mt.start() in differences:
                source_map.append({"line": ln_no, "number": mt.group(0).strip(), **differences[mt.start()]})
                continue
            dec = decimals_of(token)
            # citations inside the same sentence (or table cell): after the number first, then before it
            seg_start, seg_end = claim_span(line, mt.start(), mt.end())
            in_seg = [c for c in cites_in_line if seg_start <= c[0] < seg_end]
            seg_confirm = bool(CONFIRM_RE.search(line[seg_start:seg_end]))
            near = [c for c in in_seg if c[0] >= mt.end()][:1] or [c for c in in_seg if c[1] <= mt.start()][-1:]
            near_ids = [fid for c in near for fid in c[2] if fid in by_id]
            entry = {"line": ln_no, "number": mt.group(0).strip(), "cited": near_ids}
            matched = None
            draft_match = None
            for fid in near_ids:
                for fval, fpct in fact_numbers(by_id[fid]):
                    kind = number_matches(val, pct, dec, fval, fpct)
                    if kind:
                        if fid in independent:
                            matched = (fid, kind)
                        elif draft_match is None:
                            draft_match = fid
                        break
                if matched:
                    break
            if matched:
                claim = parameter_claim(line, mt.start(), mt.end())
                matched_fact = by_id[matched[0]]
                matching_facts = [fid for fid in near_ids
                                  if fid in independent and by_id[fid]["name"] == claim
                                  and any(number_matches(val, pct, dec, fval, fpct)
                                          for fval, fpct in fact_numbers(by_id[fid]))]
                if claim and not matching_facts and matched_fact["name"] in PARAMETER_LABELS and matched_fact["name"] != claim:
                    findings.append({"type": "citation_context_mismatch", "severity": "error", "line": ln_no,
                                     "number": entry["number"], "cited": near_ids,
                                     "message": f"{claim} uses a value cited only for {matched_fact['name']}"})
                    entry.update(status="mismatch")
                    source_map.append(entry)
                    continue
                if matching_facts:
                    matched = (matching_facts[0], matched[1])
                conflict = conflicts.get(claim) if claim == by_id[matched[0]]["name"] else None
                if conflict:
                    line_ids = {fid for _, _, ids in cites_in_line for fid in ids}
                    sides = sum(bool(line_ids.intersection(v["facts"])) for v in conflict["values"])
                    marker = re.search(rf"\b{re.escape(conflict['id'])}\b", line) or CONFIRM_RE.search(line)
                    if sides == 1 and not marker:
                        findings.append({"type": "conflict_resolved_silently", "severity": "error", "line": ln_no,
                                         "ref": conflict["id"],
                                         "message": f"{claim} states one side of {conflict['id']} without a local marker"})
                        locally_reported.add(conflict["id"])
                entry.update(status="supported", fact=matched[0], match=matched[1],
                             source=f"{by_id[matched[0]]['file']}:{by_id[matched[0]]['line']}")
                source_map.append(entry)
                continue
            if draft_match:
                f = by_id[draft_match]
                entry.update(fact=draft_match, source=f"{f['file']}:{f['line']}")
                entry["status"] = author_value_status(entry, line, mt.start(), mt.end(), findings)
                source_map.append(entry)
                continue
            locs = [loc for sval, spct, loc, _ in index if number_matches(val, pct, dec, sval, spct)]
            draft_locs = [loc for loc in locs if loc.rsplit(":", 1)[0] == original]
            locs = [loc for loc in locs if loc not in draft_locs]
            fact_hits = [f["id"] for f in independent.values() for (fval, fpct) in fact_numbers(f)
                         if number_matches(val, pct, dec, fval, fpct)]
            if near_ids:
                findings.append({"type": "citation_mismatch", "severity": "error", "line": ln_no,
                                 "number": entry["number"], "cited": near_ids,
                                 "suggest": fact_hits[:3], "found_at": locs[:3],
                                 "message": f"{entry['number']} does not equal the value of {', '.join(near_ids)}"})
                entry["status"] = "mismatch"
            elif locs or fact_hits:
                findings.append({"type": "uncited", "severity": "warning", "line": ln_no, "number": entry["number"],
                                 "suggest": fact_hits[:3], "found_at": locs[:3],
                                 "message": f"{entry['number']} is in the materials but has no [F###] tag"})
                entry.update(status="found-uncited", source=(locs[:1] or [None])[0])
            elif draft_locs:
                entry["source"] = draft_locs[0]
                entry["status"] = author_value_status(entry, line, mt.start(), mt.end(), findings)
            elif seg_confirm:
                entry["status"] = "marked-for-confirmation"
                findings.append({"type": "value_in_marker", "severity": "warning", "line": ln_no,
                                 "number": entry["number"],
                                 "message": f"{entry['number']} is not in the materials but is written next to a "
                                            f"confirmation marker; keep it only if it quotes the author, else delete"})
            else:
                findings.append({"type": "unsupported", "severity": "error", "line": ln_no, "number": entry["number"],
                                 "message": f"{entry['number']} appears nowhere in the materials; remove it or mark "
                                            f"it for author confirmation"})
                entry["status"] = "unsupported"
            source_map.append(entry)

    # conflicting parameters must be marked, not silently resolved
    draft_low = draft.lower()
    for c in analysis.get("conflicts", []):
        if c.get("severity") == "check" or c["id"] in locally_reported:
            continue
        ids = {fid for v in c["values"] for fid in v["facts"]}
        mentioned = any(f"[{fid}]" in draft or re.search(rf"{fid}\b", draft) for fid in ids)
        name_words = c["name"].replace("_", " ")
        named = name_words in draft_low or c["name"] in draft_low
        marked = (c["id"] in draft) or bool(re.search(
            rf"({re.escape(name_words)}|{re.escape(c['name'])})[^\n]{{0,200}}(【材料冲突|CONFLICTING|【待作者确认|TO CONFIRM)",
            draft, re.I))
        cited_one_side = [v for v in c["values"] if any(f"[{fid}]" in draft or f"{fid}," in draft or f", {fid}" in draft
                                                         for fid in v["facts"])]
        if (mentioned or named) and not marked and len(cited_one_side) <= 1:
            findings.append({"type": "conflict_resolved_silently", "severity": "error", "ref": c["id"],
                             "message": f"{c['name']} has conflicting values in the materials "
                                        f"({' vs '.join(v['value'] for v in c['values'])}) but the draft does not "
                                        f"mark it with {L10N[lang]['conflict']} or {c['id']}"})
    findings.extend(qualitative_lint(draft, facts, meta))
    # a checklist item marked present must actually reach the draft: its value or its question marker
    by_id_all = {f["id"]: f for f in facts}
    draft_without_ranges = CITATION_RANGE_RE.sub("", draft)
    for c in analysis.get("coverage", []):
        if c.get("status") != "present" or not c.get("facts"):
            continue
        ids = [i for i in c["facts"] if i in by_id_all]
        if not ids:
            continue
        reached = any(f"[{i}]" in draft_without_ranges or re.search(r"\b" + i + r"\b", draft_without_ranges)
                      for i in ids)
        if not reached:
            qid = next((q["id"] for q in analysis.get("questions", [])
                        if q.get("ref") == f"{c['element']}.{c['item']}"), None)
            marked = bool(qid and f"[{qid}]" in draft)
            if not marked:
                findings.append({"type": "element_item_not_in_draft", "severity": "warning",
                                 "ref": f"{c['element']}.{c['item']}",
                                 "message": f"checklist item {c['element']}.{c['item']} has facts "
                                            f"({', '.join(ids[:3])}) but none is cited in the draft and no question "
                                            f"marker covers it"})
    # six elements: a heading or paragraph per element, or a confirm marker
    for element, words in ELEMENT_WORDS.items():
        if not re.search(words, draft, re.I):
            findings.append({"type": "element_missing", "severity": "warning", "ref": element,
                             "message": f"no text found for element '{element}'"})
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    supported = sum(1 for e in source_map if e.get("status") in ("supported", "derived"))
    numbers_checked = len(source_map)
    report = {
        "status": "pass" if errors == 0 else "fail",
        "draft_sha256": hashlib.sha256(draft_bytes).hexdigest(),
        "numbers_checked": numbers_checked, "numbers_supported": supported,
        "citations_used": sorted(cited_ids), "confirm_markers": len(CONFIRM_RE.findall(draft)),
        "errors": errors, "warnings": warnings, "findings": findings, "source_map": source_map,
    }
    return report


def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--input", default=None)
    args = ap.parse_args(argv)
    work = Path(args.work)
    report = audit(work, Path(args.input) if args.input else None)
    write_json(work / "audit.json", report)
    short = {k: report[k] for k in ("status", "errors", "warnings") if k in report}
    short.update(numbers_checked=report.get("numbers_checked", 0), numbers_supported=report.get("numbers_supported", 0))
    short["fix_first"] = [f"line {f.get('line', '-')}: {f['type']}: {f['message']}" +
                          (f" (suggest {', '.join(f['suggest'])})" if f.get("suggest") else "")
                          for f in report["findings"] if f["severity"] == "error"][:15]
    print(json.dumps(short, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
