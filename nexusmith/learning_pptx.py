"""Native, editable PowerPoint output and independent round-trip checks."""

import sys
from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

from .brief import digest, require, translate_failures
from .inspection import safe_office
from .ux_trial import write_new
from .workspace import read_input_file, read_local


def draw_box(slide, box, scale):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *[Pt(v*scale) for v in (box.x, box.y, box.w, box.h)])
    # Do not inherit the Office theme's drop shadow on transparent labels.
    for effect in shape.element.xpath("./p:style/a:effectRef"):
        effect.set("idx", "0")
    shape.line.fill.background()
    if box.fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(box.fill)
    else:
        shape.fill.background()
    frame = shape.text_frame
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.word_wrap = False
    frame.margin_left = frame.margin_right = Pt(6*scale)
    frame.margin_top = frame.margin_bottom = Pt(0)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.text = box.text
    for para in frame.paragraphs:
        para.alignment = PP_ALIGN.CENTER if box.center else PP_ALIGN.LEFT
        para.space_before = para.space_after = Pt(0)
        para.line_spacing = Pt(box.size*scale*1.25)
        for run in para.runs:
            font = run.font
            font.name = "Hiragino Sans" if sys.platform == "darwin" else "Noto Sans CJK JP"
            font.bold, font.size = box.bold, Pt(box.size*scale)
            run._r.get_or_add_rPr().set("lang", "ja-JP")
            font.color.rgb = RGBColor.from_string(box.color)
            east_asian = OxmlElement("a:ea")
            east_asian.set("typeface", font.name)
            run._r.get_or_add_rPr().append(east_asian)
    return shape


SHAPES = {"rect": MSO_SHAPE.RECTANGLE, "ellipse": MSO_SHAPE.OVAL, "arrow": MSO_SHAPE.RIGHT_ARROW,
          "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE, "diamond": MSO_SHAPE.DIAMOND}


def artwork(slide, part, scale):
    coords = [Pt(part[k]*scale) for k in ("x", "y", "w", "h")]
    shape = slide.shapes.add_shape(SHAPES[part["shape"]], *coords)
    shape.element.xpath("./p:nvSpPr/p:cNvPr")[0].set("descr", part["description"])
    for effect in shape.element.xpath("./p:style/a:effectRef"):
        effect.set("idx", "0")
    color = RGBColor.from_string(part["color"])
    if part["outline"]:
        shape.fill.background()
        shape.line.color.rgb = color
        shape.line.width = Pt(1.6*scale)
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = color
        shape.line.fill.background()


def presentation(master):
    if master is None:
        deck = Presentation()
        deck.slide_width, deck.slide_height = Pt(720), Pt(405)
        return deck
    with translate_failures("MASTER_UNAVAILABLE"):
        data = read_input_file(master)
    with translate_failures("INCOMPATIBLE_MASTER"):
        safe_office(data)
        deck = Presentation(BytesIO(data))
    require(abs(deck.slide_width/deck.slide_height-16/9) < .001, "INCOMPATIBLE_MASTER")
    # Remove sample pages and their relationships only from the in-memory copy.
    for slide in list(deck.slides._sldIdLst):
        deck.part.drop_rel(slide.rId)
        deck.slides._sldIdLst.remove(slide)
    return deck


def render(pages, master=None):
    deck = presentation(master)
    scale = deck.slide_width / Pt(720)
    layout = min(deck.slide_layouts, key=lambda l: len(l.placeholders))
    slides = {p.key: deck.slides.add_slide(layout) for p in pages}
    for page in pages:
        slide = slides[page.key]
        for placeholder in list(slide.placeholders):
            placeholder.element.getparent().remove(placeholder.element)
        slide.notes_slide.notes_text_frame.text = page.notes
        shapes = []
        for box in page.boxes:
            shape = draw_box(slide, box, scale)
            if box.target:
                shape.click_action.target_slide = slides[box.target]
            shapes.append(shape)
        for a, b in page.edges:
            wire = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 1, 1)
            wire.begin_connect(shapes[a], 3)
            wire.end_connect(shapes[b], 1)
            wire.line.width = Pt(2*scale)
            wire.line.color.rgb = RGBColor.from_string(page.accent)
            tip = OxmlElement("a:tailEnd")
            tip.set("type", "triangle")
            wire.line._get_or_add_ln().append(tip)
        for part in page.artwork:
            artwork(slide, part, scale)
    stream = BytesIO()
    deck.save(stream)
    return stream.getvalue()


def master_parts(deck):
    """Compare the masters, layouts, themes and embedded artwork in their relationship graph."""
    parts = {}
    pending = [master.part for master in deck.slide_masters]
    while pending:
        part = pending.pop()
        if part.partname in parts:
            continue
        links = sorted((r.rId, r.reltype, r.target_ref) for r in part.rels.values())
        parts[part.partname] = digest(part.blob), links
        pending.extend(r.target_part for r in part.rels.values() if not r.is_external)
    return parts


def check_deck(data, pages, master=None):
    with translate_failures("INVALID_LEARNING_DECK"):
        safe_office(data)
        deck = Presentation(BytesIO(data))
        expected = presentation(master)
        scale = expected.slide_width / Pt(720)
        require((deck.slide_width, deck.slide_height) == (expected.slide_width, expected.slide_height)
                and len(deck.slides) == len(pages), "SLIDE_COUNT_OR_SIZE_CHANGED")
        require(master_parts(deck) == master_parts(expected), "SLIDE_MASTER_CHANGED")
        layout = min(expected.slide_layouts, key=lambda item: len(item.placeholders))
        slides = {p.key: slide for p, slide in zip(pages, deck.slides)}
        for page in pages:
            slide = slides[page.key]
            require(slide.slide_layout.part.partname == layout.part.partname, "SLIDE_LAYOUT_CHANGED", page.key)
            require(slide.has_notes_slide and slide.notes_slide.notes_text_frame.text == page.notes,
                    "SLIDE_NOTES_CHANGED", page.key)
            shapes = list(slide.shapes)
            require(len(shapes) == len(page.boxes)+len(page.edges)+len(page.artwork), "SLIDE_SHAPE_COUNT", page.key)
            for shape, box in zip(shapes, page.boxes):
                require(shape.has_text_frame and shape.text == box.text, "SLIDE_TEXT_CHANGED", page.key)
                require((shape.left, shape.top, shape.width, shape.height)
                        == tuple(Pt(v*scale) for v in (box.x, box.y, box.w, box.h)), "SLIDE_LAYOUT_CHANGED", page.key)
                require(shape.click_action.target_slide == slides.get(box.target), "BROKEN_SLIDE_LINK", page.key)
            for wire, (a, b) in zip(shapes[len(page.boxes):], page.edges):
                for end, idx, site in (("stCxn", a, 3), ("endCxn", b, 1)):
                    nodes = wire.element.xpath(f".//a:{end}")
                    require(len(nodes) == 1 and nodes[0].get("id") == str(shapes[idx].shape_id)
                            and nodes[0].get("idx") == str(site), "DETACHED_CONNECTOR", page.key)
                require(wire.element.xpath(".//a:tailEnd[@type='triangle']")
                        and wire.begin_x == shapes[a].left + shapes[a].width
                        and wire.end_x == shapes[b].left
                        and abs(wire.begin_y - (shapes[a].top + shapes[a].height//2)) <= 1
                        and abs(wire.end_y - (shapes[b].top + shapes[b].height//2)) <= 1,
                        "DETACHED_CONNECTOR", page.key)
            for shape, part in zip(shapes[len(page.boxes)+len(page.edges):], page.artwork, strict=True):
                require(shape.auto_shape_type == SHAPES[part["shape"]]
                        and (shape.left, shape.top, shape.width, shape.height) ==
                        tuple(Pt(part[k]*scale) for k in ("x", "y", "w", "h"))
                        and shape.element.xpath("./p:nvSpPr/p:cNvPr")[0].get("descr") == part["description"],
                        "ILLUSTRATION_CHANGED", page.key)


def export(decks, index, out, check, master=None):
    files = {"index.json": index}
    if check:
        require(read_local(check, "index.json") == index, "LEARNING_INDEX_CHANGED")
    for key, pages in decks.items():
        name = key + ".pptx"
        data = read_local(check, name) if check else render(pages, master)
        check_deck(data, pages, master)
        if out:
            files[name] = data
    if out:
        write_new(out, files)
