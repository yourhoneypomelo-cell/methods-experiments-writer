"""Per-format parsers. Each one adds facts with file and line to a FactStore."""
from __future__ import annotations

import csv
import io
import json
import re

from mx_common import VERSION_RE, rel
from mx_extract import (ARGPARSE_RE, BUDGET_RE, CLI_FLAG_RE, COMMAND_RE, COMMIT_RE, CPU_LINE_RE, CPU_RE, DEFAULT_RE, HW_LINE_RE, GPU_RE, KV_RE,
                        KWARG_RE, LIMIT_RE, OPT_NAME_RE, PKG_LINE_RE, PREPROC_RE, SEED_CALL_RE, STAT_RE, SYNONYMS,
                        URL_RE, canonical, scan_field_units)

METRIC_RE = re.compile(r"\b(test|val|valid|dev|eval|final|best)?[_ ]?(acc(?:uracy)?|f1|auc|loss|rmse|mae|bleu|"
                       r"rouge-?\w*|map|r2|mse|ppl|perplexity|error)\b\s*[:=]\s*([-+]?\d[\d.eE+\-]*%?)", re.I)
ANOMALY_RE = re.compile(r"\b(error|exception|traceback|nan loss|loss is nan|diverge|oom|out of memory|killed|"
                        r"failed|warning: .*deprecat)\b", re.I)
OPEN_NOTE_RE = re.compile(r"\b(TODO|TBD|FIXME|unknown|not sure|unclear|forgot)\b|待定|待确认|不确定|忘记|不清楚|\?\?\?",
                          re.I)


def flatten(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        if obj and all(not isinstance(x, (dict, list)) for x in obj):
            yield prefix, ", ".join(str(x) for x in obj)
        else:
            for i, v in enumerate(obj):
                yield from flatten(v, f"{prefix}[{i}]")
    else:
        yield prefix, obj


def find_line(lines, key_path, value):
    leaf = re.escape(re.sub(r"\[\d+\]", "", key_path).split(".")[-1])
    val = re.escape(str(value)[:40]) if not isinstance(value, bool) else (r"true" if value else r"false")
    for pat in (rf"[\"']?{leaf}[\"']?\s*[:=].*{val}", rf"[\"']?{leaf}[\"']?\s*[:=]", val):
        for i, line in enumerate(lines):
            if re.search(pat, line, re.I):
                return i + 1
    return 0


def parse_json_config(store, path, text, kind):
    try:
        data = json.loads(text)
    except Exception:
        parse_kv_lines(store, path, text, kind)
        return
    lines = text.splitlines()
    for key, value in flatten(data):
        if value is None:
            continue
        if isinstance(value, bool):
            value = str(value).lower()
        ln = find_line(lines, key, value)
        store.add(key=key, value=value, path=path, line=ln, kind=kind,
                  evidence=lines[ln - 1] if ln else f"{key}: {value}")


def parse_yaml_like(store, path, text, kind):
    """Indentation-aware reader for YAML, TOML and INI that keeps line numbers."""
    stack = []
    section = path.name.lower() if path.suffix == "" and path.name.isupper() else ""
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("#", ";", "//")) or not line.strip():
            continue
        body_line = re.sub(r"\s+[#;].*$", "", line).rstrip()
        sm = re.match(r"^\s*\[+([^\]]+)\]+\s*$", body_line)
        if sm:
            section = sm.group(1).strip()
            stack = []
            continue
        indent = len(body_line) - len(body_line.lstrip())
        body = body_line.strip()
        if body.startswith("- "):
            body = body[2:]
            indent += 2
        m = re.match(r"^[\"']?([^:=\"']+?)[\"']?\s*(?::|=)\s*(.*)$", body)
        if not m:
            continue
        key, val = m.group(1).strip(), m.group(2).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full = ".".join(([section] if section else []) + [s[1] for s in stack] + [key])
        if val in ("", "|", ">", "{", "["):
            stack.append((indent, key))
            continue
        val = val.strip().rstrip(",")
        if val.startswith("[") and val.endswith("]"):
            val = val[1:-1]
        store.add(key=full, value=val, path=path, line=i, kind=kind, evidence=line)


LOG_PREFIX_RE = re.compile(
    r"^\s*(?:\[?\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\]?\s*)?"
    r"(?:\[?(?:INFO|DEBUG|WARNING|WARN|ERROR|CRITICAL|TRACE)\]?\s*[:\-]?\s*)?"
    r"(?:\[?[\w.]+\]?\s*[:\-]\s+(?=\w+\s*[:=]))?")
SIZE_RE = re.compile(
    r"(?<![\w.=:,])(?P<n>\d+(?:,\d{3})*)(?![\d.,])\s*"
    r"(?P<label>training|train|validation|valid|val|dev|testing|test|samples?|examples?|images?|sentences?|"
    r"documents?|records?|reviews?|条|个样本|张|篇)"
    r"(?![A-Za-z_=:])(?:\s*(?:samples?|examples?|样本|数据))?", re.I)
RATIO_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)(?:\s*[:：]\s*(\d+(?:\.\d+)?))?")
TOTAL_RE = re.compile(r"(?:共|总计|合计|total(?: of)?|in total)\s*(\d[\d,]*)\s*(?:条|个|张|篇|samples?|examples?|"
                      r"records?|reviews?|images?)?", re.I)


DB_ID_RE = re.compile(r"\b(?:mp-\d+|mvc-\d+|oqmd-?\d+|ICSD[ #:-]*\d+|COD[ #:-]*\d{7}|PDB[ :]*\w{4}|"
                      r"CHEMBL\d+|PubChem[ CID:]*\d+|zenodo\.\d+|doi:\S+|arXiv:\d{4}\.\d{4,5})\b", re.I)
EMBEDDED_CMD_RE = re.compile(r"(?:job|command|cmd|running|launch(?:ed|ing)?|exec(?:uting)?)\s*[:=]?\s*"
                             r"((?:mpirun|srun|python3?|torchrun|bash|lmp|gmx|vasp\S*)\b.*)$", re.I)
STEP_LINE_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)、]|[（(]\d+[)）])\s+(.+)$")
QUANTITY_RE = re.compile(
    r"(?P<label>[^\d\n]{0,16}?)(?P<num>(?<![\w.\-/])\d+(?:\.\d+)?)\s*"
    r"(?P<unit>kg\s?cm-?2|N\s?mm-?2|mV/s|V/s|mA/cm2|mA\s?cm-2|mA|μA|uA|mV|V|M|mM|mol/L|wt%|vol%|%|mg/mL|mg|μg|ug|g|kg|μL|uL|mL|L|"
    r"℃|°C|K|h|min|s|ms|rpm|nm|μm|um|mm|cm2|cm|MPa|kPa|Pa|bar|atm|W|kW|Hz|kHz|MHz|eV|meV|"
    r"fs|ps|ns|Å|小时|分钟|秒)(?![A-Za-z])")
LABEL_WORDS = [  # (label pattern, canonical name, unit kinds it applies to; empty = any)
    (r"扫速|scan\s*rate", "scan_rate", ()), (r"i\s*R\s*(补偿|compensation)|R compensation", "ir_compensation", ()),
    (r"水热温度|水热|hydrothermal", "hydrothermal_temperature", ("temperature",)),
    (r"水热|hydrothermal", "hydrothermal_time", ("duration",)),
    (r"干燥", "drying_condition", ()),
    (r"电极面积|electrode\s*area", "electrode_area", ()),
    (r"退火|anneal", "annealing_temperature", ("temperature",)),
    (r"煅烧|calcin", "calcination_temperature", ("temperature",)),
    (r"扫描范围|potential window", "potential_window", ()),
]
LABEL_SCOPE = {"scan_rate": "", "ir_compensation": "", "hydrothermal_temperature": "", "electrode_area": "",
               "hydrothermal_time": "",
               "annealing_temperature": "", "calcination_temperature": ""}
UNIT_NAMES = {"mv/s": "scan_rate", "v/s": "scan_rate", "℃": "temperature", "°c": "temperature", "k": "temperature",
              "h": "duration", "min": "duration", "s": "duration", "小时": "duration", "分钟": "duration", "秒": "duration",
              "m": "concentration", "mm": "length_or_conc", "mol/l": "concentration", "wt%": "mass_fraction",
              "mg": "mass", "g": "mass", "μg": "mass", "ug": "mass", "kg": "mass", "μl": "volume", "ul": "volume",
              "ml": "volume", "l": "volume", "rpm": "speed", "%": "percent", "ev": "energy", "mev": "energy",
              "fs": "timestep", "ps": "time", "ns": "time", "mpa": "pressure", "kpa": "pressure", "pa": "pressure",
              "bar": "pressure", "atm": "pressure", "nm": "length", "μm": "length", "um": "length", "cm": "length",
              "cm2": "area", "mv": "potential", "v": "potential", "ma": "current", "μa": "current", "ua": "current"}
LOG_KV_RE = re.compile(r"(?<![\w.])([A-Za-z_][\w.\-]{0,40})\s*[=:]\s*([^\s,;|]+)")


def strip_log_prefix(line: str) -> str:
    return LOG_PREFIX_RE.sub("", line, count=1)


def parse_kv_lines(store, path, text, kind, method="parsed"):
    for i, raw in enumerate(text.splitlines(), 1):
        if len(raw) > 600:
            continue
        line = strip_log_prefix(raw) if kind == "log" else raw.lstrip(" -*>\t")
        em = EMBEDDED_CMD_RE.search(line)
        if em and not COMMAND_RE.match(line):
            line = em.group(1)
        cm = COMMAND_RE.match(line) or re.match(r"^\s*(?:command|cmd|run|运行命令|命令)\s*[:=：]\s*`?(.+?)`?\s*$",
                                                line, re.I)
        if cm:
            cmd = cm.group(1).strip().strip("`")
            if COMMAND_RE.match(cmd) or cm.re is COMMAND_RE:
                store.add(key="command", value=cmd, path=path, line=i, kind=kind, evidence=raw, name="command",
                          scope="", category="repro", method=method)
        for m in CLI_FLAG_RE.finditer(line):
            store.add(key=m.group(1).replace("-", "_"), value=m.group(2), path=path, line=i, kind=kind,
                      evidence=raw, method=method, scope="cli")
        if cm:
            continue
        if kind == "log":
            dm_keys = re.match(r"^\s*(device|gpu|hardware|host|platform)\s*[:=]", line, re.I)
            for m in LOG_KV_RE.finditer(line):
                if dm_keys and m.start() == dm_keys.start(1):
                    continue
                if re.fullmatch(r"cuda|gpu|device|npu|xpu|mps", m.group(1), re.I) and m.group(2).isdigit():
                    continue  # device index such as cuda:0, not a version or a count
                store.add(key=m.group(1), value=m.group(2), path=path, line=i, kind=kind, evidence=raw,
                          method=method)
            dm = re.match(r"^\s*(device|gpu|hardware|host|platform)\s*[:=]\s*(.+?)\s*$", line, re.I)
            if dm:
                store.add(key=dm.group(1), value=dm.group(2), path=path, line=i, kind=kind, evidence=raw,
                          method=method)
            scan_sizes(store, path, raw, i, kind, method)
            continue
        for m in KV_RE.finditer(line):
            key = m.group("key").strip()
            if re.match(r"^(https?|ftp)$", key, re.I) or len(key.split()) > 4:
                continue
            val = m.group("val").strip()
            name, _ = canonical(key)
            # free prose after a colon is a note, not a value; keep only its first token for identifiers
            if kind in ("notes", "draft", "pdf") and name not in SYNONYMS.values() and len(val.split()) > 2:
                continue  # "Handwritten documents: OCR quality is poor" is a remark, not a setting
            if kind in ("notes", "draft", "pdf") and (len(val) > 40 or re.search(r"[，。；]", val)):
                if name == "dataset":
                    first = re.split(r"[\s，,；;。(（]", val, maxsplit=1)[0]
                    store.add(key=key, value=first, path=path, line=i, kind=kind, evidence=raw, method=method)
                elif name in ("baseline", "metric", "model"):
                    store.add(key=key, value=val[:180], path=path, line=i, kind=kind, evidence=raw, method=method,
                              name=name, scope="notes", category="controls")
                continue
            store.add(key=key, value=val, path=path, line=i, kind=kind, evidence=raw, method=method)
        scan_sizes(store, path, raw, i, kind, method)


DOTTED_RE = re.compile(r"^\s{0,4}(?P<label>[A-Za-z一-鿿][^.]{2,90}?)\s*\.{3,}\s*(?P<value>[\d,]+(?:\.\d+)?%?)\s*$")


def scan_dotted_leader(store, path, line, i, kind, method):
    """'Inpatient encounters, 2018-01-01 to 2023-12-31 ..... 2,406' - a report/list-of-figures line.

    The label decides the fact: cohorts and counts become num_samples with the label as scope, anything
    with a unit word becomes that quantity; a bare number is kept as a count so the section can cite it.
    """
    m = DOTTED_RE.match(line)
    if not m:
        return
    label = re.sub(r"\s+", " ", m.group("label")).strip(" .:")
    val = m.group("value").replace(",", "")
    low = label.lower()
    if re.search(r"encounter|patients?|cohort|admission|sample|record|case|participant|subject|plot|"
                 r"细胞|样本|病例|患者|入院", low):
        store.add(key="count", value=val, path=path, line=i, kind=kind, evidence=line, name="num_samples",
                  scope="cohort" if re.search(r"cohort|analytic|final", low) else "total", category="data",
                  method=method)
    elif re.search(r"readmission|outcome|event|excluded|death|missing", low):
        store.add(key="count", value=val, path=path, line=i, kind=kind, evidence=line, name="event_count",
                  scope=label[:40], category="results", method=method)
    elif re.match(r"^\d+(\.\d+)?%$", m.group("value")):
        store.add(key="percent", value=m.group("value"), path=path, line=i, kind=kind, evidence=line,
                  name="percent", scope=label[:40], category="results", method=method)
    else:
        store.add(key="figure_value", value=val, path=path, line=i, kind=kind, evidence=line,
                  name="reported_count", scope=label[:40], category="data", method=method)


def scan_sizes(store, path, line, i, kind, method):
    for m in SIZE_RE.finditer(line):
        label = m.group("label").lower()
        scope = {"training": "train", "valid": "val", "validation": "val", "dev": "val", "testing": "test"}.get(
            label, label if label in ("train", "val", "test") else "total")
        store.add(key=f"{scope}_samples", value=m.group("n").replace(",", ""), path=path, line=i, kind=kind,
                  evidence=line, name="num_samples", scope=scope, category="data", method=method)
    for m in TOTAL_RE.finditer(line):
        store.add(key="total_samples", value=m.group(1).replace(",", ""), path=path, line=i, kind=kind,
                  evidence=line, name="num_samples", scope="total", category="data", method=method)
    if re.search(r"划分|split|ratio|比例", line, re.I):
        for m in RATIO_RE.finditer(line):
            parts = [p for p in m.groups() if p]
            if len(parts) >= 2 and not re.search(r"\d{1,2}:\d{2}:\d{2}", line[max(0, m.start() - 3):m.end() + 3]):
                store.add(key="split_ratio", value=":".join(parts), path=path, line=i, kind=kind, evidence=line,
                          name="split_ratio", scope="", category="data", method=method)


SOFT_VERSION_RE = re.compile(
    r"\b(python|torch|pytorch|cuda|cudnn|tensorflow|jax|numpy|scipy|sklearn|scikit-learn|transformers|vasp|"
    r"lammps|gromacs|gaussian|cp2k|quantum espresso|qe|ase|pymatgen|openmm|amber|namd|orca|deepmd-kit|deepmd|"
    r"rdkit|julia|matlab|r|gcc|nvcc|driver|softmax pro|softmax|graphpad prism|graphpad|imagej|origin|excel|"
    r"flowjo|cytation|spectramax|neware|autolab|tesseract|snakemake|nextflow|multiqc|fastp|cell ranger|"
    r"cellranger|scanpy|seurat|deseq2|salmon|kallisto|star|subread)(?:\s+[A-Za-z][\w\-]*)?\s*"
    r"(?:version|ver\.?|v)?\s*[:=]?\s*v?(\d+(?:\.\d+){1,3}[\w.\-+]*)", re.I)

REVERSE_SIZE_RE = re.compile(r"\b(train(?:ing)?|val(?:id(?:ation)?)?|dev|test(?:ing)?)\s*(?:samples?|examples?|"
                             r"set|size|images?)?\s*[:=]?\s*(\d+(?:,\d{3})*)(?![\d.])", re.I)


def scan_common(store, path, line, i, kind, method):
    for m in SOFT_VERSION_RE.finditer(line):
        soft = m.group(1).lower()
        if line[m.end(1):m.end(1) + 1] == ":" or "." not in m.group(2):
            continue  # "cuda:0" is a device index, "torch 2" is not a version
        if kind == "code" and not line.lstrip().startswith("#"):
            break
        name, _ = canonical(soft)
        if not name.endswith("_version"):
            name = "package_version"
        store.add(key=f"{soft}_version", value=m.group(2), path=path, line=i, kind=kind, evidence=line,
                  name=name, scope=soft if name == "package_version" else "", category="setup", method=method)
    if kind in ("log", "notes", "draft"):
        for m in REVERSE_SIZE_RE.finditer(line):
            lab = m.group(1).lower()
            scope = "train" if lab.startswith("train") else ("test" if lab.startswith("test") else "val")
            store.add(key=f"{scope}_samples", value=m.group(2).replace(",", ""), path=path, line=i, kind=kind,
                      evidence=line, name="num_samples", scope=scope, category="data", method=method)
    scan_field_units(store, path, line, i, kind, method)
    for g in GPU_RE.findall(line):
        store.add(key="gpu", value=g, path=path, line=i, kind=kind, evidence=line, name="gpu", scope="",
                  category="setup", method=method)
    for c in COMMIT_RE.findall(line):
        store.add(key="commit", value=c, path=path, line=i, kind=kind, evidence=line, name="code_version",
                  scope="", category="repro", method=method)
    scan_exclusions(store, path, line, i, kind)
    if kind in ("code", "config", "notes", "environment"):
        scan_model_name(store, path, line, i, kind, method)
    if kind in ("code", "config", "notes", "log", "environment"):
        scan_reference_release(store, path, line, i, kind, method)
    if kind in ("notes", "log", "draft", "other", "text"):
        scan_dotted_leader(store, path, line, i, kind, method)
    if kind in ("log", "notes", "environment", "draft"):
        cl = CPU_LINE_RE.match(line) or HW_LINE_RE.match(line)
        if cl:
            store.add(key="hardware", value=cl.group(1).strip()[:120], path=path, line=i, kind=kind,
                      evidence=line, name="hardware", scope="", category="setup", method=method)
        elif not re.search(r"gpu|cuda", line, re.I) and "Installed" not in line:
            for m in CPU_RE.finditer(line):
                cpu = m.group(0).strip(" :;,")
                if len(cpu) >= 8:
                    store.add(key="cpu", value=cpu, path=path, line=i, kind=kind, evidence=line, name="hardware",
                              scope="cpu", category="setup", method=method)
    if kind == "code":
        cm = COMMAND_RE.match(line.strip().strip("`"))
        if cm and not line.lstrip().startswith(("import", "from")):
            store.add(key="command", value=cm.group(1).strip().strip("`"), path=path, line=i, kind=kind,
                      evidence=line, name="command", scope="", category="repro", method=method)


def parse_log(store, path, text):
    lines = text.splitlines()
    parse_kv_lines(store, path, text, "log")
    final = {}
    for i, line in enumerate(lines, 1):
        scan_common(store, path, line, i, "log", "parsed")
        if ANOMALY_RE.search(line):
            store.add(key="log_anomaly", value=line.strip()[:160], path=path, line=i, kind="log", evidence=line,
                      name="log_anomaly", scope="", category="anomaly")
        for m in METRIC_RE.finditer(line):
            name = ((m.group(1) or "") + "_" + m.group(2)).strip("_ ").lower().replace(" ", "_")
            final[name] = (i, m.group(3), line)
    have = {(f["line"], f["value"]) for f in store.facts if f["file"] == rel(path, store.root)}
    for name, (i, val, line) in final.items():
        if (i, val) in have:
            continue
        store.add(key=name, value=val, path=path, line=i, kind="log", evidence=line, name=f"last_{name}", scope="",
                  category="results", method="last-in-log")


BASE_SOURCE_RE = re.compile(r"^\s*(?:_base_|base|inherit[s]?[_f]rom)\s*[:=]\s*[\"']?([^\"'#]+)")
BASE_DS_RE = re.compile(r"^\s*data_root\s*[:=]\s*[\"']?(.+?)[\"']?\s*$")


def scan_exclusions(store, path, line, i, kind):
    """A sample/subject/participant dropped from the analysis must reach the section as a stated fact.

    Recognised wordings: 'excluded', 'failed QC', 'dropped', 'removed', 'discarded', '剔除', '排除',
    and code that filters a data frame by sample name. The verb plus the nearest sample-like token is
    stored as name='exclusion' so the renderer lists it and the checklist can see it.
    """
    if not re.search(r"exclud|fail(?:ed)?\s*qc|dropped|discard|removed from|剔除|排除|筛除|excluded from",
                     line, re.I):
        return
    sample = re.search(r"\b([A-Za-z][\w-]*[_-]\d+|[A-Za-z]+_[A-Za-z]+)\b", line)
    if not sample:
        return
    store.add(key="exclusion", value=line.strip().lstrip("#-* ")[:200], path=path, line=i, kind=kind,
              evidence=line, name="exclusion", scope=sample.group(1), category="data", method="exclusion-note")


def parse_notebook(store, path, text):
    """A notebook's markdown cells are the author's plan; code cells and saved outputs are what ran.

    Values in a "Planned parameters" markdown cell are recorded as claims (name `notebook_plan`) and a
    code/output value that differs from them is reported as plan-versus-run; outputs report observed
    counts (AnnData shape, filtered-out messages) as measured facts.
    """
    import json as _json
    try:
        nb = _json.loads((path.read_text(encoding="utf-8", errors="replace")))
    except Exception:
        parse_code(store, path, text)
        return
    plan_rx = re.compile(r"^\s*(?:[-*]\s*)?([A-Za-z_][\w.]*)\s*[:=]\s*([^\s,;]+)", re.M)
    planned = []
    ln = 0
    for cell in nb.get("cells", []):
        src = cell.get("source", [])
        src = "".join(src) if isinstance(src, list) else str(src)
        lines = src.splitlines()
        if cell.get("cell_type") == "markdown":
            if re.search(r"plan|planned|计划|first pass|draft|default", src, re.I):
                for k, line in enumerate(lines, 1):
                    m = plan_rx.match(line)
                    if m:
                        planned.append((m.group(1), m.group(2), ln + k))
                        store.add(key=f"plan_{m.group(1)}", value=m.group(2), path=path, line=ln + k,
                                  kind="draft", evidence=line, name="notebook_plan",
                                  scope=m.group(1), category="parameters", method="notebook-plan")
        elif cell.get("cell_type") == "code":
            parse_code(store, path, src, line_offset=ln)
            for k, line in enumerate(lines, 1):
                for m in re.finditer(r"(\w+)\s*=\s*(\d+)\b(?!\s*[.)])", line):
                    if m.group(1) in ("min_genes", "min_cells", "n_top_genes", "n_pcs", "n_neighbors",
                                      "resolution", "random_state", "max_cells", "n_comps"):
                        store.add(key=m.group(1), value=m.group(2), path=path, line=ln + k, kind="code",
                                  evidence=line, scope="notebook-code", category="parameters",
                                  method="code-literal")
        for out in cell.get("outputs", []):
            txt = out.get("text") or out.get("data", {}).get("text/plain", [])
            txt = "".join(txt) if isinstance(txt, list) else str(txt)
            for k, line in enumerate(txt.splitlines(), 1):
                m = re.search(r"totaled\s+(\d+)\s+cells?.*?(\d+)\s+genes", line)
                if m:
                    store.add(key="cell_count", value=m.group(1), path=path, line=ln + k, kind="code",
                              evidence=line, name="num_samples", scope="cells", category="data",
                              method="stored-output")
                    store.add(key="gene_count", value=m.group(2), path=path, line=ln + k, kind="code",
                              evidence=line, name="num_features", scope="genes", category="data",
                              method="stored-output")
                m = re.search(r"n_obs\s*[×x]\s*n_vars\s*=\s*(\d+)\s*[×x]\s*(\d+)", line)
                if m:
                    store.add(key="cell_count", value=m.group(1), path=path, line=ln + k, kind="code",
                              evidence=line, name="num_samples", scope="cells", category="data",
                              method="stored-output")
                    store.add(key="gene_count", value=m.group(2), path=path, line=ln + k, kind="code",
                              evidence=line, name="num_features", scope="genes", category="data",
                              method="stored-output")
                m = re.search(r"filtered out (\d+) cells", line)
                if m:
                    store.add(key="filtered_cells", value=m.group(1), path=path, line=ln + k, kind="code",
                              evidence=line, name="filtered_out", scope="cells", category="data",
                              method="stored-output")
                m = re.search(r"filtered out (\d+) genes", line)
                if m:
                    store.add(key="filtered_genes", value=m.group(1), path=path, line=ln + k, kind="code",
                              evidence=line, name="filtered_out", scope="genes", category="data",
                              method="stored-output")
                for pm in re.finditer(r"(\d+)\s+clusters?\b.*", line):
                    store.add(key="clusters", value=pm.group(1), path=path, line=ln + k, kind="code",
                              evidence=line, name="cluster_count", scope="leiden", category="results",
                              method="stored-output")
        ln += len(lines) + 1 + sum(len(("".join(o.get("text") or o.get("data", {}).get("text/plain", []))
                                          if isinstance(o.get("text") or o.get("data", {}).get("text/plain", []), list)
                                          else str(o.get("text") or o.get("data", {}).get("text/plain", ""))).splitlines())
                                   for o in cell.get("outputs", []))
    for name, val, at in planned:
        for f in store.facts:
            if f.get("file") != rel(path, store.root):
                continue
            if re.search(rf"\b{re.escape(name)}\b\s*[=(]|\b{re.escape(name)}\b\s*$", f.get("evidence") or "") and f["name"] != "notebook_plan" and norm_lite(f["value"]) != norm_lite(val):
                store.add(key="notebook_plan_conflict", value=f"{name}={val} (plan, line {at}) vs {f['value']} (code)",
                          path=path, line=f["line"], kind="code", evidence=f["evidence"],
                          name="plan_vs_code", scope=name, category="anomaly", method="plan-check")


def norm_lite(v):
    s = str(v).strip().lower().rstrip("%")
    try:
        return str(float(s))
    except ValueError:
        return s


MODEL_NAME_RX = re.compile(r"\b(XGBoost|XGBClassifier|XGBRegressor|LightGBM|LGBMClassifier|CatBoost|"
                            r"RandomForest\w*|GradientBoosting\w*|LogisticRegression|SVM|SVC|Ridge|Lasso|"
                            r"ResNet-?\d*|ViT-?\w*|BERT\w*|RoBERTa\w*|T5|GPT-?\w*|LLaMA\w*|Qwen\w*|"
                            r"nnU-?Net|U-?Net|YOLO\w*|Mask R-CNN|Faster R-CNN|DimeNet\+\+|SchNet|MolGNN|"
                            r"GCN|GAT|MPNN|Transformer\w*|Seq2Seq|CRF|BiLSTM|TextCNN|CNN|LSTM)\b")


REF_RELEASE_RE = re.compile(r"\b(?:GRCh\d+|hg\d+|mm\d+|TAIR\d+|Rnor\w*|WBcel\w*)\.(\d+)\b")


def scan_reference_release(store, path, line, i, kind, method):
    """Homo_sapiens.GRCh38.104.gtf and GRCh38.104 clip names embed the annotation release (104)."""
    for m in REF_RELEASE_RE.finditer(line):
        store.add(key="annotation_release", value=m.group(1), path=path, line=i, kind=kind, evidence=line,
                  name="dataset_version", scope=m.group(0), category="data", method=method)


def scan_model_name(store, path, line, i, kind, method):
    m = MODEL_NAME_RX.search(line)
    if not m:
        return
    store.add(key="model", value=m.group(1), path=path, line=i, kind=kind, evidence=line, name="model",
              scope="", category="controls", method=method)


def parse_code(store, path, text, line_offset=0):
    base = None
    pending: list = []
    in_command = False
    for i0, line in enumerate(text.splitlines(), 1):
        i = i0 + line_offset
        # a shell command continued with a trailing backslash: the flags on the next lines are its flags
        if line.strip().endswith("\\"):
            in_command = True
        elif in_command and not line.lstrip().startswith("--"):
            in_command = False
        if len(line) > 400 or line.lstrip().startswith("#") and "seed" not in line.lower():
            continue
        bm = BASE_SOURCE_RE.match(line)
        if bm and path.suffix.lower() in (".py", ".yaml", ".yml", ".json"):
            base = bm.group(1).strip()
            store.add(key="config_base", value=base, path=path, line=i, kind="code", evidence=line,
                      name="config_base", scope="", category="repro", method="base-inherit")
            continue
        dm = BASE_DS_RE.match(line)
        if dm and path.suffix.lower() in (".py", ".yaml", ".yml"):
            root = dm.group(1).strip()
            store.add(key="data_root", value=f"{root}/val2017" if "coco" in root.lower() else root,
                      path=path, line=i, kind="code", evidence=line, name="data_source", scope="",
                      category="data", method="literal")
            continue
        am = ARGPARSE_RE.search(line)
        if am:
            dm = DEFAULT_RE.search(am.group("rest"))
            if dm:
                store.add(key=am.group(1).replace("-", "_"), value=dm.group(1), path=path, line=i, kind="code",
                          evidence=line, method="argparse-default")
            continue
        for m in SEED_CALL_RE.finditer(line):
            store.add(key="seed", value=m.group(1), path=path, line=i, kind="code", evidence=line, name="seed",
                      scope="code", category="setup", method="seed-call")
        for m in OPT_NAME_RE.finditer(line):
            if "import" not in line:
                store.add(key="optimizer", value=m.group(1), path=path, line=i, kind="code", evidence=line,
                          name="optimizer", scope="code", category="parameters", method="literal")
        for m in KWARG_RE.finditer(line):
            name, _ = canonical(m.group(1))
            if name in SYNONYMS.values() and name not in {"dataset", "model", "version", "size", "device"}:
                store.add(key=m.group(1), value=m.group(2), path=path, line=i, kind="code", evidence=line,
                          method="literal")
        um = re.match(r"^\s*([A-Z][A-Z0-9_]{1,40})\s*=\s*([-+]?\d[\d_.eE+\-]*|\"[^\"]*\"|'[^']*')\s*(?:#.*)?$", line)
        if um:
            store.add(key=um.group(1), value=um.group(2), path=path, line=i, kind="code", evidence=line,
                      method="constant")
        for u in URL_RE.findall(line):
            store.add(key="data_source", value=u, path=path, line=i, kind="code", evidence=line,
                      name="data_source", scope="", category="data", method="literal")
        # command lines in shell scripts and code: their flags are the values actually used
        if (COMMAND_RE.match(line.strip()) or (in_command and line.lstrip().startswith("--"))) and                 not line.lstrip().startswith(("import", "from", "#")):
            for fm in CLI_FLAG_RE.finditer(line):
                if "$" in fm.group(2):
                    continue
                store.add(key=fm.group(1).replace("-", "_"), value=fm.group(2), path=path, line=i, kind="code",
                          evidence=line, scope="cli", method="cli-flag")
        scan_common(store, path, line, i, "code", "literal")


def parse_environment(store, path, text):
    for i, line in enumerate(text.splitlines(), 1):
        m = PKG_LINE_RE.match(line)
        if m and m.group(2) != "@":
            pkg = m.group(1).lower()
            name, _ = canonical(pkg)
            if not name.endswith("_version"):
                name = "package_version"
            value = m.group(3) if m.group(2) in ("==", "=") else f"{m.group(2)}{m.group(3)}"
            store.add(key=pkg, value=value, path=path, line=i, kind="environment", evidence=line, name=name,
                      scope=pkg, category="setup")
            continue
        pm = re.match(r"^\s*-?\s*python\s*([=<>~]=?)\s*([\d.]+)", line, re.I)
        if pm:
            store.add(key="python", value=pm.group(2), path=path, line=i, kind="environment", evidence=line,
                      name="python_version", scope="", category="setup")
        fm = re.match(r"^\s*FROM\s+(\S+)", line)
        if fm:
            store.add(key="base_image", value=fm.group(1), path=path, line=i, kind="environment", evidence=line,
                      name="base_image", scope="", category="setup")
    store.add(key="environment_file", value=rel(path, store.root), path=path, line=1, kind="environment",
              evidence=path.name, name="environment_file", scope="", category="repro", method="file-present")


def j_metric_header(header):
    return any(re.search(r"acc|f1|auc|loss|rmse|mae|bleu|rouge|map|r2|mse|ppl|error|score|precision|recall", h, re.I)
               for h in header[1:])


def parse_table(store, path, text):
    name = path.name.lower()
    delim = "\t" if (name.endswith(".tsv") or name.endswith(".tsv.txt")) else ","
    # leading comment lines ("# Initial rates exported from SoftMax Pro 7.1.2") carry software versions
    for i, line in enumerate(text.splitlines()[:20], 1):
        if line.lstrip().startswith("#"):
            scan_common(store, path, line, i, "table", "header-note")
    try:
        rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim)]
    except Exception:
        return
    if not rows:
        return
    if len(rows[0]) < 2:
        # whitespace-aligned columns (a FITS-header dump or a printed table): split on runs of 2+ spaces
        all_lines = [ln for ln in text.splitlines() if ln.strip()]
        body_rows = [[c.strip() for c in re.split(r"\s{2,}", ln.lstrip("# ").strip())]
                     for ln in all_lines if not ln.lstrip().startswith("#")]
        body_rows = [r for r in body_rows if len(r) == len(body_rows[0])] or body_rows
        if len(body_rows) < 2:
            return
        # a leading comment row such as "# file  DATE-OBS  EXPTIME ..." names the columns
        head_rows = [[c.strip() for c in re.split(r"\s{2,}", ln.lstrip("# ").strip())]
                     for ln in all_lines[:2] if ln.lstrip().startswith("#")]
        hdr = next((r for r in head_rows if len(r) == len(body_rows[0])), None)
        rows = ([hdr] if hdr else []) + body_rows
        if len(rows[0]) < 2:
            return
    header = [h.strip() for h in rows[0]]
    body = [r for r in rows[1:] if any(c.strip() for c in r)]
    store.add(key="table_columns", value=", ".join(header)[:200], path=path, line=1, kind="table",
              evidence=delim.join(header)[:200], name="table_columns", scope=path.stem, category="data",
              method="header")
    store.add(key="table_rows", value=str(len(body)), path=path, line=1, kind="table",
              evidence=f"{len(body)} non-empty data rows after the header", name="row_count", scope=path.stem,
              category="data", method="counted")
    first_col_numeric = sum(1 for r in body if r and re.fullmatch(r"[-+]?[\d.eE+\-]+", r[0].strip())) > len(body) / 2
    if first_col_numeric and len(header) >= 2:
        nums = [float(r[0]) for r in body if r and re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", r[0].strip())]
        if nums:
            store.add(key=f"{header[0]}_range", value=f"{min(nums):g} to {max(nums):g}", path=path, line=2,
                      kind="table", evidence=f"column '{header[0]}' spans {min(nums):g} to {max(nums):g}",
                      name="measured_range", scope=f"{path.stem}.{header[0]}", category="results",
                      method="column-range")
    elif len(header) == 2 or (len(header) >= 2 and re.search(r"^(param\w*|name|key|参数|项目|setting)$", header[0], re.I)):
        for i, row in enumerate(rows[1:], 2):
            if len(row) >= 2 and row[0].strip():
                store.add(key=row[0], value=row[1], path=path, line=i, kind="table", evidence=delim.join(row))
    elif len(header) >= 3:
        # a header/table dump: every row is an object, every column a named attribute
        # (ngc6819_B_01.fits | 2024-11-03T02:14:22 | 120.0 | B | OGS-2.0m | Apogee | 1.21)
        def colkey(h):
            h = h.strip()
            if not re.search(r"[A-Za-z]", h) or re.match(r"^[\d.]", h):
                return ""  # "0" from a datetime split, or a bare number, is not a column name
            h = re.sub(r"[^A-Za-z0-9_]+", "_", h).strip("_").lower()
            return h
        for i, row in enumerate(rows[1:], 2):
            for idx, (h, cell) in enumerate(zip(header, row)):
                cell = cell.strip()
                if not cell or cell in ("-", "n/a", "NaN", "null"):
                    continue
                key = "object_id" if idx == 0 and re.search(r"\.fits$|^\w+_\d+$", cell, re.I) else colkey(h)
                if not key:
                    continue
                store.add(key=key, value=cell, path=path, line=i, kind="table", evidence=" ".join(
                    f"{hh}={cc}" for hh, cc in zip(header, row))[:200], scope=row[0].strip()[:40])
    for col_idx, h in enumerate(header):
        if re.fullmatch(r"(split|subset|fold|partition|set|划分|子集)", h.strip().lower()):
            counts = {}
            for row in body:
                if col_idx < len(row):
                    counts[row[col_idx].strip()] = counts.get(row[col_idx].strip(), 0) + 1
            for val, n in sorted(counts.items()):
                store.add(key=f"{h}={val}", value=str(n), path=path, line=1, kind="table",
                          evidence=f"column '{h}' has value '{val}' in {n} rows", name="split_count",
                          scope=f"{path.stem}.{val}", category="data", method="counted")
    if re.search(r"result|metric|score|eval|benchmark|baseline|ablation|per_|anls|acc|结果|指标|对照", path.stem, re.I) \
            or re.search(r"eval|result", path.parent.name, re.I) or j_metric_header(header):
        for i, row in enumerate(rows[1:], 2):
            label = row[0].strip() if row else ""
            if label and re.search(r"baseline|基线|对照|\b(bert|lstm|cnn|resnet|vit|gpt|xgboost|svm|rf)\b", label, re.I)                     and not re.search(r"ours|本文|proposed", label, re.I):
                store.add(key="baseline", value=label, path=path, line=i, kind="table", evidence=delim.join(row),
                          name="baseline", scope="table", category="controls", method="table-row")
            if label and j_metric_header(header):
                store.add(key="metric", value=", ".join(header[1:]), path=path, line=1, kind="table",
                          evidence=delim.join(header), name="metric", scope="table", category="controls",
                          method="header")
            for j, cell in enumerate(row[1:], 1):
                c = cell.strip()
                if j < len(header) and re.fullmatch(r"[-+]?\d[\d.,eE+\-]*%?(\s*(±|\+/-)\s*[\d.]+%?)?", c):
                    if label:
                        store.add(key=header[0], value=label, path=path, line=i, kind="table",
                                  evidence=delim.join(row), name="result_row_label", scope=label,
                                  category="other", method="table-row")
                    store.add(key=f"{label}.{header[j]}", value=c, path=path, line=i, kind="table",
                              evidence=delim.join(row)[:200], name=f"result:{header[j].strip()}", scope=label,
                              category="results", method="table-cell")


def parse_notes(store, path, text, kind):
    # only a record of what was done produces procedure steps; a README or wiki describes the run
    is_record = bool(re.search(r"note|记录|protocol|步骤|notebook|log|protocol|sop", path.name, re.I)) and         not re.search(r"readme|wiki|说明|手册|guide", path.name, re.I)
    parse_kv_lines(store, path, text, kind, method="from-notes")
    for i, line in enumerate(text.splitlines(), 1):
        scan_common(store, path, line, i, kind, "from-notes")
        scan_field_units(store, path, line, i, kind, "from-notes")
        for u in URL_RE.findall(line):
            store.add(key="url", value=u, path=path, line=i, kind=kind, evidence=line, name="data_source",
                      scope="", category="data", method="from-notes")
        for dbm in DB_ID_RE.finditer(line):
            store.add(key="database_id", value=dbm.group(0), path=path, line=i, kind=kind, evidence=line,
                      name="data_source", scope="", category="data", method="from-notes")
        if re.search(r"dataset|data|数据|版本|version", line, re.I):
            for v in VERSION_RE.findall(line):
                store.add(key="version_mention", value=v, path=path, line=i, kind=kind, evidence=line,
                          name="version_mention", scope="", category="data", method="from-notes")
        sm = STEP_LINE_RE.match(line)
        # Pending notes belong in the author questions. Completed steps can describe an operation without a quantity.
        if sm and is_record and kind in ("notes", "other") and not OPEN_NOTE_RE.search(line) and (
            QUANTITY_RE.search(line) or len(sm.group(1)) >= 20
        ):
            store.add(key="procedure_step", value=sm.group(1).strip()[:220], path=path, line=i, kind=kind,
                      evidence=line, name="procedure_step", scope=f"line{i}", category="steps",
                      method="step-line")
        for qm in QUANTITY_RE.finditer(line):
            label = re.sub(r"^[\s\-*、，,；;：:]+|[\s，,；;：:]+$", "", qm.group("label") or "")[-16:]
            unit = qm.group("unit")
            name = UNIT_NAMES.get(unit.lower().replace(" ", ""), "quantity")
            # the label (e.g. "扫速", "Ni(NO3)2·6H2O") tells what the quantity belongs to; without one the
            # quantity is kept but never compared with others
            canon, _ = canonical(label) if label else ("", "")
            if canon in SYNONYMS.values():
                name = canon
            after = line[qm.end(): qm.end() + 8]
            context = label + " " + after
            for word, cname, kinds in LABEL_WORDS:
                if re.search(word, context, re.I) and (not kinds or UNIT_NAMES.get(unit.lower(), "") in kinds):
                    name = cname
                    break
            # comparable only when the label names the setting; otherwise scope is the line (never compared)
            scope = LABEL_SCOPE.get(name, f"{label}@line{i}:{qm.start()}")
            store.add(key=label or name, value=f"{qm.group('num')} {unit}", path=path, line=i, kind=kind,
                      evidence=line, name=name, scope=scope, category="parameters", method="quantity-in-notes")
        if re.search(r"重复(测试|实验|测量|运行)|repeat(ed)? (the )?(measurement|experiment|run|test)s?|replicate|"
                     r"平行(实验|样)", line, re.I):
            rm = re.search(r"(\d+)\s*(?:次|times|replicates?)", line, re.I)
            if rm:
                store.add(key="repeats", value=rm.group(1), path=path, line=i, kind=kind, evidence=line,
                          name="repeats", scope="", category="setup", method="from-notes")
        # every bullet of an error / failure / limitation note is a concrete failure case
        if re.search(r"error|failure|limitation|issue|bug|known|局限|失败|错误|问题", path.stem, re.I) and \
                STEP_LINE_RE.match(line):
            store.add(key="failure_case", value=STEP_LINE_RE.match(line).group(1).strip()[:220], path=path, line=i,
                      kind=kind, evidence=line, name="limitation_note", scope=f"line{i}", category="repro",
                      method="error-note")
            continue
        rel_m = re.search(r"\b(?:the\s+)?((?:19|20)\d{2})\s+(?:release|version|edition|split|snapshot)\b|"
                          r"(?:release|version|版本|snapshot)\s*[:：]?\s*((?:19|20)\d{2}(?:[-./]\d{1,2})*)|"
                          r"((?:19|20)\d{2})\s*(?:年版|版本)", line, re.I)
        if rel_m and re.search(r"data|dataset|数据|release|版本", line, re.I):
            v = next(g for g in rel_m.groups() if g)
            store.add(key="dataset_version", value=v, path=path, line=i, kind=kind, evidence=line,
                      name="dataset_version", scope="", category="data", method="release-year")
        if re.search(r"[=＝]", line) and re.search(r"[A-Za-z]\s*\(|E\s*\(|换算|convert|formula|公式", line, re.I) \
                and re.search(r"\d", line):
            body = STEP_LINE_RE.match(line).group(1) if STEP_LINE_RE.match(line) else line.strip()
            store.add(key="formula", value=body[:200], path=path, line=i, kind=kind, evidence=line,
                      name="formula", scope=f"line{i}", category="parameters", method="formula-line")
        checks = ((PREPROC_RE, "preprocessing", "data"), (STAT_RE, "statistics_note", "controls"),
                  (BUDGET_RE, "budget_parity", "controls"), (LIMIT_RE, "limitation_note", "repro"),
                  (OPEN_NOTE_RE, "author_open_note", "anomaly"))
        for rx, name, cat in checks:
            if rx.search(line):
                store.add(key=name, value=line.strip()[:180], path=path, line=i, kind=kind, evidence=line,
                          name=name, scope="", category=cat, method="from-notes")
