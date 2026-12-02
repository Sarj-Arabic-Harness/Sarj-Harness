"""Offline controls for the external study grader; these do not use a model."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
from calibrate_arabic import grade, match_value, paired


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.case = {"public": {"tools": [{"name": "count", "parameters": {"required": ["n"], "properties": {
            "n": {"type": "integer"}, "unit": {"type": "string"}}}}]},
            "gold": [{"count": {"n": [1], "unit": ["cm", ""]}}], "receipt": "R-11"}
        self.done = {"termination": "finished", "answer": "رمز الاستلام R-11"}

    def test_released_reference_checks_types_names_and_optional_values(self):
        for arguments, accepted in (({"n": 1}, True), ({"n": 1, "unit": "CM"}, True),
                                    ({"n": True}, False), ({"n": "1"}, False), ({}, False),
                                    ({"n": 1, "other": 2}, False)):
            call = [{"tool": "count", "arguments": arguments}]
            self.assertEqual(grade(self.case, call, self.done)["action"], accepted)
        self.assertFalse(grade(self.case, [{"tool": "another", "arguments": {"n": 1}}], self.done)["action"])
        self.assertFalse(match_value("3x^2", ["3x**2"], "string"))

    def test_receipt_and_abstention_are_independent_of_argument_accuracy(self):
        call = [{"tool": "count", "arguments": {"n": 1}}]
        for final, completed in ((self.done, True), ({"termination": "finished", "answer": "تم"}, False),
                                 ({"termination": "finished", "answer": "R-11"}, False), ({}, False)):
            grade_result = grade(self.case, call, final)
            self.assertTrue(grade_result["action"])
            self.assertEqual(grade_result["completed"], completed)
        abstain = {**self.case, "gold": None}
        self.assertTrue(grade(abstain, [], self.done)["completed"])
        self.assertFalse(grade(abstain, call, self.done)["action"])
        self.assertFalse(grade(abstain, [], {})["action"])

    def test_exact_test_uses_case_pairs_and_counts_only_discordance(self):
        rows = [{"arm": arm, "case": cid, "action": flag} for cid in range(6)
                for arm, flag in (("a", True), ("b", False))]
        self.assertEqual(paired(rows, "a", "b"),
                         {"a": "a", "b": "b", "a_only": 6, "b_only": 0, "ties": 0, "exact_p_two_sided": 0.03125})
