"""Render verified local slides and rebuild portable links and bookmarks."""

import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from .brief import require, translate_failures
from .learning import LABELS
from .visual_qa import office_env, renderer_env


def convert(files):
    """Convert generated Office files in one isolated Office process."""
    require(all(shutil.which(name) for name in ("soffice", "pdftotext", "pdftoppm")),
            "MISSING_LEARNING_RENDERER")
    with TemporaryDirectory() as temp, translate_failures("COURSE_RENDER_FAILED"):
        root = Path(temp).resolve()
        for name, data in files.items():
            require(Path(name).name == name, "INVALID_REFERENCE")
            (root/name).write_bytes(data)
        subprocess.run(["soffice", "-env:UserInstallation="+(root/"profile").as_uri(),
                        "--headless", "--convert-to", "pdf", "--outdir", root,
                        *(root/name for name in files)], check=True, timeout=max(120, 60*len(files)),
                       env=office_env(root, renderer_env(root)), capture_output=True,
                       stdin=subprocess.DEVNULL)
        return {name: (root/name).with_suffix(".pdf").read_bytes() for name in files}


def study_guide(spec):
    """A printable companion with the same questions and answers as the slides."""
    labels = {**LABELS, **spec.get("labels", {})}
    doc = Document()
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        style = doc.styles[name]
        style.font.name = "Arial"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans CJK JP")
    doc.styles["Normal"].font.size = Pt(12)
    doc.add_heading(spec["title"], 0)
    for i, topic in enumerate(spec["topics"]):
        if i:
            doc.add_page_break()
        doc.add_heading(topic["title"], 1)
        doc.add_paragraph(topic["goal"])
        for section in topic["sections"]:
            doc.add_heading(section["title"], 2)
            doc.add_paragraph(section["summary"])
            quiz = section["quiz"]
            correct = quiz["choices"]["ABC".index(quiz["answer"])]
            for heading, item in [(labels["quiz"], {"question": quiz["question"],
                                                       "solution": correct+"\n"+quiz["why"]}),
                                  (labels["apply"], section.get("application"))]:
                if item:
                    question = doc.add_paragraph()
                    question.paragraph_format.keep_with_next = True
                    question.add_run(heading+"    ").bold = True
                    question.add_run(item["question"])
                    answer = doc.add_paragraph()
                    answer.paragraph_format.keep_together = True
                    answer.add_run(labels["solution"]+"    ").bold = True
                    answer.add_run(item["solution"])
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def verify_links(data, expected, outlines):
    reader = PdfReader(BytesIO(data))
    require(len(reader.pages) == len(expected), "PDF_PAGE_COUNT")
    ids = {page.indirect_reference.idnum: i for i, page in enumerate(reader.pages)}
    for i, page in enumerate(reader.pages):
        actual = []
        for ref in page.get("/Annots", []):
            entry = ref.get_object()
            require(entry["/Subtype"] == "/Link", "UNEXPECTED_PDF_ANNOTATION")
            if "/Dest" in entry:
                actual.append(ids[entry["/Dest"][0].idnum])
            else:
                action = entry["/A"]
                require(action["/S"] == "/GoToR" and action["/D"][0] == 0, "BAD_PDF_LINK")
                actual.append(str(action["/F"]))
        require(actual == expected[i], "BAD_PDF_LINK", str(i+1))
    def flatten(items):
        for entry in items:
            if isinstance(entry, list):
                yield from flatten(entry)
            else:
                yield entry.title, reader.get_destination_page_number(entry)
    require(list(flatten(reader.outline)) == outlines, "BAD_PDF_BOOKMARK")


def portable(decks, raw, topics):
    """Build links from stable scene IDs, never from Office-generated filenames."""
    writer = PdfWriter()
    rows, offsets, outlines = [], {}, []
    for topic in topics:
        reader = PdfReader(BytesIO(raw[topic+".pptx"]))
        require(len(reader.pages) == len(decks[topic]), "PDF_PAGE_COUNT", topic)
        for source, scene in zip(reader.pages, decks[topic], strict=True):
            offsets[topic, scene.key] = len(rows)
            writer.add_page(source, excluded_keys=["/Annots"])
            rows.append((topic, scene))
    writer.add_metadata({"/Title": rows[0][1].title if len(topics) == 1 else "Complete course"})
    expected = [[] for _ in rows]
    deck_root = chapter = None
    for i, (topic, scene) in enumerate(rows):
        if scene.kind in ("cover", "section", "term", "summary", "practice"):
            parent = None if scene.kind == "cover" else deck_root if scene.kind == "section" else chapter
            bookmark = writer.add_outline_item(title=scene.title, page_number=i, parent=parent)
            outlines.append((scene.title, i))
            if scene.kind == "cover":
                deck_root = chapter = bookmark
            if scene.kind == "section":
                chapter = bookmark
        media = writer.pages[i].mediabox
        sx, sy = float(media.width)/720, float(media.height)/405
        for box in scene.boxes:
            if box.target:
                dest = offsets[topic, box.target]
            elif scene.next_topic and box is scene.boxes[-1]:
                dest = offsets.get((scene.next_topic, "cover"), scene.next_topic+".pdf")
            else:
                continue
            rect = (box.x*sx, (405-box.y-box.h)*sy, (box.x+box.w)*sx, (405-box.y)*sy)
            link = Link(rect=rect, target_page_index=dest if isinstance(dest, int) else 0)
            if isinstance(dest, str):
                del link["/Dest"]
                link[NameObject("/A")] = DictionaryObject({
                    NameObject("/S"): NameObject("/GoToR"), NameObject("/F"): TextStringObject(dest),
                    NameObject("/D"): ArrayObject([NumberObject(0), NameObject("/Fit")])})
            writer.add_annotation(i, link)
            expected[i].append(dest)
    stream = BytesIO()
    writer.write(stream)
    data = stream.getvalue()
    verify_links(data, expected, outlines)
    return data
