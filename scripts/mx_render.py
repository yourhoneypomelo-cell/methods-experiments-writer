"""Render a readable first draft of the section from facts only.

Every sentence cites the facts it uses, conflicts show every side with the conflict marker, gaps get the
confirmation marker and their question ID. The draft passes mx_audit.py as written, so a usable section exists
even if the agent never edits it. The agent then improves wording and order.
"""
from __future__ import annotations

import re
from pathlib import Path

from mx_duration import configured_mdp_spans

LABELS = {
    "zh": {
        "learning_rate": "学习率", "batch_size": "批大小", "epochs": "训练轮数", "max_steps": "最大步数",
        "optimizer": "优化器", "weight_decay": "权重衰减", "dropout": "dropout", "momentum": "动量",
        "lr_scheduler": "学习率调度", "warmup": "预热", "hidden_size": "隐藏维度", "num_layers": "层数",
        "num_heads": "注意力头数", "early_stopping_patience": "早停耐心值", "max_length": "最大长度",
        "seed": "随机种子", "repeats": "重复次数", "gpu": "GPU", "device": "计算设备", "dataset": "数据集",
        "dataset_version": "数据集版本", "split_method": "划分方式", "split_ratio": "划分比例",
        "num_samples": "样本数", "model": "模型", "baseline": "基线", "metric": "评价指标",
        "code_version": "代码版本", "command": "运行命令", "cutoff_energy": "截断能", "kpoints": "k 点",
        "timestep": "时间步长", "temperature": "温度", "ensemble": "系综", "thermostat": "恒温器",
        "functional": "交换关联泛函", "hubbard_u": "Hubbard U", "scf_tolerance": "电子步收敛标准",
        "supercell": "超胞", "scan_rate": "扫速", "ir_compensation": "iR 补偿", "electrode_area": "电极面积",
        "hydrothermal_temperature": "水热温度", "hydrothermal_time": "水热时间", "instrument": "仪器",
        "python_version": "Python", "torch_version": "PyTorch", "cuda_version": "CUDA", "data_source": "数据来源",
        "wall_time": "运行时间", "test_split": "测试集比例", "val_split": "验证集比例", "train_split": "训练集比例",
        "drying_condition": "干燥条件", "area": "面积/小区面积", "exposure_time": "曝光时间", "filter_band": "滤光片", "telescope": "望远镜", "airmass": "大气质量", "observation_date": "观测时间", "object_id": "观测对象", "fertilizer_rate": "施肥量", "split_count": "划分数", "read_length": "读长", "layout": "布局", "cluster_count": "聚类数", "reference_release": "参考基因组版本", "reference_file": "参考注释文件", "event_count": "事件数", "reported_count": "报告数值", "software_versions": "软件与固件版本", "dataset_name": "数据集名称", "dataset_version": "数据集版本",
        "preprocessing": "预处理", "same_budget": "同预算比较", "statistics": "统计方式", "baseline": "基线",
        "limitations": "限制条件", "data_access": "数据获取方式", "environment_file": "环境文件",
        "code_version": "代码版本", "repeats": "重复次数", "random_seed": "随机种子", "hyperparameter_search":
        "超参数搜索", "compute_budget": "算力预算", "effect_size": "效应量", "instrument": "仪器",
        "analysis_software": "分析软件", "leakage": "数据泄漏检查", "exclusion": "数据剔除", "subset_use":
        "子集使用", "ablation": "消融实验", "normalization_basis": "归一化基准", "metric": "评价指标",
        "run_command": "运行命令", "entry_code": "代码入口", "tuning_budget": "调参预算", "ablation_list": "消融列表",
        "per_run_variance": "多次运行方差", "dataset_size": "数据集规模", "split": "数据划分",
        "ref_t": "参考温度", "tau_t": "恒温耦合时间常数", "tcoupl": "恒温器", "pcoupl": "恒压器", "barostat": "压力耦合",
        "tau_p": "压力耦合时间常数", "ref_p": "参考压力", "pressure": "压力", "constraints": "键约束",
        "constraint_algo": "约束算法", "electrostatics": "静电方法", "vdw_cutoff": "范德华截断", "cutoff_radius":
        "截断半径", "force_field": "力场", "water_model": "水模型", "integrator": "积分器", "hardware": "硬件",
        "workflow_manager": "流程管理", "reference_file": "参考文件", "read_length": "读长", "rows": "行数",
        "columns": "列", "folds": "折数", "web": "交叉验证折数", "concentration": "浓度", "duration": "时长",
        "pressure_unit": "压力", "phenomena": "现象", "nan": "NaN 异常", "dispersion_correction": "色散校正",
    },
    "en": {
        "learning_rate": "learning rate", "batch_size": "batch size", "epochs": "epochs", "max_steps": "maximum steps",
        "optimizer": "optimizer", "weight_decay": "weight decay", "dropout": "dropout", "momentum": "momentum",
        "lr_scheduler": "learning-rate schedule", "warmup": "warm-up", "hidden_size": "hidden size",
        "num_layers": "number of layers", "num_heads": "attention heads", "early_stopping_patience":
        "early-stopping patience", "max_length": "maximum length", "seed": "random seed", "repeats": "runs per setting",
        "gpu": "GPU", "device": "device", "dataset": "dataset", "dataset_version": "dataset version",
        "split_method": "split method", "split_ratio": "split ratio", "num_samples": "samples", "model": "model",
        "baseline": "baselines", "metric": "metrics", "code_version": "code version", "command": "command",
        "cutoff_energy": "plane-wave cutoff", "kpoints": "k-point mesh", "timestep": "time step",
        "temperature": "temperature", "ensemble": "ensemble", "thermostat": "thermostat", "functional": "functional",
        "hubbard_u": "Hubbard U", "scf_tolerance": "electronic convergence", "supercell": "supercell",
        "scan_rate": "scan rate", "ir_compensation": "iR compensation", "electrode_area": "electrode area",
        "hydrothermal_temperature": "hydrothermal temperature", "hydrothermal_time": "hydrothermal time",
        "instrument": "instrument", "python_version": "Python", "torch_version": "PyTorch", "cuda_version": "CUDA",
        "data_source": "data source", "wall_time": "run time", "test_split": "test fraction",
        "val_split": "validation fraction", "train_split": "training fraction",
        "ref_t": "reference temperature", "tau_t": "thermostat coupling constant", "tcoupl": "thermostat",
        "pcoupl": "pressure coupling", "barostat": "barostat", "tau_p": "barostat coupling constant",
        "ref_p": "reference pressure", "pressure": "pressure", "constraints": "bond constraints",
        "constraint_algo": "constraint algorithm", "electrostatics": "electrostatics", "vdw_cutoff": "van der Waals cutoff",
        "cutoff_radius": "cutoff radius", "force_field": "force field", "water_model": "water model",
        "integrator": "integrator", "hardware": "hardware", "workflow_manager": "workflow manager",
        "reference_file": "reference file", "read_length": "read length", "folds": "folds", "area": "area", "exposure_time": "exposure time", "filter_band": "filter", "telescope": "telescope", "airmass": "airmass", "observation_date": "observation date", "object_id": "object", "fertilizer_rate": "application rate", "split_count": "split count", "layout": "layout", "cluster_count": "clusters", "reference_release": "reference release", "event_count": "events", "reported_count": "reported value",
        "dispersion_correction": "dispersion correction",
    },
}
TEXT = {
    "zh": {"title": "## 方法与实验", "confirm": "【待作者确认】", "conflict": "【材料冲突，待作者确认】",
           "procedure": "### 1 方法流程", "setup": "### 2 实验设置", "params": "### 3 参数",
           "data": "### 4 数据集与划分", "controls": "### 5 对照实验与结果", "repro": "### 6 可复现性与限制",
           "questions": "### 7 待作者确认事项", "revision": "### 附：初稿修订记录",
           "run_cmd": "实验运行命令为 {v} {t}。", "other": "其余记录的设置见下表。",
           "tbl_head": "| 名称 | 取值 | 来源 |", "res_head": "| 方法 | {cols} |",
           "limits": "限制与失效场景：", "checklist": "复现清单：",
           "conf_in": "{label}在 {a} 中为 {va} {ta}，在 {b} 中为 {vb} {tb}{more}{mark}({cid})。",
           "missing": "{label}：材料中未给出{mark}{q}。", "sw": "软件环境：", "hw": "硬件：",
           "step_from_notes": "按实验记录，操作步骤如下（原文引用，单位与数值未改动）：",
           "orig": "初稿原文", "rev": "修订依据", "draft_q": "见问题"},
    "en": {"title": "## Methods and Experiments", "confirm": "[TO CONFIRM]",
           "conflict": "[CONFLICTING SOURCES - TO CONFIRM]", "procedure": "### 1 Procedure",
           "setup": "### 2 Experimental setup", "params": "### 3 Parameters", "data": "### 4 Data",
           "controls": "### 5 Baselines, controls and results", "repro": "### 6 Reproducibility and limitations",
           "questions": "### 7 Items for author confirmation", "revision": "### Appendix: revisions to the author draft",
           "run_cmd": "The experiment is run with {v} {t}.", "other": "Other recorded settings are listed below.",
           "tbl_head": "| Name | Value | Source |", "res_head": "| Method | {cols} |",
           "limits": "Limitations and failure cases:", "checklist": "Reproducibility checklist:",
           "conf_in": "The {label} is {va} {ta} in {a} but {vb} {tb} in {b}{more}{mark}({cid}).",
           "missing": "{label}: not given in the materials {mark}{q}.", "sw": "Software:", "hw": "Hardware:",
           "step_from_notes": "Following the laboratory record, the procedure is (quoted, values unchanged):",
           "orig": "draft text", "rev": "basis for the revision", "draft_q": "see question"},
}
PARAM_ORDER = ["model", "optimizer", "learning_rate", "lr_scheduler", "warmup", "batch_size", "epochs", "max_steps",
               "weight_decay", "momentum", "dropout", "hidden_size", "num_layers", "num_heads", "max_length",
               "early_stopping_patience", "functional", "cutoff_energy", "scf_tolerance", "kpoints", "hubbard_u",
               "supercell", "ensemble", "integrator", "thermostat", "barostat", "temperature", "timestep",
               "tau_t", "tau_p", "constraints", "constraint_algo", "electrostatics", "force_field", "water_model",
               "scan_rate", "ir_compensation", "electrode_area", "hydrothermal_temperature", "hydrothermal_time"]
SOURCE_RANK = {"config": 0, "log": 1, "code": 2, "table": 3, "environment": 4, "notes": 5, "other": 6, "pdf": 7,
               "draft": 8}
SKIP = {"author_open_note", "log_anomaly", "table_columns", "environment_file", "budget_parity", "statistics_note",
        "limitation_note", "version_mention", "row_count", "preprocessing", "procedure_step", "measured_range"}


def tag(*facts) -> str:
    ids = []
    for f in facts:
        if f and f["id"] not in ids:
            ids.append(f["id"])
    return f"[{', '.join(ids)}]" if ids else ""


def cite_line(text, fact):
    """Keep the citation inside the sentence it supports."""
    text = text.rstrip()
    if text.endswith((".", "!", "?", "。", "！", "？")):
        return f"{text[:-1]} {tag(fact)}{text[-1]}"
    return f"{text} {tag(fact)}"


def code(v: str) -> str:
    return f"`{v}`" if "`" not in v else v


class Renderer:
    def __init__(self, facts, conflicts, cov, questions, lang, draft_issues, is_claim):
        self.lang = lang
        self.t = TEXT[lang]
        self.lab = LABELS[lang]
        self.facts = [f for f in facts if not is_claim(f)]
        self.all_facts = facts
        self.conflicts = {c["name"]: c for c in conflicts}
        self.by_id = {f["id"]: f for f in facts}
        self.cov = cov
        self.questions = questions
        self.q_by_ref = {q["ref"]: q["id"] for q in questions}
        self.draft_issues = draft_issues
        self.used = set()
        # several config files in one folder describe several experiments (qm9.yaml, esol.yaml)
        cfg = {}
        for f in self.facts:
            if f["source_kind"] == "config" and Path(f["file"]).suffix.lower() in (".yaml", ".yml", ".json", ".toml"):
                cfg.setdefault(str(Path(f["file"]).parent), set()).add(Path(f["file"]).stem.lower())
        multi = [sorted(v) for v in cfg.values() if len(v) >= 2]
        self.experiments = multi[0][:4] if multi else []
        self.exp_files = {}
        for f in self.facts:
            stem = Path(f["file"]).stem.lower()
            if stem in self.experiments and f["source_kind"] == "config":
                self.exp_files.setdefault(stem, Path(f["file"]).name)

    # ---------------------------------------------------------------- lookups
    def named(self, name, scope=None):
        out = [f for f in self.facts if f["name"] == name and (scope is None or f["scope"] == scope)]
        return sorted(out, key=lambda f: (SOURCE_RANK.get(f["source_kind"], 9), f["file"], f["line"]))

    def best(self, name, scope=None):
        got = self.named(name, scope)
        return got[0] if got else None

    def label(self, name):
        return self.lab.get(name, name.replace("_", " "))

    def q(self, element, item):
        qid = self.q_by_ref.get(f"{element}.{item}")
        return f"[{qid}]" if qid else ""

    def missing(self, element, item, label=None):
        for c in self.cov:
            if c["element"] == element and c["item"] == item and c["status"] == "missing":
                return self.t["missing"].format(label=label or self.label(item), mark=self.t["confirm"],
                                                q=self.q(element, item))
        return ""

    def conflict_sentence(self, name):
        c = self.conflicts[name]
        vals = c["values"]
        a, b = vals[0], vals[1]
        fa, fb = self.by_id[a["facts"][0]], self.by_id[b["facts"][0]]
        more = ""
        if len(vals) > 2:
            extra = "; ".join(f"{v['value']} [{v['facts'][0]}]" for v in vals[2:5])
            more = (f"，另有 {extra}" if self.lang == "zh" else f", and also {extra}")
        for v in vals:
            self.used.update(v["facts"])
        if fb["file"] == fa["file"]:
            locations = [code(f"{Path(f['file']).name}:{f['line']}") for f in (fa, fb)]
            separator = "，" if self.lang == "zh" else ", "
            body = separator.join(f"{loc}: {v['value']} {tag(f)}"
                                  for loc, v, f in zip(locations, (a, b), (fa, fb)))
            return f"{self.label(name)}: {body}{more}{self.t['conflict']}({c['id']})"
        return self.t["conf_in"].format(label=self.label(name), a=Path(fa["file"]).name, va=a["value"],
                                        ta=tag(fa), b=Path(fb["file"]).name, vb=b["value"], tb=tag(fb), more=more,
                                        mark=self.t["conflict"], cid=c["id"])

    def value_phrase(self, name, scope=None):
        """'学习率 0.001 [F004]' or the conflict sentence; None when absent."""
        if name in self.conflicts:
            return None
        f = self.best(name, scope)
        if not f:
            return None
        self.used.add(f["id"])
        secondary = f["source_kind"] == "notes" and re.search(r"readme|wiki|说明|手册|guide", f["file"], re.I)
        others = [g for g in self.named(name, scope) if g["id"] != f["id"] and g["value"] == f["value"]][:2]
        self.used.update(g["id"] for g in others)
        mark = ""
        if secondary:
            # a README or wiki page describes the run; it is not the record of it, so its value is a claim
            mark = " " + self.t["confirm"]
        return f"{self.label(name)} {f['value']} {tag(f, *others)}{mark}"

    # ---------------------------------------------------------------- sections
    def with_conflict(self, step):
        """A quoted step that repeats one side of a conflict must carry that conflict's marker.

        Without this the procedure states 'iR compensation 95%' while Section 3 asks which value is right:
        the same page gives two answers for one setting.
        """
        text = str(step.get("value", ""))
        flat = re.sub(r"\s+", "", text)
        marks = []
        for name, c in self.conflicts.items():
            for v in c["values"]:
                val = re.sub(r"\s+", "", str(v["value"]))
                if len(val) >= 3 and val in flat:  # the value with its unit, never a bare number
                    marks.append(f"{self.t['conflict']}({c['id']})")
                    break
        if not marks:
            return text
        ids = ", ".join(dict.fromkeys(re.search(r"\(C\d{2}\)", m).group(0).strip("()") for m in marks))
        return f"{text} {self.t['conflict']}({ids})"

    def procedure(self):
        out = [self.t["procedure"], ""]
        steps = [f for f in self.facts if f["name"] == "procedure_step"]
        cmds = self.named("command")
        if steps:
            out.append(self.t["step_from_notes"])
            out.append("")
            for i, f in enumerate(steps[:30], 1):
                self.used.add(f["id"])
                out.append(f"{i}. {cite_line(self.with_conflict(f), f)}")
            out.append("")
        else:
            items = []
            ds = self.best("dataset")
            pre = self.best("preprocessing") if not self.named("preprocessing") else self.named("preprocessing")[0]
            src = self.best("data_source")
            if ds or src or pre:
                parts = []
                if ds:
                    parts.append(f"{ds['value']} {tag(ds)}")
                    self.used.add(ds["id"])
                if src:
                    parts.append(f"{src['value']} {tag(src)}")
                    self.used.add(src["id"])
                txt = ("数据准备：输入为 " + "，".join(parts) if self.lang == "zh"
                       else "Data preparation: input is " + ", ".join(parts)) if parts else ""
                if pre:
                    self.used.add(pre["id"])
                    pv = re.sub(r"^[-*\s]*(预处理|preprocessing)\s*[:：]\s*", "", pre["value"], flags=re.I)
                    txt += ("；处理：" if self.lang == "zh" else "; processing: ") + cite_line(pv, pre)
                items.append(txt if txt.endswith(("。", ".", "!", "?", "！", "？"))
                             else txt + ("。" if self.lang == "zh" else "."))
            split = self.split_phrase()
            if split:
                items.append(("数据划分：" if self.lang == "zh" else "Data split: ") + split)
            train = [p for p in (self.value_phrase(n) for n in ("optimizer", "epochs", "max_steps", "batch_size"))
                     if p]
            if train:
                sep = "，" if self.lang == "zh" else ", "
                items.append(("训练/计算：" if self.lang == "zh" else "Training or computation: ") + sep.join(train)
                             + ("；详细参数见第 3 节。" if self.lang == "zh" else "; full parameters in Section 3."))
            res = [f for f in self.facts if f["category"] == "results"][:3]
            if res:
                self.used.update(f["id"] for f in res)
                names = ", ".join(sorted({f["name"].replace("result:", "") for f in res}))
                items.append((f"评估：记录的指标为 {names} {tag(*res)}，结果见第 5 节。" if self.lang == "zh" else
                              f"Evaluation: recorded metrics are {names} {tag(*res)}; results in Section 5."))
            for i, it in enumerate(items, 1):
                out.append(f"{i}. {it}")
            if items:
                out.append("")
        if cmds:
            if out and out[-1] != "":
                out.append("")
            for f in cmds[:3]:
                self.used.add(f["id"])
                out.append(self.t["run_cmd"].format(v=code(f["value"]), t=tag(f)))
        else:
            m = self.missing("steps", "run_command")
            if m:
                out.append(m)
        out.append("")
        return out

    def split_phrase(self):
        parts = []
        for name in ("split_method", "split_ratio", "train_split", "val_split", "test_split"):
            if name in self.conflicts:
                parts.append(self.conflict_sentence(name))
                continue
            p = self.value_phrase(name)
            if p:
                parts.append(p)
        sizes = self.named("num_samples")
        for scope in ("total", "train", "val", "test"):
            f = next((s for s in sizes if s["scope"] == scope), None)
            if f:
                self.used.add(f["id"])
                lab = {"zh": {"total": "总样本", "train": "训练集", "val": "验证集", "test": "测试集"},
                       "en": {"total": "total", "train": "training", "val": "validation", "test": "test"}}[
                    self.lang][scope]
                parts.append(f"{lab} {f['value']} {tag(f)}")
        if not parts:
            return ""
        sep = "；" if self.lang == "zh" else "; "
        return sep.join(parts) + ("。" if self.lang == "zh" else ".")

    def setup(self):
        out = [self.t["setup"], ""]
        hw = [f for f in self.facts if f["name"] in ("gpu", "device", "gpu_count", "hardware", "cpu", "memory",
                                                      "instrument", "processes", "nodes")
              and not (f["source_kind"] == "notes" and re.search(r"readme|wiki|说明|手册|guide", f["file"], re.I))]
        if hw:
            # one representative per kind of device, so a repeated GPU line does not hide the CPU or RAM
            seen, parts = set(), []
            for f in hw:
                key = (f["name"], f["value"] if f["name"] != "gpu" else f["value"].split()[0])
                if key in seen:
                    continue
                seen.add(key)
                self.used.add(f["id"])
                parts.append(f"{f['value']} {tag(f)}")
            out.append(f"- {self.t['hw']} " + ("；".join(parts[:6]) if self.lang == "zh" else "; ".join(parts[:6])))
        else:
            out.append("- " + self.missing("setup", "hardware"))
        obs = [f for f in self.facts if f["name"] in ("exposure_time", "filter_band", "telescope", "airmass",
                                                      "observation_date", "object_id", "instrument")]
        if obs:
            seen_obs, parts = set(), []
            for f in obs:
                k2 = (f["name"], f["value"])
                if k2 in seen_obs:
                    continue
                seen_obs.add(k2)
                self.used.add(f["id"])
                lab = self.lab.get(f["name"], f["name"])
                parts.append(f"{lab} {f['value']} {tag(f)}")
                if len(parts) >= 8:
                    break
            out.append("- " + ("；".join(parts) if self.lang == "zh" else "; ".join(parts)))
        sw = [f for f in self.facts if f["name"].endswith("_version") and f["name"] not in ("dataset_version",
                                                                                         "code_version")]
        if sw:
            parts = []
            for f in sw[:12]:
                self.used.add(f["id"])
                who = f["scope"] or self.label(f["name"].replace("_version", ""))
                parts.append(f"{who} {f['value']} {tag(f)}")
            out.append(f"- {self.t['sw']} " + ("，".join(parts) if self.lang == "zh" else ", ".join(parts)))
        else:
            m = self.missing("setup", "software_versions")
            if m:
                out.append("- " + m)
        if "seed" in self.conflicts and self.conflicts["seed"]["severity"] != "check":
            out.append("- " + self.conflict_sentence("seed"))
        else:
            seeds = self.named("seed")
            if seeds:
                by_value = {}
                for f in seeds:
                    by_value.setdefault(f["value"], f)
                self.used.update(f["id"] for f in by_value.values())
                cited_seeds = ", ".join(f"{value} {tag(by_value[value])}" for value in sorted(by_value))
                out.append(f"- {self.label('seed')}: {cited_seeds}")
            else:
                out.append("- " + self.missing("setup", "random_seed"))
        rep = self.value_phrase("repeats")
        out.append("- " + (rep if rep else self.missing("setup", "repeats")))
        for f in self.named("log_anomaly")[:4]:
            self.used.add(f["id"])
            note = ("日志异常" if self.lang == "zh" else "Log anomaly")
            out.append(f"- {note}: {f['value'][:150]} {tag(f)}")
        out.append("")
        return [line for line in out if line != "- "]

    def lab_name(self, name):
        """A per-stage table of natural-language config values (tau_t, barrier) needs the label, not the key."""
        return self.lab.get(name, name)

    def params(self):
        out = [self.t["params"], ""]
        rows = []
        exp_rows = []
        conflict_lines = []
        names_done = set()
        seen_labels = set()
        for name in PARAM_ORDER + sorted({f["name"] for f in self.facts if f["category"] == "parameters"}):
            if name in names_done or name in SKIP:
                continue
            names_done.add(name)
            if name in self.conflicts:
                conflict_lines.append("- " + self.conflict_sentence(name))
                continue
            group = [f for f in self.named(name) if f["category"] in ("parameters", "setup", "data", "controls")]
            if not group or name in ("seed", "repeats", "dataset", "num_samples", "command") or \
                    name.endswith("_version"):
                continue
            if self.experiments:
                cells = []
                for exp in self.experiments:
                    fe = [f for f in group if f["source_kind"] == "config" and Path(f["file"]).stem.lower() == exp]
                    if fe:
                        self.used.add(fe[0]["id"])
                        cells.append(f"{fe[0]['value'][:60]} {tag(fe[0])}")
                    else:
                        shared = [f for f in group if f["source_kind"] != "config"]
                        if shared:
                            self.used.add(shared[0]["id"])
                            cells.append(f"{shared[0]['value'][:60]} {tag(shared[0])}")
                        else:
                            cells.append("-")
                if any(c != "-" for c in cells):
                    lab = re.sub(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", "#", self.label(name))
                    exp_rows.append(f"| {lab} | " + " | ".join(cells) + " |")
                continue
            by_scope = {}
            for f in group:
                by_scope.setdefault(f["scope"], []).append(f)
            if len(by_scope) > 1 and any(f.get("stage") for f in group):
                # one protocol, several stages: a row per stage reads better than 30 rows of NVT/NPT/EM keys
                for f in group[:24]:
                    self.used.add(f["id"])
                    lab = re.sub(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", "#",
                                 f"{self.lab_name(name)} ({f.get('stage') or f['scope']})")
                    rows.append(f"| {lab} | {f['value'][:80]} {tag(f)} | `{f['file']}:{f['line']}` |")
                continue
            for scope, fs in list(by_scope.items())[:4]:
                f = fs[0]
                same = [g for g in fs[1:] if g["value"] == f["value"]][:2]
                self.used.update(g["id"] for g in [f] + same)
                where = f"{f['file']}:{f['line']}"
                lab = self.label(name) + (f" ({scope})" if scope and scope not in ("code", "cli", "notes", "table",
                                                                                     "train", "model", "data") and
                                          "@line" not in scope else "")
                if name in ("mass", "volume", "percent", "duration", "length_or_conc", "concentration",
                            "quantity", "length") and name in seen_labels:
                    # a reagent mass or volume needs the substance/step it belongs to: the evidence line
                    # names it, the bare name does not
                    ctx = re.sub(r"[-*\d.、)（(]+", " ", str(f.get("evidence", "")))
                    ctx = re.sub(r"\s+", " ", ctx).strip()[:18].rsplit(" ", 1)[0]
                    if ctx:
                        lab = ctx
                seen_labels.add(name)
                lab = re.sub(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", "#", lab)
                rows.append(f"| {lab} | {f['value'][:80]} {tag(f, *same)} | `{where}` |")
        out += conflict_lines
        if conflict_lines:
            out.append("")
        if exp_rows:
            head = ("| 名称 | " if self.lang == "zh" else "| Name | ") + " | ".join(
                f"{e} (`{self.exp_files[e]}`)" for e in self.experiments) + " |"
            out += [head, "|" + " --- |" * (len(self.experiments) + 1)] + exp_rows[:60]
            out.append("")
        if rows:
            out += [self.t["tbl_head"], "| --- | --- | --- |"] + rows[:60]
        for item in ("optimizer", "learning_rate", "batch_size", "training_length", "simulation_settings"):
            m = self.missing("parameters", item)
            if m:
                out.append("")
                out.append(m)
        out.append("")
        return out

    def derived_duration(self):
        """Report a uniquely identified production configuration's nominal span."""
        production = [span for span in configured_mdp_spans(self.facts) if span.timestep_fact.get("stage") == "md"]
        if len(production) != 1:
            return None
        span = production[0]
        dt, duration = (format(value.normalize(), "f") for value in (span.timestep_ps, span.duration_ns))
        evidence = tag(span.timestep_fact, span.steps_fact)
        self.used.update((span.timestep_fact["id"], span.steps_fact["id"]))
        if self.lang == "zh":
            return f"配置积分时长为 {duration} ns（时间步长 {dt} ps × {span.steps:,} 步）{evidence}。"
        return f"Configured integration span: {duration} ns (time step {dt} ps × {span.steps:,} steps) {evidence}."

    def data(self):
        out = [self.t["data"], ""]
        # an experiment that never writes "dataset:" still describes its objects: field sizes, plot counts,
        # rates, instruments.  Print the structured facts first so the section is never only a gap list.
        structured = [f for f in self.facts if f["name"] in ("num_samples", "num_features", "filtered_out",
                                                              "event_count", "reported_count", "area",
                                                              "fertilizer_rate", "split_count", "measured_range",
                                                              "read_length", "layout", "cluster_count",
                                                              "reference_release", "reference_file")]
        if structured:
            for f in structured[:10]:
                self.used.add(f["id"])
                lab = self.label(f["name"]) if f["name"] in self.lab else f["name"]
                if f.get("scope"):
                    lab = f"{lab} ({f['scope']})"
                out.append(f"- {lab}: {f['value']} {tag(f)}")
            out.append("")
        ds = self.named("dataset")
        if "dataset" in self.conflicts:
            out.append(self.conflict_sentence("dataset"))
        elif ds:
            names = []
            for f in ds:
                if f["value"] not in [n[0] for n in names]:
                    names.append((f["value"], f))
            self.used.update(f["id"] for _, f in names)
            out.append(", ".join(f"{v} {tag(f)}" for v, f in names[:4]) + ("。" if self.lang == "zh" else "."))
        else:
            m = self.missing("data", "dataset_name")
            if m:
                out.append(m)
        ver = self.value_phrase("dataset_version")
        out.append(ver + ("。" if self.lang == "zh" else ".") if ver else self.missing("data", "dataset_version"))
        for f in self.named("data_source")[:3]:
            self.used.add(f["id"])
            out.append(f"{self.label('data_source')}: {f['value']} {tag(f)}")
        sp = self.split_phrase()
        out.append(sp if sp else self.missing("data", "split"))
        dd = self.derived_duration()
        if dd:
            out.append(dd)
        for f in [x for x in self.facts if x["name"] in ("event_count", "reported_count", "num_features",
                                                          "filtered_out", "cluster_count")][:8]:
            self.used.add(f["id"])
            lab = f["scope"] or self.label(f["name"])
            sep = "：" if self.lang == "zh" else ": "
            out.append(f"- {lab}{sep}{f['value']} {tag(f)}")
        for f in self.named("exclusion")[:4]:
            self.used.add(f["id"])
            lab = "剔除/排除" if self.lang == "zh" else "Excluded sample"
            out.append(f"- {lab}: {f['value'][:180]} {tag(f)}")
        pre = self.named("preprocessing")
        if pre:
            for f in pre[:4]:
                self.used.add(f["id"])
                value = re.sub(r"^\s*[-*]\s+", "", f["value"])[:170]
                out.append(f"- {cite_line(value, f)}")
        else:
            m = self.missing("data", "preprocessing")
            if m:
                out.append(m)
        out.append("")
        return [line for line in out if line]

    def controls(self):
        out = [self.t["controls"], ""]
        bl = self.named("baseline")
        if bl:
            self.used.update(f["id"] for f in bl[:4])
            vals = []
            for f in bl:
                if f["value"] not in vals:
                    vals.append(f["value"])
            out.append(f"{self.label('baseline')}: " + "; ".join(vals[:4]) + f" {tag(*bl[:4])}")
        else:
            m = self.missing("controls", "baseline")
            if m:
                out.append(m)
        bp = self.named("budget_parity")
        if bp:
            self.used.add(bp[0]["id"])
            out.append(f"{bp[0]['value'][:170]} {tag(bp[0])}")
        else:
            m = self.missing("controls", "same_budget")
            if m:
                out.append(m)
        st = self.named("statistics_note")
        if st:
            self.used.add(st[0]["id"])
            out.append(f"{st[0]['value'][:170]} {tag(st[0])}")
        else:
            m = self.missing("controls", "statistics")
            if m:
                out.append(m)
        for f in self.facts:
            if f["name"] == "measured_range":
                self.used.add(f["id"])
                lab = "测量范围" if self.lang == "zh" else "Measured range"
                out.append(f"- {lab}: {f['value']} {tag(f)}")
        out.append("")
        res = [f for f in self.facts if f["name"].startswith("result:")]
        row_labels = {(f["file"], f["line"], f["scope"]): f for f in self.named("result_row_label")}
        by_file = {}
        for f in res:
            by_file.setdefault(f["file"], []).append(f)
        for file, fs in by_file.items():
            cols, rows = [], {}
            for f in fs:
                col = f["name"].split(":", 1)[1]
                if col not in cols:
                    cols.append(col)
                rows.setdefault(f["scope"], {})[col] = f
            out.append(f"`{file}`:")
            out.append("")
            out.append(self.t["res_head"].format(cols=" | ".join(cols)))
            out.append("| --- |" + " --- |" * len(cols))
            single = []
            for label, cells in rows.items():
                vals = []
                for col in cols:
                    f = cells.get(col)
                    if f:
                        self.used.add(f["id"])
                    vals.append(f"{f['value']} {tag(f)}" if f else "-")
                    if f and re.search(r"n_?seeds|n_?runs|runs|repeats", col, re.I) and \
                            str(f["value"]).strip() in ("1", "1.0"):
                        single.append((label, f))
                row = next(iter(cells.values()))
                label_fact = row_labels.get((file, row["line"], label))
                if label_fact:
                    self.used.add(label_fact["id"])
                shown = code(label.replace("|", r"\|")) if label else "-"
                cite = f" {tag(label_fact)}" if label_fact else ""
                out.append(f"| {shown}{cite} | " + " | ".join(vals) + " |")
            # one sentence a reader can quote: best row per numeric column, with its tag
            best = []
            for col in cols:
                if not re.search(r"mae|acc|f1|auc|dice|miou|score|nse|kge|r2|psnr|ssim", col, re.I):
                    continue
                cand = [(str(cells.get(col)["value"]), cells[col]) for cells in rows.values()
                        if cells.get(col) and re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?",
                                                           str(cells[col]["value"]).strip())]
                if cand:
                    v, f = (min if re.search(r"mae|rmse|mse|loss|error", col, re.I) else max)(
                        cand, key=lambda t: float(t[0]))
                    self.used.add(f["id"])
                    best.append((col, v, f))
            if best:
                parts = [f"{c} {v} {tag(f)}" for c, v, f in best]
                verb = "最优" if self.lang == "zh" else "best"
                out.append(("- 各指标" if self.lang == "zh" else "- ") + verb + ": " + "; ".join(parts)
                           + ("（表内其余行为对比方法）。" if self.lang == "zh" else " (other rows are comparators)."))
                out.append("")
            for label, f in single:
                column = f["name"].split(":", 1)[1]
                reported = f"`{column}` = {f['value']} {tag(f)}"
                out.append((f"- {code(label)} 的表中记录为 {reported}。统计不确定性需有单独依据。"
                            if self.lang == "zh" else
                            f"- The table reports {reported} for {code(label)}. An estimate of statistical uncertainty "
                            f"requires separate evidence."))
            if single:
                out.append("")
        logged = [f for f in self.facts if f["source_kind"] == "log" and not f["name"].startswith("result:")
                  and f["name"] not in ("measured_range",) and (
                      f["category"] == "results" or (f["category"] == "other" and
                                                     re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*\S*",
                                                                  str(f["value"]))))]
        if logged:
            hdr = "日志记录的指标（已报告条目）：" if self.lang == "zh" else "Reported log entries:"
            out += [hdr, ""]
            for f in logged[:12]:
                self.used.add(f["id"])
                out.append(f"- {f['name']} = {f['value']} {tag(f)} (`{f['file']}:{f['line']}`)")
            out.append("")
        if not res and not logged:
            other = [f for f in self.facts if f["category"] == "results" and f["name"] != "measured_range"][:8]
            for f in other:
                self.used.add(f["id"])
                out.append(f"- {f['name']}: {f['value']} {tag(f)}")
            if other:
                out.append("")
        return out

    def repro(self):
        out = [self.t["repro"], "", self.t["checklist"], ""]
        for name, element, item in (("code_version", "repro", "code_version"),
                                    ("environment_file", "repro", "environment_file"),
                                    ("command", "steps", "run_command"), ("data_source", "repro", "data_access")):
            f = self.best(name)
            if f:
                self.used.add(f["id"])
                v = code(f["value"]) if name in ("command", "environment_file") else f["value"]
                out.append(f"- [x] {self.label(name)}: {v} {tag(f)}")
            else:
                out.append(f"- [ ] {self.label(name)}: {self.t['confirm']}{self.q(element, item)}")
        out += ["", self.t["limits"], ""]
        lim = self.named("limitation_note") + self.named("log_anomaly")
        for f in lim[:8]:
            self.used.add(f["id"])
            out.append(f"- {f['value'][:170]} {tag(f)}")
        ds = self.named("dataset")
        if ds and len({f["value"] for f in ds}) == 1:
            self.used.add(ds[0]["id"])
            out.append(("- 现有材料记录的数据集为 {v} {t}。其他数据或领域的评估情况需另有材料支持。" if self.lang == "zh" else
                        "- The available materials document {v} {t}. Claims about other evaluation settings "
                        "require separate evidence.").format(
                v=ds[0]["value"], t=tag(ds[0])))
        m = self.missing("repro", "limitations")
        if m and not lim:
            out.append("- " + m)
        out.append("")
        return out

    def question_list(self):
        out = [self.t["questions"], ""]
        for q in self.questions:
            out.append(f"- [{q['id']}] {q['question']}")
        out.append("")
        return out

    def revision(self):
        if not self.draft_issues:
            return []
        out = [self.t["revision"], "", f"| {self.t['orig']} | {self.t['rev']} | ID |", "| --- | --- | --- |"]
        for d in self.draft_issues:
            qid = self.q_by_ref.get(d["draft"], "")
            mat = "; ".join(d["material"]) or "-"
            out.append(f"| “{d['draft_text']}” (`{d['draft']}`) | {mat} | [{qid}] |")
        out.append("")
        return out

    def render(self):
        intro = ("<!-- 初稿：由 mx_prepare.py 依据材料生成。请核对题面和审计结果，保留有效的来源及确认标记，"
                 "完成后删除本行。 -->" if self.lang == "zh" else
                 "<!-- First draft generated by mx_prepare.py from the materials. Check the task and evidence. Polish each "
                 "subsection into paper prose, keep [F###] tags and markers, then delete this line. -->")
        parts = [intro, "", self.t["title"], ""]
        for section in (self.procedure, self.setup, self.params, self.data, self.controls, self.repro,
                        self.question_list, self.revision):
            parts += section()
        text = "\n".join(parts)
        return re.sub(r"\n{3,}", "\n\n", text) + "\n"


def render_draft(facts, conflicts, cov, questions, lang, draft_issues, is_claim):
    return Renderer(facts, conflicts, cov, questions, lang, draft_issues, is_claim).render()


def unused_facts_table(facts, cov, draft_text, lang, is_claim):
    """Facts the draft does not cite, grouped by the checklist element they would support.

    The check that a section is complete cannot rely on heading keywords: this list shows exactly which
    extracted values never reached the text, so the model can add a cited sentence or a marker for each.
    """
    cited = set(re.findall(r"\bF\d{3}\b", draft_text or ""))
    buckets = {}
    for c in cov:
        for fid in c.get("facts", []) or []:
            buckets.setdefault(fid, f"{c['element']}.{c['item']}")
    rows = []
    for f in facts:
        if f["id"] in cited or is_claim(f):
            continue
        if f["source_kind"] in ("pdf", "draft"):
            continue
        where = buckets.get(f["id"], "")
        rows.append((where or "other", f))
    if not rows:
        return ""
    head = ("# 未被引用的材料事实（初稿未引用；每条补一句带标签的正文或一个确认标记）" if lang == "zh" else
            "# Facts not cited by the draft (add a tagged sentence or a confirmation marker for each)")
    lines = [head, "", "| Element | Fact | Value | Location |", "| --- | --- | --- | --- |"]
    for where, f in rows[:120]:
        val = str(f["value"])[:60].replace("|", "/")
        lines.append(f"| {where} | {f['id']} {f['name']} | {val} | `{f['file']}:{f['line']}` |")
    if len(rows) > 120:
        lines.append(f"| ... | {len(rows) - 120} more | | |")
    return "\n".join(lines) + "\n"


def changes_table(draft_issues, lang):
    if not draft_issues:
        return ""
    head = ("| 原文 | 修订 | 原因 | 来源 |" if lang == "zh" else "| Original | Revised | Reason | Source |")
    rows = [head, "| --- | --- | --- | --- |"]
    for d in draft_issues:
        if d["type"] == "draft_mismatch":
            new = "; ".join(m.split(" (")[0] for m in d["material"])
            why = "与材料不一致" if lang == "zh" else "differs from the materials"
        elif d["type"] == "draft_derived_claim":
            new = "删除或待作者给出计算依据" if lang == "zh" else "removed pending the author's computation"
            why = "推算结论，材料未记录" if lang == "zh" else "derived claim not recorded in the materials"
        else:
            new = "待作者确认" if lang == "zh" else "to be confirmed by the author"
            why = "材料中无依据" if lang == "zh" else "no support in the materials"
        src = "; ".join(m.split(" (", 1)[1].rstrip(")") for m in d["material"] if " (" in m) or d["draft"]
        rows.append(f"| {d['draft_text']} | {new} | {why} | {src} |")
    return "\n".join(rows) + "\n"
