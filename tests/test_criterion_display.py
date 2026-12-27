"""Check the observed comparison separately from the decision rule."""

import unittest
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from nexusmith.brief import ROOT, compute, decode
from nexusmith.render import criteria, deck, render


def bakery() -> dict:
    return decode((ROOT / "examples/bakery.json").read_bytes())


class CriterionDisplayTests(unittest.TestCase):
    def test_failed_payback_in_all_outputs_keeps_the_executable_rule(self) -> None:
        spec = bakery()
        spec["nodes"]["F-001"]["value"] = "10800000"
        report = compute(spec, {"E-002": 3, "AS-005": 2})
        files = render(spec, report, 3)
        title = "Downside payback target (Fail)"
        body = "25.95 months > 24 months (required <= 24 months)  [E-002@3 / AS-005@2]"

        plain = BytesIO()
        deck(plain, spec, report, visual=False)
        for source in (BytesIO(files["proposal.pptx"]), plain):
            slides = Presentation(source).slides
            texts = {
                shape.name: shape.text for slide in slides for shape in slide.shapes
            }
            self.assertEqual(texts["CR-002.title"], title)
            self.assertEqual(texts["CR-002"], body)
            self.assertEqual(
                texts["CR-001"], "16.22 months <= 24 months  [E-001@1 / AS-005@2]"
            )
        doc = Document(BytesIO(files["proposal.docx"]))
        self.assertIn(title + "\n" + body, [p.text for p in doc.paragraphs])
        for name in ("analysis.md", "qa.md"):
            self.assertIn(f"- {title}  \n  {body}", files[name].decode())

        sheet = load_workbook(BytesIO(files["estimate.xlsx"]))["Cost"]
        cells = {row[0].value: row[2] for row in sheet.iter_rows(min_row=2)}
        formula = f"={cells['E-002@3'].coordinate}<={cells['AS-005@2'].coordinate}"
        self.assertEqual(cells["CR-002@1"].value, formula)
        values = load_workbook(BytesIO(files["estimate.xlsx"]), data_only=True)["Cost"]
        self.assertIs(values[cells["CR-002@1"].coordinate].value, False)
        criterion = decode(files["ledger.json"])["entries"]["CR-002"]
        self.assertEqual(criterion["op"], "le")
        self.assertIs(criterion["exact"], False)

    def comparison(
        self, op: str, value: str | None, target: str | None, unit: str = "month"
    ) -> str:
        spec = bakery()
        spec["nodes"] = {
            "F-001": {
                "label": "Value",
                "unit": unit,
                "source": "Sample",
                "value": value,
            },
            "AS-001": {
                "label": "Target",
                "unit": unit,
                "source": "Policy",
                "value": target,
            },
            "CR-001": {
                "label": "Check",
                "unit": "verdict",
                "op": op,
                "inputs": ["F-001", "AS-001"],
            },
        }
        spec["metrics"] = ["F-001"]
        _, _, body = next(criteria(compute(spec)))
        return body.removesuffix("  [F-001@1 / AS-001@1]")

    def test_comparisons_at_and_either_side_of_the_boundary(self) -> None:
        for op, value, expected in (
            ("ge", "23", "23 months < 24 months (required >= 24 months)"),
            ("gt", "24", "24 months = 24 months (required > 24 months)"),
            ("lt", "24", "24 months = 24 months (required < 24 months)"),
            ("eq", "25", "25 months > 24 months (required = 24 months)"),
            ("eq", "23", "23 months < 24 months (required = 24 months)"),
            ("eq", "24", "24 months = 24 months"),
            ("ge", "24", "24 months >= 24 months"),
            ("le", "24", "24 months <= 24 months"),
        ):
            with self.subTest(op=op, value=value):
                self.assertEqual(self.comparison(op, value, "24"), expected)

    def test_unknown_operands_are_never_compared(self) -> None:
        self.assertEqual(
            self.comparison("lt", None, "24"),
            "Unverified (required < 24 months)",
        )
        self.assertEqual(
            self.comparison("ge", "24", None),
            "24 months (required >= an unverified target)",
        )

    def test_rounding_never_creates_a_false_comparison(self) -> None:
        for op, value, target, unit, expected in (
            ("le", "24.001", "24", "month", "24.00 months (required <= 24 months"),
            ("lt", "0.29999", "0.30", "ratio", "30.00% (required < 30.00%"),
            (
                "eq",
                "1000.001",
                "1000.002",
                "JPY",
                "1,000.00 JPY (required = 1,000.00 JPY",
            ),
        ):
            with self.subTest(op=op):
                self.assertEqual(
                    self.comparison(op, value, target, unit),
                    f"{expected}, assessed before rounding)",
                )
