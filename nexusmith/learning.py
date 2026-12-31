"""Compile one course into named, navigable slide scenes for both renderers."""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .brief import decode, digest, encoded, require
from .workspace import read_input_file, read_local

INK, NAVY, BLUE, TEAL = "0F172A", "004266", "006DAE", "00685E"
PALE, MINT, WHITE = "E6F1F9", "DCF3EC", "FFFFFF"
REFERENCE = re.compile(r"https?://|www\.|\b(?:see|to)\s+(?:page|p\.?)\s*\d+", re.IGNORECASE)
LABELS = {
    "sources": "Sources",
    "page": "page",
    "cover": "SELF STUDY",
    "start": "Start with the map",
    "contents": "Open contents",
    "map": "Map",
    "map_hint": "Follow the arrows from left to right.",
    "more_map": "Continue map",
    "toc_title": "Contents",
    "toc_hint": "Choose a chapter to see its goal and scope.",
    "back_map": "Back to map",
    "more_toc": "More chapters",
    "chapter": "Chapter {n}",
    "toc": "Index",
    "intro": "Chapter",
    "question": "Reflect",
    "example": "Example",
    "before": "Before",
    "command": "Command",
    "prompt": "Prompt",
    "check": "Check",
    "quiz": "Quiz",
    "reveal": "Show the answer",
    "answer": "Answer explained",
    "correct": "Key",
    "retry": "Try again",
    "review": "Review diagram",
    "term": "What is {term}?",
    "first": "Start with the chapter map",
    "last": "Finish with the quiz answer",
    "back_toc": "Back to contents",
    "overview": "Chapter map",
    "first_topic": "First topic",
    "summary": "Summary",
    "start_quiz": "Take the quiz",
    "next": "Next",
    "finish": "Finish and return to map",
    "apply": "Try it",
    "solution": "Model answer",
}


def configure(commands):
    cmd = commands.add_parser("learning-slides", help="Build illustrated, self-study slide decks")
    cmd.add_argument("input", type=Path, help="Course manuscript JSON")
    mode = cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="New private directory for editable PowerPoint decks")
    mode.add_argument("--check", type=Path, help="Verify existing files against the manuscript")
    mode.add_argument("--validate", action="store_true", help="Check content and layout without writing")
    mode.add_argument("--google", metavar="PARENT_ID", help="Create a new Google Drive folder under this parent")
    mode.add_argument("--intake", type=Path, help="Save preferences and list the remaining questions")
    mode.add_argument("--course", type=Path, help="Render a private course draft for review")
    mode.add_argument("--finalize", type=Path, help="Verify every review and release the selected outputs")
    mode.add_argument("--review-status", type=Path, help="Check coverage without publishing")
    cmd.add_argument("--settings", type=Path, help="Saved intake decisions for a course draft")
    cmd.add_argument("--reuse", type=Path, help="Explicitly reuse a previous intake")
    cmd.add_argument("--master", type=Path, help="Local widescreen PPTX master")
    cmd.add_argument("--exercises", type=Path, help="Directory of selected English-named exercise ZIPs")
    cmd.add_argument("--google-master", help="Reviewed master ID or bundled for native Slides only")
    cmd.add_argument("--receipt", type=Path, help="Private Google delivery checkpoint")
    cmd.add_argument("--revise-from", type=Path, help="Verify the previous Google edition and retain it for recovery")
    cmd.add_argument("--upload-from", type=Path, help="Finalized course required for all Google deliveries")
    cmd.set_defaults(handler=run)


def width(char):
    if unicodedata.east_asian_width(char) in "WF":
        return 1
    return 0.9 if char in "MW@%" else 0.64


# Japanese line breaking classes. Small kana and grammatical particles should stay
# with the preceding word. A quantity and its counter are one reading unit.
SMALL_KANA = "\u3041\u3043\u3045\u3047\u3049\u3063\u3083\u3085\u3087\u30fc"
PARTICLES = "\u3067\u3068\u306b\u3092\u304c\u306e\u306f\u3082\u3078"
COUNTERS = "\u4ef6\u500b\u679a\u5186\u65e5\u6708"


def wrap(text, units):
    """Keep Japanese punctuation and Latin words on the appropriate side of a break."""
    tokens = re.findall(r"[a-zA-Z0-9_-]+|.", text)
    lines = []
    while tokens:
        used, options = 0, []
        for i, word in enumerate(tokens):
            used += sum(map(width, word))
            if used > units:
                break
            if i+1 == len(tokens):
                return [*lines, "".join(tokens)]
            after = tokens[i+1]
            if after in "、。」』）！？,.!?" + SMALL_KANA or word in "（「『":
                continue
            cost = 0 if word in " 、。！？" else 2 if word in PARTICLES + "\u304b\u3089\u3066" else 7
            if after in PARTICLES or (word.isdigit() and after in COUNTERS):
                cost += 6
            options.append((units-used+cost, i+1))
        if not options:
            return []
        split = min(options)[1]
        lines.append("".join(tokens[:split]).rstrip())
        tokens = tokens[split:]
        while tokens and tokens[0].isspace():
            tokens.pop(0)
    return lines


@dataclass
class Box:
    text: str
    x: int
    y: int
    w: int
    h: int
    size: int
    color: str
    fill: str | None
    bold: bool
    center: bool
    target: str | None


@dataclass
class Page:
    key: str
    kind: str
    title: str
    notes: str
    boxes: list[Box] = field(default_factory=list)
    edges: list[tuple[int, int]] = field(default_factory=list)
    artwork: list[dict] = field(default_factory=list)
    accent: str = BLUE
    application: dict | None = None
    next_topic: str | None = None

    def illustrate(self, scene, palette, style):
        parts = scene.get("parts") if scene["scene"] == "custom" else asset("illustrations", scene["scene"])
        require(parts and ("parts" in scene) == (scene["scene"] == "custom"), "INVALID_ILLUSTRATION", self.key)
        for shape, x, y, w, h, role in parts:
            require(x+w <= 190 and y+h <= 90, "OUTSIDE_ILLUSTRATION", self.key)
            self.artwork.append({"shape": shape, "x": 36+x, "y": 224+y, "w": w, "h": h, "color": palette[role],
                                     "outline": style == "outline", "description": scene["description"]})

    def add(self, text, x, y, w, h, size, color=INK, fill=None, *, bold=False, center=False, target=None):
        require(text.strip() and not REFERENCE.search(text), "INVALID_SLIDE_TEXT", self.key)
        require(0 <= x < x+w <= 720 and 0 <= y < y+h <= 370, "OUTSIDE_SLIDE", self.key)
        for box in self.boxes:
            require(x+w <= box.x or box.x+box.w <= x or y+h <= box.y or box.y+box.h <= y,
                    "OVERLAPPING_BOXES", self.key)
        for pts in range(size, min(size, 13)-1, -1):
            lines = wrap(text, (w - 12) / (pts * 1.04))
            if lines and len(lines) * pts * 1.32 <= h - 2:
                self.boxes.append(Box("\n".join(lines), x, y, w, h, pts, color, fill, bold, center, target))
                return len(self.boxes)-1
        require(False, "SLIDE_TEXT_TOO_LONG", f"{self.key}.boxes[{len(self.boxes)}]")

    def flow(self, row, y, terms, focus=None):
        count = (len(row)+1)//2
        require(focus is None or focus <= count, "INVALID_FOCUS", self.key)
        w, gap = (146, 105) if count == 3 else (235, 178)
        previous = None
        for i, node in enumerate(row[::2]):
            x = 36 + i*(w+gap)
            active = focus == i+1
            color, fill = (WHITE, NAVY) if active else (TEAL, MINT) if i == count-1 else (NAVY, PALE)
            index = self.add(node, x, y, w, 58, 17, color, fill, bold=True, center=True, target=terms.get(node))
            if previous is not None:
                self.add(row[2*i-1], x-gap, y-1, gap, 26, 13, NAVY, center=True)
                self.edges.append((previous, index))
            previous = index


READING_ORDER = {k: i for i, k in enumerate((
    "title", "goal", "name", "definition", "point", "flow", "branches", "illustration",
    "example", "before", "command", "prompt", "check", "question", "choices", "answer",
    "why", "solution", "quiz",
))}


def term_position(text, name):
    """Match Latin terms as words, including when surrounded by Japanese text."""
    left = r"(?<![A-Za-z0-9_])" if name[0].isascii() and name[0].isalnum() else ""
    right = r"(?![A-Za-z0-9_])" if name[-1].isascii() and name[-1].isalnum() else ""
    hit = re.search(left+re.escape(name)+right, text)
    return hit.start() if hit else None


def strings(item):
    if isinstance(item, dict):
        # JSON object key order can change when the manuscript is saved and reopened.
        for k in sorted(item, key=lambda key: (READING_ORDER.get(key, len(READING_ORDER)), key)):
            if k not in ("refs", "parts", "scene"):
                yield from strings(item[k])
    elif isinstance(item, list):
        for obj in item:
            yield from strings(obj)
    elif isinstance(item, str):
        yield item


def chunks(values, size):
    for i in range(0, len(values), size):
        yield i // size, values[i:i+size]


def asset(group, name):
    """Resolve bundled data in an installed wheel or in a source checkout."""
    root = Path(__file__).resolve().parent / "learning_assets"
    if not root.is_dir():
        root = root.parent.parent / "skills" / "learning-slides"
    return decode(read_local(root / "assets" / group, name + ".json"))


class Deck:
    def __init__(self, topic, sources, labels, palette, style):
        self.palette, self.style = palette, style
        self.labels = labels
        self.topic, self.sources = topic, sources
        self.pages = []
        self.terms = {term["name"]: term for term in topic["terms"]}
        self.targets = {name: f"term_{i}" for i, name in enumerate(self.terms)}
        self.seen = set()
        require(len(self.terms) == len(topic["terms"]), "DUPLICATE_TERM", topic["id"])
        self.sections = topic["sections"]
        require(len({s["title"] for s in self.sections}) == len(self.sections),
                "DUPLICATE_SECTION", topic["id"])

    def page(self, key, kind, title, refs, *, notes=""):
        require(all(ref in self.sources for ref in refs), "UNKNOWN_SLIDE_SOURCE", key)
        citations = "\n".join(self.sources[ref] for ref in refs)
        page = Page(key, kind, title, f"{notes}\n\n{self.labels['sources']}\n{citations}".strip())
        self.pages.append(page)
        if kind in ("map", "toc"):
            page.add(title, 36, 3, 648, 33, 20, INK, bold=True)
        return page

    def opening(self):
        t = self.topic
        page = self.page("cover", "cover", t["title"], t["refs"])
        page.add(self.labels["cover"], 49, 63, 480, 25, 13, BLUE, bold=True)
        page.add(t["title"], 49, 101, 560, 85, 28, NAVY, bold=True)
        page.add(t["goal"], 49, 194, 580, 66, 17)
        page.add(self.labels["start"], 49, 291, 180, 38, 14, WHITE, NAVY, center=True, target="map_0")
        page.add(self.labels["contents"], 241, 291, 157, 38, 14, BLUE, PALE, center=True, target="toc_0")
        for i, rows in chunks(t["map"], 3):
            page = self.page(f"map_{i}", "map", self.labels["map"]+"　" + t["title"], t["refs"])
            page.add(self.labels["map_hint"], 36, 39, 648, 23, 13, NAVY)
            for j, row in enumerate(rows):
                page.flow(row, 170 + (2*j-len(rows)+1)*43, self.targets)
            page.add(self.labels["contents"], 36, 335, 155, 30, 13, BLUE, target="toc_0")
            if (i+1)*3 < len(t["map"]):
                page.add(self.labels["more_map"], 491, 335, 193, 30, 13, BLUE, center=True, target=f"map_{i+1}")
        for i, sections in chunks(self.sections, 5):
            page = self.page(f"toc_{i}", "toc", self.labels["toc_title"], t["refs"])
            page.add(self.labels["toc_hint"], 36, 39, 648, 24, 13, NAVY)
            for j, section in enumerate(sections):
                number = i*5+j+1
                page.add(f"{number:02}　　{section['title']}", 36, 80+50*j, 648, 42, 17,
                         NAVY, PALE, bold=True, target=f"sec_{number}")
            page.add(self.labels["back_map"], 36, 335, 180, 30, 13, BLUE, target="map_0")
            if (i+1)*5 < len(self.sections):
                page.add(self.labels["more_toc"], 491, 335, 193, 30, 13, BLUE, center=True, target=f"toc_{i+1}")

    def body(self, key, kind, title, refs, *, notes=""):
        p = self.page(key, kind, title, refs, notes=notes)
        heading = self.labels["chapter"].replace("{n}", str(self.number))+"　"+self.section["title"]
        p.add(heading, 36, 3, 648, 23, 13, BLUE, bold=True)
        p.add(title, 36, 27, 648, 37, 20, INK, bold=True)
        return p

    def explain(self, key, kind, title, point, row, detail, refs, focus=None, scene=None, branches=None):
        p = self.body(key, kind, title, refs)
        p.add(point, 36, 68, 648, 66, 18, NAVY, bold=True)
        if branches:
            require(not scene and not focus and branches[0][0] == branches[1][0]
                    and branches[0] != branches[1], "INVALID_BRANCHES", key)
            for i, branch in enumerate(branches):
                p.flow(branch, 146 + 70*i, self.targets)
        else:
            p.flow(row, 152, self.targets, focus)
        label = self.labels["question"] if kind == "concept" else self.labels["example"]
        if scene:
            p.illustrate(scene, self.palette, self.style)
        x = 238 if scene else 36
        y, h = (284, 80) if branches else (224, 103)
        p.add(label, x, y, 84, h, 13, WHITE, TEAL, bold=True, center=True)
        p.add(detail, x+84, y, 600-x, h, 16, INK, MINT)

    def practice(self, key, lesson, refs):
        notes = "\n\n".join(lesson[k] for k in ("before", "command", "prompt", "check"))
        p = self.body(key, "practice", lesson["title"], refs, notes=notes)
        for field_name, y, h, color, fill in (
            ("before", 70, 46, NAVY, PALE),
            ("command", 122, 52, WHITE, NAVY),
            ("prompt", 180, 80, INK, PALE),
            ("check", 266, 62, TEAL, MINT),
        ):
            p.add(self.labels[field_name], 36, y, 102, h, 14, NAVY, bold=True)
            p.add(lesson[field_name], 138, y, 546, h, 14 if field_name == "command" else 15, color, fill)

    def quiz(self, key, title, quiz, refs, back, application=None):
        choices = quiz["choices"]
        index = "ABC".index(quiz["answer"])
        require(index < len(choices), "INVALID_QUIZ_ANSWER", key)
        require(quiz.get("expected", choices[index]) == choices[index], "QUIZ_KEY_MISMATCH", key)
        p = self.body(key+"_quiz", "quiz", self.labels["quiz"]+"　" + title, refs)
        p.add(quiz["question"], 36, 68, 648, 73, 18, NAVY, bold=True)
        for i, choice in enumerate(choices):
            p.add("ABC"[i]+"　"+choice, 36, 148+61*i, 648, 54, 16, NAVY, PALE, target=key+"_answer")
        p.add(self.labels["reveal"], 459, 338, 225, 27, 13, BLUE, center=True, target=key+"_answer")
        notes = ""
        if application:
            notes = self.labels["apply"]+"\n"+application["question"]+"\n\n"+self.labels["solution"]+"\n"+application["solution"]
        p = self.body(key+"_answer", "answer", self.labels["answer"]+"　" + title, refs, notes=notes)
        p.application = application
        p.add(self.labels["correct"]+"　"+quiz["answer"], 36, 77, 108, 69, 17, WHITE, TEAL, bold=True, center=True)
        p.add(choices[index], 144, 77, 540, 69, 18, TEAL, MINT, bold=True)
        p.add(quiz["why"], 36, 151, 648, 61 if application else 103, 18, INK)
        if application:
            p.add(self.labels["apply"], 36, 215, 99, 57, 13, WHITE, NAVY, center=True)
            p.add(application["question"], 135, 215, 549, 57, 15, NAVY, PALE)
        p.add(self.labels["retry"], 36, 279, 206, 39, 14, BLUE, PALE, center=True, target=key+"_quiz")
        p.add(self.labels["review"], 252, 279, 206, 39, 14, BLUE, PALE, center=True, target=back)
        return p

    def introduce(self, item):
        # The map and contents preview the vocabulary. Insert definitions before the
        # first teaching scene and expand dependencies once, including mutual references.
        for text in strings(item):
            hits = sorted((pos, -len(name), name) for name in self.terms
                          if name not in self.seen and (pos := term_position(text, name)) is not None)
            for _, _, name in hits:
                if name in self.seen:
                    continue
                self.seen.add(name)
                term, key = self.terms[name], self.targets[name]
                self.introduce(term)
                refs = term.get("refs", self.topic["refs"])
                self.explain(key, "term", self.labels["term"].replace("{term}", name), term["definition"], term["flow"],
                             term["example"], refs, scene=term.get("illustration"))
                if "quiz" in term:
                    self.quiz(key, name, term["quiz"], refs, key)

    def chapter(self, i, section):
        self.section, self.number, self.start = section, i, f"sec_{i}"
        key, title = self.start, section["title"]
        refs = section.get("refs", self.topic["refs"])
        p = self.page(key, "section", title, refs)
        p.add(self.labels["chapter"].replace("{n}", str(i)), 43, 42, 196, 40, 19, WHITE, NAVY, bold=True, center=True)
        p.add(title, 43, 91, 630, 76, 25, NAVY, bold=True)
        p.add(section["goal"], 43, 171, 630, 70, 17)
        p.add(self.labels["first"], 43, 260, 308, 55, 15, BLUE, PALE, target=key+"_flow")
        p.add(self.labels["last"], 361, 260, 312, 55, 15, TEAL, MINT, target=key+"_answer")
        p = self.body(key+"_flow", "overview", self.labels["overview"], refs)
        p.add(section["goal"], 36, 73, 648, 67, 18, NAVY, bold=True)
        p.flow(section["flow"], 161, self.targets)
        first = len(self.pages)
        self.introduce([title, section["goal"], section["flow"]])
        for j, lesson in enumerate(section["lessons"], 1):
            self.introduce(lesson)
            lesson_key, sources = f"{key}_lesson_{j}", lesson.get("refs", refs)
            if "command" in lesson:
                require(not {"branches", "illustration"}.intersection(lesson), "INVALID_PRACTICE", lesson_key)
                self.practice(lesson_key, lesson, sources)
            else:
                kind = "concept" if "question" in lesson else "lesson"
                self.explain(lesson_key, kind, lesson["title"], lesson["point"],
                             lesson.get("flow", section["flow"]), lesson.get("question") or lesson["example"],
                             sources, lesson.get("focus"), lesson.get("illustration"), lesson.get("branches"))
        p.add(self.labels["first_topic"]+"　"+self.pages[first].title, 36, 250, 648, 66, 16, NAVY, PALE,
              target=self.pages[first].key)
        self.introduce([section["summary"], section["quiz"], section.get("application")])
        p = self.body(key+"_summary", "summary", self.labels["summary"]+"　" + title, refs)
        p.add(section["summary"], 36, 73, 648, 82, 18, NAVY, bold=True)
        p.flow(section["flow"], 176, self.targets)
        p.add(self.labels["start_quiz"], 36, 266, 275, 48, 15, WHITE, NAVY, center=True, target=key+"_quiz")
        p = self.quiz(key, title, section["quiz"], refs, key+"_flow", section.get("application"))
        if i < len(self.sections):
            p.add(self.labels["next"]+"　"+self.sections[i]["title"], 282, 338, 402, 27, 13, BLUE, target=f"sec_{i+1}")
        else:
            if i > 5:
                p.add(self.labels["back_toc"], 36, 338, 295, 27, 13, BLUE, target=f"toc_{(i-1)//5}")
            p.add(self.labels["finish"], 393, 338, 291, 27, 13, BLUE, target="map_0")

    def build(self):
        self.opening()
        for i, section in enumerate(self.sections, 1):
            self.chapter(i, section)
        require(self.seen == self.terms.keys(), "UNUSED_TERM", self.topic["id"])
        keys = {p.key for p in self.pages}
        require(len(keys) == len(self.pages) and all(b.target in keys for p in self.pages
                for b in p.boxes if b.target), "BROKEN_SLIDE_LINK", self.topic["id"])
        colors = {v: self.palette[k] for k, v in asset("themes", "ocean").items()}
        for page in self.pages:
            page.accent = self.palette["blue"]
            for box in page.boxes:
                box.color = colors[box.color]
                if box.fill:
                    box.fill = colors[box.fill]
        return self.pages


def compile_course(spec):
    from jsonschema import Draft202012Validator

    schema = json.loads(Path(__file__).with_name("learning.schema.json").read_text(encoding="utf-8"))
    error = next(Draft202012Validator(schema).iter_errors(spec), None)
    if error:
        require(False, "INVALID_LEARNING_INPUT", error.json_path)
    for text in strings(spec):
        require(text == text.strip() and all(c.isprintable() or c == "　" for c in text),
                "INVALID_LEARNING_TEXT")
    require(spec.get("labels", {}).keys() <= LABELS.keys(), "UNKNOWN_SLIDE_LABEL")
    labels = {**LABELS, **spec.get("labels", {})}
    require("{n}" in labels["chapter"] and "{term}" in labels["term"], "INVALID_SLIDE_LABEL")
    page_ref = re.compile(r"\d+\s*" + re.escape(labels["page"]), re.IGNORECASE)
    decks = {}
    palette = asset("themes", spec.get("theme", "ocean"))
    for topic in spec["topics"]:
        require(topic["id"] not in decks, "DUPLICATE_TOPIC", topic["id"])
        for text in strings(topic):
            require(labels["sources"] not in text and not page_ref.search(text),
                    "INVALID_SLIDE_TEXT", topic["id"])
        for term in spec.get("vocabulary", []):
            if any(term_position(text, term) is not None for text in strings(topic["sections"])):
                require(any(t["name"] == term for t in topic["terms"]), "UNDEFINED_TERM", topic["id"])
        decks[topic["id"]] = Deck(topic, spec["sources"], labels, palette, spec.get("illustration_style", "flat")).build()
    for topic in spec["topics"]:
        if "next_topic" in topic:
            nxt = topic["next_topic"]
            require(nxt in decks and nxt != topic["id"], "UNKNOWN_NEXT_TOPIC", topic["id"])
            last = decks[topic["id"]][-1]
            last.next_topic = nxt
            last.add(decks[nxt][0].title, 461, 279, 223, 39, 14, palette["blue"], palette["pale"], center=True)
    return decks


def run(args):
    from .learning_workflow import intake, workflow

    spec = decode(read_input_file(args.input, 2_000_000))
    require(args.google is not None or not any((args.receipt, args.google_master, args.upload_from,
                                               args.revise_from)), "INVALID_GOOGLE_OPTIONS")
    require(args.course or not (args.settings or args.exercises), "INVALID_COURSE_OPTIONS")
    require(not args.master or args.course or args.out or args.check or args.validate, "INVALID_MASTER_OPTIONS")
    if args.master and args.validate:
        from .learning_pptx import presentation

        presentation(args.master)
    if args.intake:
        return intake(spec, args.intake, args.reuse)
    require(not args.reuse, "REUSE_REQUIRES_INTAKE")
    decks = compile_course(spec)
    summary = {"title": spec["title"], "input_digest": digest(spec),
               "decks": [{"id": k, "title": pages[0].title, "slides": len(pages)} for k, pages in decks.items()]}
    if args.course or args.finalize or args.review_status:
        return workflow(args, spec, decks, summary)
    if args.google is not None:
        from .learning_google import deliver

        summary.update(deliver(args, decks, summary))
    elif not args.validate:
        from .learning_pptx import export

        export(decks, encoded(summary), args.out, args.check, args.master)
    return {"status": "ok", **summary}
