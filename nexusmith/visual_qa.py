"""Offline rendering, element-level checks, and a revision-bound delivery hold."""

import os
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter
from contextlib import contextmanager
from io import BytesIO
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Pt

from .brief import Problem, decode, digest, encoded, require, translate_failures
from .changes import result, source_holds
from .organization import access
from .protection import write_output
from .render import deck
from .service import request, verify
from .workspace import Workspace

SLIDES, DOCUMENT, SHEET, DIAGRAM = "proposal.pptx", "proposal.docx", "estimate.xlsx", "flow.drawio"
TYPES = {SLIDES: "slides", DOCUMENT: "document", SHEET: "workbook", DIAGRAM: "diagram"}
QUESTIONS = ("recommendation", "basis", "reconsideration", "readability")


def configure(commands):
    cmd = commands.add_parser("visual-qa", help="Render local review pages and record delivery holds")
    cmd.add_argument("workspace", type=Path)
    cmd.add_argument("--out", type=Path, required=True, help="New private plaintext directory")
    cmd.add_argument("--compare", action="store_true", help="Include a text-first reference deck")
    cmd.add_argument("--review", metavar="INBOX_JSON", help="Completed comparison or review form")
    cmd.set_defaults(handler=run)


def command(*args, env=None):
    process = subprocess.run(
        [str(a) for a in args], capture_output=True,
        stdin=subprocess.DEVNULL, timeout=90, check=True, env=env,
    )
    return process.stdout


def office_env(root, env=None):
    """Use system fonts on macOS even when headless Office has only its bundled fonts."""
    if sys.platform != "darwin" or os.environ.get("FONTCONFIG_FILE"):
        return env
    config = ET.Element("fontconfig")
    for folder in ["/System/Library/Fonts", "/Library/Fonts", Path.home() / "Library/Fonts"]:
        ET.SubElement(config, "dir").text = str(folder)
    ET.SubElement(config, "cachedir").text = str(root / "font-cache")
    alias = ET.SubElement(config, "alias")
    ET.SubElement(alias, "family").text = "Yu Gothic"
    prefer = ET.SubElement(alias, "prefer")
    for font in ["Noto Sans JP", "Hiragino Sans"]:
        ET.SubElement(prefer, "family").text = font
    path = root / "fonts.conf"
    path.write_bytes(ET.tostring(config, encoding="utf-8", xml_declaration=True))
    return {**(os.environ if env is None else env), "FONTCONFIG_FILE": str(path)}


def clean(text):
    return "".join(unicodedata.normalize("NFKC", text).split()).replace("\u00ad", "")


def bounds(item):
    return tuple(float(item.get(k)) for k in ("xMin", "yMin", "xMax", "yMax"))


def crop(image, page, rect):
    sx, sy = image.width / float(page.get("width")), image.height / float(page.get("height"))
    return image.crop(tuple(round(value * factor) for value, factor in zip(rect, (sx, sy, sx, sy))))


def issue(code, page, element):
    return {"code": code, "page": page, "element": element, "severity": "blocking"}


def normalize_page(page):
    for item in page.iter():
        item.tag = item.tag.split("}")[-1]
    return page


def missing_ink(image, page, word):
    """A successful text extraction is insufficient when the glyph is blank on screen."""
    if not word.text or not any(c.isalnum() for c in word.text):
        return False
    patch = crop(image, page, bounds(word))
    if not patch.width or not patch.height:
        return True
    lo, hi = patch.getextrema()
    return hi - lo < 20


def rect(shape):
    return tuple(round(v / Pt(1), 2) for v in (
        shape.left, shape.top, shape.left + shape.width, shape.top + shape.height
    ))


def inside(word, area):
    x1, y1, x2, y2 = bounds(word)
    a, b, c, d = area
    return a-1 <= (x1+x2)/2 <= c+1 and b-1 <= (y1+y2)/2 <= d+1


def overlaps(a, b):
    return min(a[2], b[2])-max(a[0], b[0]) > 2 and min(a[3], b[3])-max(a[1], b[1]) > 2


def slide_checks(raw, pages, images, records):
    book = Presentation(BytesIO(raw))
    if len(book.slides) != len(pages):
        yield issue("PAGE_COUNT", 1, "slides")
    for number, (slide, page, image) in enumerate(zip(book.slides, pages, images), 1):
        text = [s for s in slide.shapes if s.has_text_frame and s.text]
        for a, b in combinations(text, 2):
            if overlaps(rect(a), rect(b)):
                yield issue("TEXT_OVERLAP", number, a.name + "/" + b.name)
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            x, y, right, bottom = area = rect(shape)
            if min(x, y) < 0 or right > book.slide_width/Pt(1)+.1 or bottom > book.slide_height/Pt(1)+.1:
                yield issue("OUT_OF_BOUNDS", number, shape.name)
                continue
            # Keep a rendering fingerprint for each addressable object across corrections.
            records[shape.name] = digest([number, area, shape.text, digest(crop(image, page, area).tobytes())])
            if not shape.text:
                continue
            words = [w for w in page.iter("word") if inside(w, area)]
            seen = clean("".join(w.text or "" for w in words))
            if Counter(clean(shape.text)) - Counter(seen):
                yield issue("TEXT_MISSING", number, shape.name)
            elif any(missing_ink(image, page, word) for word in words):
                yield issue("GLYPH_BLANK", number, shape.name)
            elif any(
                x1 < x-4 or x2 > right+4 or y1 < y-7 or y2 > bottom+7
                for x1, y1, x2, y2 in map(bounds, words)
            ):
                yield issue("TEXT_OVERFLOW", number, shape.name)


def find_row(parts, page_text):
    """Keep labels, IDs, units, tax and source on one page, allowing line wraps."""
    pieces = [clean(piece) for piece in parts if clean(piece)]
    pages = [{i for i, page in enumerate(page_text, 1) if part in page} for part in pieces]
    if not pages:
        return 1, None
    index = next((min(candidates) for candidates in pages if candidates), 1)
    if not all(pages):
        return index, "TEXT_MISSING"
    common = set.intersection(*pages)
    return (min(common), None) if common else (index, "TABLE_SPLIT")


def printed_cell(cell):
    """Read the native workbook's fixed display formats, including the cached amount."""
    value = cell.value
    if cell.column != 3 or isinstance(value, str):
        return str(value)
    if '"Pass"' in cell.number_format:
        return "Pass" if value else "Fail"
    if "%" in cell.number_format:
        return f"{value:.2%}"
    if not value:
        return "0"
    return f"({abs(value):,.2f})" if value < 0 else f"{value:,.2f}"


def table_checks(name, raw, pages, images, records):
    content, unreadable = [], []
    for i, (page, image) in enumerate(zip(pages, images), 1):
        blocks = list(page.iter("block"))
        readable = ["".join(w.text or "" for w in item.iter("word")) for item in blocks]
        # Poppler interleaves wrapped cells column by column on some Office versions.
        columns = {}
        for line in sorted(page.iter("line"), key=lambda item: bounds(item)[1]):
            columns.setdefault(round(bounds(line)[0]), []).extend(w.text or "" for w in line.iter("word"))
        content.append(clean("".join(readable) + "|" + "|".join("".join(c) for c in columns.values())))
        if not blocks:
            yield issue("TEXT_MISSING", i, "page")
        for index, word in enumerate(page.iter("word")):
            if missing_ink(image, page, word):
                unreadable.append((i, index, clean(word.text)))
            if "###" in (word.text or ""):
                yield issue("TEXT_OVERFLOW", i, f"word-{index+1}")
    if name == DOCUMENT:
        doc = Document(BytesIO(raw))
        rows = [(f"table-{t+1}/row-{r+1}", [cell.text for cell in row.cells])
                for t, table in enumerate(doc.tables) for r, row in enumerate(table.rows)]
        rows += [(f"paragraph-{i+1}", p.text.splitlines()) for i, p in enumerate(doc.paragraphs)]
    else:
        sheet = load_workbook(BytesIO(raw), data_only=True)["Cost"]
        rows = [(f"Cost!A{i}:F{i}", [printed_cell(cell) for cell in row if cell.value is not None])
                for i, row in enumerate(sheet, 1) if row[0].value is not None]
    for location, fields in rows:
        page, error = find_row(fields, content)
        records[location] = digest([fields, page])
        if error:
            yield issue(error, page, location)
    for page, index, word in unreadable:
        targets = [key for key, fields in rows if any(word in clean(field) for field in fields)]
        yield issue("GLYPH_BLANK", page, ", ".join(targets) or f"word-{index+1}")


def diagram_checks(raw, flow, pages, images, records):
    root = fromstring(raw)
    if len(pages) != 1:
        yield issue("PAGE_COUNT", 1, "diagram")
        return
    image = images[0]
    page = pages[0]
    text = clean("".join(w.text or "" for w in page.iter("word")))
    nodes = {cell.get("id"): cell for cell in root.iter("mxCell")}
    # Native flow layout: equal-width nodes, a horizontal gap and a filled arrowhead at the target.
    total = 235 * len(flow) - 55
    scale = image.width/total
    for i, value in enumerate(flow):
        key = f"n{i}"
        left = round(i*235*scale)
        region = image.crop((left, 0, round((i*235+180)*scale), image.height))
        records[key] = digest(region.tobytes())
        if key not in nodes or nodes[key].get("value") != value or clean(value) not in text:
            yield issue("TEXT_MISSING", 1, key)
        elif region.crop((6, 6, region.width-6, region.height-6)).getextrema()[0] >= 130:
            yield issue("GLYPH_BLANK", 1, key)
        if not i:
            continue
        edge = f"e{i}"
        cell = nodes.get(edge)
        style = dict(s.split("=", 1) for s in cell.get("style", "").split(";") if "=" in s) if cell is not None else {}
        gap = image.crop((round((i*235-55)*scale), 0, left, image.height))
        records[edge] = digest(gap.tobytes())
        halves = [gap.crop((a, gap.height//3, b, gap.height*2//3))
                  for a, b in [(4, gap.width//2), (gap.width//2, gap.width-4)]]
        first, last = [sum(half.histogram()[:120]) for half in halves]
        if (cell is None or (cell.get("source"), cell.get("target")) != (f"n{i-1}", key)
                or style.get("endArrow") != "block" or style.get("startArrow", "none") != "none"
                or last <= first * 1.12):
            yield issue("ARROW_DIRECTION", 1, edge)


def inspect_pdf(name, raw, flow, root, stub, output, *, env=None):
    pdf = root / (stub + ".pdf")
    text = fromstring(command("pdftotext", "-bbox-layout", pdf, "-", env=env))
    pages = [normalize_page(page) for page in text.iter() if page.tag.split("}")[-1] == "page"]
    require(0 < len(pages) <= 100, "INVALID_RENDER")
    command("pdftoppm", "-png", "-scale-to", "1450", pdf, root / stub, env=env)
    fonts = command("pdffonts", pdf, env=env).decode().splitlines()[2:]
    fonts = sorted({line.split()[0].split("+")[-1] for line in fonts if line.strip()})
    require(fonts, "NO_RENDERED_FONTS")
    output[pdf.name] = pdf.read_bytes()
    records, inputs, images = {}, [], []
    for number, filename in enumerate(sorted(root.glob(stub + "-[0-9]*.png")), 1):
        image = Image.open(filename).convert("L")
        images.append(image)
        output[filename.name] = filename.read_bytes()
        inputs.append({"page": number, "image": filename.name, "digest": digest(output[filename.name])})
    require(len(images) == len(pages), "INVALID_RENDER")
    if name == SLIDES:
        issues = slide_checks(raw, pages, images, records)
    elif name == DIAGRAM:
        issues = diagram_checks(raw, flow, pages, images, records)
    else:
        issues = table_checks(name, raw, pages, images, records)
    return {"fonts": fonts, "pages": inputs, "elements": records, "issues": list(issues)}


@contextmanager
def render_directory(parent):
    """Confine sealed scratch to the inspected case and remove only our own directory."""
    if parent is None:
        with TemporaryDirectory() as path:
            yield Path(path)
        return

    with translate_failures("PRIVATE_DIRECTORY_REQUIRED", status="denied"):
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "PRIVATE_DIRECTORY_REQUIRED", status="denied")
        # A previous crash or an active render requires attention, never blind deletion.
        require(not any(entry.startswith(".render-") for entry in os.listdir(fd)),
                "RENDER_CLEANUP_REQUIRED", status="denied")
        name = ".render-" + uuid4().hex
        os.mkdir(name, 0o700, dir_fd=fd)
        scratch = os.stat(name, dir_fd=fd, follow_symlinks=False)
        try:
            require(os.path.samestat(info, parent.lstat()), "PRIVATE_DIRECTORY_REQUIRED", status="denied")
            yield parent / name
        finally:
            with translate_failures("RENDER_CLEANUP_REQUIRED", status="denied"):
                current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                require(os.path.samestat(scratch, current), "RENDER_CLEANUP_REQUIRED", status="denied")
                shutil.rmtree(name, dir_fd=fd)
                require(name not in os.listdir(fd), "RENDER_CLEANUP_REQUIRED", status="denied")
    finally:
        os.close(fd)


def renderer_env(root):
    """Request private temp and profile locations without forwarding host credentials."""
    allowed = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "DISPLAY", "XAUTHORITY", "FONTCONFIG_FILE")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(dict.fromkeys(("HOME", "TMPDIR", "TMP", "TEMP"), str(root)))
    for folder in ("cache", "config", "data", "state"):
        env[f"XDG_{folder.upper()}_HOME"] = str(root / folder)
    return env


def render_pages(files, flow, *, compare=None, scratch_parent=None):
    """Use isolated local profiles. Never export an unchecked project file to a renderer."""
    output, files_by_type = {}, {}
    inputs = [(name, stub, files[name]) for name, stub in TYPES.items()]
    if compare is not None:
        inputs.append((SLIDES, "reference", compare))
    with render_directory(scratch_parent) as root:
        private = renderer_env(root) if scratch_parent is not None else None
        env = office_env(root, private)
        for name, stub, raw in inputs:
            info = {"file": name, "source": digest(raw), "pages": [], "elements": {}}
            files_by_type[stub] = info
            original = root / (stub + Path(name).suffix)
            fd = os.open(original, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
            try:
                if name == DIAGRAM:
                    info["renderer"] = "draw.io " + command("drawio", "--version", env=private).decode().strip()
                    command("drawio", "--export", "--format", "pdf", "--crop",
                            "--output", root / (stub + ".pdf"), original, env=private)
                else:
                    info["renderer"] = command("soffice", "--version", env=private).decode().strip()
                    command("soffice", "-env:UserInstallation=" + (root / "office").as_uri(),
                            "--headless", "--convert-to", "pdf", "--outdir", root, original, env=env)
                info.update(inspect_pdf(name, raw, flow, root, stub, output, env=private))
            except (Problem, OSError, ValueError, subprocess.SubprocessError, ET.ParseError) as error:
                info["issues"] = [issue(error.code if isinstance(error, Problem) else "RENDER_FAILED", None, stub)]
    return files_by_type, output


def form(target, comparison):
    return {
        "target": target, "reviewer": None,
        "variants": {name: {**dict.fromkeys(QUESTIONS), "misreadings": None, "rework_minutes": None}
                     for name in (("slides", "reference") if comparison else ("slides",))},
    }


def review_form(value, blank):
    require(isinstance(value, dict) and value.keys() == blank.keys()
            and value["target"] == blank["target"]
            and isinstance(value["reviewer"], str) and 0 < len(value["reviewer"].strip()) <= 100
            and isinstance(value["variants"], dict) and value["variants"].keys() == blank["variants"].keys(),
            "INVALID_VISUAL_REVIEW")
    for name, fields in value["variants"].items():
        require(isinstance(fields, dict) and fields.keys() == blank["variants"][name].keys()
                and all(fields[key] in ("clear", "unclear") for key in QUESTIONS)
                and type(fields["rework_minutes"]) is int and fields["rework_minutes"] >= 0
                and isinstance(fields["misreadings"], list)
                and all(isinstance(item, str) and item.strip() for item in fields["misreadings"]),
                "INVALID_VISUAL_REVIEW")
    return value


def comparison_status(reports):
    if "reference" not in reports:
        return "not_requested"
    for variant in ("slides", "reference"):
        rendered = reports.get(variant)
        if not rendered or not rendered["pages"] or rendered["issues"]:
            return "blocked"
    return "checked"


def needs_changes(fields):
    return bool(fields["misreadings"]) or any(fields[key] != "clear" for key in QUESTIONS)


def summarize(state, reports, human, report_digest):
    previous = state.get("visual_qa") or {}
    elements, issues = {}, []
    comparison = comparison_status(reports)
    if comparison == "blocked":
        human = None
    reference_issues = []
    reference_human = "not_requested"
    for stub, report in reports.items():
        if stub == "reference":
            reference_issues = [{"file": stub, **row} for row in report["issues"]]
            if not report["pages"]:
                if not reference_issues:
                    reference_issues.append({"file": stub, **issue("RENDER_FAILED", None, stub)})
                issues.extend(reference_issues)
            reference_human = "pending"
            if human:
                failed = needs_changes(human["variants"]["reference"])
                reference_human = "changes_requested" if failed else "recorded"
            continue
        elements.update({stub + "#" + k: v for k, v in report["elements"].items()})
        issues.extend({"file": stub, **row} for row in report["issues"])
    failed = previous.get("human") == "changes_requested"
    if human:
        failed = needs_changes(human["variants"]["slides"])
    if failed:
        issues.append(issue("HUMAN_RECHECK_REQUIRED", None, "slides"))
    prior = previous.get("elements", {})
    changed = sorted(k for k in prior.keys() | elements.keys() if elements.get(k) != prior.get(k))
    reviewed = "changes_requested" if failed else "recorded" if human else "pending"
    prior_reference = previous.get("comparison", {}).get("reference_issues", [])
    return {
        "rev": state["content_rev"], "hashes": state["bundle"]["hashes"],
        "report": report_digest, "status": "blocked" if issues else "checked",
        "issue_count": len(issues), "issues": issues, "elements": elements, "human": reviewed,
        "comparison": {
            "status": comparison, "reference_human": reference_human,
            "reference_issues": reference_issues, "reference_issue_count": len(reference_issues),
            "resolved_reference_issues": [
                row for row in prior_reference
                if reports.get("reference", {}).get("pages") and row not in reference_issues
            ],
            "previous": previous.get("report"), "changed": changed if previous else [],
            "unchanged": sorted(k for k in prior if prior[k] == elements.get(k)),
            "resolved": [row for row in previous.get("issues", []) if row not in issues
                         and row.get("file") != "reference"
                         and not any(r["code"] == "RENDER_FAILED" for r in issues)],
        },
    }


def run(args):
    workspace = Workspace(args.workspace)
    state = workspace.read()
    grant = access(state, "export")
    reviewer = access(state, "verify")
    require(not os.path.lexists(args.out), "DIRECTORY_NOT_EMPTY")
    require(not source_holds(workspace, state), "SOURCE_UNVERIFIED")
    # Use the normal allowlisted artifact/formula/relationship checks before executing renderers.
    require(not verify(workspace, state), "RECHECK_REQUIRED")
    files = workspace.files(state["bundle"])
    hashes = state["bundle"]["hashes"]
    require({k: digest(v) for k, v in files.items()} == hashes, "STALE_ARTIFACT")
    reference = None
    if args.compare:
        buffer = BytesIO()
        deck(buffer, state["brief"], result(state), visual=False)
        reference = buffer.getvalue()
    reports, output = render_pages(files, state["brief"]["flow"], compare=reference,
                                   scratch_parent=workspace.root if workspace.sealed else None)
    scope = {"project": state["project_uid"], "revision": state["content_rev"], "hashes": hashes}
    target_data = [scope, {key: report["pages"] for key, report in reports.items()}]
    comparison_check = comparison_status(reports)
    if args.compare:
        # A form from a blocked comparison cannot be reused even if the raster stays identical.
        target_data.append(comparison_check)
    target = digest(target_data)
    blank = form(target, args.compare)
    human = None
    rejected = bool(args.review) and args.compare and comparison_check != "checked"
    if args.review and not rejected:
        human = review_form(decode(workspace.read_file(workspace.inbox, args.review, 64000)), blank)
    report = {**scope, "rendered": reports, "human_review": human, "target": target}
    if workspace.sealed:
        report["temporary_render"] = {
            "location": "workspace", "removed": True, "physical_erasure_verified": False,
        }
    outcome = summarize(state, reports, human, digest(report))
    output["report.json"] = encoded(report)
    output["comparison.json"] = encoded(outcome["comparison"])
    output["review.json"] = encoded(human or blank)

    def record(latest, _):
        require(latest["workflow_rev"] == state["workflow_rev"]
                and {k: digest(v) for k, v in workspace.files(latest["bundle"]).items()} == hashes
                and not source_holds(workspace, latest), "RECHECK_REQUIRED")
        require(access(latest, "export") == grant and access(latest, "verify") == reviewer,
                "GRANT_CHANGED", status="denied")
        latest["visual_qa"] = outcome
        latest["package"] = None
        latest["confirmations"].pop("handover", None)
        return {k: outcome[k] for k in ("rev", "status", "report", "issue_count", "human")}, True

    receipt = workspace.transact(request(state, "review.run", visual_report=outcome["report"]), record)
    state["workflow_rev"] = receipt["workflow_rev"]
    write_output(workspace, state, args.out, output, grant)
    visual_status = receipt["result"]["status"]
    comparison = outcome["comparison"]
    ok = visual_status == "checked" and comparison["status"] != "blocked"
    return dict(receipt["result"], status="ok" if ok else "needs_input",
                visual_status=visual_status, comparison_status=comparison["status"],
                reference_issue_count=comparison["reference_issue_count"],
                reference_human=comparison["reference_human"], review_rejected=rejected,
                plaintext=True, delivery="held", files=sorted(output))
