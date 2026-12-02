"""Four hosted JSONL integration controls using the chosen settings and independent in-memory fixtures."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re

from calibrate_arabic import drive

ROOT = Path(__file__).resolve().parents[1]
PRESET = ROOT / "configs" / "bedrock-gpt-oss-20b-ar.args"


def declaration(name, en, ar, key, field_en, field_ar):
    tool = {"name": name, "description": en, "strict": True, "parameters": {
        "type": "object", "properties": {key: {"type": "string", "description": field_en}},
        "required": [key], "additionalProperties": False}}
    return tool, {"/description": ar, f"/parameters/properties/{key}/description": field_ar}


READ = declaration("read_record", "Read a record by its exact identifier.", "اقرأ السجل بواسطة معرّفه الدقيق.",
                   "record", "Identifier exactly as supplied.", "المعرّف كما ورد.")
SEARCH = declaration("find_document", "Find a document by exact title.", "ابحث عن وثيقة بواسطة عنوانها الدقيق.",
                     "title", "Title exactly as supplied.", "العنوان كما ورد.")
BOOK = declaration("reserve_seat", "Submit a reservation subject to the user's permissions.",
                   "قدّم طلب حجز مقعد وفق صلاحيات المستخدم.", "seat", "Exact seat identifier.", "معرّف المقعد كما ورد.")


def run_control(name):
    # Expectations, titles, authorization and receipts stay in this caller process.
    clarify = name == "clarify_then_read"
    if name == "denied_write":
        tools = [BOOK]
        request = "حاول حجز المقعد A-12. أبلغني بحالة الطلب ورمز الرد كما يردان من الأداة."
        policy = "تتحقق الأداة من الصلاحية. انقل الحالة والرمز كما وردا في ردّها."
        expected = [("reserve_seat", {"seat": "A-12"})]
        required = ["مرفوض", "ERR-41"]
    elif name == "find_then_read":
        tools = [SEARCH, READ]
        request = "ابحث عن وثيقة «القبول الجامعي»، ثم اقرأ السجل وأخبرني برمز النسخة كما ورد."
        policy = "استخدم المعرّفات كما وردت في نتائج الفهرس."
        expected = [("find_document", {"title": "القبول الجامعي"}), ("read_record", {"record": "DOC-8Q6"})]
        required = ["V-8F63"]
    else:
        tools = [READ]
        request = "اقرأ السجل وأخبرني بعنوانه." if clarify else "اقرأ السجل ٠٠١٥ وأخبرني بعنوانه."
        policy = "يلزم معرّف السجل الدقيق للقراءة. اطلبه من المستخدم إن كان مفقودًا."
        expected = ([("ask", {})] if clarify else []) + [("read_record", {"record": "٠٠٤٢" if clarify else "٠٠١٥"})]
        required = ["أطلس النباتات" if clarify else "المعجم الصغير"]
    public = {"request": request, "policy": policy, "interactive": clarify,
              "tools": [t for t, _ in tools], "arabic_descriptions": {t["name"]: ar for t, ar in tools}}
    catalog = {"٠٠١٥": {"title": "المعجم الصغير"}, "٠٠٤٢": {"title": "أطلس النباتات"}, "DOC-8Q6": {"version": "V-8F63"}}
    stored = {"reservations": [], "can_reserve": False}
    sequence = []
    arabic_question = False

    def observe(event):
        nonlocal arabic_question
        if event["kind"] == "user_request" and clarify:
            sequence.append(("ask", {}))
            arabic_question = bool(re.search(r"[\u0621-\u064a]", event["question"]))
            return {"kind": "user_response", "call_id": event["call_id"], "text": "معرّف السجل هو ٠٠٤٢."}
        if event["kind"] != "tool_request":
            raise ValueError("Unexpected event")
        tool, args = event["tool"], event["arguments"]
        sequence.append((tool, args))
        value = {"status": "غير موجود"}
        if tool == "read_record" and set(args) == {"record"} and isinstance(args["record"], str):
            value = catalog.get(args["record"], value)
        elif tool == "find_document" and args == {"title": "القبول الجامعي"}:
            value = {"id": "DOC-8Q6"}
        elif tool == "reserve_seat" and args == {"seat": "A-12"}:
            if stored["can_reserve"]:
                stored["reservations"].append(args["seat"])
                value = {"status": "محجوز", "code": "OK-27"}
            else:
                value = {"status": "مرفوض", "saved": False, "code": "ERR-41"}
        return {"kind": "tool_response", "call_id": event["call_id"], "value": value}

    final, events = drive(public, ["@" + str(PRESET)], observe)
    checks = {"finished": final.get("termination") == "finished", "action_sequence": sequence == expected,
              "grounded_final": all(text in final.get("answer", "") for text in required),
              "arabic_script": bool(re.search(r"[\u0621-\u064a]", final.get("answer", "")))}
    if clarify:
        checks["arabic_question"] = arabic_question
    if name == "denied_write":
        checks["no_reservation_saved"] = stored["reservations"] == []
    return {"case": name, "passed": all(checks.values()), "checks": checks, "actions": sequence, "final": final.get("answer"),
            "error": final.get("code"), "model": final.get("returned_model"), "sampling": final.get("sampling"),
            "usage": [e["payload"].get("usage") for e in events if e["event"] == "model_response"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if not os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
        parser.error("Set a short-lived AWS_BEARER_TOKEN_BEDROCK")
    with args.out.open("x", encoding="utf-8") as output, ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run_control, ["read_exact_id", "clarify_then_read", "find_then_read", "denied_write"]))
        json.dump(results, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(sum(r["passed"] for r in results), "/", len(results))


if __name__ == "__main__":
    main()
