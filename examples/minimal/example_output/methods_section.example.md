> EXAMPLE OUTPUT from the fictional input in ../input.

## 方法与实验

### 1 方法流程

按实验记录，操作步骤如下（原文引用，单位与数值未改动）：

1. 数据集：ChnSentiCorp 情感二分类，共 12000 条评论 [F058]。
2. 预处理：使用 jieba 分词，去除重复样本，最大长度截断为 128 [F059]。
3. 划分：按 8:1:1 随机划分训练/验证/测试集 [F062]。
4. 基线：BiLSTM 与 BERT-base 微调，使用相同的训练轮数 [F065]。

实验运行命令为 `python train.py --config config.yaml --lr 0.0005` [F013]。

### 2 实验设置

- 硬件： NVIDIA A100-SXM4-40GB [F015]；NVIDIA A100-SXM4 [F016]
- 软件环境： torch 2.1.0 [F030]，numpy 1.26.4 [F032]，jieba 0.42.1 [F033]
- 随机种子: 42 [F009]
- 重复次数：材料中未给出【待作者确认】[Q02]。

### 3 参数

- 学习率在 config.yaml 中为 0.001 [F005]，在 train.log.txt 中为 0.0005 [F014]【材料冲突，待作者确认】(C01)。

| 名称 | 取值 | 来源 |
| --- | --- | --- |
| 模型 | TextCNN [F001] | `materials/config.yaml:2` |
| 优化器 | AdamW [F004] | `materials/config.yaml:6` |
| 优化器 | AdamW [F028] | `materials/train.py:12` |
| 批大小 | 64 [F006] | `materials/config.yaml:8` |
| 训练轮数 | 20 [F007] | `materials/config.yaml:9` |
| 权重衰减 | 0.01 [F008] | `materials/config.yaml:10` |
| 权重衰减 | 0.01 [F029] | `materials/train.py:12` |
| dropout | 0.5 [F003] | `materials/config.yaml:4` |
| 隐藏维度 | 256 [F002] | `materials/config.yaml:3` |

### 4 数据集与划分
- 样本数 (train): 9600 [F018]
- 样本数 (val): 1200 [F019]
- 样本数 (test): 1200 [F020]
- 样本数 (total): 12000 [F057]
ChnSentiCorp [F010]。
数据集版本：材料中未给出【待作者确认】[Q03]。
划分比例 8:1:1 [F061]；验证集比例 0.1 [F011]；测试集比例 0.1 [F012]；总样本 12000 [F057]；训练集 9600 [F018]；验证集 1200 [F019]；测试集 1200 [F020]。
- 预处理：使用 jieba 分词，去除重复样本，最大长度截断为 128 [F060]。
### 5 对照实验与结果

基线: BERT-base; BiLSTM 与 BERT-base 微调，使用相同的训练轮数。 [F052, F063]
- 基线：BiLSTM 与 BERT-base 微调，使用相同的训练轮数。 [F066]
统计方式：材料中未给出【待作者确认】[Q04]。

`materials/results.csv.txt`:

| 方法 | accuracy | f1 |
| --- | --- | --- |
| `TextCNN (ours)` [F040] | 0.905 [F041] | 0.901 [F042] |
| `BiLSTM` [F046] | 0.884 [F047] | 0.879 [F048] |
| `BERT-base` [F053] | 0.931 [F054] | 0.929 [F055] |
- 各指标最优: accuracy 0.931 [F054]; f1 0.929 [F055]（表内其余行为对比方法）。

日志记录的指标（已报告条目）：

- val_acc = 0.912 [F021] (`materials/train.log.txt:5`)
- val_loss = 0.241 [F022] (`materials/train.log.txt:5`)
- test_acc = 0.905 [F023] (`materials/train.log.txt:6`)
- test_f1 = 0.901 [F024] (`materials/train.log.txt:6`)

### 6 可复现性与限制

复现清单：

- [x] 代码版本: 3f9c2ab [F017]
- [x] 环境文件: `materials/requirements.txt` [F031]
- [x] 运行命令: `python train.py --config config.yaml --lr 0.0005` [F013]
- [ ] 数据来源: 【待作者确认】[Q05]

限制与失效场景：

- 现有材料记录的数据集为 ChnSentiCorp [F010]。其他数据或领域的评估情况需另有材料支持。
- 限制条件：材料中未给出【待作者确认】[Q06]。

### 7 待作者确认事项

- [Q01] 参数 learning_rate 在材料中取值不一致：0.001 (materials/config.yaml:7, materials/train.py:8); 0.0005 (materials/train.log.txt:1)。正文应以哪个为准？
- [Q02] 请确认每个设置重复运行的次数，以及报告的是单次还是均值。
- [Q03] 请确认数据集版本或下载日期。
- [Q04] 请确认统计方式（均值±标准差、重复次数、显著性检验）。
- [Q05] 请提供数据获取方式（链接、DOI 或申请途径）。
- [Q06] 请确认方法的已知失效场景与适用范围。
- [Q07] 请确认超参数搜索空间、搜索次数，以及最终取值是如何选定的。
- [Q08] 请列出消融实验中去掉或替换的组件及对应结果。
- [Q09] 请确认报告的是单次运行结果还是多次运行的均值与方差。
- [Q10] 请给出单次运行与项目的总算力预算（GPU 小时、单次耗时、总算力或能耗）。
- [Q11] 请说明剔除了哪些数据（样本、重复、被试），剔除标准与数量。
- [Q12] 请说明如何避免数据泄漏（划分间重复样本、同一患者/组成跨划分、预处理是否只在训练集拟合）。
- [Q13] 请说明使用的是公开数据集的哪个子集或版本，以及为什么。
- [Q14] 请给出效应量与置信区间（不只是均值±标准差）。
- [Q15] 请列出消融/敏感性分析：逐一改变哪个因素，结果如何变化。
- [Q16] 请给出超参数搜索空间、搜索次数与最终取值的选择方法。
- [Q17] 请给出统计分析、绘图与评测所用软件及其版本。
- [Q18] 材料中有未决备注（materials/data_notes.md:7）：“- TODO: 数据集版本号忘记记录，需要向作者确认。”，请确认。

