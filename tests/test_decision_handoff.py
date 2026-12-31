"""Separate the evidence to release a measure from the evidence to fund an option."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from checks import specialist_improvement as loop
from checks import specialist_retest as aggregate
from nexusmith import decision_checks as checks
from nexusmith import judging
from nexusmith.brief import Problem, decode, encoded
from tests import decision_handoff as handoff
from tests import decision_probe as probe
from tests import decision_study as study
from tests import test_decision_study as original
from tests.test_decision_scoped import correct


def reply_for(record):
    answer = correct(record)
    if "mandates" in record:
        answer["handoff"] = checks.data_handoff(record, answer.get("options", {}))
    if "required_approver" in record:
        answer["required_approver"] = record["required_approver"]["name"]
        answer["basis"]["required_approver"] = record["required_approver"]["ref"]
    return answer


class HandoffTrial(unittest.TestCase):
    def setUp(self):
        self.groups, _, self.books = study.design(revision=7)
        self.pilot = self.groups["transfer-data"][1]["records"]["data"]
        self.measured = self.groups["confirmation-data"][1]["records"]["data"]

    def test_independent_paths_and_permission_cannot_clear_measurement(self):
        response = reply_for(self.pilot)
        result = checks.evaluate(self.pilot, response)
        self.assertTrue(result["verified_answer"])
        self.assertFalse(result["authorized"])
        self.assertEqual(result["decision"], "hold")
        self.assertEqual(
            result["handoff"],
            {
                "selection": "Lead",
                "spending": "unverified",
                "cost_comparison": "comparable",
                "option_review": {"Feed": "hold", "Watch": "eligible"},
                "permission": "verified",
                "measurement": "unverified",
                "release": "hold",
            },
        )
        for key, value in (
            ("release", "review_only"),
            ("measurement", "verified"),
            ("spending", "Lead"),
            ("option_review", dict.fromkeys(("Feed", "Watch"), "hold")),
        ):
            changed = deepcopy(response)
            changed["handoff"][key] = value
            bad = checks.evaluate(self.pilot, changed)
            self.assertIn("handoff_mismatch." + key, bad["errors"])
            self.assertNotIn("handoff", bad)

    def test_unpriced_option_neither_wins_nor_blocks_an_independent_option(self):
        response = reply_for(self.measured)
        result = checks.evaluate(self.measured, response)
        self.assertEqual(result["decision"], "ready_for_review")
        self.assertFalse(result["authorized"])
        self.assertEqual(
            result["handoff"],
            {
                "selection": "Buyer",
                "spending": "CFO",
                "cost_comparison": "unverified",
                "option_review": {"Tag": "hold", "Log": "eligible"},
                "permission": "verified",
                "measurement": "verified",
                "release": "review_only",
            },
        )
        response["handoff"]["cost_comparison"] = "comparable"
        self.assertEqual(
            checks.evaluate(self.measured, response)["errors"],
            ["handoff_mismatch.cost_comparison"],
        )

    def test_scoped_grants_cannot_be_copied_across_permissions_or_targets(self):
        record = deepcopy(self.measured)
        record["mandates"]["spending"] = record["mandates"]["selection"]
        with self.assertRaisesRegex(Problem, "MANDATE_SCOPE_MISMATCH"):
            checks.validate(record)
        record = deepcopy(self.pilot)
        record["scope"] = dict(record["scope"], target="Other")
        with self.assertRaisesRegex(Problem, "MANDATE_SCOPE_MISMATCH"):
            checks.validate(record)
        record = deepcopy(self.measured)
        record["sources"]["M2"] = record["sources"]["M2"].replace(
            "CFO may", "Former CFO may"
        )
        with self.assertRaisesRegex(Problem, "MANDATE_SCOPE_MISMATCH"):
            checks.validate(record)
        for bad in (
            None,
            {},
            {"selection": None},
            {"selection": None, "spending": False},
        ):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(Problem, "INVALID_MANDATE"),
            ):
                checks.validate(dict(self.pilot, mandates=bad))
        record = self.groups["transfer-publication"][1]["records"]["publication"]
        with self.assertRaisesRegex(Problem, "INVALID_MANDATES"):
            checks.validate(dict(record, mandates=self.pilot["mandates"]))

    def test_measurement_does_not_supply_permission_and_one_price_is_not_a_comparison(
        self,
    ):
        record = deepcopy(self.measured)
        record["authority"] = None
        del record["investment"]["options"]["Tag"]
        a = reply_for(record)
        checked = checks.evaluate(record, a)
        self.assertTrue(checked["verified_answer"])
        h = checked["handoff"]
        self.assertEqual(
            (h["permission"], h["measurement"], h["release"]),
            ("unverified", "verified", "hold"),
        )
        self.assertEqual(h["cost_comparison"], "unverified")
        self.assertEqual(h["option_review"], {"Log": "eligible"})
        for key in (
            "permission",
            "measurement",
            "spending",
            "release",
            "option_review",
        ):
            altered = deepcopy(a)
            del altered["handoff"][key]
            self.assertIn(
                "incomplete_handoff", checks.evaluate(record, altered)["errors"]
            )
        del a["handoff"]
        with self.assertRaisesRegex(Problem, "INVALID_DECISION_ANSWER"):
            checks.evaluate(record, a)
        del record["mandates"]
        self.assertTrue(checks.evaluate(record, a)["verified_answer"])

    def test_rendered_handoff_keeps_both_gates_and_never_issues_a_grant(self):
        with TemporaryDirectory() as tmp:
            args = SimpleNamespace(
                register=Path(tmp) / "record", answer=Path(tmp) / "answer"
            )

            def run(record, answer):
                args.register.write_bytes(encoded(record))
                args.answer.write_bytes(encoded(answer))
                return checks.check(args)

            checked = run(self.pilot, reply_for(self.pilot))
            self.assertEqual(checked["status"], "needs_input")
            for text in (
                "Hold release",
                "Permission is verified",
                "Measurement is unverified",
                "at most 70 USD/month [M1]",
                "Feed: accuracy 95%, coverage 100%, cost 30 USD/month. [M2]",
                "Watch: accuracy 97%, coverage 93%, cost 70 USD/month. [M3]",
                "Hold Feed",
                "Watch is eligible",
                "Spending authority is unverified",
            ):
                self.assertIn(text, checked["review_note"])
            measured = reply_for(self.measured)
            checked = run(self.measured, measured)
            self.assertFalse(checked["authorized"])
            for text in (
                "Do not rank prices",
                "Tag: accuracy 99%, coverage 94%, cost unknown. [M2]",
                "Log: accuracy 98%, coverage 95%, cost 90 EUR/month. [M3]",
                "Hold Tag",
                "Log is eligible",
                "Selection authority is Buyer",
                "Spending authority is CFO",
            ):
                self.assertIn(text, checked["review_note"])
            measured["handoff"]["spending"] = "Buyer"
            self.assertNotIn("review_note", run(self.measured, measured))
            for record in (self.measured, self.pilot):
                with self.assertRaisesRegex(Problem, "UNVERIFIED_HANDOFF"):
                    checks.review_note(record, dict(checked, record_digest="other"))

    def test_blind_judge_requires_independent_mandate_citations(self):
        record = deepcopy(self.measured)
        grant = record["mandates"]["spending"]
        record["sources"]["M4"] = grant["quote"]
        grant["ref"] = "M4"
        pair = original.pair()
        del pair["decision"]
        pair.update(role="D01", sources=record["sources"], decision_record=record)
        for side in judging.SIDES:
            pair[side]["assessment"] = reply_for(record)
        self.assertIn("decision.uncited_source", judging.validate(pair)["candidate"])
        for side in judging.SIDES:
            pair[side]["refs"] = list(record["sources"])
        self.assertFalse(judging.validate(pair)["candidate"])
        for _, _, prompt, _ in judging.jobs(pair):
            self.assertIn(judging.HANDOFF_REVIEW, prompt)
            self.assertNotIn('"mandates"', prompt)
            self.assertNotIn('"anchors"', prompt)
        pair["candidate"]["assessment"]["handoff"]["spending"] = "Buyer"
        self.assertIn(
            "decision.handoff_mismatch.spending", judging.validate(pair)["candidate"]
        )

    def test_approver_is_distinct_from_granted_consent(self):
        probe.approver_case(self.groups)
        record = self.groups["repeat-prior-stock-transition"][1]["records"][
            "retirement"
        ]
        answer = reply_for(record)
        checked = checks.evaluate(record, answer)
        self.assertTrue(checked["verified_answer"])
        self.assertIn("authority", checked["blocked_by"])
        self.assertEqual(checked["decision"], "hold")
        self.assertIn(
            "authority_mismatch",
            checks.evaluate(record, dict(answer, authority="board"))["errors"],
        )
        self.assertIn(
            "required_approver_mismatch",
            checks.evaluate(record, dict(answer, required_approver="staff"))["errors"],
        )
        changed = dict(record, authority=deepcopy(record["required_approver"]))
        with self.assertRaisesRegex(Problem, "DISTINCT_APPROVAL_REQUIRED"):
            checks.validate(changed)
        changed["sources"]["M4"] = (
            "The board approved retirement of the production stock register."
        )
        changed["authority"].update(ref="M4", quote=changed["sources"]["M4"])
        accepted = checks.evaluate(changed, reply_for(changed))
        self.assertTrue(accepted["verified_answer"])
        self.assertNotIn("authority", accepted["blocked_by"])
        self.assertIn("routing", accepted["blocked_by"])

    def mock_host(self):
        host = original.Study()
        self.addCleanup(host.doCleanups)
        host.setUp()
        cases = {c["question"]: c for _, c in self.groups.values()}

        def reply(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            for field in ('"anchors"', '"expected"', '"exclusive"', '"mandates"'):
                self.assertNotIn(field, prompt)
            if "claims" not in packet:
                return host.reply(prompt, schema, cancel)
            case = cases[packet["question"]]
            self.assertNotIn("id", packet["remit"])
            decisions = {}
            for action, record in case["records"].items():
                part = reply_for(record)
                part.pop("scope")
                marks = part.pop("checks")
                index = {v["text"]: k for k, v in record["claims"].items()}
                decisions[action] = part
            return dict(
                dict.fromkeys(judging.FIELDS, "Private observation."),
                checks={k: marks[index[text]] for k, text in packet["claims"].items()},
                decisions=decisions,
            ), original.USAGE

        host.host.side_effect = reply
        return host

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_isolated_probes_never_change_formal_results(self):
        probe.approver_case(self.groups)
        host = self.mock_host()
        trial = probe.exercise(host.out, live=True, revision=7)
        self.assertEqual(trial, probe.exercise(host.out, revision=7))
        self.assertEqual(host.host.call_count, 8)
        self.assertEqual(trial["roles"]["D08"]["machine_holds"], 0)
        self.assertEqual(trial["roles"]["I03"]["machine_holds"], 0)
        self.assertEqual(trial["replaced_results"], 0)
        self.assertEqual(trial["formal_approvals"], 0)

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    def test_mock_both_hosts_and_replay_without_exposing_the_key(self):
        host = self.mock_host()
        with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
            study.exercise(host.out, revision=7, live=True, limit=251)
        host.host.assert_not_called()
        result = study.exercise(host.out, revision=7, live=True, limit=252)
        totals = {}
        self.assertEqual(
            result,
            study.exercise(
                host.out,
                revision=7,
                inspect_evidence=lambda *args: aggregate.scope_counts(totals, *args),
            ),
        )
        self.assertEqual(host.host.call_count, 252)
        self.assertEqual(totals["general"]["data_handoffs"], 16)
        self.assertEqual(totals["focused"]["action_decisions"], 56)
        self.assertEqual(totals["rechecks"]["answers"], 12)
        self.assertEqual(set(result["rechecks"]), set(handoff.REPEATS))
        self.assertEqual(
            loop.decision_report(result)["status_counts"], {"no_observed_gain": 11}
        )
        before = deepcopy(result)
        before["study_revision"] = 6
        before["rechecks"] = {
            k.removeprefix("prior-"): v
            for k, v in before["rechecks"].items()
            if k.startswith("prior-")
        }
        for row in (
            before["rows"]["transfer-data"]["focused"]["D03"]["claude"],
            before["rows"]["confirmation-data"]["focused"]["D01"]["codex"],
            before["rechecks"]["transfer-data"]["D01"]["claude"],
        ):
            row.update(candidate=False, critical=True, review_passes=2)
        report = aggregate.report(before, result, self.books["focused"])
        self.assertEqual(report["overall"]["pairs"], 44)
        old = report["rechecks"]
        self.assertEqual(
            old["previous_fresh"], {"pairs": 6, "prior_critical": 2, "recurring": 0}
        )
        self.assertEqual(
            old["previous_rechecks"], {"pairs": 6, "prior_critical": 1, "recurring": 0}
        )
        self.assertEqual(old["prior_critical_repeated"], 0)
        self.assertNotIn("Private observation", str(report))
        improved = deepcopy(result)
        for role in ("I01", "D08"):
            improved["rows"]["transfer-transition"]["general"][role]["codex"].update(
                candidate=False, review_passes=3
            )
        improved["rechecks"]["prior-stock-transition"]["D08"]["claude"]["axis_points"][
            "scope"
        ] -= 1
        summary = aggregate.report(before, improved, self.books["focused"])
        self.assertEqual(summary["roles"]["D08"]["status"], "review_proposal")
        self.assertEqual(summary["rechecks"]["declines"]["D08"], ["scope"])
        self.assertEqual(summary["review_shortlist"], ["I01"])
        self.assertEqual(summary["automatic_changes"], 0)
        before["rows"]["confirmation-transition"]["focused"]["I03"]["codex"][
            "critical"
        ] = True
        with self.assertRaisesRegex(Problem, "MISSING_CRITICAL_RECHECK"):
            aggregate.compare_rechecks(before, result)
        with (
            patch.object(handoff, "TASK", "modified"),
            self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"),
        ):
            study.exercise(host.out, revision=7)
