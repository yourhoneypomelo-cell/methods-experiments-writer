"""Step 1 of the Skill: inventory materials, extract sourced facts, find conflicts and gaps.

Usage:
    python mx_prepare.py [--input /input] [--work /app/work] [--out /app/output]

Writes (under --work):
    case_meta.json      case id, language, output_contract fields, task text, material inventory
    facts.json          every extracted fact with id, value, file and line
    analysis.json       conflicts, six-element coverage, questions for the author
    evidence_pack.md    compact view for the writing step (read this, not the raw files, first)
    tables.<lang>.md    parameter table, data split table, reproducibility checklist built from facts
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import L10N, VERSION, default_dirs, detect_language, log, now_iso, parse_number, read_json, \
    read_text, rel, write_json, write_text  # noqa: E402
from mx_extract import FactStore, classify, load_text  # noqa: E402
import mx_parsers as P  # noqa: E402
from mx_tex_revision import REVISION_TASK, is_tex_field  # noqa: E402

MAX_FILE_BYTES = 6_000_000
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".ipynb_checkpoints", ".venv", "venv", "wandb", "mlruns"}
BINARY_EXT = {".pt", ".pth", ".ckpt", ".bin", ".safetensors", ".npy", ".npz", ".h5", ".hdf5", ".pkl", ".pickle",
              ".zip", ".gz", ".tar", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".mp4", ".onnx", ".parquet",
              ".feather", ".arrow", ".tfrecord", ".lmdb", ".db", ".sqlite"}
CONTROL_FILES = {"case.json", "task.md"}
TASK_MARKDOWN_PATH = re.compile(
    r"""["'\x60“‘]([^"'\x60”’\r\n]+\.md)["'\x60”’]|([^\s"'`<>()[\]{},:，。；：、（）“”‘’]+\.md\b)""",
    re.I,
)

COMPARE_CATEGORIES = {"parameters", "setup", "data"}
# quantities read from lab notes/bullets (mass, volume, percent, duration...) are per-step measurements,
# not one global setting: without a named setting they are never compared across lines
UNSCOPED_QUANTITIES = {"mass", "volume", "percent", "duration", "length_or_conc", "concentration", "quantity",
                        "length", "potential", "current", "area", "energy", "speed", "pressure", "time"}
NO_COMPARE = {"command", "gpu", "log_anomaly", "data_source", "environment_file", "table_columns", "row_count",
              "version_mention", "preprocessing", "statistics_note", "budget_parity", "limitation_note",
              "author_open_note", "package_version", "code_version", "split_count", "base_image", "device"}
LOG_METRIC_SPLIT = re.compile(r"^(train(?:ing)?|val(?:id(?:ation)?)?|dev|test(?:ing)?)[_.:/-]", re.I)
SPLIT_COLUMNS = {"split", "eval_split", "evaluation_split", "dataset_split", "data_split", "partition", "fold", "subset"}
RUN_COUNT_COLUMNS = {"n_runs", "num_runs", "run_count", "n_replicates", "replicates", "repeats", "n_repeats"}


# ---------------------------------------------------------------- case reading
def find_case(input_dir: Path):
    case_path = input_dir / "case.json"
    case = read_json(case_path, default=None) if case_path.exists() else None
    if case is None:
        for cand in sorted(input_dir.rglob("case*.json")):
            case = read_json(cand, default=None)
            if case is not None:
                case_path = cand
                break
    task_text = ""
    for cand in [input_dir / "task.md", Path.cwd() / "task.md", Path("/app/task.md"), Path("/task.md")]:
        if cand.exists():
            task_text = read_text(cand)
            break
    return case or {}, case_path if case else None, task_text


def find_key(obj, names):
    """Depth-first search for the first key in names (case-insensitive)."""
    names = {n.lower() for n in names}
    stack = [obj]
    while stack:
        cur = stack.pop(0)
        if isinstance(cur, dict):
            for k, v in cur.items():
                if str(k).lower() in names:
                    return v
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return None


def contract_fields(contract):
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else None
        if props:
            return list(props.keys()), contract.get("required", [])
        fields = contract.get("fields") or contract.get("required_fields")
        if isinstance(fields, list):
            return contract_fields(fields)
        return list(contract.keys()), []
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                n = item.get("name") or item.get("field") or item.get("key")
                if n:
                    out.append(str(n))
        return out, []
    if isinstance(contract, str):
        return re.findall(r"`([A-Za-z_][\w.]*)`", contract), []
    return [], []


def referenced_paths(case, input_dir: Path):
    out = []
    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and len(o) < 400 and ("/" in o or "." in o):
            for base in (input_dir, Path("/")):
                p = (base / o.lstrip("/")) if not Path(o).is_absolute() else Path(o)
                try:
                    if p.exists():
                        out.append(p)
                        break
                except OSError:
                    pass
    walk(case)
    return out


def inventory(input_dir: Path, case, extra_dirs):
    roots = [input_dir] + [Path(d) for d in extra_dirs if d]
    files = []
    seen = set()
    for p in referenced_paths(case, input_dir):
        roots.append(p)
    for root in roots:
        if not root.exists():
            continue
        items = [root] if root.is_file() else sorted(root.rglob("*"))
        for f in items:
            if not f.is_file() or any(part in SKIP_DIRS for part in f.parts):
                continue
            key = str(f.resolve())
            if key in seen:
                continue
            seen.add(key)
            files.append(f)
    return files


def markdown_revision_target(input_dir, files, task, contract):
    """Use a manuscript only when a revision task names one unambiguous Markdown input."""
    if any(is_tex_field(field) for field in contract) or not REVISION_TASK.search(task):
        return None
    root = input_dir.resolve()
    requested = set()
    for quoted, token in TASK_MARKDOWN_PATH.findall(task):
        path = (quoted or token).replace("\\", "/").casefold()
        requested.add(path[2:] if path.startswith("./") else path)
    candidates = []
    for file in files:
        path = file.resolve()
        if path.suffix.lower() != ".md" or root not in path.parents or path.name.casefold() in CONTROL_FILES:
            continue
        relative = path.relative_to(root).as_posix().casefold()
        names = (path.name.casefold(), relative, f"/input/{relative}", path.as_posix().casefold())
        if requested.intersection(names):
            candidates.append(path)
    if len(candidates) == 1:
        path = candidates[0]
        try:
            if path.stat().st_size <= MAX_FILE_BYTES and read_text(path).strip():
                return path
        except OSError:
            pass
    return None


# ---------------------------------------------------------------- extraction
def rename_shadowed(facts):
    """A fact stored under k=v leftovers (os = "Illumina NovaSeq 6000") gets a name that says what it is.

    The line wording decides: a sequencer/platform, a workflow manager, an annotation file, a read length.
    """
    fixes = [
        (re.compile(r"novaseq|hiseq|nextseq|sequencer|illumina|pacbio|nanopore|华大|测序仪", re.I), "instrument"),
        (re.compile(r"snakemake|nextflow|galaxy|airflow|wdl", re.I), "workflow_manager"),
        (re.compile(r"\.(gtf|gff3?|fa|fasta|faidx|bed|vcf|bam|sam|bigwig|h5ad|rds|mat)\b", re.I), "reference_file"),
        (re.compile(r"\b\d+\s?bp\b.*(read|读长)|\b(?:read length|读长)\b", re.I), "read_length"),
    ]
    for f in facts:
        if f["name"] not in ("os", "build", "reference", "workflow", "van", "category", "type", "spec",
                             "version_mention") or not isinstance(f["value"], str):
            continue
        val = f["value"]
        for rx, new in fixes:
            if rx.search(val):
                f["name"] = new
                f["category"] = "setup" if new != "reference_file" else "data"
                break


def extract_all(files, input_dir: Path, work: Path, author_draft=None):
    store = FactStore(input_dir)
    materials = []
    texts = {}
    for f in files:
        size = f.stat().st_size
        head = ""
        if f.suffix.lower() in (".txt", "") and size < 2_000_000:
            try:
                head = read_text(f)[:4000]
            except OSError:
                head = ""
        entry = {"file": rel(f, input_dir), "bytes": size, "kind": classify(f, head), "status": "read"}
        if author_draft is not None and f.resolve() == author_draft:
            entry["kind"] = "draft"
        elif f.name in CONTROL_FILES and f.parent == input_dir:
            entry["kind"] = "control"
        if f.suffix.lower() in BINARY_EXT:
            entry.update(status="binary-not-read", kind="artifact")
            materials.append(entry)
            continue
        if size > MAX_FILE_BYTES and entry["kind"] not in ("log",):
            entry["status"] = "too-large-head-only"
        text, method = load_text(f, entry["kind"], work)
        entry["reader"] = method
        if not text.strip():
            entry["status"] = "empty-or-unreadable" if method != "unavailable" else "no-pdf-reader"
            materials.append(entry)
            continue
        entry["lines"] = text.count("\n") + 1
        texts[entry["file"]] = text
        kind = entry["kind"]
        try:
            if kind == "control":
                pass
            elif kind == "config":
                if f.suffix.lower() == ".json":
                    P.parse_json_config(store, f, text, kind)
                else:
                    P.parse_yaml_like(store, f, text, kind)
            elif kind == "log":
                P.parse_log(store, f, text)
            elif kind == "code":
                if f.suffix.lower() == ".ipynb":
                    P.parse_notebook(store, f, text)
                else:
                    P.parse_code(store, f, text)
            elif kind == "environment":
                if f.suffix.lower() in (".yml", ".yaml"):
                    P.parse_yaml_like(store, f, text, kind)
                P.parse_environment(store, f, text)
            elif kind == "table":
                P.parse_table(store, f, text)
            elif kind in ("notes", "draft", "pdf", "other"):
                P.parse_notes(store, f, text, kind)
        except Exception as exc:  # one bad file must not stop the case
            entry["status"] = f"parse-error: {type(exc).__name__}: {exc}"[:200]
        materials.append(entry)
    # a simulation stage file (mdps/nvt.mdp) names its stage as the scope, so tau_t in nvt and in md
    # are two values of one protocol, not an author conflict
    for f in store.facts:
        st = stage_of(f)
        if st and f.get("source_kind") == "config":
            f["scope"] = st
            f["stage"] = st
    rename_shadowed(store.facts)
    return store.finalize(), materials, texts


# ---------------------------------------------------------------- analysis
UNIT_TAIL_RE = re.compile(r"^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(?:mV/s|V/s|eV|K|℃|°C|fs|ps|ns|h|min|s|"
                          r"mg|g|kg|mL|μL|uL|L|M|mM|nm|cm|mm|Å|%|wt%)$")


def norm_value(v: str):
    s = str(v).strip().strip("'\"").strip()
    s = re.sub(r"(\d)\s+%$", r"\1%", s)
    um = UNIT_TAIL_RE.match(s)
    if um and not s.endswith("%"):
        s = um.group(1)
    low = s.lower()
    if low in ("true", "yes", "on"):
        return "true"
    if low in ("false", "no", "off"):
        return "false"
    m = re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?%?", s.replace(",", "").replace("_", ""))
    if m:
        parsed = parse_number(s.replace("%", "").replace("_", ""))
        if parsed:
            val = parsed[0] / 100 if s.endswith("%") else parsed[0]
            return round(val, 12)
    return re.sub(r"\s+", " ", low)


STRICT_SCOPE = {"num_samples", "split_count", "row_count", "max_steps", "mass", "volume", "duration", "length",
                "concentration", "quantity", "percent", "potential", "current", "area", "time", "energy", "speed",
                "length_or_conc", "mass_fraction", "pressure"}


def experiment_of(fact) -> str:
    """Two config files of the same kind describe two experiments (qm9.yaml vs esol.yaml), not one conflict.

    Simulation stage files are the exception: em.mdp / eq.mdp / md.mdp or nvt.mdp / md.mdp are stages of
    one protocol. They are the same experiment, so a value differing between stages is shown per stage
    (the 'stage' of the path, e.g. mdps/nvt.mdp -> nvt) and never reported as an author conflict.
    """
    if fact["source_kind"] != "config":
        return ""
    path = Path(fact["file"])
    if path.suffix.lower() in (".mdp", ".namelist", ".in", ".inp", ".gjf", ".com", ".nml"):
        return path.parent.as_posix().lower()
    return path.stem.lower()


STAGE_DIRS = {"mdps", "mdp", "inputs", "stages", "workflow", "protocol"}


def stage_of(fact) -> str:
    """Protocol stage a config fact belongs to (mdps/nvt.mdp -> nvt), else ''."""
    path = Path(fact["file"])
    if path.suffix.lower() in (".mdp", ".namelist", ".in", ".inp", ".gjf", ".com", ".nml"):
        return path.stem.lower()
    if path.parent.name.lower() in STAGE_DIRS:
        return path.stem.lower()
    return ""


UNIT_KINDS = [
    (r"℃|°C|\bK\b", "temperature"), (r"\bh\b|min|\bs\b|小时|分钟", "duration"),
    (r"mV/s|V/s", "scan_rate"), (r"\bmV\b|\bV\b", "potential"), (r"mA|μA|uA", "current"),
    (r"\bM\b|mM|mol/L", "concentration"), (r"\bmg\b|\bg\b|kg|μg|ug", "mass"),
    (r"mL|μL|uL|\bL\b", "volume"), (r"wt%|%", "percent"),
    (r"\bmm\b|\bcm\b|nm|μm|um|Å", "length"), (r"\bbar\b|MPa|kPa|\bPa\b|atm", "pressure"),
    (r"GHz|MHz|Hz", "frequency"), (r"eV|meV", "energy"),
]


def unit_kind(value: str) -> str:
    """Physical quantity a value is expressed in (temperature, duration, mass...), or '' when unknown."""
    v = str(value)
    if re.search(r"mV/s|V/s|mA/cm|mA cm", v):
        return "scan_rate"  # before the duration pattern, which would match the trailing "s"
    for rx, kind in UNIT_KINDS:
        if re.search(rx, v):
            return kind
    return ""


def scope_compatible(a: str, b: str, name: str = "", fa=None, fb=None) -> bool:
    if fa is not None and fb is not None:
        # a value read from the same line as another (hardware: "CPU: ..." also matches "128 GB DDR4")
        # is one combined line, not a disagreement
        if fa["file"] == fb["file"] and fa["line"] == fb["line"]:
            return True
        sa, sb = fa.get("stage"), fb.get("stage")
        if sa and sb and sa != sb:
            return False  # NVT and production stages of one protocol: shown per stage, not a conflict
        ea, eb = experiment_of(fa), experiment_of(fb)
        if ea and eb and ea != eb and Path(fa["file"]).parent == Path(fb["file"]).parent:
            return False
    a, b = a.lower(), b.lower()
    if name in STRICT_SCOPE:
        return a == b
    if not a or not b or a == b:
        return True
    neutral = {"code", "train", "training", "trainer", "optimizer", "optim", "hparams", "hyperparameters", "args",
               "config", "solver", "model", "data", "dataset", "experiment"}
    ta, tb = set(re.split(r"[._\[\]]+", a)) - {""}, set(re.split(r"[._\[\]]+", b)) - {""}
    return ta <= neutral or tb <= neutral or ta == tb


def find_conflicts(facts):
    by_name = {}
    for f in facts:
        if f["category"] in COMPARE_CATEGORIES and f["name"] not in NO_COMPARE and not is_claim(f):
            if f["name"] in UNSCOPED_QUANTITIES and "@line" in str(f.get("scope", "")):
                continue
            by_name.setdefault(f["name"], []).append(f)
    conflicts = []
    for name, group in by_name.items():
        values = {}
        for f in group:
            values.setdefault(norm_value(f["value"]), []).append(f)
        # a protocol stage file (mdps/eq.mdp) differing from another stage (mdps/md.mdp) is per-stage
        # configuration, not an author conflict: the parameters table shows both under their stages
        if any(f.get("stage") for f in group) and all(f["source_kind"] == "config" for f in group):
            stages = {f.get("stage") for f in group}
            if len(stages) > 1:
                continue
        if len(values) < 2:
            continue
        # same name, different physical quantity (a "drying" note with 60 °C and 12 h) is not a conflict
        kinds = {unit_kind(f["value"]) for f in group}
        kinds.discard("")
        if len(kinds) > 1:
            continue
        # partition counts: train + val + test summing to the total are one dataset, not a conflict
        if name == "num_samples":
            try:
                parts = {f["scope"]: float(norm_value(f["value"])) for f in group
                         if f["scope"] in ("train", "val", "test", "dev")}
                total = next((float(norm_value(f["value"])) for f in group if f["scope"] == "total"), None)
                if len(parts) >= 2 and (total is None or abs(sum(parts.values()) - total) < 1e-6):
                    continue  # train/val/test are subsets of one dataset, not a disagreement
            except (TypeError, ValueError):
                pass
        # a list value (600, 800, 1000) is consistent with single values that are its members
        lists = [k for k in values if isinstance(k, str) and "," in k]
        members = set()
        for k in lists:
            for part in k.split(","):
                members.add(norm_value(part))
        if lists and all((k in members) or (k in lists) for k in values):
            # several lists are consistent only if they hold the same members
            sets = [frozenset(norm_value(p) for p in k.split(",")) for k in lists]
            if len(set(sets)) == 1:
                continue
        # a log that reports each run of a sweep (T=600, T=800, ...) is not a conflict when config lists the sweep
        if not lists and name in ("temperature", "pressure", "seed") and \
                all(f["source_kind"] == "log" for f in group):
            continue
        # only conflicts that span compatible scopes
        keys = list(values)
        clash = False
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                for fa in values[keys[i]]:
                    for fb in values[keys[j]]:
                        if scope_compatible(fa["scope"], fb["scope"], name, fa, fb):
                            clash = True
        if not clash:
            continue
        files = {f["file"] for f in group}
        severity = "high" if len(files) > 1 else "medium"
        if name == "seed" and len(values) > 2:
            severity = "check"  # several seeds can be deliberate repeats
        conflicts.append({
            "id": "",
            "name": name,
            "severity": severity,
            "values": [{"value": vs[0]["value"], "facts": [x["id"] for x in vs],
                        "locations": [f"{x['file']}:{x['line']}" for x in vs]} for vs in values.values()],
        })
    for i, c in enumerate(conflicts, 1):
        c["id"] = f"C{i:02d}"
    return conflicts


CHECKLIST = [
    # (element, item, fact names that satisfy it, question zh, question en)
    ("steps", "run_command", ["command"], "请给出复现主实验的完整命令（含入口脚本与参数）。",
     "Give the exact command(s) that run the main experiment, including the entry script and arguments."),
    ("steps", "entry_code", ["__code__"], "请提供实现方法的代码入口文件或说明步骤顺序。",
     "Provide the code entry point or the order of the processing steps."),
    ("setup", "hardware", ["gpu", "cpu", "gpu_count", "hardware", "device", "memory"],
     "请确认运行硬件（GPU/CPU 型号与数量、内存）。", "Confirm the hardware used (GPU/CPU model and count, memory)."),
    ("setup", "software_versions", ["python_version", "torch_version", "cuda_version", "tensorflow_version",
                                    "jax_version", "package_version", "base_image"],
     "请提供软件环境版本（Python、深度学习框架、CUDA 等）。",
     "Provide software versions (Python, framework, CUDA and key packages)."),
    ("setup", "random_seed", ["seed"], "请确认随机种子取值以及是否对所有随机源固定。",
     "Confirm the random seed value(s) and whether all random sources are fixed."),
    ("setup", "repeats", ["repeats"], "请确认每个设置重复运行的次数，以及报告的是单次还是均值。",
     "Confirm how many runs per setting and whether reported numbers are single runs or means."),
    ("parameters", "optimizer", ["optimizer"], "请确认优化器类型。", "Confirm the optimizer."),
    ("parameters", "learning_rate", ["learning_rate"], "请确认学习率及其调度策略。",
     "Confirm the learning rate and its schedule."),
    ("parameters", "batch_size", ["batch_size"], "请确认批大小。", "Confirm the batch size."),
    ("parameters", "training_length", ["epochs", "max_steps"], "请确认训练轮数或步数。",
     "Confirm the number of epochs or steps."),
    ("parameters", "simulation_settings", ["cutoff_energy", "kpoints", "timestep", "temperature", "ensemble",
                                           "functional", "force_field", "cutoff_radius", "__sim__"],
     "请确认模拟/计算的关键设置（截断能、k 点、泛函、时间步长、温度、系综等）。",
     "Confirm the key simulation settings (cutoff energy, k-points, functional, timestep, temperature, ensemble)."),
    ("data", "dataset_name", ["dataset", "structure_source"], "请确认数据集名称与来源。", "Confirm the dataset name and source."),
    ("data", "dataset_version", ["dataset_version", "version_mention"], "请确认数据集版本或下载日期。",
     "Confirm the dataset version or download date."),
    ("data", "dataset_size", ["num_samples", "row_count", "size", "split_count"], "请确认数据集规模（样本数）。",
     "Confirm the dataset size (number of samples)."),
    ("data", "split", ["test_split", "val_split", "train_split", "folds", "split_count"],
     "请确认训练/验证/测试划分比例与划分方式（随机、分层、按时间）。",
     "Confirm the train/validation/test split ratios and how the split was made (random, stratified, by time)."),
    ("data", "preprocessing", ["preprocessing"], "请确认数据预处理步骤。", "Confirm the preprocessing steps."),
    ("controls", "baseline", ["baseline"], "请确认对照基线名称及其版本/配置来源。",
     "Confirm the baselines and the version or configuration each comes from."),
    ("controls", "metric", ["metric", "__results__"], "请确认评价指标及计算方式。",
     "Confirm the evaluation metrics and how they are computed."),
    ("controls", "same_budget", ["budget_parity"], "请确认基线与本方法是否在相同预算（轮数、调参次数、算力）下比较。",
     "Confirm that baselines and the method were compared under the same budget (epochs, tuning trials, compute)."),
    ("controls", "statistics", ["statistics_note", "repeats"], "请确认统计方式（均值±标准差、重复次数、显著性检验）。",
     "Confirm the statistics reported (mean and standard deviation, number of runs, significance test)."),
    ("repro", "code_version", ["code_version"], "请提供代码版本（commit 或发布版本）。",
     "Provide the code version (commit hash or release tag)."),
    ("repro", "environment_file", ["environment_file"], "请提供环境文件（requirements.txt / environment.yml）。",
     "Provide an environment file (requirements.txt or environment.yml)."),
    ("repro", "data_access", ["data_source"], "请提供数据获取方式（链接、DOI 或申请途径）。",
     "Provide how to obtain the data (URL, DOI or access procedure)."),
    ("repro", "limitations", ["limitation_note"], "请确认方法的已知失效场景与适用范围。",
     "Confirm known failure cases and the scope where the method applies."),
    ("controls", "tuning_budget", ["tuning_note", "folds"], "请确认超参数搜索空间、搜索次数，以及最终取值是如何选定的。",
     "Confirm the hyper-parameter search space, the number of trials, and how the final setting was selected."),
    ("controls", "ablation_list", ["ablation_note", "__ablation__"], "请列出消融实验中去掉或替换的组件及对应结果。",
     "List the components removed or replaced in the ablation study and the corresponding results."),
    ("setup", "per_run_variance", ["per_run", "repeats"], "请确认报告的是单次运行结果还是多次运行的均值与方差。",
     "Confirm whether reported numbers are single runs or means with variance across runs."),
    # items required by named external standards, kept with the standard they come from
    ("setup", "compute_budget", ["gpu_hours", "wall_time", "energy_cost"],
     "请给出单次运行与项目的总算力预算（GPU 小时、单次耗时、总算力或能耗）。",
     "Give the compute budget: GPU-hours, per-run wall-clock and total project compute (NeurIPS 8, Pineau)."),
    ("setup", "instrument", ["instrument"],
     "请给出仪器型号与关键采集设置。",
     "Give the instrument make/model and key acquisition settings (MIQE 4, ACS electrochemistry)."),
    ("data", "exclusion", ["exclusion", "filtered_out"],
     "请说明剔除了哪些数据（样本、重复、被试），剔除标准与数量。",
     "State which data were excluded (samples, replicates, participants), the criteria and the amounts "
     "(Pineau, ARRIVE 3, ACS ML)."),
    ("data", "leakage", ["leakage_note", "split_method"],
     "请说明如何避免数据泄漏（划分间重复样本、同一患者/组成跨划分、预处理是否只在训练集拟合）。",
     "Explain how data leakage was avoided (duplicates across splits, same patient/composition in two splits, "
     "preprocessing fitted on training data only) (REFORMS 6, ACS ML)."),
    ("data", "subset_use", ["subset", "data_subset"],
     "请说明使用的是公开数据集的哪个子集或版本，以及为什么。",
     "State which subset or portion of the public dataset was used, and why (ACS Energy Lett Q3)."),
    ("controls", "effect_size", ["effect_size", "ci"],
     "请给出效应量与置信区间（不只是均值±标准差）。",
     "Report effect sizes with confidence intervals, not only mean and standard deviation (Nature statistics, "
     "ARRIVE 10b)."),
    ("controls", "ablation", ["ablation_note", "__ablation__"],
     "请列出消融/敏感性分析：逐一改变哪个因素，结果如何变化。",
     "List the ablations or sensitivity analyses: which factor was varied, and how the result changed "
     "(ACS Energy Lett Q4, CONSORT 21d)."),
    ("parameters", "hyperparameter_search", ["search_space", "hp_selection"],
     "请给出超参数搜索空间、搜索次数与最终取值的选择方法。",
     "Give the hyper-parameter search space, the number of search trials and how the final value was chosen "
     "(NeurIPS 6, Pineau, REFORMS 5e)."),
    ("parameters", "normalization_basis", ["normalization", "basis"],
     "请说明性能指标的计算基准（按活性物质质量/面积/体积，第几圈，容量还是能量口径）。",
     "State the normalization basis for reported performance (per active mass, per area, which cycle, capacity "
     "or energy basis) (ACS electrochemistry, Sun 2021)."),
    ("setup", "analysis_software", ["analysis_software", "statistics_software"],
     "请给出统计分析、绘图与评测所用软件及其版本。",
     "Name the software and versions used for statistical analysis, plotting and evaluation (Nature data "
     "analysis, ACL C4)."),
]

# the standard each checklist item is required by (rendered in the coverage table; evidence for 创新增益)
STANDARDS = {
    "steps.run_command": "NeurIPS 6; Papers-with-Code README",
    "setup.hardware": "NeurIPS 8; Pineau infrastructure; ACL C1",
    "setup.software_versions": "NeurIPS 6; Pineau code dependencies; ACS simulation",
    "setup.random_seed": "Pineau; ACS simulation Rule 6",
    "setup.repeats": "ACL C3; Pineau; Comm Biol 1c; ACS Energy Lett Q2",
    "data.dataset_version": "Pineau; ACS ML access date",
    "data.split": "NeurIPS 6; Pineau; ACS ML",
    "data.preprocessing": "Pineau; REFORMS 4a-4c",
    "controls.baseline": "DOME 4b; ACS ML",
    "controls.same_budget": "Pineau hyper-parameters; REFORMS 5f",
    "controls.statistics": "Nature statistics; ARRIVE 7/10; REFORMS 7b-7c",
    "repro.code_version": "NeurIPS 5; ACS simulation",
    "repro.environment_file": "Papers-with-Code; ACS simulation Rule 3",
    "repro.data_access": "NeurIPS 5/12; Nature data availability",
    "repro.limitations": "NeurIPS 16; ARRIVE",
    "setup.compute_budget": "NeurIPS 8; Pineau; ACL C1",
    "setup.instrument": "MIQE 4; ACS electrochemistry",
    "data.exclusion": "Pineau; ARRIVE 3; ACS ML",
    "data.leakage": "REFORMS 6; ACS ML",
    "data.subset_use": "ACS Energy Lett Q3",
    "controls.effect_size": "Nature statistics; ARRIVE 10b",
    "controls.ablation": "ACS Energy Lett Q4; CONSORT 21d",
    "parameters.hyperparameter_search": "NeurIPS 6; Pineau; REFORMS 5e",
    "parameters.normalization_basis": "ACS electrochemistry; Sun 2021",
    "setup.analysis_software": "Nature data analysis; ACL C4",
}


DRAFT_TERMS = {
    "learning_rate": r"学习率|learning rate|\blr\b", "batch_size": r"批大小|批量大小|batch size|batch_size",
    "epochs": r"训练\s*\d+\s*轮|\d+\s*轮|\d+\s*epochs?", "momentum": r"动量|momentum",
    "weight_decay": r"权重衰减|weight decay", "dropout": r"dropout",
    "repeats": r"重复\s*\d+\s*次|\d+\s*(?:random\s+)?(?:runs|seeds|repetitions|trials)|repeated \d+",
    "gpu_count": r"\d+\s*(?:张|块|x|×)?\s*\w*\s*(?:GPU|V100|A100|H100|3090|4090|卡)|(?:one|two|four|eight)\s+(?:GPU|V100|A100|H100)",
    "split_ratio": r"\d+\s*[:：/]\s*\d+(?:\s*[:：/]\s*\d+)?",
    "dataset_version": r"\(v\d+(?:\.\d+)*\)|\bv\d+\.\d+\b|版本\s*\d+(?:\.\d+)*",
    "split_method": r"scaffold split\w*|random split\w*|stratified split\w*|随机划分|分层划分|按时间划分",
    "improvement": r"improv\w*[^.。]{0,40}?\d+(?:\.\d+)?\s*%|提升了?\s*\d+(?:\.\d+)?\s*%|提高了?\s*\d+(?:\.\d+)?\s*%",
    "wall_time": r"(?:about|approximately|约|大约)?\s*\d+(?:\.\d+)?\s*(?:hours?|h\b|小时)",
}
WORD_NUM = {"one": 1, "two": 2, "four": 4, "eight": 8}


TEXT_TERMS = {"dataset_version", "split_method", "improvement", "wall_time", "repeats", "gpu_count"}


def check_text_claim(name, claim, line, trusted, loc):
    """Claims checked against material facts by meaning rather than by one number."""
    def facts_named(*names):
        return [f for f in trusted if f["name"] in names]

    def issue(kind, material):
        return {"type": kind, "name": name, "draft": loc, "draft_text": claim.strip(),
                "material": [f"{f['id']}={f['value'][:60]} ({f['file']}:{f['line']})" for f in material[:4]]}

    if name == "dataset_version":
        ver = re.search(r"\d+(?:\.\d+)*", claim).group(0)
        same = facts_named("dataset_version", "version")
        if not same:
            return issue("draft_unsupported", [])
        if not any(ver.strip("v") == str(f["value"]).strip("'\" v") for f in same):
            return issue("draft_mismatch", same)
        return None
    if name == "split_method":
        word = "scaffold" if re.search(r"scaffold", claim, re.I) else (
            "random" if re.search(r"random|随机", claim, re.I) else (
                "stratified" if re.search(r"stratif|分层", claim, re.I) else "time"))
        same = [f for f in trusted if f["name"] in ("split", "split_method", "stratified", "shuffle")
                or f["raw_key"].lower().endswith("split")]
        same = [f for f in same if re.fullmatch(r"[A-Za-z_\- ]+", str(f["value"]))]
        if not same:
            return issue("draft_unsupported", [])
        if not any(word in str(f["value"]).lower() for f in same):
            return issue("draft_mismatch", same)
        return None
    if name == "improvement":
        return issue("draft_derived_claim", facts_named("result:test_mae_mean", "result:accuracy", "result:f1",
                                                        "result:test_acc", "test_acc", "test_mae"))
    if name == "wall_time":
        same = [f for f in trusted if f["name"] in ("wall_time", "train_time", "runtime", "elapsed")
                or "time" in f["raw_key"].lower()]
        if not same:
            return issue("draft_unsupported", [])
        num = re.search(r"\d+(?:\.\d+)?", claim).group(0)
        if not any(num in str(f["value"]) for f in same):
            return issue("draft_mismatch", same)
        return None
    if name == "repeats":
        n = int(re.search(r"\d+", claim).group(0))
        seeds = [f for f in trusted if f["name"] in ("seed", "repeats")]
        seed_lists = [f for f in seeds if "," in str(f["value"])]
        counts = [len(str(f["value"]).split(",")) for f in seed_lists]
        counts += [int(float(f["value"])) for f in seeds if f["name"] == "repeats"
                   and re.fullmatch(r"\d+(?:\.0)?", str(f["value"]))]
        counts += [int(f["value"]) for f in trusted if f["name"] == "result:n_seeds"
                   and str(f["value"]).isdigit()]
        if not counts:
            return issue("draft_unsupported", [])
        if n not in counts:
            return issue("draft_mismatch", seed_lists + [f for f in trusted if f["name"] == "result:n_seeds"])
        return None
    if name == "gpu_count":
        m = re.search(r"\d+", claim)
        n = int(m.group(0)) if m else WORD_NUM.get(re.search(r"\w+", claim).group(0).lower(), 1)
        model = re.search(r"V100|A100|H100|3090|4090", claim)
        hw = facts_named("gpu", "device", "gpu_count", "hardware")
        if not hw:
            return issue("draft_unsupported", [])
        text = " ".join(str(f["value"]) + " " + f["evidence"] for f in hw)
        logged = re.search(r"(\d+)\s*[x×]", text)
        logged_n = int(logged.group(1)) if logged else 1
        if (model and model.group(0) not in text) or n != logged_n:
            return issue("draft_mismatch", hw)
        return None
    return None


def check_counts(facts, materials, texts):
    """Observed counts (passed QC, retained, filtered out) in a draft against measured counts.

    These are the numbers a reader uses to judge how much data the analysis kept; a mismatch between
    the note ('9332 cells passed QC') and the stored output ('Filtered data: 9232 cells') is a real
    author error even though neither number is a 'parameter'.
    """
    obs = [f for f in facts if f["name"] in ("num_samples", "num_features", "filtered_out", "cluster_count")
           and f["source_kind"] in ("code", "log", "table")]
    if not obs:
        return []
    issues = []
    rx = re.compile(r"(?:total(?:ed)?\s+)?(\d[\d,]*)\s*(?:个)?\s*(cells?|细胞|基因|genes?|features?|clusters?)\b",
                    re.I)
    for m in materials:
        is_draft = m["kind"] == "draft" or (m["kind"] == "pdf" and re.search(
            r"draft|paper|manuscript|method|稿|论文", m["file"], re.I))
        if not is_draft or m["file"] not in texts:
            continue
        for ln_no, line in enumerate(texts[m["file"]].splitlines(), 1):
            for rm in rx.finditer(line):
                try:
                    val = float(rm.group(1).replace(",", ""))
                except ValueError:
                    continue
                what = rm.group(2).lower()
                kind = "cells" if (what.startswith("cell") or what in ("细胞",)) else (
                    "genes" if what.startswith("gene") else "clusters")
                # "at least 200 genes" is a filter threshold, not an observed count: skip small numbers
                # introduced by keep/drop wording
                if re.search(r"(?:at least|more than|fewer than|less than|minimum|至少|不少于|至多)\s*$",
                             line[:rm.start(1)], re.I):
                    continue
                if kind == "genes" and val < 100:
                    continue
                same = [f for f in obs if f["scope"] == kind or
                        (kind == "cells" and f["name"] == "num_samples" and f["scope"] in ("cells", "test", "total"))
                        ]
                vals = {float(str(f["value"]).replace(",", "")) for f in same}
                if vals and val not in vals:
                    issues.append({"type": "draft_mismatch", "name": kind, "draft": f"{m['file']}:{ln_no}",
                                   "draft_text": rm.group(0), "draft_value": rm.group(1),
                                   "material": [f"{f['value']} at {f['file']}:{f['line']}" for f in same[:3]],
                                   "material_value": sorted(vals)[0], "material_file": same[0]["file"]})
    return issues


def check_drafts(facts, materials, texts):
    """Compare numbers in author drafts with config/log/code facts. Returns draft issues."""
    from mx_common import iter_numbers, number_matches, decimals_of
    trusted = [f for f in facts if f["source_kind"] in ("config", "log", "code", "environment", "table")]
    issues = []
    for m in materials:
        is_draft = m["kind"] == "draft" or (m["kind"] == "pdf" and re.search(
            r"draft|paper|manuscript|method|稿|论文", m["file"], re.I))
        if not is_draft or m["file"] not in texts:
            continue
        for ln_no, line in enumerate(texts[m["file"]].splitlines(), 1):
            for name, rx in DRAFT_TERMS.items():
                for tm in re.finditer(rx, line, re.I):
                    if name in ("epochs", "repeats", "gpu_count", "split_ratio"):
                        window = tm.group(0)            # the pattern already contains the number
                    else:
                        tail = line[tm.end(): tm.end() + 16]
                        cut = re.search(r"[，,；;。]", tail)
                        window = tm.group(0) + (tail[:cut.start()] if cut else tail)
                    loc = f"{m['file']}:{ln_no}"
                    if name in TEXT_TERMS:
                        issue = check_text_claim(name, tm.group(0), line, trusted, loc)
                        if issue:
                            issues.append(issue)
                        break
                    nums = [n for n in iter_numbers(window)]
                    wm = re.search(r"\b(one|two|four|eight)\b", window, re.I)
                    if not nums and wm:
                        nums = [(re.match(r"(?P<num>\d+)", str(WORD_NUM[wm.group(1).lower()])),
                                 float(WORD_NUM[wm.group(1).lower()]), False)]
                    if not nums:
                        continue
                    mt, val, pct = nums[0]
                    same = [f for f in trusted if f["name"] == name]
                    if name == "split_ratio":
                        same = [f for f in trusted if f["name"] in ("split_ratio", "test_split", "val_split",
                                                                     "train_split")]
                        parts = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", window)]
                        tot = sum(parts) or 1
                        fracs = [round(x / tot, 4) for x in parts]
                        vals = []
                        for f in same:
                            vals += [round(float(x), 4) for x in re.findall(r"\d+(?:\.\d+)?", str(f["value"]))]
                            if f["name"] == "split_ratio":
                                ps = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(f["value"]))]
                                vals += [round(x / (sum(ps) or 1), 4) for x in ps]
                        if not same:
                            issues.append({"type": "draft_unsupported", "name": name, "draft": loc,
                                           "draft_text": window.strip(), "material": []})
                        elif not all(fr in vals for fr in fracs[1:] or fracs):
                            issues.append({"type": "draft_mismatch", "name": name, "draft": loc,
                                           "draft_text": window.strip(),
                                           "material": [f"{f['id']}={f['value']} ({f['file']}:{f['line']})"
                                                        for f in same[:4]]})
                        break
                    if not same:
                        issues.append({"type": "draft_unsupported", "name": name, "draft": f"{m['file']}:{ln_no}",
                                       "draft_text": window.strip(), "material": []})
                        continue
                    ok = any(number_matches(val, pct, decimals_of(mt.group("num")), fv, fp)
                             for f in same for _, fv, fp in iter_numbers(str(f["value"])))
                    if not ok:
                        issues.append({"type": "draft_mismatch", "name": name, "draft": f"{m['file']}:{ln_no}",
                                       "draft_text": window.strip(),
                                       "material": [f"{f['id']}={f['value']} ({f['file']}:{f['line']})"
                                                    for f in same[:4]]})
                    break
    seen, out = set(), []
    for it in issues:
        k = (it["name"], it["draft"])
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


WET_NA = {("setup", "random_seed"), ("parameters", "optimizer"), ("parameters", "learning_rate"),
          ("parameters", "training_length"), ("setup", "compute_budget"), ("parameters", "hyperparameter_search"),
          ("controls", "tuning_budget"), ("controls", "ablation_list"), ("setup", "per_run_variance"),
          ("controls", "ablation")}
ML_ONLY = {("parameters", "optimizer"), ("parameters", "learning_rate"), ("parameters", "batch_size"),
           ("data", "split"), ("controls", "tuning_budget"), ("controls", "ablation_list"),
           ("setup", "per_run_variance")}
ML_SIGNALS = {"learning_rate", "batch_size", "optimizer", "epochs", "test_split", "val_split", "train_split", "folds",
              "dropout"}


def coverage(facts, materials):
    # a claim (a value only in an author draft or paper PDF) cannot satisfy a coverage item: the
    # renderer never cites it, so counting it as present would hide a real gap
    facts = [f for f in facts if not is_claim(f)]
    ml_case = any(f["name"] in ML_SIGNALS for f in facts)
    wet = any(re.search(r"电极|electrode|扫速|scan.rate|试剂|reagent|水热|hydrothermal|煅烧|calcination|"
                         r"electrolyte|电解液|iR|液相|synthesis|合成", f["value"] + f["name"]) for f in facts)
    sim = any(f["name"] in ("cutoff_energy", "kpoints", "functional", "ensemble", "force_field", "timestep",
                             "thermostat", "integrator") for f in facts)
    names = {}
    for f in facts:
        names.setdefault(f["name"], []).append(f["id"])
    has_code = any(m["kind"] == "code" for m in materials)
    has_results = any(f["category"] == "results" for f in facts)
    out = []
    for element, item, wanted, qzh, qen in CHECKLIST:
        ids = []
        for w in wanted:
            if w == "__units__":
                continue  # field units are covered by the area/rate items
            if w == "__code__" and has_code:
                ids.append("code-files")
            elif w == "__sim__":
                continue
            elif w == "__results__" and has_results:
                ids.extend([f["id"] for f in facts if f["category"] == "results"][:3])
            elif w == "__ablation__":
                ids.extend([f["id"] for f in facts
                            if f["name"].startswith("result:") and re.search(r"ablat|无|w/o|without|no_",
                                                                             f["file"] + f["name"], re.I)][:3])
            else:
                ids.extend(names.get(w, []))
        status = "present" if ids else "missing"
        if not ids and not ml_case and (element, item) in ML_ONLY:
            status = "not_applicable"
        if not ids and ml_case and (element, item) == ("parameters", "simulation_settings"):
            status = "not_applicable"
        # a wet-lab protocol has no random seed, optimizer or epochs; a simulation has no reagent masses.
        # Name the reason instead of asking the author for something the experiment type cannot have.
        if not ids and wet and (element, item) in WET_NA:
            status = "not_applicable"
        if not ids and not sim and (element, item) == ("parameters", "simulation_settings"):
            status = "not_applicable"
        out.append({"element": element, "item": item, "status": status,
                    "facts": ids[:12], "question_zh": qzh, "question_en": qen,
                    "standard": STANDARDS.get(f"{element}.{item}", "")})
    return out


def build_questions(conflicts, cov, facts, lang, draft_issues=()):
    qs = []
    for d in draft_issues:
        if d["type"] == "draft_mismatch":
            text = (f"初稿 {d['draft']} 写的是“{d['draft_text']}”，与材料 {'; '.join(d['material'])} 不一致。"
                    f"请确认哪项记录适用于该实验。"
                    if lang == "zh" else
                    f"The draft at {d['draft']} says \"{d['draft_text']}\" but the materials give "
                    f"{'; '.join(d['material'])}. Confirm which record applies to the experiment.")
        elif d["type"] == "draft_derived_claim":
            text = (f"初稿 {d['draft']} 写的是“{d['draft_text']}”，这是由结果推算的结论，材料中没有直接记录；"
                    f"请给出计算方式与对应结果，或删除。" if lang == "zh" else
                    f"The draft at {d['draft']} says \"{d['draft_text']}\", a derived claim that no material states. "
                    f"Give the computation and the results it uses, or remove it.")
        else:
            text = (f"初稿 {d['draft']} 写的是“{d['draft_text']}”，材料中没有依据，请提供来源或删除。"
                    if lang == "zh" else
                    f"The draft at {d['draft']} says \"{d['draft_text']}\" with no support in the materials. "
                    f"Provide a source or remove it.")
        qs.append({"id": "", "type": d["type"], "ref": d["draft"], "priority": "high", "question": text})
    for c in conflicts:
        vals = "; ".join(f"{v['value']} ({', '.join(v['locations'][:3])})" for v in c["values"])
        text = (f"参数 {c['name']} 在材料中取值不一致：{vals}。正文应以哪个为准？" if lang == "zh"
                else f"{c['name']} has different values in the materials: {vals}. Which one does the section use?")
        qs.append({"id": "", "type": "conflict", "ref": c["id"], "priority": "high" if c["severity"] == "high" else
                   "medium", "question": text})
    wet = any(re.search(r"电极|electrode|扫速|scan.rate|试剂|reagent|水热|hydrothermal|煅烧|calcination|"
                        r"electrolyte|电解液|iR|合成|synthesis|instrument|仪器", f["value"] + f["name"])
              for f in facts)
    DOMAIN_Q = {
        "setup.software_versions": ("请给出仪器固件/控制软件的名称与版本（例如电化学工作站软件、XRD 采集软件）。",
                                    "Give the instrument firmware or control software name and version (e.g. the "
                                    "potentiostat and XRD acquisition software)."),
        "setup.hardware": ("请给出仪器型号（工作站、炉子、天平、反应釜等）与关键规格。",
                           "Give the instrument make/model (workstation, furnace, balance, autoclave) and its key "
                           "specifications."),
        "parameters.optimizer": ("请给出关键工艺参数（温度、时间、配比）的选择依据。",
                                 "Give the basis for the chosen process parameters (temperature, time, ratios)."),
        "parameters.learning_rate": ("该实验类型没有学习率；若指某一工艺参数的取值依据，请说明。",
                                     "This experiment has no learning rate; if a process parameter is meant, "
                                     "name it."),
        "controls.same_budget": ("请确认基线与本方法是否在相同条件下比较（同一批试剂、同一仪器设置、相同重复次数）。",
                                 "Confirm the baseline and the method were compared under the same conditions "
                                 "(same reagent batch, same instrument settings, same number of replicates)."),
        "parameters.optimizer": ("", ""),
        "setup.random_seed": ("", ""),
    }
    WET_SIGNALS = {"scan_rate", "ir_compensation", "electrode_area", "electrolyte", "reference_electrode",
                   "potential_window", "instrument", "abts", "substrate", "solution", "reagent", "duration",
                   "hydrothermal_temperature", "hydrothermal_time", "annealing_temperature",
                   "calcination_temperature", "drying_condition", "free_energy_deffnm", "electrostatics"}
    wetling = sum(1 for f in facts if f["name"] in WET_SIGNALS) >= 3
    ml = sum(1 for f in facts if f["name"] in {"learning_rate", "batch_size", "optimizer", "epochs", "max_steps",
                                               "weight_decay", "dropout", "seed", "folds", "torch_version"}) >= 3
    # an agronomy/ecology field trial keeps plots, blocks, fertilizer rates and area: the wet-lab set applies
    field = any(f["name"] in ("area", "fertilizer_rate") for f in facts)
    if field and not ml:
        wetling = True
    DROP_IN_DOMAIN = {"data.exclusion", "data.leakage", "data.subset_use", "setup.instrument",
                      "parameters.normalization_basis", "controls.effect_size"}
    DROP_IN_WET = {"setup.compute_budget", "parameters.hyperparameter_search", "controls.tuning_budget",
                   "controls.ablation_list", "setup.per_run_variance", "controls.ablation"}
    # the reverse list is the wet-lab one: a CIFAR run has no instrument, no excluded patients and no
    # per-active-mass normalization
    DROP_IN_ML = {"setup.instrument", "parameters.normalization_basis", "data.leakage" if False else ""}
    if ml:
        DROP_IN_WET |= {"setup.instrument", "parameters.normalization_basis", "setup.analysis_software"}
        wetling = False
    for item in cov:
        if item["status"] == "missing" and not wetling and f"{item['element']}.{item['item']}" in DROP_IN_DOMAIN:
            continue  # a data-leakage or electrochemistry question is noise in an ML paper and vice versa
        if item["status"] == "missing" and wetling and f"{item['element']}.{item['item']}" in DROP_IN_WET:
            continue  # GPU-hour and hyper-parameter-search questions are noise in a bench protocol
        if item["status"] == "missing":
            q = item["question_zh"] if lang == "zh" else item["question_en"]
            key = f"{item['element']}.{item['item']}"
            if wetling and key in DOMAIN_Q and any(DOMAIN_Q[key]):
                q = DOMAIN_Q[key][0 if lang == "zh" else 1]
            qs.append({"id": "", "type": "missing", "ref": f"{item['element']}.{item['item']}",
                       "priority": "high" if item["element"] in ("parameters", "data", "setup") else "medium",
                       "question": q})
    for f in facts:
        if f["name"] == "author_open_note":
            qs.append({"id": "", "type": "author-note", "ref": f["id"], "priority": "medium",
                       "question": (f"材料中有未决备注（{f['file']}:{f['line']}）：“{f['value'][:100]}”，请确认。"
                                    if lang == "zh" else
                                    f"The materials hold an open note at {f['file']}:{f['line']}: "
                                    f"\"{f['value'][:100]}\". Please resolve it.")})
        if f["name"] == "log_anomaly":
            qs.append({"id": "", "type": "log-anomaly", "ref": f["id"], "priority": "medium",
                       "question": (f"日志 {f['file']}:{f['line']} 出现异常：“{f['value'][:100]}”。该运行是否计入报告结果？"
                                    if lang == "zh" else
                                    f"The log at {f['file']}:{f['line']} reports a problem: \"{f['value'][:100]}\". "
                                    f"Does this run count toward the reported results?")})
    for i, q in enumerate(qs, 1):
        q["id"] = f"Q{i:02d}"
    seen, uniq = set(), []
    for q in qs:
        key = re.sub(r"[^a-z一-鿿]", "", q["question"].lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(q)
    return uniq


# ---------------------------------------------------------------- script-built tables
UNITS = {"learning_rate": "-", "batch_size": "samples", "epochs": "epochs", "max_steps": "steps", "warmup": "",
         "weight_decay": "-", "dropout": "-", "max_length": "tokens", "early_stopping_patience": "epochs"}


def md_escape(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def preferred(facts_for_name, conflict_names, name):
    if name in conflict_names:
        return None
    order = {"config": 0, "log": 1, "code": 2, "table": 3, "environment": 4, "notes": 5, "draft": 6, "pdf": 7}
    return sorted(facts_for_name, key=lambda f: order.get(f["source_kind"], 9))[0]


def is_claim(f) -> bool:
    """A value stated in an author draft or a paper PDF is a claim to check, not evidence."""
    return f["source_kind"] == "draft" or (f["source_kind"] == "pdf" and bool(
        re.search(r"draft|paper|manuscript|稿|论文", f["file"], re.I)))


def parameter_rows(facts, conflicts, cov, lang):
    t = L10N[lang]
    conflict_names = {c["name"] for c in conflicts}
    by_name = {}
    for f in facts:
        if is_claim(f):
            continue
        by_name.setdefault((f["name"], f["scope"]), []).append(f)
    shown = set()
    for (name, scope), group in sorted(by_name.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        cat = group[0]["category"]
        if cat not in ("parameters", "setup", "data") or name in NO_COMPARE - {"code_version"} or name == "version":
            continue
        if name in conflict_names:
            cid = next(c["id"] for c in conflicts if c["name"] == name)
            value = f"{t['conflict']} " + " / ".join(sorted({g['value'] for g in group}))
            src = "; ".join(f"{g['id']} {g['file']}:{g['line']}" for g in group[:4]) + f" ({cid})"
        else:
            g = preferred(group, conflict_names, name)
            value = g["value"]
            src = f"{g['id']} {g['file']}:{g['line']}"
            if len(group) > 1:
                src += f" (+{len(group) - 1})"
        key = (name, scope, value)
        if key in shown:
            continue
        shown.add(key)
        yield {"name": name, "value": value, "unit": UNITS.get(name, ""), "scope": scope or "-", "source": src}
    for item in cov:
        if item["element"] == "parameters" and item["status"] == "missing":
            yield {"name": item["item"], "value": t["confirm"], "unit": "", "scope": "", "source": t["missing"]}


def build_tables(facts, conflicts, cov, questions, lang):
    t = L10N[lang]
    title = "## 参数表（脚本由材料生成）" if lang == "zh" else "## Parameter table (generated from the materials)"
    lines = [title, "", f"| {t['param']} | {t['value']} | {t['unit']} | {t['scope']} | {t['source']} |",
             "| --- | --- | --- | --- | --- |"]
    for row in parameter_rows(facts, conflicts, cov, lang):
        cells = (row[k] for k in ("name", "value", "unit", "scope", "source"))
        lines.append("| " + " | ".join(md_escape(value) for value in cells) + " |")
    lines.append("")
    title = "## 六类要素覆盖检查" if lang == "zh" else "## Six-element coverage check"
    std_head = " | 标准" if lang == "zh" else " | Standard"
    lines += [title, "", f"| {t['item']} | {t['state']} | {t['evidence']}{std_head} |", "| --- | --- | --- | --- |"]
    for item in cov:
        st = (t["present"] if item["status"] == "present" else
              ("n/a" if item["status"] == "not_applicable" else t["missing"] + " " + t["confirm"]))
        lines.append(f"| {item['element']}.{item['item']} | {st} | {', '.join(item['facts'][:6]) or '-'} | "
                     f"{item.get('standard') or '-'} |")
    lines.append("")
    title = "## 复现清单" if lang == "zh" else "## Reproducibility checklist"
    lines += [title, ""]
    for item in cov:
        if item["element"] in ("repro", "setup") or item["item"] in ("run_command", "dataset_version", "data_access"):
            mark = "x" if item["status"] == "present" else " "
            ev = ", ".join(item["facts"][:4]) if item["facts"] else t["confirm"]
            std = f" ({item['standard']})" if item.get("standard") else ""
            lines.append(f"- [{mark}] {item['element']}.{item['item']}{std}: {ev}")
    lines.append("")
    title = "## 待作者确认的问题" if lang == "zh" else "## Questions for the author"
    lines += [title, ""]
    for q in questions:
        lines.append(f"- **{q['id']}** ({q['priority']}, {q['type']} {q['ref']}): {q['question']}")
    if not questions:
        lines.append("- none" if lang == "en" else "- 无")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- skeleton draft
SKELETON_HEADINGS = {
    "zh": [("steps", "1 方法流程"), ("setup", "2 实验设置"), ("parameters", "3 参数"), ("data", "4 数据集与划分"),
           ("controls", "5 对照实验"), ("repro", "6 可复现性与限制"), ("questions", "7 待作者确认事项")],
    "en": [("steps", "1 Procedure"), ("setup", "2 Experimental setup"), ("parameters", "3 Parameters"),
           ("data", "4 Data"), ("controls", "5 Baselines and controls"),
           ("repro", "6 Reproducibility and limitations"), ("questions", "7 Items for author confirmation")],
}
LINE_LABELS = {
    "zh": {"confirm": "【待作者确认】", "conflict": "【材料冲突，待作者确认】"},
    "en": {"confirm": "[TO CONFIRM]", "conflict": "[CONFLICTING SOURCES - TO CONFIRM]"},
}
SKIP_IN_SKELETON = {"author_open_note", "log_anomaly", "table_columns", "environment_file", "budget_parity",
                    "statistics_note", "limitation_note", "version_mention"}


def fact_line(f, lang):
    scope = f" ({f['scope']})" if f["scope"] and f["scope"] not in ("code", "cli", "notes", "table") else ""
    label = f"{f['name']}{scope}"
    # a label must not carry numbers of its own, or the audit reads them as claims
    label = re.sub(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", "#", label)
    return f"- {label}: {f['value'][:120]} [{f['id']}]"


def build_skeleton(facts, conflicts, cov, questions, lang, draft_issues):
    """A complete, audit-clean draft built only from facts. The agent rewrites each section into prose."""
    lab = LINE_LABELS[lang]
    conflict_names = {c["name"]: c for c in conflicts}
    q_by_ref = {q["ref"]: q["id"] for q in questions}
    by_cat = {}
    seen = set()
    draft_files = {d["draft"].rsplit(":", 1)[0] for d in draft_issues}
    for f in facts:
        if f["name"] in SKIP_IN_SKELETON or f["name"] in conflict_names:
            continue
        if is_claim(f) or f["file"] in draft_files:
            continue
        key = (f["name"], f["scope"], f["value"])
        if key in seen:
            continue
        seen.add(key)
        cat = {"parameters": "parameters", "setup": "setup", "data": "data", "controls": "controls",
               "results": "controls", "repro": "repro", "anomaly": "repro"}.get(f["category"], "parameters")
        if f["name"] == "command":
            cat = "steps"
        by_cat.setdefault(cat, []).append(f)
    intro = ("<!-- 草稿骨架：由 mx_prepare.py 按材料生成。逐节改写为正文，保留每个 [F###] 标签与确认标记。 -->"
             if lang == "zh" else
             "<!-- Skeleton draft generated by mx_prepare.py from the materials. Rewrite each section into prose; "
             "keep every [F###] tag and marker. -->")
    title = "## 方法与实验" if lang == "zh" else "## Methods and Experiments"
    out = [intro, "", title, ""]
    for element, heading in SKELETON_HEADINGS[lang]:
        out += [f"### {heading}", ""]
        if element == "questions":
            for q in questions:
                out.append(f"- [{q['id']}] {q['question']}")
            out.append("")
            continue
        if element == "parameters":
            for name, c in conflict_names.items():
                sides = "; ".join(f"{v['value']} [{', '.join(v['facts'][:3])}]" for v in c["values"])
                out.append(f"- {name}: {sides} {lab['conflict']}({c['id']})")
        for f in by_cat.get(element, [])[:40]:
            out.append(fact_line(f, lang))
        for item in cov:
            if item["element"] == element and item["status"] == "missing":
                qid = q_by_ref.get(f"{item['element']}.{item['item']}", "")
                out.append(f"- {item['item']}: {lab['confirm']}" + (f"[{qid}]" if qid else ""))
        if element == "repro":
            for f in facts:
                if f["name"] in ("limitation_note", "log_anomaly"):
                    out.append(f"- {f['name']}: {f['value'][:150]} [{f['id']}]")
        if element == "controls" and draft_issues:
            pass
        out.append("")
    if draft_issues:
        hdr = "### 初稿修订要点" if lang == "zh" else "### Draft revision points"
        out += [hdr, ""]
        for d in draft_issues:
            qid = q_by_ref.get(d["draft"], "")
            mat = "; ".join(d["material"]) or ("材料无依据" if lang == "zh" else "no support in the materials")
            out.append(f"- {d['name']}: {d['type']}, {d['draft']}: {mat} {lab['confirm']}[{qid}]")
        out.append("")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- evidence pack
def evaluation_evidence(facts):
    labelled = {}
    result_tables = set()
    for fact in facts:
        if fact["category"] != "results":
            continue
        if fact["source_kind"] == "table" and fact["name"].startswith("result:"):
            result_tables.add(fact["file"])
        if fact["source_kind"] != "log":
            continue
        key = fact.get("raw_key") or fact["name"]
        match = LOG_METRIC_SPLIT.match(key)
        if not match:
            continue
        prefix = match[1].lower()
        split = "train" if prefix.startswith("train") else "test" if prefix.startswith("test") else "validation"
        coordinate = (fact["file"], split, key.lower())
        if coordinate not in labelled or labelled[coordinate]["line"] < fact["line"]:
            labelled[coordinate] = fact
    rows = []
    if labelled:
        rows.extend(["Latest extracted line for each labelled metric in its own log:", ""])
        for (_, split, _), fact in sorted(labelled.items())[:12]:
            rows.append(f"- {split}: `{fact.get('raw_key') or fact['name']}` = {fact['value']} "
                        f"[{fact['id']}] (`{fact['file']}:{fact['line']}`).")
        rows.append("")
    headers = [f for f in facts if f["name"] == "table_columns" and f["file"] in result_tables
               and len(f["value"]) < 200]
    for fact in headers[:6]:
        columns = {re.sub(r"[\s-]+", "_", col.strip().lower()) for col in fact["value"].split(",")}
        absent = []
        if not columns.intersection(SPLIT_COLUMNS):
            absent.append("no dedicated split column")
        if not columns.intersection(RUN_COUNT_COLUMNS):
            absent.append("no explicit run count column")
        if absent:
            rows.append(f"- Results table `{fact['file']}:{fact['line']}` [{fact['id']}] has "
                        f"{' and '.join(absent)}. Keep claims within the labelled columns and any separately cited evidence.")
    return rows


def build_pack(meta, facts, conflicts, cov, questions, materials, texts, max_chars=60000, draft_issues=()):
    out = [f"# Evidence pack for case {meta['case_id']}", "",
           f"Language: {meta['language']}. Output contract fields: {', '.join(meta['contract_fields']) or 'unknown'}.",
           "", "## Task", "", (meta["task_text"] or "(no task text found)")[:6000], "",
           "## Materials", "", "| File | Kind | Lines | Status |", "| --- | --- | --- | --- |"]
    for m in materials:
        out.append(f"| {m['file']} | {m['kind']} | {m.get('lines', '-')} | {m['status']} |")
    evaluation = evaluation_evidence(facts)
    if evaluation:
        out += ["", "## Evaluation evidence", "", *evaluation]
    out += ["", "## Facts (cite as [F###])", "", "| ID | Name | Scope | Value | Category | Source |",
            "| --- | --- | --- | --- | --- | --- |"]
    for f in facts:
        out.append(f"| {f['id']} | {md_escape(f['name'])} | {md_escape(f['scope'] or '-')} | "
                   f"{md_escape(f['value'][:100])} | {f['category']} | {f['file']}:{f['line']} |")
    out += ["", "## Conflicts (do not pick a value; mark it for the author)", ""]
    for c in conflicts:
        out.append(f"- {c['id']} {c['name']} ({c['severity']}): " +
                   "; ".join(f"{v['value']} at {', '.join(v['locations'][:3])}" for v in c["values"]))
    if not conflicts:
        out.append("- none")
    out += ["", "## Author draft vs materials (revise these; log each change in changes.md)", ""]
    out += [f"- {d['type']} {d['name']}: draft {d['draft']} \"{d['draft_text']}\"; materials: "
            f"{'; '.join(d['material']) or 'nothing'}" for d in draft_issues] or ["- no author draft, or no issue"]
    out += ["", "## Coverage gaps", ""]
    out += [f"- {c['element']}.{c['item']}" for c in cov if c["status"] == "missing"] or ["- none"]
    out += ["", "## Questions already generated", ""]
    out += [f"- {q['id']}: {q['question']}" for q in questions] or ["- none"]
    # short excerpts of notes and drafts so the writer sees author wording
    out += ["", "## Excerpts of notes and drafts (first lines)", ""]
    budget = max_chars - sum(len(x) + 1 for x in out)
    for m in materials:
        if m["kind"] in ("notes", "draft", "pdf") and m["file"] in texts and budget > 1500:
            snippet = "\n".join(f"{i:4d}: {ln}" for i, ln in enumerate(texts[m["file"]].splitlines()[:120], 1))
            snippet = snippet[: min(len(snippet), budget - 200, 12000)]
            out += [f"### {m['file']}", "", "```text", snippet, "```", ""]
            budget -= len(snippet) + 40
    text = "\n".join(out)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n(evidence pack truncated; read facts.json for the full list)\n"
    return text


# ---------------------------------------------------------------- main
def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=d["input"])
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--out", default=d["out"])
    ap.add_argument("--materials", action="append", default=[], help="extra material folder (repeatable)")
    ap.add_argument("--lang", choices=["zh", "en", "auto"], default="auto")
    args = ap.parse_args(argv)

    input_dir, work, out = Path(args.input), Path(args.work), Path(args.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    if not input_dir.exists():
        errors.append(f"input directory not found: {input_dir}")
        input_dir.mkdir(parents=True, exist_ok=True)

    case, case_path, task_text = find_case(input_dir)
    if not case:
        errors.append("case.json not found or not valid JSON")
    case_id = str(find_key(case, ["case_id", "caseId", "id"]) or (case_path.parent.name if case_path else "unknown"))
    contract = find_key(case, ["output_contract", "outputContract", "output_schema", "outputs"])
    fields, required = contract_fields(contract)
    instruction = find_key(case, ["task", "instruction", "instructions", "prompt", "requirements", "goal"])
    lang_basis = (task_text or "") + json.dumps(instruction, ensure_ascii=False) if instruction else task_text
    lang = args.lang if args.lang != "auto" else (
        str(find_key(case, ["language", "lang", "locale"]) or "").lower()[:2] or detect_language(lang_basis))
    if lang not in ("zh", "en"):
        lang = detect_language(lang_basis)

    files = inventory(input_dir, case, args.materials)
    author_draft = markdown_revision_target(input_dir, files, f"{task_text}\n{instruction or ''}", fields)
    facts, materials, texts = extract_all(files, input_dir, work, author_draft)
    conflicts = find_conflicts(facts)
    cov = coverage(facts, materials)
    draft_issues = check_drafts(facts, materials, texts) + check_counts(facts, materials, texts)
    questions = build_questions(conflicts, cov, facts, lang, draft_issues)

    meta = {
        "skill_version": VERSION, "prepared_at": now_iso(), "case_id": case_id, "language": lang,
        "case_file": str(case_path) if case_path else None, "contract_fields": fields,
        "contract_required": required, "contract_raw": contract, "task_text": task_text,
        "case_instruction": instruction, "materials": materials, "errors": errors,
    }
    if author_draft is not None:
        meta["markdown_revision"] = author_draft.relative_to(input_dir.resolve()).as_posix()
    write_json(work / "case_meta.json", meta)
    write_json(work / "facts.json", facts)
    write_json(work / "analysis.json", {"conflicts": conflicts, "coverage": cov, "questions": questions,
                                         "draft_issues": draft_issues})
    write_text(work / f"tables.{lang}.md", build_tables(facts, conflicts, cov, questions, lang))
    draft_path = work / "draft.md"
    coverage_path = draft_path
    if author_draft is not None:
        original_copy = work / "original_draft.md"
        if not original_copy.exists():
            shutil.copyfile(author_draft, original_copy)
        if not draft_path.exists():
            shutil.copyfile(original_copy, draft_path)
        coverage_path = work / "coverage_draft.md"
    if not coverage_path.exists():
        from mx_render import changes_table, render_draft  # noqa: E402
        try:
            first = render_draft(facts, conflicts, cov, questions, lang, draft_issues, is_claim)
        except Exception as exc:  # the bullet skeleton is the fallback
            errors.append(f"renderer failed, bullet skeleton used: {type(exc).__name__}: {exc}"[:200])
            first = build_skeleton(facts, conflicts, cov, questions, lang, draft_issues)
        write_text(coverage_path, first)
        if author_draft is None and draft_issues and not (work / "changes.md").exists():
            write_text(work / "changes.md", changes_table(draft_issues, lang))
    write_text(work / "evidence_pack.md", build_pack(meta, facts, conflicts, cov, questions, materials, texts,
                                                     draft_issues=draft_issues))
    try:
        from mx_render import unused_facts_table
        first_txt = read_text(work / "draft.md") if (work / "draft.md").exists() else ""
        write_text(work / "unused_facts.md", unused_facts_table(facts, cov, first_txt, lang, is_claim))
    except Exception as exc:
        errors.append(f"unused-facts table not written: {type(exc).__name__}")
    # an honest partial result exists from the first minute on
    from mx_finalize import EditedTexError, finalize  # noqa: E402
    try:
        finalize(work, out, partial=True)
    except EditedTexError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    missing = sum(1 for c in cov if c["status"] == "missing")
    summary = {"case_id": case_id, "language": lang, "materials": len(materials), "facts": len(facts),
               "conflicts": len(conflicts), "draft_issues": len(draft_issues), "missing_items": missing,
               "questions": len(questions),
               "errors": errors, "next": f"read {work / 'evidence_pack.md'} and {work / f'tables.{lang}.md'}, "
                                         f"then write {work / 'draft.md'}"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
