# Standalone workflow verification

24 December 2026 · Package `0.6.0.dev1` · Based on the study revision `b6a6d0d` with local provider compatibility changes.

**Scope.** This is a software verification record. All conversations were synthetic. No SARJ-500 task, user simulator, benchmark judge, external model API, model weights or serving cluster was used. No score improvement has been measured.

## Installed package

The runtime has zero third-party dependencies. The development wheel `sarj_agent_harness-0.6.0.dev1-py3-none-any.whl` was built locally. Its SHA-256 is `0e2b0c41a7dee78638707a56ff15484853139bb80e20aeb224f1c43e020c432e`. All Python modules and packaged deployment TOMLs matched the checkout byte for byte. A rebuild can have a different archive digest.

| Clean virtual environment | Installed CLI checks | Full suite |
|---|---|---|
| CPython 3.11.5 | Provider listing, packaged deployments and paired catalog passed | 128 tests passed |
| CPython 3.14.3 | Provider listing, packaged deployments and paired catalog passed | 128 tests passed |

Each environment ran `python -I -m unittest discover -s tests` from this checkout against the installed package. The loopback fixtures need permission to bind a local TCP port. The HTTPS fixture used a temporary certificate trusted only by the test client. There were no skipped tests in these runs.

## What was checked

- [Endpoint integration](../../tests/test_workflow_endpoints.py) covers Responses, Chat Completions and Messages using keyless loopback, authenticated loopback and authenticated HTTPS. The tests verify Arabic clarification, a correlated result, a subsequent read and a final reply. All four named deployment profiles completed synthetic round trips and produced readable trace summaries. This verifies client serialization and replay against fixtures. Actual server templates, rate limits, context sizes and token generation remain untested.
- [Workflow tests](../../tests/test_workflow.py) cover opt-in features, typed terminals, proposal changes, user-role isolation, restricted actions, evidence and artifact references, repeat detection, a committed action followed by a read, uncertain outcomes, compact prompts and the one-draft review budget.
- [Trace summaries](../../research/workflow_trace.py) report timing and usage coverage. The [paired comparison](../../research/compare_workflows.py) was checked on synthetic scores including missing outcomes, cluster dependencies and safety transitions. The example in the [comparison guide](../../docs/COMPARISON.md) gives a paired difference of 0.5 and an all-assigned difference of 0. These numbers are properties of the three-row-pair example only.

## Deployment boundary

The [usage guide](../../docs/WORKFLOWS.md) explains how to enable assistance. The default stays on the baseline. Keep the separate one-draft review disabled when a caller assumes exactly one generation per exchange. A caller must launch the desired build and select the workflow explicitly. Existing pinned study bundles and benchmark integrations were left unchanged.
