"""An independent answer key for the fictional five-year modernization trial."""

import io
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from defusedxml import ElementTree
from openpyxl import load_workbook

from nexusmith.brief import ROOT, Problem, compute, digest, encoded
from nexusmith.cli import main
from nexusmith.specialists import inputs
from nexusmith.strategy import (
    assess,
    check,
    comparison_binding,
    evaluate,
    generate,
    impact,
    load,
    native,
)
from nexusmith.workspace import Workspace

# Frozen before running the amendment. No expected amount or impact is derived from the implementation.
BASE = {
    "retain": (300000000, 0, "failed"),
    "stage": (394000000, 36, "eligible"),
    "replace": (430000000, 24, "eligible"),
}
REVISED = {
    "retain": (300000000, 0, "failed"),
    "stage": (409000000, 51, "failed"),
    "replace": (380000000, 24, "eligible"),
}
AFFECTED = ["M02", "M03", "M04", "M05", "M06"]


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.example = ROOT / "examples/modernization.json"
        self.data = load(self.example)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def scenario(self, folder="baseline", previous=None, catalog=None):
        source = self.root / f"{folder}.json"
        source.write_bytes(encoded(self.data))
        output = self.root / folder
        args = SimpleNamespace(
            input=source,
            out=output,
            directory=output,
            previous=previous,
            catalog=catalog,
        )
        response = generate(args)
        self.assertEqual(check(args)["result"], response["result"])
        return output, response

    def test_specialists_receive_alternatives_and_versioned_scores_for_either_winner(
        self,
    ):
        for selected, expected in (("stage", BASE), ("replace", REVISED)):
            if selected == "replace":
                self.data["facts"]["F-015"].update(value="380000000", revision=2)
                self.data["facts"]["AS-028"].update(value="15", revision=2)
            assessment = assess(self.data)
            spec = native(self.data, assessment)
            report = compute(spec, {"F-015": 7, "F-003": 3})
            state = {
                "brief": spec,
                "audience": "internal",
                "content_rev": 1,
                "goal": "Compare",
                "outputs": [],
                "tasks": {"task": {"role": "B04"}},
            }
            packet = inputs(state, "task", report)
            comparison = packet["strategy_comparison"]
            rows = {r["ref"]: r for r in packet["evidence"]}
            self.assertEqual(set(comparison["options"]), set(expected))
            self.assertEqual(comparison["rules"]["cost"]["scale"], "F-003@3")
            self.assertEqual(
                comparison["options"]["replace"]["refs"]["cost"], "F-015@7"
            )
            for key, option in comparison["options"].items():
                refs = option["refs"]
                self.assertEqual(set(refs), {"cost", "months", "availability"})
                cost, months, status = expected[key]
                self.assertEqual(int(rows[refs["cost"]]["exact"]), cost)
                self.assertEqual(int(rows[refs["months"]]["exact"]), months)
                self.assertEqual(option["state"], status)
                values = [
                    Fraction(rows[refs[k]]["exact"])
                    for k in ("cost", "months", "availability")
                ]
                points = -values[0] / 10_000_000 - values[1] / 12 + values[2] / 10
                self.assertEqual(
                    option["points"], str(points) if status == "eligible" else None
                )
            self.assertNotIn("recommendation", packet)

    def test_stale_or_misleading_strategy_projection_is_rejected(self):
        report = assess(self.data)
        spec = native(self.data, report)
        for key, value in (("F-015", None), ("F-002", "9"), ("F-016", "2")):
            changed = deepcopy(spec)
            changed["nodes"][key]["value"] = value
            with self.assertRaisesRegex(Problem, "STALE_STRATEGY_COMPARISON"):
                compute(changed)
        for change in ("points", "refs", "weight"):
            changed = deepcopy(spec)
            bundle = changed["strategy_comparison"]
            group = bundle["comparison"]
            if change == "points":
                group["options"][1]["points"] = "9999"
            elif change == "refs":
                group["options"][2]["refs"]["cost"] = "F-404"
            else:
                group["rules"]["months"]["weight"] = "F-004"
            bundle["binding"] = comparison_binding(changed, group)
            with self.assertRaisesRegex(Problem, "STALE_STRATEGY_COMPARISON"):
                compute(changed)
        self.data["facts"]["F-015"]["value"] = "370000000"
        with self.assertRaisesRegex(Problem, "STRATEGY_MISMATCH"):
            native(self.data, report)

    def test_frozen_answers_before_and_after_external_price_amendment_and_delay(self):
        base, _ = self.scenario()
        self.data["facts"]["F-015"].update(value="380000000", revision=2)
        self.data["facts"]["AS-028"].update(value="15", revision=2)
        revised, result = self.scenario("revised", base)
        self.assertEqual(
            result["review"],
            {
                "steps": AFFECTED,
                "recommendation": True,
                "facts": ["AS-028", "F-015"],
                "manual_review": [],
                "changed_files": [
                    "brief.json",
                    "decision.md",
                    "faq.md",
                    "roadmap.drawio",
                    "strategy.xlsx",
                ],
            },
        )
        for folder, expected, selected, overlap in (
            (base, BASE, "stage", 30000000),
            (revised, REVISED, "replace", 45000000),
        ):
            report = load(folder / "assessment.json")
            actual = {
                r["id"]: (r["values"]["cost"], r["values"]["months"], r["state"])
                for r in report["options"]
            }
            self.assertEqual(actual, expected)
            self.assertEqual(report["result"]["selected"], selected)
            self.assertEqual(report["migration"]["double_cost"], overlap)
            self.assertEqual(
                sum(Fraction(y["cost"]) for y in report["migration"]["years"]),
                60000000 + overlap,
            )
            brief = load(folder / "brief.json")
            decision = compute(brief)
            self.assertEqual(decision["verdict"], "pass")
            self.assertEqual(
                decision["rows"][brief["metrics"][0]]["exact"],
                str(expected[selected][0]),
            )
            self.assertIn(selected, decision["recommendation"])
            for name in ("faq.md", "decision.md"):
                text = (folder / name).read_text()
                self.assertIn(f"Prefer {selected}", text)
                self.assertIn("Small price correction", text)
                self.assertIn("OrderAccepted", text)
                self.assertIn(str(expected[selected][0]), text)
            with (folder / "strategy.xlsx").open("rb") as raw:
                book = load_workbook(raw, data_only=True)
                self.assertEqual(book["Budget"]["B8"].value, overlap)
                for i, key in enumerate(("retain", "stage", "replace"), 2):
                    self.assertEqual(
                        tuple(book["Decision"][f"{col}{i}"].value for col in "BCH"),
                        expected[key],
                    )
                self.assertEqual(book["Facts"]["A2"].value, "AS-021@1")
                self.assertEqual(book["Risk"]["C2"].value, "M02")
                book.close()
        a, b = (
            load(d / "assessment.json")["migration"]["steps"] for d in (base, revised)
        )
        self.assertEqual(a[0], b[0])
        self.assertEqual([s["end"] for s in a], [6, 24, 28, 30, 33, 36])
        self.assertEqual([s["end"] for s in b], [6, 39, 43, 45, 48, 51])
        for diagram in ("as-is.drawio", "target.drawio"):
            self.assertEqual(
                (base / diagram).read_bytes(), (revised / diagram).read_bytes()
            )

    def test_sensitivity_and_missing_values_are_not_ranked(self):
        report = assess(self.data)
        self.assertEqual(
            [(s["selected"], s["changed"]) for s in report["sensitivity"]],
            [
                ("retain", True),
                ("replace", True),
                ("replace", True),
                ("stage", False),
                ("replace", True),
            ],
        )
        self.assertIsNone(report["options"][0]["points"])
        for ref in ("F-002", "F-001", "F-017", "F-015"):
            data = deepcopy(self.data)
            data["facts"][ref]["value"] = None
            result = evaluate(data)["result"]
            self.assertEqual(result["status"], "unknown", ref)
            self.assertIsNone(result["selected"])
        for field, value in (
            ("period", "FY2030"),
            ("basis", "Only implementation costs"),
            ("tax", "including"),
        ):
            data = deepcopy(self.data)
            data["options"][0][field] = value
            self.assertEqual(evaluate(data)["result"]["status"], "incomparable")
        for key, value in (("F-015", "394000000"), ("F-016", "36"), ("F-017", "9995")):
            self.data["facts"][key]["value"] = value
        folder, response = self.scenario()
        self.assertEqual(response["result"]["status"], "tie")
        self.assertEqual(response["status"], "needs_input")
        self.assertFalse((folder / "brief.json").exists())
        self.data["facts"]["F-001"]["value"] = "1"
        self.assertEqual(evaluate(self.data)["result"]["status"], "none")

    def test_same_revision_replayed_changed_input_rejected_only_decision_changes_reapprove(
        self,
    ):
        old, _ = self.scenario()
        _, same = self.scenario("copy", old)
        self.assertEqual(same["review"]["changed_files"], [])
        self.assertEqual(same["review"]["steps"], [])
        self.assertFalse(same["review"]["recommendation"])
        self.data["facts"]["F-015"]["value"] = "429000000"
        with self.assertRaisesRegex(Problem, "REVISION_CONFLICT"):
            self.scenario("bad", old)
        self.assertFalse((self.root / "bad").exists())
        self.data["facts"]["F-015"]["revision"] = 2
        _, unchanged = self.scenario("minor", old)
        self.assertFalse(unchanged["review"]["recommendation"])
        self.data["architecture"]["catalog"]["events"][0]["delivery"] = "at-most-once"
        with self.assertRaisesRegex(Problem, "REVISION_CONFLICT"):
            self.scenario("mutated", old)
        self.data["architecture"]["revision"] = 2
        _, amended = self.scenario("amended", old)
        self.assertEqual(amended["review"]["steps"], ["M02"])
        self.assertTrue(amended["review"]["recommendation"])
        self.data["project"] = "different-customer"
        with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
            self.scenario("wrong", old)

    def test_external_design_report_pin_scope_version_cycles_and_manual_fallback(self):
        a = self.data["architecture"]
        doc = a.pop("catalog")
        path = self.root / "external.json"
        doc["events"][1]["consumers"][0]["bounded_context"] = "Order"
        path.write_bytes(encoded(doc))
        a["catalog_digest"] = digest(doc)
        folder, _ = self.scenario(catalog=path)
        self.assertEqual(
            load(folder / "assessment.json")["architecture"]["warnings"][0]["code"],
            "CONTEXT_CYCLE",
        )
        path.write_bytes(encoded({**doc, "contexts": []}))
        with self.assertRaisesRegex(Problem, "CATALOG_DIGEST_MISMATCH"):
            self.scenario("changed", catalog=path)
        a["catalog"] = doc
        a.pop("catalog_digest")
        for key, value, code in (
            ("schema_version", 2, "UNSUPPORTED_CATALOG_VERSION"),
            ("contexts", ["Foreign"], "CATALOG_SCOPE"),
        ):
            original = doc[key]
            doc[key] = value
            with self.assertRaisesRegex(Problem, code):
                assess(self.data)
            doc[key] = original
        a["disclosure"] = "public"
        with self.assertRaisesRegex(Problem, "SCOPE_DENIED"):
            assess(self.data)
        a.update(disclosure="internal", method="report")
        folder, _ = self.scenario("manual")
        self.assertIn(
            "Unassessed scope: Live traffic", (folder / "risk.md").read_text()
        )

    def test_missing_and_withdrawn_findings_hold_decision_and_require_explicit_withdrawal(
        self,
    ):
        old = deepcopy(self.data)
        a = self.data["architecture"]
        a["revision"] = 2
        a["catalog"]["events"].pop()
        report = evaluate(self.data)
        finding = report["architecture"]["findings"]["GoodsAllocated"]
        self.assertEqual(finding["status"], "missing")
        self.assertEqual(report["result"]["status"], "unknown")
        a["findings"][1]["status"] = "withdrawn"
        report = evaluate(self.data)
        self.assertEqual(report["result"]["status"], "unknown")
        self.assertEqual(
            impact(old, self.data, evaluate(old), report)["steps"], ["M03"]
        )
        a["findings"].pop()
        with self.assertRaisesRegex(Problem, "EXPLICIT_WITHDRAWAL_REQUIRED"):
            impact(old, self.data, evaluate(old), evaluate(self.data))

    def test_documents_label_missing_inputs_and_explain_warnings_without_ranking_changes(
        self,
    ):
        events = self.data["architecture"]["catalog"]["events"]
        events[1]["consumers"][0]["bounded_context"] = "Order"
        self.data["architecture"]["allowed_contexts"].append("Billing")
        self.data["architecture"]["findings"][0]["status"] = "pending"
        self.data["architecture"]["findings"][1]["status"] = "withdrawn"
        for key, value in (
            ("F-010", None),
            ("F-015", None),
            ("F-007", None),
            ("F-005", None),
            ("F-019", "1"),
            ("F-020", "1"),
            ("AS-028", "30"),
        ):
            self.data["facts"][key]["value"] = value
        expected = evaluate(self.data)
        folder, response = self.scenario()
        self.assertEqual(response["result"], expected["result"])
        self.assertEqual(response["result"]["status"], "unknown")
        report = load(folder / "assessment.json")
        self.assertEqual(report["options"], expected["options"])
        self.assertIsNone(report["options"][2]["values"]["cost"])
        self.assertIsNone(report["rules"]["availability"]["limit"])
        notes = {
            name: (folder / name).read_text()
            for name in ("decision.md", "faq.md", "risk.md", "sales.md")
        }
        for name, text in notes.items():
            self.assertNotIn("None", text, name)
            self.assertNotIn("{", text, name)
        decision, faq = notes["decision.md"], notes["faq.md"]
        self.assertIn("limit not confirmed [F-007]", decision)
        self.assertIn("weight not confirmed [F-005]", decision)
        self.assertIn("cost not confirmed (unknown)", decision)
        self.assertIn("- The total cost for retain is not confirmed.", faq)
        self.assertIn("- The total cost for replace is not confirmed.", faq)
        self.assertNotIn("JPY not confirmed", faq)
        warnings = report["architecture"]["warnings"] + report["migration"]["warnings"]
        self.assertEqual(
            {w["code"] for w in warnings},
            {
                "CONTEXT_CYCLE",
                "MISSING_CONTEXT",
                "FINDING_PENDING",
                "FINDING_WITHDRAWN",
                "BUDGET_EXCEEDED",
                "STAFF_EXCEEDED",
                "HORIZON_EXCEEDED",
            },
        )
        for name in ("decision.md", "faq.md", "risk.md", "sales.md"):
            lines = [x for x in notes[name].splitlines() if x.startswith("- Review [")]
            self.assertEqual(len(lines), len(warnings), name)
            for warning, line in zip(warnings, lines):
                self.assertIn(f"[{warning['code']}]", line)
                for key in ("step", "event", "year"):
                    if key in warning:
                        self.assertIn(f"{key} {warning[key]}", line)
                for context in warning.get("contexts", []):
                    self.assertIn(context, line)
        risk = notes["risk.md"]
        self.assertIn(
            "- Review [FINDING_PENDING] The finding is not yet verified "
            "(step M02, event OrderAccepted).",
            risk,
        )
        self.assertIn("contexts Billing).", risk)
        self.assertIn("[BUDGET_EXCEEDED] Planned investment exceeds", risk)
        self.assertIn("[HORIZON_EXCEEDED] The plan runs past month 60.", risk)
        self.data["architecture"]["findings"][1]["status"] = "verified"
        events.pop()
        self.assertIn(
            "- Review [FINDING_MISSING] The finding's event is absent from the catalog "
            "(step M03, event GoodsAllocated).",
            self.scenario("missing")[0].joinpath("risk.md").read_text(),
        )

    def test_overruns_and_dependency_cycle(self):
        for key, value in (("F-019", "1"), ("F-020", "1"), ("AS-028", "30")):
            self.data["facts"][key]["value"] = value
        codes = {row["code"] for row in evaluate(self.data)["migration"]["warnings"]}
        self.assertEqual(
            codes, {"BUDGET_EXCEEDED", "STAFF_EXCEEDED", "HORIZON_EXCEEDED"}
        )
        steps = self.data["migration"]["steps"]
        steps[0]["after"] = ["M06"]
        with self.assertRaisesRegex(Problem, "SCHEDULE_CYCLE"):
            evaluate(self.data)
        steps[0]["after"] = []
        steps[3]["after"] = ["M01"]
        with self.assertRaisesRegex(Problem, "INVALID_STAGE_ORDER"):
            evaluate(self.data)

    def test_editable_outputs_are_private_and_previous_manual_edits_preserved(self):
        self.data["facts"]["F-001"]["source"] = "=HYPERLINK(1)"
        folder, _ = self.scenario()
        self.assertEqual(folder.stat().st_mode & 0o077, 0)
        book = load_workbook(folder / "strategy.xlsx", data_only=False)
        self.assertEqual(book["Budget"]["B8"].value, "=(Plan!E7-Plan!D3+1)*Facts!B43")
        self.assertEqual(book["Facts"]["E26"].data_type, "s")
        book.close()
        diagram = ElementTree.parse(folder / "as-is.drawio")
        labels = {
            n.get("id"): n.get("value") for n in diagram.findall(".//mxCell[@vertex]")
        }
        links = diagram.findall(".//mxCell[@edge]")
        self.assertIn("OrderAccepted", labels[links[0].get("source")])
        self.assertIn("Inventory", labels[links[0].get("target")])
        note = folder / "decision.md"
        note.write_text("Analyst annotation")
        with self.assertRaisesRegex(Problem, "OUTPUT_CHANGED"):
            check(SimpleNamespace(directory=folder))
        _, reply = self.scenario("new", folder)
        self.assertEqual(reply["review"]["manual_review"], ["decision.md"])
        self.assertEqual(reply["status"], "needs_input")
        self.assertEqual(note.read_text(), "Analyst annotation")
        with self.assertRaises(FileExistsError):
            self.scenario()
        note.unlink()
        note.symlink_to(folder / "risk.md")
        with self.assertRaises(OSError):
            check(SimpleNamespace(directory=folder))

    def test_cli_to_native_guided_question_gate(self):
        folder = self.root / "bundle"
        project = self.root / "workspace"
        for args in (
            ["strategy", str(self.example), "--out", str(folder)],
            ["strategy-check", str(folder)],
            [
                "run",
                str(folder / "brief.json"),
                "--customer",
                "fictional",
                "--project",
                "river",
                "--mode",
                "Guided",
                "--audience",
                "internal",
                "--out",
                str(project),
            ],
        ):
            with redirect_stdout(io.StringIO()) as log:
                main(args)
            result = json.loads(log.getvalue())
            self.assertIn(result["status"], ("ok", "needs_input"), result)
        state = Workspace(project).read()
        self.assertEqual(state["mode"], "Guided")
        self.assertFalse(state["confirmations"])
        self.assertFalse(state["bundle"])
        self.assertEqual(compute(state["brief"])["verdict"], "pass")
        self.assertEqual(state["brief"], native(self.data, assess(self.data)))

    @unittest.skipUnless(
        shutil.which("soffice"),
        "LibreOffice is needed for independent formula evaluation",
    )
    def test_external_recalculation_of_every_cached_formula(self):
        for name in ("before", "after"):
            if name == "after":
                self.data["facts"]["F-015"].update(value="380000000", revision=2)
                self.data["facts"]["AS-028"].update(value="15", revision=2)
            folder, _ = self.scenario(name)
            source = folder / "strategy.xlsx"
            output = self.root / f"recalculated-{name}"
            output.mkdir()
            subprocess.run(
                [
                    "soffice",
                    "-env:UserInstallation=" + (self.root / "office").as_uri(),
                    "--headless",
                    "--convert-to",
                    "xlsx",
                    "--outdir",
                    str(output),
                    str(source),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
            books = [
                load_workbook(path, read_only=True, data_only=values)
                for path, values in (
                    (source, False),
                    (source, True),
                    (output / source.name, True),
                )
            ]
            for book in books:
                self.addCleanup(book.close)
            formulas, original, recalculated = books
            total = 0
            for sheet in formulas:
                expected = list(original[sheet.title].values)
                observed = list(recalculated[sheet.title].values)
                for i, row in enumerate(sheet):
                    for j, cell in enumerate(row):
                        if cell.data_type != "f":
                            continue
                        total += 1
                        left, right = expected[i][j], observed[i][j]
                        location = (name, sheet.title, cell.coordinate)
                        if isinstance(left, (int, float)):
                            self.assertIsInstance(right, (int, float), location)
                            self.assertTrue(
                                math.isclose(left, right, abs_tol=1e-6, rel_tol=1e-12),
                                location,
                            )
                        else:
                            self.assertEqual(left, right, location)
            self.assertGreater(total, 200)
