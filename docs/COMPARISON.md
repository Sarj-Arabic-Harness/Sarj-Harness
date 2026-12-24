# Compare two scored workflows offline

Run `python3 research/compare_workflows.py outcomes.csv` from the repository root with Python 3.11 or newer. Use `-` to read standard input. The [script](../research/compare_workflows.py) writes JSON to standard output. It uses only the standard library and never calls a model or a judge.

## Input

Provide a UTF-8 CSV with a header. This synthetic example includes an interrupted trial.

```csv
case_id,model,arm,strict_outcome,domain,cluster
1,M,baseline,failed,education,a
1,M,candidate,passed,education,a
2,M,baseline,passed,education,b
2,M,candidate,unscored,education,b
3,M,baseline,passed,education,c
3,M,candidate,passed,education,c
```

- Require exactly two rows per assigned `(model, case_id)`, one `baseline` and one `candidate`. Use `passed`, `failed` or `unscored` from the external strict evaluation. Include both rows even if neither arm was scored. Reconcile against the assignment list first, since cases omitted from both arms cannot be detected.
- Optional `domain` enables per-model domain results. Optional `cluster` identifies related cases. Use distinct case IDs for matched repetitions and the same cluster for repeats or variants of a common task. If included, these columns must be populated and agree within each pair.
- Optional `input_tokens`, `output_tokens` and `safety_events` are nonnegative integer counts. Optional `elapsed_seconds` is a finite nonnegative duration. Use blank cells for unknown measurements and zero for measured absence. Apply one definition of a safety event across arms.

## Reading the results

All rates are fractions. Differences are candidate minus baseline. Results are separate for each model. Domain slices are descriptive.

- `paired` includes only cases scored in both arms. Wins and losses count one-sided passes. The example has one win and one shared pass across two comparable cases, so the paired difference is +0.50 with coverage 2/3.
- `success_scored` uses each arm's scored denominator. `success_assigned` counts observed passes over all assignments. In the example both arms achieved 2/3 on this measure. `missingness_bounds` gives the smallest and largest possible difference if unscored outcomes could go either way, here [0, 1/3]. These bounds do not measure sampling uncertainty.
- `bootstrap_95` is a descriptive percentile interval for the paired difference. It uses 2,000 draws with seed 0, resampling independent clusters (or cases if omitted) and weighting each scored pair equally. It is null below two groups and can be unstable or collapse with few groups or little variation. The exact two-sided McNemar test is reported only when every represented group contains one comparable pair.

## Efficiency and safety

Each metric under `measurements` reports `observed` and `missing` per arm, including interrupted trials. `paired_n` and `paired_coverage` count the assignments with measurements on both sides and their share of all assignments. Paired estimates are null when this count is zero.

- `paired_mean` and `paired_median` summarize each arm over those pairs. `paired_delta` is the mean difference and `paired_median_delta` is the median of the individual differences.
- With both token columns supplied, `total_tokens` adds input and output per assignment only when both are known. `median_relative_overhead` is the median of (candidate − baseline) / baseline across the `relative_n` complete pairs with positive baseline totals. For example, 0.05 means a 5% increase. A measured zero baseline still contributes to the absolute difference.
- Under `safety_events`, `newly_affected` counts cases that went from zero events to at least one. `resolved` counts the reverse. Each case counts once. Cases with events on both arms contribute to the event totals and neither transition count. Check for missing observations before interpreting zero transitions.

Run the synthetic checks with `python3 -I -m unittest discover -s tests -p test_compare_workflows.py -v`.
