"""Run the offline trace diagnostic on synthetic events only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "research" / "workflow_trace.py"
PRIVATE = "سري-FIXTURE-ONLY"


def trace(*events):
    return "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)


class WorkflowTraceTests(unittest.TestCase):
    def cli(self, data, *, via_file=False, expected=0):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / (PRIVATE + ".jsonl")
            if via_file:
                path.write_text(data, encoding="utf-8")
            proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), str(path) if via_file else "-"],
                                  input="" if via_file else data, capture_output=True, cwd=directory,
                                  encoding="utf-8", timeout=5)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        for marker in (PRIVATE, json.dumps(PRIVATE)[1:-1]):
            self.assertNotIn(marker, proc.stdout + proc.stderr)
        if expected:
            self.assertEqual(proc.stdout, "")
            return
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def test_file_reports_only_aggregate_counts_and_known_categories(self):
        call = {"kind": "call", "name": PRIVATE, "arguments": PRIVATE, "call_id": PRIVATE}
        text = {"kind": "text", "text": PRIVATE}
        data = trace(
            {"event": "started", "requested_model": PRIVATE, "provider": PRIVATE},
            {"event": "workflow_turn", "cues": ["plan", "plan", "guide", PRIVATE, {}, None], "index": PRIVATE},
            {"event": "model_request", "request_bytes": 345, "payload": {"secret": PRIVATE}},
            {"event": "provider_timing", "elapsed_seconds": 0.5},
            {"event": "assistant_turn", "returned_model": PRIVATE, "items": [text, call, text],
             "usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13}},
            {"event": "external_request", "call_id": PRIVATE, "tool": PRIVATE},
            {"event": "external_response", "value": {"event": "finished", "text": PRIVATE}},
            {"event": "workflow_turn", "cues": ["plan", "conflict"]},
            {"event": "model_request", "request_bytes": 777},
            {"event": "provider_timing", "elapsed_seconds": 1},
            {"event": "assistant_turn", "items": [call], "usage": {"input_tokens": 2, "output_tokens": 0}},
            {"event": "draft_withheld", "reason": "review_conflict"},
            {"event": "workflow_turn", "cues": ["review_conflict"]},
            {"event": "model_request", "request_bytes": 456},
            {"event": "assistant_turn", "items": [text], "usage": None},
            {"event": "finished", "result": {"answer": PRIVATE, "usage_by_call": [{"input_tokens": 999}]}},
            {"event": "wire_sent", "packet": {"answer": PRIVATE}},
        )
        report = self.cli(data, via_file=True)
        self.assertIn("cannot infer a benchmark grade", report.pop("notice"))
        self.assertEqual(report, {
            "status": "finished", "model_requests": 3, "peak_request_bytes": 777,
            "provider_timing": {"measured_calls": 2, "total_seconds": 1.5, "mean_seconds": 0.75},
            "assistant_turns": 3, "mixed_tool_text_turns": 1, "external_requests": 1,
            "tokens": {"input_tokens": {"known_total": 12, "missing_turns": 1},
                       "output_tokens": {"known_total": 3, "missing_turns": 1},
                       "total_tokens": {"known_total": 13, "missing_turns": 2}},
            "workflow_cues": {"plan": 2, "guide": 1, "conflict": 1, "review_conflict": 1},
            "draft_withheld": {"review_conflict": 1},
        })

    def test_stdin_preserves_missing_measurements_and_ignores_unknown_labels(self):
        call = {"kind": "call"}
        report = self.cli(trace(
            {"event": "model_request", "request_bytes": True},
            {"event": "provider_timing", "elapsed_seconds": False},
            {"event": "provider_timing", "elapsed_seconds": -1},
            {"event": "assistant_turn", "items": [call, call, {"kind": "text", "text": PRIVATE}],
             "usage": {"input_tokens": False, "output_tokens": -1, "total_tokens": PRIVATE}},
            {"event": "assistant_turn", "items": [call, {"kind": "text", "text": "  "}],
             "usage": {"input_tokens": 0}},
            {"event": "workflow_turn", "cues": [PRIVATE, ["plan"]]},
            {"event": "draft_withheld", "reason": PRIVATE},
            {"event": "draft_withheld", "reason": "plan"},
            {"event": "draft_withheld", "reason": "review_format"},
            {"event": PRIVATE, PRIVATE: PRIVATE},
            {"event": "stopped", "code": PRIVATE},
        ))
        self.assertEqual(report["status"], "stopped")
        self.assertIsNone(report["peak_request_bytes"])
        self.assertEqual(report["provider_timing"], {"measured_calls": 0, "mean_seconds": None, "total_seconds": None})
        self.assertEqual(report["tokens"]["input_tokens"], {"known_total": 0, "missing_turns": 1})
        self.assertEqual(report["tokens"]["output_tokens"], {"known_total": None, "missing_turns": 2})
        self.assertEqual(report["mixed_tool_text_turns"], 0)
        self.assertEqual(report["workflow_cues"], {})
        self.assertEqual(report["draft_withheld"], {"review_format": 1})

    def test_commit_lookup_cues_do_not_expose_identifiers(self):
        report = self.cli(trace(
            {"event": "workflow_turn", "cues": ["commit_lookup"], "index": {"commit_lookup_tool": PRIVATE}},
            {"event": "external_request", "arguments": {"key": PRIVATE}},
            {"event": "workflow_turn", "cues": ["commit_lookup_done"]},
        ))
        self.assertEqual(report["workflow_cues"], {"commit_lookup": 1, "commit_lookup_done": 1})

    def test_missing_terminal_event_does_not_imply_finished(self):
        report = self.cli(trace({"event": "started"}, {"event": "provider_timing", "elapsed_seconds": 0}))
        self.assertEqual(report["status"], "unresolved")
        self.assertEqual(report["provider_timing"], {"measured_calls": 1, "mean_seconds": 0, "total_seconds": 0})

    def test_invalid_or_concatenated_input_fails_without_echoing_trace_or_path(self):
        for data in (PRIVATE, trace({"event": "started"}, {"event": "started", "id": PRIVATE}),
                     trace({"event": "finished"}, {"event": "stopped", "code": PRIVATE})):
            self.cli(data, via_file=True, expected=2)
