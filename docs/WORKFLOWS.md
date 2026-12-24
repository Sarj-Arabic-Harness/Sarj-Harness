# Arabic workflows on hosted APIs and localhost

Version `0.6.0.dev1` adds optional assistance to the standalone agent. The default is `--workflow baseline`. This preserves the reference decision loop from the [December study](FANAR_100_RUN.md). Use the archived wheel and pinned settings for a historical reproduction. The new package has a different version, telemetry and transport code.

## Start here

From the repository root, install the package into an environment with Python 3.11 or newer. The runtime uses only the standard library.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/sarj-harness --list-providers
.venv/bin/sarj-harness --check-catalogs < examples/paired-catalog.jsonl
```

The two CLI checks above are offline. The next examples make **real inference requests** if you run them. Choose one route and substitute a model served on that endpoint. [The sample input](../examples/arabic-request.jsonl) requests a rephrasing in Arabic, has no tools and uses no benchmark data. It checks the connection and Arabic text path only.

### Hosted API

Set `OPENAI_API_KEY` in the calling environment for the default Responses endpoint. To connect to an alternative API, give the full HTTPS URL and the name of a dedicated credential variable. Use only a trusted endpoint for that key.

```sh
.venv/bin/sarj-harness --workflow assisted --provider responses \
  --model YOUR_MODEL < examples/arabic-request.jsonl

.venv/bin/sarj-harness --workflow assisted --provider chat-completions \
  --model YOUR_MODEL --endpoint https://your-host.example/v1/chat/completions \
  --api-key-env YOUR_HOST_KEY < examples/arabic-request.jsonl

.venv/bin/sarj-harness --workflow assisted --provider anthropic-messages \
  --model YOUR_MODEL --api-key-env ANTHROPIC_API_KEY < examples/arabic-request.jsonl
```

Responses and Chat Completions default to the corresponding OpenAI endpoints and `OPENAI_API_KEY`. Messages uses the Anthropic endpoint and `ANTHROPIC_API_KEY`. The legacy `--provider-api anthropic-messages` invocation requires its own explicit endpoint. For Bedrock, select the correct endpoint and pass `--api-key-env AWS_BEARER_TOKEN_BEDROCK` as in the [README](../README.md). Keep secrets out of argument files, sample packets and traces.

### Localhost

Use a running server with the appropriate native API. The harness neither downloads model weights nor launches a server. Anonymous mode discards ambient API keys and requires an explicit loopback endpoint. For authenticated local inference replace `--allow-unauthenticated-loopback` with `--api-key-env YOUR_LOCAL_KEY`.

```sh
.venv/bin/sarj-harness --workflow assisted --provider chat-completions \
  --model YOUR_LOCAL_MODEL --endpoint http://localhost:8000/v1/chat/completions \
  --allow-unauthenticated-loopback < examples/arabic-request.jsonl

.venv/bin/sarj-harness --workflow assisted --provider responses \
  --model YOUR_LOCAL_MODEL --endpoint http://127.0.0.1:8000/v1/responses \
  --allow-unauthenticated-loopback < examples/arabic-request.jsonl
```

The exact loopback names are `localhost`, `127.0.0.1` and `[::1]`. Loopback requests bypass proxies. Off loopback use HTTPS and a credential. Choose an API your server implements, including native tool calls and result IDs. For example the Chat Completions adapter sends `max_completion_tokens`, while Responses sends `max_output_tokens`. A base URL ending at `/v1` is insufficient. The optional [deployment profiles](MODEL_PORTABILITY.md) select the studied model and parser assumptions. Fanar uses a specific Hermes configuration. Do not apply it to an unrelated server.

### Exercise real transports without a paid model

```sh
.venv/bin/python -I -m unittest discover -s tests -p 'test_workflow*.py' -v
```

The endpoint fixtures run a CLI subprocess, a local HTTP server, an Arabic clarification, a tool round trip and a final answer on all three wires. They also test authenticated HTTPS on loopback with an ephemeral test certificate when OpenSSL is available. No external application, evaluator or API key is needed. Live servers can differ in supported fields and parsing. Check each deployment independently before collecting scores.

## What changes in the loop

| Selection | Behavior |
|---|---|
| `--workflow baseline` | Original full-history controller and tool-result delivery. No workflow features are enabled. |
| `--workflow assisted` | Enables the five features below. Actual user replies use a separate user role when the caller's public envelope permits it. |
| `--workflow-feature recovery` | Isolate one feature on the baseline. Repeat this option to combine features. |
| `--workflow assisted --without-workflow-feature evidence` | Remove one feature for a controlled comparison. Repeat to remove others. |
| `--user-reply-mode user-message` or `tool-result` | Isolate reply delivery independently from the five features. |
| `--compact-guide` | Shorten the duplicated schema guide while retaining native tool definitions, original field names, values and full history. Available in either mode. |
| `--review-once` | Allow one extra model decision within the original budget before dispatch. Off in both presets. See the limitations below. |

The equivalent Python entry point is `Agent(provider, workflow="assisted")`. For individual features pass `workflow=WorkflowOptions.resolve(enable=["recovery", "state"])` using `sarj_harness.workflow.WorkflowOptions`. For every task or caller-mandated session reset create a fresh agent. Do not carry approvals or receipts into another session.

| Feature | Input and decision |
|---|---|
| `state` | References the latest user event, proposal, outcome, committed action and remaining model and external calls. Prompts the model to identify the next unresolved step and check changed requests. A proposal pointer never grants authority. |
| `recovery` | Distinguishes confirmed no-effect rejection, conflict, denial and retryable failure. Compares consecutive attempts by canonical typed arguments and error context. Different transport IDs and object key order do not break the comparison. The model chooses what to do next. |
| `evidence` | Keeps pointers to four recent source observations and the latest artifact fields. Retains bounded page, line and revision numbers where available. Reminds the model to read a required guide and verify citations against the original passages. |
| `communication` | Adds final-answer and question guidance based on the offered tools and public response type. Requests checks of content, grounding, authorization and Arabic output before completion. |
| `actions` | Intersects the initial tools with current public allowed actions. A protocol update cannot introduce a new tool. A disallowed direct final or malformed action list stops the run. |

The index is a reminder. The complete information stays in the original public conversation. Text from a tool never becomes a system instruction. The harness has no access to task IDs for routing, hidden rubrics, future replies or reference answers. It cannot guarantee semantic correctness, determine whether a passage supports a claim, or authorize a transaction. The external executor must validate all actions, permissions and resulting state.

### One draft review

Use this only when the caller permits a model-side revision and accounts for it. One pre-dispatch draft may be withheld if it repeats an unchanged confirmed conflict, violates the shape of a communication action, mixes prose with a designated terminal call, or has a clear public response-type mismatch. The original assistant event stays in the trace. The model gets a short reason and makes a new decision from the last valid history. No synthetic receipt is added. No submitted action is rewritten.

This is a limited structural check covering simple types, required keys, extra fields in closed objects, nested fields, array items and minimum string lengths. Full schema and semantic validation remain external. A model call must still be available. Invalid JSON in a native tool call, unknown commits, mismatched IDs, refused or parallel calls never initiate a repair. A second bad draft follows ordinary rules. With review enabled, one caller exchange can involve two model requests. Keep review off with legacy bridges that assume one generation per exchange. Record every model request and include all its costs.

## Observability and fair comparisons

Supply a new private path with `--trace PATH`. The command refuses to overwrite existing files. The JSONL contains public conversation content and may be sensitive. It records the first effective prompt digest, per-turn cues and digests for adaptive runs, request size, provider elapsed time, external response timing, available token counts and any withheld drafts. Provider time includes connection and model wait. It cannot separate queueing from token generation without server telemetry.

```sh
python3 -I research/workflow_trace.py PATH
python3 -I research/compare_workflows.py outcomes.csv
```

The first command reports aggregate diagnostics from one existing trace without emitting raw conversation text. The second consumes **already scored** paired results. See the [comparison schema and metrics](COMPARISON.md). A finished reply is a transport outcome. Only the caller can establish success.

For experiments, freeze provider, model revision, sampling, user simulation, tool catalog, deadlines and grader. Change one feature per comparison, include past successes and failures, and publish excluded trials. Keep controller language, catalog language and answer language separate. Use independent development cases before freezing procedures. No per-user learning or automatic updates happen on evaluation tasks.
