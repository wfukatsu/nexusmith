"""Render private, editable planning files. No macros, hyperlinks, or external data access."""

import html
from datetime import datetime
from fractions import Fraction
from io import BytesIO
from xml.etree import ElementTree as ET

import xlsxwriter

from .brief import encoded
from .strategy import AXES, native
from .strategy_graph import CHAIN, LAYERS

MISSING = "not confirmed"
WARNINGS = {
    "CONTEXT_CYCLE": "Contexts depend on each other in a cycle",
    "MISSING_CONTEXT": "Approved contexts are absent from the catalog",
    "FINDING_PENDING": "The finding is not yet verified",
    "FINDING_MISSING": "The finding's event is absent from the catalog",
    "FINDING_WITHDRAWN": "The finding was withdrawn",
    "BUDGET_EXCEEDED": "Planned investment exceeds the annual budget",
    "STAFF_EXCEEDED": "Peak staffing exceeds the available staff",
    "HORIZON_EXCEEDED": "The plan runs past month 60",
}


def shown(value):
    """Label a missing input. Never substitute a number."""
    return MISSING if value is None else str(value)


def notice(warning):
    code = warning["code"]
    where = []
    if "step" in warning:
        where.append(f"step {warning['step']}")
    if "event" in warning:
        where.append(f"event {warning['event']}")
    if "year" in warning:
        where.append(f"year {warning['year']}")
    if "contexts" in warning:
        where.append("contexts " + " → ".join(warning["contexts"]))
    text = WARNINGS.get(code, "Review required")
    place = " (" + ", ".join(where) + ")" if where else ""
    return f"- Review [{code}] {text}{place}."


def term_cost(row):
    cost = row["values"]["cost"]
    if cost is None:
        return f"The total cost for {row['id']} is not confirmed."
    return f"{row['id']} costs JPY {cost} over the term."


def diagram(items, edges, name):
    file = ET.Element("mxfile", host="app.diagrams.net")
    graph = ET.SubElement(
        ET.SubElement(file, "diagram", name=name), "mxGraphModel", grid="1"
    )
    root = ET.SubElement(graph, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    for key, label, column, row in items:
        node = ET.SubElement(
            root,
            "mxCell",
            id=key,
            value=label,
            vertex="1",
            parent="1",
            style="rounded=1;whiteSpace=wrap;spacing=10;fontSize=14;fillColor=#e2f5ef;strokeColor=#077662;",
        )
        ET.SubElement(
            node,
            "mxGeometry",
            x=str(40 + 350 * column),
            y=str(40 + 200 * row),
            width="270",
            height="145",
            **{"as": "geometry"},
        )
    for idx, (start, end) in enumerate(edges):
        link = ET.SubElement(
            root,
            "mxCell",
            id=f"edge-{idx}",
            parent="1",
            source=start,
            target=end,
            edge="1",
            style="edgeStyle=orthogonalEdgeStyle;endArrow=block;strokeWidth=2;",
        )
        ET.SubElement(link, "mxGeometry", relative="1", **{"as": "geometry"})
    return ET.tostring(file, encoding="utf-8", xml_declaration=True)


def diagrams(report):
    plan = report["migration"]
    findings = report["architecture"]["findings"]
    outputs = {}
    for name, view in (("as-is", "current"), ("target", "target")):
        items, edges = [], []
        for i, key in enumerate(LAYERS):
            layer = plan["layers"][key]
            items.append(
                (f"layer-{i}", f"{layer['step']} / {key}\n{layer[view]}", i % 2, i // 2)
            )
        row = 2
        for event, finding in findings.items():
            prefix = f"{finding['step']} / {event} [{finding['status']}]"
            dep = finding["dependency"]
            if view == "target" or not dep or finding["status"] == "withdrawn":
                label = (
                    finding["target"]
                    if finding["status"] == "verified"
                    else "Review required"
                )
                items.append((f"finding-{row}", f"{prefix}\n{label}", 0, row))
                row += 1
                continue
            source = f"origin-{row}"
            items.append((source, f"{prefix}\n{dep['origin']}", 0, row))
            for target in dep["targets"]:
                items.append(
                    (f"receiver-{row}", f"{finding['step']} / {target}", 1, row)
                )
                edges.append((source, f"receiver-{row}"))
                row += 1
            if not dep["targets"]:
                row += 1
        outputs[f"{name}.drawio"] = diagram(items, edges, name)
    steps = plan["steps"]
    items, edges = [], []
    for i, step in enumerate(steps):
        label = f"{step['id']} / {step['name']}\nM{step['start']} - M{step['end']}\n{step['done']}"
        items.append(
            (step["id"], label, (i % 3 if i // 3 % 2 == 0 else 2 - i % 3), i // 3)
        )
        edges.extend((parent, step["id"]) for parent in step["after"])
    outputs["roadmap.drawio"] = diagram(items, edges, "Investment milestones")
    return outputs


def workbook(data, report):
    buf = BytesIO()
    book = xlsxwriter.Workbook(
        buf, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    )
    book.set_properties({"created": datetime(2000, 1, 1)})
    header = book.add_format(
        {
            "bold": True,
            "bg_color": "#154654",
            "font_color": "white",
            "valign": "vcenter",
        }
    )
    wrapped = book.add_format({"text_wrap": True, "valign": "vcenter"})
    editable = book.add_format(
        {"font_color": "#005ABA", "bg_color": "#EDF5FF", "num_format": "#,##0"}
    )
    money = book.add_format({"num_format": "#,##0.00"})

    def sheet(name, fields):
        ws = book.add_worksheet(name)
        ws.freeze_panes(1, 1)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.set_default_row(42)
        ws.set_row(0, 28)
        ws.write_row(0, 0, fields, header)
        ws.set_column(0, len(fields) - 1, 21, wrapped)
        return ws

    summary = book.add_worksheet("Overview")
    summary.hide_gridlines(2)
    summary.set_landscape()
    summary.fit_to_pages(1, 1)
    summary.set_column("A:A", 22)
    summary.set_column("B:B", 32)
    summary.set_column("C:E", 22)
    summary.set_column("F:F", 32)
    summary.set_row(0, 34)
    selected = report["result"]["selected"]
    summary.merge_range(
        "A1:F1",
        f"Five-year comparison  /  {selected or report['result']['status']}",
        header,
    )
    summary.merge_range(
        "A2:F2", f"{data['period']}   •   {data['basis']}   •   Internal review pending"
    )
    summary.write_row(
        "A4",
        [
            "Option",
            "Total cost (JPY)",
            "End month",
            "Availability (bp)",
            "Review state",
            "Failed or unknown limits",
        ],
        header,
    )
    for row, option in enumerate(report["options"], 4):
        summary.set_row(row, 30)
        summary.write(
            row, 0, option["id"], header if option["id"] == selected else wrapped
        )
        for index, axis in enumerate(AXES, 1):
            value = option["values"][axis]
            if value is None:
                summary.write(row, index, "Unknown")
            else:
                summary.write_formula(
                    row,
                    index,
                    f"=Decision!{chr(65 + index)}{row - 2}",
                    money if index == 1 else None,
                    value,
                )
        summary.write(row, 4, option["state"])
        summary.write(
            row, 5, ", ".join(k for k in AXES if option["tests"][k] != "pass")
        )
    last = len(report["options"]) + 3
    for index, color in ((1, "#87CFC0"), (2, "#82B4DE")):
        summary.conditional_format(
            4,
            index,
            last,
            index,
            {"type": "data_bar", "bar_color": color, "min_type": "num", "min_value": 0},
        )
    summary.merge_range(
        last + 2,
        0,
        last + 2,
        5,
        "See Criteria for limits and weights, Sensitivity for changes and Risk for open review items.",
    )
    summary.merge_range(
        last + 3,
        0,
        last + 3,
        5,
        "Eligibility and recommendations reflect this input snapshot. Rerun after editing.",
    )
    facts = sheet("Facts", ["Reference", "Value", "Unit", "Description", "Source"])
    facts.set_column(3, 4, 42, wrapped)
    cells = {}
    for i, (key, item) in enumerate(sorted(data["facts"].items()), 1):
        facts.write_row(
            i,
            0,
            [
                f"{key}@{item['revision']}",
                None,
                item["unit"],
                item["label"],
                item["source"],
            ],
        )
        if item["value"] is not None:
            facts.write_number(i, 1, int(Fraction(item["value"])), editable)
        cells[key] = f"Facts!B{i + 1}"
    plan = report["migration"]
    steps = plan["steps"]
    ws = sheet(
        "Plan",
        [
            "ID",
            "Activity",
            "After",
            "First month",
            "Last month",
            "Fixed JPY",
            "People",
            "Owner",
            "Purpose",
            "Effect",
            "Done if",
            "Stop if",
            *(f"Y{y} JPY" for y in range(1, 6)),
            *(f"Y{y} people" for y in range(1, 6)),
        ],
    )
    ws.set_column(7, 11, 35, wrapped)
    rows = {step["id"]: i for i, step in enumerate(steps, 2)}
    stages = {s["stage"]: rows[s["id"]] for s in steps if s["stage"] in CHAIN}
    for i, step in enumerate(steps, 2):
        ws.write_row(i - 1, 0, [step["id"], step["name"], ", ".join(step["after"])])
        ends = ",".join(f"E{rows[p]}" for p in step["after"])
        ws.write_formula(
            f"D{i}", f"=MAX({ends})+1" if ends else "=1", None, step["start"]
        )
        ws.write_formula(
            f"E{i}",
            f"=D{i}+{cells[step['duration']]}+{cells[step['delay']]}-1",
            None,
            step["end"],
        )
        ws.write_formula(f"F{i}", "=" + cells[step["cost"]], money, step["amount"])
        ws.write_formula(f"G{i}", "=" + cells[step["people"]], None, step["staff"])
        ws.write_row(
            i - 1, 7, [step[k] for k in ("owner", "purpose", "effect", "done", "stop")]
        )
        for j, value in enumerate(step["annual_cost"]):
            span = f"MAX(0,MIN(E{i},{12 * j + 12})-MAX(D{i},{12 * j + 1})+1)"
            ws.write_formula(
                i - 1,
                12 + j,
                f"=F{i}*{span}/(E{i}-D{i}+1)",
                money,
                float(Fraction(value)),
            )
            ws.write_formula(
                i - 1, 17 + j, f"=IF({span}>0,G{i},0)", None, step["annual_staff"][j]
            )
    start, end = f"Plan!D{stages['migration']}", f"Plan!E{stages['retirement']}"
    rate = cells[data["migration"]["dual_run_rate"]]
    staffing = sheet("Staffing", ["Month", "Concurrent people"])
    for month in range(1, 61):
        staffing.write(month, 0, month)
        staff = sum(s["staff"] for s in steps if s["start"] <= month <= s["end"])
        staffing.write_formula(
            month,
            1,
            f'=SUMIFS(Plan!G2:G{len(steps) + 1},Plan!D2:D{len(steps) + 1},"<="&A{month + 1},'
            f'Plan!E2:E{len(steps) + 1},">="&A{month + 1})',
            None,
            staff,
        )
    ws = sheet(
        "Budget",
        ["Year", "Investment JPY", "Budget JPY", "Peak staff", "Staff cap", "Control"],
    )
    for i, year in enumerate(plan["years"], 1):
        col = chr(76 + i)
        span = f"MAX(0,MIN({end},{12 * i})-MAX({start},{12 * i - 11})+1)"
        ws.write(i, 0, i)
        ws.write_formula(
            i,
            1,
            f"=SUM(Plan!{col}2:{col}{len(steps) + 1})+{rate}*{span}",
            money,
            float(Fraction(year["cost"])),
        )
        for k, field, amount in ((2, "budget", "budget"), (4, "staff", "cap")):
            ws.write_formula(
                i,
                k,
                "=" + cells[data["migration"]["years"][i - 1][field]],
                None,
                year[amount],
            )
        ws.write_formula(
            i, 3, f"=MAX(Staffing!B{12 * i - 10}:B{12 * i + 1})", None, year["peak"]
        )
        ws.write_formula(
            i,
            5,
            f'=IF(OR(B{i + 1}>C{i + 1},D{i + 1}>E{i + 1}),"Review","Within limits")',
            None,
            "Review"
            if Fraction(year["cost"]) > year["budget"] or year["peak"] > year["cap"]
            else "Within limits",
        )
    ws.write_row(7, 0, ["Dual operation JPY"])
    ws.write_formula("B8", f"=({end}-{start}+1)*{rate}", money, plan["double_cost"])
    ws.write_row(8, 0, ["Total incl. spillover"])
    ws.write_formula(
        "B9", f"=SUM(Plan!F2:F{len(steps) + 1})+B8", money, plan["investment"]
    )
    ws = sheet(
        "Criteria",
        [
            "Axis",
            "Direction",
            "Mandatory limit",
            "Weight",
            "Scale",
            "Decided by",
            "Rationale",
        ],
    )
    ws.set_column(6, 6, 50, wrapped)
    for i, axis in enumerate(AXES, 1):
        spec, rule = data["criteria"][axis], report["rules"][axis]
        ws.write_row(i, 0, [axis, rule["direction"]])
        for j, field in enumerate(("limit", "weight", "scale"), 2):
            if rule[field] is not None:
                ws.write_formula(i, j, "=" + cells[spec[field]], None, rule[field])
        ws.write_row(i, 5, [spec["owner"], spec["reason"]])
    ws = sheet(
        "Decision",
        [
            "Option",
            "Cost JPY",
            "Months",
            "Availability bp",
            "Cost rule",
            "Time rule",
            "Service rule",
            "Review state",
            "Points",
            "Period",
            "Cost basis",
        ],
    )
    for i, (option, row) in enumerate(zip(data["options"], report["options"]), 2):
        ws.write(i - 1, 0, row["id"])
        terms = []
        for j, axis in enumerate(AXES):
            amount = row["values"][axis]
            col = chr(66 + j)
            if amount is not None:
                expr = (
                    end
                    if axis not in option["values"]
                    else cells[option["values"][axis]]
                )
                if axis == "cost" and row["id"] == data["migration"]["option"]:
                    expr += "+Budget!B9"
                ws.write_formula(i - 1, j + 1, "=" + expr, None, amount)
            op = ">=" if AXES[axis][1] == "max" else "<="
            limit = f"Criteria!C{j + 2}"
            ws.write_formula(
                i - 1,
                j + 4,
                f'=IF(COUNT({col}{i},{limit})<2,"unknown",IF({col}{i}{op}{limit},"pass","fail"))',
                None,
                row["tests"][axis],
            )
            terms.append(
                f"{'+' if op == '>=' else '-'}{col}{i}*Criteria!D{j + 2}/Criteria!E{j + 2}"
            )
        ws.write(i - 1, 7, row["state"])
        if row["points"] is not None:
            ws.write_formula(
                i - 1,
                8,
                f'=IF(COUNTIF(E{i}:G{i},"pass")=3,{"".join(terms)},"review")',
                money,
                float(Fraction(row["points"])),
            )
        ws.write_row(i - 1, 9, [option["period"], option["basis"]])
    ws = sheet(
        "Sensitivity",
        ["Scenario", "Input", "Override", "State", "Choice", "Order", "Changed"],
    )
    for i, row in enumerate(report["sensitivity"], 1):
        ws.write_row(
            i,
            0,
            [
                row["name"],
                row["ref"],
                row["value"],
                row["status"],
                row["selected"],
                str(row["tiers"]),
                row["changed"],
            ],
        )
    ws = sheet(
        "Risk",
        ["Event", "Status", "Step", "Hypothesis", "Proposed change", "Owner", "Report"],
    )
    ws.set_column(3, 6, 42, wrapped)
    a = report["architecture"]
    for i, (name, item) in enumerate(a["findings"].items(), 1):
        ws.write_row(
            i,
            0,
            [
                name,
                item["status"],
                item["step"],
                item["risk"],
                item["target"],
                item["owner"],
                f"{a['source']}@{a['revision']} {(item['dependency'] or {}).get('locator', '')}",
            ],
        )
    book.close()
    return buf.getvalue()


def files(data, report):
    result = report["result"]
    selected = result["selected"]
    lead = f"Prefer {selected}" if selected else f"Hold decision ({result['status']})"
    rationale = [
        f"# {lead}",
        "",
        "Internal planning draft. Human approval pending.",
        f"{data['period']} / {data['basis']}.",
        "",
        "## Mandatory limits and preferences",
    ]
    for key, rule in report["rules"].items():
        c = data["criteria"][key]
        rationale.append(
            f"- {key} ({rule['direction']}), limit {shown(rule['limit'])} [{c['limit']}], "
            f"weight {shown(rule['weight'])} [{c['weight']}], "
            f"scale {shown(rule['scale'])} [{c['scale']}]. "
            f"{c['owner']} / {c['reason']}"
        )
    rationale.extend(
        ["", "## Options", "Higher points win among eligible options only."]
    )
    for row in report["options"]:
        values = ", ".join(
            f"{k} {shown(row['values'][k])} ({row['tests'][k]})" for k in AXES
        )
        score = "" if row["points"] is None else f" / {row['points']} points"
        rationale.append(f"- {row['id']} / {row['state']}{score}. {values}.")
    sensitivity = ["", "## When does the decision change?"]
    for case in report["sensitivity"]:
        sensitivity.append(
            f"- {case['name']} [{case['ref']} = {case['value']}] → "
            f"{case['selected'] or case['status']}. Rank changed: {case['changed']}."
        )
    rationale.extend(sensitivity)
    plan, a = report["migration"], report["architecture"]
    risks = [
        "## Dependencies and business hypotheses",
        f"{a['method']} / {a['source']}@{a['revision']} / {a['disclosure']}.",
        "Unassessed scope: " + (", ".join(a["unassessed"]) or "none declared"),
    ]
    for name, item in a["findings"].items():
        dep = item["dependency"] or {}
        risks.append(
            f"- {name} {dep.get('locator', '')} [{item['status']}] → {item['step']} / "
            f"{item['owner']}. Hypothesis: {item['risk']} Proposed response: {item['target']}"
        )
    for warning in a["warnings"] + plan["warnings"]:
        risks.append(notice(warning))
    rationale.extend(
        [
            "",
            f"## Migration option / {data['migration']['option']}",
            (
                f"Retire in month {plan['retirement']}. Dual operation {plan['overlap']} months, "
                f"JPY {plan['double_cost']}. Total migration investment JPY {plan['investment']}."
            ),
            "",
            *risks,
        ]
    )
    sales = [
        "# Internal opportunity plan",
        f"Decision owner: {data['owner']}.",
        "Verify exclusions and service levels against the signed terms before proposing any change.",
        "Keep retention in the comparison. Ask each owner to resolve the following risks.",
        *risks,
    ]
    faq = [
        "# Questions before the investment decision",
        "",
        "## Which option should we take forward?",
        f"{lead}. Compare every mandatory limit before applying weights.",
        *[
            f"- {term_cost(row)} "
            f"Review state is {row['state']}. Check "
            + (
                ", ".join(k for k in AXES if row["tests"][k] != "pass")
                or "the preference weights"
            )
            + "."
            for row in report["options"]
        ],
        "",
        "## How does delay affect the cost?",
        (
            f"The plan includes {plan['overlap']} months of dual operation at JPY {plan['rate']} per month. "
            f"Retirement in month {plan['retirement']} means JPY {plan['double_cost']} in overlap costs."
        ),
        *sensitivity,
        "",
        "## What technical evidence needs confirmation?",
        *risks[1:],
        "",
        "## What triggers a new review?",
        "Correct the evidence and rerun comparison after delays, changed terms or new findings.",
    ]
    outputs = {**diagrams(report), "strategy.xlsx": workbook(data, report)}
    for name, text in (
        ("decision", rationale),
        ("faq", faq),
        ("risk", risks),
        ("sales", sales),
    ):
        outputs[name + ".md"] = (
            "\n".join(html.escape(line, quote=False) for line in text) + "\n"
        ).encode()
    if selected:
        outputs["brief.json"] = encoded(native(data, report))
    return outputs
