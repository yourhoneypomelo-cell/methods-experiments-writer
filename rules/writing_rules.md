# Writing rules for the Methods and Experiments section

These rules apply to `draft.md`. Rules marked (audit) are checked by `mx_audit.py`.

## Facts and numbers

1. (audit) Every number, version, dataset size, split ratio and result carries its fact tag `[F###]` in the same
   sentence or table cell.
2. (audit) No value from outside the materials: no "typical" learning rates, default library settings, assumed
   GPU models, guessed seeds, rounded-up dataset sizes or estimated run times.
3. (audit) A missing value is written as the confirmation marker plus its question ID:
   `【待作者确认】[Q03]` / `[TO CONFIRM][Q03]`.
4. (audit) A conflicting value shows every side with its tag and the conflict marker:
   `学习率在配置文件中为 0.001 [F004]，日志中实际运行命令为 0.0005 [F013]【材料冲突，待作者确认】(C01)`.
5. A default from code (argparse default, constant) is labelled as a default, not as the value used, unless a
   config or log shows the run used it.
6. Keep the precision of the source. 0.0005 stays 0.0005, not 5e-4 or 0.001. Percent form (90.5%) for 0.905 is
   allowed and checked.
7. Do not compute derived statistics (improvement percentages, averages of runs, significance) unless the task asks
   for it. If it does, show the formula and the inputs with tags.

## Completeness (six elements)

| Element | Must state | If absent |
| --- | --- | --- |
| Steps | ordered steps with input, operation, output, stop condition; the run command | marker and question |
| Setup | train / validation / test procedures separately; hardware; software versions; seeds; number of runs | marker per item |
| Parameters | the generated table with value, unit, scope and source | marker row |
| Data | name, version, size, preprocessing, split ratios, split method, subset purpose | marker per item |
| Controls | baselines with version or config source, equal budget or not, metrics, statistics | marker per item |
| Reproducibility and limitations | code version, environment file, command, data access; limitations with a concrete failure case | marker per item |

## Wording

- Write in the case language. Chinese drafts use full-width punctuation and Chinese section headings.
- Past tense for what was done, present tense for what a table shows.
- One step per numbered item. Do not merge several operations into one sentence.
- Name the source of a split or a baseline ("as configured in config.yaml [F010]"), not "following common practice".
- Limitations: name the condition and the effect ("only evaluated on ChnSentiCorp [F046]; behaviour on other domains
  is not tested"). Avoid "may have some limitations".
- Do not mention the fact IDs' internal meaning in prose ("fact F004 says"); place the tag after the value.

## Edits to author text

When the materials include an author draft, keep the author's wording where it is correct. Every changed sentence
gets one row in `/app/work/changes.md`:

| Original | New | Reason | Source |
| --- | --- | --- | --- |
| 学习率为 0.01 | 学习率为 0.001 [F004] | draft value differs from config | materials/config.yaml:7 |
