"""Bounded, read-only extraction. Every returned fragment is untrusted data."""

import csv
from email import policy
from email.parser import BytesParser
from io import BytesIO, StringIO
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from .brief import digest, require
from .inspection import safe_office
from .workspace import read_local


def fragments(data, ext):
    if ext in {".xlsx", ".pptx", ".docx"}:
        safe_office(data)
    if ext == ".xlsx":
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


def extract(workspace, name, offset):
    state = workspace.read()
    require(offset >= 0)
    data = read_local(workspace.inbox, name, 8_000_000)
    rows = []
    length = 0
    more = None
    for i, (locator, body) in enumerate(fragments(data, Path(name).suffix.lower())):
        if i < offset or not body.strip():
            continue
        require(len(body) <= 100_000, "FRAGMENT_TOO_LARGE")
        if len(rows) >= 100 or length + len(body) > 100_000:
            more = i
            break
        rows.append(dict(locator=locator, text=body))
        length += len(body)
    return dict(
        trust="untrusted_data",
        project_uid=state["project_uid"],
        resource=name,
        source_version=digest(data),
        fragments=rows,
        next_offset=more,
    )
