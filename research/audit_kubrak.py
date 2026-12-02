"""Compare released inputs for the paper's English and Arabic tool conditions.

Usage: python research/audit_kubrak.py /path/to/kubrak94/gorilla
Reads Git blobs from the pinned revision. No upstream Python is executed.
"""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import re
import subprocess


REVISION = "3e9a71fef7969ce21c2f58c1418bcecfdd396b33"
ROOT = "berkeley-function-call-leaderboard/bfcl_eval"
# Categories from the authors' gosi_benchmark.py. Memory and web search were outside this experiment.
CATEGORIES = """simple_python simple_java simple_javascript parallel multiple parallel_multiple irrelevance
live_simple live_multiple live_parallel live_parallel_multiple live_irrelevance live_relevance
multi_turn_base multi_turn_miss_func multi_turn_miss_param multi_turn_long_context""".split()


def blob(repo, path):
    return subprocess.check_output(["git", "-C", repo, "cat-file", "blob", f"{REVISION}:{ROOT}/{path}"])


def rows(repo, query, descriptions, filename):
    path = f"data/user_prompt_{query}/func_desc_{descriptions}/func_param_desc_{descriptions}/{filename}"
    return [json.loads(line) for line in blob(repo, path).splitlines() if line.strip()]


def differences(a, b, path=()):
    if type(a) is not type(b):
        yield path
    elif isinstance(a, dict) and a.keys() == b.keys():
        for key in a:
            yield from differences(a[key], b[key], (*path, key))
    elif isinstance(a, list) and len(a) == len(b):
        for i, (left, right) in enumerate(zip(a, b)):
            yield from differences(left, right, (*path, i))
    elif a != b:
        yield path


def schema_annotation(path):
    # Only the schema locations used by these BFCL files. Literal enum/default objects are data.
    while path:
        if path == ("description",):
            return True
        if path[0] == "properties" and len(path) >= 2:
            path = path[2:]
        elif path[0] == "items":
            path = path[1:]
        else:
            return False
    return False


def compare_tool(a, b, counts):
    counts["matched_tool_positions"] += 1
    counts["same_executable_name"] += int(a["name"] == b["name"])
    changed = set()
    for path in differences(a, b):
        if path == ("description",):
            changed.add("tool_description")
        elif path and path[0] in {"parameters", "response"} and schema_annotation(path[1:]):
            changed.add(path[0] + "_description")
        else:
            changed.add("other_fields")
    for field in changed:
        counts["changed_" + field] += 1


def compare_condition(repo, query, class_files):
    counts = Counter({key: 0 for key in ("changed_other_fields", "changed_response_description",
                                          "cases_with_other_input_changes")})
    classes = set()
    for category in CATEGORIES:
        name = f"BFCL_v4_{category}.json"
        en, ar = (rows(repo, query, language, name) for language in ("en", "ar"))
        for a, b in zip(en, ar, strict=True):
            if a["id"] != b["id"]:
                raise ValueError(f"Unmatched case in {name}")
            if "function" in a:
                counts["single_turn_cases"] += 1
                for x, y in zip(a.pop("function"), b.pop("function"), strict=True):
                    compare_tool(x, y, counts)
                    counts["single_turn_tool_offers"] += 1
            else:
                counts["multi_turn_cases"] += 1
                classes.update(a["involved_classes"])
                classes.update(b["involved_classes"])
            counts["cases_with_other_input_changes"] += int(next(differences(a, b), None) is not None)
    for cls in sorted(classes):
        name = "multi_turn_func_doc/" + class_files[cls]
        en, ar = (rows(repo, query, language, name) for language in ("en", "ar"))
        for a, b in zip(en, ar, strict=True):
            compare_tool(a, b, counts)
            counts["shared_multi_turn_tool_definitions"] += 1
    counts["referenced_multi_turn_catalogs"] = len(classes)
    return dict(counts)


def reference_steps(repo):
    result = {}
    for category in (c for c in CATEGORIES if c.startswith("multi_turn_")):
        name = f"BFCL_v4_{category}.json"
        expected = {case["id"]: len(case["question"]) for case in rows(repo, "ar", "en", name)}
        histogram = Counter()
        unmatched_turns = []
        matched_cases = 0
        for line in blob(repo, f"data/possible_answer/{name}").splitlines():
            case = json.loads(line)
            turns = case["ground_truth"]
            user_turns = expected.pop(case["id"])
            if len(turns) != user_turns:
                unmatched_turns.append({"id": case["id"], "query_turns": user_turns, "reference_turns": len(turns)})
                continue
            matched_cases += 1
            for calls in turns:
                if not isinstance(calls, list) or not all(isinstance(call, str) for call in calls):
                    raise ValueError(f"Invalid reference action list in {name}")
                histogram[len(calls)] += 1
        if expected:
            raise ValueError(f"Missing reference cases in {name}")
        result[category] = {"matched_cases": matched_cases, "excluded_turn_count_mismatches": unmatched_turns,
                            "matched_user_turns": sum(histogram.values()),
                            "listed_calls_per_turn": dict(sorted(histogram.items()))}
    return result


def verify_scalar_catalogs(repo):
    """Challenge the installed selector with both independent source catalogs as oracles."""
    from sarj_harness.catalogs import prepare_request
    from sarj_harness.contracts import PublicRequest

    filename = "BFCL_v4_simple_python.json"
    en, ar = (rows(repo, "ar", language, filename) for language in ("en", "ar"))
    counts = Counter()
    for left, right in zip(en, ar, strict=True):
        if left["id"] != right["id"] or left["question"] != right["question"]:
            raise ValueError("Unmatched source prompt")
        tool, = left["function"]
        translated, = right["function"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tool["name"]):
            counts["excluded_id_outside_harness_contract"] += 1
            continue
        schema = tool["parameters"]
        if (schema["type"] != "dict" or set(schema) != {"type", "properties", "required"}
                or any(p.get("type") not in {"integer", "number", "string", "boolean"}
                       or set(p) - {"type", "description", "enum", "default"}
                       for p in schema["properties"].values())):
            counts["excluded_outside_flat_scalar_schema_subset"] += 1
            continue
        # BFCL's root 'dict' is the only source-schema adaptation in this control.
        canonical = {**tool, "parameters": {**schema, "type": "object"}}
        arabic = {**translated, "parameters": {**translated["parameters"], "type": "object"}}
        annotations = {"/description": arabic["description"]}
        for key, prop in arabic["parameters"]["properties"].items():
            if "description" in prop:
                escaped = key.replace("~", "~0").replace("/", "~1")
                annotations[f"/parameters/properties/{escaped}/description"] = prop["description"]
        common = {"request": left["question"][0][0]["content"], "policy": ""}
        packet = {**common, "tools": [canonical], "arabic_descriptions": {tool["name"]: annotations}}
        receipts = []
        for language, expected in (("en", canonical), ("ar", arabic)):
            selected, receipt = prepare_request(packet, language)
            original = PublicRequest.parse({**common, "tools": [expected]})
            if selected != original:
                raise ValueError(f"Selected catalog differs from the source at {left['id']}")
            receipts.append(receipt)
        if receipts[0]["comparison_input_sha256"] != receipts[1]["comparison_input_sha256"]:
            raise ValueError(f"Mismatched public input at {left['id']}")
        counts["matched_both_source_catalogs"] += 1
    return {"source_cases": len(en), **counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--verify-harness", action="store_true", help="Also exercise the installed Sarj catalog selector")
    args = parser.parse_args()
    tree = ast.parse(blob(args.repo, "constants/executable_backend_config.py"))
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                      and isinstance(node.targets[0], ast.Name)
                      and node.targets[0].id == "MULTI_TURN_FUNC_DOC_FILE_MAPPING")
    class_files = ast.literal_eval(assignment.value)
    result = {"upstream": "https://github.com/kubrak94/gorilla", "revision": REVISION,
              "category_count": len(CATEGORIES), "reference_action_counts": reference_steps(args.repo),
              "by_fixed_user_query_language": {q: compare_condition(args.repo, q, class_files) for q in ("ar", "en")}}
    if args.verify_harness:
        result["installed_harness_scalar_control"] = verify_scalar_catalogs(args.repo)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
