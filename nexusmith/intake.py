"""Bounded, read-only extraction. Every returned fragment is untrusted data."""

import csv
import re
from email import policy
from email.parser import BytesParser
from io import BytesIO, StringIO
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from .brief import digest, require
from .inspection import safe_office


def fragments(data, ext, language="eng"):
    if ext in {".xlsx", ".pptx", ".docx"}:
        safe_office(data)
    if ext in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        from .reading import read_pages

        yield from read_pages(data, ext, language)
    elif ext == ".xlsx":
        book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            for sheet in book:
                require(
                    sheet.max_row and sheet.max_column and sheet.max_row * sheet.max_column <= 100000,
                    "UNSAFE_ARCHIVE",
                )
                if sheet.sheet_state != "visible":
                    yield sheet.title, "Hidden sheets are excluded from extraction."
                    continue
                for row in sheet.rows:
                    for c in row:
                        if c.value is not None:
                            yield f"{sheet.title}!{c.coordinate}", str(c.value)
        finally:
            book.close()
    elif ext == ".pptx":
        for i, slide in enumerate(Presentation(BytesIO(data)).slides, 1):
            for shape in slide.shapes:
                if shape.has_text_frame:
                    yield f"slide-{i}/shape-{shape.shape_id}", shape.text
                if shape.has_table:
                    for j, row in enumerate(shape.table.rows, 1):
                        yield (
                            f"slide-{i}/table-{shape.shape_id}/row-{j}",
                            " | ".join(c.text for c in row.cells),
                        )
    elif ext == ".docx":
        doc = Document(BytesIO(data))
        for i, p in enumerate(doc.paragraphs, 1):
            yield f"paragraph-{i}", p.text
        for i, table in enumerate(doc.tables, 1):
            for j, row in enumerate(table.rows, 1):
                yield f"table-{i}/row-{j}", " | ".join(c.text for c in row.cells)
    elif ext == ".eml":
        message = BytesParser(policy=policy.default).parsebytes(data)
        for name in ("Date", "From", "Subject", "Message-ID"):
            if message[name]:
                yield name, str(message[name])
        body = message.get_body(preferencelist=("plain",))
        require(body and not body.is_attachment(), "PLAIN_TEXT_REQUIRED")
        for i, line in enumerate(body.get_content().splitlines(), 1):
            yield f"body/{i}", line
    elif ext in (".csv", ".tsv"):
        for i, row in enumerate(
            csv.reader(StringIO(data.decode("utf-8-sig")), delimiter="," if ext == ".csv" else "\t"), 1
        ):
            yield f"row-{i}", " | ".join(row)
    else:
        require(ext in (".md", ".txt", ".json", ".jsonl"), "UNSUPPORTED_FORMAT", status="unsupported")
        for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            yield f"line-{i}", line


def table_context(header, values, locator, header_at):
    """Keep raw text and context separate. Never silently normalize an amount."""
    note_columns = [
        j
        for j, h in enumerate(header)
        if re.search(r"(?i)\b(?:notes?|footnotes?|remarks?)\b|\u6ce8\u8a18|\u5099\u8003", h)
    ]
    notes = [values[j] for j in note_columns if j < len(values) and values[j].strip()]
    cells = []
    for j in range(max(len(values), len(header))):
        heading = header[j] if j < len(header) else None
        raw = values[j] if j < len(values) else None
        text = (raw or "").strip()
        value = re.fullmatch(r"([+\-−△▲(]?)((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(\)?)([*†‡]\d*)?", text)
        units = re.findall(r"(?i)\b(?:JPY|USD|EUR|GBP)\b|\u5186|%|％", heading or "")
        scales = re.findall(
            r"(?i)\b(?:thousand|million|billion)\b|\u5104|\u767e\u4e07|\u4e07|\u5343", heading or ""
        )
        scale = {
            "thousand": 1000,
            "million": 1000000,
            "billion": 1000000000,
            "\u5104": 100000000,
            "\u767e\u4e07": 1000000,
            "\u4e07": 10000,
            "\u5343": 1000,
        }
        cell = {
            "column": j + 1,
            "heading": heading,
            "raw": raw,
            "locator": f"{locator}/column-{j + 1}",
            "header_locator": header_at,
            "row_label": values[0] if values else None,
        }
        if value and bool(value[1] == "(") == bool(value[3]):
            cell.update(
                unit=units[0] if len(units) == 1 else None,
                scale=scale[scales[0].lower()] if len(scales) == 1 else 1 if not scales else None,
                sign=-1 if value[1] and value[1] != "+" else 1,
                note_marker=value[4],
                notes=notes,
                calculation_allowed=False,
            )
        cells.append(cell)
    return {
        "cells": cells,
        "requires_confirmation": True,
        "missing_cells": len(values) != len(header) or not all(v.strip() for v in values),
        "continued_from_prior_page": locator.startswith("page-")
        and locator.partition("/")[0] != header_at.partition("/")[0],
    }


def extract(workspace, name, offset, language="eng"):
    from .brief import Problem
    from .changes import current as current_source
    from .changes import observe
    from .organization import access
    from .resources import unavailable

    state = workspace.read()
    grant = access(state)
    imports = state.get("imports", {})
    sources = state.get("sources", {})
    linked = [i for i in imports.values() if i["file"].casefold() == name.casefold()]
    local_linked = [
        item for item in sources.values() if item["key"]["resource_id"].casefold() == name.casefold()
    ]
    for key, pairs in workspace.prior_resources(state).items():
        if any(old.casefold() == name.casefold() for old, _ in pairs):
            require(imports[key] in linked, "SUPERSEDED_SOURCE", status="denied")

    def allowed(target_state):
        require(
            not any(unavailable(i) for i in linked),
            "SOURCE_UNVERIFIED",
            status="denied",
        )
        for item in local_linked:
            try:
                require(
                    not item.get("unverified")
                    and observe(workspace, target_state, item) == current_source(item),
                    "SOURCE_UNVERIFIED",
                    status="denied",
                )
            except (OSError, ValueError, TypeError, KeyError, AttributeError, Problem):
                raise Problem("SOURCE_UNVERIFIED", status="denied") from None

    allowed(state)
    require(offset >= 0)
    data = workspace.read_file(workspace.inbox, name, 8_000_000)
    version = digest(data)
    require(all(i["digest"] == version for i in linked), "SOURCE_UNVERIFIED", status="denied")
    rows = []
    header = None
    header_at = None
    ext = Path(name).suffix.lower()
    length = 0
    more = None
    csv_rows = None
    if ext in (".csv", ".tsv"):
        csv_rows = csv.reader(StringIO(data.decode("utf-8-sig")), delimiter="," if ext == ".csv" else "\t")
    for i, (locator, body) in enumerate(fragments(data, ext, language)):
        context = {}
        if ext in (".csv", ".tsv") or (
            ext == ".pdf" and "/ocr-" not in locator and re.search(r" {2,}", body)
        ):
            values = next(csv_rows) if csv_rows is not None else re.split(r" {2,}", body)
            require(len(values) <= 512 and len(body) <= 100_000, "FRAGMENT_TOO_LARGE")
            if header is None or (ext == ".pdf" and (values == header or not re.search(r"\d", body))):
                header = values
                header_at = locator
                context["possible_header"] = header
                context["requires_confirmation"] = True
            else:
                context = table_context(header, values, locator, header_at)
        if i < offset or not body.strip():
            continue
        require(len(body) <= 100_000, "FRAGMENT_TOO_LARGE")
        if len(rows) >= 100 or length + len(body) > 100_000:
            more = i
            break
        fragment = dict(locator=locator, text=body, **context)
        if "/ocr-" in locator:
            fragment["requires_confirmation"] = True
        rows.append(fragment)
        length += len(body)
    # Parsing a large attachment may take long enough for a notice or expiry to intervene.
    current = workspace.read()
    require(
        current["project_uid"] == state["project_uid"]
        and current.get("imports", {}) == imports
        and current.get("sources", {}) == sources,
        "SOURCE_UNVERIFIED",
        status="denied",
    )
    allowed(current)
    require(access(current) == grant, "GRANT_CHANGED", status="denied")
    return {
        "trust": "untrusted_data",
        "project_uid": state["project_uid"],
        "resource": name,
        "source_version": version,
        "fragments": rows,
        "next_offset": more,
    }
