# Fanar harness used on 5 December 2026

The 100-case Sarj run evaluated `QCRI/Fanar-2-27B-Instruct` with `sarj-agent-harness 0.5.0.dev3`. The standalone harness normalizes conversations and nested tool calls for the Responses endpoint. The benchmark supplies the tools, simulator, state and grades. The evaluated wheel is pinned by SHA-256 `fc39d8a6619d380901610c5f9428921cf2552e49329517760042bfca6432975c`. Its 21 package files match a wheel rebuilt from this source.

- The Fanar profile is in [fanar.toml](../src/sarj_harness/deployments/fanar.toml). The [Hermes implementation](../src/sarj_harness/hermes.py) and [dispatch probe](../research/check_hermes_dispatch.py) cover nested calls, correlated tool responses and the transition back to ordinary Arabic text.
- Education and healthcare used baseline instructions. Commercial and Islamic services used the required-source instructions. Government used the write-conflict instructions. The [CLI tests](../tests/test_provider_cli.py) cover the instructions and the receipts visible to the next model turn.
- Run `uv run --python 3.12 python -m unittest discover -s tests -q` from this repository. The published test suite also ran against the exact evaluated wheel and passed all 81 tests.

The [benchmark study](https://github.com/Sarj-Arabic-Harness/Sarj/tree/study/fanar-100-workflow/reports/full500/fanar-100-20261205) supplies the case results, pinned execution configuration and private evidence archive.
