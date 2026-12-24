from argparse import Namespace
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from openpyxl import load_workbook
from pptx import Presentation
from pptx.util import Inches

from nexusmith.brief import compute, decode, digest, Problem, ROOT
from nexusmith.bridge import transfer, check_return
from nexusmith.changes import result, source_holds
from nexusmith.cli import execute, parser
from nexusmith.discovery import pilot
from nexusmith.finance import scenario
from nexusmith.inspection import inspect
from nexusmith.playbooks import catalogue
from nexusmith.protection import model_access
from nexusmith.refresh import update_sheet, office_text
from nexusmith.render import render
from nexusmith.resources import extract_source, receive, PROVIDERS
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace
from nexusmith.parallel import Coordinator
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
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            with self.assertRaisesRegex(Problem, "VAULT_AUTHENTICATION_FAILED"):
                self.w.read()

    def test_resource_versions_and_revocation(self):
        self.create()
        raw = b"Approved contract evidence"
        (self.w.inbox / "quote.txt").write_bytes(raw)
        receipt = dict(
            project_uid=self.w.read()["project_uid"],
            account="tenant",
            resource="quote",
            scope="internal",
            version="1",
            retrieved_at="2026-01-01T00:00:00+00:00",
            valid_until="2100-01-01T00:00:00+00:00",
            bindings={"line-1": "F-012"},
            file="quote.txt",
            digest=digest(raw),
            revoked=False,
        )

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

    def test_technical_and_forge(self):
        self.create("--profile", "technical")
        s = self.w.read()
        files = self.w.files(s["bundle"])
        self.assertIn(b"Calculation trace", files["analysis.md"])
        self.assertFalse(verify(self.w, s))
        deck, links = transfer(s)
        self.assertTrue(any(l["ref"] == "F-012@1" for l in links["bindings"]))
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
        folder = ROOT.parent / "reports/implementation-20261225"
        self.input = folder / "brief.json"
        study = decode((folder / "study.json").read_bytes())
        self.assertEqual(digest(decode(self.input.read_bytes())), study["brief_digest"])
        for doc in study["documents"].values():
            raw = (ROOT.parent / "tests/fixtures" / doc["name"]).read_bytes()
            self.assertEqual(doc["version"], digest(raw))
            self.assertEqual(raw.decode().splitlines()[int(doc["locator"].split("-")[1]) - 1], doc["text"])
        self.create("--defer-build")
        api = Service(self.w, confirm=lambda *_: True)

        def call(action, **kw):
            reply = api.invoke(request(self.w.read(), action, **kw))
            self.assertEqual(reply["status"], "ok", reply)
            return reply["result"]

        def team():
            reply = Coordinator(self.w, RecordingHost()).execute()
            self.assertEqual(reply["result"]["next"], "handover", reply["issues"])

        team()
        change = command(
            "preview", self.case, "F-003", "515000", "--reason", "Fictional annual quote correction"
        )["result"]
        call("approval.record", challenge_id=change["change_id"], response="approve")
        self.assertEqual(command("apply", self.case, change["change_id"])["status"], "ok")
        self.assertIn("F-003", command("refresh", self.case)["changes"]["estimate.xlsx"])
        team()
        self.assertEqual(result(self.w.read())["verdict"], "pass")
        self.assertEqual(result(self.w.read())["rows"]["F-003"]["ref"], "F-003@2")
        self.assertIn("CHG-001", result(self.w.read())["rows"]["F-003"]["source"])
        self.assertTrue(self.w.read()["comparison_review"])
        call("approval.record", challenge_id="handover", response="approve")
        self.assertEqual(command("package", self.case)["result"]["status"], "ready")
        self.assertEqual(pilot(Namespace(workspace=self.case))["status"], "ok")
        form = self.root / "human.json"
        self.assertFalse(pilot(Namespace(workspace=self.case, form=form))["result"]["pilot_complete"])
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
        entry["binding"] = "old"
        form.write_text(json.dumps(entry))
        with self.assertRaisesRegex(Problem, "STALE_PILOT_REVIEW"):
            pilot(Namespace(workspace=self.case, review=form))
        summary = command("usage", self.case)
        self.assertGreater(len(summary["attempts"]), 13)
        self.assertIsNone(summary["confirmed_yen"])
