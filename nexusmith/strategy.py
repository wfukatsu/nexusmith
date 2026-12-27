"""Offline, evidence-bound option comparison and migration analysis."""

import re
from copy import deepcopy
from fractions import Fraction
from itertools import groupby
from pathlib import Path

from .brief import compute, decode, digest, encoded, numeric, phrase, require
from .strategy_graph import catalog, index, schedule, words
from .workspace import read_local

AXES = {
    "cost": ("JPY", "min"),
    "months": ("months", "min"),
    "availability": ("basis_points", "max"),
}


def score_option(observed, rules):
    """Use the same mandatory tests and exact preference points in both views."""
    tests, points = {}, Fraction()
    incomplete = False
    for axis, rule in rules.items():
        number, limit = observed[axis], rule["limit"]
        sign = -1 if rule["direction"] == "min" else 1
        if number is None or limit is None:
            tests[axis] = "unknown"
        else:
            tests[axis] = "pass" if sign * (number - limit) >= 0 else "fail"
        if None in (number, rule["weight"], rule["scale"]):
            incomplete = True
        else:
            points += sign * Fraction(number * rule["weight"], rule["scale"])
    return tests, None if incomplete else points


def evaluate(data):
    require(data["format"] == "nexusmith/strategy@1", "UNSUPPORTED_STRATEGY_VERSION")
    words(data, ("project", "period", "basis", "owner"), 36)
    require(data["tax"] in ("including", "excluding"), "TAX_MISMATCH")
    facts = data["facts"]
    require(
        1 <= len(facts) <= 200
        and all(re.fullmatch(r"(AS|F)-\d{3,4}", k) for k in facts)
    )
    amounts = {}
    for key, fact in facts.items():
        require(fact.keys() == {"value", "unit", "label", "source", "revision"})
        require(
            phrase(fact["label"], 28)
            and phrase(fact["source"], 110)
            and phrase(fact["unit"], 24)
        )
        require(
            type(fact["revision"]) is int and 0 < fact["revision"] <= 999999,
            "INVALID_REVISION",
        )
        number = numeric(fact["value"], key)
        require(
            number is None
            or (
                number >= 0
                and number.denominator == 1
                and (fact["unit"] != "basis_points" or number <= 10000)
            ),
            "INVALID_PLAN_VALUE",
            key,
        )
        amounts[key] = None if number is None else int(number)

    def value(key, unit):
        require(key in facts and facts[key]["unit"] == unit, "UNIT_MISMATCH", key)
        return amounts[key]

    options = index(data["options"], r"[a-z][a-z0-9_-]{0,19}", limit=12)
    migration = data["migration"]
    staged = migration["option"]
    require(
        len(options) >= 3
        and "retain" in options
        and staged in options
        and staged != "retain"
    )
    plan = schedule(migration, value)
    architecture = catalog(data["architecture"], {s["id"] for s in plan["steps"]})
    criteria = data["criteria"]
    require(criteria.keys() == AXES.keys())
    rules = {}
    for axis, (unit, direction) in AXES.items():
        rule = criteria[axis]
        words(rule, ("owner", "reason"))
        limit = value(rule["limit"], unit)
        weight = value(rule["weight"], "points")
        scale = value(rule["scale"], unit)
        require(scale != 0, "ZERO_SCALE")
        rules[axis] = {
            "direction": direction,
            "limit": limit,
            "weight": weight,
            "scale": scale,
        }
    require(
        any(r["weight"] is None or r["weight"] > 0 for r in rules.values()),
        "NO_PREFERENCE",
    )
    rows = []
    for key, option in options.items():
        words(option, ("period", "basis"))
        refs = option["values"]
        require(
            refs.keys() == AXES.keys() - ({"months"} if key == staged else set()),
            "INVALID_OPTION",
        )
        observed = {axis: value(ref, AXES[axis][0]) for axis, ref in refs.items()}
        if key == staged:
            if observed["cost"] is not None:
                observed["cost"] += plan["investment"]
            observed["months"] = plan["retirement"]
        tests, points = score_option(observed, rules)
        state = "eligible"
        if any(option[name] != data[name] for name in ("period", "basis", "tax")):
            state = "incomparable"
        elif "fail" in tests.values():
            state = "failed"
        elif (
            "unknown" in tests.values()
            or points is None
            or key == staged
            and (
                plan["warnings"]
                or any(w["code"] != "CONTEXT_CYCLE" for w in architecture["warnings"])
            )
        ):
            state = "unknown"
        rows.append(
            {
                "id": key,
                "state": state,
                "tests": tests,
                "values": observed,
                "points": str(points) if state == "eligible" else None,
            }
        )
    eligible = [r for r in rows if r["state"] == "eligible"]
    eligible.sort(key=lambda r: -Fraction(r["points"]))
    tiers = [
        sorted(r["id"] for r in group)
        for _, group in groupby(eligible, key=lambda r: r["points"])
    ]
    states = {r["state"] for r in rows}
    if "incomparable" in states:
        status = "incomparable"
    elif "unknown" in states:
        status = "unknown"
    elif not tiers:
        status = "none"
    elif len(tiers[0]) > 1:
        status = "tie"
    else:
        status = "selected"
    result = {
        "status": status,
        "selected": tiers[0][0] if status == "selected" else None,
        "tiers": tiers,
    }
    return {
        "result": result,
        "rules": rules,
        "options": rows,
        "architecture": architecture,
        "migration": plan,
    }


def assess(data):
    report = evaluate(data)
    cases = data["sensitivity"]
    require(isinstance(cases, list) and 1 <= len(cases) <= 16)
    report["sensitivity"] = []
    for case in cases:
        words(case, ("name",))
        key = case["ref"]
        require(key in data["facts"], "INVALID_REFERENCE")
        revised = deepcopy(data)
        revised["facts"][key]["value"] = case["value"]
        outcome = evaluate(revised)["result"]
        report["sensitivity"].append(
            {**case, **outcome, "changed": outcome != report["result"]}
        )
    return report


def impact(before, after, previous, current):
    require(before["project"] == after["project"], "SCOPE_DENIED", status="denied")
    old, new = before["architecture"], after["architecture"]
    require(old["source"] == new["source"], "CATALOG_SOURCE_CHANGED")
    require(
        new["revision"] >= old["revision"]
        and (new["revision"] != old["revision"] or new["catalog"] == old["catalog"]),
        "REVISION_CONFLICT",
    )
    for key in before["facts"].keys() & after["facts"].keys():
        prev, item = before["facts"][key], after["facts"][key]
        require(
            prev == item or prev["revision"] < item["revision"],
            "REVISION_CONFLICT",
            key,
        )
    old_findings, new_findings = (
        r["architecture"]["findings"] for r in (previous, current)
    )
    require(old_findings.keys() <= new_findings.keys(), "EXPLICIT_WITHDRAWAL_REQUIRED")
    steps = set()
    for name in old_findings.keys() | new_findings.keys():
        left, right = old_findings.get(name), new_findings.get(name)
        if left != right:
            steps.update(item["step"] for item in (left, right) if item)
    old_plan, new_plan = (
        index(r["migration"]["steps"], r"M\d{2}") for r in (previous, current)
    )
    steps.update(
        key
        for key in old_plan.keys() | new_plan.keys()
        if old_plan.get(key) != new_plan.get(key)
    )
    for layer, original in previous["migration"]["layers"].items():
        amended = current["migration"]["layers"][layer]
        if amended != original:
            steps.update((original["step"], amended["step"]))

    def decision_basis(d, report):
        selected = report["result"]["selected"]
        return [
            report["result"],
            d["period"],
            d["basis"],
            d["tax"],
            d["criteria"],
            report["rules"],
            [
                r if r["id"] == selected else [r["id"], r["state"], r["tests"]]
                for r in report["options"]
            ],
            report["architecture"]["findings"]
            if selected == d["migration"]["option"]
            else None,
        ]

    reapprove = decision_basis(before, previous) != decision_basis(after, current)
    return {
        "steps": sorted(steps),
        "recommendation": reapprove,
        "facts": sorted(
            k
            for k in before["facts"].keys() | after["facts"].keys()
            if before["facts"].get(k) != after["facts"].get(k)
        ),
    }


def comparison_binding(spec, comparison):
    """A compiled selection can only be revised by rerunning the source comparison."""
    return digest(
        [comparison, spec["nodes"], spec["metrics"], spec["pass"], spec.get("roadmap")]
    )


def comparison_evidence(spec, rows):
    """Resolve the comparison against this ledger, never a second copy of its numbers."""
    bundle = spec["strategy_comparison"]
    code = "STALE_STRATEGY_COMPARISON"
    require(
        isinstance(bundle, dict) and bundle.keys() == {"binding", "comparison"}, code
    )
    group = bundle["comparison"]
    require(
        isinstance(group, dict)
        and group.keys() == {"period", "basis", "tax", "rules", "options"}
        and bundle["binding"] == comparison_binding(spec, group)
        and "comparison" not in spec
        and phrase(group["period"], 36)
        and phrase(group["basis"], 36)
        and group["tax"] in ("including", "excluding")
        and isinstance(group["rules"], dict)
        and group["rules"].keys() == AXES.keys()
        and isinstance(group["options"], list)
        and 3 <= len(group["options"]) <= 12,
        code,
    )

    def resolve(key, unit):
        require(isinstance(key, str) and key in rows, code)
        row = rows[key]
        require(row["unit"] == unit and row["exact"] is not None, code)
        if unit == "JPY":
            require(row["tax"] == group["tax"], code)
        return row["ref"]

    rules = {}
    numeric_rules = {}
    for axis, (unit, direction) in AXES.items():
        rule = group["rules"][axis]
        require(
            isinstance(rule, dict) and rule.keys() == {"limit", "weight", "scale"}, code
        )
        rules[axis] = {
            "direction": direction,
            "limit": resolve(rule["limit"], unit),
            "weight": resolve(rule["weight"], "points"),
            "scale": resolve(rule["scale"], unit),
        }
        numeric_rules[axis] = {
            name: Fraction(rows[ref]["exact"]) for name, ref in rule.items()
        }
        numeric_rules[axis]["direction"] = direction
        require(
            numeric_rules[axis]["scale"] > 0 and numeric_rules[axis]["weight"] >= 0,
            code,
        )
    options = {}
    leaders = []
    for item in group["options"]:
        require(
            isinstance(item, dict) and item.keys() == {"id", "refs", "state", "points"},
            code,
        )
        key = item["id"]
        require(
            isinstance(key, str)
            and re.fullmatch(r"[a-z][a-z0-9_-]{0,19}", key)
            and key not in options
            and isinstance(item["refs"], dict)
            and item["refs"].keys() == AXES.keys(),
            code,
        )
        refs = item["refs"]
        resolved = {k: resolve(refs[k], unit) for k, (unit, _) in AXES.items()}
        observed = {axis: Fraction(rows[ref]["exact"]) for axis, ref in refs.items()}
        tests, points = score_option(observed, numeric_rules)
        eligible = all(test == "pass" for test in tests.values())
        require(item["state"] == ("eligible" if eligible else "failed"), code)
        require(item["points"] == (str(points) if eligible else None), code)
        if eligible:
            leaders.append((points, key))
        options[key] = {
            "refs": resolved,
            "state": item["state"],
            "points": item["points"],
        }
    require("retain" in options, code)
    leaders.sort(reverse=True)
    require(leaders and (len(leaders) == 1 or leaders[0][0] > leaders[1][0]), code)
    winner = options[leaders[0][1]]
    require(
        [winner["refs"][k] for k in AXES] == [rows[k]["ref"] for k in spec["metrics"]],
        code,
    )
    return {
        "period": group["period"],
        "basis": group["basis"],
        "tax": group["tax"],
        "method": "Enforce limits first. Maximize the sum of weight times value divided by scale. "
        "Negate terms for minimized axes. Independently check the computed points.",
        "rules": rules,
        "options": options,
    }


def native(data, report):
    """Compile all decision inputs. Use the selected option for the headline metrics."""
    selected = report["result"]["selected"]
    require(selected, "SELECTION_REQUIRED")
    current = evaluate(data)
    require(all(report[k] == v for k, v in current.items()), "STRATEGY_MISMATCH")
    options = {o["id"]: dict(o["values"]) for o in data["options"]}
    staged = data["migration"]["option"]
    nodes, roadmap = {}, []
    for key, item in data["facts"].items():
        nodes[key] = {k: item[k] for k in ("value", "unit", "label")}
        nodes[key]["source"] = f"{item['source']} ({key}@{item['revision']})"
        if item["unit"].startswith("JPY"):
            nodes[key]["tax"] = data["tax"]
    plan = report["migration"]
    metrics = options[staged]
    for i, (label, value) in enumerate(
        (("Dual operation", plan["overlap"]), ("Retirement", plan["retirement"]))
    ):
        nodes[f"AS-9000{i}"] = {
            "label": label,
            "value": str(value),
            "unit": "months",
            "source": "strategy.xlsx / Plan, inclusive months",
        }
    metrics["months"] = "AS-90001"
    nodes["CALC-001"] = {
        "label": "Dual operating cost",
        "unit": "JPY",
        "op": "multiply",
        "inputs": [data["migration"]["dual_run_rate"], "AS-90000"],
    }
    for step in plan["steps"]:
        roadmap.append(
            {
                "id": step["id"],
                "name": step["name"],
                "after": step["after"],
                "basis": step["duration"],
                "period": f"M{step['start']} - M{step['end']}",
            }
        )
    for i, ref in enumerate(["CALC-001", *(s["cost"] for s in plan["steps"])], 2):
        key = f"CALC-{i:03}"
        nodes[key] = {
            "label": "Running investment",
            "unit": "JPY",
            "op": "add",
            "inputs": [metrics["cost"], ref],
        }
        metrics["cost"] = key
    metrics = options[selected]
    if selected != staged:
        roadmap = []
    for i, (axis, (_, direction)) in enumerate(AXES.items(), 1):
        nodes[f"CR-{i:03}"] = {
            "label": axis.capitalize(),
            "unit": "verdict",
            "op": "le" if direction == "min" else "ge",
            "inputs": [metrics[axis], data["criteria"][axis]["limit"]],
        }
    rules = {
        axis: {field: rule[field] for field in ("limit", "weight", "scale")}
        for axis, rule in data["criteria"].items()
    }
    comparison = {
        "period": data["period"],
        "basis": data["basis"],
        "tax": data["tax"],
        "rules": rules,
        "options": [
            {
                "id": row["id"],
                "refs": options[row["id"]],
                "state": row["state"],
                "points": row["points"],
            }
            for row in report["options"]
        ],
    }
    used = {key for refs in options.values() for key in refs.values()}
    used.update(key for rule in rules.values() for key in rule.values())
    for item in nodes.values():
        used.update(item.get("inputs", []))
    used.update(step["basis"] for step in roadmap)
    brief = dict(
        title="Core modernization",
        question="Which option meets the constraints?",
        owner=data["owner"],
        alternative="Compare retention and every alternative on the same cost and time basis.",
        challenge="Recheck assumptions, exclusions and dependencies before commitment.",
        flow=["Validate", "Compare", "Decide"],
        metrics=[metrics[k] for k in AXES],
        topics=["finance", "data", "strategy", "roadmap"],
        nodes={k: v for k, v in nodes.items() if k in used or k.startswith("CR-")},
        next="Confirm the assumptions and stop conditions with their owners.",
        **{
            "pass": f"Prefer {selected} under the reviewed weights and constraints.",
            "fail": "Reopen selection and compare every feasible alternative.",
        },
    )
    if roadmap:
        brief["roadmap"] = roadmap
    brief["strategy_comparison"] = {
        "comparison": comparison,
        "binding": comparison_binding(brief, comparison),
    }
    require(compute(brief)["verdict"] == "pass", "STRATEGY_MISMATCH")
    return brief


def load(path):
    return decode(read_local(path.parent, path.name, 2_000_000))


def checked(directory, *, previous=False):
    manifest = load(directory / "manifest.json")
    require(manifest["format"] == "nexusmith/strategy-bundle@1")
    source = load(directory / "source.json")
    report = assess(source)
    require(report == load(directory / "assessment.json"), "STRATEGY_MISMATCH")
    from .strategy_output import files

    expected = files(source, report)
    require(
        set(manifest["files"])
        == set(expected) | {"source.json", "assessment.json", "impact.json"},
        "MISSING_OUTPUT",
    )
    require(
        {item.name for item in directory.iterdir()}
        == set(manifest["files"]) | {"manifest.json"},
        "UNEXPECTED_FILE",
    )
    edited = []
    for name, fingerprint in manifest["files"].items():
        content = read_local(directory, name)
        matches = digest(content) == fingerprint
        if name in expected:
            matches = matches and content == expected[name]
        if not matches:
            require(previous and name in expected, "OUTPUT_CHANGED", name)
            edited.append(name)
    return source, report, edited


def generate(args):
    from .strategy_output import files

    data = load(args.input)
    if getattr(args, "catalog", None):
        a = data["architecture"]
        require(
            a["approved"] is True and a["disclosure"] == "internal",
            "SCOPE_DENIED",
            status="denied",
        )
        doc = load(args.catalog)
        require(digest(doc) == a["catalog_digest"], "CATALOG_DIGEST_MISMATCH")
        a["catalog"] = doc
    require(len(encoded(data)) <= 2_000_000, "STRATEGY_TOO_LARGE")
    report = assess(data)
    delta = {"initial": True}
    generated = files(data, report)
    if args.previous:
        source, old, edited = checked(args.previous, previous=True)
        delta = {**impact(source, data, old, report), "manual_review": sorted(edited)}
        original = files(source, old)
        delta["changed_files"] = sorted(
            key
            for key in original.keys() | generated.keys()
            if original.get(key) != generated.get(key)
        )
    outputs = {
        **generated,
        "source.json": encoded(data),
        "assessment.json": encoded(report),
        "impact.json": encoded(delta),
    }
    require(len(outputs["assessment.json"]) <= 2_000_000)
    manifest = {
        "format": "nexusmith/strategy-bundle@1",
        "files": {k: digest(v) for k, v in outputs.items()},
    }
    args.out.mkdir(mode=0o700, exist_ok=False)
    for name, content in {**outputs, "manifest.json": encoded(manifest)}.items():
        with (args.out / name).open("xb") as stream:
            stream.write(content)
    return {
        "status": "ok"
        if report["result"]["selected"] and not delta.get("manual_review")
        else "needs_input",
        "result": report["result"],
        "review": delta,
        "approval": "pending",
    }


def check(args):
    _, report, _ = checked(args.directory)
    return {"status": "ok", "result": report["result"], "approval": "pending"}


def configure(commands):
    from . import dissent

    p = commands.add_parser(
        "strategy", help="Compare alternatives and compile a five-year migration plan"
    )
    p.add_argument("input", type=Path)
    p.add_argument(
        "--catalog",
        type=Path,
        help="Load the approved, digest-pinned external design report",
    )
    p.add_argument("--previous", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(handler=generate)
    p = commands.add_parser("strategy-check", help="Recompute a local strategy bundle")
    p.add_argument("directory", type=Path)
    p.set_defaults(handler=check)
    dissent.configure(commands)
