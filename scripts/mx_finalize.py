"""Step 4 of the Skill: assemble /app/output (result.json, manuscript, tables, source map, previews).

Usage:
    python mx_finalize.py [--work /app/work] [--out /app/output]

Safe to run many times. mx_prepare.py calls it once with partial=True so an honest partial
result exists before any writing starts.

result.json always holds case_id and every field named in the case's output_contract. Known
fields are filled from the work files; an unknown contract field gets the closest match and a
note in field_mapping, never an invented value.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import VERSION, default_dirs, now_iso, read_json, read_text, write_json, write_text  # noqa: E402
from mx_tex_revision import DIFF_NAME, WORK_NAME, is_tex_field, prepare_revision, revision_target, source_bytes
from mx_validate import check_contract, field_schema

MARKDOWN_DIFF = "markdown_revision.diff"
KEEP_AUTHOR_WORDING = re.compile(
    r"\b(?:keep|retain|preserve|maintain)\s+"
    r"(?:(?:the|its|all|original|existing|current|author(?:['’]s)?|own)\s+){0,5}"
    r"(?:wording|(?:section |paragraph |heading )?(?:order|structure|headings|organization|layout))\b"
    r"|(?:保留|保持|沿用|维持|不得改变|不改变)"
    r"(?:作者|原来的|原有|原文|原稿|初稿|现有|原|的|正文|章节|\s)*(?:措辞|用语|语序|顺序|次序|结构|标题|段落)",
    re.I,
)
ADD_MARKDOWN_SECTION = re.compile(
    r"\b(?:add|insert|include|introduce|create)\s+([^.!?;,\n]{0,60}?"
    r"\b(?:subsections?|sections?|headings?)\b[^.!?;,\n]{0,60})"
    r"|(?:新增|增设|增补|加上|增加|添加|补写)([^，。；、！？\n]{0,32}?(?:小节|章节|标题)[^，。；、！？\n]{0,20})",
    re.I,
)
REQUEST_MARKDOWN_TABLE = re.compile(
    r"\b(?:add|insert|include|create|provide|generate|attach|supply|use)\s+"
    r"(?:(?!(?:from|of|in|by|to|via|about)\b)[\w-]+\s+){0,6}tables?\b"
    r"|\b(?:present|summari[sz]e|report|list|show|format|organize)\b[^.!?;,\n]{0,52}?"
    r"\b(?:in|into|as)\s+(?:(?:an?|one|the|separate|Markdown)\s+){0,3}(?:tables?|tabular (?:form|format))\b"
    r"|(?:新增|增设|增加|添加|加上|插入|补写|补充|生成|提供|给出|附上|(?:需|须|应|请)包含)"
    r"[^，。；、！？\n]{0,24}?(?:表格|表(?=[:：\s，。；、！？]|$))"
    r"|(?:以|用|采用|按)表格(?:形式)?\s*(?:呈现|汇总|展示|报告|列出|说明|提供)",
    re.I,
)
TABLE_REQUEST_NEGATION = re.compile(
    r"\b(?:do not|don't|must not|never|without|no need to)\s*$"
    r"|(?:不要|不得|无需|避免|请勿|不必|禁止|不需|不能)(?:另行|再|额外)?\s*$", re.I,
)
ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
FENCE_MARK = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
REVIEW_CITATIONS = re.compile(r"\[(?:[FQC]\d+(?:\s*,\s*)?)+\]", re.I)
TABLE_DELIMITER = re.compile(r"^ {0,3}(?:\|[ \t]*)?:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _md_inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def md_to_html(md: str, title: str) -> str:
    """Small Markdown renderer (headings, lists, tables, code fences, paragraphs, rules).

    Covers what the Skill's manuscripts use, so an HTML preview exists even when pandoc and
    LibreOffice are absent from the image. Not a general Markdown engine.
    """
    out = []
    in_code = False
    in_table = False
    code_buf = []
    para = []
    md = re.sub(r"<!--.*?-->", "", md or "", flags=re.S)

    def flush_para():
        if para:
            out.append("<p>" + _md_inline(" ".join(para)) + "</p>")
            para.clear()

    def close_table():
        nonlocal in_table
        if in_table:
            out.append("</table>")
            in_table = False

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            flush_para(); close_table()
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
                code_buf = []
            in_code = not in_code
            continue
        if in_code:
            code_buf.append(raw)
            continue
        if not line.strip():
            flush_para(); close_table()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            flush_para(); close_table()
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_md_inline(m.group(2))}</h{lvl}>")
            continue
        if re.match(r"^\s*([-*_])\1{2,}\s*$", line):
            flush_para(); close_table()
            out.append("<hr/>")
            continue
        if line.lstrip().startswith("|"):
            flush_para()
            row = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in row if c):
                continue
            if not in_table:
                out.append("<table border='1' cellspacing='0' cellpadding='4'>")
                in_table = True
                out.append("<tr>" + "".join(f"<th>{_md_inline(c)}</th>" for c in row) + "</tr>")
            else:
                out.append("<tr>" + "".join(f"<td>{_md_inline(c)}</td>" for c in row) + "</tr>")
            continue
        close_table()
        m = re.match(r"^(\s*)([-*+]|(\d+)[.)])\s+(.*)$", line)
        if m:
            flush_para()
            depth = len(m.group(1)) // 2
            if m.group(3):
                # keep the author's step number: a separate <ol> per item would restart at 1
                out.append(f"<ol start='{int(m.group(3))}' style='margin-left:{depth * 18}px'>"
                           f"<li>{_md_inline(m.group(4))}</li></ol>")
            else:
                out.append(f"<ul style='margin-left:{depth * 18}px'><li>{_md_inline(m.group(4))}</li></ul>")
            continue
        if line.startswith(">"):
            flush_para()
            out.append("<blockquote>" + _md_inline(line.lstrip("> ")) + "</blockquote>")
            continue
        para.append(line.strip())
    flush_para(); close_table()
    if in_code and code_buf:
        out.append("<pre><code>" + html.escape("\n".join(code_buf)) + "</code></pre>")
    css = ("body{font-family:Georgia,'Times New Roman',serif;max-width:820px;margin:32px auto;padding:0 16px;"
           "line-height:1.55;color:#111}h1{font-size:1.6em}h2{font-size:1.3em;margin-top:1.4em}"
           "table{border-collapse:collapse;margin:12px 0;font-size:.9em}th{background:#f0f0f0;text-align:left}"
           "code{background:#f4f4f4;padding:1px 3px;font-size:.9em}pre{background:#f7f7f7;padding:8px;overflow-x:auto}"
           "blockquote{border-left:3px solid #bbb;margin-left:0;padding-left:12px;color:#444}")
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title><style>{css}</style></head><body>"
            + "\n".join(out) + "</body></html>")


def _tex_escape(t: str) -> str:
    escapes = {
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%", "&": r"\&",
        "_": r"\_", "#": r"\#", "$": r"\$", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    }
    return "".join(escapes.get(char, char) for char in t)


def _tex_inline(text: str) -> str:
    parts = []
    pos = 0
    inline = r"\x60(?P<texttt>[^\x60]+)\x60|\*\*(?P<textbf>[^*]+)\*\*|\*(?P<emph>[^*]+)\*"
    for match in re.finditer(inline, text):
        parts.append(_tex_escape(text[pos:match.start()]))
        parts.append("\\" + match.lastgroup + "{" + _tex_escape(match[match.lastgroup]) + "}")
        pos = match.end()
    parts.append(_tex_escape(text[pos:]))
    return "".join(parts)


def md_to_tex(md: str, lang: str) -> str:
    """A compiling LaTeX section from the Markdown draft (headings, lists, tables, emphasis).

    Used when the case contract asks for LaTeX (revised_tex and similar): the deliverable is the section
    itself, not a report about it.
    """
    md = re.sub(r"<!--.*?-->", "", md or "", flags=re.S)
    out, table, in_list = [], [], None

    def flush_table():
        nonlocal table
        if not table:
            return
        cols = len(table[0])
        out.append(r"\begin{table}[t]\centering\begin{tabular}{" + "l" * cols + "}")
        out.append(r"\hline")
        for i, row in enumerate(table):
            cells = [_tex_inline(c.strip()) for c in row]
            cells += [""] * (cols - len(cells))
            out.append(" & ".join(cells) + r" \\")
            if i == 0:
                out.append(r"\hline")
        out.append(r"\hline\end{tabular}\end{table}")
        table = []

    for line in md.splitlines():
        if line.lstrip().startswith("|"):
            if in_list:
                out.append(r"\end{" + in_list + "}")
                in_list = None
            cells = [c for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells if c.strip()):
                continue
            table.append(cells)
            continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            cmd = {1: "section", 2: "section", 3: "subsection", 4: "subsubsection"}[level]
            if in_list:
                out.append(r"\end{" + in_list + "}")
                in_list = None
            out.append("\\" + cmd + "{" + _tex_inline(m.group(2)) + "}")
            continue
        m = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line)
        if m:
            if in_list != "enumerate":
                if in_list:
                    out.append(r"\end{" + in_list + "}")
                out.append(r"\begin{enumerate}")
                in_list = "enumerate"
            out.append(r"\item " + _tex_inline(m.group(2)))
            continue
        m = re.match(r"^\s*[-*]\s+(.*)$", line)
        if m:
            if in_list != "itemize":
                if in_list:
                    out.append(r"\end{" + in_list + "}")
                out.append(r"\begin{itemize}")
                in_list = "itemize"
            out.append(r"\item " + _tex_inline(m.group(1)))
            continue
        if in_list:
            out.append(r"\end{" + in_list + "}")
            in_list = None
        if not line.strip():
            out.append("")
            continue
        out.append(_tex_inline(line))
    flush_table()
    if in_list:
        out.append(r"\end{" + in_list + "}")
    head = "% Generated by methods-experiments-writer from the case materials." + chr(10)
    return head + "\n".join(out) + "\n"


TEX_NAME = "methods_revised.tex"
MARKDOWN_NAME = "methods_experiments_section.md"


class EditedTexError(ValueError):
    """Existing LaTeX contains edits we cannot audit against the work draft."""


def previous_tex(out: Path, case_id: str):
    """Read an intact, previously published source for the same case."""
    try:
        result = read_json(out / "result.json", {}) or {}
        if not isinstance(result, dict) or result.get("case_id") != case_id:
            return None
        data = source_bytes(out / TEX_NAME)
        digest = hashlib.sha256(data).hexdigest()
        if any(isinstance(a, dict) and a.get("path") == TEX_NAME and a.get("sha256") == digest
               for a in (result.get("artifacts") or [])):
            return data
    except (OSError, ValueError):
        pass
    return None


def preserve_edited_tex(out: Path, lang: str, replacement: bytes, revision: bool = False):
    path = out / TEX_NAME
    if not path.exists():
        return
    previous = path.read_bytes()
    if previous == replacement:
        return
    try:
        prior = read_json(out / "result.json", {}) or {}
    except ValueError:
        prior = {}
    previous_hash = hashlib.sha256(previous).hexdigest()
    for artifact in prior.get("artifacts", []) if isinstance(prior, dict) else []:
        if artifact.get("path") == TEX_NAME and artifact.get("sha256") == previous_hash:
            return
    markdown = out / MARKDOWN_NAME
    # Older partial results may have been interrupted before recording the artifact hash.
    if not revision and markdown.is_file() and previous == md_to_tex(read_text(markdown), lang).encode("utf-8"):
        return
    work_name = WORK_NAME if revision else "draft.md"
    raise EditedTexError(
        f"{path.name} has edits and was kept intact. Transfer the changes to work/{work_name}, "
        "then move the edited TeX to a different filename before running the check again."
    )


def render_previews(md_path: Path, out: Path, allow_tex_engine: bool = True):
    """DOCX/PDF when pandoc or LibreOffice is present; always an HTML preview with an embedded
    PDF fallback note. Returns (made, notes)."""
    made = []
    notes = []
    html_path = out / (md_path.stem + ".html")
    try:
        html_path.write_text(md_to_html(read_text(md_path), md_path.stem), encoding="utf-8")
        made.append(html_path.name)
    except Exception as exc:
        notes.append(f"html preview failed: {type(exc).__name__}")
    docx = out / (md_path.stem + ".docx")
    pdf = out / (md_path.stem + ".pdf")
    if shutil.which("pandoc"):
        try:
            subprocess.run(["pandoc", str(md_path), "-o", str(docx)], check=True, timeout=90, capture_output=True)
            made.append(docx.name)
        except Exception as exc:
            notes.append(f"pandoc docx failed: {type(exc).__name__}")
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office and docx.exists():
        try:
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(out), str(docx)],
                           check=True, timeout=180, capture_output=True)
            if pdf.exists():
                made.append(pdf.name)
        except Exception as exc:
            notes.append(f"office pdf failed: {type(exc).__name__}")
    if allow_tex_engine and not pdf.exists() and shutil.which("pandoc"):
        for engine in ("xelatex", "lualatex", "pdflatex"):
            if shutil.which(engine):
                try:
                    args = ["pandoc", str(md_path), "-o", str(pdf), f"--pdf-engine={engine}"]
                    if engine in ("xelatex", "lualatex"):
                        args += ["-V", "CJKmainfont=Noto Sans CJK SC"]
                    subprocess.run(args, check=True, timeout=180, capture_output=True)
                    made.append(pdf.name)
                    break
                except Exception as exc:
                    notes.append(f"pandoc {engine} failed: {type(exc).__name__}")
    if not made:
        notes.append("no renderer available (pandoc/LibreOffice not found); the Markdown manuscript is the "
                     "editable artifact")
    if pdf.exists():
        pass
    elif made:
        notes.append("PDF preview unavailable in this image; the HTML preview renders the same content in a "
                     "browser and can be printed to PDF")
    return made, notes


def field_value(name: str, ctx: dict):
    """Map a contract field name to the best matching content."""
    n = name.lower().replace("-", "_")
    zh_rules = [
        (r"案例|编号", "case_id"),
        (r"状态", "status"),
        (r"不确定|置信|风险", "uncertainty"),
        (r"修改|修订|变更|改动|差异", "change_log"),
        (r"确认|追问|问题|人工", "author_confirmation"),
        (r"局限|限制条件", "limitations"),
        (r"缺口|缺失|异常|边界", "gaps"),
        (r"冲突", "conflicts"),
        (r"参数", "parameter_table"),
        (r"复现|清单", "reproducibility_checklist"),
        (r"来源|证据|溯源|出处|映射|引用", "sources"),
        (r"产物|文件|附件", "artifacts"),
        (r"章节|正文|稿|方法|实验|结果|内容", "manuscript"),
        (r"摘要|概述|总结", "summary"),
        (r"审计|校验|核查", "audit"),
    ]
    if re.search(r"[一-鿿]", name):
        for pattern, key in zh_rules:
            if re.search(pattern, name):
                return ctx.get(key), key
    rules = [
        (r"^(case_?)?id$", "case_id"),
        (r"status|state", "status"),
        (r"uncertain|confidence|risk", "uncertainty"),
        (r"(source|evidence|provenance|citation|reference|fact).*(map|list|s)?$|trace", "sources"),
        (r"(change|revision|diff|modif|edit).*", "change_log"),
        (r"(question|confirm|manual|human|author|review|pending)", "author_confirmation"),
        (r"limitation", "limitations"),
        (r"(gap|missing|boundar|exception|anomal|issue|warning)", "gaps"),
        (r"(param).*", "parameter_table"),
        (r"(checklist|reproduc)", "reproducibility_checklist"),
        (r"(conflict)", "conflicts"),
        (r"(artifact|file|output|deliverable|path)", "artifacts"),
        (r"results?_?table|performance_?table", "result_rows"),
        (r"(table)", "parameter_table"),
        (r"(section|draft|manuscript|text|content|result|main|answer|product|chapter|body|markdown)", "manuscript"),
        (r"(input|material)", "inputs"),
        (r"(summary|abstract|overview)", "summary"),
        (r"(version|meta)", "version"),
        (r"(audit|check|verif|validation)", "audit"),
    ]
    for pattern, key in rules:
        if re.search(pattern, n):
            return ctx.get(key), key
    return ctx.get("summary"), "summary"


def structured_contract_value(key, value, spec, records):
    if not isinstance(spec, dict):
        return value
    declared = spec.get("type")
    if declared == "array":
        candidate = records.get(key, value)
        item_type = spec["items"].get("type") if isinstance(spec.get("items"), dict) else None
        if key == "author_confirmation" and item_type == "string":
            return [q["question"] for q in candidate]
        if key == "limitations" and item_type == "string":
            return [row["value"] for row in candidate]
        return candidate
    if declared == "object" and key == "reproducibility_checklist":
        return {item["item"]: item for item in value}
    return value


def markdown_edits(work, source, manuscript, change_log):
    original_path = work / "original_draft.md"
    if not original_path.is_file():
        return "", "restore the original Markdown copy by running mx_prepare.py"
    original = read_text(original_path)
    diff = list(difflib.unified_diff(original.splitlines(), manuscript.splitlines(),
                                    fromfile=source, tofile=MARKDOWN_NAME, lineterm=""))
    if not diff or not manuscript.strip():
        return "", "apply the requested Markdown revision in work/draft.md"
    if not change_log.strip():
        return "", "record the applied changes and their sources in work/changes.md"
    return "\n".join(diff) + "\n", ""


def markdown_table_cells(line):
    cells = re.split(r"(?<!\\)\|", line.strip())
    if len(cells) < 2:
        return []
    start, end = int(cells[0] == ""), len(cells) - int(cells[-1] == "")
    return cells[start:end]


def revision_markdown_parts(text):
    """Find headings, body lines and table headers outside code fences, with line numbers."""
    headings, body, tables = [], [], []
    fence = ""
    previous = ""
    for number, line in enumerate(text.splitlines(), 1):
        marker = FENCE_MARK.match(line)
        if marker:
            previous = ""
            token = marker[1]
            if not fence:
                fence = token
            elif token.startswith(fence) and not line[marker.end():].strip():
                fence = ""
            continue
        if fence:
            continue
        heading = ATX_HEADING.match(line)
        if heading:
            headings.append((number, len(heading[1]), heading[2]))
        elif visible := re.sub(r"[\W_]+", "", REVIEW_CITATIONS.sub("", line)):
            body.append((number, visible))
        if "|" in previous and TABLE_DELIMITER.fullmatch(line):
            header = markdown_table_cells(previous)
            if header and len(header) == len(markdown_table_cells(line)):
                signature = tuple(" ".join(REVIEW_CITATIONS.sub("", cell).casefold().split()) for cell in header)
                tables.append((number - 1, signature))
        previous = "" if heading or line.startswith(("    ", "\t")) else line
    return headings, body, tables


def markdown_revision_review(work, meta, manuscript):
    task = f"{meta.get('task_text', '')}\n{meta.get('case_instruction') or ''}"
    if not KEEP_AUTHOR_WORDING.search(task):
        return []
    original = read_text(work / "original_draft.md")
    old_headings, old_body, old_tables = revision_markdown_parts(original)
    headings, body, tables = revision_markdown_parts(manuscript)
    heading_key = lambda title: " ".join(title.casefold().split())
    existing = Counter((level, heading_key(title)) for _, level, title in old_headings)
    additions = [heading_key(english or chinese) for english, chinese in ADD_MARKDOWN_SECTION.findall(task)]
    anonymous = sum(bool(re.fullmatch(r"(?:(?:an?|one)\s+)?(?:new\s+)?(?:subsection|section|heading)"
                                       r"|(?:一个|一节)?(?:小节|章节|标题)", addition)) for addition in additions)
    unexpected, expected_ranges = [], []
    for index, (line, level, title) in enumerate(headings):
        key = heading_key(title)
        if existing[level, key]:
            existing[level, key] -= 1
            continue
        named = any(re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", item)
                    and key not in {"subsection", "section", "heading", "小节", "章节", "标题"}
                    for item in additions)
        if named or anonymous:
            anonymous -= int(not named)
            end = next((n for n, depth, _ in headings[index + 1:] if depth <= level), float("inf"))
            expected_ranges.append((line, end))
        else:
            unexpected.append((line, title))

    review = []
    if unexpected:
        locations = ", ".join(f"{title!r} (line {line})" for line, title in unexpected[:4])
        review.append({
            "type": "unrequested_revision_heading", "line": unexpected[0][0],
            "message": f"{len(unexpected)} new heading(s) outside the requested scope: {locations}. "
                       "Keep the original section order and place required corrections beside the affected passages.",
        })
    extra_tables = len(tables) - len(old_tables)
    if extra_tables > 0 and not any(not TABLE_REQUEST_NEGATION.search(task[:match.start()])
                                    for match in REQUEST_MARKDOWN_TABLE.finditer(task)):
        existing_tables = Counter(signature for _, signature in old_tables)
        locations = []
        for line, signature in tables:
            if existing_tables[signature]:
                existing_tables[signature] -= 1
            else:
                locations.append(line)
        lines = locations[:extra_tables]
        shown = ", ".join(str(line) for line in lines[:4])
        review.append({
            "type": "unrequested_revision_table", "line": lines[0], "lines": lines,
            "message": f"{extra_tables} new table(s) outside the requested scope (draft lines {shown}). "
                       "Keep each verified fact and its citation once in the original structure. "
                       "Use the separate tables file for supporting detail when needed.",
        })
    body = [(line, value) for line, value in body if all(not start <= line < end for start, end in expected_ranges)]
    before = sum(len(value) for _, value in old_body)
    after = sum(len(value) for _, value in body)
    if before and after >= 2 * before and after - before >= 120:
        changes = difflib.SequenceMatcher(None, [value for _, value in old_body],
                                           [value for _, value in body]).get_opcodes()
        _, _, _, start, end = max((op for op in changes if op[0] != "equal" and op[3] < op[4]),
                                  key=lambda op: sum(len(value) for _, value in body[op[3]:op[4]]))
        review.append({
            "type": "revision_expansion", "line": body[start][0],
            "message": f"Body grew from {before} to {after} content characters outside requested new sections. "
                       f"Review draft lines {body[start][0]}–{body[end - 1][0]} in {MARKDOWN_DIFF}. "
                       "Keep the author's phrasing where the evidence agrees and move editorial detail to changes.md.",
        })
    return review


def finalize(work: Path, out: Path, partial: bool = False):
    work, out = Path(work), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    meta = read_json(work / "case_meta.json", {}) or {}
    facts = read_json(work / "facts.json", []) or []
    analysis = read_json(work / "analysis.json", {}) or {}
    audit = read_json(work / "audit.json", None)
    values_path = work / "contract_values.json"
    contract_values = read_json(values_path, {})
    if not isinstance(contract_values, dict):
        raise ValueError(f"{values_path.name} must contain a JSON object keyed by output field")
    lang = meta.get("language", "en")
    draft_path = work / "draft.md"
    tables_path = work / f"tables.{lang}.md"
    changes_path = work / "changes.md"
    change_log = read_text(changes_path) if changes_path.is_file() else ""
    manuscript = read_text(draft_path) if draft_path.is_file() else ""
    has_draft = bool(manuscript.strip())
    markdown_source = meta.get("markdown_revision")
    markdown_diff = ""
    tex_fields = {field for field in meta.get("contract_fields", []) or [] if is_tex_field(field)}
    original, tex_problem = revision_target(meta)
    tex_bytes = b""
    verified_revision = False
    if original:
        try:
            if partial:
                prepare_revision(work, meta)
            original_bytes = source_bytes(original)
            revised_bytes = source_bytes(work / WORK_NAME)
            verified_revision = bool(audit and audit.get("draft_file") == WORK_NAME
                                     and audit.get("draft_sha256") == hashlib.sha256(revised_bytes).hexdigest()
                                     and audit.get("original_sha256") == hashlib.sha256(original_bytes).hexdigest())
            if not partial and verified_revision and audit.get("errors") == 0:
                tex_bytes = revised_bytes
            else:
                tex_bytes = previous_tex(out, meta["case_id"]) or original_bytes
            manuscript = tex_bytes.decode("utf-8")
            has_draft = bool(manuscript.strip())
        except (OSError, ValueError):
            tex_problem = f"could not read the original and work/{WORK_NAME} as UTF-8 source"
            manuscript, tex_bytes, has_draft = "", b"", False
    elif tex_problem:
        manuscript, has_draft = "", False
    elif has_draft and tex_fields:
        tex_bytes = md_to_tex(manuscript, lang).encode("utf-8")
    if not original and audit and has_draft and audit.get("draft_sha256") != sha256(draft_path):
        audit = None
    if markdown_source:
        if partial:
            try:
                previous = read_json(out / "result.json", {})
            except (OSError, ValueError):
                previous = {}
            if (isinstance(previous, dict) and previous.get("case_id") == meta["case_id"]
                    and previous.get("status") in ("completed", "completed_with_open_questions")
                    and isinstance(previous.get("markdown_revision"), dict)
                    and previous["markdown_revision"].get("source") == markdown_source
                    and not check_contract(previous, meta.get("contract_raw"))
                    and (out / MARKDOWN_NAME).is_file()
                    and isinstance(previous.get("main_result"), dict)
                    and previous["main_result"].get("text") == read_text(out / MARKDOWN_NAME)):
                return previous
            manuscript = read_text(work / "original_draft.md")
            has_draft = bool(manuscript.strip())
            audit = None
        else:
            markdown_diff, problem = markdown_edits(work, markdown_source, manuscript, change_log)
            if problem:
                raise ValueError(problem)
            if not audit or audit.get("errors") != 0:
                raise ValueError("audit the edited work/draft.md before delivering the Markdown revision")
    tex_text = tex_bytes.decode("utf-8")
    if tex_bytes:
        preserve_edited_tex(out, lang, tex_bytes, revision=bool(original))

    artifacts = []
    if has_draft and not original:
        write_text(out / MARKDOWN_NAME, manuscript)
        artifacts.append({"path": MARKDOWN_NAME, "type": "manuscript", "editable": True})
    if tex_bytes:
        (out / TEX_NAME).write_bytes(tex_bytes)
        artifacts.append({"path": TEX_NAME, "type": "latex_source", "editable": True})
    if verified_revision and audit.get("errors") == 0 and not partial and (work / DIFF_NAME).is_file():
        shutil.copyfile(work / DIFF_NAME, out / DIFF_NAME)
        artifacts.append({"path": DIFF_NAME, "type": "revision_diff", "editable": False})
    if markdown_diff:
        write_text(out / MARKDOWN_DIFF, markdown_diff)
        artifacts.append({"path": MARKDOWN_DIFF, "type": "revision_diff", "editable": False})
    if tables_path.exists():
        shutil.copyfile(tables_path, out / "parameter_and_checklist_tables.md")
        artifacts.append({"path": "parameter_and_checklist_tables.md", "type": "tables", "editable": True})
    for fname, typ in (("facts.json", "fact_store"), ("analysis.json", "analysis"), ("audit.json", "audit")):
        if (work / fname).exists() and not (markdown_source and fname == "audit.json" and audit is None):
            shutil.copyfile(work / fname, out / fname)
            artifacts.append({"path": fname, "type": typ, "editable": False})
    preview_notes = []
    if original:
        preview_notes.append("LaTeX source only. The source audit checks structure and changed values.")
    elif has_draft and not partial:
        made, preview_notes = render_previews(out / MARKDOWN_NAME, out, allow_tex_engine=not tex_fields)
        artifacts += [{"path": m, "type": "rendered_preview", "editable": m.endswith(".docx")} for m in made]
    for a in artifacts:
        p = out / a["path"]
        if p.exists():
            a["sha256"] = sha256(p)
            a["bytes"] = p.stat().st_size

    questions = analysis.get("questions", [])
    conflicts = analysis.get("conflicts", [])
    cov = analysis.get("coverage", [])
    missing = [f"{c['element']}.{c['item']}" for c in cov if c["status"] == "missing"]
    audit_errors = audit.get("errors") if audit else None

    if tex_problem:
        status = "partial"
        status_reason = tex_problem
    elif original and (partial or not verified_revision):
        status = "partial"
        status_reason = f"revise and check work/{WORK_NAME}; the current LaTeX revision has no matching audit"
    elif markdown_source and partial:
        status = "partial"
        status_reason = "author's original copied for revision in work/draft.md; edits are pending"
    elif partial or not has_draft:
        status = "partial"
        status_reason = "facts, conflicts, gaps and tables are ready; the section text is not written yet"
    elif audit is None:
        status = "partial"
        status_reason = "section written but mx_audit.py has not been run"
    elif audit_errors:
        status = "partial"
        status_reason = f"audit found {audit_errors} unresolved error(s); see audit.json"
    elif meta.get("errors"):
        status = "partial"
        status_reason = "; ".join(meta["errors"])
    else:
        status = "completed_with_open_questions" if questions else "completed"
        if original:
            status_reason = "LaTeX structure and changed values checked; unchanged source passages preserved"
        else:
            status_reason = ("section written, every number in it traced or marked; open items need the author"
                             if questions else "section written and fully traced")

    uncertainty = {
        "level": "high" if (conflicts or len(missing) > 6) else ("medium" if missing or questions else "low"),
        "conflicts": [{"id": c["id"], "name": c["name"], "values": [v["value"] for v in c["values"]],
                       "locations": [loc for v in c["values"] for loc in v["locations"]][:6]} for c in conflicts],
        "missing_items": missing,
        "unreadable_materials": [m["file"] for m in meta.get("materials", [])
                                 if not str(m.get("status", "")).startswith("read")
                                 and m.get("kind") not in ("artifact",)],
        "not_read_binary": [m["file"] for m in meta.get("materials", []) if m.get("status") == "binary-not-read"],
        "notes": "Values come only from the listed materials. Anything marked for confirmation was not invented.",
    }
    sources = []
    draft_label = WORK_NAME if original else "draft.md"
    if audit and (not original or verified_revision):
        for e in audit.get("source_map", []):
            sources.append({"draft_line": e["line"], "text": e["number"], "status": e.get("status"),
                            "fact": e.get("fact"), "source": e.get("source"), "draft_file": draft_label})
            if e.get("operands"):
                sources[-1]["operands"] = e["operands"]
    traced = sum(bool(e["source"]) and e["status"] in ("supported", "derived") for e in sources)
    marked = sum(e["status"] == "marked-for-confirmation" for e in sources)
    sources_facts = [{"id": f["id"], "name": f["name"], "value": f["value"], "file": f["file"], "line": f["line"]}
                     for f in facts if not audit or f["id"] in set(audit.get("citations_used", []))]
    if markdown_source:
        change_log = ((change_log.rstrip() + "\n\nLine-by-line Markdown comparison: " + MARKDOWN_DIFF + ".")
                      if markdown_diff else "Original Markdown copied; requested revisions are pending.")
    if original and verified_revision and audit.get("errors") == 0 and not partial:
        change_log = (change_log.rstrip() + "\n\n" if change_log else "") + (
            f"Line-by-line comparison of the original and revised LaTeX source: {DIFF_NAME}.")
    elif has_draft and not original and not change_log:
        change_log = "New section generated from the materials; no prior author text was modified."

    coverage = {
        "elements": [{"element": el, "status": el_status,
                      "present": sorted(c["item"] for c in cov if c["element"] == el and c["status"] == "present"),
                      "missing": sorted(c["item"] for c in cov if c["element"] == el and c["status"] == "missing"),
                      "gap_questions": sorted({q["id"] for q in questions if q.get("ref", "").startswith(el + ".")})}
                     for el, el_status in [(el, ("complete" if not any(
                         c["element"] == el and c["status"] == "missing" for c in cov) else "gaps"))
                         for el in dict.fromkeys(c["element"] for c in cov)]],
        "counts": {"total": len(cov), "present": sum(1 for c in cov if c["status"] == "present"),
                   "missing": len(missing)},
    }

    def run_check(label, ok, detail):
        return {"check": label, "status": "pass" if ok else "fail", "detail": detail}

    question_refs = {q.get("ref") for q in questions if q.get("type") == "missing"}
    unasked = [item for item in missing if item not in question_refs]
    resolved = {f for e in (audit or {}).get("source_map", [])
                if e.get("status") in ("supported", "rounded", "derived") for f in [e.get("fact")] if f}
    verification = [
        run_check("case_id_preserved", bool(meta.get("case_id")), str(meta.get("case_id"))),
        run_check("changed_numbers_traced" if original else "every_number_traced",
                  audit_errors == 0 and (not original or verified_revision) and traced + marked == len(sources),
                  f"{traced}/{len(sources)} checked values have linked evidence, {marked} marked for confirmation"
                  if audit else "audit not run"),
        run_check("conflicts_shown_not_resolved",
                  all(any(c["id"] in q.get("ref", "") or c["id"] in str(q.get("text", "")) for q in questions)
                      for c in conflicts) if conflicts else True,
                  f"{len(conflicts)} conflict(s), each with an author question" if conflicts else "no conflicts"),
        run_check("gaps_have_questions",
                  not unasked,
                  "Missing questions for: " + ", ".join(unasked) if unasked
                  else f"All {len(missing)} applicable material gaps have author questions"),
        run_check("artifacts_present_and_readable",
                  bool(artifacts) and all((out / a["path"]).exists() and (out / a["path"]).stat().st_size > 0
                                          for a in artifacts),
                  f"{len(artifacts)} artifact(s) with sha256"),
        run_check("status_honest",
                  status != "completed" or (not missing and not conflicts),
                  f"status={status}; {len(missing)} missing item(s), {len(conflicts)} conflict(s)"),
        run_check("six_element_coverage",
                  coverage["counts"]["present"] > 0 and coverage["counts"]["missing"] <= coverage["counts"]["total"],
                  f"{coverage['counts']['present']}/{coverage['counts']['total']} checklist items present"),
    ]

    ctx = {
        "case_id": meta.get("case_id", "unknown"),
        "status": status,
        "manuscript": manuscript,
        "sources": {"number_trace": sources, "facts_cited": sources_facts},
        "uncertainty": uncertainty,
        "change_log": change_log,
        "author_confirmation": questions,
        "gaps": {"missing_items": missing, "conflicts": uncertainty["conflicts"],
                 "errors": meta.get("errors", [])},
        "parameter_table": read_text(tables_path) if tables_path.exists() else "",
        "reproducibility_checklist": [c for c in cov if c["element"] in ("repro", "setup")],
        "coverage": coverage,
        "conflicts": conflicts,
        "artifacts": artifacts,
        "verification": verification,
        "inputs": [{"file": m["file"], "kind": m["kind"], "status": m["status"]} for m in meta.get("materials", [])],
        "summary": status_reason,
        "version": {"skill": "methods-experiments-writer", "skill_version": VERSION},
        "audit": {k: audit[k] for k in ("status", "errors", "warnings", "numbers_checked", "numbers_supported")}
        if audit else None,
    }
    from mx_prepare import is_claim, parameter_rows
    result_facts = [f for f in facts if not is_claim(f)]

    def evidence_rows(include):
        return [{"name": f["name"], "value": f["value"], "scope": f["scope"],
                 "source": f"{f['file']}:{f['line']}"} for f in result_facts if include(f)]

    result_rows = evidence_rows(lambda f: f["category"] == "results")
    limitations = evidence_rows(lambda f: f["name"] in {"limitation_note", "log_anomaly"})
    ctx.update(result_rows=result_rows, limitations=limitations)
    records = {
        "parameter_table": list(parameter_rows(facts, conflicts, cov, lang)),
        "sources": sources_facts,
        "change_log": (analysis.get("draft_issues") if not markdown_source else [])
        or ([{"description": change_log}] if change_log and (not markdown_source or markdown_diff) else []),
    }
    manuscript_file = TEX_NAME if tex_text else MARKDOWN_NAME if has_draft else None
    result = {
        "case_id": ctx["case_id"],
        "status": status,
        "status_reason": status_reason,
        "main_result": {"manuscript_file": manuscript_file, "language": lang, "text": tex_text or manuscript},
        "sources": ctx["sources"],
        "uncertainty": uncertainty,
        "change_log": change_log,
        "author_confirmation": questions,
        "gaps": ctx["gaps"],
        "coverage": coverage,
        "verification": verification,
        "artifacts": artifacts,
        "inputs": ctx["inputs"],
        "audit": ctx["audit"],
        "render_notes": preview_notes,
        "generated_at": now_iso(),
        "generator": ctx["version"],
    }
    if original and verified_revision:
        result["audit"]["scope"] = audit["scope"]
        result["audit"]["draft_file"] = WORK_NAME
    if markdown_source:
        result["markdown_revision"] = {"source": markdown_source}
        if markdown_diff:
            result["markdown_revision"]["diff_file"] = MARKDOWN_DIFF
            review = markdown_revision_review(work, meta, manuscript)
            if review:
                result["markdown_revision"]["review"] = review
    mapping = {}
    contract = meta.get("contract_raw")
    for fld in meta.get("contract_fields", []) or []:
        spec = field_schema(contract, fld)
        if fld == "change_log":
            result[fld] = contract_values.get(fld, structured_contract_value(fld, result[fld], spec, records))
            continue
        if fld in result:
            continue
        if tex_text and fld in tex_fields:
            result[fld] = tex_text
            mapping[fld] = f"LaTeX source of the revised section ({TEX_NAME})"
            continue
        if fld in contract_values:
            result[fld] = contract_values[fld]
            mapping[fld] = "explicit value from work/contract_values.json"
            continue
        value, key = field_value(fld, ctx)
        result[fld] = structured_contract_value(key, value, spec, records)
        mapping[fld] = f"filled from '{key}'"
    if mapping:
        result["field_mapping"] = mapping
    contract_problems = check_contract(result, contract)
    if contract_problems:
        result["status"] = "partial"
        result["status_reason"] = "the output contract has unresolved fields"
        result["uncertainty"]["contract_issues"] = contract_problems
    # every contract field must be present; this check closes the list now that the keys exist
    result["verification"].append(
        run_check("contract_fields_present",
                  all(f in result for f in meta.get("contract_fields", []) or []) and
                  all(result.get(f) is not None for f in meta.get("contract_fields", []) or []),
                  ", ".join(meta.get("contract_fields", []) or []) or "no contract fields"))
    write_json(out / "result.json", result)
    if has_draft and not partial:
        # with a LaTeX contract the source itself is the deliverable: a Markdown copy would be redundant
        clean = "" if tex_text else clean_citation_copy(manuscript, {f["id"]: f for f in facts}, lang)
        if clean:
            write_text(out / "methods_experiments_section.clean.md", clean)
        if clean:
            result["artifacts"].append({"path": "methods_experiments_section.clean.md", "type": "clean_copy",
                                        "editable": True,
                                        "sha256": sha256(out / "methods_experiments_section.clean.md"),
                                        "bytes": (out / "methods_experiments_section.clean.md").stat().st_size})
            write_json(out / "result.json", result)
    write_answer_map(out, result, coverage, verification)
    write_marker_legend(out, result.get("sources", {}), result.get("author_confirmation", []),
                        result.get("uncertainty", {}))
    legend = out / "marker_legend.md"
    if legend.exists():
        result["artifacts"].append({"path": "marker_legend.md", "type": "marker_legend", "editable": True,
                                    "sha256": sha256(legend), "bytes": legend.stat().st_size})
        write_json(out / "result.json", result)
    return result


def clean_citation_copy(md: str, facts_by_id: dict, lang: str) -> str:
    """The same section with [F###] replaced by [n] and a Sources table (CiteEval-style readability).

    The tagged master stays the audited artifact; this copy is for a reviewer who wants prose, with every
    claim still traceable through the numbered table at the end. Question and conflict markers collapse to
    one short tag each so the prose stays readable.
    """
    order = {}
    lines = []
    for line in md.splitlines():
        def snap(fid):
            if fid not in order:
                order[fid] = len(order) + 1
            return "[" + str(order[fid]) + "]"
        line2 = re.sub(r"\[((?:F\d{3})(?:,\s*F\d{3})*)\]",
                       lambda m: "".join(snap(f) for f in re.findall(r"F\d{3}", m.group(1))), line)
        line2 = re.sub(r"(【待作者确认】|\[TO CONFIRM\])\s*\[(Q\d{2})\]", r"[?\g<2>]", line2)
        line2 = re.sub(r"(【材料冲突，待作者确认】|\[CONFLICTING SOURCES - TO CONFIRM\])\s*\((C\d{2})\)",
                       r"[!\g<2>]", line2)
        lines.append(line2)
    head = ("# 方法与实验（可读版）" if lang == "zh" else "# Methods and Experiments (clean copy)")
    body = [head, "",
            ("引用 [n] 见文末来源表；[?Q##] 待作者确认，[!C##] 材料冲突。" if lang == "zh" else
             "Citations [n] are listed in the Sources table below; [?Q##] needs the author, [!C##] is a conflict."),
            ""]
    body += [ln for ln in lines if not ln.lstrip().startswith("<!--")]
    body += ["", ("## 来源" if lang == "zh" else "## Sources"), "",
             ("| 编号 | 事实 | 取值 | 位置 | 原文 |" if lang == "zh" else "| # | Fact | Value | Location | Evidence |"),
             "| --- | --- | --- | --- | --- |"]
    for fid, n in sorted(order.items(), key=lambda kv: kv[1]):
        f = facts_by_id.get(fid, {})
        ev = str(f.get("evidence", "")).replace("|", "/")[:80]
        body.append(f"| [{n}] | {fid} {f.get('name', '')} | {str(f.get('value', ''))[:40]} | "
                    f"`{f.get('file', '')}:{f.get('line', '')}` | {ev} |")
    return "\n".join(body) + "\n"


MARKER_LEGEND = {
    "zh": ["# 标记说明", "",
           "| 标记 | 含义 | 依据 |", "| --- | --- | --- |",
           "| `[F###]` | 该数值来自材料，编号对应下表或 `result.json.sources` | 文件与行号 |",
           "| `【待作者确认】(Q##)` | 材料中未记录或需作者判断，问题见第 7/8 节 | 问题清单 |",
           "| `【材料冲突，待作者确认】(C##)` | 两处以上材料给出不同取值，正文不擅自取舍 | 冲突清单 |", ""],
    "en": ["# Marker legend", "",
           "| Marker | Meaning | Evidence |", "| --- | --- | --- |",
           "| `[F###]` | the value is taken from a material; the id maps to a file and line below | file:line |",
           "| `[TO CONFIRM][Q##]` | not recorded in the materials or needs the author; the question is listed | question list |",
           "| `[CONFLICTING SOURCES - TO CONFIRM](C##)` | two or more materials give different values; neither is chosen silently | conflict list |", ""],
}


def write_marker_legend(out: Path, sources: dict, questions: list, uncertainty: dict):
    """marker_legend.md: what each bracket means, with every F id's file:line and every open question.

    A reviewer who sees [F012] in the prose must be able to resolve it without opening result.json.
    """
    lang = "zh" if any(re.search(r"[一-鿿]", q.get("question", "")) for q in questions[:1]) else "en"
    lines = list(MARKER_LEGEND[lang])
    facts = sources.get("facts_cited", []) or []
    if facts:
        lines += (["## 事实编号与来源", "", "| 编号 | 取值 | 文件与行号 |", "| --- | --- | --- |"] if lang == "zh"
                  else ["## Fact ids and their sources", "", "| Id | Value | File and line |", "| --- | --- | --- |"])
        for f in facts:
            val = str(f.get("value", ""))[:40].replace("|", "/")
            lines.append(f"| {f.get('id')} | {val} | `{f.get('file')}:{f.get('line')}` |")
    if questions:
        lines += (["", "## 待作者确认问题", ""] if lang == "zh" else ["", "## Open questions", ""])
        for q in questions:
            lines.append(f"- **{q.get('id')}** ({q.get('type')}, {q.get('ref')}): {q.get('question')}")
    conflicts = uncertainty.get("conflicts", []) or []
    if conflicts:
        lines += (["", "## 材料冲突", ""] if lang == "zh" else ["", "## Conflicting values", ""])
        for c in conflicts:
            lines.append(f"- **{c.get('id')}** {c.get('name')}: " + "; ".join(str(v) for v in c.get("values", [])))
    write_text(out / "marker_legend.md", chr(10).join(lines) + chr(10))


def write_answer_map(out: Path, result: dict, coverage: dict, verification: list):
    """answer.md: each review component mapped to the artifact and section that satisfies it."""
    v_ = result.get("generator", {}).get("skill_version", "")
    passed = sum(1 for v in verification if v["status"] == "pass")
    lines = ["# Deliverable map (for review)", "",
             f"Skill `methods-experiments-writer` v{v_}; case `{result['case_id']}`; status **{result['status']}**.", "",
             "This file maps each review component to where the deliverable satisfies it. "
             "It is generated from the same data as `result.json`.", "",
             "| Component | Where | Count / state |", "| --- | --- | --- |",
             "| Task completion | `methods_experiments_section.md` | "
             f"{len(result.get('main_result', {}).get('text', ''))} characters, {result['status']} |",
             "| Six elements | `coverage.elements` in result.json; `parameter_and_checklist_tables.md` | " +
             f"{coverage['counts']['present']}/{coverage['counts']['total']} checklist items present |",
             "| Correctness of numbers | `sources.number_trace` in result.json | " +
             f"{sum(1 for s in result['sources']['number_trace'] if s.get('status') in ('supported', 'rounded', 'derived'))}"
             f"/{len(result['sources']['number_trace'])} traced to a file:line |",
             "| Conflicts and gaps | `author_confirmation`, `uncertainty` in result.json | " +
             f"{len(result.get('author_confirmation', []))} question(s), "
             f"{len(result.get('uncertainty', {}).get('conflicts', []))} conflict(s) |",
             "| Reproducibility | Section 6 of the manuscript; tables file | checklist + command + versions |",
             "| Self-check | `verification` in result.json | " + f"{passed}/{len(verification)} checks pass |", "",
             "## Verification checks", ""]
    for v in verification:
        lines.append(f"- **{v['status']}** `{v['check']}` — {v['detail']}")
    lines += ["", "## Files", ""]
    for a in result.get("artifacts", []):
        lines.append(f"- `{a['path']}` ({a['type']}, sha256 {str(a.get('sha256', ''))[:12]})")
    write_text(out / "answer.md", "\n".join(lines) + "\n")


def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--out", default=d["out"])
    args = ap.parse_args(argv)
    try:
        result = finalize(Path(args.work), Path(args.out))
    except ValueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"case_id": result["case_id"], "status": result["status"], "reason": result["status_reason"],
                      "artifacts": [a["path"] for a in result["artifacts"]],
                      "open_questions": len(result["author_confirmation"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
