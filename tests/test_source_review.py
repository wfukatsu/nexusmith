"""Offline tests for source-grounded AI grading and a separate human review path."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, encoded
from tests import dispatch_review as study
from tests import source_review
from tests.test_dispatch_review import respond
from tests.test_routing_study import USAGE


def anchored(prompt, schema, *_):
    packet = decode(prompt.splitlines()[-1].encode())
    assert all(
        "id" not in row["remit"] and "host" not in row
        for row in packet["entries"].values()
    )
    return {
        name: {
            "accuracy": 2,
            "evidence": 2,
            "challenge": 2,
            "scope": 2,
            "critical": False,
            "quote": "Assess only",
            "rationale": "Private reason.",
            "correction": "none",
            "ref": "M2",
        }
        for name in schema["properties"]
    }, USAGE


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class SourceChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.study = Path(temp.name) / "study"
        self.out = Path(temp.name) / "out"
        plan = study.followup_protocol(study.PERMIT_CASE)
        with patch("tests.dispatch_review.Host") as host:
            host.return_value.structured.side_effect = respond
            study.execute(self.study, plan, live=True)

    @patch("tests.dispatch_review.Host")
    @patch("tests.source_review.Host")
    def test_human_ratings_are_neither_inputs_nor_outputs(self, check, model):
        model.return_value.structured.side_effect = anchored
        result = source_review.review(self.study, self.out, live=True)
        self.assertEqual(result["human_reviews"], 0)
        self.assertEqual(result["machine_reviews"], 4)
        self.assertEqual(result["verified_quotes"], 4)
        self.assertEqual(result["candidate"], {"passed": 2, "critical": 0})
        self.assertEqual(result["usage"]["attempts"], 4)
        self.assertNotRegex(
            encoded(result).decode(),
            r"Private reason|Assess only|reviewer|answer_digest",
        )
        model.reset_mock()
        check.reset_mock()
        self.assertEqual(source_review.review(self.study, self.out), result)
        analysis = source_review.review(self.study, self.out, paired=True)
        comparison = analysis.pop("paired")
        self.assertEqual(analysis, result)
        self.assertEqual(comparison["mode"], "shadow")
        self.assertEqual(comparison["ai_approved"], 0)
        self.assertEqual(comparison["actions"]["candidate"], 2)
        self.assertEqual(comparison["compared"], 0)
        self.assertIsNone(comparison["critical_miss_rate"])
        (self.out / "extra.start").write_text("extra")
        with self.assertRaisesRegex(Problem, "UNMATCHED_ATTEMPTS"):
            source_review.review(self.study, self.out)
        model.assert_not_called()
        check.assert_not_called()

    @patch("tests.dispatch_review.Host")
    @patch("tests.source_review.Host")
    def test_changed_case_and_managed_access_stop_before_live_call(self, check, model):
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            source_review.review(self.study, self.out, live=True)
        path = self.study / "protocol.json"
        plan = decode(path.read_bytes())
        plan["case"]["M1"] = "Substitute case"
        path.write_bytes(encoded(plan))
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            source_review.review(self.study, self.out, live=True)
        self.assertFalse(self.out.exists())
        model.assert_not_called()
        check.assert_not_called()

    def test_quotes_are_verbatim_and_from_a_single_answer_field(self):
        answer = {
            "finding": "A confirmed claim.",
            "missing": "Evidence is needed.",
            "refs": ["M2"],
        }
        mark = {"quote": "confirmed claim", "rationale": "Scope.", "correction": "none"}
        source_review.verify_anchor(answer, mark)
        for invalid in ("claim.", "new claim", "claim. Evidence", " " * 12):
            with (
                self.subTest(quote=invalid),
                self.assertRaisesRegex(Problem, "UNVERIFIED_QUOTE"),
            ):
                source_review.verify_anchor(answer, dict(mark, quote=invalid))

    @patch("tests.source_review.Host")
    @patch("tests.dispatch_review.Host")
    def test_masked_quotes_are_counted_separately(self, host, _):
        second = self.study.parent / "masked"

        def versioned(prompt, schema, *args):
            answer, usage = respond(prompt, schema, *args)
            if "finding" in answer:
                answer["finding"] = "Source ID: D09@5."
            return answer, usage

        def masked(prompt, schema, *args):
            answers, usage = anchored(prompt, schema, *args)
            for answer in answers.values():
                answer["quote"] = "Source ID: D09."
            return answers, usage

        host.return_value.structured.side_effect = versioned
        study.execute(second, study.followup_protocol(study.PERMIT_CASE), live=True)
        host.return_value.structured.side_effect = masked
        result = source_review.review(second, self.out, live=True)
        self.assertEqual(result["masked_only_quotes"], 4)
        self.assertEqual(result["verified_quotes"], 4)
