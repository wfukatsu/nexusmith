"""Self-study manuscripts, editable files and the opt-in Slides adapter."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from pptx import Presentation

from nexusmith import learning_google as google
from nexusmith.brief import Problem
from nexusmith.cli import main
from nexusmith.learning import Page, compile_course
from nexusmith.learning_pptx import check_deck, render

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/learning-slides.ja.json"


def sample():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def cli(*args):
    stdout = io.StringIO()
    with redirect_stdout(stdout):
        status = main(["learning-slides", str(EXAMPLE), *map(str, args)])
    return status, json.loads(stdout.getvalue())


class LearningSlides(unittest.TestCase):
    def test_default_and_custom_labels(self):
        course = sample()
        del course["labels"]
        deck = compile_course(course)["orders"]
        self.assertEqual(deck[2].title, "Contents")
        self.assertIn("Chapter 1", deck[3].boxes[0].text)
        self.assertIn("Sources", deck[3].notes)
        course["labels"] = {"chapter": "Chapter"}
        with self.assertRaisesRegex(Problem, "INVALID_SLIDE_LABEL"):
            compile_course(course)

    def test_concepts_first_use_recap_quizzes_and_navigation(self):
        course = sample()
        pages = compile_course(course)["cargo"]
        keys = [p.key for p in pages]
        self.assertEqual([p.kind for p in pages[:7]],
                         ["cover", "map", "toc", "section", "overview", "concept", "concept"])
        self.assertEqual(keys[keys.index("sec_1_lesson_3")-1], "term_0")
        self.assertEqual(keys.count("term_0"), 1)
        self.assertIn("term_0", [b.target for b in pages[1].boxes])
        self.assertEqual([p.kind for p in pages[-3:]], ["summary", "quiz", "answer"])
        for i in (1, 2):
            chapter = pages[keys.index(f"sec_{i}")]
            self.assertTrue({f"sec_{i}_flow", f"sec_{i}_answer"} <= {b.target for b in chapter.boxes})
        for page in pages:
            self.assertIn(course["labels"]["sources"], page.notes)
            self.assertNotIn("https://", "".join(b.text for b in page.boxes))
            self.assertTrue(all(b.text.strip() for b in page.boxes))
            if page.kind == "quiz":
                answer = pages[keys.index(page.key)+1]
                self.assertEqual(answer.kind, "answer")
                self.assertIn(answer.key, [b.target for b in page.boxes])
                self.assertIn(page.key, [b.target for b in answer.boxes])
        practice = next(p for p in pages if p.kind == "practice")
        self.assertIn("/architect:design-aggregate --aggregate=Cargo --lang=ja", practice.notes)

    def test_paginated_maps_and_toc_links(self):
        spec = sample()
        topic = spec["topics"][1]
        topic["map"] *= 4
        topic["sections"] = [dict(topic["sections"][0], title=f"Chapter {i}") for i in range(7)]
        pages = {p.key: p for p in compile_course(spec)["orders"]}
        self.assertIn("map_1", [b.target for b in pages["map_0"].boxes])
        self.assertIn("toc_1", [b.target for b in pages["toc_0"].boxes])
        self.assertIn("sec_7", [b.target for b in pages["toc_1"].boxes])
        self.assertIn("toc_1", [b.target for b in pages["sec_7_answer"].boxes])

    def test_nested_terms_and_nearest_sources(self):
        spec = sample()
        topic = spec["topics"][1]
        topic["terms"].append(dict(topic["terms"][0], name="Limit", definition=topic["terms"][0]["name"]))
        topic["terms"][0]["definition"] = "Limit"
        section = topic["sections"][0]
        section["title"] = "Examples"
        section["refs"] = ["order"]
        section["lessons"][0]["refs"] = ["mapping"]
        section["lessons"][0]["title"] = topic["terms"][0]["name"]
        pages = compile_course(spec)["orders"]
        keys = [p.key for p in pages]
        self.assertEqual(keys[5:8], ["term_1", "term_0", "sec_1_lesson_1"])
        self.assertEqual(pages[4].boxes[-1].target, "term_1")
        self.assertNotIn("https:", pages[4].notes)
        self.assertIn("https:", pages[7].notes)
        self.assertNotIn(spec["sources"]["order"], pages[7].notes)

    def test_first_teaching_use_is_word_aware_and_independent_of_json_key_order(self):
        spec = sample()
        topic = spec["topics"][1]
        entry = {"definition": "A short label", "flow": ["A", "labels", "B"], "example": "An item label"}
        topic["terms"].extend([dict(entry, name="ID"), dict(entry, name="Unit")])
        items = topic["sections"][0]["lessons"]
        items[0].update(title="Read the GUID", point="A GUID names an item.")
        items.insert(1, {"title": "Unit", "point": "A label identifies one unit.", "example": "Read its ID."})
        keys = [page.key for page in compile_course(spec)["orders"]]
        self.assertEqual(keys[keys.index("sec_1_lesson_2")-2:keys.index("sec_1_lesson_2")],
                         ["term_2", "term_1"])
        restored = json.loads(json.dumps(spec, sort_keys=True))
        self.assertEqual(keys, [page.key for page in compile_course(restored)["orders"]])

    def test_reject_invalid_content(self):
        for code, change in [
            ("INVALID_LEARNING_INPUT", lambda t: t.update(id="../output")),
            ("DUPLICATE_TOPIC", lambda t: t.update(id="cargo")),
            ("DUPLICATE_SECTION", lambda t: t["sections"].append(t["sections"][0])),
            ("DUPLICATE_TERM", lambda t: t["terms"].append(t["terms"][0])),
            ("UNUSED_TERM", lambda t: t["terms"][0].update(name="Unused term")),
            ("INVALID_LEARNING_INPUT", lambda t: t.update(map=[["abc", "def"]])),
            ("INVALID_LEARNING_INPUT", lambda t: t.update(goal=" ")),
            ("INVALID_LEARNING_INPUT", lambda t: t["sections"][0]["lessons"][0].update(command="x")),
            ("INVALID_QUIZ_ANSWER", lambda t: t["sections"][0]["quiz"].update(answer="C")),
            ("INVALID_SLIDE_TEXT", lambda t: t.update(goal="https://example.org")),
            ("INVALID_SLIDE_TEXT", lambda t: t.update(goal="Go to page 10")),
            ("SLIDE_TEXT_TOO_LONG", lambda t: t.update(title="Test "*55+"!")),
            ("UNKNOWN_SLIDE_SOURCE", lambda t: t.update(refs=["missing"])),
            ("INVALID_FOCUS", lambda t: t["sections"][0]["lessons"][0].update(flow=["a","b","c"], focus=3)),
        ]:
            with self.subTest(code=code):
                spec = sample()
                change(spec["topics"][1])
                with self.assertRaisesRegex(Problem, code):
                    compile_course(spec)

    def test_preflight_detects_box_collisions(self):
        page = Page("test", "lesson", "Test", "Notes")
        page.add("Text", 12, 25, 80, 50, 15)
        with self.assertRaisesRegex(Problem, "OVERLAPPING_BOXES"):
            page.add("Text", 80, 70, 80, 50, 15)
        with self.assertRaisesRegex(Problem, "OUTSIDE_SLIDE"):
            page.add("Text", 701, 70, 80, 50, 15)

    def test_cli_offline_roundtrip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp, patch("nexusmith.learning_google.deliver") as external:
            out = Path(temp) / "course"
            self.assertEqual(cli("--validate")[0], 0)
            self.assertFalse(out.exists())
            status, result = cli("--out", out)
            self.assertEqual(status, 0, result)
            self.assertEqual(len(result["decks"]), 2)
            self.assertEqual({p.name for p in out.iterdir()}, {"cargo.pptx", "orders.pptx", "index.json"})
            self.assertEqual(cli("--check", out), (status, result))
            self.assertEqual(cli("--out", out)[1]["issues"][0]["code"], "DIRECTORY_NOT_EMPTY")
            (out / "index.json").write_text("{}")
            self.assertEqual(cli("--check", out)[1]["issues"][0]["code"], "LEARNING_INDEX_CHANGED")
            external.assert_not_called()

    def test_can_detect_broken_endpoints_notes_navigation_and_layout(self):
        pages = compile_course(sample())["orders"]
        data = render(pages)
        for code in ("DETACHED_CONNECTOR", "SLIDE_NOTES_CHANGED", "BROKEN_SLIDE_LINK",
                     "SLIDE_TEXT_CHANGED", "SLIDE_LAYOUT_CHANGED", "SLIDE_SHAPE_COUNT"):
            with self.subTest(code=code):
                deck = Presentation(io.BytesIO(data))
                slide = deck.slides[1]
                if code == "DETACHED_CONNECTOR":
                    slide.shapes[-1].element.xpath(".//a:endCxn")[0].set("id", "999")
                elif code == "SLIDE_NOTES_CHANGED":
                    slide.notes_slide.notes_text_frame.text = "changed"
                elif code == "BROKEN_SLIDE_LINK":
                    deck.slides[0].shapes[-1].click_action.target_slide = deck.slides[1]
                elif code == "SLIDE_TEXT_CHANGED":
                    slide.shapes[0].text = "Sources"
                elif code == "SLIDE_LAYOUT_CHANGED":
                    slide.shapes[0].left += 100
                else:
                    slide.shapes.add_textbox(0, 0, 100, 100)
                stream = io.BytesIO()
                deck.save(stream)
                with self.assertRaisesRegex(Problem, code):
                    check_deck(stream.getvalue(), pages)


TEMPLATE = {
    "presentationId": "master",
    "roles": {"COVER": "cover", "SECTION": "section", "CONTENT": "content"},
    "layouts": {k: {"layoutId": k+"-layout"} for k in ("cover", "section", "content")},
    "style": {"fonts": {"default": "Test"}, "roles": {"info": "#0074C0"}},
}


class GoogleDelivery(unittest.TestCase):
    def test_preflight_does_not_authenticate_or_publish(self):
        pages = [asdict(p) for p in compile_course(sample())["orders"]]
        with patch.object(google, "services") as auth:
            google.preflight(pages, TEMPLATE)
            auth.assert_not_called()
        with self.assertRaisesRegex(ValueError, "new copy"):
            google.populate(Mock(), "master", pages, TEMPLATE)

    def test_one_folder_one_copy_per_topic_no_master_updates(self):
        decks = {k: [asdict(p) for p in pages] for k, pages in compile_course(sample()).items()}
        drive, slides = Mock(), Mock()
        files = drive.files.return_value
        files.list.return_value.execute.return_value = {"files": []}
        objects = {"master": {"mimeType": google.SLIDES, "version": "1", "capabilities": {"canCopy": True}}}
        def create(**kwargs):
            item = kwargs["body"].copy()
            oid = {"course": "new", "cargo": "one", "orders": "two"}[item["name"]]
            item.setdefault("mimeType", google.SLIDES)
            objects[oid] = dict(item, id=oid)
            return Mock(execute=lambda: {"id": oid})
        files.create.side_effect = files.copy.side_effect = create
        files.get.side_effect = lambda **kw: Mock(execute=lambda: objects[kw["fileId"]])
        with patch.object(google, "populate") as populate, tempfile.TemporaryDirectory() as temp:
            receipt = google.Receipt(Path(temp)/"state.json", {})
            receipt.state["master_version"] = "1"
            result = google.publish({"parent": "parent", "decks": decks}, TEMPLATE, slides, drive, receipt)
        self.assertEqual(len(result["presentations"]), 2)
        self.assertEqual(files.create.call_count, 1)
        self.assertEqual([c.args[1] for c in populate.call_args_list], ["one", "two"])
        for call in files.copy.call_args_list:
            self.assertEqual(call.kwargs["fileId"], "master")
            self.assertEqual(call.kwargs["body"]["parents"], ["new"])

    def test_google_drawing_roundtrip_with_native_links_and_wires(self):
        page = asdict(compile_course(sample())["orders"][1])
        requests = list(google.drawing(page, TEMPLATE))
        self.assertNotIn("https://", json.dumps(requests))
        self.assertEqual(google.layout(page, TEMPLATE), "content-layout")
        shapes = {}
        for request in requests:
            op, item = next(iter(request.items()))
            oid = item["objectId"]
            if op == "insertText":
                shapes[oid] = make_shape(oid, item["text"])
            if op == "updateTextStyle":
                google.text_runs(shapes[oid])[0]["style"] = item["style"]
            if op == "updateLineProperties":
                shapes[oid] = {"objectId": oid, "line": {"lineProperties": item["lineProperties"]}}
        notes = {"notesProperties": {"speakerNotesObjectId": "speaker"},
                 "pageElements": [make_shape("speaker", page["notes"])]}
        slide = {"objectId": "learn_map_0", "pageElements": list(shapes.values()),
                 "slideProperties": {"layoutObjectId": "content-layout", "notesPage": notes}}
        google.readback([page], [slide], TEMPLATE)
        bad = deepcopy(slide)
        bad["pageElements"][-1]["line"]["lineProperties"]["endConnection"]["connectionSiteIndex"] = 2
        with self.assertRaisesRegex(ValueError, "detached"):
            google.readback([page], [bad], TEMPLATE)
        api = Mock()
        api.batchUpdate.return_value.execute.return_value = {"writeControl": {"requiredRevisionId": "r2"}}
        api.get.return_value.execute.side_effect = [
            {"revisionId": "before", "layouts": [{"objectId": "content-layout"}],
             "slides": [{"objectId": "example"}]},
            {"revisionId": "r2", "slides": [{**slide, "pageElements": [{"objectId": "placeholder"}]}]},
            {"revisionId": "r2", "slides": [slide]},
        ]
        google.populate(api, "copy", [page], TEMPLATE)
        calls = api.batchUpdate.call_args_list
        self.assertTrue(all(c.kwargs["presentationId"] == "copy" for c in calls))
        self.assertEqual(calls[0].kwargs["body"]["requests"][-1], {"deleteObject": {"objectId": "example"}})
        draw = calls[1].kwargs["body"]["requests"]
        self.assertEqual(draw[0], {"deleteObject": {"objectId": "placeholder"}})
        self.assertEqual(draw[-1]["insertText"], {"objectId": "speaker", "text": page["notes"]})


def make_shape(oid, text):
    run = {"textRun": {"content": text+"\n"}}
    return {"objectId": oid, "shape": {"text": {"textElements": [run]}}}
