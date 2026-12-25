"""Check the actual narrative files, including defects made by the renderer itself."""

import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from nexusmith.brief import ROOT, compute, decode, digest, encoded
from nexusmith.calculation_inputs import HEADINGS, required_inputs
from nexusmith.inspection import inspect
from nexusmith.render import FILES, ledger, render
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace

MEDIA = ("proposal.pptx", "proposal.docx", "analysis.md", "qa.md")


def example(name="bakery"):
    return decode((ROOT / "examples" / (name + ".json")).read_bytes())


def save(doc):
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def change_input(name, data, key, replacement=None):
    """Remove one input or edit only its displayed value, leaving other documents intact."""
    if name.endswith(".pptx"):
        deck = Presentation(BytesIO(data))
        cell = next(
            shape for slide in deck.slides for shape in slide.shapes if shape.name == "input." + key
        )
        if replacement is None:
            cell._element.getparent().remove(cell._element)
        else:
            cell.text = replacement
        return save(deck)
    if name.endswith(".docx"):
        doc = Document(BytesIO(data))
        row = next(r for r in doc.tables[1].rows if r.cells[0].text.startswith(key + "@"))
        if replacement is None:
            row._tr.getparent().remove(row._tr)
        else:
            row.cells[2].text = replacement
        return save(doc)
    lines = data.decode().splitlines(keepends=True)
    i = next(i for i, line in enumerate(lines) if line.startswith("| " + key + "@"))
    if replacement is None:
        del lines[i]
    else:
        cells = lines[i].split(" | ")
        cells[2] = replacement
        lines[i] = " | ".join(cells)
    return "".join(lines).encode()


class CalculationInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = example()
        cls.report = compute(cls.spec)
        cls.files = render(cls.spec, cls.report, 1)

    def check(self, files):
        # Recompute every digest so a hash mismatch cannot explain a detection.
        hashes = {name: digest(data) for name, data in files.items()}
        return inspect(files, self.spec, self.report, 1, hashes=hashes)

    def test_dependency_closure_is_versioned_deduplicated_and_scoped(self):
        spec = example()
        spec["nodes"]["AS-090"] = {"label": "Unrelated", "unit": "day", "value": "25", "source": "Unrelated"}
        spec["nodes"]["AS-091"] = {"label": "Direct metric", "unit": "day", "value": "25", "source": "Plan"}
        spec["metrics"] = ["CALC-009", "AS-091"]
        report = compute(spec, {"AS-002": 4, "CR-002": 2})
        inputs = required_inputs(spec, report)
        self.assertEqual(inputs["AS-004"], ["CR-002@2"])
        self.assertEqual(inputs["AS-002"], ["CALC-009@1", "CR-001@1", "CR-002@2"])
        self.assertEqual(inputs["AS-091"], ["AS-091@1"])
        self.assertNotIn("AS-090", inputs)
        files = render(spec, report, 2)
        self.assertFalse(inspect(files, spec, report, 2))
        ledger = decode(files["ledger.json"])["entries"]
        self.assertEqual(len(ledger["AS-090"]["used_in"]), 1)
        for name in MEDIA:
            self.assertTrue(any(loc.startswith(name + "#") for loc in ledger["AS-002"]["used_in"]))
        self.assertIn(b"AS-002@4", files["qa.md"])
        self.assertNotIn(b"AS-090", files["qa.md"])

    def test_real_files_have_versioned_inputs_and_detect_deletion_in_every_medium(self):
        self.assertFalse(self.check(self.files))
        for key in ("AS-002", "AS-004", "F-002"):
            files = dict(self.files)
            for name in MEDIA:
                files[name] = change_input(name, files[name], key)
            issues = self.check(files)
            self.assertCountEqual([item["file"] for item in issues], MEDIA)
            for item in issues:
                self.assertEqual(item["ref"], key + "@1")
                self.assertEqual(item["code"], "MISSING_CALCULATION_INPUT")
                self.assertIn("E-002@1", item["required_by"])
                self.assertIn("CR-002@1", item["required_by"])
                self.assertTrue(item["path"])

    def test_wrong_number_unit_percent_and_swapped_scenarios_are_not_accepted(self):
        for key, value in (("AS-002", "0.30"), ("AS-004", "25 orders/year"), ("AS-004", "40 orders/day")):
            with self.subTest(key=key, value=value):
                files = dict(self.files)
                for name in MEDIA:
                    files[name] = change_input(name, files[name], key, value)
                issues = self.check(files)
                self.assertEqual(len(issues), 4)
                for item in issues:
                    self.assertEqual(item["code"], "CALCULATION_INPUT_MISMATCH")
                    self.assertEqual(item["fields"], ["value"])

    def test_copied_number_wrong_version_duplicate_and_wrong_basis(self):
        name = "qa.md"
        data = self.files[name]
        line = next(line for line in data.splitlines(True) if line.startswith(b"| AS-004@"))
        for change, code in (
            (data.replace(line, b"") + b"\n25 orders/day\n", "MISSING_CALCULATION_INPUT"),
            (data.replace(line, line.replace(b"@1", b"@3")), "CALCULATION_INPUT_MISMATCH"),
            (data.replace(line, line + line), "DUPLICATE_CALCULATION_INPUT"),
            (
                data.replace(line, line.replace(b"Store operating threshold", b"Forecast")),
                "CALCULATION_INPUT_MISMATCH",
            ),
        ):
            issues = self.check({**self.files, name: change})
            self.assertEqual([(e["ref"], e["code"]) for e in issues], [("AS-004@1", code)])

    def test_shared_template_omission_fails_without_external_hash_or_reference_doc(self):
        with patch("nexusmith.render.input_rows", return_value=[]):
            files = render(self.spec, self.report, 1)
            issues = inspect(files, self.spec, self.report, 1)
        self.assertEqual(len(issues), 8 * len(MEDIA))
        self.assertEqual({i["code"] for i in issues}, {"MISSING_CALCULATION_INPUT"})

    def test_hidden_slide_is_not_an_input_disclosure(self):
        deck = Presentation(BytesIO(self.files["proposal.pptx"]))
        slide = next(s for s in deck.slides if any(sh.name == "input.AS-004" for sh in s.shapes))
        slide._element.set("show", "0")
        issues = self.check({**self.files, "proposal.pptx": save(deck)})
        self.assertIn("AS-004@1", {i["ref"] for i in issues})

    def test_previous_template_preserves_old_ledger_but_requires_new_disclosures(self):
        with patch("nexusmith.render.input_rows", return_value=[]):
            files = render(self.spec, self.report, 1)
        files["ledger.json"] = encoded(ledger(self.spec, self.report, 1, include_inputs=False))
        hashes = {name: digest(data) for name, data in files.items()}
        issues = inspect(files, self.spec, self.report, 1, hashes=hashes, prior_template=True)
        self.assertEqual(len(issues), 32)
        self.assertEqual({i["code"] for i in issues}, {"MISSING_CALCULATION_INPUT"})
        self.assertEqual({i["file"] for i in issues}, set(MEDIA))

    def test_updated_input_version_requires_a_new_value_in_each_medium(self):
        spec = example()
        spec["nodes"]["AS-002"]["value"] = "0.25"
        updated = compute(spec, {"AS-002": 2, "E-002": 2, "CR-002": 2})
        files = render(spec, updated, 2)
        self.assertFalse(inspect(files, spec, updated, 2))
        for name in MEDIA:
            files[name] = self.files[name]
        issues = inspect(files, spec, updated, 2)
        self.assertCountEqual([issue["file"] for issue in issues], MEDIA)
        for issue in issues:
            self.assertEqual(issue["code"], "CALCULATION_INPUT_MISMATCH")
            self.assertEqual(issue["ref"], "AS-002@2")
            self.assertIn("value", issue["fields"])
            self.assertIn("CR-002@2", issue["required_by"])

    def test_hidden_word_value_is_not_an_input_disclosure(self):
        doc = Document(BytesIO(self.files["proposal.docx"]))
        row = next(r for r in doc.tables[1].rows if r.cells[0].text == "AS-002@1")
        row.cells[2].paragraphs[0].runs[0].font.hidden = True
        issues = self.check({**self.files, "proposal.docx": save(doc)})
        self.assertEqual(
            [(i["code"], i["ref"], i["fields"]) for i in issues],
            [("MISSING_CALCULATION_INPUT", "AS-002@1", ["value"])],
        )

    def test_exact_input_precision_and_markdown_delimiters(self):
        spec = example()
        spec["nodes"]["AS-002"].update(value="0.3012345", source="A | B <estimated> [fees]")
        report = compute(spec)
        files = render(spec, report, 1)
        self.assertIn(b"30.12345%", files["analysis.md"])
        self.assertIn(b"&#124;", files["analysis.md"])
        self.assertFalse(inspect(files, spec, report, 1))
        self.assertEqual(
            tuple(c.text for c in Document(BytesIO(files["proposal.docx"])).tables[1].rows[0].cells),
            HEADINGS,
        )

    def test_tax_is_checked_in_inputs_and_workbook(self):
        spec = example("maintenance")
        report = compute(spec)
        files = render(spec, report, 1)
        self.assertIn(b"Excluding tax", files["analysis.md"])
        files["analysis.md"] = files["analysis.md"].replace(b"Excluding tax", b"Including tax", 1)
        wb = load_workbook(BytesIO(files["estimate.xlsx"]))
        next(c for c in wb.active["E"] if c.value == "Excluding tax").value = "Including tax"
        files["estimate.xlsx"] = save(wb)
        self.assertEqual(
            {i["code"] for i in inspect(files, spec, report, 1)},
            {"CALCULATION_INPUT_MISMATCH", "TAX_MISMATCH"},
        )

    def test_broken_generation_is_rejected_before_publication_and_review_holds_edits(self):
        with TemporaryDirectory() as root:
            ws = Workspace(Path(root) / "project")
            api = Service(ws)
            created = api.invoke(
                {
                    "action": "project.create",
                    "schema_version": "1.0",
                    "operation_id": "OP-001",
                    "customer_id": "sample",
                    "project_id": "sample",
                    "purpose": "internal_analysis",
                    "question": self.spec["question"],
                    "owner": self.spec["owner"],
                    "mode": "Auto",
                    "initial_policy": {"brief": self.spec},
                }
            )
            self.assertEqual(created["status"], "ok")

            def call(action, **kwargs):
                return api.invoke(request(ws.read(), action, **kwargs))

            call(
                "workflow.start",
                audience="internal",
                deadline="later",
                required_outputs=list(FILES),
                budget={"limit": 0},
            )
            args = {"production_spec": {}, "new_destination": "draft", "approval_refs": []}
            with patch("nexusmith.render.input_rows", return_value=[]):
                failure = call("artifact.create", **args)
            self.assertEqual(failure["issues"][0]["code"], "MISSING_CALCULATION_INPUT")
            self.assertFalse(list(ws.root.glob("draft-*")))
            bundle = call("artifact.create", **args)["result"]
            path = ws.root / bundle["directory"] / "qa.md"
            path.write_bytes(change_input("qa.md", path.read_bytes(), "AS-004"))
            self.assertIn("MISSING_CALCULATION_INPUT", {i["code"] for i in verify(ws, ws.read())})
            refs = list(bundle["refs"].values())
            review = call("review.run", target_refs=refs, checks=["all"], min_independence="L2")["result"]
            self.assertIn("MISSING_CALCULATION_INPUT", {i["code"] for i in review["issues"]})
            package = call(
                "package.prepare",
                required_files=list(bundle["hashes"]),
                artifact_refs=refs,
                audience="internal",
                review_refs=[review["ref"]],
                approval_refs=[],
            )["result"]
            self.assertEqual(package["status"], "held")
            self.assertIn("MISSING_CALCULATION_INPUT", {i["code"] for i in package["issues"]})
