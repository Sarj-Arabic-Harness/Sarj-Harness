# Public JSONL protocol v1

## Workflow extensions in 0.6

The optional `public.final_tool` names an offered function with exactly one declared required property, `content`. Its native call returns a final packet containing the typed `answer`, `final_delivery` set to `tool` and the original `call_id`. Supplying accompanying prose or extra fields is invalid. Without this explicit designation, a function named `sarj_final` is still sent to the executor as a normal tool request. The caller validates the final value either way.

When the initial public context declares `protocol.allowed_actions`, the caller may deliver a tool-response value containing precisely `messages`, `clock` and `protocol`. A business response must contain one correlated tool receipt. The outer caller is responsible for matching host-side IDs and communicating genuine events. An external question can instead deliver `public_messages`. A hosted tool response with a subsequent user update can supply `tool_result` and `subsequent_public_messages`. With user-role delivery a contiguous suffix of user text is moved after the correlated result exactly once. Its original position is marked in the model-facing receipt. Interleaved events retain their original order inside the receipt. Never supply raw third-party content as a caller envelope.

For a definite no-effect rejection the caller can answer with a `tool_error` packet carrying `call_id`, `disposition` of `correctable` and an `error` object with a nonempty `code`. A `terminal` disposition stops the run. Use `unknown_commit` if the effect is uncertain. The harness never automatically repeats an external call. The [workflow options](WORKFLOWS.md) document additional model guidance and the separately enabled one-draft review.

## Standard exchange

UTF-8, one JSON value per newline. Stdout is protocol output only. This is a newly defined harness-owned interface, not MCP or a benchmark task schema. A separate external program implements its side without importing any harness code. There are no executable function objects in the wire format.

Start one process per run. The first stdin line is:

```json
{"kind":"begin","public":{"request":"Read the supplied public record.","policy":"Read only; do not write.","tools":[{"name":"read_record","description":"Read an authorized public record","parameters":{"type":"object","properties":{"record":{"type":"string"}},"required":["record"],"additionalProperties":false},"strict":true}],"context":null,"interactive":false}}
```

`request`, `policy` and `tools` are required. `context` is optional JSON public material and `interactive` is an optional boolean. Unknown top-level public fields are rejected. This does not certify that material incorrectly placed inside `context` is public; the caller is responsible for that decision.

Each tool has a unique name matching the harness rule `[A-Za-z0-9_-]{1,64}`, a description, an object-root JSON Schema and an optional explicit `strict` boolean. Use the same executable name across languages. Descriptions can be in Arabic and are passed through as supplied. Use the external tool's declared argument keys and value formats. If `strict` is omitted the harness sends `false` to prevent implicit Responses strict-schema transformation. The source schema is otherwise unchanged. Callers choosing `true` must supply a schema supported by the provider. Domain permissions and full argument-schema validation belong to the external executor. [Tool naming and language rationale](DECISIONS.md#tool-names-and-arabic-text)

An agent function call produces a stdout line:

```json
{"kind":"tool_request","call_id":"provider-call-id","tool":"read_record","arguments":{"record":"٠٠١٥"}}
```

The external executor validates the call and replies on stdin:

```json
{"kind":"tool_response","call_id":"provider-call-id","value":{"record":"٠٠١٥","text":"أَمَل"}}
```

`value` is the actual public tool reply, any valid JSON value. Error/uncertain-commit details can be included in that value; the harness does not infer success from them or synthesize an observation. Replies must have exactly the shown envelope fields and matching call ID. One request is outstanding at a time. A disconnect, timeout or wrong ID stops the run without replaying an external operation.

If `interactive` is true, the model is also offered `harness_request_user_input`, reserved for clarification. It produces `{"kind":"user_request","call_id":"...","question":"..."}`; the caller supplies `{"kind":"user_response","call_id":"...","text":"..."}`. This delivers only user text. It does not grant environment permissions or simulate a user in the harness. The built-in tool's English description is fixed across controller profiles; external tool-description language is unchanged.

A finished stdout packet contains `kind: final`, `termination: finished` or `refused`, the actual `answer`, call counts, available per-call token usage, returned model identity and profile metadata. `finished` describes agent termination, not benchmark success. Operational/protocol failures produce `kind: error` with a stable `code` and optional numeric `http_status`, and exit code 2. CLI parser errors also exit 2. The protocol never contains an outcome score or human approval.

Byte/turn/time limits are explicit. No silent compaction, tool-result replacement, malformed-JSON repair, script execution or translation of machine fields occurs. Replay omits null-valued optional top-level output-item fields. Argument JSON and external values retain nulls. The harness accepts opaque encrypted replay and the documented gpt-oss list of nonempty `reasoning_text` parts. It keeps replay in memory for the model's next tool turn. Both sides of the optional trace replace reasoning items with a redaction marker. An unusable replay item stops execution before tool dispatch. The byte limit measures the actual wire payload before trace redaction. [OpenAI gpt-oss replay guidance](https://developers.openai.com/cookbook/articles/gpt-oss/handle-raw-cot)

Optional traces are new UTF-8 JSONL files opened exclusively. They contain public requests, provider replies, native call IDs, external observations and control metadata, never authentication headers or provider error bodies. No other project's trace, task or configuration file is read. Public task content may itself be sensitive and remains the caller's responsibility.

## Paired tool descriptions

Version 0.2 adds the optional public field `arabic_descriptions`. For this format the author supplies English reference descriptions in `tools`. Each top-level key in `arabic_descriptions` is an offered tool ID. Its value maps JSON Pointers within that declaration to Arabic strings. Provide exactly one entry for the tool description and each existing supported schema description, including nested object properties, array items, definition maps and schema combinators. Escape a literal `~` as `~0` and `/` as `~1` in property names. A property named `description` can itself have an annotation at `/parameters/properties/description/description`. [Example packet](../examples/paired-catalog.jsonl) · [RFC 6901 §3](https://www.rfc-editor.org/rfc/rfc6901#section-3) · [Schema annotations](https://json-schema.org/draft/2020-12/json-schema-validation#name-title-and-description)

The harness applies only text replacements at those locations. Schema keys, types, required lists, enums, literal objects under `const` or `default`, references, and tool order stay fixed. References are never dereferenced. Custom schema vocabulary stays as supplied. Missing or extra IDs or paths, non-string replacements and changes between blank and nonblank descriptions fail before a model call. Language labels come from the author. Semantic equivalence requires bilingual review.

Use `--catalog-language en` or `ar` on the ordinary CLI. Paired requests default to English reference descriptions. Ordinary packets pass through with language `as_supplied`. Explicit language selection requires the paired format. The programmatic `Agent.run` accepts either an ordinary parsed `PublicRequest` or the raw public dictionary, including the paired format. The reserved clarification tool has the same English description in every configuration.

The `started` trace event and the final result include `catalog.language`, `catalog.effective_sha256` for the ordered external declarations, and `catalog.comparison_input_sha256`. For paired input the last field covers the parsed public request, policy, context, interactivity, canonical English tools and rendered Arabic tools. The digest uses the harness's compact UTF-8 serialization with declaration and JSON member order preserved. It excludes private state, provider configuration and the fixed clarification tool. For ordinary input it is null. Only the selected descriptions reach the provider and trace. Run `--check-catalogs` on a begin packet to obtain both receipts without credentials or a model call.

Each traced model request records its serialized UTF-8 size. The request byte limit is configurable with `--max-request-bytes`. A local size rejection records the observed size and cap. If the provider returns an incomplete response with reason `max_output_tokens`, the CLI returns `model_output_token_limit` and dispatches no action. Other incomplete replies retain their existing error code. The default model-call ceiling equals the external-call ceiling plus one final-answer call. An explicit model-call limit takes precedence.


## Hosted inference settings

`--temperature` accepts finite numbers from 0 to 2. `--reasoning-effort` accepts `low`, `medium` or `high` on compatible models. Both are optional and apply to every model call in a run. An empty `sampling` or `reasoning` object in run metadata means the corresponding field was omitted on the wire. The model provider determines its default. Explicit values appear in the start event and final packet.

An argument file supplies one CLI argument per line. The tested Bedrock preset uses the short-lived credential in `AWS_BEARER_TOKEN_BEDROCK` through `--api-key-env`. Ordinary OpenAI runs use `OPENAI_API_KEY`. [Bedrock preset](../configs/bedrock-gpt-oss-20b-ar.args) · [AWS authentication](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html)
