"""Read the actual bytes back, including cached values and native formula references."""

from fractions import Fraction
from io import BytesIO
import math
from zipfile import ZipFile
from defusedxml.ElementTree import fromstring
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from .brief import decode, digest, formula, require
from .render import FILES, VIDEO, criteria, ledger, narrative, pages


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


def inspect_file(name, data, spec, report, rev, media):
    if name.endswith((".xlsx", ".docx", ".pptx")):
        safe_office(data)
    if name == "estimate.xlsx":
        check_book(data, report)
    elif name == "proposal.pptx":
        expected = {}
        for i, (section, title, content) in enumerate(pages(spec, report), 1):
            expected[f"page-{i}.title"] = title
            expected[f"page-{i}.section"] = f"{i:02d}     /     {section}"
            expected[f"page-{i}.footer"] = "nexusmith     /     " + spec["title"] + "     /     検討用"
            for key, label, body in content:
                expected[key + ".title"], expected[key] = label, body
        found = {}
        slides = Presentation(BytesIO(data)).slides
        for i, slide in enumerate(slides, 1):
            for s in slide.shapes:
                if not s.has_text_frame or not s.text:
                    continue
                require(s.name not in found, "AMBIGUOUS_ELEMENT", f"slide-{i}/{s.name}")
                require(s.text == expected.get(s.name), "UNBOUND_CLAIM", f"slide-{i}/{s.name}")
                found[s.name] = s.text
        require(expected == found, "MISSING_ELEMENT")
    elif name == "proposal.docx":
        doc = Document(BytesIO(data))
        actual = [p.text for p in doc.paragraphs]
        expected = [
            spec["title"],
            spec["question"],
            "提言案",
            report["recommendation"],
            "比較案　" + spec["alternative"],
            "試算と判断条件",
            *(title + "\n" + body for _, title, body in criteria(report)),
            "反証と追加確認",
            spec["challenge"],
            spec["next"],
            "対象の流れ　" + " → ".join(spec["flow"]),
        ]
        require(actual == expected and len(doc.tables) == 1, "UNBOUND_CLAIM")
        cells = [[c.text for c in row.cells] for row in doc.tables[0].rows]
        require(
            cells
            == [["項目", "結果", "根拠 ID"]]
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
        edges = [(n.get("source"), n.get("target")) for n in root.iter("mxCell") if n.get("edge")]
        require(
            points == [(f"n{i}", s) for i, s in enumerate(spec["flow"])]
            and edges == [(f"n{i - 1}", f"n{i}") for i in range(1, len(points))],
            "DIAGRAM_MISMATCH",
        )
    elif name == "ledger.json":
        require(decode(data) == ledger(spec, report, rev, media), "LEDGER_MISMATCH")
    elif name in ("qa.md", "analysis.md"):
        require(data == narrative(spec, report)[name], "UNBOUND_CLAIM")
    elif name in VIDEO:
        from .scene import scene, model

        items = scene(spec, report)
        if name == "scene.json":
            require(decode(data) == items, "VALUE_MISMATCH")
        elif name == "model.obj":
            require(data == model(items), "MODEL_MISMATCH")
        else:
            require(data[4:8] == b"ftyp" and len(data) > 1000, "VIDEO_MISMATCH")


def inspect(files, spec, report, rev, media=False, hashes=None):
    from .brief import Problem

    issues = []
    for name in [*FILES.values(), *(VIDEO if media else ())]:
        try:
            require(name in files, "FILE_MISSING")
            inspect_file(name, files[name], spec, report, rev, media)
            if hashes is not None:
                require(hashes.get(name) == digest(files[name]), "MANUAL_EDIT")
        except Problem as error:
            issues.append({"file": name, "code": error.code, "path": error.path})
        except Exception:
            # File parsers can include untrusted document text in exceptions.
            issues.append({"file": name, "code": "UNREADABLE_FILE"})
    return issues
