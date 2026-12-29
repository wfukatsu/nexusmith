"""Judge AI adoption candidates on quality, cost and human intervention.

Pure calculation over caller-supplied synthetic or approved data. An unknown price stays
unknown instead of becoming zero, and a reduction is reported as achieved only when both
the baseline and the option were measured on the same workload.
"""

from fractions import Fraction

from .brief import require, translate_failures
from .data_strategy import amount, distinct, exact, ident, listing, record, shown, text

KINDS = ("current", "non_ai", "ai")
COUNTS = ("requests", "executions", "retries", "corrections", "human_fallbacks")
COSTS = ("model_fee_per_run", "work_minutes_per_execution", "review_minutes_per_execution",
         "correction_minutes_per_correction", "fallback_minutes_per_fallback", "failure_cost_per_fallback")
PARTS = ("model", "work", "review", "correction", "failure")
STOPS = ("wrong_answer", "confidential_input")
GATES = ("review_approvals", "test_pass_rate", "generated_changes", "reviewed_changes", "tests_total",
         "tests_passed")
UNKNOWN = "UNKNOWN"


def example():
    """Fictional support desk and development team. Every figure is an invented fixture."""
    def costs(fee, work, review, correction, fallback, failure, basis):
        values = (fee, work, review, correction, fallback, failure)
        return {key: {"amount": value, "basis": basis} for key, value in zip(COSTS, values)}

    def option(key, kind, name, counts, correct, cost, rollout=None, evidence="measured", claimed=None):
        return {"id": key, "kind": kind, "name": name, "evidence": evidence, "claimed_reduction": claimed,
                "counts": dict(zip(COUNTS, counts)), "quality": {"evaluated": 200, "correct": correct},
                "costs": cost, "rollout": rollout}

    stop = {"wrong_answer": "Stop sending drafts and return the queue to staff when a wrong answer is sent",
            "confidential_input": "Disable the integration and report to the security owner immediately"}
    code_stop = {"wrong_answer": "Stop merging assistant changes when a defect is traced to a generated test",
                 "confidential_input": "Revoke the assistant's repository access and report to the security owner"}
    return {
        "currency": "JPY",
        "period": "month",
        "hourly_rate": {"amount": "4000", "basis": "Fictional loaded labour rate"},
        "cases": [
            {"id": "support", "kind": "business", "name": "Reply drafts for product inquiries",
             "target": "Inquiries answered correctly on first reply", "evaluation_set": "inquiries@1",
             "input_classes": ["public_manual", "inquiry_text"],
             "success": {"min_accuracy": "0.9", "max_cost_per_request": "700"},
             "options": [
                 option("manual", "current", "Staff write every reply", (1000, 1000, 0, 60, 0), 184,
                        costs("0", "12", "0", "10", "0", "0", "Fictional time study T-01; no model is used")),
                 option("templates", "non_ai", "Reply templates and a searchable manual", (1000, 1000, 0, 50, 0),
                        186, costs("0", "9", "0", "10", "0", "0", "Fictional time study T-02; no model is used")),
                 option("drafts", "ai", "Model drafts, staff approve", (1000, 1000, 120, 90, 40), 188,
                        costs("30", "1", "3", "8", "12", "500",
                              "Fictional invoice I-03 and pilot log P-03"),
                        {"allowed_inputs": ["public_manual", "inquiry_text"], "stop": stop,
                         "review_owner": "Support desk lead", "rollback": "Switch the queue back to templates",
                         "gates": None}, claimed="0.5"),
             ]},
            {"id": "tests", "kind": "development", "name": "Unit test authoring for the billing service",
             "target": "Merged test changes that need no rework", "evaluation_set": "billing-changes@2",
             "input_classes": ["source_code"],
             "success": {"min_accuracy": "0.85", "max_cost_per_request": "5000"},
             "options": [
                 option("handwritten", "current", "Developers write tests by hand", (200, 200, 0, 20, 0), 180,
                        costs("0", "60", "10", "30", "0", "0", "Fictional sprint records S-11; no model is used")),
                 option("generators", "non_ai", "Shared fixtures and test generators", (200, 200, 0, 18, 0), 182,
                        costs("0", "45", "10", "30", "0", "0", "Fictional sprint records S-12; no model is used")),
                 option("assistant", "ai", "Coding assistant drafts tests", (200, 200, 50, 30, 10), 176,
                        costs("120", "10", "15", "25", "60", "0", "Fictional invoice I-07 and sprint records S-13"),
                        {"allowed_inputs": ["source_code"], "stop": code_stop,
                         "review_owner": "Billing tech lead", "rollback": "Revert the assistant branch policy",
                         "gates": {"review_approvals": 1, "test_pass_rate": "1", "generated_changes": 190,
                                   "reviewed_changes": 190, "tests_total": 640, "tests_passed": 640}}),
             ]},
        ],
    }


def _count(value, code, path, optional=False):
    require((optional and value is None) or (type(value) is int and 0 <= value <= 10**12), code, path)
    return value


def _rollout(option, case, path):
    plan = option["rollout"]
    if option["kind"] != "ai":
        require(plan is None, "INVALID_ROLLOUT", path)
        return
    # An AI option without inputs, stop rules, an accountable reviewer and a way back is not a plan.
    record(plan, ("allowed_inputs", "stop", "review_owner", "rollback", "gates"), "INVALID_ROLLOUT", path)
    allowed = plan["allowed_inputs"]
    require(allowed is None or (isinstance(allowed, list) and len(allowed) <= 50), "INVALID_ROLLOUT", path)
    for item in allowed or ():
        ident(item, "INVALID_ROLLOUT", path)
    record(plan["stop"], STOPS, "INVALID_ROLLOUT", path)
    for field in (*plan["stop"].values(), plan["review_owner"], plan["rollback"]):
        text(field, "INVALID_ROLLOUT", path, 300)
    gates = plan["gates"]
    if case["kind"] != "development":
        require(gates is None, "INVALID_GATES", path)
        return
    record(gates, GATES, "INVALID_GATES", path)
    require(type(gates["review_approvals"]) is int and gates["review_approvals"] >= 1, "INVALID_GATES", path)
    rate = amount(gates["test_pass_rate"], "INVALID_GATES", path)
    require(rate is not None and 0 < rate <= 1, "INVALID_GATES", path)
    for field in GATES[2:]:
        _count(gates[field], "INVALID_GATES", path, True)
    pairs = (("reviewed_changes", "generated_changes"), ("tests_passed", "tests_total"))
    require(all(None in (gates[a], gates[b]) or gates[a] <= gates[b] for a, b in pairs), "INVALID_GATES", path)


def _trial(case):
    """Evaluate only explicitly scoped acceptance and shadow-run evidence."""
    if "trial" not in case:
        return []
    code, path = "INVALID_TRIAL_EVIDENCE", case["id"]
    trial = record(case["trial"], ("criteria", "results", "effects"), code, path)
    criteria = [ident(key, code, path) for key in listing(trial["criteria"], code, path)]
    distinct(criteria, code, path)
    checks = []
    for group, keys, fields in (
        ("results", criteria, ("kind", "passed")),
        ("effects", ("writes", "dispatch", "notifications"), ("blocked", "live_events")),
    ):
        evidence = trial[group]
        require(isinstance(evidence, dict) and evidence.keys() <= set(keys), code, path)
        for key in keys:
            row = evidence.get(key)
            status = "missing"
            if key in evidence:
                record(row, ("evaluation_set", "ref", *fields), code, path)
                text(row["ref"], code, path)
                text(row["evaluation_set"], code, path)
                if group == "results":
                    require(row["kind"] in ("build", "acceptance"), code, path)
                    value = row["passed"]
                    require(value is None or type(value) is bool, code, path)
                    status = "unknown" if value is None else "passed" if value else "failed"
                    if row["kind"] != "acceptance":
                        status = "build_only"
                else:
                    blocked = row["blocked"]
                    require(blocked is None or type(blocked) is bool, code, path)
                    events = _count(row["live_events"], code, path, optional=True)
                    if events:
                        status = "live_effect"
                    elif blocked is False:
                        status = "not_isolated"
                    elif blocked is None or events is None:
                        status = "unknown"
                    else:
                        status = "passed"
                if row["evaluation_set"] != case["evaluation_set"]:
                    status = "wrong_revision"
            checks.append({"group": group, "key": key, "status": status,
                           "evidence": None if row is None else dict(row)})
    return checks


def _validate(data):
    record(data, ("currency", "period", "hourly_rate", "cases"), "INVALID_AI_STRATEGY")
    currency = data["currency"]
    require(isinstance(currency, str) and currency.isascii() and currency.isalpha() and currency.isupper()
            and len(currency) == 3, "INVALID_CURRENCY", "currency")
    text(data["period"], "INVALID_AI_STRATEGY", "period", 40)
    rate = record(data["hourly_rate"], ("amount", "basis"), "INVALID_COST", "hourly_rate")
    text(rate["basis"], "INVALID_COST", "hourly_rate")
    require(amount(rate["amount"], "INVALID_COST", "hourly_rate") is not None, "INVALID_COST", "hourly_rate")
    cases = listing(data["cases"], "INVALID_CASE", "cases", 1, 20)
    for i, case in enumerate(cases):
        path = f"cases/{i}"
        fields = ("id", "kind", "name", "target", "evaluation_set", "input_classes", "success", "options")
        if isinstance(case, dict) and "trial" in case:
            fields += ("trial",)
        record(case, fields, "INVALID_CASE", path)
        ident(case["id"], "INVALID_CASE", path)
        require(case["kind"] in ("business", "development"), "INVALID_CASE", path)
        for field in ("name", "target", "evaluation_set"):
            text(case[field], "INVALID_CASE", path)
        for item in distinct(listing(case["input_classes"], "INVALID_CASE", path), "INVALID_CASE", path):
            ident(item, "INVALID_CASE", path)
        goal = record(case["success"], ("min_accuracy", "max_cost_per_request"), "INVALID_SUCCESS", path)
        floor = amount(goal["min_accuracy"], "INVALID_SUCCESS", path)
        require(floor is not None and floor <= 1 and
                amount(goal["max_cost_per_request"], "INVALID_SUCCESS", path) is not None, "INVALID_SUCCESS", path)
        options = listing(case["options"], "INVALID_OPTION", path, 3, 3)
        for j, option in enumerate(options):
            where = f"{path}/options/{j}"
            record(option, ("id", "kind", "name", "evidence", "claimed_reduction", "counts", "quality", "costs",
                            "rollout"), "INVALID_OPTION", where)
            ident(option["id"], "INVALID_OPTION", where)
            text(option["name"], "INVALID_OPTION", where)
            require(option["evidence"] in ("measured", "estimated"), "INVALID_OPTION", where)
            amount(option["claimed_reduction"], "INVALID_OPTION", where)
            counts = record(option["counts"], COUNTS, "INVALID_COUNTS", where)
            for field in COUNTS:
                _count(counts[field], "INVALID_COUNTS", where)
            require(0 < counts["requests"] >= counts["executions"]
                    and counts["corrections"] <= counts["executions"]
                    and counts["corrections"] + counts["human_fallbacks"] <= counts["requests"]
                    and (counts["executions"] or not counts["retries"]), "INVALID_COUNTS", where)
            quality = record(option["quality"], ("evaluated", "correct"), "INVALID_QUALITY", where)
            judged, right = (_count(quality[k], "INVALID_QUALITY", where, True) for k in ("evaluated", "correct"))
            require((judged is None) == (right is None) and (judged is None or 0 < judged >= right),
                    "INVALID_QUALITY", where)
            record(option["costs"], COSTS, "INVALID_COST", where)
            for field in COSTS:
                entry = record(option["costs"][field], ("amount", "basis"), "INVALID_COST", f"{where}/{field}")
                amount(entry["amount"], "INVALID_COST", f"{where}/{field}")
                # A price without a stated basis is not evidence, whether or not the amount is known.
                text(entry["basis"], "INVALID_COST", f"{where}/{field}")
            _rollout(option, case, where)
        distinct([o["id"] for o in options], "INVALID_OPTION", path)
        # Exactly one of each, so the three approaches are always compared side by side.
        require(sorted(o["kind"] for o in options) == sorted(KINDS), "MISSING_OPTION_KIND", path)
        # The same workload and the same scored sample, or the comparison means nothing.
        require(len({o["counts"]["requests"] for o in options}) == 1, "WORKLOAD_MISMATCH", path)
        require(len({o["quality"]["evaluated"] for o in options} - {None}) <= 1, "WORKLOAD_MISMATCH", path)
    distinct([c["id"] for c in cases], "INVALID_CASE", "cases")
    return cases


def _costing(option, rate):
    """Total each cost part exactly. A part with a missing price is None, and so is the total."""
    counts = option["counts"]
    price = {key: amount(option["costs"][key]["amount"], "INVALID_COST") for key in COSTS}

    def times(count, *factors):
        return None if None in factors else count * sum(factors)

    def labour(key):
        return None if price[key] is None else price[key] / 60 * rate

    parts = {
        "model": times(counts["executions"] + counts["retries"], price["model_fee_per_run"]),
        "work": times(counts["executions"], labour("work_minutes_per_execution")),
        "review": times(counts["executions"], labour("review_minutes_per_execution")),
        "correction": times(counts["corrections"], labour("correction_minutes_per_correction")),
        "failure": times(counts["human_fallbacks"], labour("fallback_minutes_per_fallback"),
                         price["failure_cost_per_fallback"]),
    }
    total = None if None in parts.values() else sum(parts.values(), Fraction(0))
    return parts, total, [key for key in COSTS if price[key] is None]


def _assess(case, option, rate):
    counts, goal = option["counts"], case["success"]
    parts, total, missing = _costing(option, rate)
    per_request = None if total is None else total / counts["requests"]
    quality = option["quality"]
    accuracy = None if quality["evaluated"] is None else Fraction(quality["correct"], quality["evaluated"])
    reasons = []
    if accuracy is None:
        reasons.append("ACCURACY_UNMEASURED")
    elif accuracy < Fraction(goal["min_accuracy"]):
        reasons.append("ACCURACY_BELOW_TARGET")
    if per_request is None:
        reasons.append("COST_UNKNOWN")
    elif per_request > Fraction(goal["max_cost_per_request"]):
        reasons.append("COST_OVER_LIMIT")
    if option["evidence"] != "measured":
        reasons.append("NOT_MEASURED")
    gate = None
    checks = []
    if option["kind"] == "ai":
        checks = _trial(case)
        for item in checks:
            if item["status"] != "passed":
                prefix = "ACCEPTANCE" if item["group"] == "results" else "SHADOW"
                reason = f"{prefix}_{item['status'].upper()}"
                if reason not in reasons:
                    reasons.append(reason)
        allowed = option["rollout"]["allowed_inputs"]
        if allowed is None:
            reasons.append("DISCLOSURE_UNCONFIRMED")
        elif not set(case["input_classes"]) <= set(allowed):
            reasons.append("DISCLOSURE_NOT_PERMITTED")
        gates = option["rollout"]["gates"]
        if gates:
            observed = [gates[k] for k in GATES[2:]]
            if None in observed or not gates["tests_total"] or not gates["generated_changes"]:
                gate = "unmeasured"
                reasons.append("CODE_GATE_UNMEASURED")
            else:
                reviewed = gates["reviewed_changes"] == gates["generated_changes"]
                tested = Fraction(gates["tests_passed"], gates["tests_total"]) >= Fraction(gates["test_pass_rate"])
                gate = "passed" if reviewed and tested else "failed"
                reasons += [code for code, ok in (("CODE_REVIEW_GATE_FAILED", reviewed),
                                                  ("CODE_TEST_GATE_FAILED", tested)) if not ok]
    return {
        "case": case["id"], "option": option["id"], "kind": option["kind"], "name": option["name"],
        "evidence": option["evidence"], "counts": dict(counts),
        "unassisted": counts["requests"] - counts["corrections"] - counts["human_fallbacks"],
        "accuracy": exact(accuracy), "costs": {key: exact(parts[key]) for key in PARTS},
        "total_cost": exact(total), "cost_per_request": exact(per_request), "unknown_costs": missing,
        "meets": not reasons, "reasons": reasons, "code_gate": gate, "trial_checks": checks,
        "_per": per_request, "_accuracy": accuracy, "_parts": parts, "_total": total,
    }


def _fee_limits(case, ai, passing):
    """Vary only the model price. Ties favor the eligible non-AI alternative."""
    attempts = ai["counts"]["executions"] + ai["counts"]["retries"]
    other = [cost for key, cost in ai["_parts"].items() if key != "model"]
    if not attempts or None in other:
        return None
    fixed = sum(other)
    budget = Fraction(case["success"]["max_cost_per_request"]) * ai["counts"]["requests"]
    alternative = next((row for row in passing if row["kind"] != "ai"), None)
    return {
        "attempts": attempts,
        "other_costs": exact(fixed),
        "budget_at_most": exact((budget - fixed) / attempts),
        "alternative": alternative["option"] if alternative else None,
        "cheaper_below": exact((alternative["_total"] - fixed) / attempts) if alternative else None,
    }


def analyze(data):
    with translate_failures("INVALID_AI_STRATEGY"):
        return _analyze(data)


def _analyze(data):
    cases = _validate(data)
    currency, rate = data["currency"], Fraction(data["hourly_rate"]["amount"])
    rows, decisions, plans, findings = [], [], [], []
    for case in cases:
        scored = [_assess(case, option, rate) for option in case["options"]]
        by_kind = {row["kind"]: row for row in scored}
        base, ai = by_kind["current"], by_kind["ai"]
        for row, option in zip(scored, case["options"]):
            ratio = None
            if row is not base and base["_per"] and row["_per"] is not None:
                ratio = (base["_per"] - row["_per"]) / base["_per"]
            proven = ratio is not None and row["evidence"] == base["evidence"] == "measured"
            # A supplier's or planner's claim is echoed as a claim. It never fills the measured field.
            row["_ratio"] = ratio
            row["reduction"] = {"measured": exact(ratio) if proven else None,
                                "projected": None if proven else exact(ratio),
                                "claimed_unverified": exact(amount(option["claimed_reduction"], "INVALID_OPTION"))}
        # Least change wins a tie: current work, then the non-AI improvement, then AI.
        passing = sorted((row for row in scored if row["meets"]),
                         key=lambda row: (row["_per"], KINDS.index(row["kind"])))
        chosen = passing[0] if passing else None
        verdict = "hold" if ai["reasons"] else "adopt" if chosen is ai else "not_selected"
        decisions.append({"case": case["id"], "kind": case["kind"], "target": case["target"],
                          "evaluation_set": case["evaluation_set"], "success": dict(case["success"]),
                          "recommended": chosen and chosen["option"], "ai": verdict,
                          "ai_reasons": list(ai["reasons"])})
        if "trial" in case:
            decisions[-1]["fee_limits"] = _fee_limits(case, ai, passing)
        option = next(o for o in case["options"] if o["kind"] == "ai")
        plan = option["rollout"]
        allowed = plan["allowed_inputs"]
        plans.append({"case": case["id"], "option": option["id"], "status": verdict,
                      "allowed_inputs": allowed,
                      "blocked_inputs": None if allowed is None else
                      [c for c in case["input_classes"] if c not in allowed],
                      "stop": dict(plan["stop"]), "review_owner": plan["review_owner"],
                      "rollback": plan["rollback"], "gates": plan["gates"] and dict(plan["gates"]),
                      "code_gate": ai["code_gate"]})
        if ai["reasons"]:
            findings.append(f"{case['id']}: AI introduction held ({', '.join(ai['reasons'])})")
        elif verdict == "not_selected":
            findings.append(f"{case['id']}: AI meets the conditions but {chosen['option']} costs no more")
        if ai["unknown_costs"]:
            findings.append(f"{case['id']}: unknown price for {', '.join(ai['unknown_costs'])}; not counted as zero")
        if ai["reduction"]["measured"] is None:
            findings.append(f"{case['id']}: no measured reduction for {ai['option']}; projections and claims "
                            "are not reported as results")
        if chosen is None:
            findings.append(f"{case['id']}: no option meets the success conditions; current work continues")
        rows += scored

    held = [d["case"] for d in decisions if d["ai"] == "hold"]
    adopted = [d["case"] for d in decisions if d["ai"] == "adopt"]
    summary = (f"AI introduction held for {', '.join(held)}." if held else
               f"AI adoption supported for {', '.join(adopted) or 'no case'}; "
               f"{len(decisions) - len(adopted)} case(s) keep a non-AI approach.")

    def money(value):
        return UNKNOWN if value is None else shown(value, 2)

    def share(row, key):
        return shown(row["_ratio"]) if row["reduction"][key] is not None else ""

    basis = {(c["id"], o["id"]): o["costs"] for c in cases for o in c["options"]}
    tables = [
        {"name": "Decisions", "headers": ["Case", "Kind", "Evaluation target", "Evaluation set", "Min accuracy",
                                          "Max cost per request", "Recommended", "AI decision", "AI hold reasons"],
         "rows": [[d["case"], d["kind"], d["target"], d["evaluation_set"], d["success"]["min_accuracy"],
                   d["success"]["max_cost_per_request"], d["recommended"] or "none", d["ai"],
                   ", ".join(d["ai_reasons"])] for d in decisions]},
        {"name": "Options", "headers": ["Case", "Option", "Kind", "Evidence", "Accuracy", "Cost per request",
                                        "Total cost", "Currency", "Meets conditions", "Reasons"],
         "rows": [[r["case"], r["option"], r["kind"], r["evidence"],
                   UNKNOWN if r["_accuracy"] is None else shown(r["_accuracy"]), money(r["_per"]),
                   money(r["_total"]), currency,
                   "yes" if r["meets"] else "no", ", ".join(r["reasons"])] for r in rows]},
        {"name": "Counts", "headers": ["Case", "Option", "Requests", "Executions", "Retries", "Corrections",
                                       "Human fallbacks", "Unassisted"],
         "rows": [[r["case"], r["option"], *(r["counts"][k] for k in COUNTS), r["unassisted"]] for r in rows]},
        {"name": "Costs", "headers": ["Case", "Option", "Model", "Work", "Review", "Correction", "Failure",
                                      "Currency", "Unknown prices"],
         "rows": [[r["case"], r["option"], *(money(r["_parts"][k]) for k in PARTS), currency,
                   ", ".join(r["unknown_costs"])] for r in rows]},
        {"name": "Cost basis", "headers": ["Case", "Option", "Item", "Unit amount", "Basis"],
         "rows": [[r["case"], r["option"], key, entry["amount"] or UNKNOWN, entry["basis"]]
                  for r in rows for key, entry in basis[r["case"], r["option"]].items()]
         + [["all", "all", "hourly_rate", data["hourly_rate"]["amount"], data["hourly_rate"]["basis"]]]},
        {"name": "Reductions", "headers": ["Case", "Option", "Measured", "Projected (not a result)",
                                           "Claimed (unverified)"],
         "rows": [[r["case"], r["option"], share(r, "measured"), share(r, "projected"),
                   r["reduction"]["claimed_unverified"] or ""]
                  for r in rows if r["kind"] != "current"]},
        {"name": "Rollout", "headers": ["Case", "Option", "Status", "Allowed inputs", "Blocked inputs",
                                        "Stop on wrong answer", "Stop on confidential input", "Review owner",
                                        "Rollback", "Code gate"],
         "rows": [[p["case"], p["option"], p["status"],
                   UNKNOWN if p["allowed_inputs"] is None else ", ".join(p["allowed_inputs"]),
                   UNKNOWN if p["blocked_inputs"] is None else ", ".join(p["blocked_inputs"]),
                   p["stop"]["wrong_answer"], p["stop"]["confidential_input"], p["review_owner"], p["rollback"],
                   p["code_gate"] or "not applicable"] for p in plans]},
    ]
    evidence_rows = []
    for row in rows:
        for item in row["trial_checks"]:
            source = item["evidence"] or {}
            evidence_rows.append([row["case"], row["option"], item["group"], item["key"], item["status"],
                                  source.get("evaluation_set", UNKNOWN), source.get("ref", UNKNOWN)])
    if evidence_rows:
        tables.append({"name": "Trial checks", "headers": ["Case", "Option", "Group", "Check", "Status",
                                                          "Observed set", "Source"], "rows": evidence_rows})
        limits = []
        for decision in decisions:
            if "fee_limits" not in decision:
                continue
            values = decision["fee_limits"]
            if values is None:
                limits.append([decision["case"], currency, *([UNKNOWN] * 5)])
                continue
            limits.append([decision["case"], currency, values["attempts"], values["other_costs"],
                           values["budget_at_most"], values["alternative"] or "none",
                           values["cheaper_below"] or "not applicable"])
        tables.append({"name": "Fee limits", "headers": [
            "Case", "Currency", "Billable runs", "Other costs", "Budget allows fee <=",
            "Eligible alternative", "Cheaper only if fee <",
        ], "rows": limits})
    for row in rows:
        for key in ("_per", "_accuracy", "_parts", "_total", "_ratio"):
            del row[key]
    return {
        "status": "held" if held else "ok", "summary": summary, "tables": tables, "findings": findings,
        "currency": currency, "period": data["period"], "hourly_rate": dict(data["hourly_rate"]),
        "decisions": decisions, "options": rows, "rollout": plans,
    }
