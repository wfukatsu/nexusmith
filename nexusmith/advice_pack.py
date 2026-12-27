"""Private, reproducible analyst working papers for explicitly supplied inputs."""

import html
import json
import os
import re
from importlib import import_module
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from .brief import decode, digest, encoded, phrase, require
from .workspace import read_local

TOPICS = {
    "data-strategy": "Data platform options",
    "ai-strategy": "AI pilot assessment",
    "finops": "Infrastructure cost comparison",
    "risk-review": "Controls and residual risk",
    "counsel-review": "Questions for human counsel",
}


def configure(commands):
    for cmd, description in TOPICS.items():
        parser = commands.add_parser(cmd, help=description)
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("input", nargs="?", type=Path)
        source.add_argument("--example", action="store_true", help="Use a fictional example")
        parser.add_argument("--out", type=Path, required=True, help="New private working directory")
        parser.set_defaults(handler=run)
    parser = commands.add_parser("advice-check", help="Recompute an offline assessment and verify its files")
    parser.add_argument("directory", type=Path)
    parser.set_defaults(handler=lambda args: verify(args.directory))


def analyze(kind, data):
    require(kind in TOPICS and isinstance(data, dict), "INVALID_ASSESSMENT")
    module = import_module("." + kind.replace("-", "_"), __package__)
    result = module.analyze(data)
    require(
        result["status"] in ("ok", "held") and phrase(result["summary"], 8192)
        and isinstance(result["findings"], list) and isinstance(result["tables"], list)
        and 0 < len(result["tables"]) < 100, "INVALID_ASSESSMENT",
    )
    return result


def literal(value):
    if value is None:
        return "Unknown"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return str(value)


def prose(value):
    return re.sub(r"([\\\[\]*_\x60|#!])", r"\\\1", html.escape(literal(value))).replace("\n", " ")


def sheets(report):
    yield "Decision", ["Item", "Assessment"], [
        ["Scope", "Private working copy. No approval or permission to distribute."],
        ["Status", report["status"]], ["Summary", report["summary"]],
        *[["Finding", literal(note)] for note in report["findings"]],
    ]
    for table in report["tables"]:
        headers = table["headers"]
        require(phrase(table["name"]) and 0 < len(headers) <= 128
                and all(phrase(h, 250) for h in headers)
                and len(table["rows"]) <= 100_000, "INVALID_TABLE")
        require(all(isinstance(row, (list, tuple)) and len(row) == len(headers)
                    for row in table["rows"]), "INVALID_TABLE")
        yield table["name"], headers, table["rows"]


def workbook(report):
    import xlsxwriter

    target = BytesIO()
    with xlsxwriter.Workbook(target, {
        "in_memory": True, "strings_to_formulas": False, "strings_to_urls": False,
    }) as book:
        from datetime import datetime
        book.set_properties({"created": datetime(2000, 1, 1)})
        heading = book.add_format({"bold": True, "font_color": "white", "bg_color": "#163755"})
        formats = [book.add_format({"text_wrap": True, "valign": "top", "bg_color": bg})
                   for bg in ("#FFFFFF", "#E9F4F2")]
        for number, (title, headers, rows) in enumerate(sheets(report)):
            name = re.sub(r"[\[\]:*?/\\']", " ", title)[:27].strip()
            sheet = book.add_worksheet(f"{number:02d} {name}")
            sheet.freeze_panes(1, 1)
            sheet.set_row(0, 25)
            sheet.write_row(0, 0, headers, heading)
            sheet.set_column(0, len(headers) - 1, 33)
            if number == 0:
                sheet.set_column(1, 1, 80)
            if rows:
                sheet.autofilter(0, 0, len(rows), len(headers) - 1)
            for index, row in enumerate(rows, 1):
                lines = 1
                for col, value in enumerate(row):
                    fmt = formats[index % 2]
                    if type(value) in (int, float) and len(str(value)) <= 15:
                        sheet.write_number(index, col, value, fmt)
                    else:
                        text = literal(value)
                        lines = max(lines, sum(1 + len(s) // 26 for s in text.splitlines()))
                        require(sheet.write_string(index, col, text, fmt) == 0, "TABLE_VALUE_TOO_LONG")
                sheet.set_row(index, min(409, 17 * (1 + lines)))
    return target.getvalue()


def documents(kind, inputs):
    inputs = decode(encoded(inputs))
    report = analyze(kind, inputs)
    lines = ["# " + TOPICS[kind], "", "Private working copy. Human review required.", ""]
    for name, headers, rows in sheets(report):
        lines.extend(["## " + prose(name), "", "| " + " | ".join(map(prose, headers)) + " |",
                      "| " + " | ".join("---" for _ in headers) + " |"])
        lines.extend("| " + " | ".join(map(prose, row)) + " |" for row in rows)
        lines.append("")
    payload = {
        "input.json": encoded(inputs),
        "assessment.json": encoded(report),
        "working-paper.md": "\n".join(lines).encode(),
        "working-paper.xlsx": workbook(report),
    }
    if kind == "data-strategy" and report.get("diagram"):
        payload["data-flow.mmd"] = report["diagram"]["source"].encode()
    return payload


def build(kind, inputs, directory):
    require(not directory.exists() and not directory.is_symlink(), "OUTPUT_EXISTS")
    payload = documents(kind, inputs)
    require(len(payload["input.json"]) <= 2_000_000 and all(len(b) <= 32_000_000 for b in payload.values()),
            "ASSESSMENT_TOO_LARGE")
    index = {"topic": kind, "files": {name: digest(data) for name, data in payload.items()}}
    payload["index.json"] = encoded(index)
    # Reserve a fresh output directory and publish the index only after all documents succeed.
    directory.mkdir(mode=0o700)
    with TemporaryDirectory(dir=directory) as tmp:
        for name, content in payload.items():
            path = Path(tmp) / name
            path.write_bytes(content)
            path.chmod(0o600)
            os.link(path, directory / name)
    return {"topic": kind, "assessment": json.loads(payload["assessment.json"])["status"],
            "manifest": digest(index), "for_review_only": True}


def run(args):
    if args.example:
        inputs = import_module("." + args.command.replace("-", "_"), __package__).example()
    else:
        inputs = decode(read_local(args.input.parent, args.input.name, 2_000_000))
    return build(args.command, inputs, args.out)


def verify(folder):
    index = decode(read_local(folder, "index.json"))
    require(isinstance(index, dict) and set(index) == {"topic", "files"}
            and isinstance(index["files"], dict), "INVALID_INDEX")
    data = decode(read_local(folder, "input.json"))
    files = documents(index["topic"], data)
    require(set(index["files"]) == set(files), "INVALID_INDEX")
    require({p.name for p in folder.iterdir()} == set(files) | {"index.json"}, "UNEXPECTED_FILE")
    for name, value in files.items():
        require(read_local(folder, name) == value and index["files"][name] == digest(value),
                "ASSESSMENT_MISMATCH", name)
    return {"topic": index["topic"], "files_checked": len(files), "manifest": digest(index),
            "assessment": json.loads(files["assessment.json"])["status"], "for_review_only": True}
