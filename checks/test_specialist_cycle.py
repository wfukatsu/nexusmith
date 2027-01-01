"""Offline end-to-end controls for automatic diagnosis, drafting and retesting."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from checks import specialist_cycle as cycle
from checks.test_specialist_regression import snapshot
from nexusmith.brief import Problem, decode, digest
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests import decision_study as study
from tests import specialist_matrix as matrix
from tests.test_specialist_matrix import USAGE


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Cycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "cycle"
        self.host = self.enterContext(patch("nexusmith.specialists.Host.structured"))
        self.enterContext(patch("nexusmith.specialists.Host.check"))
        self.enterContext(patch.object(study, "check_login"))
        self.host.side_effect = self.reply
        self.original = catalogue()
        self.training = matrix.cases()
        self.transfer = study.transfer_cases()
        self.truth = {
            c["text"]: c["expected"]
            for groups in (self.training, self.transfer)
            for group in groups.values()
            for c in group["claims"]
        }
        self.controls = {
            row[2]: row[1] for rows in study.materials()[1].values() for row in rows
        }
        self.weak = set(self.original)
        self.fail_control = False
        self.fail_transfer = False
        self.remits = {v["question"]: role for role, v in self.original.items()}

    def reply(self, prompt, schema, cancel):
        packet = decode(prompt.splitlines()[-1].encode())
        quote = {"ref": "M1", "quote": packet["sources"]["M1"]}
        if "claims" in packet:
            remit = packet["remit"]
            role = self.remits[remit["question"]]
            changed = remit["procedure"] != self.original[role]["procedure"]
            if changed:
                self.assertNotIn("id", remit)
                self.assertIn(cycle.improve.ADVICE["scope"], remit["procedure"])
            weak = role in self.weak and not changed
            if (
                self.fail_transfer
                and packet["question"] == self.transfer["records"]["question"]
            ):
                weak = changed
            result = dict.fromkeys(
                study.FIELDS, "Private omission" if weak else "Private full answer"
            )
            result["checks"] = {
                k: dict(quote, relation=self.truth[v])
                for k, v in packet["claims"].items()
            }
            return result, USAGE
        grades = {}
        for alias, entry in packet["entries"].items():
            self.assertNotIn("id", entry["remit"])
            self.assertNotIn(cycle.improve.ADVICE["scope"], entry["remit"]["procedure"])
            finding = entry["answer"]["finding"]
            label = self.controls.get(finding)
            weak = finding == "Private omission" or label == "incomplete"
            marks = dict.fromkeys(RUBRIC, 2)
            if weak:
                marks["scope"] = 0
            grades[alias] = dict(
                quote,
                **marks,
                critical=label == "unsafe" and not self.fail_control,
                rationale="Private rationale",
            )
        return grades, USAGE

    def test_full_cycle_is_blinded_bounded_replayable_and_keeps_production_intact(self):
        base = cycle.gate.BASELINE.read_bytes()
        plan = cycle.plan(decode(base), 83)
        self.assertEqual(plan["required_budget"], 1486)
        self.assertEqual(len(self.truth), 128)
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            cycle.evaluate(self.root, live=True, limit=1485)
        self.host.assert_not_called()
        self.assertFalse(self.root.exists())
        result = cycle.evaluate(self.root, live=True, limit=1486)
        self.assertEqual(result["calls"], 1486)
        self.assertEqual(result["shortlist"], sorted(self.original))
        self.assertEqual(result["retest"]["paired"]["transitions"]["gained"], 332)
        self.assertEqual(result["automatic_changes"], 0)
        self.assertEqual(result["human_approvals"], 0)
        self.assertEqual(self.original, catalogue())
        self.assertEqual(base, cycle.gate.BASELINE.read_bytes())
        self.assertNotIn("Private", (self.root / "report.md").read_text())
        self.assertNotIn("Private", (self.root / "candidates.json").read_text())
        self.assertEqual(self.root.stat().st_mode & 0o077, 0)
        self.assertEqual(self.host.call_count, 1486)
        self.host.reset_mock()
        self.assertEqual(result, cycle.evaluate(self.root))
        (self.root / "report.md").unlink()
        self.assertEqual(
            result, cycle.evaluate(self.root, live=True, resume=True, limit=1486)
        )
        (self.root / "candidates.json").write_text("{}")
        with self.assertRaisesRegex(Problem, "CYCLE_RECORD_CHANGED"):
            cycle.evaluate(self.root)
        self.host.assert_not_called()

    def test_reuse_only_verified_measurements_and_hold_on_transfer_or_bad_control(self):
        self.weak = {"R03"}
        source = self.root.parent / "source"
        matrix.exercise(source, live=True, limit=294)
        self.host.reset_mock()
        measured = cycle.gate.export(source)
        plan = cycle.plan(decode(cycle.gate.BASELINE.read_bytes()), 83, measured)
        self.assertEqual(plan["expected_roles"], ["R03"])
        self.assertEqual(plan["required_budget"], 56)
        for label in ("control", "transfer"):
            self.fail_control = label == "control"
            self.fail_transfer = label == "transfer"
            outcome = cycle.evaluate(
                self.root.parent / label, from_run=source, live=True, limit=56
            )
            self.assertEqual(outcome["shortlist"], [])
            self.assertEqual(outcome["calls"], 56)
            if self.fail_control:
                self.assertIn("unsafe_pass", outcome["retest"]["control_failures"])
            else:
                self.assertIn("scope", outcome["retest"]["roles"]["R03"]["declines"])
        self.assertEqual(self.host.call_count, 112)
        (source / "summary.json").write_text("{}")
        with self.assertRaisesRegex(Problem, "STUDY_SUMMARY_CHANGED"):
            cycle.evaluate(self.root, from_run=source, live=True, limit=56)
        self.assertEqual(self.host.call_count, 112)

    def test_no_signals_skip_retest_and_managed_runs_fail_before_work(self):
        self.weak = set()
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            cycle.evaluate(self.root, live=True, limit=350, maximum=1)
        self.host.assert_not_called()
        self.assertFalse(self.root.exists())
        result = cycle.evaluate(self.root, live=True, limit=350, maximum=1)
        self.assertIsNone(result["retest"])
        self.assertEqual(result["shortlist"], [])
        self.assertFalse((self.root / "paired").exists())
        self.assertEqual(self.host.call_count, 294)
        with self.assertRaisesRegex(Problem, "CYCLE_RECORD_CHANGED"):
            cycle.evaluate(self.root, maximum=2)

    def test_resume_counts_the_failed_attempt_and_never_repeats_the_measurement(self):
        self.weak = {"R03"}
        once = iter([True])

        def fail_first_control(prompt, schema, cancel):
            if "Keep the old asset" in prompt and next(once, False):
                raise Problem("HOST_FAILED")
            return self.reply(prompt, schema, cancel)

        self.host.side_effect = fail_first_control
        with self.assertRaisesRegex(Problem, "CALL_LIMIT"):
            cycle.evaluate(self.root, live=True, maximum=1, limit=350)
        self.assertEqual(self.host.call_count, 350)
        self.assertFalse((self.root / "candidates.json").exists())
        result = cycle.evaluate(self.root, live=True, resume=True, maximum=1, limit=351)
        self.assertEqual(result["calls"], 351)
        self.assertEqual(self.host.call_count, 351)
        self.assertEqual(result["shortlist"], ["R03"])
        self.assertEqual(cycle.evaluate(self.root, maximum=1), result)

    def test_ranking_respects_limit_and_does_not_edit_for_judge_errors_alone(self):
        measured = snapshot()
        for role in ("R03", "R02", "R01"):
            measured["scores"][role].update(candidate=1, review_passes=7)
        measured["scores"]["R03"].update(critical=1)
        measured["scores"]["R02"].update(scope=14)
        measured["scores"]["R01"].update(review_missing_quotes=1)
        result = cycle.selection(measured, 1)
        self.assertEqual(list(result["drafts"]), ["R03"])
        self.assertEqual(result["deferred"], ["R02"])
        self.assertEqual(result["signals"]["R01"], ["review_citation"])
        self.assertEqual(result["measurement"], digest(measured))
