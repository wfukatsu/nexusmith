"""The decision summary distinguishes a gap from each underlying figure."""

import json
import unittest
from io import BytesIO

from pptx import Presentation

from nexusmith.brief import ROOT, compute, decode
from nexusmith.refresh import office_text
from nexusmith.render import deck
from nexusmith.visuals import difference, graphics


def summary(book):
    return {name.removeprefix("visual.page-1."): shape for name, (page, shape) in graphics(book).items()
            if page == 1}


def renewal():
    return decode((ROOT.parent / "reports/implementation-20261225/brief.json").read_bytes())


class SummaryDifference(unittest.TestCase):
    def test_offer_refresh_shows_the_new_costs_and_preserves_signed_bindings(self):
        spec = renewal()
        before, after = BytesIO(), BytesIO()
        deck(before, spec, compute(spec))
        spec["nodes"]["F-003"]["value"] = "515000"
        report = compute(spec, {"F-003": 2, "CR-001": 2})
        deck(after, spec, report)
        fresh, changed = office_text("proposal.pptx", before.getvalue(), before.getvalue(), after.getvalue())
        marks = summary(Presentation(BytesIO(fresh)))
        self.assertEqual(marks["difference"].text, "Plan C costs 10,000 JPY less")
        self.assertEqual(marks["operands"].text.splitlines(), ["Plan C   515,000 JPY", "Plan B   525,000 JPY"])
        self.assertEqual(marks["tax"].text, "Excluding tax")
        for shape in marks.values():
            self.assertIn(shape.name, changed)
            metadata = json.loads(shape._element.nvSpPr.cNvPr.get("descr"))
            expected = ["CR-001@2"] if metadata["kind"] == "criteria-count" else ["F-002@1", "F-003@2"]
            self.assertEqual([row["ref"] for row in metadata["basis"]], expected)

    def test_failed_criterion_shows_payback_and_target_separately(self):
        spec = decode((ROOT / "examples/bakery.json").read_bytes())
        spec["nodes"]["AS-002"]["value"] = "0.25"
        report = compute(spec)
        marks = summary(deck(None, spec, report))
        self.assertEqual(marks["difference"].text, "1.95 months over target")
        self.assertEqual(marks["operands"].text.splitlines(),
                         ["Downside payback   25.95 months", "Payback target   24 months"])
        self.assertNotIn("tax", marks)

    def test_direction_follows_the_values_even_for_a_minimum_or_a_strict_test(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["nodes"]["CR-001"]["op"] = "gt"
        for target, expected in [("625000000", "25,000,000 JPY under target"),
                                 ("600000000", "No difference"),
                                 ("575000000", "25,000,000 JPY over target")]:
            with self.subTest(target=target):
                spec["nodes"]["F-013"]["value"] = target
                marks = summary(deck(None, spec, compute(spec)))
                self.assertEqual(marks["difference"].text, expected)

    def test_ratios_differ_by_percentage_points(self):
        spec = decode((ROOT / "examples/bakery.json").read_bytes())
        spec["nodes"]["AS-007"] = dict(spec["nodes"]["AS-002"], label="Margin target", value="0.32")
        spec["nodes"]["CR-001"].update(op="ge", inputs=["AS-002", "AS-007"])
        marks = summary(deck(None, spec, compute(spec)))
        self.assertEqual(marks["difference"].text, "2.00 percentage points under target")
        self.assertIn("30.00%", marks["operands"].text)
        self.assertIn("32.00%", marks["operands"].text)

    def test_no_unsupported_comparison(self):
        for quote in ("510000", None, "509999"):
            with self.subTest(quote=quote):
                spec = renewal()
                spec["nodes"]["F-002"]["value"] = quote
                self.assertIsNone(difference(compute(spec)))
        spec = renewal()
        spec["comparison"]["selection_rule"] = "lowest_eligible"
        spec["nodes"]["F-001"]["value"] = "525000"
        report = compute(spec)
        self.assertEqual(report["ranking"]["status"], "current")
        self.assertEqual(difference(report)[0], ("F-003", "F-004"))

    def test_unknown_or_invisible_gap_is_not_shown_as_equal(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        for target in (None, "600000000.001", "599999999.999"):
            with self.subTest(target=target):
                spec["nodes"]["F-013"]["value"] = target
                report = compute(spec)
                self.assertIsNone(difference(report))
                counts = {f"{key}-{state}" for state in ("pass", "fail", "unknown") for key in ("label", "count")}
                self.assertEqual(set(summary(deck(None, spec, report))), {"decision"} | counts)

    def test_rounded_operands_do_not_contradict_a_visible_gap(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["nodes"]["F-012"]["value"] = "120000000.0008"
        spec["nodes"]["F-013"]["value"] = "599999999.996"
        report = compute(spec)
        self.assertEqual(report["rows"]["E-003"]["display"], report["rows"]["F-013"]["display"])
        self.assertIsNone(difference(report))
