"""Replay controlled, conflicting answers at both host boundaries with no provider calls."""

import io
import json
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from types import SimpleNamespace

from nexusmith import dissent
from nexusmith.brief import Problem, encoded
from nexusmith.changes import result
from nexusmith.cli import main
from nexusmith.service import produce
from nexusmith.specialists import inputs
from tests import test_parallel as fixture


class DissentTests(unittest.TestCase):
    def project(self, host="codex", *, matching=False):
        case = fixture.ParallelTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.host.name = host

        def conflicting(role, note):
            note["finding"] = (
                "The total includes migration."
                if role == "B04"
                else "Only incremental spend qualifies."
            )
            note["basis_refs"] = ["F-012@1", "CALC-001@1"]
            note["counterevidence"] = ["The signed quote excludes one-off costs."]

        case.host.hook = conflicting
        case.init(budget=4)
        first = case.run_team(max_runs=2)
        self.assertEqual(first["issues"][0]["code"], "RUN_LIMIT")
        state = case.ws.read()
        rows = sorted(state["submissions"].items())
        self.assertEqual(len(rows), 2)
        dimensions = {
            "period": "5 years",
            "scope": "total",
            "unit": "JPY",
            "assumption": "no escalation",
            "criterion": "budget",
        }
        claims = [
            {"task": key, "run": note["run_ref"], "dimensions": dict(dimensions)}
            for key, note in rows
        ]
        if not matching:
            claims[1]["dimensions"]["scope"] = "incremental"
        envelope = {
            "id": "DS-001",
            "project_uid": state["project_uid"],
            "content_rev": state["content_rev"],
            "disclosure": "internal",
        }
        record = {
            **envelope,
            "action": "open",
            "claims": claims,
            "severity": "major",
            "owner": "CFO",
            "needed": "Reconcile five-year total and the current-cost baseline.",
            "max_checks": 1,
            "budget": 2,
        }
        resolution = {
            **envelope,
            "action": "resolve",
            "reason": "Use the signed total-cost boundary.",
            "uncertainty": "Next year's renewal rates remain uncertain.",
            "dispositions": {claims[0]["run"]: "accept", claims[1]["run"]: "reject"},
        }
        check = {**envelope, "action": "check", "units": 2, "refs": ["CALC-001@1"]}
        return case, record, check, resolution

    def send(self, case, record):
        name = "dissent.json"
        (case.ws.inbox / name).write_bytes(encoded(record))
        args = SimpleNamespace(workspace=case.ws.root, record=name)
        return dissent.command(args)["result"]

    def test_recalculation_restart_and_disposition_reach_both_hosts_and_block_production(
        self,
    ):
        for host in ("codex", "claude"):
            with self.subTest(host=host):
                case, opening, check, resolution = self.project(host)
                row = self.send(case, opening)["item"]
                self.assertEqual(row["causes"], ["scope"])
                self.assertEqual(row["route"], "recalculate")
                self.assertEqual(
                    row["claims"][0]["basis_refs"], ["F-012@1", "CALC-001@1"]
                )
                self.assertTrue(row["claims"][0]["counterexamples"])
                with self.assertRaisesRegex(Problem, "CHECK_REQUIRED"):
                    self.send(case, resolution)
                with self.assertRaisesRegex(Problem, "UNRESOLVED_DISSENT"):
                    produce(case.ws, case.ws.read(), {})
                blocked = case.run_team()
                self.assertEqual(blocked["issues"][0]["code"], "UNRESOLVED_DISSENT")
                self.assertFalse(
                    any(p["stage"] == "production" for p in case.host.calls)
                )
                self.assertTrue(
                    all(
                        "dissent" not in p
                        for p in case.host.calls
                        if p["stage"] == "analysis"
                    )
                )
                for phase in ("synthesis", "challenge"):
                    packet = next(p for p in case.host.calls if p["stage"] == phase)
                    self.assertEqual(packet["dissent"][0]["claims"], row["claims"])
                observed = self.send(case, check)["item"]["checks"][0]["observations"][
                    0
                ]
                self.assertEqual(
                    (observed["ref"], observed["exact"]), ("CALC-001@1", "600000000")
                )
                self.assertTrue(self.send(case, check)["reused"])
                self.assertEqual(case.ws.read()["balance"], 2)
                with self.assertRaisesRegex(Problem, "CHECK_LIMIT"):
                    self.send(case, {**check, "refs": ["F-012@1"]})
                self.send(case, resolution)
                self.assertTrue(self.send(case, resolution)["reused"])
                self.assertTrue(self.send(case, check)["reused"])
                state = case.ws.read()
                dissent.require_settled(state)
                self.assertEqual(state["balance"], 2)
                for key, ticket in state["tasks"].items():
                    if ticket["role"] in ("O01", "Q01"):
                        summary = inputs(state, key, result(state))["dissent"][0][
                            "resolution"
                        ]
                        self.assertEqual(summary["reason"], resolution["reason"])
                        self.assertEqual(
                            summary["uncertainty"], resolution["uncertainty"]
                        )
                with redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(main(["dissent", str(case.ws.root)]), 0)
                self.assertEqual(
                    json.loads(log.getvalue())["result"][0]["resolution"][
                        "dispositions"
                    ],
                    resolution["dispositions"],
                )

    def test_unknown_cause_and_different_criterion_both_require_human_input(self):
        for host in ("codex", "claude"):
            case, opening, check, resolution = self.project(host, matching=True)
            item = self.send(case, opening)["item"]
            self.assertEqual((item["route"], item["causes"]), ("ask", ["unknown"]))
            with self.assertRaisesRegex(Problem, "HUMAN_ANSWER_REQUIRED"):
                self.send(case, check)
            with self.assertRaisesRegex(Problem, "INCOMPLETE_DISPOSITION"):
                self.send(case, {**resolution, "dispositions": {}})
            self.send(case, resolution)
            opening["id"] = "DS-002"
            opening["claims"][1]["dimensions"]["criterion"] = "continuity"
            self.assertEqual(self.send(case, opening)["item"]["route"], "ask")
            with self.assertRaisesRegex(Problem, "UNRESOLVED_DISSENT"):
                dissent.require_settled(case.ws.read())

    def test_budget_scope_approved_evidence_and_stale_runs(self):
        case, opening, check, _ = self.project()
        bad = deepcopy(opening)
        bad["claims"][1]["run"] = "RUN-999@1"
        with self.assertRaisesRegex(Problem, "STALE_SUBMISSION"):
            self.send(case, bad)
        with self.assertRaisesRegex(Problem, "BUDGET_EXCEEDED"):
            self.send(case, {**opening, "budget": 5})
        opening["claims"][1]["dimensions"].update(
            period="1 year", assumption="index-linked", unit="JPY/year"
        )
        item = self.send(case, opening)["item"]
        self.assertEqual(item["route"], "evidence")
        self.assertEqual(set(item["causes"]), {"period", "scope", "assumption", "unit"})
        for changes, code in (
            ({"units": 3}, "BUDGET_EXCEEDED"),
            ({"refs": ["F-999@1"]}, "SCOPE_DENIED"),
            ({"disclosure": "external"}, "SCOPE_DENIED"),
            ({}, "EVIDENCE_REQUIRED"),
            ({"project_uid": "other-case"}, "STALE_REVISION"),
        ):
            with self.assertRaisesRegex(Problem, code):
                self.send(case, {**check, **changes})
        self.assertEqual(case.ws.read()["balance"], 4)
        item = self.send(case, {**check, "refs": ["F-013@1"]})["item"]
        self.assertIn("source", item["checks"][0]["observations"][0])
        state = case.ws.read()
        state["content_rev"] += 1
        self.assertEqual(dissent.current(state), [])
        with self.assertRaisesRegex(Problem, "UNRESOLVED_DISSENT"):
            dissent.require_settled(state)
