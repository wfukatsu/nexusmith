"""The editable executive graphic, numeric disclosures and refresh must agree."""

import json
import unittest
from copy import deepcopy
from io import BytesIO

from pptx import Presentation
from pptx.util import Inches

from nexusmith.brief import ROOT, Problem, compute, decode
from nexusmith.inspection import inspect
from nexusmith.refresh import office_text
from nexusmith.render import deck, render
from nexusmith.visuals import chart, difference, graphics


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
