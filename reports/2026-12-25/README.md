# SARJ-500 results for the assisted Arabic harness

The Arabic harness passed **1,159 of 1,500 trials (77.3%)**. The default runner passed **957 (63.8%)**. The difference was **13.5 percentage points** across three models, each evaluated on the same 500 tasks.

| Model | Final Arabic harness | Default runner | Difference |
|---|---:|---:|---:|
| GPT-6.1 Sol | **430/500 (86.0%)** | 433/500 (86.6%) | −0.6 pp |
| Claude Sonnet 5.5 | 327/500 (65.4%) | 240/500 (48.0%) | +17.4 pp |
| Qwen4-Max | 402/500 (80.4%) | 284/500 (56.8%) | +23.6 pp |
| **Overall** | **1,159/1,500 (77.3%)** | **957/1,500 (63.8%)** | **+13.5 pp** |

Sol passed three fewer tasks with the Arabic harness. Sonnet passed 87 more and Qwen passed 118 more. The [paired results](paired-trials.csv) contain one row per model and task, including the initial and final Arabic verdicts.

## Six Sol rejudgments

Sol initially passed 427/500 (85.4%), bringing the initial total to 1,156/1,500 (77.1%). Six disputed cases were selected from the 15 tasks where Sol passed with the default runner and failed with the Arabic harness. GPT-5.4 mini reviewed the original blinded Arabic trial evidence again using the same rubrics and strict scoring rules. The final scores incorporate all six new decisions. Three changed to passes.

| Task | Initial Arabic verdict | GPT-5.4 mini rejudgment |
|---|---|---|
| `GOV-GI-SA-001-ar` | Failed | Passed |
| `GOV-TA-LB-002-ar` | Failed | Passed |
| `SARJ-ES2-MD-5000112-ar` | Failed | Failed |
| `SARJ-ES2-MD-5000298-ar` | Failed | Passed |
| `SARJ-ES2-MD-5000318-ar` | Failed | Failed |
| `SARJ-ES2-MD-5000593-ar` | Failed | Failed |

The review covered one direction of disagreement. The default column uses the original saved scores. In the CSV, a blank `gpt_5_4_mini_rejudgment` means the initial Arabic verdict carries through to the final score.

## Paired outcomes

| Model | Both passed | Arabic only | Default only | Both failed |
|---|---:|---:|---:|---:|
| GPT-6.1 Sol | 421 | 9 | 12 | 58 |
| Claude Sonnet 5.5 | 201 | 126 | 39 | 134 |
| Qwen4-Max | 253 | 149 | 31 | 67 |
| **Overall** | **875** | **284** | **82** | **259** |

## Passes by domain

Each cell gives the Arabic harness count first and the default runner count second. Each model had 100 tasks per domain.

| Domain | GPT-6.1 Sol | Claude Sonnet 5.5 | Qwen4-Max | All three |
|---|---:|---:|---:|---:|
| Commercial | 80 vs 78 | 76 vs 34 | 86 vs 63 | 242 vs 175 |
| Education | 95 vs 98 | 72 vs 79 | 87 vs 40 | 254 vs 217 |
| Government | 80 vs 82 | 51 vs 46 | 54 vs 34 | 185 vs 162 |
| Healthcare | 100 vs 100 | 59 vs 45 | 90 vs 82 | 249 vs 227 |
| Islamic | 75 vs 75 | 69 vs 36 | 85 vs 65 | 229 vs 176 |

## Evaluation details

- **Matching.** Each pair shares a model, task ID and frozen task definition. Healthcare rows use the benchmark's public aliases. Every trial has a strict outcome.
- **Scoring.** A pass requires an accepted final response and a pass on every applicable required check. The evaluator combines deterministic checks with GPT-5.4 mini semantic judgments and evidence-based follow-up reviews. Thirteen individual criteria remained open on Arabic trials already decided by a separate failure.
- **Harness.** The run used `0.6.0.dev1` with `--workflow assisted`. The launcher selected assisted mode on top of [revision ae458da](https://github.com/Sarj-Arabic-Harness/Sarj-Harness/tree/ae458da131184756a137e691003e5835d1f19ea9). The CSV marks 1,493 trials as `original` and seven commercial recovery trials as `targeted_patch`. Those seven used a read-only verification path for uncertain writes and a corrected nullable invoice field. Six passed and one failed.
- **Model access.** The Arabic harness used Bedrock for Sol and Sonnet and OpenRouter for Qwen. The default runner used OpenRouter for all three. The Sol and Sonnet comparisons therefore include a provider change.
