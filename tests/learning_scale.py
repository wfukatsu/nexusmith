"""Opt-in rendering regression. Run from the checkout with python -m tests.learning_scale."""

import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook
from pypdf import PdfReader

from nexusmith.brief import encoded
from nexusmith.cli import main
from nexusmith.learning_review import PERSPECTIVES
from nexusmith.learning_workflow import DEFAULTS, intake
from tests.test_learning_review import large_course


def run(source, *arguments):
    stdout = StringIO()
    with redirect_stdout(stdout):
        code = main(["learning-slides", str(source), *map(str, arguments)])
    return code, json.loads(stdout.getvalue())


def verify_fixture(source, draft):
    """Only use with the temporary synthetic course created by this test."""
    production = draft/"production"
    code, data = run(source, "--review-status", draft)
    assert not code and data["total"] == data["remaining"] == 3477 and not data["render_issues"], data
    for role in PERSPECTIVES:
        path = production/(role+".jsonl")
        records = [json.loads(line) for line in path.read_bytes().splitlines()]
        assert len(records) == 1159
        for row in records:
            row.update(decision="pass", evidence=f"Synthetic {role} fixture for {row['page']}")
        path.write_bytes(b"".join(encoded(row)+b"\n" for row in records))

    path = production/"designer.jsonl"
    rows = path.read_bytes().splitlines(keepends=True)
    stale = encoded(dict(json.loads(rows[0]), revision="previous"))+b"\n"
    for bad, reason in ((rows[1:], "INCOMPLETE_COURSE_REVIEW"),
                        ([*rows, rows[0]], "DUPLICATE_REVIEW"),
                        ([stale, *rows[1:]], "STALE_REVIEW")):
        path.write_bytes(b"".join(bad))
        code, data = run(source, "--finalize", draft)
        assert code and data["issues"][0]["code"] == reason, data
        assert not (draft/"delivery").exists()

    path.write_bytes(b"".join(rows))
    code, data = run(source, "--finalize", draft)
    assert not code and data["complete"] and data["passed"] == 3477, data
    report = load_workbook(production/"review-report.xlsx", read_only=True)
    try:
        entries = list(report.active.values)[1:]
        assert len(entries) == len({(r[0], r[2]) for r in entries}) == 3477
    finally:
        report.close()
    assert len(PdfReader(draft/"delivery/pdf/complete-course.pdf").pages) == 1159
    with ZipFile(draft/"delivery/course-bundle.zip") as bundle:
        assert bundle.testzip() is None and len(bundle.namelist()) == 12
    print("Verified 1,159 PDF pages, 3,477 unique review fixtures and 12 learner files.")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError):
        root = Path(tmp)
        source = root/"course.json"
        source.write_bytes(encoded(large_course()))
        intake(DEFAULTS, root/"settings")
        code, data = run(source, "--course", root/"draft", "--settings", root/"settings")
        assert not code, data
        verify_fixture(source, root/"draft")
