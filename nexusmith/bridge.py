"""Produce a slide-forge table spec and check an editable PowerPoint returned via the inbox."""

from io import BytesIO
from itertools import pairwise
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

from .brief import digest, encoded, require
from .changes import result
from .inspection import safe_office
from .protection import check_output, write_output
from .render import SECTION, pages, recommendation_basis, strategy_basis
from .service import verify
from .workspace import Workspace


def configure(commands):
    cmd = commands.add_parser("forge", help="Export an offline slide-forge spec or check its returned PPTX")
    cmd.add_argument("workspace", type=Path)
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", metavar="INBOX_PPTX")
    cmd.add_argument("--local", action="store_true", help="Render an offline editable fallback with --out")
    cmd.set_defaults(handler=forge)


def table_pages(spec, report):
    """Keep adjacent rows together and show both operands of a single decision."""
    sections = list(pages(spec, report))
    for previous, current in pairwise(sections):
        if previous[:2] == current[:2] and len(previous[2]) == 3 and len(current[2]) == 1:
            current[2].insert(0, previous[2].pop())
    for section, title, items in sections:
        if section == "Decision criteria" and len(items) == 1:
            operands = report["rows"][items[0][0]]["inputs"]
            items = [
                ("operand." + k, report["rows"][k]["label"], report["rows"][k]["display"]) for k in operands
            ] + items
        yield section, title, items


def transfer(state):
    spec = state["brief"]
    report = result(state)
    slides = []
    links = []
    for i, (section, title, items) in enumerate(table_pages(spec, report), 1):
        slide_id = f"s-{i:03}"
        headers = ["Item", "Value", "Evidence"]
        rows = []
        widths = [2.4, 5.25, 1.35]
        aligns = ["START", "START", "CENTER"]
        if section == "Key estimates":
            widths = [3.5, 3.3, 2.2]
            aligns[1] = "END"
        elif section == "Option comparison":
            headers = ["Option / result", "Benefit", "Risk", "Ref"]
            widths = [2.5, 2.35, 2.95, 1.2]
            aligns.insert(2, "START")
        elif section == SECTION:
            headers.append("Basis")
            widths = [2.4, 2.1, 1.25, 3.25]
            aligns = ["START", "END", "CENTER", "START"]
        options = {item["ref"]: item for item in report.get("comparison", [])}
        for row_no, (key, label, body) in enumerate(items, 1):
            entry = [label, body]
            k = key.partition(".")[2] or key
            if key.startswith("milestone."):
                k = next(s["basis"] for s in spec["roadmap"] if s["id"] == k)
            row = report["rows"].get(k, {})
            if section == "Option comparison":
                option = options[k]
                tags = [option["verdict"]]
                if option["baseline"]:
                    tags.append("current")
                if option["selected"]:
                    tags.append("assessed")
                entry = [
                    f"{row['label']} · {row['display']} ({', '.join(tags)})",
                    option["benefit"],
                    option["risk"],
                ]
            basis = row.get("basis_refs", [])
            source = row.get("source")
            if key == "REC-001":
                basis = recommendation_basis(spec, report)
                source = report.get("comparison_sources", {}).get("selection")
            elif key.startswith("strategy."):
                basis = strategy_basis(report, k)
            elif key == "challenge":
                source = report.get("comparison_sources", {}).get("challenge")
            entry.append(row.get("ref") or f"Revision {state['content_rev']}")
            if section == SECTION:
                entry.append(report["rows"][k]["source"])
            rows.append(entry)
            links.append(
                {
                    "slide": slide_id,
                    "table_row": row_no,
                    "key": key,
                    "ref": row.get("ref"),
                    "basis": basis,
                    "source": source,
                    "unit": row.get("unit"),
                }
            )
        slides.append(
            {
                "id": slide_id,
                "layout": "TITLE_ONLY",
                "title": title,
                "figures": [
                    {
                        "type": "table",
                        "x": 0.5,
                        "y": 1.2,
                        "w": 9.0,
                        "headers": headers,
                        "rows": rows,
                        "col_widths": widths,
                        "aligns": aligns,
                        "size": 11,
                        "header_size": 11,
                        "header_h": 0.45,
                        "row_h": min(1.4, 3.3 / len(rows)),
                    }
                ],
            }
        )
    deck = {"title": spec["title"], "slides": slides}
    return deck, {
        "format": "nexusmith/slide-forge@2",
        "project_uid": state["project_uid"],
        "audience": state["audience"],
        "rev": state["content_rev"],
        "bindings": links,
        "source": digest(deck),
        "profile": spec.get("profile", "executive"),
    }


def render_local(deck):
    book = Presentation()
    book.slide_width, book.slide_height = Inches(13.333), Inches(7.5)
    for expected in deck["slides"]:
        slide = book.slides.add_slide(book.slide_layouts[6])
        title = slide.shapes.add_textbox(Inches(0.55), Inches(0.22), Inches(12.2), Inches(1.06))
        title.text = expected["title"]
        title.text_frame.word_wrap = True
        title.text_frame.paragraphs[0].font.size = Pt(23 if len(expected["title"]) <= 90 else 14)
        title.text_frame.paragraphs[0].font.bold = True
        table = expected["figures"][0]
        contents = [table["headers"], *table["rows"]]
        widths = [12.2 * w / sum(table["col_widths"]) for w in table["col_widths"]]
        native = slide.shapes.add_table(
            len(contents), len(widths), Inches(0.55), Inches(1.45), Inches(12.2), Inches(5.55)
        ).table
        for col, width in zip(native.columns, widths):
            col.width = Inches(width)
        for i, (row, fields) in enumerate(zip(native.rows, contents, strict=True)):
            row.height = Inches(0.54 if not i else 5 / (len(contents) - 1))
            for cell, text in zip(row.cells, fields, strict=True):
                cell.text = text
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor.from_string(
                    "12374B" if not i else ("EBF5F3" if i % 2 else "F7F9FA")
                )
                font = cell.text_frame.paragraphs[0].font
                font.name = "Yu Gothic"
                font.size = Pt(12 if len(text) <= 70 else 10)
                font.bold = not i
                font.color.rgb = RGBColor.from_string("FFFFFF" if not i else "12374B")
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def check_return(deck, data, links=None):
    safe_office(data)
    book = Presentation(BytesIO(data))
    slides = book.slides
    mapped = []
    warnings = []
    require(len(slides) == len(deck["slides"]), "MISSING_ELEMENT")
    for index, (slide, expected) in enumerate(zip(slides, deck["slides"], strict=True), 1):
        table = expected["figures"][0]
        native = [s for s in slide.shapes if s.has_table]
        require(len({s.shape_id for s in slide.shapes}) == len(slide.shapes), "AMBIGUOUS_ELEMENT")
        require(
            slide._element.get("show") not in ("0", "false")
            and len(native) == 1
            and expected["title"] in [s.text for s in slide.shapes if s.has_text_frame],
            "MISSING_ELEMENT",
            expected["id"],
        )
        shape = native[0]
        cells = [[c.text for c in row.cells] for row in shape.table.rows]
        require(cells == [table["headers"], *table["rows"]], "VALUE_MISMATCH", expected["id"])
        texts = [s for s in slide.shapes if s.has_text_frame and s.text.strip()]
        titles = [s for s in texts if s.text == expected["title"]]
        require(
            len(titles) == 1
            and len(texts) <= 2
            and all(s.has_text_frame or s.has_table for s in slide.shapes),
            "UNBOUND_CLAIM",
        )
        # Google exports a separate page number in the bottom-right footer.
        # The graphic frame extent can be smaller than the actual native grid.
        cols = [col.width for col in shape.table.columns]
        heights = [row.height for row in shape.table.rows]
        bottom = shape.top + sum(heights)
        require(
            min(*cols, *heights) > 0
            and shape.left + sum(cols) <= book.slide_width
            and bottom <= book.slide_height,
            "OUT_OF_BOUNDS",
            expected["id"],
        )
        for text in texts:
            if text is not titles[0]:
                require(
                    text.text == str(index)
                    and text.left >= book.slide_width * 0.85
                    and text.top >= max(bottom, book.slide_height * 0.90),
                    "UNBOUND_CLAIM",
                )
        for element in (*texts, shape):
            require(
                not element._element.xpath(".//p:cNvPr[@hidden='1' or @hidden='true']")
                and min(element.left, element.top) >= 0
                and min(element.height, element.width) > 0
                and element.left + element.width <= book.slide_width
                and element.top + element.height <= book.slide_height,
                "OUT_OF_BOUNDS",
                expected["id"],
            )
        if titles[0].top + titles[0].height > shape.top:
            warnings.append({"slide": expected["id"], "code": "CHECK_OVERLAP"})
        for link in (links or {}).get("bindings", []):
            if link["slide"] == expected["id"]:
                mapped.append(
                    dict(
                        link,
                        slide_id=slide.slide_id,
                        shape_id=shape.shape_id,
                        location=f"slide-{slide.slide_id}/table-{shape.shape_id}/row-{link['table_row'] + 1}",
                    )
                )
    return {
        "status": "ok",
        "slides": len(slides),
        "requires_visual_review": True,
        "delivery": "held",
        "artifact": digest(data),
        "warnings": warnings,
        "locations": mapped,
    }


def forge(args):
    from .organization import access

    workspace = Workspace(args.workspace)
    state = workspace.read()
    grant = access(state, "verify" if args.check else "export")
    require(not verify(workspace, state), "RECHECK_REQUIRED")
    deck, bindings = transfer(state)
    if args.check:
        require(not args.local, "INVALID_REQUEST")
        inspected = check_return(deck, workspace.read_file(workspace.inbox, args.check), bindings)
        require(check_output(workspace, state, "verify") == grant, "GRANT_CHANGED", status="denied")
        return dict(inspected, bindings=bindings)
    files = {"deck.json": encoded(deck), "bindings.json": encoded(bindings)}
    if args.local:
        raw = render_local(deck)
        inspected = check_return(deck, raw, bindings)
        files["proposal.pptx"] = raw
        files["readback.json"] = encoded(dict(inspected, revision=bindings["rev"], source=bindings["source"]))
    write_output(workspace, state, args.out, files, grant)
    return {"slides": len(deck["slides"]), "files": list(files), "plaintext": True, "delivery": "held"}
