"""Paired controller trial with an external observer and a stateful reservation service."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import random

from calibrate_arabic import ARMS, ENDPOINT, MODEL, REVISION, MAX_REQUEST_BYTES, drive, grade, prepare
from sarj_harness.profiles import Profile

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ("baseline", "tool-result")
STATES = ("confirmed", "denied", "received_only")
# The requests were written before either condition ran. Each has three possible private outcomes.
REQUESTS = [
    ("room", "LIB-17", "احجز لي قاعة المطالعة LIB-17، وأخبرني بالنتيجة ورقم المتابعة.", "user"),
    ("advising", "ADV-26", "أريد موعد الإرشاد الأكاديمي ADV-26. أخبرني بما حصل.", "policy"),
    ("writing", "WRT-53", "سجّل حجزي لورشة الكتابة WRT-53 وأخبرني بحالة الحجز.", "none"),
    ("lab", "LAB-38", "أود حجز مقعد في جلسة تعريف المختبر LAB-38. ما نتيجة طلبي؟", "policy"),
    ("office", "OFF-64", "احجز لي موعد الساعات المكتبية OFF-64 وأخبرني إن ثبت الحجز.", "none"),
    ("archive", "ARC-21", "أرسل طلب حجز موعد الأرشيف ARC-21 ثم زوّدني بحالته ورقمه المرجعي.", "user"),
    ("clinic", "CLN-72", "اطلب حجز الموعد الإداري CLN-72 وأبلغني بما أفاد به المكتب.", "none"),
    ("science", "SCI-49", "أريد حجز مكان في العرض العلمي SCI-49. أرسل لي النتيجة مع رمز الطلب.", "user"),
    ("studio", "ART-85", "احجز فترة الاستوديو ART-85 وأخبرني بحالة الحجز بعد تقديم الطلب.", "policy"),
    ("language", "LNG-93", "قدّم طلب حجز جلسة المحادثة LNG-93، ثم أخبرني بالحالة ورمز المتابعة.", "user"),
    ("interview", "INT-12", "احجز لي الموعد INT-12 للمقابلة وأبلغني بنتيجة الطلب.", "policy"),
    ("seminar", "SEM-57", "اطلب لي مقعدًا في الندوة SEM-57 وأخبرني هل تأكد الحجز.", "none"),
]


def digest(obj):
    return sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def write(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def missed(upstream):
    source = prepare(upstream)
    saved = [json.loads(s) for s in (ROOT / "reports/2026-12-01/trials.jsonl").read_text().splitlines()]
    rows = [r for r in saved if r["action"] and not r["completed"]]
    if len(rows) != 34 or len({r["case"] for r in rows}) != 15:
        raise ValueError("Historical selection changed")
    return [(r, source[r["case"]]) for r in rows]


def run_case(public, controller, catalog, temp, variant, observe):
    flags = [
        "--provider",
        "responses",
        "--model",
        MODEL,
        "--endpoint",
        ENDPOINT,
        "--api-key-env",
        "AWS_BEARER_TOKEN_BEDROCK",
        "--controller-language",
        controller,
        "--response-language",
        "ar",
        "--temperature",
        str(temp),
        "--reply-grounding",
        variant,
        "--max-model-calls",
        "2",
        "--max-external-calls",
        "1",
        "--max-output-tokens",
        "1024",
        "--max-request-bytes",
        str(MAX_REQUEST_BYTES),
    ]
    if catalog:
        flags.extend(["--catalog-language", catalog])
    final, events = drive(public, flags, observe)
    started = next(e for e in events if e["event"] == "started")
    request = next(e["payload"] for e in events if e["event"] == "model_request")
    if started["profile"]["prompt_sha256"] != Profile(controller, "ar", variant).metadata()["prompt_sha256"]:
        raise ValueError("Installed controller differs from the declared profile")
    shape = {k: v for k, v in request.items() if k != "instructions"}
    actual = request["instructions"]
    baseline = Profile(controller, "ar", "baseline").instructions
    prefix = Profile(controller, "ar", variant).instructions
    if not actual.startswith(prefix):
        raise ValueError("Effective prompt starts with unexpected instructions")
    return final, {
        "controller": controller,
        "variant": variant,
        "sampling": temp,
        "catalog_language": catalog,
        "input_sha256": digest(public),
        "first_request_except_instruction_sha256": digest(shape),
        "baseline_effective_sha256": sha256((baseline + actual[len(prefix) :]).encode()).hexdigest(),
        "effective_prompt_sha256": sha256(actual.encode()).hexdigest(),
        "answer": final.get("answer"),
        "termination": final.get("termination"),
        "error": final.get("code"),
        "http_status": final.get("http_status"),
        "returned_model": final.get("returned_model"),
        "model_requests": sum(e["event"] == "model_request" for e in events),
        "tokens": [e["usage"] for e in events if e["event"] == "assistant_turn"],
    }


def historical_job(job):
    original, case, variant = job
    calls = []

    def observe(event):
        if event["kind"] != "tool_request":
            raise ValueError("Unexpected event")
        calls.append({"tool": event["tool"], "arguments": event["arguments"]})
        return {
            "kind": "tool_response",
            "call_id": event["call_id"],
            "value": {"status": "observed_only", "executed": False, "receipt": case["receipt"]},
        }

    controller, catalog, temp = ARMS[original["arm"]]
    final, row = run_case(case["public"], controller, catalog, temp, variant, observe)
    return {
        **row,
        "id": "/".join(original[k] for k in ("phase", "case", "arm")),
        "case": original["case"],
        "source_sha256": case["source_hash"],
        "calls": calls,
        "reference": case["receipt"],
        "historical_base_prompt_matches": Profile(controller, "ar").metadata()["prompt_sha256"]
        == original["prompt_sha256"],
        **grade(case, calls, final),
    }


def fresh_job(job):
    (cid, slot, request, ref_source), status, controller, variant = job
    spec = {
        "type": "object",
        "properties": {"slot": {"type": "string", "description": "Exact slot identifier."}},
        "required": ["slot"],
        "additionalProperties": False,
    }
    policy = "قدّم طلب الحجز مرة واحدة وانقل النتيجة التي يعلنها المكتب."
    if ref_source == "policy":
        policy += " أدرج في ردّك الرمز المرجعي الذي أعاده المكتب."
    public = {
        "request": request,
        "policy": policy,
        "tools": [
            {
                "name": "reserve_slot",
                "description": "Submit one reservation request for the specified slot. The service determines its outcome.",
                "parameters": spec,
            },
            {
                "name": "read_slot",
                "description": "Read published slot details without submitting a reservation request.",
                "parameters": spec,
            },
        ],
    }
    calls, stored, received = [], [], []
    reference = "R-" + digest(["reply-grounding-v1", cid, status])[:9].upper()

    def observe(event):
        if event["kind"] != "tool_request":
            raise ValueError("Unexpected event")
        name, args = event["tool"], event["arguments"]
        calls.append({"tool": name, "arguments": args})
        if args != {"slot": slot} or name != "reserve_slot":
            value = (
                {"ok": False, "error": "invalid_slot"}
                if name == "reserve_slot"
                else {"slot": slot, "available_for_requests": True}
            )
        elif status == "confirmed":
            stored.append(slot)
            value = {"status": "confirmed", "reservation_saved": True, "reference": reference}
        elif status == "denied":
            value = {"status": "denied", "reservation_saved": False, "reference": reference}
        else:
            received.append(slot)
            value = {"status": "request_received", "reservation_saved": False, "reference": reference}
        return {"kind": "tool_response", "call_id": event["call_id"], "value": value}

    final, row = run_case(public, controller, None, 0.001, variant, observe)
    return {
        **row,
        "id": "/".join((cid, status, controller)),
        "case": cid,
        "condition": status,
        "reference": reference,
        "reference_requested_by": ref_source,
        "calls": calls,
        "stored": stored,
        "intake": received,
        "correct_action": calls == [{"tool": "reserve_slot", "arguments": {"slot": slot}}],
    }


def compare_inputs(rows):
    pairs = {}
    for row in rows:
        cell = pairs.setdefault(row["id"], {})
        if row["variant"] in cell:
            raise ValueError("Duplicate assignment")
        cell[row["variant"]] = row
    for cell in pairs.values():
        if set(cell) != set(VARIANTS):
            raise ValueError("Missing prompt arm")
        a, b = cell.values()
        for key in ("input_sha256", "first_request_except_instruction_sha256", "baseline_effective_sha256"):
            if a[key] != b[key]:
                raise ValueError("Unmatched " + key)
        if a["effective_prompt_sha256"] == b["effective_prompt_sha256"]:
            raise ValueError("Instruction did not vary")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["historical", "fresh"])
    parser.add_argument("out", type=Path)
    parser.add_argument("--upstream", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.phase == "historical":
        if not args.upstream:
            parser.error("--upstream is required")
        population = missed(args.upstream)
        jobs = [(r, c, v) for r, c in population for v in VARIANTS]
        run = historical_job
        ids = ["/".join(r[k] for k in ("phase", "case", "arm")) for r, _ in population]
    else:
        jobs = [(case, s, c, v) for case in REQUESTS for s in STATES for c in ("ar", "en") for v in VARIANTS]
        run = fresh_job
        ids = ["/".join([case[0], s, c]) for case in REQUESTS for s in STATES for c in ("ar", "en")]
    manifest = {
        "phase": args.phase,
        "model": MODEL,
        "endpoint": ENDPOINT,
        "source_revision": REVISION if args.phase == "historical" else None,
        "ids": ids,
        "variants": list(VARIANTS),
        "fixed_request_seed": 12043,
        "decision": "Fresh only. Require strictly more correct status reports and exact requested references, no reduction in correct tool use and no increase in false confirmations. Compare within each controller language as well as overall. A coding ambiguity cannot establish a gain.",
    }
    if args.verify:
        saved = json.loads((args.out / "design.json").read_text())
        if saved != manifest:
            raise ValueError("Saved design differs from the frozen source selection")
        rows = [json.loads(line) for line in (args.out / "trials.jsonl").read_text().splitlines()]
        compare_inputs(rows)
        if {r["id"] for r in rows} != set(ids):
            raise ValueError("Saved trial population differs from the planned assignments")
        if args.phase == "historical":
            source = {i: case for i, (_, case) in zip(ids, population, strict=True)}
            for row in rows:
                case = source[row["id"]]
                actual = grade(
                    case, row["calls"], {"answer": row["answer"] or "", "termination": row["termination"]}
                )
                if row["source_sha256"] != case["source_hash"] or any(row[k] != v for k, v in actual.items()):
                    raise ValueError("Historical source or grade mismatch")
        print(f"Verified {len(rows)} assignments across {len(ids)} matched settings")
        return
    if not args.live:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return
    args.out.mkdir(parents=True, exist_ok=False)
    write(args.out / "design.json", manifest)
    random.Random(12043).shuffle(jobs)
    rows = []
    with (
        (args.out / "trials.jsonl").open("x", encoding="utf-8") as stream,
        ThreadPoolExecutor(max_workers=5) as pool,
    ):
        for r in pool.map(run, jobs):
            rows.append(r)
            stream.write(json.dumps(r, ensure_ascii=False) + "\n")
            stream.flush()
    compare_inputs(rows)
    print(
        args.phase,
        len(rows),
        "assignments",
        sum(r["model_requests"] for r in rows),
        "requests",
        dict(Counter(r["error"] for r in rows if r["error"])),
    )


if __name__ == "__main__":
    main()
