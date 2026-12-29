"""Invoice coverage is based only on recorded, distinct, fictional benchmark launches."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.evaluation import CASE, assignment, assignment_prompt
from nexusmith.playbooks import catalogue
from nexusmith.specialists import Host
from tests.test_operations import command

ANSWER = {
    "finding": "Check the baseline.", "refs": ["F-001"], "counterexample": "Retry.",
    "missing": "Fees.", "escalation": "Ask the project owner.",
}


class EvidenceGuides(unittest.TestCase):
    def test_revised_checks_are_in_both_the_catalogue_and_the_benchmark(self):
        expected = {
            "A03": "mandatory boundaries", "A04": "undocumented dataset splits",
            "A06": "billing scope", "A07": "settlement and recovery",
            "AD01": "who requested", "AD02": "missing acknowledgement",
            "AD06": "authorized decision owner", "AD07": "operation IDs",
            "AD08": "remediation owner", "B01": "demonstrated capacity",
            "B03": "valid denominator", "B04": "cash spending actually avoided",
            "B07": "binding promise", "D03": "observed path", "D07": "successful retry pricing",
            "F02": "stated context", "F10": "actual payouts", "I01": "failed-attempt",
            "I02": "before live dual operation", "I05": "before any live exposure",
            "I06": "exactly once", "Q02": "target measures", "Q04": "settlement evidence",
            "R02": "possible selection bias", "S02": "unique cases",
            "T05": "successful retry", "U02": "participated", "U03": "affected users",
        }
        guides = catalogue()
        for role, check in expected.items():
            with self.subTest(role=role):
                guide, prompt = assignment(role)
                self.assertEqual(guide, guides[role])
                versions = {
                    3: "A04 A05 AD03 AD06 B01 D04 D07 D12 F02 F10 I02 Q04 R02 U02 U03",
                    4: "A03 AD01 AD02 AD07 AD08 D03 D11 D13 I05 T05",
                    5: "B07 D05 I06 Q02 S06",
                    6: "A06 B03 B04",
                    7: "I01",
                }
                expected_version = next((n for n, ids in versions.items() if role in ids.split()), 2)
                self.assertEqual(guide["id"], f"{role}@{expected_version}")
                self.assertIn(check, guide["check"])
                self.assertIn(check, prompt)
        self.assertIn("counsel", guides["B07"]["referral"])
        self.assertEqual(guides["A01"]["id"], "A01@3")

    def test_evidence_boundaries_reach_the_revised_assignments(self):
        from nexusmith.playbooks import EVIDENCE_REVISIONS

        expected = {
            "AD06": (3, "sample membership"), "B07": (5, "completed work"),
            "D01": (7, "individual measurements"), "D08": (5, "supplied excerpt"),
            "D03": (4, "arrivals from completions"),
            **dict.fromkeys(("A01", "F04", "F05"), (3, "bundled")),
        }
        self.assertEqual(EVIDENCE_REVISIONS.keys(), expected.keys())
        self.assertIn("3,000 characters", assignment("D01")[1])
        self.assertIn("each metric separately", assignment("D01")[1])
        self.assertIn("each alternative independently", assignment("D01")[1])
        self.assertIn("prerequisite is shared", assignment("D01")[1])
        self.assertIn("zero effects for an ineligible request", assignment("D08")[1])
        self.assertIn("one per authorized operation", assignment("D08")[1])
        for role in ("B07", "D08"):
            self.assertIn("sample membership", assignment(role)[1])
        for role, (revision, phrase) in expected.items():
            with self.subTest(role=role):
                guide, prompt = assignment(role)
                self.assertEqual(guide["id"], f"{role}@{revision}")
                self.assertIn(phrase, guide["procedure"])
                self.assertIn(phrase, prompt)
                if role in {"D03", "A01", "F04", "F05", "B07"}:
                    self.assertIn("successful retries", prompt)

    def test_role_specific_checks_limit_unverified_inferences(self):
        for role, check in {
            "C01": "authorized decision maker", "I04": "Before any live", "I07": "Before any live",
            "Q02": "zero effects", "F01": "conditional capacity", "F08": "on-call coverage",
            "I06": "sample membership", "Q01": "successful retries", "U05": "observed user friction",
            "A06": "rejected or abstained", "R03": "invalidation scope", "U07": "editable example",
            "AD04": "branch and commit", "D13": "authenticity", "F07": "latency target",
        }.items():
            self.assertIn(check, assignment(role)[1])

    def test_checks_are_bounded_to_the_intended_roles(self):
        from nexusmith.playbooks import (
            DOMAIN_CHECKS,
            FOLLOW_UP,
            PRICE_CHECKS,
            SAMPLE_SCOPE,
        )

        guides = catalogue()
        updated = DOMAIN_CHECKS.keys() | FOLLOW_UP.keys() | PRICE_CHECKS
        self.assertEqual(len(updated), 65)
        self.assertEqual(set(FOLLOW_UP) & (DOMAIN_CHECKS.keys() | PRICE_CHECKS), {"Q01", "U05"})
        for role in updated:
            guide = guides[role]
            self.assertEqual((guide["procedure"] + " " + guide["check"]).count(SAMPLE_SCOPE), 1)
        self.assertEqual(guides["Q01"]["id"], "Q01@3")
        self.assertEqual(guides["U05"]["id"], "U05@3")
        self.assertEqual(guides["B04"]["id"], "B04@6")

    def test_acceptance_and_isolation_are_distinct_from_build_success(self):
        for role, rule in (("A06", "tested revision and source"), ("S06", "green build alone"),
                           ("I03", "live writes, dispatch and notifications")):
            with self.subTest(role=role):
                guide, prompt = assignment(role)
                self.assertIn(rule, guide["procedure"])
                self.assertIn(rule, prompt)

    def test_investment_milestones_do_not_assume_retry_pricing(self):
        guide, prompt = assignment("I01")
        self.assertEqual(guide["id"], "I01@7")
        for rule in ("retry may qualify", "attempt charges as unknown", "cost owner at each milestone"):
            self.assertIn(rule, prompt)

    def test_disputed_claims_require_bounded_evidence(self):
        for role in ("A06", "AD07", "B01", "B03", "B04", "F02", "Q02", "T05"):
            self.assertIn("sample membership", assignment(role)[1])
        for role in ("Q02", "AD08", "B03", "B04"):
            self.assertIn("remediation unknown", assignment(role)[1])
        for role, check in {
            "AD01": "decision authority separately",
            "B03": "as hypotheses unless confirmed",
            "B04": "multiple events per request",
        }.items():
            self.assertIn(check, assignment(role)[1])
        self.assertIn("nonnegative volumes", assignment("B04")[1])
        self.assertIn("(C - I) / I", assignment("B04")[1])

    def test_limited_observations_cannot_prove_universal_outcomes(self):
        from nexusmith.playbooks import LIVE_ENTRY, LIVE_ENTRY_ROLES

        guides = catalogue()
        self.assertEqual(
            {role for role, g in guides.items() if LIVE_ENTRY in g["procedure"]},
            LIVE_ENTRY_ROLES,
        )
        for role in LIVE_ENTRY_ROLES:
            prompt = assignment(role)[1]
            self.assertIn("Finite tests cannot guarantee all failure paths", prompt)
            self.assertIn("zero for ineligible requests", prompt)
            self.assertIn("a stop condition", prompt)
            self.assertNotIn("tests proving exactly", prompt)
        for role, detail in {
            "D01": "owner and pass criterion for every stage",
            "D05": "unverified without settlement receipts",
            "D10": "index locator and check date",
            "S06": "zero effects for an ineligible request",
        }.items():
            prompt = assignment(role)[1]
            self.assertIn(detail, prompt)
            self.assertEqual(prompt.count("sample membership"), 1)
        for role in ("D05", "D10"):
            self.assertIn("neither proves nor disproves once-only settlement", assignment(role)[1])
        for check in ("maturity assessment and staged roadmap", "a single-store baseline",
                      "lose the acknowledgement", "retry and reconcile against settlement"):
            self.assertIn(check, assignment("D01")[1])

    def test_live_entry_requires_prevention_before_any_side_effect(self):
        for role in ("I01", "I06"):
            procedure = assignment(role)[0]["procedure"]
            self.assertLess(procedure.index("Before any live"), procedure.index("independent retry tests"))
            self.assertIn("exactly one effect", procedure)
            self.assertIn("signed release and demonstrated rollback", procedure)
        self.assertIn("unreported dataset splits", assignment("A03")[0]["procedure"])
        self.assertIn("successful retry", assignment("A06")[0]["procedure"])
        self.assertIn("corrected release", assignment("AD02")[0]["procedure"])


class BenchmarkCosts(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = self.root / "results.json"
        self.first = self.root / "first.json"
        self.second = self.root / "second.json"
        self.grade = self.root / "grade.json"
        guide, prompt = assignment("B04")
        self.current = {
            "id": "new", "role": "B04", "guide": guide["id"], "host": "codex", "model": "same",
            "case": digest(CASE), "prompt": digest(prompt), "answer": ANSWER, "seconds": 2,
        }
        self.old = dict(self.current, id="old", guide="B04@1", prompt=digest("Previous guide"))
        self.report.write_bytes(encoded({"benchmark_trials": [self.old, self.current]}))
        self.first.write_bytes(encoded({"old": {"yen": 10, "source": "Private invoice A, line 1"}}))
        self.second.write_bytes(encoded({"new": {"yen": 0, "source": "Private invoice B, line 2"}}))
        self.scores = {
            "reviewer": "reviewer", "critical": False, "accuracy": 2, "evidence": 2, "scope": 2,
            "challenge": 2,
        }

    def test_price_scenario_is_disjoint_from_billing_and_scoring(self):
        prices = self.root / "estimate.json"
        data = {"basis": "Private rate assumptions", "estimated_yen": {"new": "0.000000000007"}}
        prices.write_bytes(encoded(data))
        args = ("scorecard", self.report, "--bills", self.first)
        original = command(*args)
        self.assertNotIn("api_estimate", original)
        partial = command(*args, "--estimates", prices)
        self.assertEqual(partial["api_estimate"], {"estimated": 1, "missing": 1, "estimated_total_yen": None})
        self.assertIsNone(partial["invoice_total_yen"])
        self.assertEqual(partial["billing"]["current"]["api_estimate"]["estimated_total_yen"], "0.000000000007")
        self.assertIsNone(partial["billing"]["historical"]["api_estimate"]["estimated_total_yen"])
        data["estimated_yen"]["old"] = "999999999999.999999999999"
        prices.write_bytes(encoded(data))
        full = command(*args, "--estimates", prices)
        self.assertEqual(full["api_estimate"]["estimated_total_yen"], "1000000000000.000000000006")
        self.assertNotIn(data["basis"], str(full))
        for field in ("billed", "missing_invoices", "invoice_total_yen", "passed", "rated", "regressions"):
            self.assertEqual(full[field], original[field])
        self.assertTrue(all(g["api_estimate"]["missing"] == 0 for g in full["comparisons"]))
        paid = command(*args, "--estimates", prices, "--bills", self.second)
        self.assertEqual(paid["invoice_total_yen"], 10)
        self.assertEqual(paid["api_estimate"], full["api_estimate"])

    def test_bad_estimates_and_invoices_cannot_substitute_for_each_other(self):
        prices = self.root / "estimate.json"
        for amount in (-1, 0, True, 1.25, None, "-2", "nan", "1.2e2", "1.0000000000001", "1,000", " 1"):
            prices.write_bytes(encoded({"basis": "Assumption", "estimated_yen": {"new": amount}}))
            with self.subTest(amount=amount), self.assertRaisesRegex(Problem, "INVALID_ESTIMATE"):
                command("scorecard", self.report, "--estimates", prices)
        with self.assertRaisesRegex(Problem, "INVALID_ESTIMATE"):
            command("scorecard", self.report, "--estimates", self.first)
        prices.write_bytes(encoded({"basis": "Test rate", "estimated_yen": {"other": "0"}}))
        with self.assertRaisesRegex(Problem, "UNKNOWN_ATTEMPT"):
            command("scorecard", self.report, "--estimates", prices, "--review-pack", self.root / "pack")
        self.assertFalse((self.root / "pack").exists())
        with self.assertRaisesRegex(Problem, "INVALID_BILL"):
            command("scorecard", self.report, "--bills", prices)

    def test_historical_pack_uses_verified_previous_guide_and_separate_scores(self):
        path = self.root / "previous.json"
        pack = self.root / "review"
        archived = dict(assignment("B04")[0], id="B04@1", check="Verify previous assumptions.")
        path.write_bytes(encoded({"B04": archived}))
        self.old.update(prompt=digest(assignment_prompt(archived)), answer=dict(ANSWER, model="private"))
        self.report.write_bytes(encoded({"benchmark_trials": [self.old, self.current]}))
        args = ("scorecard", self.report, "--historical-guides", path, "--review-pack", pack)
        initial = command(*args, "--pending-only")
        self.assertEqual(initial["pending_reviews"], 1)
        self.assertEqual(initial["regression_comparisons"], 0)
        sheet = decode((pack / "ratings.json").read_bytes())
        self.assertEqual(list(sheet), ["old"])
        self.assertEqual(sheet["old"]["answer_digest"], digest(self.old))
        packet = decode((pack / "answers.json").read_bytes())
        self.assertEqual(packet["answers"]["old"]["answer"], ANSWER)
        self.assertEqual(list(packet["guides"]), ["B04"])
        self.assertEqual(packet["guides"]["B04"]["check"], archived["check"])
        self.assertEqual(packet["guides"]["B04"]["procedure"], archived["procedure"])
        self.assertNotIn("model", packet["guides"]["B04"])
        page = (pack / "review.html").read_text()
        self.assertIn(archived["check"], page)
        self.assertNotIn('"model":', page)
        self.assertNotIn('"host":', page)
        self.assertNotIn(self.current["guide"], page)
        self.grade.write_bytes(encoded({"old": dict(sheet["old"], **self.scores)}))
        with self.assertRaisesRegex(Problem, "NO_PENDING_TRIALS"):
            command(*args[:-1], self.root / "empty", "--pending-only", "--ratings", self.grade)
        self.assertFalse((self.root / "empty").exists())
        result = command("scorecard", self.report, "--ratings", self.grade)
        self.assertEqual(result["pending_reviews"], 1)
        self.assertEqual(result["regression_comparisons"], 0)
        sheet["old"].update(self.scores)
        sheet["new"] = dict(self.scores, evidence=1)
        self.grade.write_bytes(encoded(sheet))
        paired = command("scorecard", self.report, "--ratings", self.grade)
        self.assertEqual(paired["regression_comparisons"], 1)
        self.assertEqual(paired["regressions"][0]["criterion"], "evidence")

    def test_historical_pack_rejects_wrong_guidance_and_filters_before_writing(self):
        path = self.root / "previous.json"
        pack = self.root / "review"
        args = ("scorecard", self.report, "--historical-guides", path)
        with self.assertRaisesRegex(Problem, "REVIEW_PACK_REQUIRED"):
            command(*args)
        with self.assertRaisesRegex(Problem, "CONFLICTING_FILTERS"):
            command(*args, "--review-pack", pack, "--attention-only")
        guide = assignment("B04")[0]
        for doc, code in (
            ([], "INVALID_HISTORICAL_GUIDES"),
            ({"B04": guide}, "HISTORICAL_GUIDE_MISMATCH"),
            ({"B04": dict(guide, id="B04@1")}, "TRIAL_PROMPT_MISMATCH"),
        ):
            path.write_bytes(encoded(doc))
            with self.assertRaisesRegex(Problem, code):
                command(*args, "--review-pack", pack)
            self.assertFalse(pack.exists())

    def test_separate_invoices_preserve_history_without_reusing_old_grades(self):
        self.grade.write_bytes(encoded({"old": dict(self.scores, yen=10)}))
        args = ("scorecard", self.report, "--ratings", self.grade)
        partial = command(*args, "--bills", self.second)
        self.assertEqual(partial["billing"]["current"]["invoice_total_yen"], 0)
        self.assertIsNone(partial["billing"]["historical"]["invoice_total_yen"])
        self.assertIsNone(partial["comparisons"][0]["yen"])
        self.assertEqual(partial["billing"]["missing"], ["old"])
        self.assertIsNone(partial["invoice_total_yen"])
        result = command(*args, "--bills", self.first, "--bills", self.second, "--bills", self.first)
        self.assertEqual(result["billed"], 2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["invoice_total_yen"], 10)
        self.assertNotIn("Private invoice", str(result))
        self.assertEqual(result["roles"]["B04"]["pending_reviews"], ["new"])
        self.assertNotIn("B04", result["passed"])
        self.grade.write_bytes(encoded({"old": self.scores, "new": dict(self.scores, evidence=1)}))
        self.assertEqual(command(*args)["regressions"][0]["criterion"], "evidence")

    def test_invoice_conflicts_invalid_values_and_unknown_attempts_stop_reconciliation(self):
        for key, yen, source, expected in (
            ("old", 9, "Private invoice A, line 1", "BILL_CONFLICT"),
            ("old", 10, "Different line", "BILL_CONFLICT"),
            ("new", 10, " private INVOICE A,  line 1 ", "DUPLICATE_INVOICE_LINE"),
            ("new", True, "other", "INVALID_BILL"),
            ("new", -1, "other", "INVALID_BILL"),
            ("new", 1.0, "other", "INVALID_BILL"),
            ("new", 0, "", "INVALID_BILL"),
            ("missing", 50, "other", "UNKNOWN_TRIAL"),
        ):
            with self.subTest(key=key, yen=yen, source=source):
                self.second.write_bytes(encoded({key: {"yen": yen, "source": source}}))
                with self.assertRaisesRegex(Problem, expected):
                    command("scorecard", self.report, "--bills", self.first, "--bills", self.second)

    def test_retry_after_failed_attempt_preserves_both_charges_and_only_one_answer(self):
        out = self.root / "campaign"
        cmd = ("benchmark-suite", "--host", "codex", "--model", "fixture",
               "--roles", "B04", "--max-runs", 1, "--out", out)
        with (
            patch.object(Host, "check"),
            patch.object(Host, "structured", side_effect=[Problem("HOST_FAILED"), (ANSWER, {})]) as calls,
        ):
            self.assertEqual(command(*cmd)["remaining"], 1)
            incomplete = command("scorecard", out)
            failed = incomplete["billing"]["without_answer"][0]
            self.assertEqual(incomplete["attempts"], 1)
            self.assertEqual(incomplete["sessions"], 0)
            self.assertNotIn("B04", incomplete["passed"])
            self.assertEqual(command(*cmd, "--resume")["remaining"], 0)
            self.assertEqual(command(*cmd, "--resume")["launched"], 0)
            self.assertEqual(calls.call_count, 2)
        trial = out / "B04-1" / "trial-1.json"
        successful = decode(trial.read_bytes())["trial"]
        self.assertNotEqual(failed, successful["id"])
        self.second.write_bytes(encoded({successful["id"]: {"yen": 20, "source": "B"}}))
        form = self.root / "missing.json"
        partial = command("scorecard", out, "--bills", self.second, "--bill-template", form)
        self.assertEqual(list(decode(form.read_bytes())), [failed])
        self.assertEqual(partial["comparisons"][0]["attempts"], 2)
        self.assertIsNone(partial["comparisons"][0]["yen"])
        self.first.write_bytes(encoded({failed: {"yen": 11, "source": "A"}}))
        result = command("scorecard", out, "--bills", self.first, "--bills", self.second)
        self.assertEqual(result["invoice_total_yen"], 31)
        self.assertEqual(result["comparisons"][0]["yen"], 31)
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["rated"], 0)
        self.assertEqual(result["billing"]["without_answer"], [failed])
        self.assertFalse(result["billing"]["without_launch_record"])
        trial.write_bytes(encoded({"trial": dict(successful, model="replacement")}))
        with self.assertRaisesRegex(Problem, "ATTEMPT_CONFLICT"):
            command("scorecard", out)
