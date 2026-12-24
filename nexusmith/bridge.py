"""Produce a slide-forge table spec and check an editable PowerPoint returned via the inbox."""

from io import BytesIO
from pathlib import Path

from pptx import Presentation
from .brief import digest, require
from .changes import result
from .discovery import save
from .inspection import safe_office
from .render import pages, SECTION
from .service import verify
from .workspace import Workspace


def configure(commands):
    cmd = commands.add_parser("forge", help="Export an offline slide-forge spec or check its returned PPTX")
    cmd.add_argument("workspace", type=Path)
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", metavar="INBOX_PPTX")
    cmd.set_defaults(handler=forge)


def transfer(state):
    spec = state["brief"]
    report = result(state)
    slides = []
    links = []
    for i, (section, title, items) in enumerate(pages(spec, report), 1):
        slide_id = f"s-{i:03}"
        headers = ["Item", "Value"]
        rows = []
        if section == SECTION:
            headers.append("Basis")
        for row_no, (key, label, body) in enumerate(items, 1):
            entry = [label, body]
            k = key.partition(".")[2] or key
            if section == SECTION:
                entry.append(report["rows"][k]["source"])
            rows.append(entry)
            row = report["rows"].get(k, {})
            links.append(
                dict(
                    slide=slide_id,
                    table_row=row_no,
                    key=key,
                    ref=row.get("ref"),
                    basis=row.get("basis_refs", []),
                    source=row.get("source"),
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
        format="nexusmith/slide-forge@1",
        audience=state["audience"],
        rev=state["content_rev"],
        bindings=links,
        source=digest(deck),
        profile=spec.get("profile", "executive"),
    )


def check_return(deck, data):
    safe_office(data)
    slides = Presentation(BytesIO(data)).slides
    require(len(slides) == len(deck["slides"]), "MISSING_ELEMENT")
    for slide, expected in zip(slides, deck["slides"], strict=True):
        table = expected["figures"][0]
        native = [s.table for s in slide.shapes if s.has_table]
        require(
            slide._element.get("show") not in ("0", "false")
            and len(native) == 1
            and expected["title"] in [s.text for s in slide.shapes if s.has_text_frame],
            "MISSING_ELEMENT",
            expected["id"],
        )
        cells = [[c.text for c in row.cells] for row in native[0].rows]
        require(cells == [table["headers"], *table["rows"]], "VALUE_MISMATCH", expected["id"])
    return dict(status="ok", slides=len(slides), requires_visual_review=True, artifact=digest(data))


def forge(args):
    from .organization import access

    workspace = Workspace(args.workspace)
    state = workspace.read()
    access(state, "verify" if args.check else "export")
    require(not verify(workspace, state), "RECHECK_REQUIRED")
    deck, bindings = transfer(state)
    if args.check:
        return dict(check_return(deck, workspace.read_file(workspace.inbox, args.check)), bindings=bindings)
    args.out.mkdir(mode=0o700, exist_ok=False)
    save(args.out, "deck.json", deck)
    save(args.out, "bindings.json", bindings)
    return dict(slides=len(deck["slides"]), files=["deck.json", "bindings.json"], plaintext=True)
