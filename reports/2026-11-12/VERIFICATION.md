# Independent harness implementation and verification

12 November 2026. Local repository: `Sarj-Harness`, separate from the benchmark's Git repository. No remote, push or commit. This replaces the former benchmark-adapter/shared-loop reuse plan.

## Delivered implementation

Newly written, independently packaged agent loop, direct hosted Responses HTTP client, generic Arabic/English profiles, public JSONL tool/user channel, CLI, traces and budgets. Zero third-party runtime dependencies, no Inspect, no benchmark/environment code imports, vendor snapshots, shared schema packages or compatibility shims. All domain tools execute externally.

The harness can finish text interactions, carry tool observations across multiple turns, ask the external user for missing information, preserve Arabic strings and native call IDs, and stop on malformed/unoffered/duplicate calls, budget exhaustion, disconnects and transport failures. It neither resets nor grades an environment or grants domain permissions.

## Actual execution

| Check | Result |
| --- | --- |
| Independent installed project's full test suite | 30 test methods passed, 0 failures/errors; 4.283 seconds |
| Wheel installed into a new virtual environment in an unrelated temporary directory | Same 30 methods passed, 0 failures/errors; 4.275 seconds |
| Benchmark checkout in the relocated test directory | Absent |
| Installed wheel's `Requires-Dist` | None |
| Production import audit | Standard library and own relative imports only; no benchmark/Inspect imports |
| Isolated import using `python -I` from an unrelated directory | Passed; package imported from its own installed site-packages |
| Real CLI multi-turn exchange against a loopback HTTP fixture | Actual tool request, independently supplied reply and final answer delivered with native correlation |
| New CLI entry point `sarj-harness --help` | Executed successfully |
| Benchmark tracked runtime, native source, data, configs, tests and dependency diff | Empty; only supersession documentation updated |
| Hosted model inference / local model inference | 0 / 0 |

These are **30 software test methods repeated in two installations**, not 60 benchmark cases, model trials or performance scores. The tests use authored fixtures, loopback HTTP responses and pipe/subprocess I/O. No prior benchmark test results are credited to this application.

Coverage includes multi-turn Arabic observations, separate controller/prose languages, raw Unicode/digit/ID preservation, schema fidelity, user clarification, unknown/private top-level fields, duplicate IDs, unsupported parallel output, malformed JSON, missing credentials, HTTP errors, blocked redirects, response-size limits, partial-line timeout, packet framing, wrong reply correlation, uncertain external completion, reasoning replay, refusals and explicit context/turn/time limits.

## Reproduce

From this independent repository:

```sh
uv venv --python 3.12
uv pip install --python .venv/bin/python .
.venv/bin/python -m unittest discover -s tests -v
uv build --wheel
.venv/bin/sarj-harness --help
```

The relocation check installed the built wheel with `--no-deps` into a fresh virtual environment outside the workspace, copied only this project's tests/source metadata for the static checks, removed `PYTHONPATH` and API credentials from the test process, and executed the full suite. Imports used the installed wheel, not a source path injection.

Local logs: `runs/verification-20261112/local.log` and `standalone.log`. [Receipt and fingerprints](RESULTS.json).

## Current limits

This is a first independent implementation, not a validated Arabic performance claim. Generic profiles need independent bilingual review. Live hosted-model smoke, Sarj-specific integration, MCP, direct Anthropic transport, parallel/streaming/native-hosted tools and sandboxed untrusted executable agents are not implemented or tested. No 500-case benchmark execution occurred here.

The caller must supply only public material. Full argument-schema validation, actual consent/permissions and outcome grading remain wholly external. `finished` means an agent answer was returned, not environment success. Budget checks and socket timeouts are not an OS sandbox or a universal dollar-spending guarantee. No human approval was created.
