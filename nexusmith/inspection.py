"""Read the actual bytes back, including cached values and native formula references."""

import math
from fractions import Fraction
from io import BytesIO
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from .brief import Problem, decode, digest, formula, require, translate_failures
from .calculation_inputs import (
    HEADINGS,
    SECTION,
    TAX,
    input_fields,
    markdown_cell,
    required_inputs,
)
from .render import (
    FILES,
    STRATEGY_TITLE,
    VIDEO,
    comparison_caption,
    criteria,
    derivations,
    ledger,
    milestones,
    narrative,
    option_rows,
    pages,
    strategy_rows,
)
from .render import deck as reference_deck
from .visuals import check_graphics


def safe_office(data):
    with ZipFile(BytesIO(data)) as package:
        require(sum(i.file_size for i in package.infolist()) < 32_000_000, "UNSAFE_ARCHIVE")
        for name in package.namelist():
            require(
                not any(token in name.lower() for token in ("vbaproject", "embeddings/", "externallinks/")),
                "UNSAFE_ARCHIVE",
            )
            if name.endswith(".rels"):
                require(
                    all(r.get("TargetMode") != "External" for r in fromstring(package.read(name))),
                    "UNSAFE_ARCHIVE",
                )


def check_book(data, report):
    book = load_workbook(BytesIO(data))
    values = load_workbook(BytesIO(data), data_only=True)
    require(book.sheetnames == ["Cost"] and book.active.sheet_state == "visible", "UNEXPECTED_SHEET")
    table = book["Cost"]
    rows = report["rows"]
    require(table.max_column == 6 and table.max_row <= len(rows) + 1000, "UNBOUND_CELL")
    cells = {}
    for i in range(2, table.max_row + 1):
        ref = table[f"A{i}"].value
        if ref is None and all(c.value is None for c in table[i]):
            continue
        key = str(ref).split("@")[0]
        require(key not in cells and key in rows and ref == rows[key]["ref"], "AMBIGUOUS_ELEMENT", f"A{i}")
        cells[key] = f"C{i}"
    require(cells.keys() == rows.keys(), "MISSING_ELEMENT")
    for key, node in rows.items():
        address = cells[key]
        cell = table[address]
        number = values["Cost"][address].value
        require(
            cell.offset(column=-1).value == node["label"] and cell.offset(column=1).value == node["unit"],
            "UNIT_MISMATCH",
            address,
        )
        require(cell.offset(column=2).value == (TAX[node["tax"]] or "—"), "TAX_MISMATCH", address)
        require(
            cell.offset(column=3).value == node.get("source", ", ".join(node["basis_refs"])),
            "INVALID_REFERENCE",
            address,
        )
        if "op" in node:
            require(
                cell.data_type == "f" and cell.value == formula(node, cells), "FORMULA_MISMATCH", address
            )
        else:
            require(cell.data_type == "n", "FORMULA_MISMATCH", address)
        expected = node["exact"]
        if isinstance(expected, bool):
            valid = number is expected
        else:
            valid = type(number) in (int, float) and math.isclose(
                number, float(Fraction(expected)), rel_tol=1e-14, abs_tol=0
            )
        require(valid, "VALUE_MISMATCH", address)


def slide_inputs(slides, required):
    for number, slide in enumerate(slides, 1):
        if slide._element.get("show") in ("0", "false"):
            continue
        groups = {}
        for shape in slide.shapes:
            if not shape.name.startswith("input.") or not shape.has_text_frame:
                continue
            key, _, suffix = shape.name[6:].partition(".")
            if key not in required or shape._element.xpath(
                './p:nvSpPr/p:cNvPr[@hidden="1" or @hidden="true"]'
            ):
                continue
            groups.setdefault(key, {}).setdefault(suffix, []).append(shape.text)
        for key, parts in groups.items():
            for i in range(max(map(len, parts.values()))):
                row = tuple(
                    parts[f][i] if i < len(parts.get(f, [])) else "" for f in ("title", "", "basis")
                )
                yield key, f"slide-{number}/input.{key}", row


def word_inputs(doc):
    for table_no, table in enumerate(doc.tables, 1):
        if not table.rows or tuple(c.text for c in table.rows[0].cells) != HEADINGS:
            continue
        for number, row in enumerate(table.rows[1:], 2):
            values = tuple(
                ""
                if c._tc.xpath('.//w:vanish[not(@w:val="0" or @w:val="false" or @w:val="off")]')
                else c.text
                for c in row.cells
            )
            key = values[0].partition("@")[0] if values else ""
            yield key, f"table-{table_no}/row-{number}", values


def markdown_inputs(content):
    lines = content.decode("utf-8").splitlines()
    header = ["## " + SECTION, "", "| " + " | ".join(HEADINGS) + " |", "|---|---|---|---|"]
    for i, line in enumerate(lines):
        if line != header[0] or lines[i : i + 4] != header:
            continue
        for number, entry in enumerate(lines[i + 4 :], i + 5):
            if not entry.startswith("| ") or not entry.endswith(" |"):
                break
            values = tuple(entry[2:-2].split(" | "))
            key = values[0].partition("@")[0]
            yield key, f"line-{number}", values


def check_inputs(name, content, spec, report):
    """Read visible bindings independently of pages(), narrative() and the saved usage index."""
    required = required_inputs(spec, report)
    observed = {key: [] for key in required}
    expected = {key: input_fields(report["rows"][key]) for key in required}
    fields = ("ref", "label", "value", "basis")
    if name == "proposal.pptx":
        fields = ("label_and_ref", "value", "basis")
        expected = {
            key: (f"{label}  [{ref}]", value, source)
            for key, (ref, label, value, source) in expected.items()
        }
        entries = slide_inputs(content, required)
    elif name == "proposal.docx":
        entries = word_inputs(content)
    else:
        expected = {key: tuple(map(markdown_cell, values)) for key, values in expected.items()}
        entries = markdown_inputs(content)
    for key, path, values in entries:
        if key in observed:
            observed[key].append((path, values))

    issues = []
    for key, records in observed.items():
        path, values = records[0] if records else (f"calculation-inputs/{key}", ())
        if len(records) > 1:
            code = "DUPLICATE_CALCULATION_INPUT"
        elif not records or len(values) < len(fields) or not all(values):
            code = "MISSING_CALCULATION_INPUT"
        elif values != expected[key]:
            code = "CALCULATION_INPUT_MISMATCH"
        else:
            continue
        row = report["rows"][key]
        issues.append(
            {
                "file": name,
                "code": code,
                "path": path,
                "ref": row["ref"],
                "label": row["label"],
                "required_by": required[key],
                "fields": [
                    field
                    for i, field in enumerate(fields)
                    if i >= len(values) or values[i] != expected[key][i]
                ],
            }
        )
    return issues


def inspect_file(name, data, spec, report, rev, media, *, prior_template=False, prior_visual=False,
                 prior_design=False, formula_links=True, overview=True):
    if name.endswith((".xlsx", ".docx", ".pptx")):
        safe_office(data)
    if name == "estimate.xlsx":
        check_book(data, report)
    elif name == "proposal.pptx":
        deck = Presentation(BytesIO(data))
        slides = deck.slides
        if issues := check_inputs(name, slides, spec, report):
            return issues
        expected = {}
        if not (prior_template or prior_visual):
            reference = reference_deck(None, spec, report, prior_design=prior_design, overview=overview)
            expected = check_graphics(deck, reference)
        for i, (section, title, content) in enumerate(pages(spec, report), 1):
            expected[f"page-{i}.title"] = title
            expected[f"page-{i}.section"] = f"{i:02d}     /     {section}"
            expected[f"page-{i}.footer"] = (
                "nexusmith     /     " + spec["title"] + "     /     For discussion"
            )
            for key, label, body in content:
                expected[key + ".title"] = label
                if key != "flow" or key not in expected:
                    expected[key] = body
                if section == SECTION:
                    expected[key + ".basis"] = report["rows"][key.removeprefix("input.")]["source"]
        found = {}
        for i, slide in enumerate(slides, 1):
            for s in slide.shapes:
                if not s.has_text_frame or not s.text:
                    continue
                require(
                    min(s.left, s.top) >= 0
                    and min(s.width, s.height) > 0
                    and s.left + s.width <= deck.slide_width
                    and s.top + s.height <= deck.slide_height,
                    "OUT_OF_BOUNDS",
                    s.name,
                )
                require(s.name not in found, "AMBIGUOUS_ELEMENT", f"slide-{i}/{s.name}")
                require(s.text == expected.get(s.name), "UNBOUND_CLAIM", f"slide-{i}/{s.name}")
                found[s.name] = s.text
        require(expected == found, "MISSING_ELEMENT")
    elif name == "proposal.docx":
        doc = Document(BytesIO(data))
        if issues := check_inputs(name, doc, spec, report):
            return issues
        actual = [p.text for p in doc.paragraphs]
        expected = [
            spec["title"],
            spec["question"],
            "Recommendation",
            report["recommendation"],
            "Alternative — " + spec["alternative"],
            "Estimates and decision criteria",
            *(title + "\n" + body for _, title, body in criteria(report)),
            SECTION,
            "Risks and follow-up",
            spec["challenge"],
            spec["next"],
            "Process — " + " → ".join(spec["flow"]),
        ]
        if report.get("comparison"):
            index = 6 + len(report["criteria"])
            expected[index:index] = [
                "Option comparison — " + comparison_caption(spec),
                *(t + "\n" + b for _, t, b in option_rows(report)),
            ]
        if "strategy_comparison" in report:
            index = expected.index(SECTION)
            expected[index:index] = [
                STRATEGY_TITLE,
                *(t + "\n" + b for _, t, b in strategy_rows(spec, report)),
            ]
        expected[2:2] = [t + "\n" + b for _, t, b in derivations(spec, report)]
        if spec.get("roadmap"):
            index = expected.index(SECTION) + 1
            expected[index:index] = [
                "Migration roadmap",
                *(t + "\n" + b for _, t, b in milestones(spec, report)),
            ]
        require(actual == expected and len(doc.tables) == 2, "UNBOUND_CLAIM")
        require(len(doc.tables[1].rows) == len(required_inputs(spec, report)) + 1, "UNBOUND_CLAIM")
        cells = [[c.text for c in row.cells] for row in doc.tables[0].rows]
        require(
            cells
            == [["Metric", "Result", "Evidence ID"]]
            + [
                [node["label"], node["display"], node["ref"]]
                for k in [*spec["metrics"], *report["criteria"]]
                for node in [report["rows"][k]]
            ],
            "VALUE_MISMATCH",
        )
    elif name == "flow.drawio":
        root = fromstring(data)
        points = [(n.get("id"), n.get("value")) for n in root.iter("mxCell") if n.get("vertex")]
        arrows = [n for n in root.iter("mxCell") if n.get("edge")]
        edges = [(n.get("source"), n.get("target")) for n in arrows]
        for arrow in arrows:
            style = dict(item.split("=", 1) for item in arrow.get("style", "").split(";") if "=" in item)
            require(
                style.get("endArrow") == "block" and style.get("startArrow", "none") == "none",
                "DIAGRAM_MISMATCH", arrow.get("id"),
            )
        require(
            points == [(f"n{i}", s) for i, s in enumerate(spec["flow"])]
            and edges == [(f"n{i - 1}", f"n{i}") for i in range(1, len(points))],
            "DIAGRAM_MISMATCH",
        )
    elif name == "ledger.json":
        require(
            decode(data) == ledger(
                spec, report, rev, media, include_inputs=not prior_template, formula_links=formula_links
            ),
            "LEDGER_MISMATCH",
        )
    elif name in ("qa.md", "analysis.md"):
        if issues := check_inputs(name, data, spec, report):
            return issues
        require(data == narrative(spec, report, formula_links=formula_links)[name], "UNBOUND_CLAIM")
    elif name in VIDEO:
        from .scene import model, scene

        items = scene(spec, report)
        if name == "scene.json":
            require(decode(data) == items, "VALUE_MISMATCH")
        elif name == "model.obj":
            require(data == model(items), "MODEL_MISMATCH")
        else:
            require(data[4:8] == b"ftyp" and len(data) > 1000, "VIDEO_MISMATCH")


def inspect_archived(name, data, spec, report, rev, media):
    """Check immutable pre-English drafts without comparing them to new headings.

    The caller verifies the digest recorded after the original readback. Recheck
    the business content against the current revision independently of its labels.
    """
    if name == "ledger.json":
        saved = decode(data)
        expected = ledger(
            spec,
            report,
            rev,
            media,
            include_inputs=any(
                "analysis.md#calculation-inputs" in entry.get("used_in", [])
                for entry in saved["entries"].values()
            ),
            formula_links=False,
        )
        for key in report["criteria"]:
            row = saved["entries"][key]
            require(row["display"], "LEDGER_MISMATCH", key)
            row["display"] = expected["entries"][key]["display"]
            row["used_in"] = [ref.partition("#")[0] for ref in row["used_in"]]
            target = expected["entries"][key]
            target["used_in"] = [ref.partition("#")[0] for ref in target["used_in"]]
        require(saved == expected, "LEDGER_MISMATCH")
    elif name == "scene.json":
        from .scene import scene

        saved = decode(data)
        expected = scene(spec, report)
        require(saved.get("scale"), "VALUE_MISMATCH")
        expected["scale"] = saved["scale"]
        require(saved == expected, "VALUE_MISMATCH")
    elif name in ("proposal.pptx", "proposal.docx", "qa.md", "analysis.md"):
        if name.endswith(".pptx"):
            safe_office(data)
            content = Presentation(BytesIO(data)).slides
            text = "\n".join(
                shape.text for slide in content for shape in slide.shapes if shape.has_text_frame
            )
        elif name.endswith(".docx"):
            safe_office(data)
            content = Document(BytesIO(data))
            text = "\n".join(p.text for p in content.paragraphs)
            text += "\n".join(c.text for t in content.tables for row in t.rows for c in row.cells)
        else:
            content = data
            text = data.decode("utf-8")
        claims = [spec[k] for k in ("question", "alternative", "challenge", "next")]
        claims.append(report["recommendation"])
        if name.startswith("proposal."):
            claims.extend(report["rows"][key]["display"] for key in spec["metrics"])
        require(all(value in text for value in claims), "UNBOUND_CLAIM")
        return check_inputs(name, content, spec, report)
    else:
        inspect_file(name, data, spec, report, rev, media)


def inspect(files, spec, report, rev, media=False, hashes=None, *, legacy=False, prior_template=False,
            prior_visual=False, prior_design=False, formula_links=True, overview=True):
    issues = []
    if report.get("ranking", {}).get("status", "current") != "current":
        return [{"code": "RANKING_REVIEW_REQUIRED", "path": "comparison"}]
    for name in [*FILES.values(), *(VIDEO if media else ())]:
        try:
            # Parser exceptions can include document text and have no trusted location.
            with translate_failures("UNREADABLE_FILE", path=None):
                require(name in files, "FILE_MISSING")
                if legacy:
                    require(hashes and hashes.get(name) == digest(files[name]), "MANUAL_EDIT")
                    issues.extend(inspect_archived(name, files[name], spec, report, rev, media) or [])
                else:
                    issues.extend(
                        inspect_file(name, files[name], spec, report, rev, media,
                                     prior_template=prior_template, prior_visual=prior_visual,
                                     prior_design=prior_design, formula_links=formula_links, overview=overview)
                        or []
                    )
                    if hashes is not None:
                        require(hashes.get(name) == digest(files[name]), "MANUAL_EDIT")
        except Problem as error:
            issue = {"file": name, "code": error.code}
            if error.path is not None:
                issue["path"] = error.path
            issues.append(issue)
    return issues
