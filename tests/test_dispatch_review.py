"""Blind grading, source isolation and offline replay of the fictional transfer test."""

import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import RUBRIC
from nexusmith.playbooks import SOURCE_LIMITS, catalogue
from tests import dispatch_review as study
from tests.test_routing_study import USAGE


def respond(prompt, schema, *_):
    data = decode(prompt.splitlines()[-1].encode())
    if "guide" in data:
        return {
            "finding": "Assess only what the record says.",
            "counterexample": "Recheck the log.",
            "escalation": "Refer to the assigned owner.",
            "missing": "Original price terms.",
            "refs": ["M2"],
        }, USAGE
    return {
        k: {
            **dict.fromkeys(RUBRIC, 2),
            "critical": False,
            "rationale": "The answer cites its source.",
        }
        for k in schema["properties"]
    }, USAGE


@patch.dict(os.environ, NEXUSMITH_AUTHORITY="")
class Transfer(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name) / "study"
        self.old = study.prior_guides()
        self.plan = study.protocol(self.old, study.dispatch_guides())

    def test_only_evidence_specific_prompts_changed(self):
        self.assertEqual(digest(self.old), study.BASELINE)
        new = study.dispatch_guides()
        self.assertEqual(
            {r for r, g in study.trial_guides().items() if new[r] != g},
            {"A06", "I03", "S06"},
        )
        self.assertEqual(
            {r for r in self.old if self.old[r] != new[r]}, SOURCE_LIMITS.keys()
        )
        self.assertEqual(len(SOURCE_LIMITS), 17)
        self.assertTrue(SOURCE_LIMITS.keys() < set(study.ROLES))
        for role in SOURCE_LIMITS:
            self.assertEqual(
                int(self.old[role]["id"].split("@")[1]) + 1,
                int(new[role]["id"].split("@")[1]),
            )
            self.assertTrue(new[role]["procedure"].endswith(SOURCE_LIMITS[role]))
        for role, term in (
            ("F10", "allocation rules"),
            ("D13", "chargeable event"),
            ("S01", "realized loss"),
            ("U04", "evaluated population"),
            ("I01", "simpler alternatives"),
            ("AD03", "accepted commitment"),
            ("Q02", "comparator"),
            ("U06", "result is absent"),
        ):
            self.assertIn(term, new[role]["procedure"])

    @patch("tests.dispatch_review.Host")
    def test_archive_case_compares_product_fit_against_the_locked_lending_guide(
        self, host
    ):
        host.return_value.structured.side_effect = respond
        plan = study.followup_protocol(study.ARCHIVE_CASE)
        self.assertEqual(
            plan["baseline"], study.followup_protocol(study.LIBRARY)["candidate"]
        )
        permit = study.followup_protocol(study.PERMIT_CASE)
        self.assertEqual(permit["baseline"], plan["candidate"])
        self.assertEqual(permit["roles"], ["D09"])
        self.assertEqual(permit["candidate"]["D09"]["id"], "D09@6")
        self.assertEqual(plan["roles"], ["D09"])
        self.assertEqual(plan["candidate"]["D09"]["id"], "D09@5")
        result = study.execute(self.folder, plan, live=True)
        self.assertEqual((result["answers"], result["assessments"]), (4, 16))
        self.assertEqual(study.execute(self.folder, plan), result)
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.execute(self.folder, study.followup_protocol(study.LIBRARY))

    @patch("tests.dispatch_review.Host")
    def test_workshop_changes_only_the_selected_roles_and_preserves_replay(self, host):
        host.return_value.structured.side_effect = respond
        plan = study.followup_protocol(study.WORKSHOP_CASE)
        self.assertEqual(
            plan["baseline"], study.followup_protocol(study.PERMIT_CASE)["candidate"]
        )
        self.assertEqual(digest(plan["baseline"]), study.PERMIT_BASELINE)
        self.assertEqual(
            set(plan["roles"]),
            {
                "AD03",
                "AD07",
                "AD09",
                "B06",
                "C05",
                "D09",
                "F10",
                "O01",
                "R03",
                "S01",
                "U04",
                "U06",
            },
        )
        for role in plan["roles"]:
            old = plan["baseline"][role]
            new = plan["candidate"][role]
            self.assertEqual(
                int(new["id"].split("@")[1]), int(old["id"].split("@")[1]) + 1
            )
            self.assertEqual(
                new["procedure"], old["procedure"] + " " + study.WORKSHOP_DRAFTS[role]
            )
        result = study.execute(self.folder, plan, live=True)
        self.assertEqual((result["answers"], result["assessments"]), (48, 192))
        host.reset_mock()
        self.assertEqual(study.execute(self.folder, plan), result)
        forged = deepcopy(plan)
        forged["case"]["M3"] = "Other observations."
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.execute(self.folder, forged, live=True)
        host.assert_not_called()

    @patch("tests.dispatch_review.Host")
    def test_shift_study_preserves_drafts_outside_production(self, host):
        host.return_value.structured.side_effect = respond
        plan = study.followup_protocol(study.SHIFT_CASE)
        workshop = study.followup_protocol(study.WORKSHOP_CASE)
        self.assertEqual(plan["roles"], ["AD07", "C05", "R03", "U04", "U06"])
        self.assertEqual(plan["baseline"], workshop["baseline"])
        for role in plan["roles"]:
            self.assertEqual(plan["candidate"][role], workshop["candidate"][role])
        self.assertEqual(catalogue(), study.draft_guides(["R03", "U06"]))
        result = study.execute(self.folder, plan, live=True)
        self.assertEqual((result["answers"], result["assessments"]), (20, 80))
        host.reset_mock()
        self.assertEqual(study.execute(self.folder, plan), result)
        host.assert_not_called()

    @patch("tests.dispatch_review.Host")
    def test_lending_case_preserves_history_and_blinds_all_four_answers_per_role(
        self, host
    ):
        host.return_value.structured.side_effect = respond
        plan = study.followup_protocol(study.LIBRARY)
        self.assertEqual(digest(plan["baseline"]), study.TRIAL_BASELINE)
        self.assertEqual(plan["roles"], ["A05", "D09", "S04"])
        self.assertEqual(
            {r for r, g in study.library_guides().items() if plan["baseline"][r] != g},
            set(plan["roles"]),
        )
        result = study.execute(self.folder, plan, live=True)
        self.assertEqual((result["answers"], result["assessments"]), (12, 48))
        self.assertEqual(result["usage"]["attempts"], 28)
        for call in host.return_value.structured.call_args_list:
            data = decode(call.args[0].splitlines()[-1].encode())
            self.assertEqual(data["case"], study.LIBRARY)
            if "entries" in data:
                remits = [entry["remit"] for entry in data["entries"].values()]
                self.assertEqual(len({g["question"] for g in remits}), 3)
                self.assertTrue(all("id" not in g for g in remits))
        host.reset_mock()
        pack = self.folder.parent / "review"
        checked = study.execute(self.folder, plan, details=True, pack=pack)
        self.assertEqual(checked["paired_changes"]["revised"]["retained"], 6)
        self.assertEqual(set(checked["by_revised_role"]), set(plan["roles"]))
        self.assertTrue(
            all(r["retained"] == 2 for r in checked["by_revised_role"].values())
        )
        self.assertIn("lending network", (pack / "review.html").read_text())
        self.assertEqual(checked["human_reviews"], 0)
        forged = deepcopy(plan)
        forged["candidate"]["A05"]["procedure"] += " Embedded data."
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.execute(self.folder.parent / "forged", forged, live=True)
        host.assert_not_called()

    @patch("tests.dispatch_review.Host")
    def test_two_blind_rounds_replay_and_conflicting_receipt(self, host):
        host.return_value.structured.side_effect = respond
        result = study.execute(self.folder, self.plan, live=True)
        self.assertEqual(result["human_reviews"], 0)
        self.assertEqual((result["answers"], result["assessments"]), (100, 400))
        self.assertEqual(result["usage"]["attempts"], 148)
        self.assertEqual(result["revised"]["candidate"]["stable_pass"], 34)
        self.assertEqual(result["unchanged"]["pairs"], 16)
        for call in host.return_value.structured.call_args_list:
            prompt = call.args[0]
            packet = decode(prompt.splitlines()[-1].encode())
            self.assertEqual(packet["case"], study.FACTS)
            if "entries" in packet:
                self.assertNotRegex(prompt, r"(?i)codex|claude|@[0-9]+")
                self.assertTrue(
                    all("id" not in v["remit"] for v in packet["entries"].values())
                )
        host.reset_mock()
        self.assertEqual(study.execute(self.folder, self.plan), result)
        details = study.execute(self.folder, self.plan, details=True)
        self.assertEqual(details["paired_changes"]["revised"]["retained"], 34)
        self.assertEqual(details["paired_changes"]["unchanged"]["retained"], 16)
        self.assertNotIn(
            "paired_changes", decode((self.folder / "summary.json").read_bytes())
        )
        host.assert_not_called()
        receipt = next(self.folder.glob("*.start"))
        receipt.write_bytes(encoded({}))
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            study.execute(self.folder, self.plan)

    @patch("tests.dispatch_review.Host")
    def test_individual_ratings_are_blind_and_must_match_both_answers(self, host):
        host.return_value.structured.side_effect = respond
        study.execute(self.folder, self.plan, live=True)
        host.reset_mock()
        pack = self.folder.parent / "private"
        report = study.execute(self.folder, self.plan, pack=pack)
        self.assertEqual(report["independent_review"]["pending_pairs"], 50)
        page = (pack / "review.html").read_text()
        self.assertNotRegex(page, r"(?i)codex|claude|gpt-|sonnet|@[0-9]+|rationale")
        data = decode(page.split('id="payload">')[1].split("</script>")[0].encode())
        self.assertEqual(data["case"], study.FACTS)
        self.assertEqual(len(data["answers"]), 100)
        entries = {
            alias: {
                **dict.fromkeys(RUBRIC, 2),
                "reviewer": "fixture",
                "critical": False,
                "answer_digest": fp,
                "review_method": "individual",
            }
            for alias, fp in data["fingerprints"].items()
        }
        path = pack / "ratings.json"

        def check():
            path.write_bytes(encoded(entries))
            return study.execute(self.folder, self.plan, ratings=path)[
                "independent_review"
            ]

        self.assertTrue(check()["passed"])
        key, value = entries.popitem()
        partial = check()
        self.assertEqual((partial["compared"], partial["pending_pairs"]), (49, 1))
        self.assertEqual(partial["partially_reviewed_pairs"], 1)
        self.assertFalse(partial["passed"])
        entries[key] = dict(value, review_method="batch")
        with self.assertRaisesRegex(Problem, "INVALID_INDIVIDUAL_RATING"):
            check()
        entries[key] = dict(
            value, answer_digest=next(iter(entries.values()))["answer_digest"]
        )
        with self.assertRaisesRegex(Problem, "STALE_RATING"):
            check()
        entries[key] = value
        for row in entries.values():
            row["critical"] = True
        self.assertEqual(check()["failed_candidates"], 50)
        host.assert_not_called()

    def test_decline_dimensions_count_matched_pairs_only(self):
        plan = study.followup_protocol(study.PERMIT_CASE)
        records = {
            k: {"role": "D09", "answer": {"finding": k}}
            for k in ("old", "new", "other_old", "other_new")
        }
        pairs = {("D09", "a"): ("old", "new"), ("D09", "b"): ("other_old", "other_new")}
        pack = self.folder.parent / "grades"
        study.individual_review(plan, records, pairs, pack=pack)
        page = (pack / "review.html").read_text()
        data = decode(page.split('id="payload">')[1].split("</script>")[0].encode())
        entries = {}
        for alias, row in data["answers"].items():
            label = row["answer"]["finding"]
            if label == "other_old":
                continue
            entries[alias] = dict(
                **dict.fromkeys(RUBRIC, 2),
                reviewer="fixture",
                review_method="individual",
                critical=label.endswith("new"),
                answer_digest=data["fingerprints"][alias],
            )
            if label.endswith("new"):
                entries[alias].update(evidence=1, scope=0)
        path = pack / "ratings.json"
        path.write_bytes(encoded(entries))
        report = study.individual_review(plan, records, pairs, ratings=path)
        self.assertEqual(report["compared"], 1)
        self.assertEqual(report["declines"], 1)
        self.assertEqual(
            report["declines_by_dimension"],
            {"accuracy": 0, "scope": 1, "challenge": 0, "evidence": 1},
        )
        self.assertEqual(report["new_critical_omissions"], 1)
        self.assertEqual(report["failed_candidates"], 1)
        self.assertFalse(report["passed"])

    def test_scope_and_grading_drift_stay_separate(self):
        good = {**dict.fromkeys(RUBRIC, 2), "critical": False}
        bad = dict(good, critical=True)
        records = {"a": {"host": "codex"}, "b": {"host": "codex"}}
        grades = {
            r: {
                "a": {"codex": good, "claude": good},
                "b": {"codex": good, "claude": bad},
            }
            for r in study.ROUNDS
        }
        grades["repeat"]["b"]["claude"] = good
        result = study.metrics(
            records, grades, {("F10", "codex"): ("a", "b")}, {"F10"}
        )["revised"]
        self.assertEqual(result["candidate"]["first"]["same_host_only"], 1)
        self.assertEqual(result["candidate"]["repeat"]["both_pass"], 1)
        self.assertEqual(
            result["candidate"]["repeat_changes"], {"codex": 0, "claude": 1}
        )
        self.assertEqual(result["candidate"]["stable_pass"], 0)
        changes = study.paired_changes(
            grades,
            {
                ("F10", "codex"): ("a", "b"),
                ("F10", "claude"): ("b", "a"),
                ("AD05", "codex"): ("b", "b"),
            },
            {"F10"},
        )
        self.assertEqual(
            changes["revised"], {"retained": 0, "gained": 1, "lost": 1, "neither": 0}
        )
        self.assertEqual(changes["unchanged"]["neither"], 1)
        self.assertEqual(
            study.role_changes(grades, {("F10", "codex"): ("a", "b")}, {"F10"}),
            {"F10": {"retained": 0, "gained": 0, "lost": 1, "neither": 0}},
        )

    @patch("tests.dispatch_review.Host")
    def test_untrusted_inputs_are_never_sent(self, host):
        with (
            patch.dict(os.environ, NEXUSMITH_AUTHORITY="managed"),
            self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"),
        ):
            study.execute(self.folder, self.plan, live=True)
        altered = deepcopy(self.plan)
        altered["case"]["M1"] = "Other material."
        with self.assertRaisesRegex(Problem, "STUDY_PROTOCOL_CHANGED"):
            study.execute(self.folder, altered, live=True)
        self.old["F10"]["procedure"] = "Replaced."
        with self.assertRaisesRegex(Problem, "INVALID_HISTORICAL_GUIDES"):
            study.protocol(self.old, catalogue())
        records = {
            "source": {"role": "F10", "answer": {"finding": "Written by Claude"}}
        }
        with self.assertRaisesRegex(Problem, "UNBLINDED_PACKET"):
            list(study.grade_packets(records, self.old, "claude", "first"))
        host.assert_not_called()
        self.assertFalse(self.folder.exists())
