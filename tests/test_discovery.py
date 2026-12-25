import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem, compute, decode
from nexusmith.discovery import ANALYSIS, CRITIQUE, compare, discover
from nexusmith.inspection import inspect
from nexusmith.render import render

FIXTURES = Path(__file__).parent / "fixtures"


class Script:
    name = model = "test"

    def check(self):
        pass

    def structured(self, prompt, schema, cancelled):
        if schema is CRITIQUE:
            return {"blockers": [], "findings": ["Quotes agree"], "dissent": ["Check exclusions"]}, {}
        if schema is not ANALYSIS:
            return {
                "selected": "F-003",
                "rationale": "Within cap",
                "basis": ["F-003", "F-004"],
                "support": "Consider plan C",
                "defer": "Reopen negotiations",
                "alternative": "Keep current coverage",
                "challenge": "Verify transition effort",
                "next_step": "Have procurement check terms",
                "flow": ["Plan", "Verify"],
            }, {}
        missing = "S002-2" not in prompt

        def amount(value, source):
            if not source:
                return {"value": "", "kind": "unknown", "citation": ""}
            return {"value": value, "citation": source, "kind": "fact"}

        def option(label, value, source):
            return {
                "name": label,
                "measure": amount(value, source),
                "benefit": "Continuity",
                "risk": "Cost",
                "ai": False,
                "scalar": False,
            }

        return {
            "title": "Renewal",
            "owner": "Director",
            "topics": ["finance"],
            "question": "Which plan fits?",
            "constraints": ["Same coverage"],
            "hypotheses": [
                {
                    "issue": "Price",
                    "cause": "Demand",
                    "supports": ["S001-6"],
                    "contrary": "Flat support volume",
                    "test": "Check tickets",
                }
            ],
            "gaps": [],
            "criterion": "Budget",
            "unit": "JPY",
            "period": "One year",
            "tax": "excluding",
            "direction": "le",
            "target": amount("550000", "S001-4"),
            "options": [
                option("Current", "600000", "S001-6"),
                option("B", "525000", None if missing else "S002-2"),
                option("C", "510000", None if missing else "S002-3"),
            ],
        }, {}


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args = Namespace(
            sources=[FIXTURES / "meeting.md"],
            research=[FIXTURES / "quotes.txt"],
            max_runs=4,
            out=Path(tmp.name) / "study",
        )

    def test_unstructured_to_reviewable_files(self):
        result = discover(self.args, Script())
        self.assertEqual(result["result"]["sessions"], 4)
        spec = decode((self.args.out / "brief.json").read_bytes())
        report = compute(spec)
        self.assertEqual([o["verdict"] for o in report["comparison"]], ["fail", "pass", "pass"])
        files = render(spec, report, 1)
        self.assertFalse(inspect(files, spec, report, 1))
        self.assertIn(b"Option comparison", files["analysis.md"])
        spec["nodes"]["F-004"]["value"] = "100000"
        self.assertEqual(compute(spec)["recommendation"], "Reopen negotiations")

    def test_gap_is_returned_to_owner(self):
        self.args.research = []
        response = discover(self.args, Script())
        self.assertEqual(response["issues"][0]["owner"], "Director")
        self.assertFalse((self.args.out / "brief.json").exists())

    def test_lowest_eligible_rule_records_the_reviewed_order(self):
        self.args.selection_rule = "lowest_eligible"
        self.assertEqual(discover(self.args, Script())["status"], "ok")
        spec = decode((self.args.out / "brief.json").read_bytes())
        self.assertEqual(spec["comparison"]["reviewed_ranking"]["eligible"], ["F-002", "F-003"])
        spec["nodes"]["F-002"]["value"] = "550001"
        self.assertEqual(compute(spec)["ranking"]["status"], "review")

    def test_discovery_holds_a_non_minimal_choice(self):
        class WrongBid(Script):
            def structured(self, prompt, schema, cancelled):
                reply, tokens = super().structured(prompt, schema, cancelled)
                if "selected" in reply:
                    reply["selected"] = "F-002"
                return reply, tokens

        self.args.selection_rule = "lowest_eligible"
        response = discover(self.args, WrongBid())
        self.assertEqual(response["issues"][0]["ranking"]["lowest"], ["F-003"])
        self.assertFalse((self.args.out / "brief.json").exists())

    def test_reference_and_budget(self):
        self.args.max_runs = 1
        result = discover(self.args, Script())
        self.assertEqual(result["result"]["sessions"], 1)
        self.assertTrue(result["issues"][0]["unresolved"])
        self.assertEqual(result["issues"][0]["owner"], "Director")

    def test_declared_conflict_or_denial_stops_before_acquisition(self):
        class Blocked(Script):
            def structured(self, *args):
                frame, tokens = super().structured(*args)
                frame["gaps"] = [
                    {"claim": "Quote", "owner": "Procurement", "question": "Can we use it?", "reason": reason}
                ]
                return frame, tokens

        base = self.args.out
        for reason in ("conflict", "permission"):
            with self.subTest(reason=reason):
                self.args.out = base / reason
                self.args.research = [base / "never-read.txt"]
                reply = discover(self.args, Blocked())
                self.assertEqual(reply["result"]["sessions"], 1)
                self.assertEqual(reply["issues"][0]["reason"], reason)
                self.assertEqual(reply["issues"][0]["owner"], "Procurement")
                self.assertFalse((self.args.out / "brief.json").exists())

    def test_unavailable_research_preserves_gaps_without_dispatch_or_fallback(self):
        base = self.args.out
        unavailable = base.parent / "private-quote.txt"
        link = base.parent / "unsafe.txt"
        link.symlink_to(FIXTURES / "quotes.txt")
        empty = base.parent / "empty.txt"
        empty.write_text("  \n")
        self.args.budget_yen, self.args.max_yen_per_run = 40, 10
        for target, reason in [(unavailable, "missing"), (link, "permission"), (empty, "empty")]:
            with self.subTest(reason=reason):
                self.args.out = base / reason
                self.args.research = [target, FIXTURES / "quotes.txt"]
                reply = discover(self.args, Script())
                self.assertEqual(reply["status"], "needs_input")
                self.assertEqual(reply["result"]["sessions"], 1)
                study = decode((self.args.out / "study.json").read_bytes())
                self.assertEqual(study["issues"], reply["issues"])
                issue = study["issues"][0]
                self.assertEqual((issue["reason"], issue["source"]), (reason, "S002"))
                self.assertEqual(issue["unresolved"], study["rounds"][0]["gaps"])
                self.assertEqual(issue["owner"], "Director")
                self.assertTrue(issue["question"])
                self.assertEqual(study["budget"]["reserved_yen"], 10)
                self.assertNotIn(target.name, str(study))
                self.assertNotIn("S002-2", study["documents"])
                self.assertFalse((self.args.out / "brief.json").exists())

    def test_permission_denied_on_initial_source_does_not_start_host(self):
        host = Script()
        with (
            patch("nexusmith.discovery.read_local", side_effect=PermissionError("private path")),
            patch.object(host, "check") as check,
        ):
            reply = discover(self.args, host)
        check.assert_not_called()
        issue = reply["issues"][0]
        self.assertEqual((issue["reason"], issue["source"]), ("permission", "S001"))
        self.assertTrue(issue["owner"] and issue["question"])
        self.assertEqual(reply["result"]["sessions"], 0)
        study = decode((self.args.out / "study.json").read_bytes())
        self.assertNotIn("private path", str(study))
        self.assertEqual(study["documents"], {})
        self.assertFalse((self.args.out / "brief.json").exists())

    def test_expense_and_review_limits(self):
        base = self.args.out
        for cap, runs, launches, code in [
            (0, 4, 0, "BUDGET_LIMIT"),
            (19, 4, 1, "BUDGET_LIMIT"),
            (39, 4, 2, "BUDGET_LIMIT"),
            (40, 3, 2, "RUN_LIMIT"),
            (40, 4, 4, None),
        ]:
            with self.subTest(cap=cap, runs=runs):
                self.args.out = base / f"{cap}-{runs}"
                self.args.budget_yen, self.args.max_yen_per_run, self.args.max_runs = cap, 10, runs
                reply = discover(self.args, Script())
                log = decode((self.args.out / "study.json").read_bytes())
                self.assertEqual(log["budget"]["reserved_yen"], launches * 10)
                self.assertEqual(len(log["runs"]), launches)
                self.assertEqual((self.args.out / "brief.json").exists(), code is None)
                if code:
                    issue = reply["issues"][0]
                    self.assertEqual(issue["code"], code)
                    self.assertTrue(issue["question"] and issue["owner"])
                    self.assertEqual(issue["pending"], ["Q01", "O01"] if launches == 2 else ["R01"])
        self.args.max_yen_per_run = None
        with self.assertRaisesRegex(Problem, "INVALID_BUDGET"):
            discover(self.args, Script())

    def test_reject_fabricated_number(self):
        class Bad(Script):
            def structured(self, *args):
                out, tokens = super().structured(*args)
                out["target"]["value"] = "50000"
                return out, tokens

        with self.assertRaisesRegex(Problem, "UNSUPPORTED_VALUE"):
            discover(self.args, Bad())

    def test_table_and_ocr_never_supply_an_unchecked_amount(self):
        frame, _ = Script().structured("S002-2", ANALYSIS, None)
        docs = {
            k: {"name": "terms.txt", "version": "1", "locator": "line-1", "text": v}
            for k, v in {
                "S001-6": "600000",
                "S001-4": "550000",
                "S002-2": "525000",
                "S002-3": "510000",
            }.items()
        }
        for locator, text, reason in [
            ("page-2/line-1", "C  510000  510100", "unverified_table"),
            ("page-2/ocr-1/box-1,2,3,4/confidence-37", "C 510000", "unverified_ocr"),
        ]:
            docs["S002-3"].update(name="quotes.pdf", locator=locator, text=text)
            nodes, outcomes, gaps = compare(frame, docs)
            self.assertNotIn("F-003", nodes)
            self.assertEqual(outcomes["F-003"], "unknown")
            self.assertEqual(gaps[0]["reason"], reason)
