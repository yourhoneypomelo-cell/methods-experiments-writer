> EXAMPLE OUTPUT from the fictional input in ../input.

## 参数表（脚本由材料生成）

| 参数 | 取值 | 单位 | 作用对象 | 来源 |
| --- | --- | --- | --- | --- |
| batch_size | 64 | samples | train | F006 materials/config.yaml:8 |
| dataset | ChnSentiCorp |  | - | F056 materials/data_notes.md:3 |
| dataset | ChnSentiCorp |  | data | F010 materials/config.yaml:13 |
| dropout | 0.5 | - | model | F003 materials/config.yaml:4 |
| epochs | 20 | epochs | train | F007 materials/config.yaml:9 |
| hidden_size | 256 |  | model | F002 materials/config.yaml:3 |
| learning_rate | 【材料冲突，待作者确认】 0.001 | - | - | F025 materials/train.py:8 (C01) |
| learning_rate | 【材料冲突，待作者确认】 0.0005 | - | cli | F014 materials/train.log.txt:1 (C01) |
| learning_rate | 【材料冲突，待作者确认】 0.001 | - | train | F005 materials/config.yaml:7 (C01) |
| num_samples | 1200 |  | test | F020 materials/train.log.txt:4 |
| num_samples | 12000 |  | total | F057 materials/data_notes.md:3 |
| num_samples | 9600 |  | train | F018 materials/train.log.txt:4 |
| num_samples | 1200 |  | val | F019 materials/train.log.txt:4 |
| numpy_version | 1.26.4 |  | numpy | F032 materials/requirements.txt:2 |
| optimizer | AdamW |  | code | F028 materials/train.py:12 |
| optimizer | AdamW |  | train | F004 materials/config.yaml:6 |
| seed | 42 |  | code | F026 materials/train.py:10 (+1) |
| seed | 42 |  | train | F009 materials/config.yaml:11 |
| split_ratio | 8:1:1 |  | - | F061 materials/data_notes.md:5 |
| test_split | 0.1 |  | data | F012 materials/config.yaml:15 |
| torch_version | 2.1.0 |  | torch | F030 materials/requirements.txt:1 |
| val_split | 0.1 |  | data | F011 materials/config.yaml:14 |
| weight_decay | 0.01 | - | - | F029 materials/train.py:12 |
| weight_decay | 0.01 | - | train | F008 materials/config.yaml:10 |
| hyperparameter_search | 【待作者确认】 |  |  | 缺失 |

## 六类要素覆盖检查

| 检查项 | 状态 | 依据 | 标准 |
| --- | --- | --- | --- |
| steps.run_command | 已有 | F013 | NeurIPS 6; Papers-with-Code README |
| steps.entry_code | 已有 | code-files | - |
| setup.hardware | 已有 | F016, F015 | NeurIPS 8; Pineau infrastructure; ACL C1 |
| setup.software_versions | 已有 | F030, F033 | NeurIPS 6; Pineau code dependencies; ACS simulation |
| setup.random_seed | 已有 | F009, F026, F027 | Pineau; ACS simulation Rule 6 |
| setup.repeats | 缺失 【待作者确认】 | - | ACL C3; Pineau; Comm Biol 1c; ACS Energy Lett Q2 |
| parameters.optimizer | 已有 | F004, F028 | - |
| parameters.learning_rate | 已有 | F005, F014, F025 | - |
| parameters.batch_size | 已有 | F006 | - |
| parameters.training_length | 已有 | F007 | - |
| parameters.simulation_settings | n/a | - | - |
| data.dataset_name | 已有 | F010, F056 | - |
| data.dataset_version | 缺失 【待作者确认】 | - | Pineau; ACS ML access date |
| data.dataset_size | 已有 | F018, F019, F020, F057, F035 | - |
| data.split | 已有 | F012, F011 | NeurIPS 6; Pineau; ACS ML |
| data.preprocessing | 已有 | F060 | Pineau; REFORMS 4a-4c |
| controls.baseline | 已有 | F052, F063 | DOME 4b; ACS ML |
| controls.metric | 已有 | F036, F021, F022, F023 | - |
| controls.same_budget | 已有 | F066 | Pineau hyper-parameters; REFORMS 5f |
| controls.statistics | 缺失 【待作者确认】 | - | Nature statistics; ARRIVE 7/10; REFORMS 7b-7c |
| repro.code_version | 已有 | F017 | NeurIPS 5; ACS simulation |
| repro.environment_file | 已有 | F031 | Papers-with-Code; ACS simulation Rule 3 |
| repro.data_access | 缺失 【待作者确认】 | - | NeurIPS 5/12; Nature data availability |
| repro.limitations | 缺失 【待作者确认】 | - | NeurIPS 16; ARRIVE |
| controls.tuning_budget | 缺失 【待作者确认】 | - | - |
| controls.ablation_list | 缺失 【待作者确认】 | - | - |
| setup.per_run_variance | 缺失 【待作者确认】 | - | - |
| setup.compute_budget | 缺失 【待作者确认】 | - | NeurIPS 8; Pineau; ACL C1 |
| setup.instrument | n/a | - | MIQE 4; ACS electrochemistry |
| data.exclusion | 缺失 【待作者确认】 | - | Pineau; ARRIVE 3; ACS ML |
| data.leakage | 缺失 【待作者确认】 | - | REFORMS 6; ACS ML |
| data.subset_use | 缺失 【待作者确认】 | - | ACS Energy Lett Q3 |
| controls.effect_size | 缺失 【待作者确认】 | - | Nature statistics; ARRIVE 10b |
| controls.ablation | 缺失 【待作者确认】 | - | ACS Energy Lett Q4; CONSORT 21d |
| parameters.hyperparameter_search | 缺失 【待作者确认】 | - | NeurIPS 6; Pineau; REFORMS 5e |
| parameters.normalization_basis | n/a | - | ACS electrochemistry; Sun 2021 |
| setup.analysis_software | 缺失 【待作者确认】 | - | Nature data analysis; ACL C4 |

## 复现清单

- [x] steps.run_command (NeurIPS 6; Papers-with-Code README): F013
- [x] setup.hardware (NeurIPS 8; Pineau infrastructure; ACL C1): F016, F015
- [x] setup.software_versions (NeurIPS 6; Pineau code dependencies; ACS simulation): F030, F033
- [x] setup.random_seed (Pineau; ACS simulation Rule 6): F009, F026, F027
- [ ] setup.repeats (ACL C3; Pineau; Comm Biol 1c; ACS Energy Lett Q2): 【待作者确认】
- [ ] data.dataset_version (Pineau; ACS ML access date): 【待作者确认】
- [x] repro.code_version (NeurIPS 5; ACS simulation): F017
- [x] repro.environment_file (Papers-with-Code; ACS simulation Rule 3): F031
- [ ] repro.data_access (NeurIPS 5/12; Nature data availability): 【待作者确认】
- [ ] repro.limitations (NeurIPS 16; ARRIVE): 【待作者确认】
- [ ] setup.per_run_variance: 【待作者确认】
- [ ] setup.compute_budget (NeurIPS 8; Pineau; ACL C1): 【待作者确认】
- [ ] setup.instrument (MIQE 4; ACS electrochemistry): 【待作者确认】
- [ ] setup.analysis_software (Nature data analysis; ACL C4): 【待作者确认】

## 待作者确认的问题

- **Q01** (high, conflict C01): 参数 learning_rate 在材料中取值不一致：0.001 (materials/config.yaml:7, materials/train.py:8); 0.0005 (materials/train.log.txt:1)。正文应以哪个为准？
- **Q02** (high, missing setup.repeats): 请确认每个设置重复运行的次数，以及报告的是单次还是均值。
- **Q03** (high, missing data.dataset_version): 请确认数据集版本或下载日期。
- **Q04** (medium, missing controls.statistics): 请确认统计方式（均值±标准差、重复次数、显著性检验）。
- **Q05** (medium, missing repro.data_access): 请提供数据获取方式（链接、DOI 或申请途径）。
- **Q06** (medium, missing repro.limitations): 请确认方法的已知失效场景与适用范围。
- **Q07** (medium, missing controls.tuning_budget): 请确认超参数搜索空间、搜索次数，以及最终取值是如何选定的。
- **Q08** (medium, missing controls.ablation_list): 请列出消融实验中去掉或替换的组件及对应结果。
- **Q09** (high, missing setup.per_run_variance): 请确认报告的是单次运行结果还是多次运行的均值与方差。
- **Q10** (high, missing setup.compute_budget): 请给出单次运行与项目的总算力预算（GPU 小时、单次耗时、总算力或能耗）。
- **Q11** (high, missing data.exclusion): 请说明剔除了哪些数据（样本、重复、被试），剔除标准与数量。
- **Q12** (high, missing data.leakage): 请说明如何避免数据泄漏（划分间重复样本、同一患者/组成跨划分、预处理是否只在训练集拟合）。
- **Q13** (high, missing data.subset_use): 请说明使用的是公开数据集的哪个子集或版本，以及为什么。
- **Q14** (medium, missing controls.effect_size): 请给出效应量与置信区间（不只是均值±标准差）。
- **Q15** (medium, missing controls.ablation): 请列出消融/敏感性分析：逐一改变哪个因素，结果如何变化。
- **Q16** (high, missing parameters.hyperparameter_search): 请给出超参数搜索空间、搜索次数与最终取值的选择方法。
- **Q17** (high, missing setup.analysis_software): 请给出统计分析、绘图与评测所用软件及其版本。
- **Q18** (medium, author-note F067): 材料中有未决备注（materials/data_notes.md:7）：“- TODO: 数据集版本号忘记记录，需要向作者确认。”，请确认。
