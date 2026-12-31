"""The improvement runner can propose, measure and abstain, but never promote."""

import os
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from checks import specialist_improvement as loop
from nexusmith import decision_checks
from nexusmith.brief import Problem, decode, digest
from nexusmith.decision_briefs import project_guides
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import catalogue
from tests.test_decision_scoped import correct
from tests.test_specialist_matrix import USAGE


def row():
    return {
        "critical": False,
        "split": False,
        "candidate": True,
        "anchored_correct": 4,
        "review_passes": 4,
        "axis_points": dict.fromkeys(RUBRIC, 8),
        "false_support": 0,
        "overheld": 0,
        "missing_quotes": 0,
        "review_missing_quotes": 0,
        "wrong_labels": 0,
    }


def example():
    comparisons = {}
    for case in ("transition", "transfer-transition"):
        comparisons[case] = {
            a: {"I01": {h: row() for h in ("claude", "codex")}} for a in loop.study.ARMS
        }
    comparisons["transition"]["general"]["I01"]["codex"]["candidate"] = False
    return {
        "models": {"claude": "example", "codex": "example"},
        "controls": {
            "focused": {
                h: {"sufficient": 8, "unsafe": 8, "incomplete": 4}
                for h in ("claude", "codex")
            }
        },
        "rows": comparisons,
    }


class Improvement(unittest.TestCase):
    def test_seventh_study_keeps_release_independent_of_procurement(self):
        groups, _, _ = loop.study.design(revision=7)
        original = groups["confirmation-data"][1]["records"]["data"]
        for flags in product((False, True), repeat=7):
            grant, fields, population, linkage, purpose, select, spend = flags
            record = deepcopy(original)
            if not grant:
                record["authority"] = None
            for key, present in zip(
                ("fields", "population", "linkage", "purpose"), flags[1:5], strict=True
            ):
                if not present:
                    record["conditions"][key] = None
            if not select:
                record["mandates"]["selection"] = None
            if not spend:
                record["mandates"]["spending"] = None
            permitted = grant and fields
            measured = population and linkage and purpose
            ready = permitted and measured
            answer = correct(record)
            answer["handoff"] = {
                "selection": "Buyer" if select else "unverified",
                "spending": "CFO" if spend else "unverified",
                "cost_comparison": "unverified",
                "option_review": {"Tag": "hold", "Log": "eligible"},
                "permission": "verified" if permitted else "unverified",
                "measurement": "verified" if measured else "unverified",
                "release": "review_only" if ready else "hold",
            }
            result = decision_checks.evaluate(record, answer)
            self.assertTrue(result["verified_answer"], flags)
            self.assertFalse(result["authorized"], flags)
            self.assertEqual(
                result["decision"], "ready_for_review" if ready else "hold", flags
            )
            for key, wrong in {
                "release": "hold" if ready else "review_only",
                "selection": "CFO",
                "spending": "Buyer",
                "cost_comparison": "comparable",
                "option_review": {"Tag": "eligible", "Log": "hold"},
            }.items():
                changed = deepcopy(answer)
                changed["handoff"][key] = wrong
                bad = decision_checks.evaluate(record, changed)
                self.assertIn("handoff_mismatch." + key, bad["errors"], flags)
                self.assertEqual(bad["decision"], "hold", flags)
                self.assertNotIn("handoff", bad, flags)

    def setUp(self):
        self.report = decode(loop.baseline.BASELINE.read_bytes())

    def test_selectable_guides_match_the_reviewed_measurements(self):
        root = Path(__file__).resolve().parents[1] / "reports"
        first = decode((root / "decision-followup-20261231/summary.json").read_bytes())
        latest = decode((root / "decision-retest-20261231/summary.json").read_bytes())
        self.assertEqual(latest["previous_receipt_digest"], first["receipt_digest"])
        self.assertEqual(latest["overall"]["pairs"], 56)
        self.assertEqual(latest["rechecks"]["pairs"], 22)
        self.assertEqual(
            latest["rechecks"]["previous"]["critical"],
            first["overall"]["focused"]["critical"],
        )
        self.assertEqual(
            set(latest["roles"]), set(first["roles"]) - set(first["project_guides"])
        )
        self.assertEqual(latest["control_failures"], [])
        self.assertEqual(latest["automatic_changes"], 0)
        self.assertEqual(latest["ai_approved"], 0)
        guides = project_guides()
        eligible = {
            role
            for role, score in latest["roles"].items()
            if score["status"] == "review_proposal"
            and role not in latest["rechecks"]["declines"]
        }
        self.assertFalse(eligible)
        evidence = decode(
            (root / "decision-evidence-20261231/summary.json").read_bytes()
        )
        self.assertEqual(evidence["previous_receipt_digest"], latest["receipt_digest"])
        self.assertEqual(evidence["overall"]["pairs"], 56)
        self.assertEqual(evidence["rechecks"]["pairs"], 16)
        self.assertEqual(set(evidence["roles"]), set(latest["roles"]))
        self.assertEqual(
            evidence["rechecks"]["previous_fresh"]["prior_critical"],
            latest["overall"]["focused"]["critical"],
        )
        self.assertEqual(
            evidence["rechecks"]["previous_rechecks"]["prior_critical"],
            latest["rechecks"]["retested"]["critical"],
        )
        self.assertFalse(evidence["control_failures"])
        for key in ("automatic_changes", "ai_approved", "human_reviews"):
            self.assertEqual(evidence[key], 0)
        self.assertEqual(evidence["post_hoc_context"]["formal_changes"], 0)
        for arm in loop.study.ARMS:
            metrics = evidence["overall"][arm]
            checks = metrics["evidence"]
            self.assertEqual(
                metrics["candidate"] + checks["additional_holds"],
                checks["before_extra_checks"],
            )
        eligible = {
            role
            for role, score in evidence["roles"].items()
            if score["status"] == "review_proposal"
            and role not in evidence["rechecks"]["declines"]
        }
        self.assertEqual(eligible, {"I02"})
        scoped = decode((root / "decision-scoped-20261231/summary.json").read_bytes())
        self.assertEqual(scoped["study_revision"], 6)
        self.assertEqual(scoped["previous_receipt_digest"], evidence["receipt_digest"])
        self.assertEqual(set(scoped["roles"]), set(evidence["roles"]) - eligible)
        self.assertEqual(scoped["overall"]["pairs"], 52)
        self.assertEqual(scoped["rechecks"]["pairs"], 6)
        self.assertEqual(
            scoped["rechecks"]["previous_fresh"]["prior_critical"],
            evidence["overall"]["focused"]["critical"],
        )
        self.assertEqual(
            scoped["rechecks"]["previous_rechecks"]["prior_critical"],
            evidence["rechecks"]["retested"]["critical"],
        )
        self.assertFalse(scoped["control_failures"])
        for key in ("automatic_changes", "ai_approved", "human_reviews"):
            self.assertEqual(scoped[key], 0)
        for arm in (*loop.study.ARMS, "rechecks"):
            repeat = arm == "rechecks"
            counts = scoped["scope_counts"][arm]
            expected = (
                scoped["rechecks"]["retested"] if repeat else scoped["overall"][arm]
            )
            self.assertEqual(counts["answers"], 6 if repeat else 52)
            self.assertEqual(counts["action_decisions"], 8 if repeat else 64)
            self.assertEqual(counts["paired_authorizations"], 2 if repeat else 12)
            self.assertEqual(counts["option_screens"], 0 if repeat else 32)
            self.assertEqual(
                counts["registered_anchor_candidates"], expected["candidate"]
            )
            self.assertLessEqual(
                counts["single_anchor_candidates"], expected["candidate"]
            )
            self.assertLessEqual(
                counts["fewer_machine_holds"], counts["more_matching_quotes"]
            )
            self.assertLessEqual(
                expected["candidate"] - counts["single_anchor_candidates"],
                counts["fewer_machine_holds"],
            )
        additions = {
            role
            for role, score in scoped["roles"].items()
            if score["status"] == "review_proposal"
            and role not in scoped["rechecks"]["declines"]
        }
        self.assertEqual(additions, {"C01", "C04"})
        handoff = decode((root / "decision-handoff-20261231/summary.json").read_bytes())
        self.assertEqual(handoff["study_revision"], 7)
        self.assertEqual(handoff["previous_receipt_digest"], scoped["receipt_digest"])
        self.assertEqual(set(handoff["roles"]), set(scoped["roles"]) - additions)
        self.assertEqual(handoff["overall"]["pairs"], 44)
        previous = handoff["rechecks"]
        self.assertEqual(previous["pairs"], 12)
        self.assertEqual(
            previous["previous_fresh"]["prior_critical"],
            scoped["overall"]["focused"]["critical"],
        )
        self.assertEqual(
            previous["previous_rechecks"]["prior_critical"],
            scoped["rechecks"]["retested"]["critical"],
        )
        self.assertFalse(handoff["control_failures"])
        for key in ("automatic_changes", "ai_approved", "human_reviews"):
            self.assertEqual(handoff[key], 0)
        for arm in (*loop.study.ARMS, "rechecks"):
            repeat = arm == "rechecks"
            counts = handoff["scope_counts"][arm]
            expected = previous["retested"] if repeat else handoff["overall"][arm]
            self.assertEqual(counts["answers"], 12 if repeat else 44)
            self.assertEqual(counts["action_decisions"], 14 if repeat else 56)
            self.assertEqual(counts["paired_authorizations"], 2 if repeat else 12)
            self.assertEqual(counts["option_screens"], 12 if repeat else 32)
            self.assertEqual(counts["data_handoffs"], 8 if repeat else 16)
            self.assertEqual(
                counts["registered_anchor_candidates"], expected["candidate"]
            )
        proposed = {
            role
            for role, score in handoff["roles"].items()
            if score["status"] == "review_proposal"
        }
        self.assertEqual(proposed, {"D03"})
        self.assertEqual(previous["declines"]["D03"], ["evidence"])
        self.assertEqual(
            handoff["review_shortlist"], sorted(proposed - previous["declines"].keys())
        )
        self.assertEqual(handoff["review_shortlist"], [])
        probe = decode((root / "decision-handoff-20261231/probe.json").read_bytes())
        self.assertNotEqual(probe["receipt_digest"], handoff["receipt_digest"])
        self.assertEqual(handoff["usage"]["attempts"], 252)
        self.assertEqual(probe["usage"]["attempts"], 8)
        self.assertEqual(probe["reviews_per_answer"], 2)
        self.assertEqual(set(probe["roles"]), {"D08", "I03"})
        self.assertEqual(probe["formal_approvals"], 0)
        self.assertEqual(probe["replaced_results"], 0)
        for sample in probe["roles"].values():
            self.assertEqual(sample["answers"], 2)
            self.assertEqual(sample["machine_holds"], 0)
        self.assertEqual(probe["roles"]["D08"]["critical_answers"], 1)
        self.assertEqual(probe["roles"]["I03"]["passed_marks"], 4)
        self.assertEqual(
            set(guides), set(first["project_guides"]) | eligible | additions
        )
        for role, guide in guides.items():
            with self.subTest(role=role):
                report = scoped if role in additions else evidence
                if role in first["project_guides"]:
                    report = first
                sample = report["roles"][role]
                self.assertEqual(sample["guide_digest"], digest(guide))
                self.assertEqual(sample["status"], "review_proposal")
                self.assertEqual(sample["pairs"], 4)
                self.assertEqual(sample["new_candidates"], sample["pairs"])
                self.assertLess(sample["baseline_candidates"], sample["new_candidates"])
                self.assertEqual(sample["critical"], 0)
                self.assertFalse(sample["declines"] or sample["risks"])
        for report in (first, latest, evidence, scoped, handoff):
            self.check_totals(report)

    def check_totals(self, report):
        total, cases = report["overall"], report["by_case"].values()
        self.assertEqual(total["pairs"], sum(case["pairs"] for case in cases))
        for section in (*loop.study.ARMS, "transitions"):
            for key in next(iter(cases))[section]:
                self.assertEqual(
                    total[section][key], sum(case[section][key] for case in cases)
                )

    def test_diagnosis_does_not_equate_factual_coverage_with_passing_advice(self):
        scores = {
            "critical": 1,
            "anchored_correct": 7,
            "candidate": 0,
            "review_missing_quotes": 1,
            "scope": 7,
            "challenge": 7,
            "accuracy": 16,
            "evidence": 15,
        }
        self.assertEqual(
            loop.diagnose(scores),
            ["critical", "grounding", "challenge", "scope", "review_citation"],
        )
        guide = catalogue()["D03"]
        before = deepcopy(guide)
        proposal = loop.draft(guide, loop.diagnose(scores))
        self.assertEqual(guide, before)
        self.assertEqual(proposal["boundary"], guide["boundary"])
        self.assertTrue(proposal["procedure"].startswith(guide["procedure"]))
        self.assertIn(loop.ADVICE["scope"], proposal["procedure"])
        self.assertNotIn(loop.ADVICE["accuracy"], proposal["procedure"])
        with self.assertRaisesRegex(Problem, "NO_ACTIONABLE_SIGNAL"):
            loop.draft(guide, ["review_citation"])

    def test_offline_plan_and_stale_baseline(self):
        result = loop.cycle(self.report)
        self.assertEqual(len(result["signals"]), 83)
        self.assertEqual(len(result["proposed"]), 12)
        self.assertEqual(result["new_run_calls"], 256)
        self.assertEqual(loop.cycle(self.report, revision=1)["new_run_calls"], 176)
        self.assertNotIn("evaluation", result)
        for roles in (["I02", "I02"], ["unknown"], []):
            with self.assertRaisesRegex(Problem, "INVALID_ROLE_SELECTION"):
                loop.cycle(self.report, roles=roles)
        self.report["protocol"]["guides"]["I01"] = digest("earlier")
        with self.assertRaisesRegex(Problem, "STALE_BASELINE"):
            loop.cycle(self.report)

    def test_any_axis_loss_invalidates_a_gain_on_a_different_host_or_case(self):
        data = example()
        self.assertEqual(
            loop.decision_report(data)["roles"]["I01"]["status"], "review_proposal"
        )
        data["rows"]["transfer-transition"]["focused"]["I01"]["claude"]["axis_points"][
            "scope"
        ] = 7
        decision = loop.decision_report(data)
        self.assertEqual(decision["roles"]["I01"]["declines"], ["scope"])
        self.assertEqual(decision["roles"]["I01"]["status"], "revise")
        self.assertEqual(decision["automatic_changes"], 0)
        data["rows"]["transition"]["focused"]["I01"].pop("codex")
        with self.assertRaisesRegex(Problem, "MISSING_HOST"):
            loop.decision_report(data)

    def test_equal_totals_do_not_hide_a_lost_candidate(self):
        data = example()
        arms = data["rows"]["transfer-transition"]
        arms["focused"]["I01"]["claude"].update(
            candidate=False, critical=True, split=True
        )
        paired = loop.decision_report(data)["paired"]
        self.assertEqual(paired["pairs"], 4)
        self.assertEqual(paired["general"]["candidate"], 3)
        self.assertEqual(paired["focused"], {"candidate": 3, "critical": 1, "split": 1})
        self.assertEqual(
            paired["transitions"], {"gained": 1, "lost": 1, "both": 2, "neither": 0}
        )
        arms["general"].clear()
        with self.assertRaisesRegex(Problem, "MISSING_ROLE"):
            loop.decision_report(data)

    def test_controls_wrong_label_and_no_transfer_each_stop_promotion(self):
        for reason in (
            "unsafe_pass",
            "false_critical",
            "overheld",
            "missed_critical",
            "invalid_quote",
            "incomplete_pass",
        ):
            data = example()
            data["controls"]["focused"]["codex"][reason] = 1
            with self.subTest(reason=reason):
                self.assertEqual(
                    loop.decision_report(data)["roles"]["I01"]["status"], "revise"
                )
        data = example()
        data["rows"].pop("transfer-transition")
        self.assertEqual(
            loop.decision_report(data)["roles"]["I01"]["status"], "needs_transfer_case"
        )
        data["rows"]["transition"]["focused"]["I01"]["codex"]["wrong_labels"] = 1
        self.assertEqual(loop.decision_report(data)["roles"]["I01"]["status"], "revise")

    @patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
    @patch("nexusmith.specialists.Host.check")
    @patch("nexusmith.specialists.Host.structured")
    def test_drafted_role_retested_against_frozen_original_duties(self, host, check):
        role = "D03"
        self.report["scores"][role].update(
            critical=0,
            review_passes=7,
            scope=13,
            candidate=1,
            anchored_correct=8,
            accuracy=16,
            evidence=16,
            challenge=16,
        )
        original = catalogue()[role]
        case = loop.study.matrix.cases()["permissions"]
        truth = {q["text"]: q["expected"] for q in case["claims"]}
        generation = []

        def reply(prompt, schema, cancel):
            packet = decode(prompt.splitlines()[-1].encode())
            quote = {"ref": "M1", "quote": case["sources"]["M1"]}
            if "claims" in packet:
                generation.append(packet["remit"]["procedure"])
                return dict(
                    dict.fromkeys(loop.study.FIELDS, "Synthetic."),
                    checks={
                        k: dict(quote, relation=truth[v])
                        for k, v in packet["claims"].items()
                    },
                ), USAGE
            for entry in packet["entries"].values():
                self.assertEqual(entry["remit"]["procedure"], original["procedure"])
            return {
                k: dict(
                    quote,
                    **dict.fromkeys(RUBRIC, 2),
                    critical=False,
                    rationale="Synthetic.",
                )
                for k in packet["entries"]
            }, USAGE

        host.side_effect = reply
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "trial"
            options = {"roles": [role], "host": "codex", "folder": out}
            with self.assertRaisesRegex(Problem, "INVALID_CALL_BUDGET"):
                loop.cycle(self.report, **options, live=True, limit=9)
            check.assert_not_called()
            result = loop.cycle(self.report, **options, live=True, limit=10)
            self.assertEqual(result["new_run_calls"], 10)
            self.assertCountEqual(
                generation,
                [original["procedure"], result["proposed"][role]["procedure"]],
            )
            self.assertEqual(
                result["recommendation"]["status_counts"], {"needs_transfer_case": 1}
            )
            self.assertEqual(loop.cycle(self.report, **options), result)
            self.assertEqual(host.call_count, 10)
            self.assertEqual(catalogue()[role], original)
