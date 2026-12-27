"""Direct unit tests for nexusmith.finops (#74) and nexusmith.risk_review (#75)."""

import copy
import json
import re
import unittest
from decimal import Decimal

from nexusmith import finops, risk_review
from nexusmith.brief import Problem

_EXCEL_FORBIDDEN = re.compile(r"[:\\/?*\[\]]")


def _assert_output_contract(testcase, result):
    """Verify the shared JSON-safe analytical engine output contract."""
    encoded = json.dumps(result, allow_nan=False)
    testcase.assertIsInstance(encoded, str)
    testcase.assertIn(result["status"], ("ok", "held"))
    testcase.assertIsInstance(result["summary"], str)
    testcase.assertTrue(result["summary"].strip())
    testcase.assertIsInstance(result["findings"], list)
    testcase.assertTrue(all(isinstance(item, str) for item in result["findings"]))
    testcase.assertIsInstance(result["tables"], list)
    testcase.assertGreater(len(result["tables"]), 0)
    seen_names = set()
    for table in result["tables"]:
        name = table["name"]
        testcase.assertIsInstance(name, str)
        testcase.assertTrue(1 <= len(name) <= 31, f"Sheet name too long: {name}")
        testcase.assertIsNone(_EXCEL_FORBIDDEN.search(name), f"Forbidden Excel char in {name}")
        testcase.assertNotIn(name, seen_names, f"Duplicate sheet name: {name}")
        seen_names.add(name)
        headers = table["headers"]
        testcase.assertIsInstance(headers, list)
        testcase.assertGreater(len(headers), 0)
        for row in table["rows"]:
            testcase.assertEqual(len(row), len(headers), f"Column mismatch in {name}")
            for cell in row:
                testcase.assertIsInstance(cell, (str, int, float, bool, type(None)))


class FinOpsTests(unittest.TestCase):
    def test_example_baseline_ok_and_contract(self):
        sample = finops.example()
        before = copy.deepcopy(sample)
        json.dumps(sample, allow_nan=False)

        result = finops.analyze(sample)
        self.assertEqual(sample, before, "analyze() must not mutate input")
        _assert_output_contract(self, result)

        # Deterministic output
        self.assertEqual(result, finops.analyze(sample))

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["fictional"])
        self.assertIsNotNone(result["recommended_option"])

        # All 5 core environments + hybrid covered
        envs = {opt["environment"] for opt in result["options"].values()}
        self.assertTrue({"aws", "azure", "gcp", "oci", "onprem", "hybrid"} <= envs)

        # Fictional vs actual unit price distinction
        self.assertEqual(result["price_basis_summary"]["bases_present"], ["fictional"])
        self.assertTrue(result["price_basis_summary"]["contains_fictional_prices"])
        self.assertFalse(result["price_basis_summary"]["procurement_quote_verified"])

        # Independent reconciliation and department allocation reconciliation
        self.assertTrue(result["reconciliation"]["matched"])
        self.assertEqual(result["reconciliation"]["checked_options"], 6)
        self.assertEqual(result["reconciliation"]["discrepancies"], [])
        self.assertTrue(result["department_allocation_reconciled"])
        self.assertEqual(len(result["department_allocations"]), 3)

        # Budget breach detection triggered on over-budget options
        self.assertTrue(any(f.startswith("BUDGET_BREACH:") for f in result["findings"]))
        self.assertTrue(result["options"][result["recommended_option"]]["within_five_year_budget"])

    def test_exact_decimal_calculation_and_reconciliation(self):
        data = finops.example()
        # Keep two minimal single-item options to verify exact Decimal math by hand.
        data["baseline"]["annual_growth_rate"] = "0.10"
        data["baseline"]["performance"]["utilization_rate"] = "0.80"
        data["baseline"]["performance"]["monthly_egress_tb"] = "10"
        data["sensitivity_scenarios"] = []
        data["options"] = [
            {
                "id": "OPT-A",
                "name": "Exact Decimal Cloud",
                "environment": "aws",
                "architecture": "Minimal synthetic cloud",
                "region": "ap-northeast-1",
                "constraints": ["Synthetic check"],
                "non_comparable_items": [],
                "equipment_assets": [],
                "cost_items": [
                    {
                        "id": "A-COMP",
                        "category": "compute",
                        "label": "Compute",
                        "driver": "utilization_and_growth",
                        "quantity": "10",
                        "unit": "vCPU-month",
                        "periods_per_year": 12,
                        "unit_price": "100.00",
                        "discount_rate": "0.20",
                        "utilization_elasticity": "0.50",
                        "egress_share": "0",
                        "active_years": [1, 2, 3, 4, 5],
                        "accounting_basis": "opex",
                        "coverage_key": "compute",
                        "asset_id": None,
                        "pricing": {
                            "catalog_version": "v1",
                            "retrieved_date": "2026-12-01",
                            "currency": "USD",
                            "discount_terms": "20% commit",
                            "price_basis": "actual",
                        },
                    }
                ],
            },
            {
                "id": "OPT-B",
                "name": "Exact Decimal Egress",
                "environment": "oci",
                "architecture": "Minimal synthetic egress",
                "region": "ap-tokyo-1",
                "constraints": ["Synthetic check"],
                "non_comparable_items": [],
                "equipment_assets": [],
                "cost_items": [
                    {
                        "id": "B-NET",
                        "category": "network",
                        "label": "Egress",
                        "driver": "egress",
                        "quantity": "1",
                        "unit": "TB-egress",
                        "periods_per_year": 12,
                        "unit_price": "50.00",
                        "discount_rate": "0",
                        "utilization_elasticity": "0",
                        "egress_share": "0.5",
                        "active_years": [1, 2, 3, 4, 5],
                        "accounting_basis": "opex",
                        "coverage_key": "network",
                        "asset_id": None,
                        "pricing": {
                            "catalog_version": "v1",
                            "retrieved_date": "2026-12-01",
                            "currency": "USD",
                            "discount_terms": "Standard",
                            "price_basis": "actual",
                        },
                    }
                ],
            },
        ]
        result = finops.analyze(data)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["price_basis_summary"]["procurement_quote_verified"])
        # Hand calculation for OPT-A:
        # util_mult = (1 - 0.5) + 0.5 * 0.8 = 0.9
        # Y1 local = 10 * 12 * 0.9 * 100 * 0.8 = 8640 USD -> * 150 = 1,296,000 JPY
        # growth sum = 1 + 1.1 + 1.21 + 1.331 + 1.4641 = 6.1051
        expected_a = Decimal(1296000) * Decimal("6.1051")
        self.assertEqual(Decimal(result["options"]["OPT-A"]["five_year_tco"]), expected_a)
        # Hand calculation for OPT-B:
        # 10 TB * 0.5 share * 12 months * 50 USD * 150 JPY * 5 years = 2,250,000 JPY
        self.assertEqual(Decimal(result["options"]["OPT-B"]["five_year_tco"]), Decimal(2250000))
        self.assertEqual(result["recommended_option"], "OPT-B")
        self.assertTrue(result["reconciliation"]["matched"])

    def test_egress_and_utilization_changes_and_rank_reversal_hold(self):
        base = finops.analyze(finops.example())

        # Double baseline egress: cloud options rise, fixed on-prem stays exact same.
        high_egress = finops.example()
        high_egress["baseline"]["performance"]["monthly_egress_tb"] = "40"
        res_egress = finops.analyze(high_egress)
        self.assertGreater(
            Decimal(res_egress["options"]["OPT-AWS"]["five_year_tco"]),
            Decimal(base["options"]["OPT-AWS"]["five_year_tco"]),
        )
        self.assertEqual(
            Decimal(res_egress["options"]["OPT-ONPREM"]["five_year_tco"]),
            Decimal(base["options"]["OPT-ONPREM"]["five_year_tco"]),
        )

        # Lower utilization to 40%: elastic AWS drops, fixed on-prem stays flat.
        low_util = finops.example()
        low_util["baseline"]["performance"]["utilization_rate"] = "0.40"
        res_util = finops.analyze(low_util)
        self.assertLess(
            Decimal(res_util["options"]["OPT-AWS"]["five_year_tco"]),
            Decimal(base["options"]["OPT-AWS"]["five_year_tco"]),
        )
        self.assertEqual(
            Decimal(res_util["options"]["OPT-ONPREM"]["five_year_tco"]),
            Decimal(base["options"]["OPT-ONPREM"]["five_year_tco"]),
        )

        # Construct rank reversal on egress sensitivity and hold when hold_on_rank_reversal=True.
        flip_data = finops.example()
        flip_data["hold_on_rank_reversal"] = True
        flip_data["options"] = [opt for opt in flip_data["options"] if opt["id"] in ("OPT-AWS", "OPT-HYBRID")]
        # At baseline 20 TB egress OPT-AWS (115.5M) < OPT-HYBRID (122.3M),
        # at 2x egress (40 TB) OPT-HYBRID (129.7M) < OPT-AWS (138.6M).
        flip_res = finops.analyze(flip_data)
        self.assertEqual(flip_res["status"], "held")
        self.assertIsNone(flip_res["recommended_option"])
        self.assertTrue(any("SENSITIVITY_RANK_CHANGE" in f for f in flip_res["findings"]))
        egress_sc = next(s for s in flip_res["sensitivity"] if s["id"] == "SENS-EGRESS-2X")
        self.assertTrue(egress_sc["rank_changed"])
        self.assertEqual(egress_sc["lowest_options"], ["OPT-HYBRID"])

    def test_missing_fx_rate_and_incomplete_fx_metadata_hold(self):
        # Missing USD rate entry
        missing_fx = finops.example()
        missing_fx["exchange_rates"] = {}
        res = finops.analyze(missing_fx)
        _assert_output_contract(self, res)
        self.assertEqual(res["status"], "held")
        self.assertIsNone(res["recommended_option"])
        self.assertIsNone(res["options"]["OPT-AWS"]["five_year_tco"])
        self.assertTrue(any("MISSING_FX_RATE" in f for f in res["findings"]))

        # Unverified (None) USD rate
        none_fx = finops.example()
        none_fx["exchange_rates"]["USD"]["rate"] = None
        res_none = finops.analyze(none_fx)
        self.assertEqual(res_none["status"], "held")
        self.assertIsNone(res_none["recommended_option"])
        self.assertTrue(any("MISSING_FX_RATE" in f for f in res_none["findings"]))

        # Missing FX metadata (as_of / source)
        partial_fx = finops.example()
        partial_fx["exchange_rates"]["USD"]["as_of"] = None
        partial_fx["exchange_rates"]["USD"]["source"] = None
        res_partial = finops.analyze(partial_fx)
        self.assertEqual(res_partial["status"], "held")
        self.assertIsNone(res_partial["recommended_option"])
        self.assertTrue(any("INCOMPLETE_FX_METADATA" in f for f in res_partial["findings"]))
        self.assertTrue(all(sc["lowest_options"] == [] and sc["lowest_5yr_tco"] is None for sc in res_partial["sensitivity"]))

        # Missing FX rate for an equipment asset currency
        asset_fx = finops.example()
        onprem = next(opt for opt in asset_fx["options"] if opt["id"] == "OPT-ONPREM")
        onprem["equipment_assets"][0]["currency"] = "EUR"
        res_asset_fx = finops.analyze(asset_fx)
        self.assertEqual(res_asset_fx["status"], "held")
        self.assertIsNone(res_asset_fx["recommended_option"])
        self.assertTrue(any("MISSING_FX_RATE" in f and "EUR" in f for f in res_asset_fx["findings"]))

    def test_zero_costs_and_zero_tie(self):
        # Zero egress, zero growth, zero recovery targets, and zero-priced items tie cleanly
        data = finops.example()
        data["baseline"]["annual_growth_rate"] = "0"
        data["baseline"]["performance"]["monthly_egress_tb"] = "0"
        data["baseline"]["recovery"] = {"rto_minutes": 0, "rpo_minutes": 0}
        data["sensitivity_scenarios"] = [
            {
                "id": "SENS-ZERO-EGRESS",
                "name": "Zero egress scenario",
                "egress_tb": "0",
                "utilization_rate": "0.70",
            }
        ]
        zero_a = copy.deepcopy(data["options"][0])
        zero_a["id"] = "OPT-ZERO-A"
        zero_a["name"] = "Zero Cost Baseline A"
        for ci in zero_a["cost_items"]:
            ci["unit_price"] = "0"
        zero_b = copy.deepcopy(zero_a)
        zero_b["id"] = "OPT-ZERO-B"
        zero_b["name"] = "Zero Cost Baseline B"
        data["options"] = [zero_a, zero_b]

        res = finops.analyze(data)
        _assert_output_contract(self, res)
        self.assertEqual(res["status"], "held")
        self.assertIsNone(res["recommended_option"])
        self.assertEqual(res["options"]["OPT-ZERO-A"]["five_year_tco"], "0")
        self.assertEqual(res["options"]["OPT-ZERO-B"]["five_year_tco"], "0")
        self.assertTrue(res["reconciliation"]["matched"])
        self.assertTrue(any("UNCERTAIN_LOWEST_COST" in f for f in res["findings"]))

        # Single zero option vs positive option resolves cleanly without division-by-zero
        data["options"][1]["cost_items"][0]["unit_price"] = "10.00"
        res_nonzero = finops.analyze(data)
        self.assertEqual(res_nonzero["status"], "ok")
        self.assertEqual(res_nonzero["recommended_option"], "OPT-ZERO-A")
        self.assertEqual(res_nonzero["options"]["OPT-ZERO-A"]["five_year_tco"], "0")
        self.assertTrue(res_nonzero["reconciliation"]["matched"])

    def test_equipment_refresh_deferral_prevents_false_cheapest(self):
        data = finops.example()
        onprem = next(opt for opt in data["options"] if opt["id"] == "OPT-ONPREM")
        # Defer Y5 refresh to Y6 and remove Y5 refresh line item, plus cut initial cost so raw TCO looks cheapest.
        onprem["equipment_assets"][0]["planned_refresh_year"] = 6
        onprem["equipment_assets"][0]["included_in_cost_items"] = False
        onprem["cost_items"] = [c for c in onprem["cost_items"] if c["id"] != "OP-REF-01"]
        for c in onprem["cost_items"]:
            if c["id"] == "OP-OPS-01":
                c["unit_price"] = "1000000"
            if c["id"] == "OP-COMP-01":
                c["unit_price"] = "5000000"

        res = finops.analyze(data)
        _assert_output_contract(self, res)
        self.assertEqual(res["status"], "held")
        self.assertIsNone(res["recommended_option"])
        self.assertTrue(any("EQUIPMENT_REFRESH_DEFERRED" in f for f in res["findings"]))
        op_ev = res["options"]["OPT-ONPREM"]
        self.assertEqual(op_ev["unbooked_refresh_cost"], "24000000")
        self.assertEqual(
            Decimal(op_ev["refresh_adjusted_5yr_tco"]),
            Decimal(op_ev["five_year_tco"]) + Decimal(24000000),
        )
        # Sensitivity checks must not declare a false cheapest winner when baseline is integrity-held.
        self.assertFalse(any("SENSITIVITY_RANK_CHANGE" in f for f in res["findings"]))
        for sc in res["sensitivity"]:
            self.assertEqual(sc["lowest_options"], [])
            self.assertIsNone(sc["lowest_5yr_tco"])
            self.assertIsNone(sc["rank_changed"])
        sens_table = next(t for t in res["tables"] if t["name"] == "Sensitivity Checks")
        self.assertTrue(all(row[5] == "HELD" and row[6] == "Unverified" for row in sens_table["rows"]))

        # Intra-horizon refresh deferral (Y4 -> Y5) with omitted cost must also book unbooked refresh cost.
        intra = finops.example()
        op_intra = next(opt for opt in intra["options"] if opt["id"] == "OPT-ONPREM")
        op_intra["equipment_assets"][0]["lifecycle_years"] = 3
        op_intra["equipment_assets"][0]["planned_refresh_year"] = 5
        op_intra["cost_items"] = [c for c in op_intra["cost_items"] if c["id"] != "OP-REF-01"]
        res_intra = finops.analyze(intra)
        self.assertEqual(res_intra["status"], "held")
        self.assertTrue(any("EQUIPMENT_REFRESH_DEFERRED" in f for f in res_intra["findings"]))
        self.assertTrue(any("UNBOOKED_REFRESH_COST" in f for f in res_intra["findings"]))
        self.assertEqual(res_intra["options"]["OPT-ONPREM"]["unbooked_refresh_cost"], "24000000")
        self.assertEqual(
            Decimal(res_intra["options"]["OPT-ONPREM"]["refresh_adjusted_5yr_tco"]),
            Decimal(res_intra["options"]["OPT-ONPREM"]["five_year_tco"]) + Decimal(24000000),
        )

        # Also catch planned Y5 refresh whose cost_item was omitted.
        unbooked = finops.example()
        op2 = next(opt for opt in unbooked["options"] if opt["id"] == "OPT-ONPREM")
        op2["cost_items"] = [c for c in op2["cost_items"] if c["id"] != "OP-REF-01"]
        res_unbooked = finops.analyze(unbooked)
        self.assertEqual(res_unbooked["status"], "held")
        self.assertTrue(any("UNBOOKED_REFRESH_COST" in f for f in res_unbooked["findings"]))

    def test_double_counting_detection_holds(self):
        # 1. Duplicate coverage_key in overlapping year
        dup_cov = finops.example()
        aws = next(opt for opt in dup_cov["options"] if opt["id"] == "OPT-AWS")
        extra = copy.deepcopy(aws["cost_items"][0])
        extra["id"] = "AWS-COMP-DUP"
        aws["cost_items"].append(extra)
        res1 = finops.analyze(dup_cov)
        self.assertEqual(res1["status"], "held")
        self.assertIsNone(res1["recommended_option"])
        self.assertTrue(any("DOUBLE_COUNTING_DETECTED" in f for f in res1["findings"]))

        # 2. Same asset counted under both capex and depreciation
        dup_capex = finops.example()
        onprem = next(opt for opt in dup_capex["options"] if opt["id"] == "OPT-ONPREM")
        depr = copy.deepcopy(onprem["cost_items"][0])
        depr["id"] = "OP-DEPR-01"
        depr["coverage_key"] = "hw_depreciation"
        depr["accounting_basis"] = "depreciation"
        depr["unit_price"] = "5600000"
        depr["active_years"] = [1, 2, 3, 4, 5]
        onprem["cost_items"].append(depr)
        res2 = finops.analyze(dup_capex)
        self.assertEqual(res2["status"], "held")
        self.assertIsNone(res2["recommended_option"])
        self.assertTrue(any("DOUBLE_COUNTING_DETECTED" in f for f in res2["findings"]))

    def test_mixed_price_basis_tie_unverified_and_material_non_comparable_hold(self):
        # Mixed price basis (fictional vs actual)
        mixed = finops.example()
        mixed["options"][0]["cost_items"][0]["pricing"]["price_basis"] = "actual"
        res_mixed = finops.analyze(mixed)
        self.assertEqual(res_mixed["status"], "held")
        self.assertIsNone(res_mixed["recommended_option"])
        self.assertTrue(any("MIXED_PRICE_BASIS" in f for f in res_mixed["findings"]))

        # Exact tie for lowest 5-year TCO
        tie = finops.example()
        oci = copy.deepcopy(next(o for o in tie["options"] if o["id"] == "OPT-OCI"))
        oci["id"] = "OPT-OCI-CLONE"
        oci["name"] = "OCI Tie Clone"
        tie["options"].append(oci)
        res_tie = finops.analyze(tie)
        self.assertEqual(res_tie["status"], "held")
        self.assertIsNone(res_tie["recommended_option"])
        self.assertTrue(any("UNCERTAIN_LOWEST_COST" in f for f in res_tie["findings"]))

        # Unverified unit price (None)
        unverified = finops.example()
        unverified["options"][0]["cost_items"][0]["unit_price"] = None
        res_unv = finops.analyze(unverified)
        self.assertEqual(res_unv["status"], "held")
        self.assertIsNone(res_unv["recommended_option"])
        self.assertTrue(any("UNVERIFIED_UNIT_PRICE" in f for f in res_unv["findings"]))

        # Material non-comparable item blocks lowest-cost selection
        non_comp = finops.example()
        non_comp["options"][0]["non_comparable_items"][0]["material"] = True
        res_nc = finops.analyze(non_comp)
        self.assertEqual(res_nc["status"], "held")
        self.assertIsNone(res_nc["recommended_option"])
        self.assertTrue(any("MATERIAL_NON_COMPARABLE_ITEM" in f for f in res_nc["findings"]))

    def test_invalid_inputs_raise_problem(self):
        with self.assertRaises(Problem) as ctx:
            finops.analyze("not-a-dict")
        self.assertTrue(ctx.exception.code.startswith("INVALID_"))

        cases = []
        d1 = finops.example()
        d1["baseline"]["horizon_years"] = 3
        cases.append(("horizon", d1))

        d2 = finops.example()
        d2["options"][0]["cost_items"][0]["unit_price"] = 90.5  # float forbidden
        cases.append(("float_price", d2))

        d3 = finops.example()
        d3["options"][0]["cost_items"][0]["unit_price"] = "-10"
        cases.append(("negative_price", d3))

        d4 = finops.example()
        d4["allocations"][0]["share"] = "0.50"  # sums to 0.95 != 1
        cases.append(("alloc_sum", d4))

        d5 = finops.example()
        d5["exchange_rates"]["USD"]["rate"] = "0"
        cases.append(("zero_fx", d5))

        d6 = finops.example()
        d6["baseline"]["tax"] = "vat"
        cases.append(("bad_tax", d6))

        d7 = finops.example()
        d7["baseline"]["performance"]["peak_rps"] = True  # bool is not int
        cases.append(("bool_int", d7))

        d8 = finops.example()
        d8["options"][0]["environment"] = "ibm"
        cases.append(("bad_env", d8))

        d9 = finops.example()
        d9["options"][0]["cost_items"][0]["category"] = "misc"
        cases.append(("bad_cat", d9))

        for bad_date in ("2026-02-29", "2026-02-30", "2026-04-31", "2026-13-01"):
            d_as_of = finops.example()
            d_as_of["as_of"] = bad_date
            cases.append((f"impossible_as_of_{bad_date}", d_as_of))

            d_ret = finops.example()
            d_ret["options"][0]["cost_items"][0]["pricing"]["retrieved_date"] = bad_date
            cases.append((f"impossible_retrieved_{bad_date}", d_ret))

            d_fx = finops.example()
            d_fx["exchange_rates"]["USD"]["as_of"] = bad_date
            cases.append((f"impossible_fx_date_{bad_date}", d_fx))

        for label, payload in cases:
            with self.subTest(label=label):
                with self.assertRaises(Problem) as cm:
                    finops.analyze(payload)
                self.assertTrue(
                    cm.exception.code.startswith("INVALID_"),
                    f"{label} raised unexpected code {cm.exception.code}",
                )


class RiskReviewTests(unittest.TestCase):
    def test_example_baseline_ok_and_contract(self):
        sample = risk_review.example()
        before = copy.deepcopy(sample)
        json.dumps(sample, allow_nan=False)

        result = risk_review.analyze(sample)
        self.assertEqual(sample, before, "analyze() must not mutate input")
        _assert_output_contract(self, result)

        # Deterministic output
        self.assertEqual(result, risk_review.analyze(sample))

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["migration_gates"]["GATE-01"]["decision"], "approved")
        self.assertEqual(result["migration_gates"]["GATE-02"]["decision"], "conditional_go")

        # Full stage & domain coverage
        self.assertEqual(result["coverage"]["missing_stages"], [])
        self.assertEqual(result["coverage"]["missing_domains"], [])

        # Metrics & alignment
        self.assertEqual(result["metrics"]["non_waivable_pass_rate_pct"], "100.00")
        self.assertEqual(result["metrics"]["evidence_verified_pct"], "100.00")
        self.assertEqual(result["metrics"]["gate_readiness_pct"], "100.00")
        self.assertTrue(result["alignment"]["aligned"])
        self.assertEqual(result["alignment"]["discrepancies"], [])
        self.assertEqual(result["exceptions"]["EXC-001"]["evaluation_status"], "active_valid")

    def test_architecture_and_component_changes_hold_related_gates(self):
        # Full diagram version change holds all gates.
        changed_diag = risk_review.example()
        changed_diag["architecture"]["diagram_version"] = "ARCH-CORE-01@3"
        res_diag = risk_review.analyze(changed_diag)
        _assert_output_contract(self, res_diag)
        self.assertEqual(res_diag["status"], "held")
        self.assertEqual(res_diag["migration_gates"]["GATE-01"]["decision"], "held")
        self.assertEqual(res_diag["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("ARCHITECTURE_CHANGED" in f for f in res_diag["findings"]))

        # Targeted component drift on CMP-OPS (AST-04 / TB-04) holds GATE-02, keeps GATE-01 approved.
        comp_drift = risk_review.example()
        ops_comp = next(c for c in comp_drift["architecture"]["components"] if c["id"] == "CMP-OPS")
        ops_comp["current_rev"] = 3
        comp_drift["executive_statements"][0]["expected_gate_decision"] = "held"
        res_comp = risk_review.analyze(comp_drift)
        self.assertEqual(res_comp["status"], "held")
        self.assertEqual(res_comp["architecture"]["drifted_components"], ["CMP-OPS"])
        self.assertEqual(res_comp["migration_gates"]["GATE-01"]["decision"], "approved")
        self.assertEqual(res_comp["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("ARCHITECTURE_CHANGED" in f for f in res_comp["findings"]))

    def test_missing_and_expired_evidence_holds_migration(self):
        # Missing evidence status on signing proof (EV-005@2) holds GATE-01 & GATE-02
        missing_ev = risk_review.example()
        ev5 = next(e for e in missing_ev["evidence"] if e["ref"] == "EV-005@2")
        ev5["status"] = "missing"
        res_miss = risk_review.analyze(missing_ev)
        self.assertEqual(res_miss["status"], "held")
        self.assertEqual(res_miss["migration_gates"]["GATE-01"]["decision"], "held")
        self.assertEqual(res_miss["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("MISSING_EVIDENCE" in f for f in res_miss["findings"]))

        # Completely absent backup restore evidence (EV-009@2) holds GATE-02 while GATE-01 remains approved
        absent_ev = risk_review.example()
        absent_ev["evidence"] = [e for e in absent_ev["evidence"] if e["ref"] != "EV-009@2"]
        res_abs = risk_review.analyze(absent_ev)
        self.assertEqual(res_abs["status"], "held")
        self.assertEqual(res_abs["migration_gates"]["GATE-01"]["decision"], "approved")
        self.assertEqual(res_abs["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("MISSING_EVIDENCE" in f for f in res_abs["findings"]))

        # Expired evidence on canary rollback drill (EV-007@2)
        exp_ev = risk_review.example()
        ev7 = next(e for e in exp_ev["evidence"] if e["ref"] == "EV-007@2")
        ev7["valid_until"] = "2026-12-01"
        res_exp = risk_review.analyze(exp_ev)
        self.assertEqual(res_exp["status"], "held")
        self.assertEqual(res_exp["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("EXPIRED_EVIDENCE" in f for f in res_exp["findings"]))

    def test_non_waivable_rejection_and_exception_expiry_and_completeness(self):
        # 1. Non-waivable requirement (signing CHK-004) cannot be waived by an exception
        nw = risk_review.example()
        chk4 = next(c for c in nw["devsecops_checks"] if c["id"] == "CHK-004")
        chk4["passed"] = False
        nw["exceptions"].append(
            {
                "id": "EXC-999",
                "check_id": "CHK-004",
                "risk_id": "RSK-002",
                "approver": "Security Strategist (S01)",
                "expires_on": "2027-02-28",
                "compensating_control": "Manual checksum check",
                "retest_condition": "Re-enable Cosign before next build",
                "evidence_ref": "EV-010@2",
                "status": "approved",
            }
        )
        res_nw = risk_review.analyze(nw)
        self.assertEqual(res_nw["status"], "held")
        self.assertEqual(res_nw["exceptions"]["EXC-999"]["evaluation_status"], "rejected_non_waivable")
        self.assertEqual(res_nw["migration_gates"]["GATE-01"]["decision"], "held")
        self.assertEqual(res_nw["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("NON_WAIVABLE_EXCEPTION_ATTEMPTED" in f for f in res_nw["findings"]))

        # 2. Expired time-bound exception (as_of past 2027-02-28)
        expired = risk_review.example()
        expired["as_of"] = "2027-03-01"
        res_exp = risk_review.analyze(expired)
        self.assertEqual(res_exp["status"], "held")
        self.assertEqual(res_exp["exceptions"]["EXC-001"]["evaluation_status"], "expired")
        self.assertEqual(res_exp["migration_gates"]["GATE-01"]["decision"], "approved")
        self.assertEqual(res_exp["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("EXPIRED_EXCEPTION" in f for f in res_exp["findings"]))

        # 3. Incomplete exception (missing compensating control & retest condition)
        incomplete = risk_review.example()
        incomplete["exceptions"][0]["compensating_control"] = ""
        incomplete["exceptions"][0]["retest_condition"] = ""
        res_inc = risk_review.analyze(incomplete)
        self.assertEqual(res_inc["status"], "held")
        self.assertEqual(res_inc["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("INCOMPLETE_EXCEPTION" in f for f in res_inc["findings"]))

        # 4. Self-approved exception rejected
        self_app = risk_review.example()
        self_app["exceptions"][0]["approver"] = "SRE Manager (F09)"
        res_self = risk_review.analyze(self_app)
        self.assertEqual(res_self["status"], "held")
        self.assertTrue(any("SELF_APPROVED_EXCEPTION" in f for f in res_self["findings"]))

        # 5. Revoked claimed exception combined with stale approval evidence
        revoked_stale = risk_review.example()
        revoked_stale["exceptions"][0]["status"] = "revoked"
        ev10 = next(e for e in revoked_stale["evidence"] if e["ref"] == "EV-010@2")
        ev10["status"] = "stale"
        res_rev = risk_review.analyze(revoked_stale)
        _assert_output_contract(self, res_rev)
        self.assertEqual(res_rev["status"], "held")
        self.assertFalse(res_rev["exceptions"]["EXC-001"]["valid_active"])
        self.assertEqual(res_rev["exceptions"]["EXC-001"]["evaluation_status"], "invalid")
        self.assertEqual(res_rev["migration_gates"]["GATE-01"]["decision"], "approved")
        self.assertEqual(res_rev["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("UNAPPROVED_EXCEPTION" in f for f in res_rev["findings"]))
        self.assertTrue(any("STALE_EVIDENCE" in f for f in res_rev["findings"]))
        self.assertTrue(any("INVALID_RISK_EXCEPTION" in f for f in res_rev["findings"]))

    def test_executive_and_technical_alignment_verification(self):
        # Omitting a tracked risk from executive_statements holds the gate
        omitted = risk_review.example()
        omitted["executive_statements"] = []
        res_omit = risk_review.analyze(omitted)
        self.assertEqual(res_omit["status"], "held")
        self.assertFalse(res_omit["alignment"]["aligned"])
        self.assertEqual(res_omit["migration_gates"]["GATE-02"]["decision"], "held")
        self.assertTrue(any("EXEC_TECH_ALIGNMENT_MISMATCH" in f for f in res_omit["findings"]))

        # Mismatched owner & due date between executive brief and technical task list
        mismatch = risk_review.example()
        mismatch["executive_statements"][0]["owner"] = "Different Owner"
        mismatch["executive_statements"][0]["due_date"] = "2027-03-15"
        mismatch["executive_statements"][0]["expected_gate_decision"] = "approved"
        res_mis = risk_review.analyze(mismatch)
        self.assertEqual(res_mis["status"], "held")
        self.assertFalse(res_mis["alignment"]["aligned"])
        self.assertGreaterEqual(len(res_mis["alignment"]["discrepancies"]), 3)
        self.assertEqual(res_mis["migration_gates"]["GATE-02"]["decision"], "held")

        # Derived alignment when optional lists are omitted
        derived = risk_review.example()
        derived.pop("executive_statements")
        derived.pop("technical_tasks")
        res_der = risk_review.analyze(derived)
        self.assertEqual(res_der["status"], "ok")
        self.assertTrue(res_der["alignment"]["aligned"])
        self.assertEqual(
            [item["risk_id"] for item in res_der["executive_residual_risks"]],
            [item["risk_id"] for item in res_der["technical_action_list"]],
        )

    def test_multiple_actions_are_all_checked_and_reported(self):
        data = risk_review.example()
        tasks = data["technical_tasks"]
        tasks.append(dict(tasks[0], task_id="ACT-FOLLOWUP", action="Review countersigned evidence"))
        valid = risk_review.analyze(data)
        self.assertEqual(valid["status"], "ok")
        rows = next(t["rows"] for t in valid["tables"] if t["name"] == "Exec vs Tech Sync")
        self.assertEqual(len(rows), 2)
        for row, task in zip(rows, tasks, strict=True):
            self.assertIn(task["task_id"], row[3])
            self.assertIn(task["action"], row[3])
        tasks[0]["owner"] = "Wrong owner"
        for _ in range(2):
            tasks.reverse()
            result = risk_review.analyze(data)
            self.assertEqual(result["status"], "held")
            self.assertEqual(result["migration_gates"]["GATE-02"]["decision"], "held")
            self.assertEqual(result["migration_gates"]["GATE-01"]["decision"], "approved")
            self.assertEqual(result["executive_residual_risks"][0]["gate_decision"], "held")
            self.assertEqual(result["technical_action_list"][0]["status"], "blocked")
            self.assertIn("owner mismatch", result["alignment"]["discrepancies"][0])

    def test_duplicate_statements_and_shared_wrong_gate_are_held(self):
        data = risk_review.example()
        statements = data["executive_statements"]
        statements.insert(0, dict(statements[0], due_date="2027-03-15"))
        for _ in range(2):
            statements.reverse()
            result = risk_review.analyze(data)
            self.assertEqual(result["status"], "held")
            self.assertTrue(any("Ambiguous" in d for d in result["alignment"]["discrepancies"]))
            self.assertTrue(any("due date" in d for d in result["alignment"]["discrepancies"]))
        data = risk_review.example()
        for key in ("executive_statements", "technical_tasks"):
            data[key][0]["gate_ids"] = ["GATE-01"]
        result = risk_review.analyze(data)
        self.assertFalse(result["alignment"]["aligned"])
        self.assertEqual(result["migration_gates"]["GATE-02"]["decision"], "held")

    def test_missing_domain_coverage_holds(self):
        data = risk_review.example()
        data["devsecops_checks"] = [c for c in data["devsecops_checks"] if c["id"] != "CHK-004"]
        for r in data["risks"]:
            r["control_ids"] = [c for c in r["control_ids"] if c != "CHK-004"]
        for g in data["migration_gates"]:
            g["required_check_ids"] = [c for c in g["required_check_ids"] if c != "CHK-004"]
        res = risk_review.analyze(data)
        self.assertEqual(res["status"], "held")
        self.assertEqual(res["coverage"]["missing_domains"], ["signing"])
        self.assertTrue(any("MISSING_DOMAIN_COVERAGE" in f for f in res["findings"]))

    def test_invalid_inputs_raise_problem(self):
        with self.assertRaises(Problem) as ctx:
            risk_review.analyze([])
        self.assertTrue(ctx.exception.code.startswith("INVALID_"))

        cases = []
        d1 = risk_review.example()
        d1["architecture"]["diagram_version"] = "ARCH-CORE-01"  # unversioned
        cases.append(("unversioned_diagram", d1))

        d2 = risk_review.example()
        d2["as_of"] = "2026/12/27"
        cases.append(("bad_date", d2))

        d3 = risk_review.example()
        d3["devsecops_checks"][0]["stage"] = "planning"
        cases.append(("bad_stage", d3))

        d4 = risk_review.example()
        d4["devsecops_checks"][0]["domain"] = "firewall"
        cases.append(("bad_domain", d4))

        d5 = risk_review.example()
        d5["devsecops_checks"][0]["requirement_type"] = "optional"
        cases.append(("bad_req_type", d5))

        d6 = risk_review.example()
        d6["risks"][0]["asset_ids"] = ["AST-UNKNOWN"]
        cases.append(("unknown_asset", d6))

        d7 = risk_review.example()
        d7["risks"][0]["evidence_refs"] = ["EV-001"]  # unversioned
        cases.append(("unversioned_evidence", d7))

        d8 = risk_review.example()
        d8["exceptions"][0]["check_id"] = "CHK-999"
        cases.append(("unknown_check", d8))

        for bad_date in ("2026-02-29", "2026-02-30", "2026-04-31", "2026-13-01"):
            d_as_of = risk_review.example()
            d_as_of["as_of"] = bad_date
            cases.append((f"impossible_as_of_{bad_date}", d_as_of))

            d_ev = risk_review.example()
            d_ev["evidence"][0]["valid_until"] = bad_date
            cases.append((f"impossible_valid_until_{bad_date}", d_ev))

            d_exc = risk_review.example()
            d_exc["exceptions"][0]["expires_on"] = bad_date
            cases.append((f"impossible_expires_on_{bad_date}", d_exc))

            d_due = risk_review.example()
            d_due["risks"][0]["due_date"] = bad_date
            cases.append((f"impossible_due_date_{bad_date}", d_due))

            d_gate = risk_review.example()
            d_gate["migration_gates"][0]["target_date"] = bad_date
            cases.append((f"impossible_target_date_{bad_date}", d_gate))

        for label, payload in cases:
            with self.subTest(label=label):
                with self.assertRaises(Problem) as cm:
                    risk_review.analyze(payload)
                self.assertTrue(
                    cm.exception.code.startswith("INVALID_"),
                    f"{label} raised unexpected code {cm.exception.code}",
                )


if __name__ == "__main__":
    unittest.main()
