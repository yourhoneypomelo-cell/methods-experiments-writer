"""Shared helpers for the methods-experiments-writer Skill. Standard library only."""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from pathlib import Path

VERSION = "1.4.15"

CJK_RE = re.compile(r"[一-鿿]")

# A number as written in prose, logs or configs: 42, -3.5, 1e-4, 1,000, 3.2%, 50k
NUMBER_RE = re.compile(
    r"(?<![\w.])"
    r"(?P<num>[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eEdD][-+]?\d+)?)"
    r"(?P<suffix>\s?%|[kKM](?![A-Za-z]))?"
)
VERSION_RE = re.compile(r"(?<![\w.])v?\d+\.\d+\.\d+(?:[.\-+][0-9A-Za-z]+)*(?![\w])")

# LaTeX/Unicode scientific notation, the forms a polishing model produces: 5\times10^{-4}, 5*10^{-4},
# 5 \cdot 10^4, 5×10⁻⁴, 3.2E−5, 90.5\%, 1\,000. Normalised before any number is compared.
SUPERSCRIPT = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
               "⁻": "-", "⁺": "+"}
SCI_LATEX_RE = re.compile(
    r"([-+]?\d+(?:\.\d+)?)\s*(?:\\times|\\cdot|×|·|\*)\s*10\s*\^\s*\{?\s*([-−+]?\d+)\s*\}?")
SCI_UNICODE_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(?:×|\\times|·)\s*10([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
SUP_SCI_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)[eEdD]\s*([-−+]?\d+)")
THIN_SPACE_RE = re.compile(r"(?<=\d)(?:\\,|\\;|\\ | | )(?=\d)")
LATEX_PCT_RE = re.compile(r"(?<=\d)\s*\\%")


def configure_cli_output():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def to_sci(m) -> str:
    base, exp = m.group(1), m.group(2).replace("−", "-")
    try:
        val = float(base) * 10 ** int(exp)
    except (ValueError, OverflowError):
        return m.group(0)
    return fmt_number(val)


def to_unicode_sci(m) -> str:
    exp = "".join(SUPERSCRIPT.get(ch, ch) for ch in m.group(2))
    try:
        val = float(m.group(1)) * 10 ** int(exp)
    except (ValueError, OverflowError):
        return m.group(0)
    return fmt_number(val)


def fmt_number(val: float) -> str:
    if val == 0:
        return "0"
    if 1e-4 <= abs(val) < 1e7 and float(val).is_integer():
        return str(int(val))
    return f"{val:.12g}"


def normalize_numbers(text: str) -> str:
    """Rewrite every numeric notation to one plain form before scanning or comparing.

    5\\times10^{-4} / 5×10⁻⁴ / 5*10^-4 -> 0.0005;  90.5\\% -> 90.5%;  1\\,000 -> 1000;  U+2212 -> '-'.
    Applies to unreferenced numbers only in scan order; it is idempotent on plain numbers.
    """
    if not text:
        return text
    text = text.replace("−", "-")
    text = THIN_SPACE_RE.sub("", text)
    text = SCI_LATEX_RE.sub(lambda m: " " + to_sci(m) + " ", text)
    text = SCI_UNICODE_RE.sub(lambda m: " " + to_unicode_sci(m) + " ", text)
    text = SUP_SCI_RE.sub(lambda m: " " + to_sci(m) + " ", text)
    text = LATEX_PCT_RE.sub("%", text)
    return text


def iter_numbers_normalized(text: str):
    """iter_numbers over the normalised text (see normalize_numbers)."""
    return iter_numbers(normalize_numbers(text))


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def write_json(path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def write_text(path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_text(path, limit_bytes: int = 8_000_000) -> str:
    """Read a text file with encoding fallbacks; returns '' for binary content."""
    raw = Path(path).read_bytes()[:limit_bytes]
    if b"\x00" in raw[:4096]:
        return ""
    for enc in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def detect_language(text: str) -> str:
    if not text:
        return "en"
    cjk = len(CJK_RE.findall(text))
    letters = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk >= max(20, letters * 0.15) else "en"


def parse_number(token: str, suffix: str | None = None):
    """Return (value, is_percent) or None."""
    t = token.replace(",", "").strip().replace("D", "E").replace("d", "e")
    try:
        value = float(t)
    except ValueError:
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    suffix = (suffix or "").strip()
    is_percent = suffix == "%"
    if suffix in ("k", "K"):
        value *= 1_000
    elif suffix == "M":
        value *= 1_000_000
    return value, is_percent


def decimals_of(token: str) -> int | None:
    t = token.replace(",", "")
    if "e" in t.lower():
        return None
    return len(t.split(".", 1)[1]) if "." in t else 0


def numbers_equal(a: float, b: float) -> bool:
    if a == b:
        return True
    scale = max(abs(a), abs(b))
    return abs(a - b) <= 1e-9 * max(scale, 1e-12) or abs(a - b) <= 1e-12


def number_matches(draft_value: float, draft_pct: bool, draft_dec, source_value: float, source_pct: bool):
    """Compare a number written in the draft with one in a source.

    Returns 'exact', 'rounded', or None. Percent forms (80% vs 0.8) are treated as equal.
    """
    candidates = [source_value]
    if draft_pct and not source_pct:
        candidates.append(source_value * 100)
    if source_pct and not draft_pct:
        candidates.append(source_value / 100)
    for cand in candidates:
        if numbers_equal(draft_value, cand):
            return "exact"
    if draft_dec is not None:
        for cand in candidates:
            if numbers_equal(round(cand, draft_dec), draft_value) and not numbers_equal(cand, draft_value):
                # Accept rounding only when the draft keeps at least two significant digits.
                if draft_value != 0 and abs(draft_value) >= 10 ** (-draft_dec) * 10:
                    return "rounded"
    return None


def iter_numbers(text: str):
    for m in NUMBER_RE.finditer(text):
        parsed = parse_number(m.group("num"), m.group("suffix"))
        if parsed is None:
            continue
        yield m, parsed[0], parsed[1]


def rel(path, root) -> str:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def log(msg: str) -> None:
    print(f"[mx] {msg}", file=sys.stderr)


def default_dirs():
    """Runtime defaults from the Harbor contract, overridable by env vars."""
    return {
        "input": os.environ.get("MX_INPUT", "/input"),
        "work": os.environ.get("MX_WORK", "/app/work"),
        "out": os.environ.get("MX_OUT", "/app/output"),
    }


L10N = {
    "zh": {
        "confirm": "【待作者确认】",
        "conflict": "【材料冲突，待作者确认】",
        "param": "参数", "value": "取值", "unit": "单位", "scope": "作用对象", "source": "来源",
        "item": "检查项", "state": "状态", "present": "已有", "missing": "缺失", "evidence": "依据",
        "question": "问题", "why": "原因",
    },
    "en": {
        "confirm": "[TO CONFIRM]",
        "conflict": "[CONFLICTING SOURCES - TO CONFIRM]",
        "param": "Parameter", "value": "Value", "unit": "Unit", "scope": "Applies to", "source": "Source",
        "item": "Item", "state": "State", "present": "present", "missing": "missing", "evidence": "Evidence",
        "question": "Question", "why": "Why",
    },
}
