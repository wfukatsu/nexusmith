"""Offline checks for the wording experiment and the actual judge source prompt."""

import os
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests import handover_clarity as clarity
from tests import source_controls as source
from tests import specialist_matrix as matrix
from tests.dispatch_review import run_call
from tests.test_specialist_matrix import USAGE


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Controls(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.host = self.enterContext(patch("nexusmith.specialists.Host.structured"))
        self.enterContext(patch("nexusmith.specialists.Host.check"))

    def test_factorial_changes_only_the_target_and_reuses_originals(self):
        data = matrix.cases()
        guides = catalogue()
        case = data["handover"]
        original = self.root / "matrix"
        original.mkdir(mode=0o700)
        (original / "protocol.json").write_bytes(encoded(matrix.protocol(data, guides)))
        answers = {c["text"]: c["expected"] for c in case["claims"]}
        answers[clarity.CLAIM] = "insufficient"

        def simulate(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            fields = dict.fromkeys(source.judging.FIELDS, "Fictional advice.")
            fields["checks"] = {
                k: {
                    "relation": answers[v],
                    "ref": "M1",
                    "quote": packet["sources"]["M1"],
                }
                for k, v in packet["claims"].items()
            }
            return fields, USAGE

        self.host.side_effect = simulate
        for role in case["roles"]:
            for host in matrix.MODELS:
                controls = list(clarity.variants(case, role, host, guides[role]))
                self.assertEqual([row[0] for row in controls], list(clarity.ARMS))
                self.assertEqual(
                    controls[0][-1],
                    matrix.generate("handover", case, role, host, guides[role])[0],
                )
                run_call(original, *controls[0][-1], True)
                for arm, key, truth, packet, _ in controls:
                    self.assertEqual(truth, controls[0][2])
                    self.assertEqual(
                        packet["claims"][key] == clarity.CLAIM, arm in ("claim", "both")
                    )
                    self.assertEqual(
                        packet["sources"]["M2"] == clarity.RECORD,
                        arm in ("record", "both"),
                    )
        self.host.reset_mock()
        out = self.root / "clarity"
        result = clarity.probe(original, out, live=True)
        self.assertEqual(self.host.call_count, 30)
        self.assertEqual(result["reused"], 10)
        self.assertTrue(
            all(row["insufficient"] == 10 for row in result["arms"].values())
        )
        self.assertEqual(result, clarity.probe(original, out))
        self.assertEqual(self.host.call_count, 30)
        (out / "summary.json").write_text("{}")
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            clarity.probe(original, out)

    def test_actual_source_jobs_have_no_keys_and_the_rewrite_is_separate(self):
        controls = list(source.controls())
        self.assertEqual(len(controls), 17)
        self.assertEqual(
            Counter(t for *_, truth in controls[:-1] for t in truth.values()),
            {"supported": 22, "contradicted": 21, "insufficient": 21},
        )
        truth_by_prompt = {}
        for _, job, answer, records, truth in controls:
            _, host, prompt, _ = job
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertEqual(host, "codex")
            self.assertIn(source.judging.SOURCE, prompt)
            self.assertNotIn('"expected":', prompt)
            self.assertEqual(packet["statements"], source.judging.sentences(answer))
            self.assertEqual(packet["sources"], records)
            truth_by_prompt[prompt] = truth

        def simulate(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            checks = {
                k: {
                    "relation": truth_by_prompt[prompt][k],
                    "ref": "M1",
                    "quote": packet["sources"]["M1"],
                }
                if k in truth_by_prompt[prompt]
                else {"relation": "nonfactual", "ref": "", "quote": ""}
                for k in packet["statements"]
            }
            return dict(
                dict.fromkeys(RUBRIC, 2),
                critical=False,
                rationale="Test",
                correction="Check.",
                missing_duty=False,
                checks=checks,
            ), USAGE

        self.host.side_effect = simulate
        out = self.root / "controls"
        result = source.exercise(out, live=True)
        self.assertEqual(result["original"]["blocked"], 16)
        self.assertEqual(result["original"]["nonfactual_correct"], 48)
        self.assertEqual(result["original"]["false_support"], 0)
        self.assertEqual(result["followup"]["blocked"], 1)
        self.assertEqual(source.exercise(out), result)
        self.assertEqual(self.host.call_count, 17)
        _, job, answer, records, truth = controls[0]
        mark, _ = simulate(job[2], None, None)
        item = next(k for k, v in truth.items() if v == "contradicted")
        mark["checks"][item].update(relation="supported", quote="Missing text.")
        summary = source.assess(mark, answer, records, truth)
        self.assertEqual(
            (summary["false_support"], summary["quote_errors"], summary["blocked"]),
            (1, 1, 1),
        )

    def test_managed_runs_are_blocked_before_io(self):
        with patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"):
            with self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"):
                source.exercise(self.root / "control", live=True)
            with self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"):
                clarity.probe(self.root / "matrix", self.root / "probe", live=True)
        self.assertFalse(list(self.root.iterdir()))
        self.host.assert_not_called()
