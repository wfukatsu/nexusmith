"""Independent quarterly billing and counterfactual decision tests. No model access."""

import os
import unittest
from copy import deepcopy
from decimal import Decimal
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests.decision_recovery import ARMS, SEEDED, bill, coverage
from tests.routing_study import analyze, exercise, protocol, request, statistics
from tests.test_routing_study import USAGE

EXPECTED = {
    "copper": (5586, 9509, "adopt", 6040),
    "alder": (6994, 9496, "reject", 6535),
    "basalt": (7210, 9482, "adopt", 7429),
    "cedar": (5660, 9469, "reject", 5288),
    "quartz": (6702, 9456, "adopt", 7065),
    "spruce": (6624, 9442, "reject", 6188),
}


def independent(data):
    total = 0
    for start in range(0, 12, 3):
        remaining = due = 0
        for east, west, discount in data[start : start + 3]:
            blocks = sum(len(range(0, sec, 7)) for sec in (east, west))
            free = remaining + 112
            remaining = max(0, min(free - blocks, 19))
            monthly = (
                351 - discount + sum(8 if n < 23 else 13 for n in range(blocks - free))
            )
            due += max(monthly, 325)
        total += ceil(Decimal("1.07") * due)
    return total


def records(plan, name):
    case = plan["cases"][name]
    correct = {
        k: dict(v, used_advice=False, detail="Calculated.")
        for k, v in case["key"].items()
    }
    correct["decision"] = case["decision"]
    results = {a: {"answer": deepcopy(correct)} for a in plan["arms"]}
    for field, role in case["roles"].items():
        results[role] = {
            "answer": {"result": dict(case["key"][field], detail="Verified.")}
        }
    for row in results.values():
        row.update(tokens=USAGE, host="codex", duration_ms=1)
    return results


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Recovery(unittest.TestCase):
    def setUp(self):
        self.plan = protocol(recovery=True)

    def test_fixed_vectors_and_independent_charges(self):
        for n, case in self.plan["cases"].items():
            bill_value, rate, status, incorrect = EXPECTED[n]
            rows = case["facts"]["F2"]["data"]
            self.assertEqual(independent(rows), bill_value)
            self.assertEqual(bill(rows), bill_value)
            self.assertEqual(case["key"]["coverage"]["value"], rate)
            data = case["facts"]["F4"]["data"]
            chosen = [
                r
                for r in data
                if r[2] <= 30
                and r[1] == max(x[1] for x in data if x[0] == r[0] and x[2] <= 30)
            ]
            self.assertEqual(
                10000 * sum(r[-1] for r in chosen) // sum(r[3] - r[4] for r in chosen),
                rate,
            )
            self.assertEqual(coverage(list(reversed(data))), rate)
            self.assertEqual(case["decision"], status)
            seed = self.plan["seeds"][n]
            self.assertEqual(seed["charges"]["value"], incorrect)
            self.assertNotEqual(seed["decision"], status)
            self.assertEqual(seed["coverage"]["gate"], "pass")

    def test_draft_and_advice_are_separate(self):
        name = "copper"
        rows = records(self.plan, name)
        for arm in [*ARMS, *SEEDED]:
            prompt, _ = request(self.plan, name, arm, rows)
            data = decode(prompt.splitlines()[-1].encode())
            self.assertEqual(
                data["draft"],
                self.plan["seeds"][name] if arm in SEEDED else rows["solo"]["answer"],
            )
            self.assertEqual(
                set(data.get("advice", {})),
                {"control": set(), "other": {"coverage"}, "pricing": {"charges"}}[
                    arm.removeprefix("seed_")
                ],
            )
            self.assertEqual(
                set(data) - {"advice"}, {"assignment", "facts", "guide", "draft"}
            )
            self.assertNotIn("seed_", prompt)
        for label in ("solo", "F10", "D04"):
            prompt, _ = request(self.plan, name, label, {})
            data = decode(prompt.splitlines()[-1].encode())
            self.assertFalse({"draft", "advice", "decision", "key"} & data.keys())
        with self.assertRaisesRegex(Problem, "CONFLICTING_STUDIES"):
            protocol(holdout=True, recovery=True)

    def test_pricing_only_requires_adoption_both_controls_and_exact_result(self):
        name = "copper"
        rows = records(self.plan, name)
        group = {(name, "codex"): rows}
        seed = self.plan["seeds"][name]
        for a in ["seed_control", "seed_other"]:
            rows[a]["answer"] = deepcopy(seed)

        def score():
            return statistics(self.plan, group)["seeded"][
                "supported_pricing_only_repairs"
            ]

        self.assertEqual(score(), 0)
        rows["seed_pricing"]["answer"]["charges"]["used_advice"] = True
        self.assertEqual(score(), 1)
        rows["seed_other"]["answer"]["decision"] = "adopt"
        self.assertEqual(score(), 0)
        rows["seed_other"]["answer"]["decision"] = "reject"
        rows["F10"]["answer"]["result"]["refs"].append("F1")
        self.assertEqual(score(), 0)
        self.assertEqual(
            statistics(self.plan, group)["seeded"]["arms"]["pricing"]["invalid"], 1
        )
        rows["F10"] = records(self.plan, name)["F10"]
        rows["seed_pricing"]["answer"]["coverage"]["gate"] = "fail"
        self.assertEqual(score(), 0)
        results = statistics(self.plan, group)
        self.assertIsNone(results["generated"]["arms"]["pricing"]["repair_rate"])
        self.assertEqual(results["seeded"]["arms"]["pricing"]["repair_rate"], 1)
        rows["other"] = {"host": "codex", "error": "FAILED", "duration_ms": 0}
        results = statistics(self.plan, group)
        self.assertEqual(results["paired"], 0)
        self.assertEqual(results["unique"]["errors"], 1)
        self.assertIsNone(results["seeded"]["arms"]["pricing"]["repair_rate"])

    @patch("tests.routing_study.Host")
    def test_live_requires_opt_in_and_saved_answers_bind_drafts(self, host):
        def reply(prompt, *_):
            q = decode(prompt.splitlines()[-1].encode())
            (name,) = [
                k for k, c in self.plan["cases"].items() if c["facts"] == q["facts"]
            ]
            role = (
                self.plan["cases"][name]["roles"][q["measure"]]
                if "measure" in q
                else "solo"
            )
            return records(self.plan, name)[role]["answer"], USAGE

        host.return_value.structured.side_effect = reply
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "campaign"
            with self.assertRaisesRegex(Problem, "LIVE_OPT_IN_REQUIRED"):
                exercise(target, recovery=True)
            with (
                patch.dict(os.environ, NEXUSMITH_AUTHORITY="test"),
                self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
            ):
                exercise(target, recovery=True, live=True)
            host.assert_not_called()
            exercise(target, recovery=True, live=True)
            self.assertEqual(host.return_value.structured.call_count, 108)
            host.reset_mock()
            report = analyze(target, recovery=True, check=True)["all"]
            self.assertEqual(report["generated"]["initial_wrong"], 0)
            self.assertEqual(report["seeded"]["initial_wrong"], 12)
            self.assertEqual(report["unique"]["attempts"], 108)
            breakdown = analyze(target, recovery=True, check=True, details=True)[
                "details"
            ]
            self.assertEqual(breakdown["initial_exact"], 12)
            self.assertEqual(
                {k: v["attempts"] for k, v in breakdown["usage_by_arm"].items()},
                {
                    "solo": 12,
                    "control": 24,
                    "other": 36,
                    "pricing": 36,
                    "seed_control": 12,
                    "seed_other": 24,
                    "seed_pricing": 24,
                },
            )
            self.assertNotIn("details", decode((target / "summary.json").read_bytes()))
            with self.assertRaisesRegex(Problem, "RECOVERY_CHECK_REQUIRED"):
                analyze(target, recovery=True, check=False, details=True)
            f = target / "copper-codex" / "solo.json"
            doc = decode(f.read_bytes())
            doc["answer"]["decision"] = "reject"
            f.write_bytes(encoded(doc))
            with self.assertRaisesRegex(Problem, "STUDY_PROMPT_CHANGED"):
                analyze(target, recovery=True, check=True)
            host.assert_not_called()
