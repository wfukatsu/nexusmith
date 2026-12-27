"""Fictional Japanese rendering regression. The external tools are opt-in."""

import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml.ns import qn
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches

from nexusmith.brief import ROOT, Problem, compute, decode, encoded
from nexusmith.cli import execute, parser
from nexusmith.render import render
from nexusmith.service import package
from nexusmith.visual_qa import (
    DIAGRAM,
    DOCUMENT,
    QUESTIONS,
    SLIDES,
    TYPES,
    find_row,
    form,
    issue,
    missing_ink,
    render_pages,
    review_form,
    summarize,
)
from nexusmith.workspace import Workspace
from tests.test_visuals import save

LABEL = "\u4fdd\u5b88\u8cbb\u7528\u306e\u898b\u7a4d\u984d"


def sample():
    spec = decode((ROOT / "examples/maintenance.json").read_bytes())
    spec["title"] = "\u4fdd\u5b88\u5951\u7d04\u306e\u66f4\u65b0\u5224\u65ad"
    spec["question"] = "\u73fe\u5728\u306e\u898b\u7a4d\u984d\u3067\u66f4\u65b0\u3067\u304d\u307e\u3059\u304b\uff1f"
    spec["fail"] = "\u4e88\u7b97\u3092\u8d85\u3048\u308b\u305f\u3081\u518d\u898b\u7a4d\u308a\u3092\u4f9d\u983c\u3057\u307e\u3059\u3002"
    spec["nodes"]["E-003"]["label"] = LABEL
    spec["flow"] = ["\u5229\u7528\u90e8\u9580", "\u53d7\u4ed8\u7a93\u53e3", "\u4fdd\u5b88\u4f1a\u793e"]
    return spec


class RenderChecks(unittest.TestCase):
    def test_positive_extraction_and_blank_pixels(self):
        page = ET.Element("page", width="200", height="50")
        word = ET.SubElement(page, "word", xMin="1", yMin="3", xMax="96", yMax="19")
        word.text = LABEL
        image = Image.new("L", (200, 50), 255)
        self.assertTrue(missing_ink(image, page, word))
        image.paste(0, (5, 5, 30, 18))
        self.assertFalse(missing_ink(image, page, word))

    def test_table_row_is_not_spread_across_pages(self):
        row = ["AS-001@3", LABEL, "42 JPY"]
        self.assertEqual(find_row(row, ["AS-001@3"+LABEL+"42JPY"]), (1, None))
        self.assertEqual(find_row(row, ["AS-001@3"+LABEL, "42JPY"]), (1, "TABLE_SPLIT"))
        self.assertEqual(find_row(row, ["AS-001@3"+LABEL]), (1, "TEXT_MISSING"))

    def test_no_renderer_is_held_and_does_not_approve_handover(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = root/"case"
            execute(parser().parse_args(["demo", "--out", str(case)]))
            with patch("nexusmith.visual_qa.command", side_effect=FileNotFoundError):
                status = execute(parser().parse_args(["visual-qa", str(case), "--out", str(root/"qa")]))
            self.assertEqual((status["visual_status"], status["issue_count"]), ("blocked", 4))
            self.assertEqual(status["comparison_status"], "not_requested")
            self.assertEqual(status["reference_issue_count"], 0)
            workspace = Workspace(case)
            state = workspace.read()
            self.assertEqual(state["visual_qa"]["human"], "pending")
            bundle = state["bundle"]
            receipt, _ = package(workspace, state, {
                "audience": state["audience"], "artifact_refs": list(bundle["refs"].values()),
                "required_files": list(bundle["hashes"]), "review_refs": [], "approval_refs": [],
            })
            self.assertIn("VISUAL_RECHECK_REQUIRED", {row["code"] for row in receipt["issues"]})

    def test_reference_defect_blocks_comparison_and_rejects_review_until_corrected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = root / "case"
            execute(parser().parse_args(["demo", "--out", str(case)]))
            workspace = Workspace(case)
            reports = {key: {"pages": [{"page": 1}], "elements": {}, "issues": []}
                       for key in (*TYPES.values(), "reference")}
            defect = issue("TEXT_MISSING", 1, "price")
            reports["reference"]["issues"] = [defect]

            def check(name, *options):
                args = ["visual-qa", str(case), "--out", str(root / name), "--compare", *options]
                with patch("nexusmith.visual_qa.render_pages", return_value=(reports, {})):
                    return execute(parser().parse_args(args))

            status = check("broken")
            self.assertEqual((status["status"], status["comparison_status"]), ("needs_input", "blocked"))
            self.assertEqual((status["visual_status"], status["issue_count"]), ("checked", 0))
            self.assertEqual((status["reference_issue_count"], status["reference_human"]), (1, "pending"))
            details = decode((root / "broken/comparison.json").read_bytes())
            self.assertEqual(details["reference_issues"], [{"file": "reference", **defect}])
            filled = decode((root / "broken/review.json").read_bytes())
            filled["reviewer"] = "Fictional reviewer"
            for fields in filled["variants"].values():
                fields.update(dict.fromkeys(QUESTIONS, "clear"), misreadings=[], rework_minutes=3)
            workspace.inbox.mkdir(exist_ok=True)
            (workspace.inbox / "review.json").write_bytes(encoded(filled))
            refused = check("refused", "--review", "review.json")
            self.assertTrue(refused["review_rejected"])
            self.assertEqual((refused["human"], refused["reference_human"]), ("pending", "pending"))
            self.assertIsNone(decode((root / "refused/report.json").read_bytes())["human_review"])
            self.assertEqual(decode((root / "refused/review.json").read_bytes()), form(filled["target"], True))
            reports["reference"]["issues"] = []
            with self.assertRaisesRegex(Problem, "INVALID_VISUAL_REVIEW"):
                check("stale", "--review", "review.json")
            fixed = check("fixed")
            self.assertEqual((fixed["status"], fixed["comparison_status"]), ("ok", "checked"))
            self.assertEqual((fixed["reference_issue_count"], fixed["reference_human"]), (0, "pending"))
            summary = workspace.read()["visual_qa"]["comparison"]
            self.assertEqual(summary["resolved_reference_issues"], details["reference_issues"])
            filled["target"] = decode((root / "fixed/review.json").read_bytes())["target"]
            filled["variants"]["reference"]["basis"] = "unclear"
            (workspace.inbox / "review.json").write_bytes(encoded(filled))
            assessed = check("assessed", "--review", "review.json")
            self.assertEqual((assessed["human"], assessed["reference_human"]), ("recorded", "changes_requested"))
            self.assertFalse(assessed["review_rejected"])
            self.assertEqual(assessed["visual_status"], "checked")

    def test_missing_reference_render_blocks_both_checks_without_claiming_fixes(self):
        state = {"bundle": {"hashes": {}}, "content_rev": 1}
        slides = {"elements": {}, "issues": [], "pages": [{"page": 1}]}
        reports = {"slides": slides, "reference": dict(slides, issues=[issue("TEXT_MISSING", 1, "price")])}
        state["visual_qa"] = summarize(state, reports, None, "broken")
        reports["reference"] = {"pages": [], "issues": [issue("RENDER_FAILED", None, "reference")]}
        failed = summarize(state, reports, None, "failed")
        self.assertEqual((failed["status"], failed["comparison"]["status"]), ("blocked", "blocked"))
        self.assertEqual(failed["issues"], failed["comparison"]["reference_issues"])
        self.assertEqual(failed["comparison"]["resolved_reference_issues"], [])
        current = summarize(state, {"slides": slides}, None, "current")
        self.assertEqual((current["status"], current["comparison"]["status"]), ("checked", "not_requested"))
        self.assertEqual(current["comparison"]["resolved_reference_issues"], [])
        self.assertEqual(current["comparison"]["reference_human"], "not_requested")

    def test_current_slide_defect_also_invalidates_comparison(self):
        state = {"bundle": {"hashes": {}}, "content_rev": 1}
        reference = {"pages": [{"page": 1}], "issues": [], "elements": {}}
        reports = {"reference": reference, "slides": dict(reference, issues=[issue("GLYPH_BLANK", 1, "net")])}
        result = summarize(state, reports, None, "broken")
        self.assertEqual((result["status"], result["comparison"]["status"]), ("blocked", "blocked"))
        self.assertEqual(result["comparison"]["reference_issues"], [])

    def test_review_is_bound_and_recheck_reports_untouched_elements(self):
        blank = form("current", True)
        with self.assertRaisesRegex(Problem, "INVALID_VISUAL_REVIEW"):
            review_form(blank, blank)
        filled = form("current", True)
        filled["reviewer"] = "Fictional reviewer"
        for fields in filled["variants"].values():
            fields.update(dict.fromkeys(QUESTIONS, "clear"), misreadings=[], rework_minutes=3)
        filled["variants"]["slides"]["basis"] = "unclear"
        with self.assertRaisesRegex(Problem, "INVALID_VISUAL_REVIEW"):
            review_form(filled, form("stale", True))
        state = {"bundle": {"hashes": {}}, "content_rev": 1}
        data = {"slides": {"elements": {"a": "1", "b": "1"}, "issues": []}}
        state["visual_qa"] = summarize(state, data, review_form(filled, blank), "v1")
        self.assertEqual(state["visual_qa"]["status"], "blocked")
        data["slides"]["elements"]["a"] = "2"
        again = summarize(state, data, None, "v2")
        self.assertEqual(again["status"], "blocked")
        filled["variants"]["slides"]["basis"] = "clear"
        recheck = summarize(state, data, filled, "v3")
        self.assertEqual(recheck["status"], "checked")
        self.assertEqual(recheck["comparison"]["changed"], ["slides#a"])
        self.assertEqual(recheck["comparison"]["unchanged"], ["slides#b"])
        self.assertTrue(recheck["comparison"]["resolved"])

    @unittest.skipUnless(os.environ.get("NEXUSMITH_RENDER_TEST") == "1", "Needs Office, draw.io and Poppler")
    def test_japanese_render_and_seeded_defects(self):
        spec = sample()
        files = render(spec, compute(spec), 1)
        good, _ = render_pages(files, spec["flow"])
        self.assertEqual(set(good), set(TYPES.values()))
        self.assertEqual([row for item in good.values() for row in item["issues"]], [])
        deck = Presentation(BytesIO(files[SLIDES]))
        shapes = {s.name: s for slide in deck.slides for s in slide.shapes}
        shapes["REC-001"].text_frame.paragraphs[0].font.color.rgb = RGBColor.from_string("102B40")
        shapes["page-2.title"].top = -Inches(.2)
        shapes["next"].left = shapes["challenge"].left
        files[SLIDES] = save(deck)
        files[DIAGRAM] = files[DIAGRAM].replace(b"endArrow=block", b"startArrow=block;endArrow=none", 1)
        doc = Document(BytesIO(files[DOCUMENT]))
        row = doc.tables[1].rows[1]
        properties = row._tr.get_or_add_trPr()
        properties.remove(properties.find(qn("w:cantSplit")))
        row.cells[-1].text = "\n"*52 + LABEL + "XYZ"
        files[DOCUMENT] = save(doc)
        bad, _ = render_pages(files, spec["flow"], compare=files[SLIDES])
        good["reference"] = bad.pop("reference")
        compared = summarize({"bundle": {"hashes": {}}, "content_rev": 1}, good, None, "seeded")
        self.assertEqual((compared["status"], compared["comparison"]["status"]), ("checked", "blocked"))
        self.assertIn("GLYPH_BLANK", {row["code"] for row in compared["comparison"]["reference_issues"]})
        codes = {row["code"] for item in bad.values() for row in item["issues"]}
        self.assertTrue({"GLYPH_BLANK", "OUT_OF_BOUNDS", "TEXT_OVERLAP", "TABLE_SPLIT", "ARROW_DIRECTION"} <= codes, codes)
