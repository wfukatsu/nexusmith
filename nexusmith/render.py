"""Editable native Office and diagrams.net outputs, built entirely from one snapshot."""

import json
from fractions import Fraction
from io import BytesIO
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt as WordPt
from docx.shared import RGBColor as WordColor
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt
from xlsxwriter import Workbook

from .brief import RATIO_UNITS, SYMBOLS, formula, require_current_selection
from .calculation_inputs import (
    HEADINGS,
    SECTION,
    TAX,
    input_fields,
    markdown_cell,
    required_inputs,
)
from .ledger import BINARY
from .visuals import illustrate, selected_strategy, width

INK, TEAL, PALE, WHITE = "102B40", "007A70", "EDF5F4", "FFFFFF"
FONT = "Yu Gothic"
LATIN = "Arial"
FILES = {
    "slides": "proposal.pptx",
    "document": "proposal.docx",
    "workbook": "estimate.xlsx",
    "diagram": "flow.drawio",
    "questions": "qa.md",
    "analysis": "analysis.md",
    "ledger": "ledger.json",
}
VIDEO = ("model.obj", "scene.json", "comparison.mp4")


def _displayed_number(text: str) -> Fraction:
    """Read the rounded numeric part of brief.display, including percentages."""
    number = text.partition(" ")[0].replace(",", "")
    return Fraction(number[:-1]) / 100 if number.endswith("%") else Fraction(number)


def _criterion_comparison(node: dict, a: dict, b: dict) -> str:
    value, target = a["display"], b["display"]
    op = node["op"]
    rule = SYMBOLS[op]
    if b["exact"] is None:
        return f"{value} (required {rule} an unverified target)"
    if a["exact"] is None:
        return f"{value} (required {rule} {target})"

    if not node["exact"]:
        left, right = Fraction(a["exact"]), Fraction(b["exact"])
        op = "lt" if left < right else "gt" if left > right else "eq"
    # Rounding can hide a strict difference. Only assert what the reader can see.
    if not BINARY["CR"][op](_displayed_number(value), _displayed_number(target)):
        return f"{value} (required {rule} {target}, assessed before rounding)"
    observation = f"{value} {SYMBOLS[op]} {target}"
    return observation if node["exact"] else f"{observation} (required {rule} {target})"


def criteria(report):
    rows = report["rows"]
    for k in report["criteria"]:
        node = rows[k]
        a, b = [rows[i] for i in node["inputs"]]
        yield (
            k,
            f"{node['label']} ({node['display']})",
            f"{_criterion_comparison(node, a, b)}  [{a['ref']} / {b['ref']}]",
        )


def input_rows(spec, report):
    for key in required_inputs(spec, report):
        yield input_fields(report["rows"][key])


def option_rows(report):
    for item in report.get("comparison", []):
        row = report["rows"][item["ref"]]
        tags = [item["verdict"]]
        if item["baseline"]:
            tags.append("status quo")
        if item["selected"]:
            tags.append("assessed")
        title = f"{row['label']} • {row['display']} ({', '.join(tags)})"
        yield "option." + item["ref"], title, item["benefit"] + " / Risk — " + item["risk"]


def comparison_caption(spec):
    group = spec["comparison"]
    if group.get("selection_rule") and group.get("sources"):
        return group["period"] + " · " + group["sources"]["selection"]
    return group["period"]


STRATEGY_TITLE = "Highest score among eligible options wins"


def strategy_basis(report, option):
    group = report["strategy_comparison"]
    refs = list(group["options"][option]["refs"].values())
    refs.extend(rule[field] for rule in group["rules"].values() for field in ("limit", "weight", "scale"))
    return list(dict.fromkeys(refs))


def strategy_rows(spec, report):
    group = report["strategy_comparison"]
    rows = {row["ref"]: row for row in report["rows"].values()}
    for name, option in group["options"].items():
        refs = option["refs"]
        values = {k: int(rows[ref]["exact"]) for k, ref in refs.items()}
        failures = []
        for axis, rule in group["rules"].items():
            limit = int(rows[rule["limit"]]["exact"])
            passed = values[axis] <= limit if rule["direction"] == "min" else values[axis] >= limit
            if not passed:
                failures.append(axis)
        if failures:
            result = "failed on " + ", ".join(failures)
        else:
            score = Fraction(option["points"])
            points = f"{float(score):,.2f}" if 100 % score.denominator == 0 and abs(score) < 10**12 else str(score)
            result = f"eligible   ·   {points} points"
            if selected_strategy(spec, report, "strategy." + name):
                result += "   ·   selected"
        body = (
            f"{values['cost']:,} JPY   ·   {values['months']} months   ·   "
            f"{values['availability'] / 100:.2f}% availability"
        )
        yield "strategy." + name, f"{name}   ·   {result}", body


def has_formula_links(bundle):
    """Pinned drafts predating en-v3 do not contain per-formula anchors."""
    return bundle.get("template") not in (None, "en-v1", "en-v2")


def derivations(spec, report):
    if spec.get("profile") == "technical":
        for key, node in report["rows"].items():
            if "op" in node and key not in report["criteria"]:
                left = " " + SYMBOLS.get(node["op"], node["op"]) + " "
                expression = (
                    left.join(node["basis_refs"])
                    if len(node["basis_refs"]) == 2
                    else f"{node['op']}({node['basis_refs'][0]})"
                )
                yield (
                    "formula." + key,
                    node["label"] + " [" + node["ref"] + "]",
                    expression + " = " + node["display"],
                )


def milestones(spec, report):
    for step in spec.get("roadmap", []):
        row = report["rows"][step["basis"]]
        dependency = ", ".join(step["after"]) or "Start"
        yield (
            "milestone." + step["id"],
            step["id"] + "   " + step["name"],
            f"{step['period']}  |  After: {dependency}  |  Basis: {row['ref']}",
        )


def pages(spec, report):
    require_current_selection(report)
    if spec.get("profile") == "technical":
        yield (
            "Technical review",
            spec["title"],
            [
                ("scope", "Decision question", spec["question"]),
                ("process", "Process", " → ".join(spec["flow"])),
            ],
        )
        details = list(derivations(spec, report))
        for i in range(0, len(details), 3):
            yield "Calculation details", "Calculation trace", details[i : i + 3]
    yield (
        "Decision summary",
        spec["question"],
        [
            ("REC-001", "Recommendation", report["recommendation"]),
            ("alternative", "Alternative", spec["alternative"]),
        ],
    )
    yield (
        "Key estimates",
        spec["title"],
        [(k, report["rows"][k]["label"], report["rows"][k]["display"]) for k in spec["metrics"]],
    )
    if report.get("comparison"):
        yield "Option comparison", comparison_caption(spec), list(option_rows(report))
    if "strategy_comparison" in report:
        options = list(strategy_rows(spec, report))
        for i in range(0, len(options), 3):
            yield "Strategy comparison", STRATEGY_TITLE, options[i : i + 3]
    tests = list(criteria(report))
    for i in range(0, len(tests), 3):
        yield "Decision criteria", "Does the proposal meet the requirements?", tests[i : i + 3]
    inputs = [
        ("input." + ref.split("@")[0], f"{title}  [{ref}]", value)
        for ref, title, value, _ in input_rows(spec, report)
    ]
    for i in range(0, len(inputs), 3):
        yield SECTION, "What the estimates depend on", inputs[i : i + 3]
    steps = list(milestones(spec, report))
    for i in range(0, len(steps), 3):
        yield "Migration roadmap", "Milestones and dependencies", steps[i : i + 3]
    yield (
        "Next steps",
        "When to reconsider the recommendation",
        [
            ("challenge", "Risks and counterarguments", spec["challenge"]),
            ("next", "What to check next", spec["next"]),
            ("flow", "Process", " → ".join(spec["flow"])),
        ],
    )


def deck(path, spec, report, *, visual=True, prior_design=False, overview=True):
    accent = report.get("template", {}).get("accent", TEAL)
    book = Presentation()
    book.slide_width, book.slide_height = Inches(13.333), Inches(7.5)

    def box(name, x, y, w, h, bg, kind=MSO_SHAPE.RECTANGLE):
        shape = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
        shape.name = name
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(bg)
        shape.line.fill.background()
        shape.shadow.inherit = False
        for effect in shape._element.xpath("./p:style/a:effectRef"):
            effect.set("idx", "0")
        return shape

    def label(key, text, x, y, w, h, size, color=INK, bold=False):
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        shape.name = key
        frame = shape.text_frame
        frame.word_wrap = True
        frame.auto_size = None
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = frame.paragraphs[0]
        para.line_spacing = 1.1
        para.text = text
        para.font.name = FONT if any(ord(c) >= 0x2E80 for c in text) else LATIN
        para.font.size, para.font.bold = Pt(size), bold
        para.font.color.rgb = RGBColor.from_string(color)
        return shape

    for number, (section, title, content) in enumerate(pages(spec, report), 1):
        slide = book.slides.add_slide(book.slide_layouts[6])
        prefix = f"page-{number}."
        show_summary = (section == "Decision summary" and visual and overview and not prior_design
                        and spec.get("profile") != "technical")
        box(prefix + "accent", .75, .37, .08, .45, accent)
        box(prefix + "rule", .75, 6.85, 11.82, .012, "C3D8D8")
        label(
            prefix + "section", f"{number:02d}     /     {section}", 1, 0.4,
            5.96 if show_summary else 9.6, 0.36, 14, accent, True
        )
        title_size = 29 if width(title) <= 48 else 21 if width(title) <= 90 else 14
        label(prefix + "title", title, 0.74, 0.91, 11.95, 0.95, title_size, INK, True)
        if visual and illustrate(spec, report, section, content, prefix, box, label, accent,
                                 prior_design=prior_design, overview=overview):
            content = []
        for i, (key, title, body) in enumerate(content):
            y = 2.12 + i * 1.51
            highlight = i == 0 and section != SECTION
            if section == "Strategy comparison":
                highlight = selected_strategy(spec, report, key)
            if report.get("comparison") and section in ("Key estimates", "Option comparison"):
                selected = spec["comparison"]["selected"]
                highlight = report["verdict"] == "pass" and key.removeprefix("option.") == selected
            box(prefix + key + ".panel", 0.75, y, 11.82, 1.34, INK if highlight else PALE)
            fg, emphasis = (WHITE, "6DE0C8") if highlight else (INK, accent)
            if section == SECTION:
                basis = report["rows"][key.removeprefix("input.")]["source"]
                label(key + ".title", title, 1.02, y + 0.04, 7.25, 0.57, 14, fg, True)
                label(
                    key,
                    body,
                    8.35,
                    y + 0.04,
                    3.97,
                    0.57,
                    17 if len(body) <= 21 else 12,
                    emphasis,
                    True,
                )
                label(
                    key + ".basis", basis, 1.02, y + 0.62, 11.25, 0.62, 14 if len(basis) <= 95 else 11, fg
                )
                continue
            label(key + ".title", title, 1.02, y + 0.10, 11.25, 0.37, 14, emphasis, True)
            size = 24 if len(body) <= 30 else 16 if len(body) <= 80 else 13
            label(key, body, 1.02, y + 0.47, 11.25, 0.76, size, fg, len(body) <= 30)
        label(
            prefix + "footer",
            "nexusmith     /     " + spec["title"] + "     /     For discussion",
            0.78,
            6.95,
            11.8,
            0.28,
            10,
            INK,
        )
    if path is not None:
        book.save(path)
    return book


def style_table(table):
    for index, row in enumerate(table.rows):
        for cell in row.cells:
            fill = OxmlElement("w:shd")
            fill.set(qn("w:fill"), INK if not index else PALE if index % 2 else WHITE)
            cell._tc.get_or_add_tcPr().append(fill)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = WordPt(3)
            paragraph.paragraph_format.space_after = WordPt(3)
            for run in paragraph.runs:
                run.font.color.rgb = WordColor.from_string(INK if index else WHITE)
                run.bold = not index


def document(path, spec, report):
    accent = report.get("template", {}).get("accent", TEAL)
    doc = Document()
    for name in ("Normal", "Title", "Heading 1"):
        style = doc.styles[name]
        style.font.name = LATIN
        style.font.color.rgb = WordColor.from_string(accent if name == "Heading 1" else INK)
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), FONT)
    doc.styles["Normal"].font.size = WordPt(10.5)
    doc.styles["Normal"].paragraph_format.space_after = WordPt(5)
    section = doc.sections[0]
    section.top_margin = section.bottom_margin = WordPt(52)
    section.left_margin = section.right_margin = WordPt(62)
    doc.add_heading(spec["title"], 0)
    doc.add_paragraph(spec["question"])
    for _, title, body in derivations(spec, report):
        doc.add_paragraph(title + "\n" + body)
    doc.add_heading("Recommendation", 1)
    recommendation = doc.add_paragraph(report["recommendation"])
    recommendation.runs[0].bold = True
    recommendation.runs[0].font.size = WordPt(13)
    doc.add_paragraph("Alternative — " + spec["alternative"])
    doc.add_heading("Estimates and decision criteria", 1)
    table = doc.add_table(rows=0, cols=3)
    table.style = "Light Shading Accent 1"
    for fields in [("Metric", "Result", "Evidence ID")] + [
        (n["label"], n["display"], n["ref"])
        for k in [*spec["metrics"], *report["criteria"]]
        for n in [report["rows"][k]]
    ]:
        row = table.add_row()
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if len(table.rows) == 1:
            props.append(OxmlElement("w:tblHeader"))
        for cell, value in zip(row.cells, fields):
            cell.text = value
    for index, (_, title, body) in enumerate(criteria(report)):
        paragraph = doc.add_paragraph(title + "\n" + body)
        paragraph.paragraph_format.keep_together = True
        paragraph.paragraph_format.space_before = WordPt(6 if index else 12)
    if report.get("comparison"):
        doc.add_heading("Option comparison — " + comparison_caption(spec), 1)
        for _, title, body in option_rows(report):
            doc.add_paragraph(title + "\n" + body)
    if "strategy_comparison" in report:
        doc.add_heading(STRATEGY_TITLE, 1)
        for _, title, body in strategy_rows(spec, report):
            doc.add_paragraph(title + "\n" + body).paragraph_format.keep_together = True
    doc.add_heading(SECTION, 1).paragraph_format.page_break_before = True
    inputs = doc.add_table(rows=0, cols=4)
    inputs.style = "Light Shading Accent 1"
    for i, fields in enumerate([HEADINGS, *input_rows(spec, report)]):
        row = inputs.add_row()
        props = row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if not i:
            props.append(OxmlElement("w:tblHeader"))
        for cell, value in zip(row.cells, fields):
            cell.text = value
    if spec.get("roadmap"):
        doc.add_heading("Migration roadmap", 1)
        for _, title, body in milestones(spec, report):
            doc.add_paragraph(title + "\n" + body).paragraph_format.keep_together = True
    doc.add_heading("Risks and follow-up", 1)
    for index, text in enumerate((spec["challenge"], spec["next"], "Process — " + " → ".join(spec["flow"]))):
        paragraph = doc.add_paragraph(text)
        paragraph.paragraph_format.keep_together = True
        paragraph.paragraph_format.keep_with_next = index < 2
    for table in doc.tables:
        style_table(table)
    doc.sections[0].footer.paragraphs[0].text = "nexusmith    /    For discussion"
    doc.save(path)


def workbook(path, report):
    accent = report.get("template", {}).get("accent", TEAL)
    with Workbook(path, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        sheet = book.add_worksheet("Cost")
        sheet.freeze_panes(1, 2)
        sheet.hide_gridlines(2)
        # Keep the amount, unit, tax basis and source together on every printed row.
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(0)
        unit_width = max(25, max(width(node["unit"]) for node in report["rows"].values()) + 7)
        for col, column_width in enumerate((20, 38, 25, unit_width, 19, 65)):
            sheet.set_column(col, col, column_width)
        header = book.add_format({"bg_color": "#" + INK, "bold": True, "font_color": "white", "valign": "vcenter"})
        sheet.set_row(0, 28)
        sheet.write_row(
            0,
            0,
            ["Evidence ID", "Metric", "Estimate", "Unit", "Tax treatment", "Source or references"],
            header,
        )
        cells = {}
        flags = [
            (condition, book.add_format({"bg_color": bg, "font_color": fg, "bold": True}))
            for condition, bg, fg in (
                ("N({0})=1", "#DFF3EA", "#006050"),
                ("AND(NOT(ISTEXT({0})),NOT(ISBLANK({0})),N({0})=0)", "#FCEAE3", "#96391F"),
                ('{0}="Unverified"', "#FFF3D8", "#754900"),
            )
        ]
        for i, (key, node) in enumerate(report["rows"].items(), 1):
            cells[key] = f"C{i + 1}"
            source = node.get("source", ", ".join(node["basis_refs"]))
            # Leave room for wrapped references, including full-width Japanese text.
            lines = max((width(source) + 49) // 50, (width(node["label"]) + 28) // 29)
            sheet.set_row(i, max(25, 17 * lines))
            style = {"font_name": FONT, "valign": "vcenter", "bg_color": "#" + (PALE if i % 2 else WHITE)}
            base = book.add_format(style)
            unit = node["unit"]
            fmt = "0.00%" if unit in RATIO_UNITS else "#,##0.00;[Red](#,##0.00);0"
            if unit == "verdict":
                fmt = '"Pass";"Fail";"Fail"'
            money = book.add_format(
                {
                    **style,
                    "num_format": fmt,
                    "bold": True,
                    "font_color": "#" + (INK if "op" in node else accent),
                }
            )
            sheet.write_string(i, 0, node["ref"], base)
            if key.startswith("CR-"):
                for condition, highlight in flags:
                    sheet.conditional_format(i, 2, i, 2, {
                        "type": "formula", "criteria": "=" + condition.format(cells[key]),
                        "format": highlight,
                    })
            sheet.write_string(i, 1, node["label"], book.add_format({**style, "text_wrap": True}))
            if node["exact"] is None:
                sheet.write_string(i, 2, "Unverified", base)
            elif "op" in node:
                v = node["exact"]
                sheet.write_formula(
                    i, 2, formula(node, cells), money, v if type(v) is bool else float(Fraction(v))
                )
            else:
                sheet.write_number(i, 2, float(Fraction(node["exact"])), money)
            sheet.write_string(i, 3, unit, book.add_format({**style, "indent": 1}))
            sheet.write_string(
                i,
                4,
                TAX[node["tax"]] or "—",
                base,
            )
            sheet.write_string(i, 5, source, book.add_format({**style, "text_wrap": True}))
        sheet.autofilter(0, 0, len(cells), 5)


def diagram(spec):
    file = ET.Element("mxfile", host="app.diagrams.net")
    page = ET.SubElement(file, "diagram", name="Process flow", id="flow")
    root = ET.SubElement(ET.SubElement(page, "mxGraphModel", pageWidth="1200"), "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    for i, label in enumerate(spec["flow"]):
        node = ET.SubElement(
            root,
            "mxCell",
            id=f"n{i}",
            parent="1",
            value=label,
            vertex="1",
            style="rounded=1;whiteSpace=wrap;html=0;fillColor=#EDF5F4;strokeColor=#007A70;fontSize=15;",
        )
        ET.SubElement(
            node, "mxGeometry", x=str(40 + 235 * i), y="100", width="180", height="85", **{"as": "geometry"}
        )
        if i:
            edge = ET.SubElement(
                root,
                "mxCell",
                id=f"e{i}",
                parent="1",
                edge="1",
                source=f"n{i - 1}",
                target=f"n{i}",
                style="endArrow=block;strokeWidth=2;",
            )
            ET.SubElement(edge, "mxGeometry", relative="1", **{"as": "geometry"})
    return ET.tostring(file, encoding="utf-8", xml_declaration=True)


def narrative(spec, report, *, formula_links=True):
    tests = "\n".join(f"- {t}  \n  {b}" for _, t, b in criteria(report))
    if spec.get("profile") == "technical":
        details = []
        for name, title, body in derivations(spec, report):
            anchor = f'<a id="{name}"></a>' if formula_links else ""
            details.append(f"- {anchor}{markdown_cell(title)} — {markdown_cell(body)}")
        tests += "\n\n### Calculation trace\n\n" + "\n".join(details)
    if report.get("comparison"):
        if report.get("comparison_sources"):
            tests += '\n\n<a id="comparison"></a>'
        tests += "\n\n### Option comparison — " + markdown_cell(comparison_caption(spec)) + "\n\n"
        tests += "\n".join(
            f"- {markdown_cell(t)}  \n  {markdown_cell(b)}" for _, t, b in option_rows(report)
        )
    if "strategy_comparison" in report:
        tests += f'\n\n<a id="strategy"></a>\n\n### {STRATEGY_TITLE}\n\n'
        tests += "\n".join(
            f"- {markdown_cell(t)}  \n  {markdown_cell(b)}" for _, t, b in strategy_rows(spec, report)
        )
    table = ["| " + " | ".join(HEADINGS) + " |", "|---|---|---|---|"]
    for fields in input_rows(spec, report):
        table.append("| " + " | ".join(map(markdown_cell, fields)) + " |")
    inputs = f"## {SECTION}\n\n" + "\n".join(table) + "\n\n"
    analysis = (
        f"# {spec['title']}\n\n## Decision question\n\n{spec['question']}\n\n"
        f"## Hypothesis and alternative\n\n{spec['pass']}\n\n{spec['alternative']}\n\n"
        f"## Assessment and recommendation\n\n{tests}\n\n{report['recommendation']}\n\n"
        f"{inputs}"
        f"## Counterargument\n\n{spec['challenge']}\n\n## Owner and next steps\n\n{spec['owner']}  {spec['next']}\n"
    )
    qa = (
        f"# Questions and answers for {spec['title']}\n\n## {spec['question']}\n\n{report['recommendation']}\n\n"
        f"## What supports this decision?\n\n{tests}\n\n{inputs}## Which alternative did we consider?\n\n{spec['alternative']}\n\n"
        f"## What would change the decision?\n\n{spec['challenge']}\n\n{spec['next']}\n"
    )
    return {"analysis.md": analysis.encode(), "qa.md": qa.encode()}


def recommendation_basis(spec, report):
    keys = list(report["criteria"])
    if report.get("comparison_sources") or spec.get("comparison", {}).get("selection_rule"):
        keys.extend(item["ref"] for item in report["comparison"])
    refs = [report["rows"][key]["ref"] for key in keys]
    for option in report.get("strategy_comparison", {}).get("options", {}):
        refs.extend(strategy_basis(report, option))
    return list(dict.fromkeys(refs))


def ledger(spec, report, revision, media=False, *, include_inputs=True, formula_links=True):
    entries = {}
    required = required_inputs(spec, report) if include_inputs else {}
    strategy_uses = {}
    for name in report.get("strategy_comparison", {}).get("options", {}):
        for ref in strategy_basis(report, name):
            strategy_uses.setdefault(ref, []).append("proposal.pptx#strategy." + name)
    for i, (key, row) in enumerate(report["rows"].items(), 2):
        uses = [f"estimate.xlsx#Cost!C{i}"]
        if key in spec["metrics"] or key in report["criteria"]:
            uses += [f"proposal.pptx#{key}", f"proposal.docx#table/{row['ref']}"]
        if report.get("comparison") and key in spec["metrics"]:
            uses += [
                f"proposal.pptx#option.{key}",
                "proposal.docx#comparison",
                "analysis.md#comparison",
                "qa.md#comparison",
            ]
        if key in report["criteria"]:
            uses += ["qa.md#what-supports-this-decision", "analysis.md#assessment-and-recommendation"]
        if row["ref"] in strategy_uses:
            uses.extend(strategy_uses[row["ref"]])
            uses.extend(["proposal.docx#strategy", "analysis.md#strategy", "qa.md#strategy"])
        if key in required:
            uses += [
                f"proposal.pptx#input.{key}",
                f"proposal.docx#inputs/{row['ref']}",
                "analysis.md#calculation-inputs",
                "qa.md#calculation-inputs",
            ]
        if media and key in spec["metrics"]:
            uses += [f"scene.json#{key}", f"model.obj#{key}", "comparison.mp4"]
        for step in spec.get("roadmap", []):
            if step["basis"] == key:
                uses.extend(
                    ["proposal.pptx#milestone." + step["id"], "proposal.docx#roadmap/" + step["id"]]
                )
        entries[key] = dict(row, used_in=uses)
    if formula_links:
        for name, _, _ in derivations(spec, report):
            entry = entries[name.removeprefix("formula.")]
            entry["used_in"].extend([
                f"proposal.pptx#{name}",
                f"proposal.docx#formula/{entry['ref']}",
                f"analysis.md#{name}",
                f"qa.md#{name}",
            ])
    sources = report.get("comparison_sources", {})
    entries["OPN-001"] = {
        "type": "opinion",
        "statement": spec["challenge"],
        "source": sources.get("challenge", spec["owner"]),
        "used_in": ["proposal.pptx#challenge", "proposal.docx", "analysis.md", "qa.md"],
    }
    entries["REC-001"] = dict(
        type="recommendation",
        statement=report["recommendation"],
        basis_refs=recommendation_basis(spec, report),
        **({"source": sources["selection"]} if sources else {}),
        used_in=["proposal.pptx#REC-001", "proposal.docx", "analysis.md", "qa.md"],
    )
    comparison = spec.get("comparison", {})
    decision = {}
    if comparison.get("selection_rule"):
        decision["selection"] = {
            "rule": comparison["selection_rule"], "options": spec["metrics"], "selected": comparison["selected"]
        }
    return {
        "content_rev": revision,
        "question": spec["question"],
        "verdict": report["verdict"],
        "entries": entries,
        **decision,
        **({"template": report["template"]} if report.get("template") else {}),
        **({"citations": report["citations"]} if report.get("citations") else {}),
        "flow": {"nodes": spec["flow"], "used_in": ["flow.drawio", "proposal.pptx#flow", "proposal.docx"]},
    }


def render(spec, report, revision, media=False):
    require_current_selection(report)
    files = narrative(spec, report)
    files["flow.drawio"] = diagram(spec)
    for filename, writer, args in (
        ("proposal.pptx", deck, (spec, report)),
        ("proposal.docx", document, (spec, report)),
        ("estimate.xlsx", workbook, (report,)),
    ):
        buffer = BytesIO()
        writer(buffer, *args)
        files[filename] = buffer.getvalue()
    if media:
        from .scene import visualize

        files.update(visualize(spec, report))
    files["ledger.json"] = json.dumps(
        ledger(spec, report, revision, media), indent=2, ensure_ascii=False
    ).encode()
    return files
