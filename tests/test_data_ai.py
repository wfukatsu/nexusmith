import copy
import json
import unittest
from fractions import Fraction

from nexusmith import ai_strategy, data_strategy
from nexusmith.brief import Problem


def table(result, name):
    found = next(t for t in result["tables"] if t["name"] == name)
    return [dict(zip(found["headers"], row)) for row in found["rows"]]


class Engine(unittest.TestCase):
    module = None

    def setUp(self):
        self.data = self.module.example()

    def run_engine(self, data=None):
        data = self.data if data is None else data
        before = copy.deepcopy(data)
        result = self.module.analyze(data)
        self.assertEqual(data, before)
        # Round-trips through strict JSON and offers the keys the shared renderers rely on.
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertIn(result["status"], ("ok", "held"))
        self.assertTrue(result["summary"].isascii())
        self.assertTrue(all(isinstance(f, str) for f in result["findings"]))
        for sheet in result["tables"]:
            self.assertLessEqual(len(sheet["name"]), 31)
            self.assertTrue(all(len(row) == len(sheet["headers"]) for row in sheet["rows"]))
            self.assertTrue(all(type(c) in (str, int) for row in sheet["rows"] for c in row))
        return result

    def rejects(self, code, data=None):
        with self.assertRaises(Problem) as caught:
            self.module.analyze(self.data if data is None else data)
        self.assertEqual(caught.exception.code, code)


class DataStrategyTests(Engine):
    module = data_strategy

    def option(self, key):
        return next(o for o in self.data["options"] if o["id"] == key)

    def held(self, code):
        result = self.run_engine()
        self.assertEqual(result["status"], "held")
        self.assertIn(code, [h["code"] for h in result["holds"]])
        self.assertEqual(result["decision"], {"selected": None, "kind": None, "scalar": "hold",
                                              "rule": "eligible_then_lowest_cost_then_preferred_score"})
        self.assertEqual((result["migration"], result["poc"], result["integration"]["component"]), ([], None, None))
        self.assertEqual(table(result, "Integration"), [])
        self.assertNotIn("HUB", result["diagram"]["source"])
        return result

    def test_inventory_separates_unconfirmed_fields_from_facts(self):
        result = self.run_engine()
        self.assertIn({"asset": "customers", "field": "owner"}, result["unconfirmed"])
        self.assertIn({"asset": "shipments", "field": "retention_years"}, result["unconfirmed"])
        self.assertEqual(len(result["unconfirmed"]), 5)
        rows = {r["Asset"]: r for r in table(result, "Assets")}
        self.assertEqual(rows["customers"]["Owner"], "UNCONFIRMED")
        self.assertEqual(rows["customers"]["Unconfirmed fields"],
                         "owner, quality_issues, consistency, freshness_seconds")
        # A confirmed empty list is a fact ("none reported"), not a gap.
        self.assertEqual(rows["shipments"]["Quality issues"], "None reported")
        self.assertEqual((rows["orders"]["Owner"], rows["orders"]["Unconfirmed fields"]), ("Sales operations", ""))

    def test_three_options_share_requirements_roles_and_versioned_sources(self):
        result = self.run_engine()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["decision"]["selected"], "scalar")
        self.assertEqual(result["decision"]["scalar"], "adopt")
        self.assertEqual({o["kind"] for o in result["options"]}, {"status_quo", "scalar", "non_scalar"})
        judged = {(e["option"], e["requirement"]) for e in result["evaluations"]}
        self.assertEqual(judged, {(o, r) for o in ("keep", "scalar", "merge") for r in ("R1", "R2")})
        self.assertEqual({o["verdict"] for o in result["options"] if o["option"] != "keep"}, {"eligible"})
        for row in result["options"]:
            self.assertNotEqual(row["proposer"], row["evaluator"])
        chosen = next(o for o in result["options"] if o["option"] == "scalar")
        self.assertEqual([(s["version"], s["primary"]) for s in chosen["sources"]], [("3.16", True)])
        self.assertTrue(chosen["constraints"])
        self.assertEqual(chosen["monthly_cost"], "600000")
        self.assertIn(["scalar", "S-SDB-316", "Synthetic ScalarDB 3.16 specification sheet", "3.16", "yes",
                       "table 4"], next(t for t in result["tables"] if t["name"] == "Sources")["rows"])

    def test_policy_diagram_migration_and_poc_conditions(self):
        result = self.run_engine()
        self.assertEqual(result["integration"]["component"], "Transaction layer")
        self.assertEqual(
            table(result, "Integration"),
            [{"Selected": "scalar", "Policy": "Route order and stock writes through one transaction layer",
              "Component": "Transaction layer", "Operator": "Platform team"}],
        )
        diagram = result["diagram"]
        self.assertEqual(diagram["format"], "mermaid")
        self.assertTrue(diagram["source"].startswith("flowchart LR\n"))
        self.assertIn('subgraph B3["Responsible: UNCONFIRMED"]', diagram["source"])
        self.assertIn("Platform team", diagram["boundaries"])
        hops = [(e["from"], e["to"]) for e in diagram["edges"]]
        self.assertEqual(hops, [("A1", "HUB"), ("HUB", "A2"), ("A2", "A3"), ("A4", "A1")])
        self.assertEqual([m["step"] for m in result["migration"]], [1, 2])
        self.assertTrue(all(m["rollback"] and m["exit"] for m in result["migration"]))
        poc = result["poc"]
        self.assertEqual((poc["version"], poc["max_weeks"], poc["max_cost"]), ("3.16", "6", "3000000"))
        self.assertEqual([p["requirement"] for p in poc["pass"]], ["R1"])
        self.assertEqual(len(poc["stop"]), 4)
        self.assertEqual({r["Type"] for r in table(result, "PoC")}, {"pass", "stop"})

    def test_labels_cannot_break_the_diagram(self):
        self.data["assets"][0]["name"] = 'Orders"] --> X["'
        source = self.run_engine()["diagram"]["source"]
        self.assertIn('A1["Orders#quot;] --> X[#quot; / PostgreSQL"]', source)

    def test_relaxed_consistency_reverses_adoption(self):
        self.data["requirements"][0]["mandatory"] = False
        for asset in self.data["assets"][:2]:
            asset["consistency"] = "eventual"
        result = self.run_engine()
        self.assertEqual(result["status"], "ok")
        self.assertEqual((result["decision"]["selected"], result["decision"]["scalar"]), ("keep", "reject"))
        self.assertEqual((result["migration"], result["poc"]), ([], None))
        self.assertNotIn("HUB", result["diagram"]["source"])

    def test_product_version_change_reverses_adoption(self):
        self.option("scalar")["version"] = "3.17"
        result = self.run_engine()
        self.assertEqual(result["status"], "ok")
        self.assertEqual((result["decision"]["selected"], result["decision"]["scalar"]), ("merge", "reject"))
        fit = next(e for e in result["evaluations"] if (e["option"], e["requirement"]) == ("scalar", "R1"))
        self.assertEqual((fit["result"], fit["version"], fit["source"]), ("fails", "3.17", "S-SDB-317"))
        self.assertEqual(result["poc"]["option"], "merge")

    def test_missing_material_holds_the_decision(self):
        cases = {
            "NO_SPEC_FOR_VERSION": lambda: self.option("scalar").update(version="3.18"),
            "NO_PRIMARY_SOURCE_FOR_VERSION":
                lambda: self.option("scalar")["specs"]["3.16"]["sources"][0].update(primary=False),
            "NOT_DOCUMENTED": lambda: self.option("merge")["specs"]["design-1"]["capabilities"].clear(),
            "UNCONFIRMED_REQUIREMENT_BASIS": lambda: self.data["assets"][1].update(consistency=None),
            "COST_UNKNOWN": lambda: self.option("merge")["monthly_cost"].update(amount=None),
        }
        for code, change in cases.items():
            with self.subTest(code):
                self.setUp()
                change()
                result = self.held(code)
                self.assertTrue(any(f.startswith(code + ":") for f in result["findings"]))

    def test_source_for_another_version_is_not_evidence(self):
        self.option("scalar")["specs"]["3.16"]["sources"][0]["version"] = "3.15"
        result = self.held("NO_PRIMARY_SOURCE_FOR_VERSION")
        scalar = next(o for o in result["options"] if o["option"] == "scalar")
        self.assertEqual(scalar["verdict"], "undetermined")

    def test_unknown_cost_is_never_ranked_as_zero(self):
        self.option("scalar")["monthly_cost"]["amount"] = None
        result = self.held("COST_UNKNOWN")
        row = next(r for r in table(result, "Options") if r["Option"] == "scalar")
        self.assertEqual(row["Monthly cost"], "UNKNOWN")

    def test_no_eligible_option_and_exact_ties_hold(self):
        for option in self.data["options"]:
            for spec in option["specs"].values():
                spec["capabilities"]["atomic_commit_postgresql_mysql"]["support"] = "no"
        self.held("NO_ELIGIBLE_OPTION")
        self.setUp()
        self.option("merge")["monthly_cost"]["amount"] = "600000.0"
        self.option("merge")["specs"]["design-1"]["metrics"]["stock_lag_seconds"]["value"] = "60"
        self.held("TIED_OPTIONS")

    def test_preferred_requirement_breaks_a_price_tie(self):
        self.option("merge")["monthly_cost"]["amount"] = "600000"
        self.option("scalar")["specs"]["3.16"]["metrics"]["stock_lag_seconds"]["value"] = "60.5"
        self.assertEqual(self.run_engine()["decision"]["selected"], "merge")

    def test_invalid_input_is_rejected_with_fixed_codes(self):
        cases = {
            "INVALID_ROLES": lambda d: d["roles"].update(evaluator=" data architect (PROPOSAL) "),
            "MISSING_OPTION_KIND": lambda d: d["options"][2].update(kind="scalar"),
            "INVALID_MIGRATION": lambda d: d["options"][1]["migration"].pop(),
            "INVALID_INTEGRATION": lambda d: d["options"][0]["integration"].update(component="Layer"),
            "INVALID_REQUIREMENT": lambda d: d["requirements"][0].update(assets=["missing"]),
            "INVALID_SOURCE": lambda d: d["options"][1]["specs"]["3.16"]["metrics"]["stock_lag_seconds"].update(
                source="S-NONE"),
            "INVALID_ASSET": lambda d: d["assets"][0].update(freshness_seconds=5),
            "INVALID_COST": lambda d: d["options"][1]["monthly_cost"].update(amount="-1"),
            "INVALID_FLOW": lambda d: d["flows"][0].update(target="orders"),
            "INVALID_POC": lambda d: d["poc"].update(max_weeks="0"),
            "INVALID_CURRENCY": lambda d: d.update(currency="yen"),
            "INVALID_DATA_STRATEGY": lambda d: d.pop("flows"),
        }
        for code, change in cases.items():
            with self.subTest(code):
                data = data_strategy.example()
                change(data)
                self.rejects(code, data)
        self.rejects("INVALID_DATA_STRATEGY", [])

    def test_exact_decimal_helpers(self):
        self.assertEqual(data_strategy.exact(Fraction("0.1") + Fraction("0.2")), "0.3")
        self.assertEqual(data_strategy.exact(Fraction(1, 3)), "1/3")
        self.assertEqual(data_strategy.exact(Fraction(-5, 4)), "-1.25")
        self.assertEqual(data_strategy.shown(Fraction(1, 8), 2), "0.13")
        self.assertEqual(data_strategy.shown(Fraction(-1, 1000), 2), "0")
        self.assertIsNone(data_strategy.exact(None))


class AiStrategyTests(Engine):
    module = ai_strategy

    def ai(self, case=0):
        return self.data["cases"][case]["options"][2]

    def outcome(self, result, case, option):
        return next(o for o in result["options"] if (o["case"], o["option"]) == (case, option))

    def held(self, code, case="support"):
        result = self.run_engine()
        self.assertEqual(result["status"], "held")
        decision = next(d for d in result["decisions"] if d["case"] == case)
        self.assertEqual(decision["ai"], "hold")
        self.assertIn(code, decision["ai_reasons"])
        self.assertNotEqual(decision["recommended"], self.ai(0 if case == "support" else 1)["id"])
        self.assertIn(case, result["summary"])
        return result

    def test_same_target_and_success_conditions_for_three_approaches(self):
        result = self.run_engine()
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(d["case"], d["kind"], d["recommended"], d["ai"]) for d in result["decisions"]],
                         [("support", "business", "drafts", "adopt"), ("tests", "development", "assistant", "adopt")])
        for case in ("support", "tests"):
            self.assertEqual([o["kind"] for o in result["options"] if o["case"] == case],
                             ["current", "non_ai", "ai"])
            self.assertEqual(len({o["counts"]["requests"] for o in result["options"] if o["case"] == case}), 1)
        self.assertEqual(result["decisions"][0]["success"], {"min_accuracy": "0.9", "max_cost_per_request": "700"})
        self.assertEqual(self.outcome(result, "support", "manual")["reasons"], ["COST_OVER_LIMIT"])

    def test_counts_and_costs_are_separated_and_exact(self):
        result = self.run_engine()
        drafts = self.outcome(result, "support", "drafts")
        self.assertEqual(drafts["counts"], {"requests": 1000, "executions": 1000, "retries": 120,
                                            "corrections": 90, "human_fallbacks": 40})
        self.assertEqual(drafts["unassisted"], 870)
        # model (1000+120)*30; work 1000*1/60*4000; review 1000*3/60*4000;
        # correction 90*8/60*4000; failure 40*(12/60*4000+500)
        self.assertEqual(drafts["costs"], {"model": "33600", "work": "200000/3", "review": "200000",
                                           "correction": "48000", "failure": "52000"})
        self.assertEqual(Fraction(drafts["total_cost"]), 33600 + Fraction(200000, 3) + 200000 + 48000 + 52000)
        self.assertEqual(Fraction(drafts["cost_per_request"]), Fraction(drafts["total_cost"]) / 1000)
        self.assertEqual(drafts["accuracy"], "0.94")
        row = next(r for r in table(result, "Costs") if r["Option"] == "drafts")
        self.assertEqual((row["Model"], row["Work"], row["Failure"]), ("33600", "66666.67", "52000"))
        basis = [r for r in table(result, "Cost basis") if r["Option"] == "drafts"]
        self.assertEqual(len(basis), 6)
        self.assertTrue(all(r["Basis"] for r in table(result, "Cost basis")))
        self.assertEqual(table(result, "Cost basis")[-1]["Item"], "hourly_rate")

    def test_measured_reduction_requires_measured_baseline_and_option(self):
        result = self.run_engine()
        drafts = self.outcome(result, "support", "drafts")
        manual = self.outcome(result, "support", "manual")
        expected = 1 - Fraction(drafts["cost_per_request"]) / Fraction(manual["cost_per_request"])
        self.assertEqual(Fraction(drafts["reduction"]["measured"]), expected)
        self.assertIsNone(drafts["reduction"]["projected"])
        self.assertEqual(drafts["reduction"]["claimed_unverified"], "0.5")

        self.ai()["evidence"] = "estimated"
        held = self.held("NOT_MEASURED")
        drafts = self.outcome(held, "support", "drafts")
        self.assertIsNone(drafts["reduction"]["measured"])
        self.assertEqual(Fraction(drafts["reduction"]["projected"]), expected)
        row = next(r for r in table(held, "Reductions") if r["Option"] == "drafts")
        self.assertEqual((row["Measured"], row["Claimed (unverified)"]), ("", "0.5"))
        self.assertTrue(row["Projected (not a result)"])
        self.assertTrue(any("no measured reduction for drafts" in f for f in held["findings"]))

        self.setUp()
        self.data["cases"][0]["options"][0]["evidence"] = "estimated"
        result = self.run_engine()
        self.assertIsNone(self.outcome(result, "support", "drafts")["reduction"]["measured"])
        self.assertIsNone(self.outcome(result, "support", "templates")["reduction"]["measured"])

    def test_accuracy_shortfall_holds_and_falls_back(self):
        self.ai()["quality"]["correct"] = 179
        result = self.held("ACCURACY_BELOW_TARGET")
        self.assertEqual(result["decisions"][0]["recommended"], "templates")
        self.assertEqual(result["decisions"][1]["ai"], "adopt")
        self.ai()["quality"]["correct"] = 180
        self.assertEqual(self.run_engine()["status"], "ok")

    def test_unmeasured_accuracy_holds(self):
        self.ai()["quality"] = {"evaluated": None, "correct": None}
        result = self.held("ACCURACY_UNMEASURED")
        self.assertIsNone(self.outcome(result, "support", "drafts")["accuracy"])

    def test_cost_overrun_holds(self):
        self.ai()["costs"]["model_fee_per_run"]["amount"] = "300"
        result = self.held("COST_OVER_LIMIT")
        self.assertGreater(Fraction(self.outcome(result, "support", "drafts")["cost_per_request"]), 700)

    def test_unknown_billing_is_not_zero(self):
        self.ai()["costs"]["model_fee_per_run"]["amount"] = None
        result = self.held("COST_UNKNOWN")
        drafts = self.outcome(result, "support", "drafts")
        self.assertEqual(drafts["unknown_costs"], ["model_fee_per_run"])
        self.assertIsNone(drafts["costs"]["model"])
        self.assertEqual(drafts["costs"]["review"], "200000")
        self.assertIsNone(drafts["total_cost"])
        self.assertIsNone(drafts["cost_per_request"])
        self.assertEqual(drafts["reduction"], {"measured": None, "projected": None, "claimed_unverified": "0.5"})
        row = next(r for r in table(result, "Costs") if r["Option"] == "drafts")
        self.assertEqual((row["Model"], row["Unknown prices"]), ("UNKNOWN", "model_fee_per_run"))
        option = next(r for r in table(result, "Options") if r["Option"] == "drafts")
        self.assertEqual((option["Cost per request"], option["Total cost"]), ("UNKNOWN", "UNKNOWN"))
        self.assertTrue(any("not counted as zero" in f for f in result["findings"]))

    def test_disclosure_not_permitted_or_unconfirmed_holds(self):
        self.data["cases"][0]["input_classes"].append("customer_identity")
        result = self.held("DISCLOSURE_NOT_PERMITTED")
        self.assertEqual(result["rollout"][0]["blocked_inputs"], ["customer_identity"])
        self.setUp()
        self.ai()["rollout"]["allowed_inputs"] = None
        result = self.held("DISCLOSURE_UNCONFIRMED")
        self.assertIsNone(result["rollout"][0]["blocked_inputs"])
        self.assertEqual(table(result, "Rollout")[0]["Allowed inputs"], "UNKNOWN")

    def test_rollout_plan_names_inputs_stops_reviewer_and_rollback(self):
        plans = self.run_engine()["rollout"]
        self.assertEqual([p["status"] for p in plans], ["adopt", "adopt"])
        for plan in plans:
            self.assertTrue(plan["allowed_inputs"] and plan["review_owner"] and plan["rollback"])
            self.assertEqual(set(plan["stop"]), {"wrong_answer", "confidential_input"})
        self.assertEqual((plans[0]["gates"], plans[0]["code_gate"]), (None, None))
        self.assertEqual((plans[1]["gates"]["review_approvals"], plans[1]["code_gate"]), (1, "passed"))
        for field in ("stop", "review_owner", "rollback", "allowed_inputs"):
            with self.subTest(field):
                data = ai_strategy.example()
                del data["cases"][0]["options"][2]["rollout"][field]
                self.rejects("INVALID_ROLLOUT", data)
        data = ai_strategy.example()
        del data["cases"][0]["options"][2]["rollout"]["stop"]["confidential_input"]
        self.rejects("INVALID_ROLLOUT", data)
        data = ai_strategy.example()
        data["cases"][0]["options"][2]["rollout"] = None
        self.rejects("INVALID_ROLLOUT", data)

    def test_generated_code_must_pass_review_and_test_gates(self):
        gates = self.ai(1)["rollout"]["gates"]
        gates["reviewed_changes"] = 189
        result = self.held("CODE_REVIEW_GATE_FAILED", "tests")
        self.assertEqual(result["rollout"][1]["code_gate"], "failed")
        self.assertEqual(result["decisions"][1]["recommended"], "generators")
        gates.update(reviewed_changes=190, tests_passed=639)
        self.held("CODE_TEST_GATE_FAILED", "tests")
        gates.update(tests_passed=None)
        result = self.held("CODE_GATE_UNMEASURED", "tests")
        self.assertEqual(result["rollout"][1]["code_gate"], "unmeasured")
        gates.update(tests_passed=608, test_pass_rate="0.95")
        self.assertEqual(self.run_engine()["status"], "ok")
        self.ai(1)["rollout"]["gates"] = None
        self.rejects("INVALID_GATES")
        self.setUp()
        self.ai(1)["rollout"]["gates"]["review_approvals"] = 0
        self.rejects("INVALID_GATES")

    def pilot(self):
        case = self.data["cases"][1]
        scope = {"evaluation_set": case["evaluation_set"]}
        case["trial"] = {
            "criteria": ["rollback", "reconciliation"],
            "results": {key: dict(scope, kind="acceptance", passed=True, ref=key + "@2")
                        for key in ("rollback", "reconciliation")},
            "effects": {key: dict(scope, blocked=True, live_events=0, ref=key + "@2")
                        for key in ("writes", "dispatch", "notifications")},
        }
        return case["trial"]

    def test_build_success_is_not_functional_acceptance(self):
        trial = self.pilot()
        self.assertEqual(self.run_engine()["decisions"][1]["ai"], "adopt")
        row = trial["results"]["rollback"]
        for change, code in [
            ({"kind": "build"}, "BUILD_ONLY"),
            ({"kind": "acceptance", "passed": None}, "UNKNOWN"),
            ({"passed": False}, "FAILED"),
            ({"passed": True, "evaluation_set": "billing-changes@1"}, "WRONG_REVISION"),
        ]:
            row.update(change)
            result = self.held("ACCEPTANCE_" + code, "tests")
            self.assertEqual(result["rollout"][1]["code_gate"], "passed")
            self.assertEqual(result["decisions"][1]["recommended"], "generators")
            checks = table(result, "Trial checks")
            self.assertEqual((checks[0]["Status"], checks[0]["Source"]), (code.lower(), "rollback@2"))
            self.assertEqual(checks[1]["Status"], "passed")
        del trial["results"]["rollback"]
        self.held("ACCEPTANCE_MISSING", "tests")

    def test_shadow_run_requires_isolation_and_observation_for_each_channel(self):
        for channel in ("writes", "dispatch", "notifications"):
            for change, code in [
                ({"blocked": None}, "UNKNOWN"), ({"live_events": None}, "UNKNOWN"),
                ({"blocked": False}, "NOT_ISOLATED"), ({"live_events": 1}, "LIVE_EFFECT"),
                ({"evaluation_set": "prior@1"}, "WRONG_REVISION"),
            ]:
                with self.subTest(channel=channel, code=code):
                    trial = self.pilot()
                    trial["effects"][channel].update(change)
                    result = self.held("SHADOW_" + code, "tests")
                    self.assertEqual(result["decisions"][0]["ai"], "adopt")
            del self.pilot()["effects"][channel]
            self.held("SHADOW_MISSING", "tests")

    def test_malformed_evidence_cannot_count_as_a_pass(self):
        for bad in (False, -1, "0"):
            self.pilot()["effects"]["writes"]["live_events"] = bad
            self.rejects("INVALID_TRIAL_EVIDENCE")
        self.pilot()["criteria"].append("rollback")
        self.rejects("INVALID_TRIAL_EVIDENCE")
        self.pilot()["results"]["rollback"]["passed"] = 1
        self.rejects("INVALID_TRIAL_EVIDENCE")
        self.pilot()["effects"]["unlisted"] = {}
        self.rejects("INVALID_TRIAL_EVIDENCE")

    def test_cheaper_non_ai_improvement_is_preferred_without_a_hold(self):
        self.data["cases"][0]["options"][1]["costs"]["work_minutes_per_execution"]["amount"] = "5"
        result = self.run_engine()
        self.assertEqual(result["status"], "ok")
        self.assertEqual((result["decisions"][0]["recommended"], result["decisions"][0]["ai"]),
                         ("templates", "not_selected"))

    def test_invalid_input_is_rejected_with_fixed_codes(self):
        cases = {
            "WORKLOAD_MISMATCH": lambda c: c["options"][2]["counts"].update(requests=1001),
            "INVALID_COUNTS": lambda c: c["options"][2]["counts"].update(corrections=990),
            "INVALID_QUALITY": lambda c: c["options"][2]["quality"].update(correct=201),
            "INVALID_COST": lambda c: c["options"][2]["costs"]["model_fee_per_run"].update(basis=""),
            "MISSING_OPTION_KIND": lambda c: (c["options"][1].update(kind="ai", rollout=c["options"][2]["rollout"])),
            "INVALID_SUCCESS": lambda c: c["success"].update(min_accuracy="1.1"),
            "INVALID_OPTION": lambda c: c["options"][0].update(evidence="reported"),
            "INVALID_CASE": lambda c: c.update(kind="research"),
        }
        for code, change in cases.items():
            with self.subTest(code):
                data = ai_strategy.example()
                change(data["cases"][0])
                self.rejects(code, data)
        data = ai_strategy.example()
        data["cases"][0]["options"][2]["counts"]["retries"] = 1.5
        self.rejects("INVALID_COUNTS", data)
        data["hourly_rate"]["amount"] = None
        self.rejects("INVALID_COST", data)
        self.rejects("INVALID_AI_STRATEGY", [])
        data = ai_strategy.example()
        del data["period"]
        self.rejects("INVALID_AI_STRATEGY", data)


del Engine

if __name__ == "__main__":
    unittest.main()
