# Standalone harness verification

On 30 November 2026 the 0.2.0 wheel passed **43 software tests** on macOS under CPython 3.11.15 and 3.12.13. Both fresh installations used isolated Python imports and zero runtime dependencies. The offline CLI catalog check and the pinned source-audit reproduction also passed in both installations. The [pull request workflow](../../.github/workflows/verify.yml) tests the installed wheel on Linux. The first PR revision passed 34 tests before these changes.

| Decision under test | Result |
| --- | --- |
| Executable tool name stays fixed while natural-language descriptions change | The published example completed all four English/MSA controller × English/MSA catalog combinations via a real CLI subprocess, loopback HTTP and a correlated external tool reply. The same public-input hash appeared in all four trials. Tests also check nested descriptions, escaped property names, exact identifiers, enums, values and tool order. |
| Incomplete or overbroad translations | Missing paths, edits to a reference, enum, default or constant, and removal of required prose stopped execution before any provider or tool call. The unused translation stayed outside the outgoing request and trace. |
| Serial budget and cutoff diagnosis | Eight distinct external calls plus a ninth final-answer call completed. An explicit lower limit still stopped the run. A simulated provider output-token cutoff produced its specific code and zero tool dispatches. Request byte counts matched the UTF-8 model payload. |
| Executable IDs and JSON keys have different constraints | The validator accepted supported IDs of length 1 and 64, rejected Arabic-script, dotted, empty and 65-character function names, and accepted an existing Arabic schema property. |
| The public wire uses UTF-8 | The audit reproduced UTF-16 and UTF-32 acceptance in the previous decoder. The revised decoder accepts UTF-8 and rejects UTF-16/32 JSON bytes. The CLI emits literal Arabic UTF-8 even when the process requests ASCII I/O. |
| Execution and evaluation stay separate | The existing tests covered a real CLI subprocess with loopback HTTP, reply correlation, external clarification, failed calls, budgets, missing usage and absence of benchmark imports. |

Reruns and experimental settings do not add benchmark cases. Hosted and local inference calls totaled **zero** in this verification. Bilingual review and a target-model comparison using independently graded outcomes remain pending. [Decision record and comparison criteria](../../docs/DECISIONS.md#how-to-decide-empirically-for-sarj)

## Source audit

The authors' driver enumerates 13 single-turn and four multi-turn categories. At a fixed user-query language, we compared the released English and Arabic documentation inputs by case ID and tool position, plus every shared tool definition referenced by the multi-turn cases. Both query-language arms had **8,855 matching executable names out of 8,855**. In the Arabic-query arm, 127 definitions also differed in response-description prose. We audited the inputs and reference paths. The model comparison results quoted in the decision record are the paper's published figures. [Authors' driver](https://github.com/kubrak94/gorilla/blob/3e9a71fef7969ce21c2f58c1418bcecfdd396b33/berkeley-function-call-leaderboard/gosi_benchmark.py) · [Machine-readable counts](kubrak-catalog-audit.json)

The capacity check compares user turns with the released reference action lists. It excludes `multi_turn_base_154`, which has five query turns and six reference turns. The remaining 199 base cases supply 740 aligned turns with a maximum of seven listed calls. Two of the 745 aligned long-context turns list 34. Task variants can share underlying problems, so each category is reported separately. These are reference path lengths, independent of whether an agent follows that path.

For an additional software control, we exercised the installed Sarj selector on the 400 Arabic-query `simple_python` records. In source order of filtering, 167 tool names fell outside the harness ID contract, and 84 remaining definitions fell outside the deliberately restricted flat scalar-schema subset. **All 149 eligible records** reproduced both source catalogs. The control maps the BFCL root type `dict` to JSON Schema `object` for both versions and uses the harness's usual explicit `strict: false`. It compares the complete selected declarations against independent English and Arabic source records. No records were added to a benchmark or sent to a model. [Audit implementation](../../research/audit_kubrak.py)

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

To reproduce the source audit using the installed package, run the following from this checkout after the preceding block. Git reads the named revision and the script reads its blobs without executing the authors' code.

```sh
upstream="$verify_dir/kubrak-gorilla"
git clone --quiet --filter=blob:none --no-checkout https://github.com/kubrak94/gorilla.git "$upstream"
git -C "$upstream" sparse-checkout set berkeley-function-call-leaderboard
git -C "$upstream" checkout --quiet --detach 3e9a71fef7969ce21c2f58c1418bcecfdd396b33
"$py" -I research/audit_kubrak.py "$upstream" --verify-harness > "$verify_dir/catalog-audit.json"
diff -u reports/2026-11-30/kubrak-catalog-audit.json "$verify_dir/catalog-audit.json"
"$verify_dir/env-3.12/bin/sarj-harness" --check-catalogs < examples/paired-catalog.jsonl
```
