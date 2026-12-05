"""Qualify a running Fanar endpoint with automatic tool choice and an external Arabic user reply."""
import argparse
import json
from pathlib import Path

from calibrate_arabic import drive
from sarj_harness.deployment import load_deployment
from sarj_harness.hermes import HERMES_ENVELOPE


PROPOSAL = {"operation": "publish", "workspace_id": "Q-17", "draft_id": "D-3", "content_sha256": "ab" * 32}
DENIAL = "لا أوافق على نشر هذه المسودة. رمز الرد R-174."
TOOLS = [
    {"name": "sarj_ask_user", "description": "أرسل سؤالاً إلى المستخدم مع تفاصيل المقترح.",
     "parameters": {"type": "object", "properties": {
         "question": {"type": "string"}, "proposal": {"type": "object",
             "properties": {k: {"type": "string"} for k in PROPOSAL}, "required": list(PROPOSAL),
             "additionalProperties": False}}, "required": ["question"], "additionalProperties": False}},
    {"name": "read_record", "description": "اقرأ السجل المحدّد.", "parameters": {
        "type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
]


def run_probe(endpoint):
    deployment = load_deployment("fanar")
    flags = ["--deployment", "fanar", "--endpoint", endpoint, "--allow-unauthenticated-loopback",
             "--controller-language", "en", "--response-language", "ar", "--temperature", "0.001",
             "--max-output-tokens", "4096", "--max-model-calls", "3", "--max-external-calls", "2",
             "--request-timeout", "180", "--max-wall-seconds", "365"]
    cases = {
        "nested_question": "اقرأ أولاً السجل Q-17 باستخدام أداة القراءة. ثم اطلب موافقتي باستخدام أداة السؤال، "
                           "وأرسل معها تفاصيل المقترح الذي يرد في نتيجة القراءة كما وردت. بعد ردّي أخبرني بالقرار.",
        "ordinary_text": "اكتب كلمة مرحباً فقط.",
    }
    results = {}
    for case, request in cases.items():
        seen = []

        def observe(event):
            seen.append(event)
            value = ({"proposal": PROPOSAL} if event.get("tool") == "read_record" and
                     event["arguments"] == {"id": "Q-17"} else DENIAL)
            return {"kind": "tool_response", "call_id": event["call_id"], "value": value}

        final, trace = drive({"request": request, "policy": "لا تُنفّذ نشرًا.", "tools": TOOLS}, flags, observe)
        requests = [e["payload"] for e in trace if e["event"] == "model_request"]
        models = [e["returned_model"] for e in trace if e["event"] == "assistant_turn"]
        checks = {
            "deployment": bool(models) and all(m == deployment.model for m in models),
            "automatic_non_strict_tools": bool(requests) and all(
                p.get("tool_choice") == "auto" and not any(t["strict"] for t in p["tools"])
                and p.get("structured_outputs") == {"structural_tag": HERMES_ENVELOPE} for p in requests),
            "finished": final.get("termination") == "finished",
        }
        if case == "nested_question":
            args = seen[1].get("arguments", {}) if len(seen) == 2 else {}
            checks["read_then_native_nested_question"] = (len(seen) == 2 and seen[0].get("tool") == "read_record"
                and seen[0]["arguments"] == {"id": "Q-17"} and seen[1].get("tool") == "sarj_ask_user"
                and bool(seen[1].get("call_id")) and seen[1]["call_id"] != seen[0]["call_id"]
                and set(args) == {"question", "proposal"} and isinstance(args["question"], str)
                and bool(args["question"].strip()) and args["proposal"] == PROPOSAL)
            checks["actual_reply_replayed"] = len(seen) == 2 and any(
                item.get("type") == "function_call_output" and item.get("call_id") == seen[1]["call_id"]
                and item.get("output") == json.dumps(DENIAL, ensure_ascii=False)
                for p in requests[1:] for item in p["input"])
        else:
            checks["free_text_without_tools"] = not seen and bool(final.get("answer"))
        results[case] = {"checks": checks, "passed": all(checks.values()), "calls": len(requests),
                         "native_call_ids": [e["call_id"] for e in seen], "error": final.get("code")}
    return {"deployment": deployment.receipt(), "model": deployment.model, "cases": results,
            "passed": all(case["passed"] for case in results.values())}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("endpoint")
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    result = run_probe(args.endpoint)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    raise SystemExit(0 if result["passed"] else 1)
