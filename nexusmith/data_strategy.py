"""Compare data strategy options against one set of business requirements.

Pure calculation over caller-supplied synthetic or approved data. Nothing here reads
files, calls a service or infers product behaviour: a capability counts only when the
selected product version cites a primary source for that same version.
"""

import re
from fractions import Fraction
from itertools import pairwise

from .brief import Problem, numeric, phrase, require, translate_failures

KINDS = ("status_quo", "scalar", "non_scalar")
FACTS = ("store", "owner", "purpose", "quality_issues", "consistency", "freshness_seconds", "retention_years")
GROUNDS = ("consistency", "freshness_seconds", "retention_years")
MODES = ("sync", "async", "batch")
IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,31}")
UNCONFIRMED = "UNCONFIRMED"


def record(value, keys, code, path=""):
    require(isinstance(value, dict) and value.keys() == set(keys), code, path)
    return value


def listing(value, code, path="", low=1, high=50):
    require(isinstance(value, list) and low <= len(value) <= high, code, path)
    return value


def ident(value, code, path=""):
    require(isinstance(value, str) and IDENT.fullmatch(value), code, path)
    return value


def text(value, code, path="", limit=200):
    require(phrase(value, limit), code, path)
    return value


def distinct(values, code, path=""):
    require(len(set(values)) == len(values), code, path)
    return values


def amount(value, code, path=""):
    """Parse an optional non-negative decimal string. None stays unknown, never zero."""
    try:
        parsed = numeric(value, path)
    except Problem as cause:
        raise Problem(code, path) from cause
    require(parsed is None or parsed >= 0, code, path)
    return parsed


def exact(value):
    """Render a Fraction without rounding: a finite decimal, otherwise 'n/d'."""
    if value is None:
        return None
    rest, places = value.denominator, 0
    while rest % 10 == 0:
        rest, places = rest // 10, places + 1
    while rest % 2 == 0:
        rest, places = rest // 2, places + 1
    while rest % 5 == 0:
        rest, places = rest // 5, places + 1
    if rest != 1:
        return f"{value.numerator}/{value.denominator}"
    return shown(value, places)


def shown(value, places=4):
    """Round half up for display only. Decisions always use the exact Fraction."""
    if value is None:
        return None
    scaled = abs(value) * 10**places
    whole = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    digits = str(whole).rjust(places + 1, "0")
    body = digits[: len(digits) - places] + ("." + digits[len(digits) - places :] if places else "")
    if "." in body:
        body = body.rstrip("0").rstrip(".")
    return ("-" if value < 0 and whole else "") + body


def example():
    """A fictional manufacturer. Product versions and spec sheets are invented fixtures."""
    def source(key, title, version, locator):
        return {"id": key, "title": title, "version": version, "primary": True, "locator": locator}

    return {
        "company": "Aozora Parts (fictional)",
        "currency": "JPY",
        "roles": {"proposer": "Data architect (proposal)", "evaluator": "Platform reviewer (fit)"},
        "assets": [
            {"id": "orders", "name": "Order ledger", "store": "PostgreSQL", "owner": "Sales operations",
             "purpose": "Accept and bill orders", "quality_issues": ["Duplicate order numbers after retries"],
             "consistency": "strict", "freshness_seconds": "5", "retention_years": "7"},
            {"id": "stock", "name": "Stock ledger", "store": "MySQL", "owner": "Logistics",
             "purpose": "Reserve and ship stock", "quality_issues": ["Nightly mismatch against orders"],
             "consistency": "strict", "freshness_seconds": "5", "retention_years": "7"},
            {"id": "shipments", "name": "Shipment events", "store": "Object storage", "owner": "Logistics",
             "purpose": "Trace deliveries", "quality_issues": [], "consistency": "eventual",
             "freshness_seconds": "3600", "retention_years": None},
            {"id": "customers", "name": "Customer master", "store": "PostgreSQL", "owner": None,
             "purpose": "Identify customers", "quality_issues": None, "consistency": None,
             "freshness_seconds": None, "retention_years": "10"},
        ],
        "requirements": [
            {"id": "R1", "text": "An order and its stock reservation commit or fail together",
             "fact": "consistency", "assets": ["orders", "stock"], "mandatory": True, "weight": 3,
             "check": {"capability": "atomic_commit_postgresql_mysql"}},
            {"id": "R2", "text": "Stock seen by order entry is at most 60 seconds old",
             "fact": "freshness_seconds", "assets": ["orders", "stock"], "mandatory": False, "weight": 2,
             "check": {"metric": "stock_lag_seconds", "max": "60"}},
        ],
        "flows": [
            {"source": "orders", "target": "stock", "data": "Reservation request", "mode": "sync"},
            {"source": "stock", "target": "shipments", "data": "Shipped quantities", "mode": "async"},
            {"source": "customers", "target": "orders", "data": "Customer identifiers", "mode": "batch"},
        ],
        "options": [
            {"id": "keep", "kind": "status_quo", "name": "Nightly reconciliation batch", "version": "2026-12",
             "specs": {"2026-12": {
                 "sources": [source("S-OPS-1", "Reconciliation runbook (fictional)", "2026-12", "section 2")],
                 "constraints": ["Mismatches are found the next morning"],
                 "capabilities": {"atomic_commit_postgresql_mysql": {"support": "no", "source": "S-OPS-1"}},
                 "metrics": {"stock_lag_seconds": {"value": "86400", "source": "S-OPS-1"}}}},
             "monthly_cost": {"amount": "400000", "basis": "Two operators correcting mismatches (fictional)"},
             "integration": {"policy": "Keep separate databases and reconcile nightly",
                             "component": None, "operator": None},
             "migration": []},
            {"id": "scalar", "kind": "scalar", "name": "ScalarDB transaction layer", "version": "3.16",
             "specs": {
                 "3.16": {
                     "sources": [source("S-SDB-316", "Synthetic ScalarDB 3.16 specification sheet", "3.16",
                                        "table 4")],
                     "constraints": ["All writers to both ledgers must go through the transaction layer"],
                     "capabilities": {"atomic_commit_postgresql_mysql":
                                      {"support": "yes", "source": "S-SDB-316"}},
                     "metrics": {"stock_lag_seconds": {"value": "5", "source": "S-SDB-316"}}},
                 "3.17": {
                     "sources": [source("S-SDB-317", "Synthetic ScalarDB 3.17 specification sheet", "3.17",
                                        "table 4")],
                     "constraints": ["Fixture only: this version drops the MySQL pairing"],
                     "capabilities": {"atomic_commit_postgresql_mysql":
                                      {"support": "no", "source": "S-SDB-317"}},
                     "metrics": {"stock_lag_seconds": {"value": "5", "source": "S-SDB-317"}}}},
             "monthly_cost": {"amount": "600000", "basis": "Fictional quotation Q-01, licence and operation"},
             "integration": {"policy": "Route order and stock writes through one transaction layer",
                             "component": "Transaction layer", "operator": "Platform team"},
             "migration": [
                 {"phase": "Shadow reads", "assets": ["orders"], "exit": "Read results match for 14 days",
                  "rollback": "Disable the shadow path"},
                 {"phase": "Joint writes", "assets": ["orders", "stock"],
                  "exit": "No mismatch in reconciliation for 30 days",
                  "rollback": "Return writers to direct connections and rerun reconciliation"}]},
            {"id": "merge", "kind": "non_scalar", "name": "Consolidate both ledgers into PostgreSQL",
             "version": "design-1",
             "specs": {"design-1": {
                 "sources": [source("S-DES-1", "Consolidation design note (fictional)", "design-1", "page 3")],
                 "constraints": ["Stock application must be rewritten for PostgreSQL"],
                 "capabilities": {"atomic_commit_postgresql_mysql": {"support": "yes", "source": "S-DES-1"}},
                 "metrics": {"stock_lag_seconds": {"value": "1", "source": "S-DES-1"}}}},
             "monthly_cost": {"amount": "900000", "basis": "Fictional estimate E-02 amortised over 36 months"},
             "integration": {"policy": "Move stock tables into the order database",
                             "component": "Consolidated database", "operator": "Sales operations"},
             "migration": [
                 {"phase": "Copy and verify", "assets": ["stock"], "exit": "Row counts and totals match",
                  "rollback": "Drop the copied tables"},
                 {"phase": "Cut over", "assets": ["orders", "stock"], "exit": "One week without rollback",
                  "rollback": "Repoint the stock application to MySQL"}]},
        ],
        "poc": {"max_weeks": "6", "max_cost": "3000000",
                "stop": ["A writer that cannot use the selected integration path is found"]},
    }


def _assets(data):
    assets = {}
    for i, item in enumerate(listing(data["assets"], "INVALID_ASSET", "assets")):
        path = f"assets/{i}"
        record(item, ("id", "name", *FACTS), "INVALID_ASSET", path)
        ident(item["id"], "INVALID_ASSET", path)
        text(item["name"], "INVALID_ASSET", path)
        for field in ("store", "owner", "purpose"):
            require(item[field] is None or phrase(item[field], 200), "INVALID_ASSET", f"{path}/{field}")
        issues = item["quality_issues"]
        require(issues is None or (isinstance(issues, list) and len(issues) <= 20
                                   and all(phrase(x, 200) for x in issues)), "INVALID_ASSET", path)
        require(item["consistency"] in (None, "strict", "eventual"), "INVALID_ASSET", f"{path}/consistency")
        for field in ("freshness_seconds", "retention_years"):
            amount(item[field], "INVALID_ASSET", f"{path}/{field}")
        require(item["id"] not in assets, "INVALID_ASSET", path)
        assets[item["id"]] = item
    return assets


def _requirements(data, assets):
    rules = listing(data["requirements"], "INVALID_REQUIREMENT", "requirements")
    for i, rule in enumerate(rules):
        path = f"requirements/{i}"
        record(rule, ("id", "text", "fact", "assets", "mandatory", "weight", "check"), "INVALID_REQUIREMENT", path)
        ident(rule["id"], "INVALID_REQUIREMENT", path)
        text(rule["text"], "INVALID_REQUIREMENT", path)
        require(rule["fact"] in GROUNDS and type(rule["mandatory"]) is bool
                and type(rule["weight"]) is int and 1 <= rule["weight"] <= 5, "INVALID_REQUIREMENT", path)
        listing(rule["assets"], "INVALID_REQUIREMENT", path)
        distinct(rule["assets"], "INVALID_REQUIREMENT", path)
        require(all(isinstance(a, str) and a in assets for a in rule["assets"]), "INVALID_REQUIREMENT", path)
        check = rule["check"]
        require(isinstance(check, dict) and check.keys() in ({"capability"}, {"metric", "max"}),
                "INVALID_REQUIREMENT", path)
        ident(check.get("capability", check.get("metric")), "INVALID_REQUIREMENT", path)
        if "max" in check:
            require(amount(check["max"], "INVALID_REQUIREMENT", path) is not None, "INVALID_REQUIREMENT", path)
    distinct([r["id"] for r in rules], "INVALID_REQUIREMENT", "requirements")
    return rules


def _spec(spec, path):
    record(spec, ("sources", "constraints", "capabilities", "metrics"), "INVALID_SPEC", path)
    sources = {}
    for source in listing(spec["sources"], "INVALID_SOURCE", path, 0):
        record(source, ("id", "title", "version", "primary", "locator"), "INVALID_SOURCE", path)
        ident(source["id"], "INVALID_SOURCE", path)
        for field in ("title", "version", "locator"):
            text(source[field], "INVALID_SOURCE", path)
        require(type(source["primary"]) is bool and source["id"] not in sources, "INVALID_SOURCE", path)
        sources[source["id"]] = source
    require(all(phrase(c, 300) for c in listing(spec["constraints"], "INVALID_SPEC", path, 0)),
            "INVALID_SPEC", path)
    for group, field in (("capabilities", "support"), ("metrics", "value")):
        require(isinstance(spec[group], dict) and len(spec[group]) <= 50, "INVALID_SPEC", path)
        for key, entry in spec[group].items():
            where = f"{path}/{group}/{key}"
            ident(key, "INVALID_SPEC", where)
            record(entry, (field, "source"), "INVALID_SPEC", where)
            if group == "metrics":
                amount(entry["value"], "INVALID_SPEC", where)
            else:
                require(entry["support"] in ("yes", "no", "unknown"), "INVALID_SPEC", where)
            require(entry["source"] is None or (isinstance(entry["source"], str) and entry["source"] in sources),
                    "INVALID_SOURCE", where)
    return sources


def _options(data, assets, rules):
    options = listing(data["options"], "INVALID_OPTION", "options", 3, 12)
    covered = sorted({a for rule in rules for a in rule["assets"]})
    for i, option in enumerate(options):
        path = f"options/{i}"
        record(option, ("id", "kind", "name", "version", "specs", "monthly_cost", "integration", "migration"),
               "INVALID_OPTION", path)
        ident(option["id"], "INVALID_OPTION", path)
        text(option["name"], "INVALID_OPTION", path)
        text(option["version"], "INVALID_OPTION", path, 40)
        require(option["kind"] in KINDS, "INVALID_OPTION", path)
        require(isinstance(option["specs"], dict) and len(option["specs"]) <= 12, "INVALID_SPEC", path)
        for version, spec in option["specs"].items():
            text(version, "INVALID_SPEC", path, 40)
            _spec(spec, f"{path}/specs/{version}")
        cost = record(option["monthly_cost"], ("amount", "basis"), "INVALID_COST", path)
        amount(cost["amount"], "INVALID_COST", path)
        text(cost["basis"], "INVALID_COST", path)
        plan = record(option["integration"], ("policy", "component", "operator"), "INVALID_INTEGRATION", path)
        text(plan["policy"], "INVALID_INTEGRATION", path, 300)
        steps = listing(option["migration"], "INVALID_MIGRATION", path, 0, 12)
        if option["kind"] == "status_quo":
            require(plan["component"] is None and plan["operator"] is None, "INVALID_INTEGRATION", path)
            require(not steps, "INVALID_MIGRATION", path)
            continue
        text(plan["component"], "INVALID_INTEGRATION", path)
        text(plan["operator"], "INVALID_INTEGRATION", path)
        for step in steps:
            record(step, ("phase", "assets", "exit", "rollback"), "INVALID_MIGRATION", path)
            for field in ("phase", "exit", "rollback"):
                text(step[field], "INVALID_MIGRATION", path, 300)
            listing(step["assets"], "INVALID_MIGRATION", path)
            require(all(isinstance(a, str) and a in assets for a in step["assets"]), "INVALID_MIGRATION", path)
        # A staged plan must reach every asset a requirement depends on, one reversible step at a time.
        require(steps and {a for s in steps for a in s["assets"]} >= set(covered), "INVALID_MIGRATION", path)
    distinct([o["id"] for o in options], "INVALID_OPTION", "options")
    for kind in KINDS:
        require(any(o["kind"] == kind for o in options), "MISSING_OPTION_KIND", kind)
    return options


def _judge(option, rule):
    """Return (result, reason, source id, observed value) for one option and requirement."""
    spec = option["specs"].get(option["version"])
    if spec is None:
        return "unknown", "NO_SPEC_FOR_VERSION", None, None
    check = rule["check"]
    group, key = ("capabilities", check["capability"]) if "capability" in check else ("metrics", check["metric"])
    entry = spec[group].get(key)
    if entry is None:
        return "unknown", "NOT_DOCUMENTED", None, None
    observed = entry.get("support", entry.get("value"))
    source = next((s for s in spec["sources"] if s["id"] == entry["source"]), None)
    if observed in (None, "unknown"):
        return "unknown", "NOT_DOCUMENTED", entry["source"], None
    if source is None or not source["primary"] or source["version"] != option["version"]:
        return "unknown", "NO_PRIMARY_SOURCE_FOR_VERSION", entry["source"], observed
    if "capability" in check:
        met = observed == "yes"
    else:
        met = Fraction(observed) <= Fraction(check["max"])
    return ("meets", "SUPPORTED", source["id"], observed) if met else ("fails", "NOT_SUPPORTED", source["id"],
                                                                      observed)


def _label(value):
    return str(value).replace('"', "#quot;")


def _diagram(assets, flows, rules, chosen):
    """Editable Mermaid source plus the same graph as plain nodes and edges."""
    plan = chosen["integration"] if chosen else None
    hub = plan and plan["component"]
    names = {key: f"A{i}" for i, key in enumerate(assets, 1)}
    nodes = [{"id": names[k], "asset": k, "label": a["name"], "store": a["store"] or UNCONFIRMED,
              "responsible": a["owner"] or UNCONFIRMED} for k, a in assets.items()]
    if hub:
        nodes.append({"id": "HUB", "asset": None, "label": hub, "store": chosen["name"],
                      "responsible": plan["operator"]})
    edges = []
    for flow in flows:
        pair = {flow["source"], flow["target"]}
        routed = bool(hub) and any(pair <= set(rule["assets"]) for rule in rules)
        label = f"{flow['data']} ({flow['mode']})"
        hops = [names[flow["source"]], "HUB", names[flow["target"]]] if routed else \
            [names[flow["source"]], names[flow["target"]]]
        edges += [{"from": a, "to": b, "label": label} for a, b in pairwise(hops)]
    lines = ["flowchart LR"]
    owners = list(dict.fromkeys(n["responsible"] for n in nodes))
    for i, owner in enumerate(owners, 1):
        lines.append(f'  subgraph B{i}["Responsible: {_label(owner)}"]')
        lines += [f'    {n["id"]}["{_label(n["label"])} / {_label(n["store"])}"]'
                  for n in nodes if n["responsible"] == owner]
        lines.append("  end")
    lines += [f'  {e["from"]} -->|"{_label(e["label"])}"| {e["to"]}' for e in edges]
    return {"format": "mermaid", "source": "\n".join(lines) + "\n", "nodes": nodes, "edges": edges,
            "boundaries": owners}


def analyze(data):
    with translate_failures("INVALID_DATA_STRATEGY"):
        return _analyze(data)


def _analyze(data):
    record(data, ("company", "currency", "roles", "assets", "requirements", "flows", "options", "poc"),
           "INVALID_DATA_STRATEGY")
    text(data["company"], "INVALID_DATA_STRATEGY", "company")
    currency = data["currency"]
    require(isinstance(currency, str) and currency.isascii() and currency.isalpha() and currency.isupper()
            and len(currency) == 3, "INVALID_CURRENCY", "currency")
    roles = record(data["roles"], ("proposer", "evaluator"), "INVALID_ROLES", "roles")
    for role in roles.values():
        text(role, "INVALID_ROLES", "roles")
    # Whoever proposes an option may not also certify that it fits.
    require(roles["proposer"].strip().casefold() != roles["evaluator"].strip().casefold(),
            "INVALID_ROLES", "roles")
    assets = _assets(data)
    rules = _requirements(data, assets)
    options = _options(data, assets, rules)
    flows = listing(data["flows"], "INVALID_FLOW", "flows", 0)
    for i, flow in enumerate(flows):
        record(flow, ("source", "target", "data", "mode"), "INVALID_FLOW", f"flows/{i}")
        require(all(isinstance(flow[k], str) and flow[k] in assets for k in ("source", "target"))
                and flow["source"] != flow["target"] and flow["mode"] in MODES, "INVALID_FLOW", f"flows/{i}")
        text(flow["data"], "INVALID_FLOW", f"flows/{i}")
    poc = record(data["poc"], ("max_weeks", "max_cost", "stop"), "INVALID_POC", "poc")
    weeks, budget = (amount(poc[k], "INVALID_POC", "poc") for k in ("max_weeks", "max_cost"))
    require(weeks and budget is not None, "INVALID_POC", "poc")
    require(all(phrase(s, 300) for s in listing(poc["stop"], "INVALID_POC", "poc", 0, 20)), "INVALID_POC", "poc")

    unconfirmed = [{"asset": key, "field": field} for key, a in assets.items() for field in FACTS
                   if a[field] is None]
    holds = []
    for rule in rules:
        gaps = [a for a in rule["assets"] if assets[a][rule["fact"]] is None]
        if gaps and rule["mandatory"]:
            holds.append({"code": "UNCONFIRMED_REQUIREMENT_BASIS", "option": None, "requirement": rule["id"],
                          "detail": f"{rule['fact']} is unconfirmed for {', '.join(gaps)}"})

    evaluations, summaries = [], []
    for option in options:
        results = {}
        for rule in rules:
            result, reason, source, observed = _judge(option, rule)
            results[rule["id"]] = result
            evaluations.append({"option": option["id"], "requirement": rule["id"], "mandatory": rule["mandatory"],
                                "result": result, "reason": reason, "source": source, "observed": observed,
                                "version": option["version"], "evaluator": roles["evaluator"]})
        needed = [results[r["id"]] for r in rules if r["mandatory"]]
        verdict = "rejected" if "fails" in needed else "undetermined" if "unknown" in needed else "eligible"
        cost = amount(option["monthly_cost"]["amount"], "INVALID_COST")
        spec = option["specs"].get(option["version"])
        summaries.append({
            "option": option["id"], "kind": option["kind"], "name": option["name"], "version": option["version"],
            "verdict": verdict, "monthly_cost": exact(cost), "cost_basis": option["monthly_cost"]["basis"],
            "preferred_score": sum(r["weight"] for r in rules if not r["mandatory"] and results[r["id"]] == "meets"),
            "constraints": list(spec["constraints"]) if spec else [],
            "sources": [dict(s) for s in spec["sources"]] if spec else [],
            "proposer": roles["proposer"], "evaluator": roles["evaluator"], "_cost": cost})
        if verdict == "undetermined":
            for row in evaluations:
                if row["option"] == option["id"] and row["mandatory"] and row["result"] == "unknown":
                    holds.append({"code": row["reason"], "option": option["id"], "requirement": row["requirement"],
                                  "detail": f"{option['name']} {option['version']} lacks usable primary evidence"})
        elif verdict == "eligible" and cost is None:
            holds.append({"code": "COST_UNKNOWN", "option": option["id"], "requirement": None,
                          "detail": f"{option['name']} has no monthly cost; unknown is not treated as zero"})

    eligible = [s for s in summaries if s["verdict"] == "eligible"]
    if not holds and not eligible:
        holds.append({"code": "NO_ELIGIBLE_OPTION", "option": None, "requirement": None,
                      "detail": "Every option fails a mandatory requirement"})
    chosen = None
    if not holds:
        # Eligibility comes before price; preferred requirements only break a price tie.
        ranked = sorted(eligible, key=lambda s: (s["_cost"], -s["preferred_score"]))
        best = ranked[0]
        if len(ranked) > 1 and (ranked[1]["_cost"], ranked[1]["preferred_score"]) == (
                best["_cost"], best["preferred_score"]):
            holds.append({"code": "TIED_OPTIONS", "option": None, "requirement": None,
                          "detail": f"{best['option']} and {ranked[1]['option']} are indistinguishable"})
        else:
            chosen = next(o for o in options if o["id"] == best["option"])
    for summary in summaries:
        del summary["_cost"]

    status = "held" if holds else "ok"
    scalar = "hold" if holds else "adopt" if chosen["kind"] == "scalar" else "reject"
    mandatory = [r for r in rules if r["mandatory"]]
    plan = {"selected": None, "policy": None, "component": None, "operator": None, "constraints": []}
    migration, trial = [], None
    if chosen:
        chosen_summary = next(s for s in summaries if s["option"] == chosen["id"])
        plan = {"selected": chosen["id"], **chosen["integration"], "constraints": chosen_summary["constraints"]}
        migration = [{"step": i, **step} for i, step in enumerate(chosen["migration"], 1)]
        if chosen["kind"] != "status_quo":
            def target(rule):
                check = rule["check"]
                return (f"{check['capability']} is observed" if "capability" in check
                        else f"{check['metric']} <= {check['max']}")
            trial = {
                "option": chosen["id"], "version": chosen["version"],
                "max_weeks": exact(weeks), "max_cost": exact(budget), "currency": currency,
                "pass": [{"requirement": r["id"], "criterion": f"{target(r)} on version {chosen['version']}"}
                         for r in mandatory],
                "stop": [*(f"{r['id']} cannot be demonstrated: {target(r)}" for r in mandatory),
                         f"Elapsed time exceeds {exact(weeks)} weeks or spend exceeds {exact(budget)} {currency}",
                         f"The product version under test is no longer {chosen['version']}; evaluate again",
                         *poc["stop"]]}

    if chosen:
        summary = (f"Selected {chosen['name']} {chosen['version']} ({chosen['kind']}); "
                   f"Scalar product option: {scalar}.")
    else:
        summary = f"Decision held: {len(holds)} open item(s). No option is selected."
    findings = [f"{h['code']}: {h['detail']}" for h in holds]
    findings += [f"UNCONFIRMED: {u['asset']}.{u['field']} is not a confirmed fact" for u in unconfirmed]
    if chosen:
        findings += [f"{s['option']} {s['verdict']}: " + ", ".join(
            f"{e['requirement']}={e['result']}" for e in evaluations if e["option"] == s["option"])
            for s in summaries]

    def cell(value):
        if value is None:
            return UNCONFIRMED
        return ("; ".join(value) or "None reported") if isinstance(value, list) else value

    def blank(value):
        return "" if value is None else value

    diagram = _diagram(assets, flows, rules, chosen)
    tables = [
        {"name": "Assets", "headers": ["Asset", "Name", "Store", "Owner", "Purpose", "Quality issues",
                                       "Consistency", "Freshness (s)", "Retention (y)", "Unconfirmed fields"],
         "rows": [[k, a["name"], *(cell(a[f]) for f in FACTS), ", ".join(f for f in FACTS if a[f] is None)]
                  for k, a in assets.items()]},
        {"name": "Options", "headers": ["Option", "Kind", "Name", "Version", "Verdict", "Monthly cost", "Currency",
                                        "Cost basis", "Preferred score", "Proposer", "Evaluator"],
         "rows": [[s["option"], s["kind"], s["name"], s["version"], s["verdict"],
                   s["monthly_cost"] or "UNKNOWN", currency, s["cost_basis"], s["preferred_score"],
                   s["proposer"], s["evaluator"]] for s in summaries]},
        {"name": "Fit", "headers": ["Option", "Version", "Requirement", "Mandatory", "Result", "Reason",
                                    "Observed", "Source", "Evaluator"],
         "rows": [[e["option"], e["version"], e["requirement"], "yes" if e["mandatory"] else "no", e["result"],
                   e["reason"], blank(e["observed"]), blank(e["source"]), e["evaluator"]] for e in evaluations]},
        {"name": "Sources", "headers": ["Option", "Source", "Title", "Version", "Primary", "Locator"],
         "rows": [[s["option"], x["id"], x["title"], x["version"], "yes" if x["primary"] else "no", x["locator"]]
                  for s in summaries for x in s["sources"]]},
        {"name": "Constraints", "headers": ["Option", "Version", "Constraint"],
         "rows": [[s["option"], s["version"], c] for s in summaries for c in s["constraints"]]},
        {"name": "Integration", "headers": ["Selected", "Policy", "Component", "Operator"],
         "rows": [[plan["selected"], plan["policy"], blank(plan["component"]), blank(plan["operator"])]]
         if plan["selected"] else []},
        {"name": "Flows", "headers": ["From", "To", "Data and mode", "From responsible", "To responsible"],
         "rows": [[e["from"], e["to"], e["label"],
                   *(next(n["responsible"] for n in diagram["nodes"] if n["id"] == e[k]) for k in ("from", "to"))]
                  for e in diagram["edges"]]},
        {"name": "Migration", "headers": ["Step", "Phase", "Assets", "Exit condition", "Rollback"],
         "rows": [[m["step"], m["phase"], ", ".join(m["assets"]), m["exit"], m["rollback"]] for m in migration]},
        {"name": "PoC", "headers": ["Type", "Condition"],
         "rows": ([["pass", p["criterion"]] for p in trial["pass"]] + [["stop", s] for s in trial["stop"]])
         if trial else []},
    ]
    return {
        "status": status, "summary": summary, "tables": tables, "findings": findings,
        "company": data["company"], "currency": currency, "roles": dict(roles),
        "decision": {"selected": chosen and chosen["id"], "kind": chosen and chosen["kind"], "scalar": scalar,
                     "rule": "eligible_then_lowest_cost_then_preferred_score"},
        "holds": holds, "unconfirmed": unconfirmed, "options": summaries, "evaluations": evaluations,
        "integration": plan, "diagram": diagram, "migration": migration, "poc": trial,
    }
