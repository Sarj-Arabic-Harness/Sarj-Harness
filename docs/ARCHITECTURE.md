# Independent implementation

The project requires the harness and any benchmark environment to be developed and installed separately. A caller can start the harness as a child process and exchange public messages through its standard input and output. [Decision record](DECISIONS.md) · [Wire protocol](PROTOCOL.md)

| Harness-owned code | Responsibility |
| --- | --- |
| `agent.py` | Fresh independent agent loop, context, call ordering, budgets and termination |
| `provider.py`, `wires.py`, `messages.py` | Shared HTTP transport and native Responses, Chat Completions and Messages conversions |
| `deployment.py`, `hermes.py` | Declared deployment capabilities and optional model-specific framing |
| `observations.py` | Caller-envelope interpretation and correlated user-message delivery |
| `workflow.py`, `workflow_guidance.py` | Temporary public event index, action availability and bilingual guidance |
| `review.py` | Optional pre-dispatch structural checks on communication drafts |
| `profiles.py` | Versioned generic Arabic/English instructions and response language |
| `catalogs.py` | Select public description text, preserve machine fields and identify matched public inputs by hash |
| `contracts.py`, `codec.py` | Harness-owned public data types and faithful UTF-8 JSON boundaries |
| `channel.py` | Serialized external tool/user requests and correlated replies |
| `cli.py` | Standalone executable, configuration, optional trace and process I/O |
| `tests/` | Independent engineering controls; no imported benchmark fixtures |

The package never loads a benchmark or environment implementation. It sends a proposed tool call on the wire, waits for the external reply, adds that actual reply to the public conversation, and invokes the model again. It has no access to an environment's database, reset method, consent controller, evaluator or private snapshots.

An external integration can implement the documented packets in its own project and language. The caller owns reset, environment lifecycle and scoring. See [workflow controls and compatibility](WORKFLOWS.md) and the [historical study setup](FANAR_100_RUN.md).

`tests/test_independence.py` checks standard-library-only production imports and imports the installed application from an unrelated directory using isolated Python. A separate clean installation check is recorded in the verification report. These are code-independence checks, not proof that arbitrary untrusted host code is sandboxed.

An endpoint must already be running. New API adapters can implement the model-turn contract without importing an environment. See [model portability](MODEL_PORTABILITY.md).
