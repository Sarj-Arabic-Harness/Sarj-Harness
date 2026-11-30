# Standalone harness verification

On 30 November 2026 the built wheel passed all 34 software tests on macOS with CPython 3.11.15 and 3.12.13. Each run used a fresh virtual environment, no runtime dependencies and isolated Python imports. The console entry point also returned help successfully. The [pull request workflow](../../.github/workflows/verify.yml) repeats the wheel installation and suite on Linux.

| Decision under test | Result |
| --- | --- |
| Executable tool name stays fixed while natural-language descriptions change | All four English/MSA controller × English/MSA catalog combinations preserved the offered tool name, full schema, parameter description, Arabic text, digit string and currency enum. Every combination completed the model-call, external-result and final-response path with a scripted provider. |
| Executable IDs and JSON keys have different constraints | The validator accepted supported IDs of length 1 and 64, rejected Arabic-script, dotted, empty and 65-character function names, and accepted an existing Arabic schema property. |
| The public wire uses UTF-8 | The audit reproduced UTF-16 and UTF-32 acceptance in the previous decoder. The revised decoder accepts UTF-8 and rejects UTF-16/32 JSON bytes. The CLI emits literal Arabic UTF-8 even when the process requests ASCII I/O. |
| Execution and evaluation stay separate | The existing tests covered a real CLI subprocess with loopback HTTP, reply correlation, external clarification, failed calls, budgets, missing usage and absence of benchmark imports. |

The test count is 34 distinct methods. Reruns and four experimental settings do not add benchmark cases. Hosted or local model inference calls totaled **zero**. The bilingual profiles still require human review. Model-dependent effects on completion, tool choice and argument quality remain unmeasured. [Decision record and proposed comparison](../../docs/DECISIONS.md#how-to-decide-empirically-for-sarj)

## Reproduce from the checkout

Run from the repository root with `uv` and a POSIX shell. Build once and install the same wheel on both Python versions.

```sh
set -eu
verify_dir=$(mktemp -d)
uv build --wheel --out-dir "$verify_dir/wheel"
for version in 3.11 3.12
do
  uv venv --python "$version" "$verify_dir/env-$version"
  py="$verify_dir/env-$version/bin/python"
  uv pip install --python "$py" --no-deps "$verify_dir"/wheel/*.whl
  "$verify_dir/env-$version/bin/sarj-harness" --help
  env -u OPENAI_API_KEY -u PYTHONPATH "$py" -I -m unittest discover -s tests -v
done
```
