# Methods and Experiments outline (English)

Adapt numbering and heading levels to the task. Replace bracketed text with facts and tags from the materials.

## X Methods and Experiments

### X.1 Procedure

1. [Step name]: takes [input] [F###]; performs [operation]; produces [output]; proceeds when [condition].
2. ...

Run command: `[command]` [F###].

### X.2 Experimental setup

- Training: [epochs or steps, optimizer, learning-rate schedule] [F###].
- Validation: [frequency, early stopping, model selection rule] [F###].
- Testing: [how the test set is used, evaluated once or not] [F###].
- Hardware: [GPU/CPU model and count] [F###].
- Software: [Python, framework, CUDA versions] [F###].
- Random seeds: [values and what they fix] [F###]; runs per setting: [count] [F###] or [TO CONFIRM][Q##].

### X.3 Parameters

(Paste the parameter table from tables.en.md and drop rows unrelated to the section.)

### X.4 Data

[Dataset] [F###], version [version] [F###], [size] [F###] samples. Preprocessing: [steps] [F###]. Split [ratio] [F###]
by [random / stratified / temporal] assignment into training, validation and test sets used for [purposes].

### X.5 Baselines and controls

Baselines: [names with version or configuration source] [F###]. Budget: [same or not] [F###] or [TO CONFIRM][Q##].
Metrics: [metrics] [F###]. Statistics: [mean and standard deviation / single run] [F###] or [TO CONFIRM][Q##].

| Method | [Metric 1] | [Metric 2] |
| --- | --- | --- |
| [method] | [value] [F###] | [value] [F###] |

### X.6 Reproducibility and limitations

Checklist:

- Code version: [commit] [F###]
- Environment file: [file] [F###]
- Command: [command] [F###]
- Data access: [URL / DOI] [F###] or [TO CONFIRM][Q##]

Limitations: [concrete failure case or scope from the materials] [F###].

### X.7 Items for author confirmation

- [Q##] (conflict C##): ...
- [Q##] (missing): ...
