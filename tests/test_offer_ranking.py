"""Check the fictional renewal decision, including independent changes to other bids."""

import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from checks.__main__ import validate
from nexusmith.bridge import transfer
from nexusmith.brief import Problem, compute, decode
from nexusmith.changes import result, revise
from nexusmith.cli import execute, parser
from nexusmith.exchange import generate
from nexusmith.parallel import Coordinator
from nexusmith.render import render
from nexusmith.reviewer import check
from nexusmith.service import Service, challenge, request, verify
from nexusmith.workspace import Workspace
from tests.fictional_pilot import RECORDS, prepare
from tests.test_parallel import RecordingHost


def command(*args):
    return execute(parser().parse_args(list(map(str, args))))


class OfferRanking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.base = prepare(Path(folder.name) / "fixture")

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.case = copytree(self.base, Path(folder.name) / "case")
        self.ws = Workspace(self.case)
        self.api = Service(self.ws, confirm=lambda *_: True)

    def confirm(self, key):
        reply = self.api.invoke(
            request(self.ws.read(), "approval.record", challenge_id=key, response="approve")
        )
        self.assertEqual(reply["status"], "ok", reply)

    def apply(self, change):
        self.confirm(change["change_id"])
        reply = command("apply", self.case, change["change_id"])
        self.assertEqual(reply["status"], "ok", reply)
        return reply["result"]

    def price(self, key, value):
        draft = command("preview", self.case, key, value, "--reason", "Fictional offer update")
        self.assertEqual(draft["status"], "ok", draft)
        preview = draft["result"]
        validate(preview, "preview_result", generate())
        self.assertEqual(preview["review_required"], ["REC-001"])
        outcome = self.apply(preview)
        validate(outcome, "applied_result", generate())
        self.assertEqual(outcome["ranking"], preview["ranking"])
        return preview

    def assert_held(self, status, lowest):
        current = self.ws.read()
        report = result(current)
        info = command("status", self.case)["result"]
        self.assertEqual(info["ranking"], report["ranking"])
        self.assertEqual(info["ranking"]["status"], status)
        self.assertEqual(info["ranking"]["lowest"], lowest)
        self.assertIn("RANKING_REVIEW_REQUIRED", info["findings"])
        self.assertFalse(any(row["selected"] for row in report["comparison"]))
        self.assertNotIn("Choose Plan C", report["recommendation"])
        self.assertNotIn("Costs more than Plan C", str(report["comparison"]))
        self.assertEqual(command("build", self.case)["issues"][0]["code"], "RANKING_REVIEW_REQUIRED")
        self.assertEqual(command("package", self.case)["result"]["status"], "held")
        self.assertTrue(verify(self.ws, current))
        with self.assertRaisesRegex(Problem, "RANKING_REVIEW_REQUIRED"):
            command("refresh", self.case)
        with self.assertRaisesRegex(Problem, "RANKING_REVIEW_REQUIRED"):
            transfer(current)
        host = RecordingHost()
        reply = Coordinator(self.ws, host).execute()
        self.assertEqual(reply["issues"][0]["code"], "RANKING_REVIEW_REQUIRED")
        self.assertEqual(host.calls, [])

    def test_one_yen_reversal_then_reselection_and_full_readback(self):
        before = self.ws.read()
        preview = self.price("F-003", "525001")
        self.assertEqual(preview["criterion"]["after"], "pass")
        self.assert_held("reselect", ["F-002"])
        state = self.ws.read()
        with self.assertRaisesRegex(Problem, "NOT_LOWEST_ELIGIBLE"):
            revise(self.ws, state, {"reselect": "F-003"}, "Keep the old option")
        update = revise(self.ws, state, {"reselect": "F-002"}, "Confirm the cheapest offer")["result"]
        self.assertIn("CR-001", update["edits"])
        self.assertIn("flow", update["edits"])
        _, shown = challenge(self.ws.read(), update["change_id"])
        self.assertEqual(
            {r["ref"]: r["exact"] for r in shown["price_evidence"]},
            {"F-001@1": "600000", "F-002@1": "525000", "F-003@3": "525001", "F-004@1": "550000"},
        )
        self.assertEqual(command("apply", self.case, update["change_id"])["status"], "needs_approval")
        applied = self.apply(update)
        validate(applied, "applied_result", generate())
        self.assertIn("ART-004", applied["pending_artifacts"])
        self.assertEqual(applied["replacement_map"], {"CR-001@3": "CR-001@4"})
        with self.assertRaisesRegex(Problem, "FULL_REBUILD_REQUIRED"):
            command("refresh", self.case)
        reply = Coordinator(self.ws, RecordingHost()).execute()
        self.assertEqual(reply["result"]["next"], "handover", reply)
        self.confirm("handover")
        self.assertEqual(command("package", self.case)["result"]["status"], "ready")
        s = self.ws.read()
        self.assertFalse(verify(self.ws, s))
        report = result(s)
        self.assertEqual(report["ranking"]["status"], "current")
        self.assertEqual(report["rows"]["CR-001"]["inputs"], ["F-002", "F-004"])
        self.assertEqual([i["ref"] for i in report["comparison"] if i["selected"]], ["F-002"])
        self.assertEqual(self.ws.read(2)["brief"], before["brief"])
        files = self.ws.files(s["bundle"])
        ledger = decode(files["ledger.json"])["entries"]
        recommendation = ledger["REC-001"]["statement"]
        self.assertIn("Plan B", recommendation)
        self.assertEqual(ledger["REC-001"]["basis_refs"], ["CR-001@4", "F-001@1", "F-002@1", "F-003@3"])
        book = load_workbook(BytesIO(files["estimate.xlsx"]))["Cost"]
        cells = {r[0].value.split("@")[0]: r[2] for r in list(book.rows)[1:]}
        self.assertEqual(cells["CR-001"].value, f"={cells['F-002'].coordinate}<={cells['F-004'].coordinate}")
        slides = Presentation(BytesIO(files["proposal.pptx"])).slides
        for i, prefix in [(1, ""), (2, "option.")]:
            panels = {sh.name: sh for sh in slides[i].shapes if sh.name.endswith(".panel")}
            for key, color in (("F-002", "102B40"), ("F-003", "EDF5F4")):
                self.assertEqual(str(panels[f"page-{i+1}.{prefix}{key}.panel"].fill.fore_color.rgb), color)
        texts = [
            "\n".join(sh.text for slide in slides for sh in slide.shapes if sh.has_text_frame),
            "\n".join(p.text for p in Document(BytesIO(files["proposal.docx"])).paragraphs),
            files["analysis.md"].decode(), files["qa.md"].decode(), str(transfer(s)[0]),
        ]
        for text in texts:
            self.assertIn(recommendation, text)
            self.assertIn("terms.txt lines-3-5", text)
            self.assertNotIn("Costs more than Plan C", text)
            self.assertNotIn("approve Plan C", text)
            self.assertNotIn("Select Plan C", text)
        self.assertNotIn(b"Select Plan C", files["flow.drawio"])
        self.assertIn(b"Rank eligible costs", files["flow.drawio"])
        self.assertIn("quotes.txt lines-1-2", ledger["F-002"]["source"])

    def test_competing_bid_and_unrelated_prose_cannot_bypass_review(self):
        change = self.price("F-002", "514999")
        self.assertEqual(change["criterion"], {"id": "CR-001", "before": "pass", "after": "pass"})
        self.assert_held("reselect", ["F-002"])
        title = revise(self.ws, self.ws.read(), {"title": "Costs"}, "A clearer title")
        self.apply(title["result"])
        self.assertTrue(self.ws.read()["comparison_review"])
        self.assert_held("reselect", ["F-002"])

    def test_tie_cannot_be_resolved_by_position(self):
        self.price("F-003", "525000")
        self.assert_held("tie", ["F-002", "F-003"])
        self.assertIn("tied", result(self.ws.read())["recommendation"])
        for ref in ("F-002", "F-003"):
            with self.assertRaisesRegex(Problem, "NO_UNIQUE_RESELECTION"):
                revise(self.ws, self.ws.read(), {"reselect": ref}, "No tie-break rule")
        self.price("F-003", "515000")
        self.assert_held("review", ["F-003"])
        self.apply(revise(self.ws, self.ws.read(), {"reselect": "F-003"}, "Price clarified")["result"])
        self.assertEqual(result(self.ws.read())["ranking"]["status"], "current")

    def test_other_option_loses_eligibility_even_if_winner_does_not_change(self):
        self.price("F-002", "550001")
        self.assert_held("review", ["F-003"])
        self.apply(revise(self.ws, self.ws.read(), {"reselect": "F-003"}, "Check fallback")["result"])
        self.assertIn("No other offer", self.ws.read()["brief"]["alternative"])

    def test_numeric_reviewer_rejects_an_in_budget_but_more_expensive_selection(self):
        spec = self.ws.read()["brief"]
        spec["nodes"]["F-003"]["value"] = "525001"
        # Simulate an older producer that only enforced the ceiling.
        spec["comparison"].pop("selection_rule")
        spec["comparison"].pop("reviewed_ranking")
        spec["question"] = "Which plan fits?"
        files = render(spec, compute(spec), 1)
        ledger = decode(files["ledger.json"])
        self.assertTrue(check(ledger, files["estimate.xlsx"]))
        ledger["selection"] = {"rule": "lowest_eligible", "options": spec["metrics"], "selected": "F-003"}
        self.assertFalse(check(ledger, files["estimate.xlsx"]))

    def test_saved_pilot_and_exact_boundaries(self):
        stored = decode((RECORDS / "brief.json").read_bytes())
        self.assertNotIn("selection_rule", stored["comparison"])
        for ref, value, expected, lowest in [
            ("F-003", "515000", "current", ["F-003"]),
            ("F-003", "525000", "tie", ["F-002", "F-003"]),
            ("F-003", "525000.0001", "reselect", ["F-002"]),
            ("F-003", "550000", "reselect", ["F-002"]),
            ("F-003", "550001", "reselect", ["F-002"]),
            ("F-001", "509999", "reselect", ["F-001"]),
            ("F-004", "510000", "review", ["F-003"]),
            ("F-002", "550001", "review", ["F-003"]),
            ("F-004", "509999", "none", []),
            ("F-002", None, "unknown", []),
        ]:
            with self.subTest(ref=ref, value=value):
                spec = deepcopy(stored)
                spec["nodes"][ref]["value"] = value
                r = compute(spec)
                self.assertEqual(r["ranking"]["status"], expected)
                self.assertEqual(r["ranking"]["lowest"], lowest)
                if expected != "current":
                    with self.assertRaisesRegex(Problem, "RANKING_REVIEW_REQUIRED"):
                        render(spec, r, 1)
        stored["question"] = "Which plan is suitable?"
        stored["nodes"]["F-002"]["value"] = "490000"
        self.assertNotIn("ranking", compute(stored))
        stored["comparison"]["selection_rule"] = "lowest_eligible"
        self.assertEqual(compute(stored)["ranking"]["status"], "reselect")
        stored["nodes"]["CR-001"]["op"] = "ge"
        with self.assertRaisesRegex(Problem, "INVALID_SELECTION_RULE"):
            compute(stored)
