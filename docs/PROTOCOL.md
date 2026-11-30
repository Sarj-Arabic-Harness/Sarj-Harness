# Public JSONL protocol v1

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

Byte/turn/time limits are explicit. No silent compaction, tool-result replacement, malformed-JSON repair, script execution or translation of machine fields occurs. Raw provider output remains in the optional trace. For Responses replay only, null-valued optional top-level output-item fields are omitted; the argument JSON string and external values retain nulls unchanged. Reasoning items require opaque encrypted replay content; unavailable replay fails explicitly rather than silently dropping it.

Optional traces are new UTF-8 JSONL files opened exclusively. They contain public requests, provider replies, native call IDs, external observations and control metadata, never authentication headers or provider error bodies. No other project's trace, task or configuration file is read. Public task content may itself be sensitive and remains the caller's responsibility.
