"""Update approved bindings in an edited Office generation, preserving the original."""

from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from lxml import etree
from openpyxl import load_workbook

from .brief import compute, digest, formula, require, require_current_selection
from .changes import result, source_holds
from .edits import elements
from .inspection import check_book, inspect, safe_office
from .render import has_formula_links, render
from .service import Service, request
from .visuals import refresh_graphics
from .workspace import Workspace


def word_map(document):
    values = {f"p{i}": p for i, p in enumerate(document.paragraphs)}
    for i, table in enumerate(document.tables):
        for j, row in enumerate(table.rows):
            for k, cell in enumerate(row.cells):
                require(len(cell.paragraphs) == 1, "COMPLEX_FORMATTING")
                values[f"t{i}/{j}/{k}"] = cell.paragraphs[0]
    return values


def office_text(name, baseline, current, fresh):
    ppt = name.endswith(".pptx")
    if ppt:

        def index(data):
            return elements(name, data)[0]
    else:

        def index(data):
            return {k: v.text for k, v in word_map(Document(BytesIO(data))).items()}

    old, live, new = map(index, (baseline, current, fresh))
    require(old.keys() == new.keys() == live.keys(), "STRUCTURE_CHANGED", name)
    updates = {k: new[k] for k in new if old[k] != new[k]}
    for k, v in updates.items():
        require(live[k] in (old[k], v), "MERGE_REQUIRED", name + "#" + k, status="conflict")
    if ppt:
        current, marks = refresh_graphics(baseline, current, fresh)
        updates = {k: v for k, v in updates.items() if k not in marks and not k.startswith("visual.")}
        return elements(name, current, updates)[1] if updates else current, sorted([*updates, *marks])
    if not updates:
        return current, []
    doc = Document(BytesIO(current))
    paragraphs = word_map(doc)
    for key, text in updates.items():
        p = paragraphs[key]
        require(len(p.runs) == 1, "COMPLEX_FORMATTING", key)
        p.runs[0].text = text
    output = BytesIO()
    doc.save(output)
    return output.getvalue(), sorted(updates)


def update_sheet(live, fresh, before, after):
    """Copy only changed cells and caches. Rebind formulas by business key after row movement."""
    check_book(live, before)

    def mapping(data):
        book = load_workbook(BytesIO(data))
        return {str(c.value).split("@")[0]: c.row for c in book.active["A"][1:] if c.value is not None}

    target, source = mapping(live), mapping(fresh)
    require(target.keys() == source.keys(), "STRUCTURE_CHANGED", "estimate.xlsx")
    refs = {k: f"C{r}" for k, r in target.items()}
    output = BytesIO()
    filename = "xl/worksheets/sheet1.xml"
    changed = []

    def read_xml(archive, name):
        return etree.fromstring(
            archive.read(name), etree.XMLParser(resolve_entities=False, no_network=True)
        )

    with ZipFile(BytesIO(live)) as prior, ZipFile(BytesIO(fresh)) as new, ZipFile(output, "w") as out:
        sheet = read_xml(prior, filename)
        cells = {c.get("r"): c for c in sheet.findall(".//{*}c")}
        replaces = {c.get("r"): c for c in read_xml(new, filename).findall(".//{*}c")}
        strings = ["".join(s.itertext()) for s in read_xml(new, "xl/sharedStrings.xml")]
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for k, row in target.items():
            if before["rows"][k] == after["rows"][k]:
                continue
            changed.append(k)
            for col in "ABCDEF":
                addr = f"{col}{row}"
                cell = cells[addr]
                value = deepcopy(replaces[f"{col}{source[k]}"])
                value.set("r", addr)
                value.attrib.pop("s", None)
                if "s" in cell.attrib:
                    value.set("s", cell.attrib["s"])
                if value.get("t") == "s":
                    text = strings[int(value.find(ns + "v").text)]
                    value.remove(value.find(ns + "v"))
                    value.set("t", "inlineStr")
                    etree.SubElement(etree.SubElement(value, ns + "is"), ns + "t").text = text
                if value.find(ns + "f") is not None:
                    value.find(ns + "f").text = formula(after["rows"][k], refs)[1:]
                cell.getparent().replace(cell, value)
        for part in prior.infolist():
            out.writestr(
                part,
                etree.tostring(sheet, encoding="UTF-8", xml_declaration=True)
                if part.filename == filename
                else prior.read(part),
            )
    return (output.getvalue() if changed else live), changed


def update(workspace, state, fresh, report):
    saved = state.get("baseline")
    previous = state.get("bundle")
    require(saved and previous and previous["rev"] < state["content_rev"], "BASELINE_REQUIRED")
    if previous.get("visuals") in (True, 2) and saved["spec"].get("profile") != "technical":
        require(False, "FULL_REBUILD_REQUIRED", "visuals")
    old = compute(saved["spec"], saved["versions"])
    # Text-only merging cannot move slide highlights, replace a diagram or
    # rebind the presentation safely after the decision owner changes options.
    if report.get("ranking") and (
        saved["spec"]["comparison"]["selected"] != state["brief"]["comparison"]["selected"]
        or saved["spec"]["flow"] != state["brief"]["flow"]
    ):
        require(False, "FULL_REBUILD_REQUIRED", "comparison")
    original = render(saved["spec"], old, previous["rev"])
    current = workspace.files(previous)
    require(current.keys() == fresh.keys(), "INCOMPLETE_PACKAGE")
    changes = {}
    for name, raw in current.items():
        if name.endswith((".pptx", ".docx", ".xlsx")):
            safe_office(raw)
        if name in ("proposal.pptx", "proposal.docx"):
            fresh[name], changes[name] = office_text(name, original[name], raw, fresh[name])
        elif name == "estimate.xlsx":
            fresh[name], changes[name] = update_sheet(raw, fresh[name], old, report)
        else:
            require(
                digest(raw) == previous["hashes"][name] or raw == fresh[name],
                "MERGE_REQUIRED",
                name,
                status="conflict",
            )
            if name.endswith(".md"):
                before = raw.splitlines()
                now = fresh[name].splitlines()
                changes[name] = [
                    i + 1 for i in range(max(len(before), len(now))) if before[i : i + 1] != now[i : i + 1]
                ]
            elif raw != fresh[name]:
                changes[name] = ["regenerate"]
    require(
        not inspect(fresh, state["brief"], report, state["content_rev"], previous["media"]),
        "RECHECK_REQUIRED",
    )
    extra = {}
    if previous["media"]:
        from .media_set import impact

        extra["media_elements"] = impact(
            saved["spec"], old, previous["rev"], state["brief"], report, state["content_rev"],
            old_formula_links=has_formula_links(previous),
        )
    return {
        **extra,
        "changes": changes,
        "intent": digest(
            [state["content_rev"], state["brief"], {n: digest(b) for n, b in current.items()}, changes]
        ),
    }


def refresh(args):
    workspace = Workspace(args.workspace)
    state = workspace.read()
    require(state.get("bundle") and not source_holds(workspace, state), "BASELINE_REQUIRED")
    media = state["bundle"]["media"]
    if args.apply:
        return Service(workspace).invoke(
            request(
                state,
                "artifact.create",
                production_spec={"refresh": args.apply, "media": media},
                new_destination="draft",
                approval_refs=[],
            )
        )
    report = result(state)
    require_current_selection(report)
    require(report["verdict"] != "unknown", "UNKNOWN_VALUE")
    fresh = render(state["brief"], report, state["content_rev"], media)
    return update(workspace, state, fresh, report)
