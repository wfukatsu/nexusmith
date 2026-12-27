"""Exercise real CLI inputs, immutable analyst copies and contract version holds."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import openpyxl

from nexusmith import advice_pack as pack
from nexusmith import counsel_review as legal
from nexusmith import data_strategy, finops
from nexusmith.brief import Problem, decode, digest, encoded
from nexusmith.cli import main


def response(ref="Q1@1"):
    return {"request": ref, "kind": "counsel", "respondent": "Reviewer",
            "answered": "2026-12-15", "expires": "2026-12-24", "open": [],
            "conditions": "Pilot files only", "reference": "Reply A, section 1",
            "answer": "Review scope is limited to the inventory."}


class PrivateAdvice(unittest.TestCase):
    def rendered_rows(self, files, name):
        """Compare the exported table cells, independently of assessment.json."""
        text = files["working-paper.md"].decode().split(f"## {name}\n\n", 1)[1].split("\n\n", 1)[0]
        markdown = [tuple(line[2:-2].split(" | ")) for line in text.splitlines()[2:]]
        book = openpyxl.load_workbook(io.BytesIO(files["working-paper.xlsx"]), read_only=True)
        try:
            sheet = next(sheet for sheet in book if sheet.title[3:] == name)
            excel = [tuple(map(str, row)) for row in sheet.iter_rows(min_row=2, values_only=True)]
        finally:
            book.close()
        self.assertEqual(markdown, excel)
        return excel

    def test_integration_policy_follows_version_choice_in_both_exports(self):
        case = data_strategy.example()
        scalar = next(option for option in case["options"] if option["id"] == "scalar")
        for version, selected in (("3.16", "scalar"), ("3.17", "merge"), ("3.18", None)):
            with self.subTest(version=version):
                scalar["version"] = version
                files = pack.documents("data-strategy", case)
                expected = []
                if selected:
                    plan = next(o["integration"] for o in case["options"] if o["id"] == selected)
                    expected.append((selected, plan["policy"], plan["component"], plan["operator"]))
                self.assertEqual(self.rendered_rows(files, "Integration"), expected)

    def test_uncertain_fx_withholds_sensitivity_but_valid_reversal_is_visible(self):
        case = finops.example()
        case["options"] = [o for o in case["options"] if o["id"] in ("OPT-AWS", "OPT-HYBRID")]
        case["hold_on_rank_reversal"] = True
        valid = self.rendered_rows(pack.documents("finops", case), "Sensitivity Checks")
        reversal = next(r for r in valid if r[0] == "SENS-EGRESS-2X")
        self.assertEqual((reversal[5], reversal[7]), ("OPT-HYBRID", "Yes"))
        for field in ("source", "rate"):
            with self.subTest(missing=field):
                changed = deepcopy(case)
                changed["exchange_rates"]["USD"][field] = None
                files = pack.documents("finops", changed)
                rows = self.rendered_rows(files, "Sensitivity Checks")
                self.assertEqual([r[0] for r in rows], [r[0] for r in valid])
                for row in rows:
                    self.assertEqual(row[5:], ("HELD", "Unverified", "Unverified"))

    def test_delayed_refresh_only_adds_unbooked_amount_to_exported_cost(self):
        for planned, paid, booked in (
            (5, 5, 9_000_000), (5, 4, 24_000_000), (6, 5, 24_000_000), (6, 5, 9_000_000), (None, 5, 0),
        ):
            with self.subTest(planned=planned, paid=paid, booked=booked):
                case = finops.example()
                option = next(o for o in case["options"] if o["id"] == "OPT-ONPREM")
                option["equipment_assets"][0].update(lifecycle_years=3, planned_refresh_year=planned)
                refresh = next(c for c in option["cost_items"] if c["id"] == "OP-REF-01")
                refresh.update(unit_price=str(booked), active_years=[paid])
                files = pack.documents("finops", case)
                costs = self.rendered_rows(files, "Option Comparison")
                row = next(r for r in costs if r[0] == "OPT-ONPREM")
                self.assertEqual(int(row[6]) - int(row[5]), 24_000_000 - booked)
                rows = self.rendered_rows(files, "Sensitivity Checks")
                self.assertGreater(len(rows), 1)
                for row in rows:
                    self.assertEqual(row[5:], ("HELD", "Unverified", "Unverified"))

    def test_json_overflow(self):
        for raw in ("1e10000", "-1e999999", '{"field":[1e400]}', "NaN", "Infinity", "-Infinity",
                    '{"x":1,"x":2}'):
            with self.subTest(raw=raw), self.assertRaises(Problem):
                decode(raw)
        self.assertEqual(decode('[1e-2, 1e308, "1e10000"]'), [0.01, 1e308, "1e10000"])
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            src = Path(tmp) / "input.json"
            dest = Path(tmp) / "review"
            src.write_text('{"price":1e10000}')
            self.assertNotEqual(main(["counsel-review", str(src), "--out", str(dest)]), 0)
            self.assertFalse(dest.exists())
            self.assertIn("INVALID_REQUEST", log.getvalue())

    def test_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "review"
            case = legal.example()
            case["preparation"] = ["=5+5", "https://example.invalid/", "<em>|COPY</em>"]
            made = pack.build("counsel-review", case, dest)
            self.assertEqual(made["manifest"], pack.verify(dest)["manifest"])
            book = openpyxl.load_workbook(dest / "working-paper.xlsx")
            sheet = book.worksheets[-1]
            self.assertEqual(sheet["A2"].data_type, "s")
            self.assertIsNone(sheet["A3"].hyperlink)
            self.assertNotIn("<em>", (dest / "working-paper.md").read_text())
            with self.assertRaises(Problem):
                pack.build("counsel-review", case, dest)
            (dest / "working-paper.md").write_text("Approved")
            with self.assertRaises(Problem):
                pack.verify(dest)

    def test_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            for topic in pack.TOPICS:
                with self.subTest(topic=topic), redirect_stdout(io.StringIO()) as log:
                    dest = Path(tmp) / topic
                    self.assertEqual(main([topic, "--example", "--out", str(dest)]), 0, log.getvalue())
                    self.assertEqual(pack.verify(dest)["manifest"], json.loads(log.getvalue())["manifest"])
                    if topic == "data-strategy":
                        self.assertTrue((dest / "data-flow.mmd").read_text().startswith("flowchart"))

    def test_simulations_never_approve(self):
        case = legal.example()
        case["responses"] = [response(), response("Q2@1")]
        for kind in ("simulation", "hypothesis", "counsel"):
            case["responses"][0]["kind"] = kind
            result = legal.analyze(case)
            self.assertFalse(result["authorized"])
            self.assertEqual(len(result["pending_consultation"]), 2)
        case["responses"][0]["request"] = "Q1@2"
        with self.assertRaises(Problem):
            legal.analyze(case)

    def test_relevance(self):
        case = legal.example()
        case["responses"] = [response(), response("Q2@1")]
        version = deepcopy(case["versions"][0])
        version["version"] = "draft-2"
        case["versions"].append(version)
        with patch.object(legal, "attested", return_value=True):
            self.assertEqual(legal.analyze(case)["pending_consultation"], [])
            for field in ("location", "text"):
                edited = deepcopy(case)
                edited["versions"][-1]["clauses"]["rights"][field] = "revised"
                self.assertEqual(legal.analyze(edited)["pending_consultation"], case["requests"][1]["blocks"])
            for field in ("scope", "jurisdiction"):
                changed = deepcopy(case)
                changed["versions"][-1][field] = None
                self.assertEqual(len(legal.analyze(changed)["pending_consultation"]), 2)
            case["responses"][0]["expires"] = "2026-12-19"
            self.assertEqual(legal.analyze(case)["findings"], ["Q1@1: response expired"])
            case["requests"].append(dict(case["requests"][0], id="Q1@2", version="draft-2"))
            self.assertEqual(legal.analyze(case)["findings"], ["Q1@2: awaiting counsel"])

    def test_grant_binds_reply(self):
        case = legal.example()
        case["fictional"] = False
        reply = response()
        case["responses"] = [reply]
        grant = {"project_id": case["project"], "permissions": ["read", "counsel"],
                 "subject": reply["respondent"],
                 "counsel_response": digest([case["project"], case["versions"][0], case["requests"][0], reply])}
        with patch.dict(legal.os.environ, NEXUSMITH_AUTHORITY="/offline"), \
                patch.object(legal, "read_authority"), patch.object(legal, "signed", return_value=grant):
            self.assertEqual(legal.analyze(case)["pending_consultation"], case["requests"][1]["blocks"])
            reply["conditions"] = "All files"
            self.assertEqual(len(legal.analyze(case)["pending_consultation"]), 2)
            self.assertFalse(legal.analyze(decode(encoded(case)))["authorized"])
