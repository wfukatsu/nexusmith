import json
import unittest
from argparse import Namespace
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
from openpyxl import load_workbook
from pptx import Presentation
from pptx.util import Inches

from nexusmith.bridge import check_return, transfer
from nexusmith.brief import ROOT, Problem, compute, decode, digest
from nexusmith.changes import result, source_holds
from nexusmith.cli import execute, parser
from nexusmith.discovery import pilot
from nexusmith.finance import scenario
from nexusmith.inspection import inspect
from nexusmith.playbooks import catalogue
from nexusmith.protection import model_access
from nexusmith.refresh import office_text, update_sheet
from nexusmith.render import render
from nexusmith.resources import PROVIDERS, extract_source, receive
from nexusmith.service import verify
from nexusmith.workspace import Workspace
from tests.fictional_pilot import prepare
from tests.test_parallel import RecordingHost


def command(*args):
    return execute(parser().parse_args(list(map(str, args))))


class Operations(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "proposal"
        self.w = Workspace(self.case)
        self.input = ROOT / "examples/maintenance.json"

    def create(self, *flags):
        r = command(
            "run",
            self.input,
            "--customer",
            "test",
            "--project",
            "alpha",
            "--mode",
            "Auto",
            "--out",
            self.case,
            *flags,
        )
        self.assertEqual(r["status"], "ok", r)

    def test_sealed_workspace_and_model_scope(self):
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            self.create("--sealed")
            s = self.w.read()
            self.assertFalse(verify(self.w, s))
            self.assertNotIn(b"Maintenance contract renewal", self.w.db.read_bytes())
            self.assertNotIn(
                b"Maintenance contract renewal",
                (self.case / s["bundle"]["directory"] / "analysis.md").read_bytes(),
            )
            with self.assertRaisesRegex(Problem, "MODEL_SCOPE_DENIED"):
                model_access(s, RecordingHost(), "B04")
            result = command("ingest", self.case, self.input)
            self.assertTrue(result["protected"])
            self.assertTrue(command("extract", self.case, self.input.name)["fragments"])
            self.assertFalse(self.w.inbox.joinpath(self.input.name).read_bytes().startswith(b"{"))
            command("export", self.case, "--out", self.root / "clear")
            self.assertIn("Maintenance contract renewal", (self.root / "clear/analysis.md").read_text())
        with (
            patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())),
            self.assertRaisesRegex(Problem, "VAULT_AUTHENTICATION_FAILED"),
        ):
            self.w.read()

    def test_resource_versions_and_revocation(self):
        self.create()
        raw = b"Approved contract evidence"
        (self.w.inbox / "quote.txt").write_bytes(raw)
        receipt = {
            "project_uid": self.w.read()["project_uid"],
            "account": "tenant",
            "resource": "quote",
            "scope": "internal",
            "version": "1",
            "retrieved_at": "2026-01-01T00:00:00+00:00",
            "valid_until": "2100-01-01T00:00:00+00:00",
            "bindings": {"line-1": "F-012"},
            "file": "quote.txt",
            "digest": digest(raw),
            "revoked": False,
        }

        def submit():
            (self.w.inbox / "receipt.json").write_text(json.dumps(receipt))
            return receive(Namespace(workspace=self.case, receipt="receipt.json"))["result"]

        for provider in set(PROVIDERS) - {"nexus-architect"}:
            receipt["provider"] = provider
            self.assertIn("CR-001", submit()["affected"])
            self.assertTrue(submit()["reused"])
        receipt["version"] = "2"
        receipt["retrieved_at"] = "2026-01-02T00:00:00+00:00"
        self.assertTrue(submit()["ref"].endswith("@2"))
        self.assertEqual(command("build", self.case)["status"], "ok")
        self.assertTrue(result(self.w.read())["citations"])
        receipt["revoked"] = True
        submit()
        self.assertTrue(source_holds(self.w, self.w.read()))
        with self.assertRaisesRegex(Problem, "SOURCE_UNVERIFIED"):
            command("extract", self.case, "quote.txt")
        self.assertEqual(command("build", self.case)["issues"][0]["code"], "SOURCE_UNVERIFIED")
        receipt["project_uid"] = "other"
        with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
            submit()

    def test_architecture_and_role_guides(self):
        rows = extract_source(
            {"provider": "nexus-architect"},
            b'{"schema_version":1,"findings":[{"id":"UX-001","title":"Navigation"}]}',
        )
        self.assertEqual(rows["UX-001"]["verification"], "unverified")
        with self.assertRaisesRegex(Problem, "UNSUPPORTED_VERSION"):
            extract_source({"provider": "nexus-architect"}, b'{"schema_version":2}')
        guides = catalogue()
        self.assertEqual(len(guides), 83)
        self.assertNotEqual(guides["D05"], guides["D09"])
        self.assertIn("counsel", guides["B07"]["boundary"])
        from nexusmith.evaluation import assignment

        for role, detail in (
            ("B04", "incremental cost separately"),
            ("D04", "unspecified coverage as unknown"),
            ("S06", "Do not waive data residency"),
        ):
            guide, prompt = assignment(role)
            self.assertEqual(guide["id"], {"B04": "B04@6", "D04": "D04@3", "S06": "S06@5"}[role])
            self.assertIn(detail, guide["check"])
            self.assertIn(detail, prompt)

    def test_technical_and_forge(self):
        self.create("--profile", "technical")
        s = self.w.read()
        files = self.w.files(s["bundle"])
        self.assertIn(b"Calculation trace", files["analysis.md"])
        self.assertFalse(verify(self.w, s))
        deck, links = transfer(s)
        self.assertTrue(any(link["ref"] == "F-012@1" for link in links["bindings"]))
        out = Presentation()
        for entry in deck["slides"]:
            page = out.slides.add_slide(out.slide_layouts[5])
            page.shapes.title.text = entry["title"]
            table = entry["figures"][0]
            rows = [table["headers"], *table["rows"]]
            shape = page.shapes.add_table(len(rows), len(rows[0]), 0, 0, Inches(8), Inches(4))
            for row, fields in zip(shape.table.rows, rows):
                for c, v in zip(row.cells, fields):
                    c.text = v
        buf = BytesIO()
        out.save(buf)
        self.assertTrue(check_return(deck, buf.getvalue())["requires_visual_review"])
        shape.table.cell(1, 1).text = "Unsupported"
        buf = BytesIO()
        out.save(buf)
        with self.assertRaisesRegex(Problem, "VALUE_MISMATCH"):
            check_return(deck, buf.getvalue())

    def test_finance(self):
        data = decode((ROOT / "examples/cash-flows.json").read_bytes())
        row = data["scenarios"]["Base"]
        spec = scenario(data, "Base", row)
        report = compute(spec)
        self.assertEqual(
            [report["rows"][k]["display"] for k in spec["metrics"]], ["120 JPY", "25.00%", "12.81 JPY"]
        )
        self.assertFalse(inspect(render(spec, report, 1), spec, report, 1))
        row.update(investment="0", discount="0", years=[{"cost": "0", "benefit": "10"}])
        self.assertEqual(compute(scenario(data, "Test", row))["verdict"], "unknown")
        row.update(investment=None)
        self.assertEqual(compute(scenario(data, "Test", row))["verdict"], "unknown")

    def test_rebuild_preserves_manual_layout_and_checks_conflicts(self):
        source = decode(self.input.read_bytes())
        prior = compute(source)
        before = render(source, prior, 1)
        newer = deepcopy(source)
        newer["nodes"]["F-012"]["value"] = "100000000"
        after = compute(newer, {"F-012": 2})
        data = render(newer, after, 2)
        name = "proposal.pptx"
        deck = Presentation(BytesIO(before[name]))
        slide = deck.slides[0]
        shape = next(sh for sh in slide.shapes if sh.name == "REC-001")
        shape.left = Inches(1.5)
        buf = BytesIO()
        deck.save(buf)
        manual = buf.getvalue()
        data[name], _ = office_text(name, before[name], manual, data[name])
        revised = Presentation(BytesIO(data[name])).slides[0]
        self.assertEqual(next(sh for sh in revised.shapes if sh.name == "REC-001").left, Inches(1.5))
        shape.text = "Unrelated manual override"
        buf = BytesIO()
        deck.save(buf)
        with self.assertRaisesRegex(Problem, "MERGE_REQUIRED"):
            office_text(name, before[name], buf.getvalue(), data[name])
        name = "estimate.xlsx"
        data[name], _ = update_sheet(before[name], data[name], prior, after)
        self.assertFalse(inspect(data, newer, after, 2))
        self.assertTrue(load_workbook(BytesIO(data[name]))["Cost"].max_row)

    def test_fictional_pilot_through_handover(self):
        folder = self.root / "exercise"
        self.case = prepare(folder)
        with self.assertRaises(FileExistsError):
            prepare(folder)
        scope = decode((folder / "scope.json").read_bytes())
        self.assertTrue(scope["fictional"])
        self.assertFalse(scope["customer_data"])
        for name, version in scope["inputs"].items():
            self.assertEqual(version, digest((folder / "sources" / name).read_bytes()))
        report = decode((folder / "checks.json").read_bytes())
        self.assertTrue(report["simulated_approvals"])
        self.assertFalse(report["checks"]["pilot_complete"])
        self.assertIsNone(report["checks"]["human_review"])
        self.assertIn("recommendation", report["checks"]["requires_human_check"])
        self.assertIn("F-003", report["impacts"]["estimate.xlsx"])
        before = decode((self.case / report["original"] / "ledger.json").read_bytes())
        self.assertEqual(before["entries"]["F-003"]["value"], "510000")
        state = Workspace(self.case).read()
        self.assertEqual(state["bundle"]["directory"], report["corrected"])
        self.assertEqual(result(state)["verdict"], "pass")
        updated = result(state)["rows"]["F-003"]
        self.assertEqual((updated["ref"], updated["value"]), ("F-003@2", "515000"))
        self.assertIn("CHG-001", updated["source"])
        self.assertIn(scope["inputs"]["quote-amendment.txt"][-12:], updated["source"])
        self.assertTrue(state["comparison_review"])
        files = Workspace(self.case).files(state["bundle"])
        entries = decode(files["ledger.json"])["entries"]
        recommendation = entries["REC-001"]
        self.assertEqual(recommendation["basis_refs"], ["CR-001@2", "F-001@1", "F-002@1", "F-003@2"])
        self.assertIn("terms.txt lines-3-5", recommendation["source"])
        self.assertIn("meeting.md line-7", entries["OPN-001"]["source"])
        for name in ("analysis.md", "qa.md"):
            self.assertIn(b'<a id="comparison"></a>', files[name])
            self.assertIn(b"another plan costs less or ties", files[name])
        _, links = transfer(state)
        decision = next(row for row in links["bindings"] if row["key"] == "REC-001")
        self.assertEqual(decision["basis"], recommendation["basis_refs"])
        self.assertEqual(decision["source"], recommendation["source"])
        deck = Presentation(BytesIO(files["proposal.pptx"]))
        for index, prefix in [(1, ""), (2, "option.")]:
            panels = {s.name: s for s in deck.slides[index].shapes if s.name.endswith(".panel")}
            selected = panels[f"page-{index + 1}.{prefix}F-003.panel"]
            self.assertEqual(str(selected.fill.fore_color.rgb), "102B40")
        input_colors = {
            str(s.fill.fore_color.rgb)
            for slide in deck.slides
            for s in slide.shapes
            if ".input." in s.name and s.name.endswith(".panel")
        }
        self.assertEqual(input_colors, {"EDF5F4"})
        invalid = deepcopy(state["brief"])
        del invalid["comparison"]["sources"]["selection"]
        with self.assertRaisesRegex(Problem, "INVALID_COMPARISON_SOURCES"):
            compute(invalid)
        sheet = load_workbook(self.case / report["corrected"] / "estimate.xlsx")["Cost"]
        self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(sheet.page_setup.orientation, "landscape")
        self.assertEqual(sheet.page_setup.fitToHeight, 0)
        self.assertEqual(sheet.print_title_rows, "$1:$1")
        self.assertTrue(sheet["F2"].alignment.wrap_text)
        self.assertIn('"Pass"', sheet["C6"].number_format)
        self.assertEqual(sheet["C6"].value, "=C2<=C3")
        form = folder / "review.json"
        self.assertEqual(form.stat().st_mode & 0o077, 0)
        entry = decode(form.read_bytes())
        with self.assertRaisesRegex(Problem, "INCOMPLETE_PILOT_REVIEW"):
            pilot(Namespace(workspace=self.case, review=form))
        entry.update(
            reviewer="Mock",
            input_scope="Test fixture",
            storage="Local temporary directory",
            disclosure="Fake host only",
            citations_checked=True,
            layout_checked=True,
            recommendation_checked=True,
            active_minutes=10,
            rework_minutes=2,
            unresolved=[],
        )
        form.write_text(json.dumps(entry))
        self.assertTrue(pilot(Namespace(workspace=self.case, review=form))["result"]["pilot_complete"])
        pdf, deck = folder / "copy.pdf", folder / "copy.pptx"
        pdf.write_bytes(b"First rendering")
        deck.write_bytes(b"Editable")
        copies = ["--review-copy", pdf, "--review-copy", deck]
        bound, page = folder / "bound.json", folder / "bound.html"
        command("pilot", self.case, *copies, "--form", bound)
        command("pilot", self.case, *copies, "--review-page", page)
        self.assertIn('href="./copy.pdf"', page.read_text())
        self.assertIn('href="./copy.pptx"', page.read_text())
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            command("pilot", self.case, *copies, "--review", form)
        with self.assertRaisesRegex(Problem, "DUPLICATE_REVIEW_COPY"):
            command("pilot", self.case, *copies, "--review-copy", pdf)
        bound.write_text(json.dumps(dict(entry, binding=decode(bound.read_bytes())["binding"])))
        swapped = ["--review-copy", deck, "--review-copy", pdf]
        self.assertTrue(command("pilot", self.case, *swapped, "--review", bound)["result"]["pilot_complete"])
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            command("pilot", self.case, "--review", bound)
        pdf.write_bytes(b"Changed rendering")
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            command("pilot", self.case, *copies, "--review", bound)
        for reason, required in (
            ({"layout_checked": False}, ["layout"]),
            ({"recommendation_checked": False}, ["recommendation"]),
            ({"unresolved": ["Check the revised quote"]}, ["open findings"]),
            ({"citations_checked": False, "unresolved": ["Private detail"]},
             ["citation meaning", "open findings"]),
        ):
            form.write_text(json.dumps(dict(entry, **reason)))
            pending = pilot(Namespace(workspace=self.case, review=form))
            self.assertFalse(pending["result"]["pilot_complete"])
            self.assertEqual(pending["issues"][0]["code"], "HUMAN_REVIEW_PENDING")
            self.assertEqual(pending["result"]["requires_human_check"], required)
            self.assertNotIn("Private detail", json.dumps(pending))
        for invalid in ({"rework_minutes": 11}, {"active_minutes": True}, {"input_scope": "  "}):
            form.write_text(json.dumps(dict(entry, **invalid)))
            with self.assertRaisesRegex(Problem, "INCOMPLETE_PILOT_REVIEW"):
                pilot(Namespace(workspace=self.case, review=form))
        form.write_text(json.dumps(list(entry)))
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            pilot(Namespace(workspace=self.case, review=form))
        entry["binding"] = "old"
        form.write_text(json.dumps(entry))
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            pilot(Namespace(workspace=self.case, review=form))
        summary = command("usage", self.case)
        self.assertGreater(len(summary["attempts"]), 13)
        self.assertIsNone(summary["confirmed_yen"])
