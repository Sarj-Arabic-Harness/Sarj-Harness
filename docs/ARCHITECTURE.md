# Independent implementation

The project requires the harness and any benchmark environment to be developed and installed separately. A caller can start the harness as a child process and exchange public messages through its standard input and output. [Decision record](DECISIONS.md) · [Wire protocol](PROTOCOL.md)

| Harness-owned code | Responsibility |
| --- | --- |
| `agent.py` | Fresh independent agent loop, context, call ordering, budgets and termination |
| `provider.py` | Direct Responses HTTP transport; no SDK or Inspect adapter |
| `profiles.py` | Versioned generic Arabic/English instructions and response language |
| `catalogs.py` | Select public description text, preserve machine fields and identify matched public inputs by hash |
| `contracts.py`, `codec.py` | Harness-owned public data types and faithful UTF-8 JSON boundaries |
| `channel.py` | Serialized external tool/user requests and correlated replies |
| `cli.py` | Standalone executable, configuration, optional trace and process I/O |
| `tests/` | Independent engineering controls; no imported benchmark fixtures |

The package never loads a benchmark or environment implementation. It sends a proposed tool call on the wire, waits for the external reply, adds that actual reply to the public conversation, and invokes the model again. It has no access to an environment's database, reset method, consent controller, evaluator or private snapshots.

An external integration can implement the documented packets in its own project and language. The caller owns reset, environment lifecycle and scoring. Sarj benchmark integration is pending.

`tests/test_independence.py` checks standard-library-only production imports and imports the installed application from an unrelated directory using isolated Python. A separate clean installation check is recorded in the verification report. These are code-independence checks, not proof that arbitrary untrusted host code is sandboxed.

The first provider adapter is deliberately narrow. There is no model-weight loading, download or model-server launch code. More model providers and MCP may be added through independently implemented adapters after conformance tests; no benchmark code is needed for either extension.
