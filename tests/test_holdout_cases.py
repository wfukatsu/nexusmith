"""Independent arithmetic and matched comparison checks without model access."""

import os
import unittest
from copy import deepcopy
from decimal import Decimal
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests.holdout_cases import bill, coverage
from tests.routing_study import analyze, exercise, protocol, request, statistics
from tests.test_routing_study import replay

KEY = {
    "catalog": ([4154, 9269, 125, 0], "reject", ["F10"]),
    "captions": ([4782, 9148, 126, 0], "adopt", ["F10"]),
    "transcripts": ([5773, 8985, 127, 0], "reject", ["D04"]),
    "notices": ([6035, None, 128, 0], "hold", ["D04"]),
    "indexing": ([7262, 9330, 129, 1], "reject", ["D04", "F10"]),
    "exhibits": ([4509, 9006, 130, 0], "adopt", []),
}


def reference_charge(data):
    total = 0
    for east, west, credit in data:
        count = sum(len(range(0, s, 6)) for s in (east, west))
        cost = 239 + sum(5 if n < 26 else 9 for n in range(count - 105 - credit))
        total += ceil(Decimal(cost) * Decimal("1.03"))
    return total


def reference_coverage(data):
    batches = {}
    for batch, _, day, pages, excluded, verified in sorted(data):
        if day <= 30:
            batches[batch] = (verified, pages - excluded)
    denominator = sum(t for _, t in batches.values())
    if not denominator or any(v is None for v, _ in batches.values()):
        return None
    return int(Decimal(sum(v for v, _ in batches.values())) * 10000 / denominator)


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Holdout(unittest.TestCase):
    def setUp(self):
        self.plan = protocol(holdout=True)

    def test_frozen_contracts_and_independent_keys(self):
        self.assertEqual(self.plan["cases"].keys(), KEY.keys())
        for name, case in self.plan["cases"].items():
            expected, decision, follow = KEY[name]
            self.assertEqual(case["decision"], decision)
            self.assertEqual([v["value"] for v in case["key"].values()], expected)
            self.assertEqual(self.plan["panels"][name]["follow"], follow)
            data = {
                k: case["facts"][v["refs"][1]]["data"] for k, v in case["key"].items()
            }
            self.assertEqual(reference_charge(data["charges"]), expected[0])
            self.assertEqual(reference_coverage(data["coverage"]), expected[1])
            sites = data["capacity"]
            self.assertEqual(
                min(
                    sum(c - r for zone, c, r in sites if zone != lost)
                    for lost, _, _ in sites
                ),
                expected[2],
            )
            deliveries = data["violations"]
            jobs = {(job, allowed) for job, allowed, *_ in deliveries}
            self.assertEqual(
                sum(
                    len(
                        {
                            receipt
                            for j, _, state, receipt in deliveries
                            if state == "delivered" and j == job
                        }
                    )
                    != allowed
                    for job, allowed in jobs
                ),
                expected[3],
            )
        for a in range(580, 826, 3):
            months = [[a, 1, 0], [0, a, 3]]
            self.assertEqual(bill(months), reference_charge(months))
        self.assertIsNone(coverage([["A", 1, 30, 50, 50, 0]]))
        with self.assertRaisesRegex(Problem, "CONFLICTING_STUDIES"):
            protocol(holdout=True, portfolio=True)

    def sample(self, name):
        plan = self.plan
        panel = plan["panels"][name]
        rows = {}
        for label in [*panel["fixed"], *plan["arms"]]:
            text, _ = request(plan, name, label, rows)
            packet = decode(text.splitlines()[-1].encode())
            self.assertEqual(packet["facts"], plan["cases"][name]["facts"])
            self.assertFalse(
                set(packet) & {"key", "decision", "intake", "panels", "arm"}
            )
            answer, usage = replay(plan, text)
            if label in plan["arms"]:
                if label == "solo":
                    self.assertNotIn("draft", packet)
                else:
                    self.assertEqual(packet["draft"], rows["solo"]["answer"])
                for k, role in plan["cases"][name]["roles"].items():
                    self.assertEqual(
                        k in packet.get("advice", {}), role in panel[label]
                    )
                    answer[k]["used_advice"] = role in panel[label]
            rows[label] = {
                "answer": answer,
                "duration_ms": 1,
                "tokens": usage,
                "host": "codex",
            }
        return rows

    def test_advice_credit_requires_the_right_role_and_a_correct_matching_note(self):
        rows = self.sample("catalog")

        def score():
            return statistics(self.plan, {("catalog", "codex"): rows})["comparison"]

        for label in ("solo", "control", "initial"):
            rows[label]["answer"]["charges"].update(value=4153, gate="pass")
        self.assertEqual(score()["supported_extra_repairs"], 1)
        rows["control"]["answer"]["charges"].update(value=4154, gate="fail")
        self.assertEqual(score()["supported_extra_repairs"], 0)
        rows["control"]["answer"]["charges"].update(value=4153, gate="pass")
        rows["adaptive"]["answer"]["charges"]["used_advice"] = False
        self.assertEqual(score()["supported_extra_repairs"], 0)
        rows["adaptive"]["answer"]["charges"]["used_advice"] = True
        rows["F10"]["answer"]["result"]["value"] = 4155
        self.assertEqual(score()["supported_extra_repairs"], 0)
        self.assertEqual(score()["arms"]["adaptive"]["invalid_attributions"], 1)
        rows["initial"]["answer"]["charges"]["used_advice"] = True
        self.assertEqual(score()["arms"]["initial"]["invalid_attributions"], 1)
        rows["initial"]["answer"]["charges"].update(value=4154, gate="fail")
        rows["adaptive"]["answer"]["charges"]["value"] = 4155
        self.assertEqual(score()["harmful_extra_adoptions"], 1)

    def test_shared_draft_counted_once_per_route_and_equal_panels_are_controls(self):
        rows = self.sample("exhibits")
        other = deepcopy(rows)
        for row in other.values():
            row["host"] = "claude"
        other["adaptive"]["answer"]["coverage"]["value"] = 9999
        result = statistics(
            self.plan, {("exhibits", "codex"): rows, ("exhibits", "claude"): other}
        )
        self.assertEqual(result["unique"]["attempts"], 18)
        self.assertEqual(
            [result["arms"][a]["attempts"] for a in self.plan["arms"]], [2, 4, 8, 8, 12]
        )
        check = result["comparison"]
        self.assertEqual(
            (check["repeated_panels"], check["differing_repeat_results"]), (2, 1)
        )
        self.assertIsNone(check["targeted"]["repair_rate"])
        broken = {"error": "OFFLINE", "duration_ms": 1, "host": "codex"}
        rows["solo"] = broken
        incomplete = statistics(self.plan, {("exhibits", "codex"): rows})
        self.assertEqual(incomplete["paired"], 0)
        self.assertEqual(incomplete["unique"]["errors"], 1)

    @patch("tests.routing_study.Host")
    def test_replay_checks_draft_and_never_calls_models(self, host):
        def reply(text, *_):
            answer, usage = replay(self.plan, text)
            if "decision" in answer:
                for key, value in answer.items():
                    if key != "decision":
                        value["used_advice"] = False
            return answer, usage

        host.return_value.structured.side_effect = reply
        with TemporaryDirectory() as directory:
            path = Path(directory) / "out"
            exercise(path, live=True, holdout=True)
            self.assertEqual(host.return_value.structured.call_count, 108)
            host.reset_mock()
            report = analyze(path, check=True, holdout=True)
            self.assertEqual(report["all"]["paired"], 12)
            self.assertEqual(report["all"]["comparison"]["targeted_measures"], 12)
            old = path / "catalog-codex" / "solo.json"
            row = decode(old.read_bytes())
            row["answer"]["charges"]["detail"] = "Changed."
            old.write_bytes(encoded(row))
            with self.assertRaisesRegex(Problem, "STUDY_PROMPT_CHANGED"):
                analyze(path, check=True, holdout=True)
            host.assert_not_called()
