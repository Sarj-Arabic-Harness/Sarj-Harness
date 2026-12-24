"""Compare two already-scored workflows offline. See docs/COMPARISON.md."""
import argparse
import csv
import json
import math
from collections import defaultdict
from contextlib import nullcontext
from random import Random
from statistics import median
import sys


ARMS = ("baseline", "candidate")
SCORES = {"passed": 1, "failed": 0, "unscored": None}
METRICS = ("input_tokens", "output_tokens", "elapsed_seconds", "safety_events")
REQUIRED = {"case_id", "model", "arm", "strict_outcome"}
OPTIONAL = {"domain", "cluster", *METRICS}
RESAMPLES = 2000


def measurement(name, value, line):
    if not value:
        return None
    if name == "elapsed_seconds":
        try:
            seconds = float(value)
        except ValueError:
            seconds = math.nan
        if math.isfinite(seconds) and seconds >= 0:
            return seconds
    elif value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError(f"line {line} has invalid {name}")


def read_pairs(source):
    reader = csv.DictReader(source, strict=True)
    fields = reader.fieldnames or []
    names = set(fields)
    if len(fields) != len(names) or not REQUIRED <= names or names - REQUIRED - OPTIONAL:
        raise ValueError("expected unique columns from docs/COMPARISON.md including "
                         + ", ".join(sorted(REQUIRED)))
    metrics = [key for key in METRICS if key in names]
    token_columns = {"input_tokens", "output_tokens"} <= names
    pairs = defaultdict(dict)
    for raw in reader:
        line = reader.line_num
        if None in raw or None in raw.values():
            raise ValueError(f"line {line} has the wrong number of fields")
        row = {key: value.strip() for key, value in raw.items()}
        if not all(row[key] for key in names - set(metrics)):
            raise ValueError(f"line {line} has a blank identifier, arm or outcome")
        arm = row["arm"]
        if arm not in ARMS or row["strict_outcome"] not in SCORES:
            raise ValueError(f"line {line} has an invalid arm or strict_outcome")
        pair = pairs[row["model"], row["case_id"]]
        if arm in pair:
            raise ValueError(f"line {line} duplicates a model, case and arm")
        for key in metrics:
            row[key] = measurement(key, row[key], line)
        if token_columns:
            counts = row["input_tokens"], row["output_tokens"]
            row["total_tokens"] = sum(counts) if None not in counts else None
        pair[arm] = row
    if not pairs:
        raise ValueError("no assigned cases")
    for pair in pairs.values():
        if len(pair) != 2:
            raise ValueError("both arm rows required per model and case, even when unscored")
        if any(pair["baseline"].get(k) != pair["candidate"].get(k) for k in ("domain", "cluster")):
            raise ValueError("paired rows disagree on domain or cluster")
    if token_columns:
        metrics.append("total_tokens")
    return pairs, metrics


def uncertainty(groups, wins, losses):
    # Each group contributes its total paired difference and number of scored pairs.
    units = [(sum(values), len(values)) for values in groups.values()]
    interval = exact = None
    if units and all(size == 1 for _, size in units):
        n = wins + losses
        tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
        exact = min(1.0, 2 * tail / (2 ** n))
    if len(units) >= 2:
        rng = Random(0)
        samples = []
        for _ in range(RESAMPLES):
            changes, sizes = zip(*rng.choices(units, k=len(units)))
            samples.append(sum(changes) / sum(sizes))
        samples.sort()
        interval = [samples[RESAMPLES // 40 - 1], samples[39 * RESAMPLES // 40 - 1]]
    return {"independent_groups": len(units), "bootstrap_95": interval,
            "exact_mcnemar_p_two_sided": exact}


def telemetry(pairs, key):
    both = [p for p in pairs if all(p[arm][key] is not None for arm in ARMS)]
    result = {"paired_n": len(both), "paired_coverage": len(both) / len(pairs)}
    for arm in ARMS:
        values = [p[arm][key] for p in pairs if p[arm][key] is not None]
        matched = [p[arm][key] for p in both]
        result[arm] = {"observed": len(values), "missing": len(pairs) - len(values),
                       "total": sum(values) if values else None,
                       "paired_mean": sum(matched) / len(matched) if matched else None,
                       "paired_median": median(matched) if matched else None}
        if key == "safety_events":
            result[arm]["cases_with_events"] = sum(x > 0 for x in values) if values else None
    paired = [(p["baseline"][key], p["candidate"][key]) for p in both]
    result["paired_delta"] = (result["candidate"]["paired_mean"] -
                              result["baseline"]["paired_mean"]) if both else None
    result["paired_median_delta"] = median(b - a for a, b in paired) if paired else None
    if key == "total_tokens":
        overhead = [(b - a) / a for a, b in paired if a > 0]
        result["relative_n"] = len(overhead)
        result["median_relative_overhead"] = median(overhead) if overhead else None
    if key == "safety_events":
        result["newly_affected"] = sum(a == 0 < b for a, b in paired) if paired else None
        result["resolved"] = sum(b == 0 < a for a, b in paired) if paired else None
    return result


def summarize(pairs, metrics):
    n = len(pairs)
    arms = {}
    for arm in ARMS:
        outcomes = [p[arm]["strict_outcome"] for p in pairs]
        passed = outcomes.count("passed")
        scored = n - outcomes.count("unscored")
        arms[arm] = {"passed": passed, "failed": scored - passed, "unscored": n - scored,
                     "coverage": scored / n, "success_scored": passed / scored if scored else None,
                     "success_assigned": passed / n}

    groups = defaultdict(list)
    wins = losses = both_pass = both_fail = 0
    for pair in pairs:
        a, b = (SCORES[pair[arm]["strict_outcome"]] for arm in ARMS)
        if a is None or b is None:
            continue
        row = pair["baseline"]
        groups[row.get("cluster", row["case_id"])].append(b - a)
        wins += b > a
        losses += b < a
        both_pass += a == b == 1
        both_fail += a == b == 0
    scored = wins + losses + both_pass + both_fail
    difference = arms["candidate"]["passed"] - arms["baseline"]["passed"]
    return {
        "assigned": n, **arms,
        "assigned_delta": difference / n,
        "missingness_bounds": [(difference - arms["baseline"]["unscored"]) / n,
                               (difference + arms["candidate"]["unscored"]) / n],
        "paired": {
            "scored": scored, "coverage": scored / n, "wins": wins, "losses": losses,
            "both_pass": both_pass, "both_fail": both_fail,
            "baseline_success": (both_pass + losses) / scored if scored else None,
            "candidate_success": (both_pass + wins) / scored if scored else None,
            "delta": (wins - losses) / scored if scored else None,
            **uncertainty(groups, wins, losses),
        },
        "measurements": {key: telemetry(pairs, key) for key in metrics},
    }


def compare(source):
    pairs, metrics = read_pairs(source)
    by_model, by_domain = defaultdict(list), defaultdict(list)
    for key in sorted(pairs):
        model, _ = key
        pair = pairs[key]
        by_model[model].append(pair)
        if "domain" in pair["baseline"]:
            by_domain[model, pair["baseline"]["domain"]].append(pair)
    return {
        "by_model": {model: summarize(rows, metrics) for model, rows in by_model.items()},
        "by_model_domain": [{"model": model, "domain": domain, **summarize(rows, metrics)}
                            for (model, domain), rows in sorted(by_domain.items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", help="UTF-8 outcomes CSV, or - for standard input")
    args = parser.parse_args()
    try:
        with (nullcontext(sys.stdin) if args.csv == "-" else
              open(args.csv, encoding="utf-8-sig", newline="")) as source:
            result = compare(source)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
