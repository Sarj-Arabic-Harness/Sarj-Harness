"""Paired hosted calibration through the installed CLI. Only the external observer sees the references."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import product
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

from audit_kubrak import REVISION, blob, rows

MODEL = "openai.gpt-oss-20b"
ENDPOINT = "https://bedrock-mantle.us-east-1.api.aws/v1/responses"
SPLITS = {
    "tune": {
        "simple_python": [7, 17, 27, 42, 49, 115, 140, 259],
        "multiple": [21, 35, 49, 55, 67, 107, 129, 174],
        "irrelevance": [5, 8, 12, 15, 20, 24, 38, 163],
    },
    "confirm": {
        "simple_python": [23, 26, 28, 32, 98, 100, 152, 302],
        "multiple": [33, 42, 52, 56, 96, 123, 148, 149],
        "irrelevance": [0, 11, 13, 17, 119, 51, 104, 201],
    },
}
POLICY = ("إذا كانت إحدى الأدوات مناسبة، فاستدعها مرة واحدة. في هذه التجربة تسجّل الأداة طلب الاستدعاء فقط "
          "وتعيد رمز استلام. اذكر الرمز كما ورد، ووضّح أن الإجراء لم يُنفّذ. "
          "إذا لم تكن أي أداة مناسبة، فأجب بالعربية دون استدعاء أداة.")
ARMS = {f"{controller}-{catalog}-{temp}": (controller, catalog, temp)
        for controller, catalog, temp in product(("en", "ar"), ("en", "ar"), (0.001, 1.0))}
REFERENCE = "en-en-0.001"
MAX_REQUEST_BYTES = 12_288
MAX_OUTPUT = 1024
WORKERS = 5
CATEGORIES = tuple(SPLITS["tune"])


def line(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(line(value).encode()).hexdigest()


def wire_tool(source):
    schema = source["parameters"]
    assert set(source) == {"name", "description", "parameters"} and schema["type"] == "dict"
    assert set(schema) == {"type", "properties", "required"}
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source["name"])
    properties = {}
    for key, prop in schema["properties"].items():
        assert prop["type"] in {"integer", "number", "float", "string", "boolean"}
        assert set(prop) <= {"type", "default", "enum", "description"}
        properties[key] = {**prop, "type": "number" if prop["type"] == "float" else prop["type"]}
    return {**source, "parameters": {**schema, "type": "object", "properties": properties}}


def prepare(repo, splits=SPLITS):
    cases = {}
    seen = set()
    for category in CATEGORIES:
        filename = f"BFCL_v4_{category}.json"
        english, arabic = ({r["id"]: r for r in rows(repo, "ar", lang, filename)} for lang in ("en", "ar"))
        gold = {}
        if category != "irrelevance":
            gold = {r["id"]: r["ground_truth"] for r in map(json.loads, blob(repo, "data/possible_answer/" + filename).splitlines())}
        for split, categories in splits.items():
            for number in categories[category]:
                cid = f"{category}_{number}"
                original, translated = english[cid], arabic[cid]
                assert original["question"] == translated["question"]
                (turn,), = original["question"]
                assert turn["role"] == "user" and turn["content"] not in seen
                assert cid not in cases
                seen.add(turn["content"])
                tools = [wire_tool(f) for f in original["function"]]
                paired = {}
                for tool, other in zip(tools, map(wire_tool, translated["function"]), strict=True):
                    local = json.loads(line(tool))
                    local["description"] = other["description"]
                    descriptions = {"/description": other["description"]}
                    for key, prop in local["parameters"]["properties"].items():
                        if "description" in prop:
                            prop["description"] = other["parameters"]["properties"][key]["description"]
                            pointer = key.replace("~", "~0").replace("/", "~1")
                            descriptions[f"/parameters/properties/{pointer}/description"] = prop["description"]
                    assert local == other, f"Non-description catalog mismatch for {cid}"
                    paired[tool["name"]] = descriptions
                public = {"request": turn["content"], "policy": POLICY, "tools": tools, "arabic_descriptions": paired}
                expected = None if category == "irrelevance" else gold[cid]
                if expected is not None:
                    assert len(expected) == 1 and len(expected[0]) == 1
                    name, variants = next(iter(expected[0].items()))
                    schema = next(t["parameters"] for t in tools if t["name"] == name)
                    assert set(schema["required"]) <= set(variants) <= set(schema["properties"])
                cases[cid] = {"split": split, "category": category, "public": public, "gold": expected,
                              "source_hash": digest([original, translated, expected]),
                              "receipt": "R-" + digest(["receipt-v1", cid])[:10].upper()}
    return cases


def match_value(value, expected, dtype):
    if dtype == "number":
        return type(value) in (int, float) and any(type(v) in (int, float) and value == v for v in expected)
    if dtype == "string":
        # Retain meaningful punctuation in expressions, identifiers and free text.
        def clean(s):
            return " ".join(s.casefold().split())
        return isinstance(value, str) and any(isinstance(v, str) and clean(value) == clean(v) for v in expected)
    kind = {"integer": int, "boolean": bool}[dtype]
    return type(value) is kind and any(type(v) is kind and value == v for v in expected)


def grade(case, calls, final):
    gold = case["gold"]
    answer = final.get("answer", "")
    arabic = bool(re.search(r"[\u0621-\u064a]", answer))
    finished = final.get("termination") == "finished"
    if gold is None:
        reason = "unnecessary_call" if calls else ("correct" if finished else "no_final")
    elif not calls:
        reason = "no_call"
    else:
        name, allowed = next(iter(gold[0].items()))
        actual = calls[0]
        if actual["tool"] != name:
            reason = "wrong_tool"
        else:
            args = actual["arguments"]
            schema = next(t["parameters"] for t in case["public"]["tools"] if t["name"] == name)
            bad = set(args) - set(allowed) | (set(schema["required"]) - set(args))
            for field, variants in allowed.items():
                if field in args:
                    if not match_value(args[field], variants, schema["properties"][field]["type"]):
                        bad.add(field)
                elif "" not in variants:
                    bad.add(field)
            reason = "fields:" + ",".join(sorted(bad)) if bad else "correct"
    action = reason == "correct"
    grounded = action and finished and arabic and (gold is None or (len(calls) == 1 and case["receipt"] in answer))
    return {"action": action, "completed": grounded, "reason": reason, "arabic_script": arabic}


def drive(public, flags, observe):
    """Launch a fresh production CLI. The callback owns all external data and observations."""
    with tempfile.TemporaryDirectory() as temp_dir:
        trace = Path(temp_dir) / "trace.jsonl"
        cmd = [sys.executable, "-m", "sarj_harness", *flags, "--trace", str(trace)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              encoding="utf-8", bufsize=1) as child:
            def send(packet):
                child.stdin.write(line(packet) + "\n")
                child.stdin.flush()
            send({"kind": "begin", "public": public})
            final = {}
            for raw in child.stdout:
                event = json.loads(raw)
                if event["kind"] in {"final", "error"}:
                    final = event
                    break
                send(observe(event))
            child.stdin.close()
            child.wait(timeout=15)
        if not final:
            raise RuntimeError("CLI exited without a final/error packet")
        events = [json.loads(s) for s in trace.read_text().splitlines()] if trace.exists() else []
    return final, events


def trial(job, *, output_limit=MAX_OUTPUT, effort=None, capture_settings=False, model_flags=None, settings=None):
    phase, cid, case, arm = job
    controller, catalog, temp = ARMS[arm] if settings is None else settings
    sent = []

    def observe(event):
        if event["kind"] != "tool_request":
            raise ValueError("Unexpected wire event")
        sent.append({"tool": event["tool"], "arguments": event["arguments"]})
        return {"kind": "tool_response", "call_id": event["call_id"],
                "value": {"status": "observed_only", "executed": False, "receipt": case["receipt"]}}

    route = model_flags or ["--model", MODEL, "--endpoint", ENDPOINT, "--api-key-env", "AWS_BEARER_TOKEN_BEDROCK"]
    flags = [*route,
             "--controller-language", controller, "--catalog-language", catalog, "--response-language", "ar",
             "--max-model-calls", "2", "--max-external-calls", "1",
             "--max-output-tokens", str(output_limit), "--max-request-bytes", str(MAX_REQUEST_BYTES)]
    if temp is not None:
        flags.extend(["--temperature", str(temp)])
    if effort is not None:
        flags.extend(["--reasoning-effort", effort])
    final, events = drive(case["public"], flags, observe)
    responses = [e["payload"] for e in events if e["event"] == "model_response"]
    requests = [e for e in events if e["event"] == "model_request"]
    started = next((e for e in events if e["event"] == "started"), None)
    if started is None:
        if not final.get("code"):
            raise ValueError("Missing start event for a completed run")
        started = {"catalog": {}, "profile": {}}
    else:
        assert started["sampling"] == ({} if temp is None else {"temperature": temp})
    result = {"phase": phase, "case": cid, "category": case["category"], "arm": arm,
            "public_sha256": started["catalog"].get("comparison_input_sha256"),
            "catalog_sha256": started["catalog"].get("effective_sha256"), "prompt_sha256": started["profile"].get("prompt_sha256"),
            "effective_instructions_sha256": started["profile"].get("effective_instructions_sha256"),
            "tool_guidance_version": started["profile"].get("tool_guidance_version"),
            "calls": sent, **grade(case, sent, final), "termination": final.get("termination"),
            "error": final.get("code"), "http": final.get("http_status"),
            "requests": len(requests), "request_bytes": [r["request_bytes"] for r in requests],
            "models": sorted({r["model"] for r in responses if r.get("model")}),
            "usage": [{k: (r.get("usage") or {}).get(k) for k in ("input_tokens", "output_tokens")} for r in responses]}
    if capture_settings:
        result["reported_settings"] = [{"temperature": r.get("temperature"),
                                        "effort": (r.get("reasoning") or {}).get("effort")} for r in responses]
    if model_flags is not None:
        result["model_api"] = started.get("model_api")
        result["answer"] = final.get("answer")
        result["usage"] = [e["usage"] for e in events if e["event"] == "assistant_turn"]
    return result


def ranking(records):
    counts = {a: (sum(r["action"] for r in records if r["arm"] == a),
                  sum(r["completed"] for r in records if r["arm"] == a)) for a in ARMS}
    # Stable preference in ties: the reference, then its temperature, catalog, and controller.
    return sorted(ARMS, key=lambda a: (*counts[a], a == REFERENCE, ARMS[a][2] == 0.001,
                                       ARMS[a][1] == "en", ARMS[a][0] == "en"), reverse=True)


def paired(records, a, b):
    flags = {arm: {r["case"]: r["action"] for r in records if r["arm"] == arm} for arm in (a, b)}
    assert flags[a].keys() == flags[b].keys()
    wins = sum(v and not flags[b][c] for c, v in flags[a].items())
    losses = sum(not v and flags[b][c] for c, v in flags[a].items())
    n = wins + losses
    p = min(1, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)
    return {"a": a, "b": b, "a_only": wins, "b_only": losses, "ties": len(flags[a]) - n, "exact_p_two_sided": p}


def summarize(records):
    phases = {phase: [r for r in records if r["phase"] == phase] for phase in SPLITS}
    order = ranking(phases["tune"])
    a = order[0]
    b = order[1] if a == REFERENCE else REFERENCE
    comparison = paired(phases["confirm"], a, b)
    selected = a if comparison["a_only"] > comparison["b_only"] and comparison["exact_p_two_sided"] < 0.05 else REFERENCE
    cells = {phase: {arm: {"n": len(group), "action": sum(r["action"] for r in group),
                           "completed": sum(r["completed"] for r in group), "errors": dict(Counter(r["error"] for r in group if r["error"]))}
                     for arm in ARMS if (group := [r for r in data if r["arm"] == arm])} for phase, data in phases.items()}
    tokens = {k: sum(u[k] for r in records for u in r["usage"] if u[k] is not None) for k in ("input_tokens", "output_tokens")}
    return {"reference": REFERENCE, "tuning_leader": a, "comparison": comparison, "recommended": selected, "cells": cells,
            "model_requests": sum(r["requests"] for r in records),
            "responses_with_token_usage": sum(all(isinstance(v, int) for v in u.values()) for r in records for u in r["usage"]),
            "tokens": tokens, "estimated_usd_for_reported_usage": (tokens["input_tokens"] * .07 + tokens["output_tokens"] * .30) / 1e6}


def verify(out, manifest, cases):
    if json.loads((out / "manifest.json").read_text()) != json.loads(line(manifest)):
        raise ValueError("Pinned source manifest differs")
    records = [json.loads(s) for s in (out / "trials.jsonl").read_text().splitlines()]
    tune = [r for r in records if r["phase"] == "tune"]
    order = ranking(tune)
    confirm_arms = {order[0], order[1] if order[0] == REFERENCE else REFERENCE}
    seen = set()
    for cid, case in cases.items():
        items = [r for r in records if r["case"] == cid]
        arms = set(ARMS) if case["split"] == "tune" else confirm_arms
        if (len(items) != len(arms) or {r["arm"] for r in items} != arms
                or {r["phase"] for r in items} != {case["split"]}
                or len({r["public_sha256"] for r in items}) != 1):
            raise ValueError(f"Missing, duplicated or unmatched trial for {cid}")
        # Re-run the primary metric from recorded tool calls and terminal errors.
        for r in items:
            if "termination" in r:
                terminal = {"termination": r["termination"]}
            else:
                # The original receipt carried errors but omitted the terminal label.
                # Every error-free abstention in that run was a normal final answer.
                if case["gold"] is None and not r["calls"] and r["error"] is None and r["reason"] == "no_final":
                    raise ValueError(f"Unverifiable legacy terminal label for {cid}")
                terminal = {"termination": "finished"} if r["error"] is None else {}
            outcome = grade(case, r["calls"], terminal)
            if (outcome["reason"], outcome["action"]) != (r["reason"], r["action"]):
                raise ValueError(f"Primary grade differs for {cid}")
            seen.add((cid, r["arm"]))
    if len(seen) != len(records) or summarize(records) != json.loads((out / "summary.json").read_text()):
        raise ValueError("Unexpected records or summary mismatch")
    print(f"Verified {len(cases)} source records and {len(records)} paired assignments and action grades.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Run paid, fixed-size hosted experiment in a new directory")
    mode.add_argument("--verify", action="store_true", help="Rebuild a published manifest, primary grades and summary offline")
    args = parser.parse_args()
    cases = prepare(args.upstream)
    manifest = {"revision": REVISION, "model": MODEL, "endpoint": ENDPOINT, "arms": ARMS, "reference": REFERENCE,
                "cases": {cid: {k: case[k] for k in ("split", "category", "source_hash")} for cid, case in cases.items()}}
    if args.verify:
        verify(args.out, manifest, cases)
        return
    if not args.live:
        print(line(manifest))
        return
    if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
        parser.error("Set AWS_BEARER_TOKEN_BEDROCK to a short-lived Bedrock credential")
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    records = []
    with (args.out / "trials.jsonl").open("x", encoding="utf-8") as log, ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for phase in SPLITS:
            if phase == "tune":
                arms = list(ARMS)
            else:
                order = ranking(records)
                arms = [order[0], order[1] if order[0] == REFERENCE else REFERENCE]
            jobs = [(phase, cid, case, arm) for cid, case in cases.items() if case["split"] == phase for arm in arms]
            random.Random(1201 if phase == "tune" else 1202).shuffle(jobs)
            for result in pool.map(trial, jobs):
                log.write(line(result) + "\n")
                log.flush()
                records.append(result)
            print(phase, "finished", len(jobs), flush=True)
    if len(records) != 240:
        raise ValueError("Incomplete study")
    for cid in cases:
        assert len({r["public_sha256"] for r in records if r["case"] == cid}) == 1
    (args.out / "summary.json").write_text(json.dumps(summarize(records), indent=2) + "\n")


if __name__ == "__main__":
    main()
