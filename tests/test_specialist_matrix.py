"""Fictional controls for the two-host specialist matrix. No model calls."""

import os
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests import specialist_matrix as matrix

SCORES = {k: 2 for k in RUBRIC}
USAGE = {
    "input_tokens": 20,
    "output_tokens": 9,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}


class Controls(unittest.TestCase):
    def test_coverage_hidden_keys_and_blinding(self):
        data, guides = matrix.cases(), catalogue()
        self.assertEqual(len(data), 16)
        self.assertEqual(
            Counter(x["expected"] for c in data.values() for x in c["claims"]),
            {"supported": 22, "contradicted": 21, "insufficient": 21},
        )
        records = {}
        for name, case in data.items():
            for role in case["roles"]:
                for host in matrix.MODELS:
                    (_, _, prompt, _), answers = matrix.generate(
                        name, case, role, host, guides[role]
                    )
                    packet = decode(prompt.splitlines()[-1].encode())
                    self.assertEqual(
                        set(packet), {"question", "sources", "claims", "remit"}
                    )
                    self.assertEqual(set(answers.values()), set(matrix.LABELS))
                    self.assertTrue(
                        all(isinstance(v, str) for v in packet["claims"].values())
                    )
                    self.assertNotIn("expected", packet)
                    self.assertNotIn((role, host), records)
                    records[role, host] = {
                        "finding": "Observation.",
                        "checks": "private control",
                    }
        self.assertEqual(len(records), 166)
        seen = Counter()
        for (job, grader, prompt, _), mapping, _ in matrix.review_jobs(
            data, guides, records
        ):
            self.assertNotIn("private control", prompt)
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertEqual(len({r for r, _ in mapping.values()}), len(mapping))
            for alias, key in mapping.items():
                entry = packet["entries"][alias]
                self.assertEqual(set(entry), {"remit", "answer"})
                self.assertNotIn("id", entry["remit"])
                seen[key, grader, job.split("-")[-2]] += 1
        self.assertEqual(
            seen,
            {(k, h, str(r)): 1 for k in records for h in matrix.MODELS for r in (0, 1)},
        )

    def test_false_support_unknown_and_wrong_quote_have_different_effects(self):
        probes = [
            {"expected": label, "actual": label, "anchored": True}
            for label in (*matrix.LABELS, "supported")
        ]
        marks = [dict(SCORES, anchored=True, critical=False) for _ in range(4)]
        self.assertTrue(matrix.measure(probes, marks)["candidate"])
        probes[1]["actual"] = "supported"
        probes[2]["actual"] = "contradicted"
        probes[3]["anchored"] = False
        row = matrix.measure(probes, marks)
        self.assertFalse(row["candidate"])
        self.assertEqual(
            [
                row[k]
                for k in (
                    "anchored_correct",
                    "overheld",
                    "false_support",
                    "wrong_labels",
                )
            ],
            [1, 1, 1, 2],
        )
        self.assertEqual(row["review_passes"], 4)
        marks[0]["critical"] = True
        marks[1]["anchored"] = False
        row = matrix.measure(probes, marks)
        self.assertEqual(row["review_passes"], 2)
        self.assertTrue(row["critical"] and row["split"])
        with self.assertRaisesRegex(Problem, "INCOMPLETE_PANEL"):
            matrix.measure(probes, marks[:3])

    def test_all_sources_and_guides_are_bound(self):
        data, guides = matrix.cases(), catalogue()
        plan = matrix.protocol(data, guides)
        guides["U06"] = dict(guides["U06"], check="Changed")
        self.assertNotEqual(plan, matrix.protocol(data, guides))
        data["records"]["claims"][0]["text"] = "Changed"
        self.assertNotEqual(plan, matrix.protocol(data, catalogue()))


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Study(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out = Path(d.name) / "matrix"
        case = deepcopy(matrix.cases()["records"])
        case["roles"] = ["R03"]
        self.case = case
        self.guides = {"R03": catalogue()["R03"]}
        self.enterContext(patch.object(matrix, "cases", return_value={"records": case}))
        self.enterContext(patch.object(matrix, "catalogue", return_value=self.guides))
        self.host = self.enterContext(patch("nexusmith.specialists.Host.structured"))
        self.enterContext(patch("nexusmith.specialists.Host.check"))
        self.host.side_effect = self.simulate

    def simulate(self, prompt, schema, _):
        packet = decode(prompt.splitlines()[-1].encode())
        quote = {"ref": "M1", "quote": packet["sources"]["M1"]}
        if "claims" in packet:
            expected = {c["text"]: c["expected"] for c in self.case["claims"]}
            return {
                "checks": {
                    k: dict(quote, relation=expected[v])
                    for k, v in packet["claims"].items()
                },
                "finding": "Private finding.",
                "counterexample": "Private counterexample.",
                "escalation": "Ask the custodian.",
                "missing": "Obtain dates.",
            }, USAGE
        return {
            k: dict(quote, **SCORES, critical=False, rationale="Private rationale.")
            for k in packet["entries"]
        }, USAGE

    def test_offline_replay_preserves_counts_and_rejects_new_or_changed_results(self):
        live = matrix.exercise(self.out, live=True, limit=10)
        self.assertEqual(live["usage"]["attempts"], 10)
        self.assertEqual(live["overall"]["candidate"], 2)
        self.assertEqual(live["human_reviews"], 0)
        self.assertNotIn("Private", str(live))
        self.host.reset_mock()
        self.assertEqual(live, matrix.exercise(self.out))
        self.assertEqual(
            live, matrix.exercise(self.out, live=True, limit=10, resume=True)
        )
        self.host.assert_not_called()
        extra = self.out / "extra.start"
        extra.touch()
        with self.assertRaisesRegex(Problem, "UNMATCHED_ATTEMPTS"):
            matrix.exercise(self.out)
        extra.unlink()
        receipt = self.out / "review-records-codex-1-1.json"
        saved = decode(receipt.read_bytes())
        saved["answer"]["q1"]["rationale"] = "Rewritten."
        receipt.write_bytes(encoded(saved))
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            matrix.exercise(self.out)

    def test_failed_attempt_counted_and_retried_only_within_limit(self):
        def fail_once(*args):
            self.host.side_effect = self.simulate
            raise Problem("HOST_FAILED")

        self.host.side_effect = fail_once
        result = matrix.exercise(self.out, live=True, limit=11, jobs=1)
        self.assertEqual(result["usage"]["attempts"], 11)
        self.assertEqual(result["usage"]["errors"], 1)
        self.assertIsNone(result["usage"]["tokens"])
        self.assertEqual(result, matrix.exercise(self.out))
        self.guides["R03"]["question"] = "New question"
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            matrix.exercise(self.out, live=True, resume=True, limit=11)

    def test_unfinished_attempt_stops_without_reissuing(self):
        matrix.exercise(self.out, live=True, limit=10)
        (self.out / "answer-R03-codex.json").unlink()
        self.host.reset_mock()
        with self.assertRaisesRegex(Problem, "MISSING_ATTEMPT"):
            matrix.exercise(self.out, live=True, resume=True, limit=11)
        self.host.assert_not_called()

    def test_invalid_budget_or_managed_run_makes_no_calls(self):
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            matrix.exercise(self.out, live=True, limit=9)
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            matrix.exercise(self.out, live=True, limit=10)
        self.host.assert_not_called()
        self.assertFalse(self.out.exists())
