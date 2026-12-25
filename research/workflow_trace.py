"""Summarize one local harness trace. These diagnostics cannot infer a benchmark grade."""
import argparse
from collections import Counter
from contextlib import nullcontext
import json
import math
import sys


# Keep the vocabulary local. A trace may contain private text even in unexpected fields.
REVIEWS = frozenset({"review_conflict", "review_format"})
CUES = REVIEWS | {"plan", "clarify", "correction", "proposal", "budget", "conflict", "correct",
                  "repeat", "transient", "permission", "unresolved", "guide", "cite", "artifact",
                  "question", "final_tool", "structured", "verify", "committed",
                  "commit_lookup", "commit_lookup_done"}
TOKEN_FIELDS = ("input_tokens", "output_tokens", "total_tokens")


def mixed_turn(items):
    if not isinstance(items, list):
        return False
    calls, text = 0, False
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "call":
            calls += 1
        if item.get("kind") == "text" and isinstance(item.get("text"), str) and item["text"].strip():
            text = True
    return calls == 1 and text


def summarize(source):
    status = "unresolved"
    requests = turns = mixed = external = timed = 0
    seconds = 0.0
    peak = None
    totals, missing, cues, withheld = Counter(), Counter(), Counter(), Counter()
    started = False
    for line in source:
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("event"), str):
            raise ValueError("expected trace event")
        event = row["event"]
        if event == "started":
            if started or status != "unresolved":
                raise ValueError("expected a single trace")
            started = True
        elif event == "model_request":
            requests += 1
            size = row.get("request_bytes")
            if type(size) is int and size >= 0:
                peak = size if peak is None else max(peak, size)
        elif event == "provider_timing":
            elapsed = row.get("elapsed_seconds")
            if type(elapsed) in (int, float) and elapsed >= 0 and math.isfinite(elapsed):
                seconds += elapsed
                timed += 1
        elif event == "assistant_turn":
            turns += 1
            mixed += mixed_turn(row.get("items"))
            usage = row.get("usage")
            for key in TOKEN_FIELDS:
                value = usage.get(key) if isinstance(usage, dict) else None
                if type(value) is int and value >= 0:
                    totals[key] += value
                else:
                    missing[key] += 1
        elif event == "external_request":
            external += 1
        elif event == "workflow_turn":
            names = row.get("cues")
            if isinstance(names, list):
                cues.update({name for name in names if isinstance(name, str) and name in CUES})
        elif event == "draft_withheld":
            reason = row.get("reason")
            if isinstance(reason, str) and reason in REVIEWS:
                withheld[reason] += 1
        elif event in ("finished", "stopped"):
            if status != "unresolved":
                raise ValueError("multiple terminal events")
            status = event

    return {
        "notice": "Trace diagnostics cannot infer a benchmark grade.",
        "status": status,
        "model_requests": requests,
        "peak_request_bytes": peak,
        "provider_timing": {"measured_calls": timed, "total_seconds": seconds if timed else None,
                            "mean_seconds": seconds / timed if timed else None},
        "assistant_turns": turns,
        "tokens": {key: {"known_total": totals.get(key), "missing_turns": missing[key]} for key in TOKEN_FIELDS},
        "mixed_tool_text_turns": mixed,
        "external_requests": external,
        "workflow_cues": dict(cues),
        "draft_withheld": dict(withheld),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", help="One UTF-8 --trace JSONL file, or - for standard input")
    args = parser.parse_args()
    try:
        with (nullcontext(sys.stdin.buffer) if args.trace == "-" else open(args.trace, "rb")) as source:
            report = summarize(source)
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, OverflowError, RecursionError):
        parser.error("Could not read one JSONL trace. Check the input and event format.")


if __name__ == "__main__":
    main()
