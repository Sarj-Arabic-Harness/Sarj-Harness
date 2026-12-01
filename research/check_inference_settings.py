"""Measure output capacity and gpt-oss reasoning effort after fixing the language reference."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
import os
from pathlib import Path
import random

from calibrate_arabic import MODEL, REFERENCE, REVISION, WORKERS, line, paired, prepare, trial

# Four unused source IDs per category; selection fixed before these calls.
FRESH = {"capacity": {"simple_python": [5, 46, 131, 272], "multiple": [60, 66, 84, 144],
                       "irrelevance": [6, 102, 116, 135]}}
# All four original output-cap incidents; case and original language/temperature preserved.
STRESS = {"multiple_21": "ar-en-1.0", "simple_python_115": "ar-en-0.001",
          "multiple_49": "ar-ar-1.0", "multiple_55": "ar-en-0.001"}
CONDITIONS = list(product((None, "low", "medium", "high"), (1024, 2048)))


def condition(effort, cap):
    return f"{effort or 'provider-default'}/{cap}"


def jobs(repo):
    earlier = prepare(repo)
    fresh = prepare(repo, FRESH)
    assert not set(fresh) & set(earlier)
    assert not {c["public"]["request"] for c in fresh.values()} & {c["public"]["request"] for c in earlier.values()}
    result = [((c["split"], cid, c, REFERENCE), effort, cap)
              for cid, c in fresh.items() for effort, cap in CONDITIONS]
    result.extend((("stress", cid, earlier[cid], arm), None, cap)
                  for cid, arm in STRESS.items() for cap in (1024, 2048))
    random.Random(1203).shuffle(result)
    return result


def run(job):
    spec, effort, cap = job
    r = trial(spec, output_limit=cap, effort=effort, capture_settings=True)
    return {**r, "condition": condition(effort, cap)}


def source_manifest(plan):
    return {"revision": REVISION, "model": MODEL,
            "conditions": [condition(e, cap) for e, cap in CONDITIONS],
            "cases": {cid: {"phase": phase, "language_arm": arm, "source_hash": case["source_hash"]}
                      for (phase, cid, case, arm), _, _ in plan}}


def summarize(rows):
    baseline = condition(None, 1024)
    measures = ["action", "completed"]
    cells, improved = {}, []
    fresh = [r for r in rows if r["phase"] == "capacity"]
    for effort, cap in CONDITIONS:
        name = condition(effort, cap)
        s = [r for r in fresh if r["condition"] == name]
        if len(s) != 12 or len({r["case"] for r in s}) != 12:
            raise ValueError("Incomplete capacity cell")
        cells[name] = {k: sum(r[k] for r in s) for k in measures}
        cells[name]["output_tokens"] = sum(u["output_tokens"] for r in s for u in r["usage"])
        cells[name]["errors"] = dict(Counter(r["error"] for r in s if r["error"]))
        if name != baseline:
            compare = paired([{**r, "arm": r["condition"]} for r in fresh], name, baseline)
            cells[name]["comparison"] = compare
            # Seven comparisons with familywise alpha .05; preserve completion as a guardrail.
            if (compare["a_only"] > compare["b_only"] and compare["exact_p_two_sided"] <= .05 / 7
                    and cells[name]["completed"] >= cells[baseline]["completed"]):
                improved.append(name)
    best = max(improved, key=lambda c: (cells[c]["action"], cells[c]["completed"], -cells[c]["output_tokens"])) if improved else baseline
    return {"cells": cells, "recommended": best,
            "stress": {r["case"] + "/" + r["condition"]: {"action": r["action"], "completed": r["completed"], "error": r["error"]}
                       for r in rows if r["phase"] == "stress"},
            "requests": sum(r["requests"] for r in rows),
            "tokens": {k: sum(u[k] for r in rows for u in r["usage"]) for k in ("input_tokens", "output_tokens")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--live", action="store_true", help="Run 104 paid hosted trials")
    args = parser.parse_args()
    plan = jobs(args.repo)
    log = args.out / "inference-trials.jsonl"
    result = args.out / "inference-summary.json"
    manifest_path = args.out / "inference-manifest.json"
    if not args.live:
        records = [json.loads(s) for s in log.read_text().splitlines()]
        expected = sorted((p, cid, arm, condition(e, cap)) for (p, cid, _, arm), e, cap in plan)
        actual = sorted((r["phase"], r["case"], r["arm"], r["condition"]) for r in records)
        if (expected != actual or summarize(records) != json.loads(result.read_text())
                or source_manifest(plan) != json.loads(manifest_path.read_text())):
            raise ValueError("Source manifest, trial assignments or summary differ")
        print("Verified 96 fresh-case assignments and eight output-limit reruns.")
        return
    if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
        parser.error("Set a short-lived AWS_BEARER_TOKEN_BEDROCK")
    with manifest_path.open("x") as dest:
        json.dump(source_manifest(plan), dest, indent=2)
        dest.write("\n")
    records = []
    with log.open("x", encoding="utf-8") as dest, ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for r in pool.map(run, plan):
            records.append(r)
            dest.write(line(r) + "\n")
            dest.flush()
    with result.open("x") as dest:
        json.dump(summarize(records), dest, indent=2)
        dest.write("\n")


if __name__ == "__main__":
    main()
