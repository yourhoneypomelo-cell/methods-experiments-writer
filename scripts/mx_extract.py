"""Extract sourced facts (name, value, file, line) from experiment materials.

Standard library only. Every fact keeps the exact file and line it came from, so the
section writer can cite it and the auditor can check it.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from mx_common import VERSION_RE, iter_numbers, read_text, rel

# ---------------------------------------------------------------- canonical names
SYNONYMS = {
    "lr": "learning_rate", "learning_rate": "learning_rate", "learningrate": "learning_rate", "base_lr": "learning_rate",
    "init_lr": "learning_rate", "max_lr": "learning_rate", "eta": "learning_rate", "学习率": "learning_rate",
    "bs": "batch_size", "batch_size": "batch_size", "batchsize": "batch_size", "train_batch_size": "batch_size",
    "per_device_train_batch_size": "batch_size", "批大小": "batch_size", "批量大小": "batch_size",
    "epochs": "epochs", "epoch": "epochs", "num_epochs": "epochs", "max_epochs": "epochs", "n_epochs": "epochs",
    "num_train_epochs": "epochs", "训练轮数": "epochs", "轮数": "epochs",
    "steps": "max_steps", "max_steps": "max_steps", "num_steps": "max_steps", "total_steps": "max_steps",
    "iterations": "max_steps", "max_iter": "max_steps", "n_iter": "max_steps",
    "seed": "seed", "seeds": "seed", "random_seeds": "seed", "random_seed": "seed", "random_state": "seed", "manual_seed": "seed", "rng_seed": "seed",
    "随机种子": "seed", "种子": "seed",
    "weight_decay": "weight_decay", "wd": "weight_decay", "l2": "weight_decay", "权重衰减": "weight_decay",
    "dropout": "dropout", "dropout_rate": "dropout", "drop_rate": "dropout", "p_dropout": "dropout",
    "momentum": "momentum", "beta1": "beta1", "beta2": "beta2", "eps": "epsilon", "epsilon": "epsilon",
    "warmup": "warmup", "warmup_steps": "warmup", "warmup_epochs": "warmup", "warmup_ratio": "warmup",
    "optimizer": "optimizer", "optim": "optimizer", "优化器": "optimizer",
    "scheduler": "lr_scheduler", "lr_scheduler": "lr_scheduler", "lr_schedule": "lr_scheduler",
    "test_size": "test_split", "test_ratio": "test_split", "test_split": "test_split", "test_frac": "test_split",
    "val_size": "val_split", "valid_size": "val_split", "val_ratio": "val_split", "validation_split": "val_split",
    "val_split": "val_split", "valid_ratio": "val_split", "val_frac": "val_split",
    "train_size": "train_split", "train_ratio": "train_split", "train_split": "train_split", "train_frac": "train_split",
    "n_splits": "folds", "folds": "folds", "k_fold": "folds", "kfold": "folds", "num_folds": "folds", "cv": "folds",
    "repeats": "repeats", "n_runs": "repeats", "num_runs": "repeats", "runs": "repeats", "n_repeats": "repeats",
    "n_trials": "repeats", "num_seeds": "repeats", "重复次数": "repeats",
    "hidden_size": "hidden_size", "hidden_dim": "hidden_size", "d_model": "hidden_size", "num_layers": "num_layers",
    "n_layers": "num_layers", "layers": "num_layers", "num_heads": "num_heads", "n_heads": "num_heads",
    "patience": "early_stopping_patience", "early_stopping_patience": "early_stopping_patience",
    "max_length": "max_length", "max_len": "max_length", "max_seq_length": "max_length", "seq_len": "max_length",
    "max_seq_len": "max_length", "max_source_length": "max_length",
    "temperature": "temperature", "gamma": "gamma", "alpha": "alpha", "beta": "beta", "lambda": "lambda",
    "gradient_accumulation_steps": "grad_accum", "grad_accum": "grad_accum", "clip_grad_norm": "grad_clip",
    "max_grad_norm": "grad_clip", "grad_clip": "grad_clip",
    "num_workers": "num_workers", "device": "device", "gpu": "gpu", "gpus": "gpu", "n_gpu": "gpu_count",
    "num_gpus": "gpu_count", "precision": "precision", "fp16": "precision", "amp": "precision", "dtype": "precision",
    "dataset": "dataset", "dataset_name": "dataset", "data": "dataset", "数据集": "dataset",
    "dataset_version": "dataset_version", "data_version": "dataset_version", "version": "version",
    "augment": "preprocessing", "augmentation": "preprocessing", "augmentations": "preprocessing",
    "transforms": "preprocessing", "transform": "preprocessing", "data_augmentation": "preprocessing",
    "normalize": "preprocessing", "tokenizer": "preprocessing", "数据增强": "preprocessing",
    "model": "model", "model_name": "model", "arch": "model", "architecture": "model", "backbone": "model",
    "algorithm": "model", "estimator": "model", "classifier": "model", "method_name": "model",
    "baseline": "baseline", "baselines": "baseline", "基线": "baseline", "对照": "baseline",
    "metric": "metric", "metrics": "metric", "eval_metric": "metric", "评价指标": "metric",
    "commit": "code_version", "git_commit": "code_version", "git_hash": "code_version", "revision": "code_version",
    "python": "python_version", "python_version": "python_version", "torch": "torch_version",
    "pytorch": "torch_version", "torch_version": "torch_version", "cuda": "cuda_version", "cuda_version": "cuda_version",
    "cudnn": "cudnn_version", "tensorflow": "tensorflow_version", "jax": "jax_version", "numpy": "numpy_version",
    "sklearn": "sklearn_version", "scikit-learn": "sklearn_version", "transformers": "transformers_version",
    "os": "os", "platform": "os", "cpu": "cpu", "ram": "memory", "memory": "memory", "hostname": "host",
    "shuffle": "shuffle", "stratify": "stratified", "stratified": "stratified",
    "split": "split_method", "split_type": "split_method", "split_method": "split_method",
    "split_strategy": "split_method", "split_ratio": "split_ratio", "splits": "split_ratio", "划分方式": "split_method",
    "wall_time": "wall_time", "wall time": "wall_time", "walltime": "wall_time", "train_time": "wall_time",
    "training time": "wall_time", "elapsed": "wall_time", "total time": "wall_time", "耗时": "wall_time",
    "runtime": "wall_time", "scan_rate": "scan_rate", "扫速": "scan_rate", "ir_compensation": "ir_compensation",
    "ir补偿": "ir_compensation", "electrode_area": "electrode_area", "电极面积": "electrode_area",
    "electrolyte": "electrolyte", "电解液": "electrolyte", "reference_electrode": "reference_electrode",
    "参比电极": "reference_electrode", "instrument": "instrument", "仪器": "instrument",
    # simulation and scientific computing
    "encut": "cutoff_energy", "ecutwfc": "cutoff_energy", "cutoff": "cutoff_energy", "ecut": "cutoff_energy",
    "cutoff_energy": "cutoff_energy", "截断能": "cutoff_energy", "ediff": "scf_tolerance", "conv_thr": "scf_tolerance",
    "ediffg": "force_tolerance", "kpoints": "kpoints", "k_points": "kpoints", "kpts": "kpoints", "k点": "kpoints",
    "timestep": "timestep", "timestep_fs": "timestep", "dt": "timestep", "potim": "timestep", "时间步长": "timestep",
    "temperature": "temperature", "temperature_k": "temperature", "temp": "temperature", "tebeg": "temperature",
    "t": "temperature", "温度": "temperature", "pressure": "pressure", "ensemble": "ensemble",
    "thermostat": "thermostat", "barostat": "barostat", "nsw": "max_steps", "nsteps": "max_steps",
    "supercell": "supercell", "functional": "functional", "gga": "functional", "xc": "functional",
    "ldauu": "hubbard_u", "hubbard_u": "hubbard_u", "smearing": "smearing", "ismear": "smearing_method",
    "sigma": "smearing_width", "basis": "basis_set", "basis_set": "basis_set", "force_field": "force_field",
    "forcefield": "force_field", "rcut": "cutoff_radius", "rcut_smth": "cutoff_radius_smooth",
    "cutoff_radius": "cutoff_radius", "software": "software", "code": "software", "nodes": "nodes",
    "np": "processes", "ntasks": "processes", "cores": "processes", "structure": "structure_source",
    "num_samples": "num_samples", "n_samples": "num_samples", "size": "size", "samples": "num_samples",
    # observation and table-dump columns (FITS headers, instrument exports)
    "exptime": "exposure_time", "exposure_time": "exposure_time", "exposure": "exposure_time",
    "date-obs": "observation_date", "date_obs": "observation_date", "obs_date": "observation_date",
    "filter": "filter_band", "band": "filter_band", "telescop": "telescope", "telescope": "telescope",
    "instrume": "instrument", "instrument": "instrument", "airmass": "airmass", "object": "object_id",
    "object_id": "object_id", "date": "observation_date", "obs_time": "observation_date",
    # MD / GROMACS / LAMMPS / NAMD dialect: thermostat, barostat, water, constraints, cutoffs
    "tcoupl": "thermostat", "thermostat_type": "thermostat", "tc_grps": "tcoupl_groups", "tau_t": "tau_t",
    "tau-t": "tau_t", "tau_temperature": "tau_t", "ref_t": "temperature", "ref-t": "temperature",
    "ref_temperature": "temperature", "gen_temp": "temperature", "gen-temp": "temperature", "temp": "temperature",
    "pcoupl": "barostat", "pcoupltype": "barostat_type", "pcoupl_type": "barostat_type", "tau_p": "tau_p",
    "tau-p": "tau_p", "ref_p": "pressure", "ref-p": "pressure", "ref_pressure": "pressure",
    "compressibility": "compressibility", "constraints": "constraints", "constraint_algorithm": "constraint_algo",
    "constraint-algorithm": "constraint_algo", "lincs_iter": "lincs_iter", "lincs_order": "lincs_order",
    "coulombtype": "electrostatics", "coulomb_type": "electrostatics", "vdwtype": "vdw_type", "vdw_type": "vdw_type",
    "rcoulomb": "cutoff_radius", "rvdw": "vdw_cutoff", "rlist": "neighbor_cutoff", "cutoff-scheme": "cutoff_scheme",
    "cutoff_scheme": "cutoff_scheme", "pme_order": "pme_order", "fourierspacing": "fourier_spacing",
    "integrator": "integrator", "nstxout": "nstxout", "nstvout": "nstvout", "nstenergy": "nstenergy",
    "nstlog": "nstlog", "nstxout-compressed": "nstxout_compressed", "nstxout_compressed": "nstxout_compressed",
    "gen_vel": "gen_vel", "gen_seed": "seed", "gen-seed": "seed", "ld_seed": "seed", "continuation": "continuation",
    "emtol": "force_tolerance", "emstep": "em_step", "define": "free_energy_deffnm", "water": "water_model",
    "water_model": "water_model", "dispcorr": "dispersion_correction", "disp-correction": "dispersion_correction",
    "pair_style": "pair_style", "bond_style": "bond_style", "angle_style": "angle_style", "dihedral_style": "dihedral_style",
    "improper_style": "improper_style", "kspace_style": "electrostatics", "special_bonds": "special_bonds",
    "thermo": "thermo_freq", "thermo_style": "thermo_style", "velocity": "velocity_init", "timestep_ns": "timestep",
    "run": "run_steps", "steps_md": "max_steps", "nsteps_md": "max_steps", "tdamp": "tau_t", "pdamp": "tau_p",
    "tdamp_fs": "tau_t", "pdamp_fs": "tau_p", "temp_target": "temperature", "pair_coeff": "pair_coeff",
}

CATEGORY = {
    "parameters": {"learning_rate", "batch_size", "epochs", "max_steps", "weight_decay", "dropout", "momentum",
                   "beta1", "beta2", "epsilon", "warmup", "optimizer", "lr_scheduler", "hidden_size", "num_layers",
                   "num_heads", "early_stopping_patience", "max_length", "temperature", "gamma", "alpha", "beta",
                   "lambda", "grad_accum", "grad_clip", "precision"},
    "simulation": {"cutoff_energy", "scf_tolerance", "force_tolerance", "kpoints", "timestep", "temperature",
                   "pressure", "ensemble", "thermostat", "barostat", "supercell", "functional", "hubbard_u",
                   "smearing", "smearing_method", "smearing_width", "basis_set", "force_field", "cutoff_radius",
                   "cutoff_radius_smooth", "scan_rate", "ir_compensation", "electrode_area", "electrolyte",
                   "reference_electrode", "hydrothermal_temperature", "annealing_temperature",
                   "calcination_temperature", "drying_condition", "potential_window"},
    "setup": {"seed", "repeats", "nodes", "processes", "software", "wall_time", "instrument", "gpu", "gpu_count", "device", "cpu", "memory", "os", "host", "python_version",
              "exposure_time", "observation_date", "filter_band", "telescope", "airmass", "object_id",
              "torch_version", "cuda_version", "cudnn_version", "tensorflow_version", "jax_version", "numpy_version",
              "sklearn_version", "transformers_version", "package_version", "num_workers", "hardware"},
    "data": {"dataset", "dataset_version", "test_split", "val_split", "train_split", "folds", "shuffle", "stratified",
             "split_method", "split_ratio",
             "num_samples", "num_features", "filtered_out", "reference_release", "reference_file", "read_length",
             "layout", "exclusion", "cluster_count", "notebook_plan", "plan_vs_code", "num_classes", "class_balance",
             "size", "split_count", "data_source", "preprocessing"},
    "controls": {"baseline", "metric", "model", "result"},
    "repro": {"code_version", "command", "environment_file", "data_access", "version", "license"},
}

FIELD_RX = [
    (re.compile(r"(\d+)\s*(?:个\s*)?(?:小区|plot|quadrat|样方|地块|block|block[s]?\s+of)", re.I), "num_samples",
     "plots"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:m2|m²|㎡)\s*(?:\/\s*(?:小区|plot))", re.I), "area", "plot_area"),
    (re.compile(r"(?:小区面积|plot (?:area|size))\s*[:：为]?\s*(\d+(?:\.\d+)?)\s*(?:m2|m²|㎡)", re.I), "area",
     "plot_area"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*(?:kg\s*(?:N\s*)?\/\s*ha|kg\s*hm-?2)", re.I), "fertilizer_rate", "rate"),
    (re.compile(r"(\d+)\s*(?:个\s*)?(?:区组|replicate[s]?|重复|blocks?)\b", re.I), "repeats", "blocks"),
    (re.compile(r"scale\s*(?:of)?\s*(\d+(?:\.\d+)?)\s*(?:arcsec|\"/px|\"/pixel)", re.I), "plate_scale", "imaging"),
    (re.compile(r"\bgain\s*=\s*(\d+(?:\.\d+)?)", re.I), "detector_gain", "ccd"),
]

SKIP_KEYS = {"id", "name", "path", "dir", "file", "url", "help", "type", "default", "description", "note", "notes",
             "time", "date", "timestamp", "step", "iter", "line", "config", "config_file", "cfg", "todo", "fixme",
             "info", "debug", "warning", "error", "log", "output_dir", "save_dir", "log_dir", "out_dir",
             "class", "kind", "index", "parent", "children", "axis", "extent", "plot",
             "collect", "defaults", "mode", "stage", "phase", "callable", "module", "backend", "device_index"}

GPU_RE = re.compile(r"\b(?:NVIDIA\s+)?(?:GeForce\s+)?(?:Tesla\s+)?(?:RTX\s?\d{4}\w*(?:\s?Ti)?|GTX\s?\d{3,4}\w*|"
                    r"A100(?:[- ]\w+)?|H100(?:[- ]\w+)?|H800|A800|V100(?:[- ]\w+)?|A6000|A40|A10G?|L4|L40S?|T4|P100|"
                    r"K80|TITAN\s?\w+|MI\d{3}X?|Ascend\s?\d+\w*)\b", re.I)
CPU_RE = re.compile(r"\b(?:Intel\(R\)\s+)?(?:Xeon|Core\(TM\)|Core)\s?[\w() -]{2,40}?(?:CPU\s?@\s?[\d.]+\s?GHz)?|"
                    r"\bAMD\s+(?:EPYC|Ryzen|Threadripper)\s?[\w -]{1,20}|\bApple\s+M\d\w*", re.I)
CPU_LINE_RE = re.compile(r"^\s*(?:CPU|Processor|processors?|Host|Node(?: type)?)\s*[:=]\s*(.+?)\s*$", re.I)
HW_LINE_RE = re.compile(r"^\s*(?:RAM|Memory|MEM|GPU|GPUs|Accelerator|Interconnect)\s*[:=]\s*(.+?)\s*$", re.I)
PKG_LINE_RE = re.compile(r"^\s*-?\s*([A-Za-z][\w.\-]*)\s*(==|=|>=|<=|~=|@)\s*([\w.\-+]+)\s*$")
COMMAND_RE = re.compile(r"^\s*(?:\$\s*|>\s*)?((?:CUDA_VISIBLE_DEVICES=\S+\s+)?(?:python3?|torchrun|accelerate|"
                        r"deepspeed|bash|sh|srun|sbatch|julia|Rscript|make|mpirun|lmp|vasp\S*|gmx)\b[^\n]{0,300})")
CLI_FLAG_RE = re.compile(r"--([A-Za-z][\w\-]*)(?:[ =]+)([^\s\-][^\s]*|-?\d[^\s]*)")
KV_RE = re.compile(r"(?P<key>[A-Za-z一-鿿_][\w一-鿿 .\-/]{0,40}?)\s*(?:=|:|：)\s*(?P<val>[^,;|\s][^,;|]{0,80}?)\s*(?=$|[,;|]|\s{2,})")
KWARG_RE = re.compile(r"\b([A-Za-z_]\w*)\s*=\s*(\"[^\"\n]{0,80}\"|'[^'\n]{0,80}'|[-+]?\d[\d_.eE+\-]*|True|False|None)")
SEED_CALL_RE = re.compile(r"\b(?:manual_seed(?:_all)?|seed|set_seed|seed_everything|set_random_seed|PRNGKey)\s*\(\s*(\d+)\s*\)")
ARGPARSE_RE = re.compile(r"add_argument\(\s*['\"]-{1,2}([\w\-]+)['\"](?:\s*,\s*['\"]-{1,2}[\w\-]+['\"])*(?P<rest>[^\n]*)")
DEFAULT_RE = re.compile(r"default\s*=\s*(\"[^\"]*\"|'[^']*'|[^,)\s]+)")
COMMIT_RE = re.compile(r"\b(?:commit|git|revision|hash|sha)\b[^\n]{0,20}?\b([0-9a-f]{7,40})\b", re.I)
URL_RE = re.compile(r"(https?://[^\s)\]>'\"]+|doi:\s?10\.\d{4,9}/[^\s]+|\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
OPT_NAME_RE = re.compile(r"\b(?:optim\.|optimizers\.|keras\.optimizers\.)?(AdamW|Adam|SGD|RMSprop|Adagrad|Adadelta|LAMB|Lion|LBFGS|Adafactor)\b")
STAT_RE = re.compile(r"(±|\+/-|\bstd\b|standard deviation|标准差|置信区间|confidence interval|\bCI\b|t-test|t 检验|"
                     r"wilcoxon|p\s?[<=]\s?0\.\d+|significan|显著性|bootstrap|mean of \d+|均值)", re.I)
BUDGET_RE = re.compile(r"(same|equal|identical|matched)\s+(budget|compute|epochs|steps|hyper-?parameters|settings|"
                       r"training)|相同(的)?(预算|计算量|训练轮数|超参数|设置)|同预算|同等(条件|预算)", re.I)
LIMIT_RE = re.compile(r"\b(limitation|fails? (?:when|on|for)|does not (?:generalize|apply)|only (?:tested|evaluated)|"
                      r"out[- ]of[- ]distribution|caveat|threat)|局限|限制|失效|不适用|仅在.*(测试|评估|验证)", re.I)
PREPROC_RE = re.compile(r"\b(normaliz|standardiz|tokeniz|augment|resiz|crop|filter|dedup|clean|impute|"
                        r"one-hot|downsampl|upsampl|preprocess)|预处理|归一化|标准化|清洗|去重|增强|过滤", re.I)

SIM_INPUT_NAMES = {"INCAR", "KPOINTS", "POSCAR", "POTCAR", "CONTCAR", "CONTROL", "INPUT", "PARAMS", "MDIN"}
SIM_INPUT_EXT = {".mdp", ".inp", ".gjf", ".com", ".fdf", ".lmp", ".param", ".namd", ".conf", ".nml", ".par"}
CODE_EXT = {".py", ".ipynb", ".r", ".jl", ".m", ".sh", ".bash", ".slurm", ".sbatch", ".c", ".cpp", ".f90", ".js", ".ts"}
CONFIG_EXT = {".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".conf", ".env", ".properties", ".in", ".mdp"}
LOG_EXT = {".log", ".out", ".err", ".stdout", ".stderr"}
TABLE_EXT = {".csv", ".tsv"}
DOC_EXT = {".md", ".txt", ".rst", ".tex", ".html", ".htm", ".docx", ".pdf", ".xlsx"}


COLUMN_TABLE_RE = re.compile(r"^\s*\S+(?:\s{2,}\S+){2,}\s*$")


def looks_like_columns(text: str) -> bool:
    """A data table: >=3 rows with the same field count, not one long sentence."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:8]
    counts = [len(re.split(r"\s{2,}", ln.lstrip("# ").strip())) for ln in lines]
    if len(lines) < 3:
        return False
    common = max(set(counts), key=counts.count)
    return common >= 3 and counts.count(common) >= len(lines) - 1


def classify(path: Path, text: str = "") -> str:
    name = path.name.lower()
    ext = path.suffix.lower()
    if text and ext in (".txt", "") and looks_like_columns(text):
        return "table"  # a whitespace-aligned table saved as plain text
    if ext in CONFIG_EXT and name not in {"environment.yml", "environment.yaml", "conda.yaml", "package.json",
                                          "pipfile", "pyproject.toml"}:
        if ext != ".toml" or name in {"pyproject.toml", "setup.cfg"}:
            if name not in {"pipfile"}:
                return "config"
    if name in {"requirements.txt", "environment.yml", "environment.yaml", "pyproject.toml", "setup.cfg",
                "pipfile", "conda.yaml", "dockerfile", "pip_freeze.txt", "package.json"} or "requirements" in name:
        return "environment"
    if ext in LOG_EXT or re.search(r"(^|[_\-.])(log|stdout|stderr|train_log|output)([_\-.]|$)", name):
        return "log"
    if name.upper() in SIM_INPUT_NAMES or ext in SIM_INPUT_EXT:
        return "config"
    if ext in CODE_EXT:
        return "code"
    if ext in CONFIG_EXT:
        return "config"
    if ext in TABLE_EXT or re.search(r"\.(csv|tsv)\.txt$", name):
        return "table"  # a table renamed .txt to pass a packaging allowlist is still a table
    if ext == ".pdf":
        return "pdf"
    if ext in DOC_EXT:
        if re.search(r"draft|manuscript|paper|section|method|稿|论文|方法", name):
            return "draft"
        return "notes"
    return "other"


def canonical(key: str) -> tuple[str, str]:
    """Return (canonical_name, scope) for a raw key such as 'optimizer.lr' or 'Learning rate'."""
    raw = key.strip().strip("'\"`*-").strip()
    parts = [x for x in re.split(r"[./]|::", raw) if x]
    if len(parts) >= 2 and parts[-1].lower() in ("version", "ver", "release", "版本"):
        parent = re.sub(r"[\s\-]+", "_", parts[-2].strip().lower())
        if SYNONYMS.get(parent) == "dataset" or parent in ("data", "dataset", "数据集"):
            return "dataset_version", ".".join(parts[:-2])
        return "package_version", parent
    if len(parts) >= 2 and parts[-1].lower() in ("name", "type", "kind", "class", "id", "value"):
        parent = re.sub(r"[\s\-]+", "_", parts[-2].strip().lower())
        if parent in SYNONYMS:
            return SYNONYMS[parent], ".".join(parts[:-2])
    leaf = parts[-1] if parts else raw
    scope = ".".join(p for p in parts[:-1] if p)
    norm = re.sub(r"[\s\-]+", "_", leaf.strip().lower())
    norm = norm.lstrip("_")
    if norm in SYNONYMS:
        return SYNONYMS[norm], scope
    if norm in ("release", "build", "assembly", "genome", "annotation") and re.search(r"\b(ref|reference|genome|assembly|annotation|transcriptome|物种|参考)\b", scope, re.I):
        if norm == "release":
            return "reference_release", f"{scope}.{norm}".strip(".")
        return "reference_build", f"{scope}.{norm}".strip(".")
    for word in ("learning_rate", "batch_size", "weight_decay", "random_seed", "dropout", "epochs"):
        if norm.endswith(word):
            return SYNONYMS.get(word, word), (scope + "." if scope else "") + norm[: -len(word)].strip("_")
    if norm.endswith("_version") and len(norm) > 8:
        return "package_version", norm[:-8]
    return norm, scope


def category_of(name: str, value: str = "", kind: str = "") -> str:
    for cat, names in CATEGORY.items():
        if name in names:
            return "parameters" if cat == "simulation" else cat
    if kind == "config" and re.fullmatch(r"[-+]?[\d.]+(?:[eE][-+]?\d+)?|\.?(true|false)\.?|[\d.,\s]+", str(value).strip(),
                                          re.I):
        return "parameters"
    if re.search(r"(acc|accuracy|f1|auc|loss|rmse|mae|bleu|rouge|map|precision_score|recall|r2|mse|ppl|perplexity|"
                 r"error|score)$", name):
        return "results"
    return "other"


def scan_field_units(store, path, line, i, kind, method):
    """Field and wet-lab protocols state sizes and rates in running text ("4 个区组", "30 m²", "225 kg/ha")."""
    for rx, name, scope in FIELD_RX:
        for m in rx.finditer(line):
            store.add(key=name, value=m.group(1), path=path, line=i, kind=kind, evidence=line, name=name,
                      scope=scope, category="data" if name in ("num_samples", "area") else "parameters",
                      method=method)


def clean_value(val: str) -> str:
    v = val.strip().rstrip(",;").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"`":
        v = v[1:-1]
    return v.strip()


class FactStore:
    def __init__(self, root: Path):
        self.root = root
        self.facts: list[dict] = []
        self._seen: set = set()

    def add(self, *, key: str, value, path: Path, line: int, kind: str, evidence: str, name: str | None = None,
            scope: str | None = None, category: str | None = None, method: str = "parsed") -> None:
        value = clean_value(str(value))
        if value == "" or len(value) > 200:
            return
        cname, cscope = canonical(key) if name is None else (name, scope or "")
        if cname in SKIP_KEYS or not cname:
            return
        source = rel(path, self.root)
        sig = (cname, cscope, value, source, line)
        if sig in self._seen:
            return
        self._seen.add(sig)
        self.facts.append({
            "id": "",
            "name": cname,
            "raw_key": key.strip()[:80],
            "scope": cscope if scope is None else scope,
            "value": value,
            "category": category or category_of(cname, value, kind),
            "source_kind": kind,
            "file": source,
            "line": line,
            "evidence": evidence.strip()[:240],
            "method": method,
        })

    def finalize(self) -> list[dict]:
        order = {"config": 0, "log": 1, "code": 2, "environment": 3, "table": 4, "notes": 5, "draft": 6, "pdf": 7}
        self.facts.sort(key=lambda f: (order.get(f["source_kind"], 9), f["file"], f["line"]))
        for i, f in enumerate(self.facts, 1):
            f["id"] = f"F{i:03d}"
        return self.facts


# ---------------------------------------------------------------- text loaders
def pdf_text(path: Path, workdir: Path) -> tuple[str, str]:
    """Return (text, method). Tries pdftotext, then pypdf, then fitz."""
    if shutil.which("pdftotext"):
        out = workdir / "pdf_text" / (path.stem + ".txt")
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["pdftotext", "-layout", str(path), str(out)], check=True, timeout=120,
                           capture_output=True)
            return read_text(out), "pdftotext"
        except Exception:
            pass
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        return "\n".join((p.extract_text() or "") + "\n\f" for p in reader.pages), "pypdf"
    except Exception:
        pass
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        return "\n".join(page.get_text() + "\n\f" for page in doc), "pymupdf"
    except Exception:
        return "", "unavailable"


def docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    except Exception:
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", re.sub(r"&amp;", "&", text)))


def xlsx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sx = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
                shared = [re.sub(r"<[^>]+>", "", s) for s in re.findall(r"<si>(.*?)</si>", sx, re.S)]
            rows = []
            for name in sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet")):
                sheet = zf.read(name).decode("utf-8", errors="replace")
                for row in re.findall(r"<row[^>]*>(.*?)</row>", sheet, re.S):
                    cells = []
                    for attrs, body in re.findall(r"<c([^>]*)>(.*?)</c>", row, re.S):
                        v = re.search(r"<v>(.*?)</v>", body, re.S)
                        val = v.group(1) if v else re.sub(r"<[^>]+>", "", body)
                        if 't="s"' in attrs and val.isdigit() and int(val) < len(shared):
                            val = shared[int(val)]
                        cells.append(val)
                    rows.append(",".join(cells))
            return "\n".join(rows)
    except Exception:
        return ""


def ipynb_text(path: Path, offsets: dict | None = None) -> str:
    """Source and saved outputs of every cell, one line each.

    When `offsets` is given it is filled with {"code": [line numbers of code cells], "out": [...]}
    so a fact read from the flattened text can be attributed to a stored output, not just source.
    """
    try:
        nb = json.loads(read_text(path))
    except Exception:
        return ""
    lines = []
    code_at, out_at = [], []

    def add(block, tag):
        for ln in block.splitlines():
            lines.append(ln)
            (code_at if tag in ("code", "md") else out_at).append(len(lines))

    for cell in nb.get("cells", []):
        src = cell.get("source", [])
        src = "".join(src) if isinstance(src, list) else str(src)
        if src.strip():
            add(src, "code" if cell.get("cell_type") == "code" else "md")
        for out in cell.get("outputs", []):
            txt = out.get("text") or out.get("data", {}).get("text/plain", [])
            txt = "".join(txt) if isinstance(txt, list) else str(txt)
            if txt.strip():
                add(txt, "out")
    if offsets is not None:
        offsets["code"] = code_at
        offsets["out"] = out_at
    return "\n".join(lines)


def load_text(path: Path, kind: str, workdir: Path) -> tuple[str, str]:
    ext = path.suffix.lower()
    if kind == "pdf":
        return pdf_text(path, workdir)
    if ext == ".docx":
        return docx_text(path), "docx-xml"
    if ext == ".xlsx":
        return xlsx_text(path), "xlsx-xml"
    if ext == ".ipynb":
        return ipynb_text(path), "ipynb-json"
    return read_text(path), "text"
