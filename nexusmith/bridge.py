"""Produce a slide-forge table spec and check an editable PowerPoint returned via the inbox."""

from io import BytesIO
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from .brief import digest, require
from .changes import result
from .discovery import save
from .inspection import safe_office
from .render import pages, recommendation_basis, SECTION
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


def transfer(state):
    spec = state["brief"]
    report = result(state)
    slides = []
    links = []
    for i, (section, title, items) in enumerate(pages(spec, report), 1):
        slide_id = f"s-{i:03}"
        headers = ["Item", "Value", "Evidence"]
        rows = []
        if section == SECTION:
            headers.append("Basis")
        for row_no, (key, label, body) in enumerate(items, 1):
            entry = [label, body]
            k = key.partition(".")[2] or key
            if key.startswith("milestone."):
                k = next(s["basis"] for s in spec["roadmap"] if s["id"] == k)
            row = report["rows"].get(k, {})
            basis = row.get("basis_refs", [])
            source = row.get("source")
            if key == "REC-001":
                basis = recommendation_basis(report)
                source = report.get("comparison_sources", {}).get("selection")
            elif key == "challenge":
                source = report.get("comparison_sources", {}).get("challenge")
            entry.append(row.get("ref") or f"Revision {state['content_rev']}")
            if section == SECTION:
                entry.append(report["rows"][k]["source"])
            rows.append(entry)
            links.append(
                dict(
                    slide=slide_id,
                    table_row=row_no,
                    key=key,
                    ref=row.get("ref"),
                    basis=basis,
                    source=source,
                    unit=row.get("unit"),
                )
            )
        slides.append(
            dict(
                id=slide_id,
                layout="TITLE_ONLY",
                title=title,
                figures=[dict(type="table", x=0.5, y=1.2, w=9.0, headers=headers, rows=rows)],
            )
        )
    deck = dict(title=spec["title"], slides=slides)
    return deck, dict(
        format="nexusmith/slide-forge@2",
        project_uid=state["project_uid"],
        audience=state["audience"],
        rev=state["content_rev"],
        bindings=links,
        source=digest(deck),
        profile=spec.get("profile", "executive"),
    )


def render_local(deck):
    book = Presentation()
    book.slide_width, book.slide_height = Inches(13.333), Inches(7.5)
    for expected in deck["slides"]:
        slide = book.slides.add_slide(book.slide_layouts[6])
        title = slide.shapes.add_textbox(Inches(0.55), Inches(0.22), Inches(12.2), Inches(1.06))
        title.text = expected["title"]
        title.text_frame.word_wrap = True
        title.text_frame.paragraphs[0].font.size = Pt(23)
        title.text_frame.paragraphs[0].font.bold = True
        table = expected["figures"][0]
        contents = [table["headers"], *table["rows"]]
        widths = [3.2, 6.6, 2.4] if len(table["headers"]) == 3 else [3.1, 2.6, 1.8, 4.7]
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
    for slide, expected in zip(slides, deck["slides"], strict=True):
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
        titles = [s for s in slide.shapes if s.has_text_frame and s.text.strip()]
        require(len(titles) == 1 and titles[0].text == expected["title"], "UNBOUND_CLAIM")
        for element in (titles[0], shape):
            require(
                min(element.left, element.top) >= 0
                and min(element.height, element.width) > 0
                and element.left + element.width <= book.slide_width
                and element.top + element.height <= book.slide_height,
                "OUT_OF_BOUNDS",
                expected["id"],
            )
        if titles[0].top + titles[0].height > shape.top:
            warnings.append(dict(slide=expected["id"], code="CHECK_OVERLAP"))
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
    return dict(
        status="ok",
        slides=len(slides),
        requires_visual_review=True,
        delivery="held",
        artifact=digest(data),
        warnings=warnings,
        locations=mapped,
    )


def forge(args):
    from .organization import access

    workspace = Workspace(args.workspace)
    state = workspace.read()
    access(state, "verify" if args.check else "export")
    require(not verify(workspace, state), "RECHECK_REQUIRED")
    deck, bindings = transfer(state)
    if args.check:
        require(not args.local, "INVALID_REQUEST")
        inspected = check_return(deck, workspace.read_file(workspace.inbox, args.check), bindings)
        return dict(inspected, bindings=bindings)
    args.out.mkdir(mode=0o700, exist_ok=False)
    save(args.out, "deck.json", deck)
    save(args.out, "bindings.json", bindings)
    files = ["deck.json", "bindings.json"]
    if args.local:
        raw = render_local(deck)
        inspected = check_return(deck, raw, bindings)
        with (args.out / "proposal.pptx").open("xb") as stream:
            stream.write(raw)
        save(
            args.out, "readback.json", dict(inspected, revision=bindings["rev"], source=bindings["source"])
        )
        files.extend(["proposal.pptx", "readback.json"])
    return dict(slides=len(deck["slides"]), files=files, plaintext=True, delivery="held")
