"""Run the fictional billing rollout through evidence, repricing, refresh and export."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook
from pptx import Presentation

from nexusmith import ai_strategy
from nexusmith.brief import decode, encoded, require
from nexusmith.service import Service, request
from nexusmith.visuals import graphics
from nexusmith.workspace import Workspace
from tests.test_operations import command
from tests.trial_review import CONDITIONS, EXPECTED, score


def inputs():
    data = ai_strategy.example()
    case = next(c for c in data["cases"] if c["id"] == "tests")
    data["cases"] = [case]
    data["hourly_rate"]["amount"] = "3600"
    case["success"]["max_cost_per_request"] = "3500"
    scope = {"evaluation_set": case["evaluation_set"]}
    case["trial"] = {
        "criteria": ["reconcile", "rollback"],
        "results": {key: dict(scope, kind="acceptance", passed=True, ref=key + "@2")
                    for key in ("reconcile", "rollback")},
        "effects": {key: dict(scope, blocked=True, live_events=0, ref=key + "@2")
                    for key in ("writes", "dispatch", "notifications")},
    }
    return data


def assess(root, phase, data, expected):
    source, out = root / (phase + ".json"), root / phase
    source.write_bytes(encoded(data))
    command("ai-strategy", source, "--out", out)
    require(command("advice-check", out)["files_checked"] == 4, "INCOMPLETE_ANALYSIS")
    report = decode((out / "assessment.json").read_bytes())
    decision = report["decisions"][0]
    require((decision["ai"], decision["recommended"]) == expected, "UNEXPECTED_RECOMMENDATION")
    sheet = load_workbook(out / "working-paper.xlsx", read_only=True, data_only=True)
    try:
        names = [name for name in sheet.sheetnames if name.partition(" ")[2] == "Trial checks"]
        require(len(names) == 1, "MISSING_EVIDENCE")
        lines = list(sheet[names[0]].values)
        require(any("notifications" in line for line in lines), "MISSING_NOTIFICATION_CHECK")
        fee_sheet = next(name for name in sheet.sheetnames if name.endswith(" Fee limits"))
        require(list(sheet[fee_sheet].values)[1][2:] == (250, "381000", "1276", "generators", "1245.6"),
                "FEE_THRESHOLD_DRIFT")
    finally:
        sheet.close()
    return report


def proposal(data, report):
    case = data["cases"][0]
    option = next(row for row in report["options"] if row["kind"] == "ai")
    require(option["meets"] and report["decisions"][0]["ai"] == "adopt", "TRIAL_ON_HOLD")
    checks = option["trial_checks"]
    require(len(checks) == 5 and all(c["status"] == "passed" for c in checks), "INCOMPLETE_TRIAL")
    source = next(o for o in case["options"] if o["kind"] == "ai")
    fallback = next(o for o in report["options"] if o["kind"] == "non_ai")
    price = source["costs"]["model_fee_per_run"]
    calls = option["counts"]["executions"] + option["counts"]["retries"]
    fixed = sum(int(option["costs"][p]) for p in ("work", "review", "correction", "failure"))
    budget = int(case["success"]["max_cost_per_request"]) * option["counts"]["requests"]

    def fact(label, value, unit, basis):
        return {"label": label, "unit": unit, "value": str(value), "source": basis}

    def calc(label, unit, op, *parents):
        return {"label": label, "unit": unit, "op": op, "inputs": list(parents)}

    return {
        "title": "Billing test pilot", "question": "Should we fund the billing pilot?",
        "owner": "Engineering lead", "topics": ["finance", "A06", "devsecops", "roadmap"],
        "alternative": "Keep writing tests manually while procurement negotiates a cap on retry fees.",
        "challenge": "Retry charges could erase the savings. Stop if the pilot triggers a live action.",
        "pass": "Fund an isolated pilot. Require a new review before any production rollout.",
        "fail": "Choose shared test generators. Reconsider the pilot if its monthly cost falls below theirs.",
        "next": "Finance checks the fee limits. Engineering repeats isolation and rollback checks on each change.",
        "flow": ["Check evidence", "Run isolated trial", "Reconcile cost", "Review decision"],
        "metrics": ["E-001", "F-005", "CALC-003"],
        "nodes": {
            "F-001": fact("Price per run", price["amount"], "JPY/run", "Fictional rate card / run fee"),
            "F-002": fact("Executions with retries", calls, "run", "Counts / assistant"),
            "F-003": fact("Labour and exceptions", fixed, "JPY", "Costs / assistant / non-model items"),
            "F-004": fact("Monthly budget", budget, "JPY", "Decisions / monthly request cap"),
            "F-005": fact("Accuracy", option["accuracy"], "ratio", case["evaluation_set"]),
            "F-006": fact("Minimum accuracy", case["success"]["min_accuracy"], "ratio", "Pilot policy"),
            "F-007": fact("Generator cost", fallback["total_cost"], "JPY", "Costs / generators"),
            "CALC-001": calc("Usage fees", "JPY", "multiply", "F-001", "F-002"),
            "E-001": calc("Monthly pilot cost", "JPY", "add", "CALC-001", "F-003"),
            "CALC-003": calc("Savings vs generators", "JPY", "subtract", "F-007", "E-001"),
            "CR-001": calc("Within budget", "verdict", "le", "E-001", "F-004"),
            "CR-002": calc("Quality floor", "verdict", "ge", "F-005", "F-006"),
            "CR-003": calc("Cheaper than generators", "verdict", "lt", "E-001", "F-007"),
        },
    }


def check_export(case, root, report, total, expected):
    require(command("verify", case)["status"] == "ok", "UNVERIFIED_PROPOSAL")
    files = command("export", case, "--out", root)["files"]
    ledger = decode((root / "ledger.json").read_bytes())
    rows = ledger["entries"]
    model = next(row for row in report["options"] if row["kind"] == "ai")
    require(len(files) == 7 and rows["E-001"]["exact"] == model["total_cost"] == str(total),
            "COST_DRIFT")
    require(ledger["verdict"] == expected, "DECISION_DRIFT")
    passed = sum(rows[f"CR-{i:03}"]["exact"] is True for i in (1, 2, 3))
    deck = Presentation(root / "proposal.pptx")
    marks = graphics(deck)
    require(marks["visual.page-1.label-pass"][1].text == f"{passed} met", "COUNT_DRIFT")
    return passed


def exercise(root):
    data = inputs()
    trial = data["cases"][0]["trial"]
    trial["results"]["rollback"]["kind"] = "build"
    trial["effects"]["notifications"]["live_events"] = None
    held = assess(root, "incomplete", data, ("hold", "generators"))
    require(set(held["decisions"][0]["ai_reasons"]) == {"ACCEPTANCE_BUILD_ONLY", "SHADOW_UNKNOWN"},
            "MISSING_HOLD")
    trial["results"]["rollback"]["kind"] = "acceptance"
    trial["effects"]["notifications"]["live_events"] = 1
    incident = assess(root, "incident", data, ("hold", "generators"))
    require(incident["decisions"][0]["ai_reasons"] == ["SHADOW_LIVE_EFFECT"], "LIVE_EFFECT_MISSED")
    trial["effects"]["notifications"].update(live_events=0, ref="isolated-retest@3")
    reviewed = assess(root, "isolated", data, ("adopt", "assistant"))
    source, case = root / "brief.json", root / "workspace"
    source.write_bytes(encoded(proposal(data, reviewed)))
    run = command("run", source, "--customer", "fictional", "--project", "billing",
                  "--mode", "Auto", "--out", case)
    require(run["status"] == "ok", "PROJECT_FAILED")
    before = check_export(case, root / "before", reviewed, 411000, "pass")
    assistant = next(o for o in data["cases"][0]["options"] if o["kind"] == "ai")
    price = assistant["costs"]["model_fee_per_run"]
    price.update(amount="1300", basis="Fictional rate card / corrected run fee")
    revised = assess(root, "repriced", data, ("hold", "generators"))
    preview = command("preview", case, "F-001", price["amount"], "--reason", price["basis"])
    change = preview["result"]["change_id"]
    store = Workspace(case)
    result = Service(store, confirm=lambda *_: True).invoke(
        request(store.read(), "approval.record", challenge_id=change, response="approve")
    )
    require(result["status"] == "ok", "SIMULATION_FAILED")
    command("apply", case, change)
    delta = command("refresh", case)
    require(command("refresh", case, "--apply", delta["intent"])["status"] == "ok", "REFRESH_FAILED")
    after = check_export(case, root / "after", revised, 706000, "fail")
    require((before, after) == (3, 1), "UNEXPECTED_CRITERIA")
    return {"fictional": True, "human_approvals": 0, "passed_before": before, "passed_after": after}


class BillingPilot(unittest.TestCase):
    def test_correct_verdict_requires_a_quote_from_the_same_record(self):
        answer = {key: {"verdict": EXPECTED[key], "quote": text, "reason": "See the record."}
                  for key, text in CONDITIONS.items()}
        self.assertTrue(all(score(answer).values()))
        answer["west"]["quote"] = CONDITIONS["north"]
        answer["hill"]["verdict"] = "fail"
        answer["port"]["reason"] = " "
        self.assertEqual({k for k, passed in score(answer).items() if not passed}, {"west", "hill", "port"})

    def test_budget_is_inclusive_but_alternative_requires_strict_savings(self):
        data = inputs()
        case = data["cases"][0]
        price = case["options"][2]["costs"]["model_fee_per_run"]
        for fee, expected in (("1245.59", "adopt"), ("1245.6", "not_selected"),
                              ("1276", "not_selected"), ("1276.01", "hold"), (None, "hold")):
            with self.subTest(fee=fee):
                price["amount"] = fee
                decision = ai_strategy.analyze(data)["decisions"][0]
                self.assertEqual(decision["ai"], expected)
                self.assertEqual(decision["fee_limits"], {
                    "attempts": 250, "other_costs": "381000", "budget_at_most": "1276",
                    "alternative": "generators", "cheaper_below": "1245.6",
                })
        case["options"][2]["costs"]["work_minutes_per_execution"]["amount"] = None
        self.assertIsNone(ai_strategy.analyze(data)["decisions"][0]["fee_limits"])

    def test_qualification_incident_retest_and_price_correction(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, NEXUSMITH_AUTHORITY="", NEXUSMITH_KEY_REF=""):
            root = Path(tmp)
            summary = exercise(root)
            self.assertEqual(summary["human_approvals"], 0)
            self.assertEqual((root / "before/flow.drawio").read_bytes(), (root / "after/flow.drawio").read_bytes())
            original = json.loads((root / "before/ledger.json").read_bytes())
            self.assertEqual(original["entries"]["F-001"]["exact"], "120")
