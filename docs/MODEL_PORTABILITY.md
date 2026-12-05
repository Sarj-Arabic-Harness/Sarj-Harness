# Running the same Arabic agent with different models

Sarj Harness has one decision loop. A model can ask a question, propose a tool call, correct a rejected attempt or finish. An independent caller runs the benchmark. An API adapter translates messages. A deployment profile identifies the model and the server settings used to serve it.

```text
Benchmark process                Standalone harness                         Hosted endpoint
tools, simulator, state    ⇄    public JSONL ⇄ controller ⇄ API adapter    ⇄ model + serving parser
permissions and grading
```

## Decisions and evidence

| Decision | Basis and limits of the evidence |
|---|---|
| **One loop, one public contract, one adapter per API family.** Each adapter preserves native IDs, role distinctions, stop reasons, usage and continuation data. Multiple models can share one adapter. | Inspect and OpenAI's Agents SDK demonstrate this extension pattern. In a comparison of 66 combinations, model rankings changed with the harness and task. That supports validating combinations individually. It provides no universal Arabic preset. [Inspect](https://inspect.aisi.org.uk/extensions-model-api.html) · [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/models/) · [Li et al.](https://arxiv.org/abs/2610.00917) |
| **Use native sequential calls in the primary comparison.** Preserve accompanying prose and dispatch one valid call once. An Arabic question reaches the user when the harness emits a correlated question. A string that resembles a native call remains text. | In 42 of 53 historical Qwen gains the old controller had rejected prose alongside one call. Seven repeated the combination in their successful December trajectories. Several settings changed together. This evidence identifies an interoperability issue and leaves its causal contribution open. [Public-turn replay](../reports/2026-12-04/archived-turns.json) · [Native tool interactions](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) |
| **The executor determines whether a failed action can be corrected.** A definite rejection with zero effects can carry a public field error. The model supplies new arguments and consumes its existing budget. A lost write receipt ends the trial with an unresolved outcome. | The December benchmark integration stopped on 13 Fanar education drafts. With the repaired benchmark executor, all 13 archived errors reached the next model turn. In a live run, Fanar corrected every recurring invalid draft and saved 12 drafts across those 13 cases. The external caller owns the state needed to distinguish a rejected write from a committed one. [Protocol and recovery](PROTOCOL.md#validation-recovery-and-delivery) · [Anthropic tool errors](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) |
| **Keep Arabic interaction and machine fields stable.** Use MSA requests and finals for the primary Arabic condition. Record controller and catalog language separately. Use the same callable IDs, JSON keys, codes, units, time values and Arabic strings across models. The paired catalog defaults to English reference descriptions. | Arabic tool-use studies motivate separate language factors. String and identifier fidelity is also an API contract. Both catalog languages completed 19/24 cases on the earlier gpt-oss confirmation. See the comparison on another model below. [Kubrak et al.](https://arxiv.org/abs/2601.05101) · [Ersoy et al.](https://aclanthology.org/2025.arabicnlp-main.28/) · [gpt-oss results](../reports/2026-12-01/CALIBRATION.md) · [Qwen results](../reports/2026-12-04/VERIFICATION.md) |
| **Pin each deployment and freeze comparison settings.** Declare model revision, server image, template, parser and context. Match public inputs, tool opportunities, permissions and budgets across models. Declare any model-specific sampling, reasoning or budget change as a separate condition. | vLLM documents parser and template dependencies. Resource budgets and cost affect agent comparisons. A deployment receipt identifies the declared settings. Runtime model identity and a server-side manifest provide separate evidence of what actually served the requests. [vLLM](https://docs.vllm.ai/en/stable/features/tool_calling/) · [AI Agents That Matter](https://arxiv.org/abs/2407.01502) |
| **Keep grading in the benchmark process.** The harness records public proposals, delivered questions, replies and receipts. Only the external evaluator can assert consent, a persistent write or task success. | τ-bench checks final database state. ToolSandbox evaluates intermediate milestones and prohibited states. Process separation is Sarj's engineering choice for preserving that ownership. [τ-bench](https://arxiv.org/abs/2406.12045) · [ToolSandbox](https://github.com/apple-aiml-research/ToolSandbox) |

## Select a deployment

Set the named endpoint variable to the full API route and its key variable to a credential in the calling process. Then start the same executable. The caller supplies its public begin packet and responds to requests on stdout.

```sh
sarj-harness --deployment fanar
sarj-harness --deployment qwen
sarj-harness --deployment jais
sarj-harness --deployment k2
```

| Profile | Model | API family | Tool parser | Evidence for this model revision |
|---|---|---|---|---|
| [fanar](../src/sarj_harness/deployments/fanar.toml) | QCRI/Fanar-2-27B-Instruct | Responses | hermes | 250 archived December assignments, public decisions replayed |
| [qwen](../src/sarj_harness/deployments/qwen.toml) | Qwen/Qwen3.8-27B | Responses | qwen3_coder | 250 archived December assignments, public decisions replayed |
| [jais](../src/sarj_harness/deployments/jais.toml) | inception42/Jais-3-32B | Chat Completions | k2_horizon | 15 historical Chat responses replayed across the five-case smoke |
| [k2](../src/sarj_harness/deployments/k2.toml) | IFM/K2-Horizon-7B | Chat Completions | k2_horizon | 9 historical Chat responses replayed across the five-case smoke |

For example, the Fanar file names `SARJ_FANAR_ENDPOINT` and `SARJ_FANAR_API_KEY`. For an explicitly configured, keyless loopback tunnel use `--allow-unauthenticated-loopback`. The four profiles share the ordinary CLI budgets. Historical output caps in a profile are evidence about earlier runs. The caller sets the cap for a new study. Omitting temperature and reasoning uses each endpoint’s own defaults. Matching these omissions fixes the policy across models but does not establish equal effective decoding settings. No remote launcher is bundled.

## Add a model or API

- **A new model on an existing API** needs a model ID, endpoint and credential variable. For a reusable deployment copy a profile, update the declarations, then run `sarj-harness --deployment path/to/model.toml`. A deployment may narrow the protocol with a top-level `capabilities` list or declare `unsupported_schema_keywords`. An incompatible tool schema stops before inference. Omitting these fields leaves the actual endpoint's feature support to qualification.
- **A new API family** needs a trusted installed Python package with an entry point in `sarj_harness.providers`. Its factory accepts keyword arguments `model`, `endpoint`, and `api_key`. It returns an object with `model`, `wire`, and `generate(payload, timeout)`. The wire maps native messages and receipts to the shared ordered turn. New providers may narrow capabilities. Only the selected plugin loads. [Model turn and adapter contract](../src/sarj_harness/model_api.py) · [Installed-plugin end-to-end test](../tests/test_model_portability.py)

```toml
[project.entry-points."sarj_harness.providers"]
my-api = "my_package:make_provider"
```

```sh
sarj-harness --list-providers
sarj-harness --provider chat-completions --model MODEL_ID --endpoint "$MODEL_ENDPOINT" --api-key-env MODEL_API_KEY
sarj-harness --provider my-api --model MODEL_ID --endpoint "$MODEL_ENDPOINT" --api-key-env MODEL_API_KEY
```

## Qualify a configuration

The December 4 eight-workflow qualification covered the four configurations in use that day. The revised Fanar deployment below requires a fresh endpoint check. The Arabic final-reply experiment supports a model-specific, Arabic-controller booking preset for gpt-oss. Its English-controller counterpart lost exact references. [Four-deployment engineering results](../reports/2026-12-04/pinned-workflows/REPORT.md) · [Reply intervention](../reports/2026-12-04/reply-grounding/REPORT.md)

Use separate development cases for calling tools, receiving corrections, rejecting writes and finishing in Arabic. The reusable catalog comparison holds the controller, sources and budgets fixed and varies the tool descriptions on 24 matched Arabic queries. Compare first decisions, grounded replies, failed attempts and unavailable cases. Use new cases and repeated trials for a stronger claim about transfer. Human judgments of meaning and tone remain pending. [Reproduction commands and measured results](../reports/2026-12-04/VERIFICATION.md)

Text-only models can answer tool-free tasks on a supported API. A strict text-action grammar for tool-using models without native function calls remains proposed. It would need an explicit track and matched native-capable comparison models. The primary track executes only native calls.

### Fanar automatic tool calls

Use `--deployment fanar` with the pinned Hermes server. On vLLM 0.30.0 automatic choice with an entirely non-strict catalog otherwise leaves tool JSON unconstrained. The named profile supplies an XGrammar structural tag when a tool is available. Choosing to open a Hermes call constrains its JSON framing. The model still chooses whether to call, the tool name, its arguments and the final reply. The benchmark checks permissions, missing fields and effects. Residual tool markup returned as ordinary output is preserved in the trace and reported as `native_tool_call_returned_as_text`. [vLLM automatic tool choice](https://github.com/vllm-project/vllm/blob/v0.30.0/vllm/tool_parsers/structural_tag_registry.py#L108-L124) · [Hermes parser](https://github.com/vllm-project/vllm/blob/v0.30.0/vllm/tool_parsers/hermes_tool_parser.py)

Launch the Fanar server with `--structured-outputs-config '{"backend":"xgrammar","enable_in_reasoning":true}'`. This applies the syntax guard on continuation turns even when the reasoning parser has yet to see a closing reasoning marker. The declaration and CLI switch are specific to the pinned server. [Fanar configuration](../src/sarj_harness/deployments/fanar.toml) · [vLLM reasoning gate](https://github.com/vllm-project/vllm/blob/v0.30.0/vllm/v1/structured_output/__init__.py#L233-L257)

Before a scored run, use the installed harness Python to run `python research/check_hermes_dispatch.py "$SARJ_FANAR_ENDPOINT" automatic-dispatch.json`. The first control asks the model to read a record, send its nested proposal to the external user, and receive the denial with the original call ID. The second asks for plain Arabic with the same tools available. Inspect the named checks in the receipt. [Qualification script](../research/check_hermes_dispatch.py)

### Optional workflow instructions

The CLI accepts one experimental `--workflow-guidance` value per run. The default is `baseline`. `required-sources` asks the model to consult material the public policy requires and to cite passages it actually read. `write-conflicts` asks it to check revision and operation-key rules after a confirmed no-effect conflict, follow the tool's retry instructions on a temporary failure, and inspect state when a write's outcome is unknown. The selected condition is recorded in the profile with its prompt hash. Compare each condition against the same deployment, tasks, simulator and budgets. Tool calls, permission decisions, and citations still come from the normal model and environment exchange. [Controller instructions](../src/sarj_harness/profiles.py)
