"""The editable executive graphic, numeric disclosures and refresh must agree."""

import json
import unittest
from copy import deepcopy
from io import BytesIO

from openpyxl import load_workbook
from pptx import Presentation
from pptx.util import Inches

from nexusmith.brief import ROOT, Problem, compute, decode
from nexusmith.inspection import inspect
from nexusmith.refresh import office_text
from nexusmith.render import deck, render
from nexusmith.visuals import chart, criterion_gap, difference, graphics


def save(book):
    data = BytesIO()
    book.save(data)
    return data.getvalue()


class ExecutiveGraphics(unittest.TestCase):
    def setUp(self):
        self.spec = decode((ROOT / "examples/bakery.json").read_bytes())
        self.report = compute(self.spec)
        self.files = render(self.spec, self.report, 1)
        self.name = "proposal.pptx"

    def test_requirement_counts_and_scales_follow_the_same_evidence(self):
        book = Presentation(BytesIO(self.files[self.name]))
        marks = graphics(book)
        for state, caption in (("pass", "met"), ("fail", "missed"), ("unknown", "open")):
            item = marks["visual.page-1.label-" + state][1]
            count = list(self.report["criteria"].values()).count(state)
            self.assertEqual(item.text, f"{count} {caption}")
            basis = json.loads(item._element.nvSpPr.cNvPr.get("descr"))["basis"]
            self.assertEqual([row["ref"] for row in basis], ["CR-001@1", "CR-002@1"])
        for key, status in self.report["criteria"].items():
            start = "visual.page-3." + key
            value = marks[start + ".value"][1]
            tick = marks[start + ".target"][1]
            self.assertEqual(value.left + value.width <= tick.left + tick.width / 2 + 2, status == "pass")
        tick.left -= Inches(.14)
        self.files[self.name] = save(book)
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")

    def test_prior_overview_and_unknown_outcome_are_not_misrepresented(self):
        previous = deck(None, self.spec, self.report, overview=False)
        self.files[self.name] = save(previous)
        self.assertFalse(inspect(self.files, self.spec, self.report, 1, overview=False))
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")
        report = deepcopy(self.report)
        report["verdict"] = "unknown"
        report["criteria"]["CR-002"] = "unknown"
        report["rows"]["CR-002"]["exact"] = None
        marks = graphics(deck(None, self.spec, report))
        self.assertEqual(marks["visual.page-1.decision"][1].text, "Decision pending")
        self.assertEqual(marks["visual.page-1.label-unknown"][1].text, "1 open")
        self.assertNotIn("visual.page-3.CR-002.target", marks)
        self.assertNotIn("visual.page-1.difference", marks)

    def test_independent_scales_and_evidence(self):
        marks = graphics(Presentation(BytesIO(self.files[self.name])))
        key = "visual.page-2."
        shape = marks[key+"E-002.actual"][1]
        metadata = json.loads(shape._element.nvSpPr.cNvPr.get("descr"))
        self.assertEqual([row["ref"] for row in metadata["basis"]], ["E-002@1", "AS-005@1", "CR-002@1"])
        self.assertTrue(metadata["rights"])
        self.assertNotIn(key+"CALC-009.actual", marks)
        self.assertEqual(chart(self.report["rows"], self.spec["metrics"]), "values")
        shape.width -= Inches(.35)
        book = Presentation(BytesIO(self.files[self.name]))
        graphics(book)[key+"E-002.actual"][1].width = shape.width
        self.files[self.name] = save(book)
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")

    def test_numeric_change_updates_marks_and_preserves_unrelated_content(self):
        updated = deepcopy(self.spec)
        updated["nodes"]["AS-004"]["value"] = "20"
        result = compute(updated, {"AS-004": 2, "E-002": 2, "CR-002": 2})
        self.assertEqual(difference(result)[0], ("E-002", "AS-005"))
        new = render(updated, result, 2)
        old = self.files[self.name]
        new[self.name], changes = office_text(self.name, old, old, new[self.name])
        self.assertIn("visual.page-2.E-002.actual", changes)
        self.assertNotIn("visual.page-2.E-001.actual", changes)
        self.assertFalse(inspect(new, updated, result, 2))
        current = Presentation(BytesIO(old))
        graphics(current)["visual.page-2.E-002.actual"][1].width -= Inches(.3)
        with self.assertRaisesRegex(Problem, "MERGE_REQUIRED"):
            office_text(self.name, old, save(current), new[self.name])

    def test_legacy_deck_requires_explicit_version_and_no_unbound_overlays(self):
        old = BytesIO()
        deck(old, self.spec, self.report, visual=False)
        self.files[self.name] = old.getvalue()
        self.assertFalse(inspect(self.files, self.spec, self.report, 1, prior_visual=True))
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")

    def test_prior_graphics_are_still_checked_against_their_own_design(self):
        book = deck(None, self.spec, self.report, prior_design=True)
        self.files[self.name] = save(book)
        self.assertFalse(inspect(self.files, self.spec, self.report, 1, prior_design=True))
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")
        graphics(book)["visual.page-3.CR-001"][1].left += Inches(.1)
        self.files[self.name] = save(book)
        issues = inspect(self.files, self.spec, self.report, 1, prior_design=True)
        self.assertEqual(issues[0]["code"], "VISUAL_MISMATCH")

    def test_editable_process_steps_and_direction_are_verified(self):
        book = Presentation(BytesIO(self.files[self.name]))
        marks = graphics(book)
        self.assertEqual(marks["flow"][1].text, self.spec["flow"][0])
        arrow = marks["visual.page-7.arrow-1"][1]
        self.assertLess(marks["flow"][1].left, arrow.left)
        self.assertLess(arrow.left, marks["visual.page-7.step-1"][1].left)
        arrow.rotation = 180
        self.files[self.name] = save(book)
        self.assertEqual(inspect(self.files, self.spec, self.report, 1)[0]["code"], "VISUAL_MISMATCH")

    def test_minimum_and_maximum_targets_show_direction_and_use_live_formulas(self):
        self.spec["nodes"]["CR-001"]["op"] = "ge"
        report = compute(self.spec)
        files = render(self.spec, report, 1)
        marks = graphics(Presentation(BytesIO(files[self.name])))
        self.assertIn("visual.page-2.E-001.limit", marks)
        for key in report["criteria"]:
            shape = marks["visual.page-3." + key][1]
            self.assertEqual(shape.text, criterion_gap(report["rows"], key))
            self.assertIn("months", shape.text)
        sheet = load_workbook(BytesIO(files["estimate.xlsx"]))["Cost"]
        self.assertEqual(len(sheet.conditional_formatting), len(report["criteria"]))
        for block in sheet.conditional_formatting:
            address = str(block.sqref)
            self.assertTrue(sheet[address].value.startswith("="))
            rules = sheet.conditional_formatting[block]
            self.assertEqual(len(rules), 3)
            self.assertTrue(all(address in rule.formula[0] for rule in rules))

    def test_gap_does_not_turn_rounding_or_missing_data_into_equality(self):
        rows = self.report["rows"]
        a, b = [rows[k] for k in rows["CR-001"]["inputs"]]
        for value, expected in [("1", "At target"), ("1.000001", "See comparison"),
                                ("1.02", "2.00 pp above"), ("0.98", "2.00 pp below"),
                                (None, "Unverified")]:
            a.update(unit="ratio", exact=value)
            b.update(unit="ratio", exact="1")
            rows["CR-001"]["exact"] = None if value is None else True
            self.assertEqual(criterion_gap(rows, "CR-001"), expected)

    def test_no_mixed_comparison_or_invented_timeline(self):
        keys = ["F-001", "F-002", "CALC-001"]
        rows = {key: {"label": f"Cost {2024+i}", "unit": "JPY", "tax": "including",
                      "exact": str(i+1), "ref": key+"@1"} for i, key in enumerate(keys)}
        self.assertEqual(chart(rows, keys), "trend")
        rows[keys[1]]["label"] = "Unrelated"
        self.assertEqual(chart(rows, keys), "comparison")
        rows[keys[2]].update(op="add", inputs=keys[:2])
        self.assertEqual(chart(rows, keys), "composition")
        rows[keys[2]]["tax"] = "excluding"
        self.assertEqual(chart(rows, keys), "values")

    def test_reversed_visually_even_when_link_ids_are_unchanged(self):
        self.files["flow.drawio"] = self.files["flow.drawio"].replace(b"endArrow=block", b"startArrow=block;endArrow=none")
        issue = inspect(self.files, self.spec, self.report, 1)[0]
        self.assertEqual((issue["code"], issue["path"]), ("DIAGRAM_MISMATCH", "e1"))
