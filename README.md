# Sarj Harness

**0.6.0.dev1** · [Hosted and localhost quickstart](docs/WORKFLOWS.md) · [Offline workflow comparison](docs/COMPARISON.md) · [Installed-package verification](reports/2026-12-24/VERIFICATION.md)

Use `--workflow assisted` to track public decisions and evidence, handle changes to the user's request, and receive targeted feedback on rejected actions. The baseline remains the default. The optional `--review-once` experiment is separate and consumes model budget. A caller still owns authorization, execution and scoring.

A standalone agent that can follow Arabic instructions, ask for clarification, invoke tools over multiple turns and reply in Modern Standard Arabic. The harness runs the model loop. An external system executes actions, owns permissions and state, and evaluates the outcome. They exchange UTF-8 JSONL. The harness package has zero third-party runtime dependencies.

**Why these choices?** The decision record connects each design choice to its source, engineering rationale, test and remaining uncertainty. It covers the Arabic naming evidence, OpenAI and Anthropic implementations, and the separate roles of the harness and benchmark. [Decision record](docs/DECISIONS.md) · [Architecture](docs/ARCHITECTURE.md) · [Wire protocol](docs/PROTOCOL.md)

## Tested Arabic configuration

For hosted `openai.gpt-oss-20b` on Bedrock, use the paired-catalog preset below. It selects English controller instructions and tool descriptions, Modern Standard Arabic replies, and temperature `0.001`. In a 24-case confirmation, English and Arabic tool descriptions each completed 19 cases through the final reply. The experiments and individual results are in the [hosted calibration report](reports/2026-12-01/CALIBRATION.md).

From the checkout, with a short-lived Bedrock credential in `AWS_BEARER_TOKEN_BEDROCK`, start the ordinary JSONL process:

```sh
.venv/bin/sarj-harness @configs/bedrock-gpt-oss-20b-ar.args
```

The external program supplies the paired `begin` packet and replies to tool or clarification requests. This preset applies to this hosted model. The generic CLI supports independently choosing the controller language, catalog language, response language, sampling temperature and reasoning effort. [Preset](configs/bedrock-gpt-oss-20b-ar.args) · [Paired example](examples/paired-catalog.jsonl)

## What works

- Independent multi-turn model/tool orchestration and optional user clarification.
- New generic MSA Arabic and English controller profiles, with separate response-language selection and recorded prompt hashes. Arabic semantic approval remains pending.
- Responses, Chat Completions and Anthropic Messages transports over HTTPS or local loopback. Native IDs, schemas and Arabic values are preserved.
- Model-call, external-call, output-token, request-size and wall-clock checks. Unknown usage remains unknown; no dollar-cost guarantee is inferred.
- Original public replies and errors retained, optional UTF-8 traces, no automatic request retry or replay of uncertain external actions.
- A fresh agent instance per run. A local model is served by a separate process. The harness never launches models or a benchmark.

## Install and test independently

From **this** project directory:

```sh
uv venv --python 3.12
uv pip install --python .venv/bin/python .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/sarj-harness --help
```

The tests use authored engineering fixtures and loopback HTTP. See the [current hosted and software results](reports/2026-12-01/CALIBRATION.md) and the [earlier wheel and catalog checks](reports/2026-11-30/VERIFICATION.md). The [initial verification](reports/2026-11-12/VERIFICATION.md) records the earlier 30-test baseline.

## Run with an external tool system

Configure `OPENAI_API_KEY` in the calling process, outside source files. The application does not load another project's `.env`, credentials or configuration. Choose the hosted model explicitly:

```sh
.venv/bin/sarj-harness --model YOUR_HOSTED_RESPONSES_MODEL \
  --controller-language ar --response-language ar \
  --max-external-calls 8 \
  --max-output-tokens 1024 --max-wall-seconds 120
```

The external caller writes a `begin` packet on stdin and reads JSONL events on stdout. When the agent emits a tool/user request, the external caller supplies the correlated reply. This is an application protocol, not MCP and not Sarj's benchmark action schema. It is the only interface shared on the wire; there is no shared implementation or schema package.

The default serial budget covers eight external actions and a ninth model call for the final reply. An explicit `--max-model-calls` overrides that calculation.

## Compare English and Arabic tool descriptions

Keep a single catalog with stable IDs such as `read_record`. In a paired request, supply the English descriptions in `tools` and their Arabic counterparts in `arabic_descriptions`. The harness selects English by default for this format. With an ordinary `tools` packet it continues to use the supplied prose in any language.

```sh
.venv/bin/sarj-harness --check-catalogs < examples/paired-catalog.jsonl
```

This offline check verifies the allowed description fields and prints the two catalog fingerprints and their shared public-input fingerprint. To run a trial, the external executor starts the ordinary CLI with `--model MODEL --catalog-language en` or `--catalog-language ar`, sends the same begin packet and responds to tool requests. The controller and reply language remain independently selectable. [Runnable example](examples/paired-catalog.jsonl) · [Protocol](docs/PROTOCOL.md#paired-tool-descriptions) · [Audit of the source paper and released catalogs](docs/DECISIONS.md#what-the-literature-measured)

## Boundaries and current limits

The caller supplies only public request/context, policy and tool definitions. It must keep private evaluator material out of that public payload. Tools and permissions, including consent, are enforced externally. `finished` means the model delivered an answer; it is not proof that an environment outcome is correct.

The model loop supports text and sequential native calls. For Bedrock’s Anthropic Messages API use `--provider-api anthropic-messages --model us.anthropic.claude-sonnet-5-5 --endpoint https://bedrock-runtime.us-east-1.amazonaws.com/anthropic/v1/messages --api-key-env AWS_BEARER_TOKEN_BEDROCK`. Signed thinking blocks stay in memory for replay and are redacted in the native Messages trace. Streaming, parallel calls, provider-hosted tools and MCP transport are outside this interface. Tool names must be API-compatible. The external executor owns full JSON Schema validation. See [protocol details](docs/PROTOCOL.md).

Profiles are AI-authored drafts. Compaction, dialect detection, semantic grading and a new RTL viewer are deferred. Full public history is retained with explicit overflow/failure behavior. HTTP timeout is a socket timeout plus elapsed-time checks; arbitrary trusted Python callbacks cannot be forcibly preempted. An ordinary process is not a security sandbox for malicious host code. No environment, simulator or benchmark-validity claim is made.
