"""Rendered evidence and revision-bound, single-agent review records."""

from collections import Counter
from datetime import datetime
from io import BytesIO

import xlsxwriter
from defusedxml.ElementTree import fromstring
from PIL import Image

from .brief import decode, digest, encoded, require
from .visual_qa import (
    bounds,
    clean,
    command,
    inside,
    missing_ink,
    normalize_page,
    renderer_env,
)
from .workspace import read_local

PERSPECTIVES = ("beginner", "expert", "designer")


def layout_findings(scene, page, image):
    """Compare the intended text and geometry with the exported, visible page."""
    sx, sy = float(page.get("width"))/720, float(page.get("height"))/405
    words = list(page.iter("word"))
    issues = set()
    for box in scene.boxes:
        x, y = box.x*sx, box.y*sy
        right, bottom = (box.x+box.w)*sx, (box.y+box.h)*sy
        selected = [w for w in words if inside(w, (x, y, right, bottom))]
        seen = clean("".join(w.text or "" for w in selected))
        if Counter(clean(box.text)) - Counter(seen):
            issues.add("TEXT_MISSING")
        if any(missing_ink(image, page, w) for w in selected):
            issues.add("GLYPH_BLANK")
        if any(a < x-4*sx or b < y-6*sy or c > right+4*sx or d > bottom+6*sy
               for a, b, c, d in map(bounds, selected)):
            issues.add("TEXT_OVERFLOW")
    if max((b.y+b.h for b in scene.boxes), default=0) < 235:
        issues.add("EXCESS_WHITESPACE")
    return sorted(issues)


def inspect_render(pdf, scenes, preview_dir):
    preview_dir.mkdir(mode=0o700)
    env = renderer_env(preview_dir.resolve())
    tree = fromstring(command("pdftotext", "-bbox-layout", pdf, "-", env=env))
    pages = [normalize_page(p) for p in tree.iter() if p.tag.split("}")[-1] == "page"]
    require(len(pages) == len(scenes), "PDF_PAGE_COUNT")
    command("pdftoppm", "-png", "-scale-to", "1080", pdf, preview_dir/"slide", env=env)
    pictures = sorted(preview_dir.glob("slide-*.png"))
    require(len(pictures) == len(scenes), "PREVIEW_COUNT")
    for i, (page, scene, path) in enumerate(zip(pages, scenes, pictures, strict=True), 1):
        with Image.open(path) as img:
            findings = layout_findings(scene, page, img.convert("L"))
        yield {"key": scene.key, "title": scene.title, "number": i,
               "preview": path.name, "image_digest": digest(path.read_bytes()), "issues": findings}


def templates(pages, revision, perspective):
    return b"".join(encoded({"page": page, "revision": revision, "perspective": perspective,
                             "decision": "pending", "evidence": "", "finding": "", "fix": ""})+b"\n"
                    for page in pages)


def coverage(pages, revision, records):
    """Never promote a structural check to a semantic review."""
    expected = {(key, role) for key in pages for role in PERSPECTIVES}
    seen, passed, unresolved = set(), set(), []
    for record in records:
        key = record["page"], record["perspective"]
        require(record["revision"] == revision, "STALE_REVIEW", key[0])
        require(key in expected, "UNKNOWN_REVIEW")
        require(key not in seen, "DUPLICATE_REVIEW", key[0])
        seen.add(key)
        require(record["decision"] in ("pass", "blocked", "pending") and
                all(isinstance(record[field], str) and len(record[field]) <= 4000
                    for field in ("evidence", "finding", "fix")), "INVALID_REVIEW", key[0])
        if (record["decision"] == "pass" and record["evidence"].strip()
                and (not record["finding"].strip() or record["fix"].strip())):
            passed.add(key)
        elif record["decision"] == "blocked" or record["finding"].strip():
            unresolved.append(key)
    flagged = {key: v["issues"] for key, v in pages.items() if v["issues"]}
    return {"total": len(expected), "passed": len(passed), "missing": len(expected-seen),
            "remaining": len(expected-passed), "blocked": unresolved, "render_issues": flagged,
            "complete": passed == expected and bool(expected) and not flagged}


def load_reviews(root, pages, revision):
    records = []
    for role in PERSPECTIVES:
        raw = read_local(root, role+".jsonl", 64_000_000)
        for line in raw.splitlines():
            r = decode(line)
            require(r["perspective"] == role, "WRONG_REVIEW_PASS")
            records.append(r)
    return records, coverage(pages, revision, records)


def review_workbook(pages, records):
    stream = BytesIO()
    with xlsxwriter.Workbook(stream, {"in_memory": True, "strings_to_formulas": False,
                                      "strings_to_urls": False}) as book:
        # Keep retries byte-identical after an interrupted release.
        book.set_properties({"created": datetime(2000, 1, 1)})
        sheet = book.add_worksheet("Slide review")
        columns = ["Slide ID", "Title", "Perspective", "Decision", "Evidence", "Finding", "Fix", "Revision"]
        head = book.add_format({"bold": True, "bg_color": "#004266", "font_color": "#FFFFFF"})
        text = book.add_format({"text_wrap": True, "valign": "top"})
        sheet.freeze_panes(1, 2)
        sheet.write_row(0, 0, columns, head)
        for i, width in enumerate((32, 42, 16, 14, 54, 46, 46, 28)):
            sheet.set_column(i, i, width)
        for i, r in enumerate(records, 1):
            sheet.write_row(i, 0, [r["page"], pages[r["page"]]["title"], r["perspective"],
                                  r["decision"], r["evidence"], r["finding"], r["fix"], r["revision"]], text)
            sheet.set_row(i, 59)
        sheet.autofilter(0, 0, len(records), len(columns)-1)
    return stream.getvalue()
