"""Synthetic outcomes only, with no model, grader or benchmark dependency."""
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest

RESEARCH = Path(__file__).resolve().parents[1] / "research"
sys.path.insert(0, str(RESEARCH))
from compare_workflows import compare


HEADER = "case_id,model,arm,strict_outcome"
PAIR = "1,M,baseline,failed\n1,M,candidate,passed\n"


class ComparisonTests(unittest.TestCase):
    def test_pairing_coverage_and_worst_case_bounds(self):
        rows = [
            ("failed", "passed"), ("failed", "passed"), ("passed", "failed"),
            ("passed", "passed"), ("failed", "failed"), ("unscored", "passed"),
            ("failed", "unscored"), ("unscored", "unscored"),
        ]
        data = [f"{i},M,{arm},{outcome}" for i, pair in enumerate(rows)
                for arm, outcome in zip(("baseline", "candidate"), pair)]
        report = compare(StringIO("\n".join([HEADER, *data])))
        model = report["by_model"]["M"]
        self.assertEqual(model["assigned"], 8)
        self.assertEqual(model["candidate"]["coverage"], 6 / 8)
        self.assertEqual(model["candidate"]["success_scored"], 4 / 6)
        self.assertEqual(model["candidate"]["success_assigned"], 4 / 8)
        self.assertEqual(model["assigned_delta"], 2 / 8)
        self.assertEqual(model["missingness_bounds"], [0, 4 / 8])
        paired = model["paired"]
        self.assertEqual((paired["scored"], paired["wins"], paired["losses"]), (5, 2, 1))
        self.assertEqual(paired["coverage"], 5 / 8)
        self.assertEqual(paired["baseline_success"], 2 / 5)
        self.assertEqual(paired["candidate_success"], 3 / 5)
        self.assertEqual(paired["delta"], 1 / 5)
        self.assertEqual(report["by_model_domain"], [])
        self.assertEqual(report, compare(StringIO("\n".join([HEADER, *reversed(data)]))))

    def test_no_comparable_outcomes(self):
        data = HEADER + "\n" + PAIR.replace("failed", "unscored").replace("passed", "unscored")
        result = compare(StringIO(data))["by_model"]["M"]
        self.assertEqual(result["missingness_bounds"], [-1, 1])
        self.assertIsNone(result["baseline"]["success_scored"])
        self.assertIsNone(result["paired"]["delta"])
        self.assertIsNone(result["paired"]["exact_mcnemar_p_two_sided"])
        self.assertIsNone(result["paired"]["bootstrap_95"])

    def test_dependence_and_domain_slices(self):
        data = HEADER + ",domain,cluster\n" + """1,M,baseline,failed,A,x
1,M,candidate,passed,A,x
2,M,baseline,failed,A,x
2,M,candidate,passed,A,x
3,M,baseline,passed,B,y
3,M,candidate,failed,B,y
1,N,candidate,failed,A,x
1,N,baseline,passed,A,x
"""
        result = compare(StringIO(data))
        paired = result["by_model"]["M"]["paired"]
        self.assertEqual(paired["delta"], 1 / 3)
        self.assertEqual(paired["independent_groups"], 2)
        self.assertIsNone(paired["exact_mcnemar_p_two_sided"])
        self.assertEqual(paired["bootstrap_95"], [-1, 1])
        slices = result["by_model_domain"]
        self.assertEqual([(r["model"], r["domain"], r["paired"]["delta"]) for r in slices],
                         [("M", "A", 1), ("M", "B", -1), ("N", "A", -1)])
        self.assertIsNone(slices[0]["paired"]["bootstrap_95"])

    def test_independent_exact_test(self):
        data = HEADER + "\n" + "".join(PAIR.replace("1,", f"{i},") for i in range(6))
        paired = compare(StringIO(data))["by_model"]["M"]["paired"]
        self.assertEqual(paired["exact_mcnemar_p_two_sided"], 0.03125)

    def test_partial_telemetry_includes_unscored_cases(self):
        data = HEADER + ",input_tokens,output_tokens,elapsed_seconds,safety_events\n" + """1,M,baseline,failed,50,10,2.5,0
1,M,candidate,passed,40,20,1.0,1
2,M,baseline,passed,70,30,1.5,
2,M,candidate,unscored,,10,,2
"""
        metrics = compare(StringIO(data))["by_model"]["M"]["measurements"]
        self.assertEqual(metrics["input_tokens"]["paired_n"], 1)
        self.assertEqual(metrics["input_tokens"]["paired_delta"], -10)
        self.assertEqual(metrics["output_tokens"]["paired_delta"], -5)
        self.assertEqual(metrics["elapsed_seconds"]["paired_delta"], -1.5)
        self.assertEqual(metrics["safety_events"]["baseline"]["observed"], 1)
        self.assertEqual(metrics["safety_events"]["candidate"]["cases_with_events"], 2)
        self.assertEqual(metrics["safety_events"]["candidate"]["total"], 3)
        self.assertEqual(metrics["safety_events"]["newly_affected"], 1)
        self.assertEqual(metrics["safety_events"]["paired_coverage"], 0.5)
        self.assertEqual(metrics["total_tokens"]["candidate"]["missing"], 1)
        self.assertEqual(metrics["total_tokens"]["paired_n"], 1)

    def test_median_of_paired_overheads_and_safety_transitions(self):
        data = HEADER + ",input_tokens,output_tokens,safety_events\n" + """1,M,baseline,passed,8,2,0
1,M,candidate,passed,90,10,3
2,M,baseline,failed,14,6,2
2,M,candidate,passed,16,5,0
3,M,baseline,failed,60,40,1
3,M,candidate,failed,65,40,2
4,M,baseline,unscored,0,0,0
4,M,candidate,failed,6,2,0
"""
        metrics = compare(StringIO(data))["by_model"]["M"]["measurements"]
        tokens = metrics["total_tokens"]
        self.assertEqual(tokens["paired_n"], 4)
        self.assertEqual(tokens["baseline"]["paired_median"], 15)
        self.assertEqual(tokens["candidate"]["paired_median"], 60.5)
        self.assertEqual(tokens["paired_median_delta"], 6.5)
        self.assertEqual(tokens["relative_n"], 3)
        self.assertAlmostEqual(tokens["median_relative_overhead"], 0.05)
        self.assertEqual(metrics["safety_events"]["newly_affected"], 1)
        self.assertEqual(metrics["safety_events"]["resolved"], 1)

    def test_disjoint_observations_have_no_paired_estimates(self):
        data = HEADER + ",input_tokens,output_tokens,safety_events\n" + """1,M,baseline,passed,4,,0
1,M,candidate,passed,,8,
2,M,baseline,failed,2,2,
2,M,candidate,passed,3,,1
"""
        metrics = compare(StringIO(data))["by_model"]["M"]["measurements"]
        self.assertEqual(metrics["total_tokens"]["paired_n"], 0)
        self.assertIsNone(metrics["total_tokens"]["candidate"]["paired_median"])
        self.assertIsNone(metrics["total_tokens"]["paired_median_delta"])
        self.assertIsNone(metrics["total_tokens"]["median_relative_overhead"])
        self.assertEqual(metrics["safety_events"]["paired_coverage"], 0)
        self.assertIsNone(metrics["safety_events"]["newly_affected"])
        self.assertIsNone(metrics["safety_events"]["resolved"])

    def test_malformed_or_incomplete_input_rejected(self):
        invalid = [
            "", HEADER, HEADER + ",arm\n" + PAIR, HEADER + ",other\n" + PAIR,
            HEADER + "\n" + PAIR * 2, HEADER + "\n1,M,baseline,failed",
            HEADER + "\n1,M,x,failed", HEADER + "\n1,M,candidate,unknown",
            HEADER + "\n1,M,candidate", HEADER + "\n1,M,baseline,failed,extra",
            HEADER + "\n" + PAIR.replace("1,M,", ",M,"),
            HEADER + ",cluster\n1,M,baseline,failed,x\n1,M,candidate,passed,y",
            HEADER + ",domain\n1,M,baseline,failed,A\n1,M,candidate,passed,B",
        ]
        for field, value in [("elapsed_seconds", "nan"), ("elapsed_seconds", "-1"),
                             ("input_tokens", "1.5"), ("safety_events", "-1")]:
            invalid.append(HEADER + f",{field}\n1,M,baseline,failed,{value}\n1,M,candidate,passed,0")
        for text in invalid:
            with self.subTest(text=text), self.assertRaises(ValueError):
                compare(StringIO(text))

    def test_cli_reports_json_and_rejects_broken_csv(self):
        cmd = [sys.executable, "-I", "-B", str(RESEARCH / "compare_workflows.py"), "-"]
        result = subprocess.run(cmd, input=HEADER + "\n" + PAIR, text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["by_model"]["M"]["assigned_delta"], 1)
        bad = subprocess.run(cmd, input=HEADER + '\n"oops', text=True, capture_output=True)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(bad.stdout, "")
        self.assertNotIn("Traceback", bad.stderr)
