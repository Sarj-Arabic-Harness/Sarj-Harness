# Hosted calibration of the Arabic harness

**Use the Bedrock `openai.gpt-oss-20b` preset with English controller instructions and tool descriptions, Modern Standard Arabic replies, temperature 0.001, provider-default reasoning and 1,024 output tokens per call.** This is the literature reference that survived the paired comparisons on this model. Arabic tool descriptions also performed well. This study covers short Arabic tool-use requests. [Runnable preset](../../configs/bedrock-gpt-oss-20b-ar.args) · [AWS model and endpoint](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-20b.html)

## Where the settings came from

| Choice | Evidence and decision |
| --- | --- |
| Controller and tool-documentation language | Kubrak et al. found an aggregate advantage for English tool descriptions across the configurations they tested, with 322 wins for English and 37 for Arabic. The controller-language effect was smaller. Their released catalogs retain executable names across conditions. We crossed both languages independently and kept Arabic requests, replies and stable identifiers fixed. [Paper, §IV-C](https://arxiv.org/html/2601.05101v1) · [Pinned catalog audit](../2026-11-30/kubrak-catalog-audit.json) |
| Temperature | The authors' released CLI sets 0.001. We compared it with 1.0. At 0.001 the four language combinations produced 90 correct actions across 96 tuning assignments, versus 83/96 at 1.0. These are repeated judgments on the same 24 cases. [Pinned source setting](https://github.com/kubrak94/gorilla/blob/3e9a71fef7969ce21c2f58c1418bcecfdd396b33/berkeley-function-call-leaderboard/bfcl_eval/__main__.py#L115-L117) |
| Reasoning effort and output allowance | The gpt-oss authors document low, medium and high reasoning effort as a quality/latency trade-off. We tested all three plus omission at both 1,024 and 2,048 output tokens. The service echoed each explicit setting. With effort omitted, it reported no named effort. [OpenAI model card](https://huggingface.co/openai/gpt-oss-20b) · [Inference results](inference-summary.json) |
| What counts as success | ArabicFC evaluates abstention, selection and argument extraction. We score these mechanical decisions, then separately check the external receipt and Arabic-script reply. State, permissions and clarification are verified in four separately authored public-protocol controls. [AISA-ArabicFC](https://aclanthology.org/2026.arabicnlp-sharedtasks.198/) · [τ-bench](https://arxiv.org/abs/2406.12045) |

## Language and temperature

We selected 48 distinct released Arabic BFCL records and their bilingual catalogs at revision `3e9a71fef7969ce21c2f58c1418bcecfdd396b33`. The tuning and confirmation groups each contain eight one-tool cases, eight multiple-choice cases and eight irrelevance cases. The source IDs and hashes identify every record. Each assignment started a fresh production CLI subprocess. The model saw the released Arabic request, selected descriptions, tools and the same Arabic public policy. The caller kept the source references and receipt out of the model input. [Manifest](manifest.json) · [Selection and scoring code](../../research/calibrate_arabic.py) · [Pinned source release](https://github.com/kubrak94/gorilla/tree/3e9a71fef7969ce21c2f58c1418bcecfdd396b33/berkeley-function-call-leaderboard/bfcl_eval/data)

The primary score requires the expected first native call with accepted scalar arguments, or a finished answer without a call on an irrelevance case. An external observer acknowledges a call without executing a domain operation. The secondary score additionally requires normal termination, Arabic script, and the exact external receipt when a call was required. Each trial allows one external action and two model calls. The observer's policy asks for an Arabic acknowledgment and disclosure of non-execution. The automated score checks the literal receipt and script. The meaning and quality of the Arabic prose remain unreviewed.

| Controller | Tool descriptions | Temperature | Tuning correct action / 24 | Tuning through final reply / 24 |
| --- | --- | ---: | ---: | ---: |
| English | English | 0.001 | 23 | 18 |
| English | Arabic | 0.001 | 23 | 21 |
| MSA | English | 0.001 | 22 | 16 |
| MSA | Arabic | 0.001 | 22 | 19 |
| English | English | 1.0 | 20 | 18 |
| English | Arabic | 1.0 | 23 | 21 |
| MSA | English | 1.0 | 21 | 13 |
| MSA | Arabic | 1.0 | 19 | 16 |

The selection rule ranked correct actions, then completions, then preferred the literature settings on ties. The English-controller, Arabic-description, 0.001 arm led tuning under that rule. On 24 separate public confirmation cases it scored **21/24** correct actions against **20/24** for the English-description reference. Each achieved **19/24** through the final reply. Only one case favored Arabic descriptions and none favored English. The two-sided exact paired McNemar p-value was 1.0. The pre-specified rule retains the reference unless the challenger improves confirmed primary outcomes at p < 0.05. This sample leaves considerable uncertainty about the difference. [All 240 assignments](trials.jsonl) · [Summary](summary.json) · [Paired testing in NLP](https://aclanthology.org/P18-1128/)

## Reasoning and output budget

We then fixed English instructions and descriptions, Arabic replies, and temperature 0.001. Twelve additional distinct Arabic records, four per category, produced 96 paired assignments. Each cell below shows **correct action, then completion**, both out of 12. The decision rule required a paired improvement over default/1,024 after adjustment for seven challengers and at least as many completions. No challenger qualified. [Selection, comparison rule and checker](../../research/check_inference_settings.py) · [Additional source IDs and hashes](inference-manifest.json) · [All capacity and stress trials](inference-trials.jsonl)

| Reasoning sent | 1,024 output tokens | 2,048 output tokens |
| --- | --- | --- |
| Provider default | 11, 11 | 11, 10 |
| Low | 10, 9 | 10, 10 |
| Medium | 11, 11 | 11, 11 |
| High | 5, 4 | 5, 5 |

Across the two high-effort cells, 13 runs exhausted the respective output allowance and supplied no final answer. Separately, we replayed all four original empty-at-limit incidents in their original language and temperature settings at both caps. Two completed at 1,024 and three at 2,048. Repeating a request can change its outcome even at low temperature. A blanket increase did not improve the primary score on the fresh 12. [Per-case results](inference-summary.json)

## Failure analysis and workflow checks

- In the initial 192 tuning assignments, 18 expected calls never reached the observer and one call missed its source argument target. Four of those absent calls used all 1,024 output tokens and produced an empty answer. One other returned an unsupported provider item. Its precise cause remains unresolved. Across both primary phases, 34 otherwise correct actions missed the literal receipt in an Arabic-script final answer. These measures do not establish semantic Arabic quality.
- On confirmation both finalists used `5` where a 5% yield source expects `0.05`, and requested four decimals where the reference permits two or omission. The schemas leave the yield scale and default precision unspecified. Both wrote `3x^2` where the saved source expression used `3x**2`. Our strict expression matcher retains the distinction. Applying the original BFCL string normalization would accept both expressions, raising the primary totals to 22/24 and 21/24 with the same one-case difference. The reference arm also produced `en` where the released answer accepts `English`. Its field is free text. These are reference mismatches with plausible semantic alternatives. [Individual outputs and grades](trials.jsonl) · [Upstream string checker](https://github.com/kubrak94/gorilla/blob/3e9a71fef7969ce21c2f58c1418bcecfdd396b33/berkeley-function-call-leaderboard/bfcl_eval/eval_checker/ast_eval/ast_checker.py#L174-L198)
- The actual service exposed a compatibility issue before scoring. Bedrock gpt-oss can return typed reasoning text where the original harness required encrypted replay. Version 0.3 replays both supported forms in memory and redacts both from traces. The real CLI completed **4/4** independent controls using the selected preset and normal serial budgets. They checked exact Arabic record identifiers, clarification before lookup, search followed by a read using a returned ID, and a denied reservation with an unchanged external store. [Observed replies, state checks and token usage](workflows.json) · [External control code](../../research/check_workflows.py) · [Official replay guidance](https://developers.openai.com/cookbook/articles/gpt-oss/handle-raw-cot)

## Population, cost and reproduction

The measured work comprised **60 distinct released Arabic source cases**. The 240 language/temperature assignments, 96 fresh-case assignments, eight deliberate stress reruns and four authored workflow controls total **348 trials and 554 hosted model calls**. All used `openai.gpt-oss-20b` through the Bedrock Mantle Responses endpoint in `us-east-1`. AWS returned the same model name and did not expose an immutable weights revision in the measured metadata. Published standard rates were $0.07 per million input tokens and $0.30 per million output tokens. The 372,673 input and 117,539 output tokens imply **$0.06135** for the measured runs. This excludes preliminary connectivity probes and is a rate estimate. [AWS regional price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/us-east-1/index.json)

The source data were public, purposively selected, supported scalar schemas with compatible IDs. JSON Schema adaptation maps BFCL root `dict` to `object` and `float` to `number`. The source Arabic translations and English source answer variants were reused. This is one model, one observation per ordinary case/setting, and short trajectories. The 500 Sarj education and healthcare cases were outside this harness calibration. Human review of Arabic wording and transfer to those domain workflows remain pending.

Install the package from this checkout. The following verifies the saved evidence without credentials or inference:

```sh
uv venv --python 3.12
uv pip install --python .venv/bin/python .
git clone --filter=blob:none --no-checkout https://github.com/kubrak94/gorilla.git /tmp/sarj-kubrak-source
git -C /tmp/sarj-kubrak-source fetch --depth 1 origin 3e9a71fef7969ce21c2f58c1418bcecfdd396b33
.venv/bin/python research/calibrate_arabic.py /tmp/sarj-kubrak-source reports/2026-12-01 --verify
.venv/bin/python research/check_inference_settings.py /tmp/sarj-kubrak-source reports/2026-12-01
.venv/bin/python -I -m unittest discover -s tests -q
```

All **51 software tests** passed from the installed wheel on Python 3.11 and 3.12 on macOS. To repeat paid calls, set a short-lived `AWS_BEARER_TOKEN_BEDROCK` using the intended AWS profile. Choose a new results path and run the same production CLI through the external study drivers. A replay can differ from the saved outcomes. [AWS short-term key setup](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html)

```sh
.venv/bin/python research/calibrate_arabic.py /tmp/sarj-kubrak-source runs/recalibration --live
.venv/bin/python research/check_inference_settings.py /tmp/sarj-kubrak-source runs/recalibration --live
.venv/bin/python research/check_workflows.py runs/recalibration/workflows.json
```
