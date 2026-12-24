from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from nexusmith.brief import compute, decode, Problem
from nexusmith.discovery import discover, ANALYSIS, CRITIQUE
from nexusmith.inspection import inspect
from nexusmith.render import render

FIXTURES = Path(__file__).parent / "fixtures"


class Script:
    name = model = "test"

    def check(self):
        pass

    def structured(self, prompt, schema, cancelled):
        if schema is CRITIQUE:
            return dict(blockers=[], findings=["Quotes agree"], dissent=["Check exclusions"]), {}
        if schema is not ANALYSIS:
            return dict(
                selected="F-003",
                rationale="Within cap",
                basis=["F-003", "F-004"],
                support="Consider plan C",
                defer="Reopen negotiations",
                alternative="Keep current coverage",
                challenge="Verify transition effort",
                next_step="Have procurement check terms",
                flow=["Plan", "Verify"],
            ), {}
        missing = "S002-2" not in prompt

        def amount(value, source):
            if not source:
                return dict(value="", kind="unknown", citation="")
            return dict(value=value, citation=source, kind="fact")

        def option(label, value, source):
            return dict(
                name=label,
                measure=amount(value, source),
                benefit="Continuity",
                risk="Cost",
                ai=False,
                scalar=False,
            )

        return dict(
            title="Renewal",
            owner="Director",
            topics=["finance"],
            question="Which plan fits?",
            constraints=["Same coverage"],
            hypotheses=[
                dict(
                    issue="Price",
                    cause="Demand",
                    supports=["S001-6"],
                    contrary="Flat support volume",
                    test="Check tickets",
                )
            ],
            gaps=[],
            criterion="Budget",
            unit="JPY",
            period="One year",
            tax="excluding",
            direction="le",
            target=amount("550000", "S001-4"),
            options=[
                option("Current", "600000", "S001-6"),
                option("B", "525000", None if missing else "S002-2"),
                option("C", "510000", None if missing else "S002-3"),
            ],
        ), {}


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

    def test_reference_and_budget(self):
        self.args.max_runs = 1
        self.assertEqual(discover(self.args, Script())["result"]["sessions"], 1)

    def test_reject_fabricated_number(self):
        class Bad(Script):
            def structured(self, *args):
                out, tokens = super().structured(*args)
                out["target"]["value"] = "50000"
                return out, tokens

        with self.assertRaisesRegex(Problem, "UNSUPPORTED_VALUE"):
            discover(self.args, Bad())
