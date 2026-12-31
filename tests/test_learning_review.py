"""Regress intake, review completeness, presentation quality and actual resume semantics."""

import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import Mock, patch

from nexusmith import learning_google as google
from nexusmith.brief import Problem, digest
from nexusmith.learning import compile_course, wrap
from nexusmith.learning_review import PERSPECTIVES, coverage, templates
from nexusmith.learning_workflow import DEFAULTS, drive_parent, intake, settings
from tests.test_learning_slides import TEMPLATE, cli, sample


def large_course():
    topics = []
    for name, size in zip(("one", "two", "three", "four", "five"), (186, 220, 217, 227, 309), strict=True):
        flow = ["Request", "validate", "Decision"]
        lessons = [{"title": f"Inspect request {i}", "point": f"Compare case {i} against the limit.",
                    "example": f"Request {i} has a quantity of 2."} for i in range(size-8)]
        section = {"title": "Apply the limit", "goal": "Check quantities", "flow": flow,
                   "lessons": lessons, "summary": "Allow at most two items.",
                   "application": {"question": "What happens for four?", "solution": "Reject it."},
                   "quiz": {"question": "Allow three?", "choices": ["Yes", "No"], "answer": "B",
                            "expected": "No", "why": "Three exceeds two."}}
        topics.append({"id": name, "title": "Requests "+name, "goal": section["goal"], "terms": [],
                       "map": [flow], "refs": ["case"], "sections": [section]})
    return {"format": "nexusmith/learning-slides@1", "title": "Scale fixture",
            "sources": {"case": "Synthetic example"}, "topics": topics}


class CourseReview(unittest.TestCase):
    def test_partial_complete_delegation_and_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(set(intake({}, root/"empty")["missing"]), set(DEFAULTS))
            self.assertEqual(intake({"master": "pptx"}, root/"partial")["status"], "needs_input")
            with self.assertRaisesRegex(Problem, "INCOMPLETE_INTAKE"):
                settings(root/"partial")
            rest = {k: "auto" for k in DEFAULTS if k != "master"}
            done = intake(rest, root/"done", root/"partial")
            self.assertEqual(done["missing"], [])
            self.assertNotIn("master", done["delegated"])
            self.assertEqual(settings(root/"done")["resolved"]["master"], "pptx")
            self.assertEqual(intake(DEFAULTS, root/"explicit")["delegated"], [])
            self.assertEqual(intake({}, root/"reuse", root/"explicit")["missing"], [])
            with self.assertRaisesRegex(Problem, "INVALID_PREFERENCE"):
                intake({"design": " "}, root/"no")
            for formats in (["zip"], ["zip", "google"], [{}]):
                with self.assertRaisesRegex(Problem, "INVALID_FORMATS"):
                    intake({"formats": formats}, root/"invalid")

    def test_invalid_saved_settings_and_incomplete_drive_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for field in ("illustration", "master"):
                with self.assertRaisesRegex(Problem, "INVALID_PREFERENCE"):
                    intake({**DEFAULTS, field: "unknown"}, root/"bad")
            selected = {**DEFAULTS, "formats": ["google"], "master": "google"}
            with self.assertRaisesRegex(Problem, "DRIVE_PARENT_REQUIRED"):
                intake(selected, root/"local")
            selected["destination"] = "https://drive.google.com/drive/u/0/folders/parent?usp=drive_link"
            self.assertEqual(drive_parent(selected["destination"]), "parent")
            self.assertEqual(intake(selected, root/"selection")["missing"], ["google_master_id"])
            intake({"google_master_id": "original"}, root/"saved", root/"selection")
            state = settings(root/"saved")
            self.assertEqual(state["resolved"]["google_master_id"], "original")
            state["resolved"]["destination"] = "elsewhere"
            (root/"saved/intake.json").write_text(json.dumps(state))
            with self.assertRaisesRegex(Problem, "INTAKE_CHANGED"):
                settings(root/"saved")

    def test_entire_current_revision_including_unchanged_pages(self):
        spec = large_course()
        decks = compile_course(spec)
        self.assertEqual([len(x) for x in decks.values()], [186, 220, 217, 227, 309])
        pages = {k+"/"+p.key: {"issues": []} for k, group in decks.items() for p in group}
        version = digest(spec)
        rows = [json.loads(line) for role in PERSPECTIVES
                for line in templates(pages, version, role).splitlines()]
        self.assertEqual(coverage(pages, version, rows)["remaining"], 3477)
        for row in rows:
            row.update(decision="pass", evidence="Synthetic coverage fixture "+row["page"])
        self.assertTrue(coverage(pages, version, rows)["complete"])
        self.assertEqual(coverage(pages, version, rows[:-1])["missing"], 1)
        for code, bad in [("DUPLICATE_REVIEW", [*rows, rows[0]]),
                          ("STALE_REVIEW", [dict(rows[0], revision="earlier")])]:
            with self.assertRaisesRegex(Problem, code):
                coverage(pages, version, bad)
        rows[0].update(finding="Old example", fix="")
        self.assertFalse(coverage(pages, version, rows)["complete"])
        rows[0].update(fix="Replaced", decision="blocked")
        self.assertFalse(coverage(pages, version, rows)["complete"])
        rows[0]["decision"] = "pass"
        pages[rows[0]["page"]]["issues"] = ["TEXT_OVERFLOW"]
        self.assertFalse(coverage(pages, version, rows)["complete"])

    def test_glossary_answer_check_illustrations_and_branching(self):
        spec = sample()
        section = spec["topics"][0]["sections"][0]
        spec["vocabulary"] = [section["title"]]
        with self.assertRaisesRegex(Problem, "UNDEFINED_TERM"):
            compile_course(spec)
        del spec["vocabulary"]
        section["quiz"]["expected"] = "Incorrect key"
        with self.assertRaisesRegex(Problem, "QUIZ_KEY_MISMATCH"):
            compile_course(spec)
        del section["quiz"]["expected"]
        spec.update(theme="plum", illustration_style="outline")
        lesson = section["lessons"][1]
        lesson["branches"] = [["A", "accept", "B"], ["A", "reject", "C"]]
        pages = compile_course(spec)["cargo"]
        self.assertEqual(len(pages[6].edges), 2)
        self.assertTrue(pages[5].artwork[0]["outline"])
        self.assertLess(pages[5].boxes[0].y, pages[5].boxes[1].y)
        self.assertNotIn("toc_0", [b.target for b in pages[5].boxes])
        self.assertNotEqual(pages[5].accent, "006DAE")
        lesson["branches"][1][0] = "X"
        with self.assertRaisesRegex(Problem, "INVALID_BRANCHES"):
            compile_course(spec)
        hint = sample()["labels"]["map_hint"]
        first = hint.split("、")[0]+"、"
        self.assertEqual(wrap(hint, len(first)+2)[0], first)

    def test_no_google_contact_without_reviewed_production_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(google, "services") as services:
            path = Path(tmp)/"receipt.json"
            args = "--google", "parent", "--google-master", "bundled", "--receipt", path
            for extra in [(), ("--upload-from", tmp)]:
                self.assertEqual(cli(*args, *extra)[1]["issues"][0]["code"], "FINALIZED_COURSE_REQUIRED")
            services.assert_not_called()
            self.assertFalse(path.exists())

    @patch("nexusmith.learning_workflow.verified_delivery", return_value={})
    def test_google_authentication_master_and_recovery(self, verified):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"receipt.json"
            with patch.object(google, "services", side_effect=Problem("GOOGLE_AUTHENTICATION_FAILED")):
                result = cli("--google", "parent", "--google-master", "master", "--receipt", path,
                             "--upload-from", tmp)[1]
                verified.assert_called_once()
                self.assertEqual(result["issues"][0]["code"], "GOOGLE_AUTHENTICATION_FAILED")
                self.assertFalse(path.exists())
            files = Mock()
            files.list.return_value.execute.return_value = {"files": []}
            receipt = google.Receipt(path, {"id": "a"})
            def interrupted(**kwargs):
                files.get.return_value.execute.return_value = {**kwargs["body"], "id": "created"}
                files.list.return_value.execute.return_value = {"files": [{"id": "created"}]}
                raise TimeoutError
            files.create.side_effect = interrupted
            args = files, "parent", "folder", "course", google.FOLDER
            with self.assertRaises(TimeoutError):
                receipt.object(*args)
            resumed = google.Receipt(path, {"id": "a"})
            self.assertEqual(resumed.object(*args)["id"], "created")
            self.assertEqual(files.create.call_count, 1)
            files.get.return_value.execute.return_value["parents"] = ["moved"]
            with self.assertRaisesRegex(Problem, "DELIVERY_TARGET_CHANGED"):
                resumed.object(*args)
            with self.assertRaisesRegex(Problem, "DELIVERY_REQUEST_CHANGED"):
                google.Receipt(path, {"id": "b"})

    @patch("nexusmith.learning_workflow.verified_delivery", return_value={})
    def test_no_writes_if_google_destination_or_master_is_unavailable_or_changed(self, verified):
        slides, drive = Mock(), Mock()
        parent = {"mimeType": google.FOLDER, "capabilities": {"canAddChildren": False}}
        files = drive.files.return_value
        metadata = {"mimeType": google.SLIDES, "version": "1", "capabilities": {"canCopy": True}}
        files.get.side_effect = lambda **kw: Mock(execute=lambda: parent if kw["fileId"] == "parent" else metadata)
        master = slides.presentations.return_value.get.return_value.execute
        master.side_effect = [PermissionError(), {
            "pageSize": {"width": {"magnitude": 720, "unit": "PT"}, "height": {"magnitude": 405, "unit": "PT"}},
            "layouts": [{"objectId": "blank", "layoutProperties": {"name": "BLANK"}}],
        }]
        with tempfile.TemporaryDirectory() as tmp, patch.object(google, "services", return_value=(slides, drive)):
            receipt = Path(tmp)/"receipt.json"
            args = "--google", "parent", "--google-master", "master", "--receipt", receipt, "--upload-from", tmp
            self.assertEqual(cli(*args)[1]["issues"][0]["code"], "DRIVE_PARENT_UNAVAILABLE")
            verified.assert_called_once()
            parent["capabilities"]["canAddChildren"] = True
            self.assertEqual(cli(*args)[1]["issues"][0]["code"], "GOOGLE_MASTER_UNAVAILABLE")
            metadata["capabilities"]["canCopy"] = False
            self.assertEqual(cli(*args)[1]["issues"][0]["code"], "GOOGLE_MASTER_COPY_DENIED")
            metadata["capabilities"]["canCopy"] = True
            with patch.object(google, "publish", return_value={}) as publish:
                self.assertEqual(cli(*args)[0], 0)
                publish.assert_called_once()
            self.assertEqual(json.loads(receipt.read_bytes())["master_version"], "1")
            metadata["version"] = "2"
            self.assertEqual(cli(*args)[1]["issues"][0]["code"], "GOOGLE_MASTER_CHANGED")
            files.create.assert_not_called()
            files.copy.assert_not_called()

    def test_google_revision_guard_and_resume_after_one_batch(self):
        pages = [asdict(p) for p in compile_course(sample())["orders"]]
        api = Mock()
        snapshot = {"revisionId": "start", "layouts": [{"objectId": k["layoutId"]}
                    for k in TEMPLATE["layouts"].values()], "slides": [{"objectId": "original"}]}
        blank = {"revisionId": "built", "slides": [
            {"objectId": "learn_"+p["key"], "slideProperties": {"notesPage": {
                "notesProperties": {"speakerNotesObjectId": "notes"+p["key"]}}}} for p in pages]}
        api.get.return_value.execute.side_effect = [snapshot, blank]
        api.batchUpdate.return_value.execute.side_effect = [
            {"writeControl": {"requiredRevisionId": "built"}}, TimeoutError()]
        slot = {}
        with self.assertRaises(TimeoutError):
            google.populate(api, "new", pages, TEMPLATE, slot)
        self.assertEqual(slot["phase"], "draw")
        api.get.return_value.execute.side_effect = [dict(snapshot, revisionId="foreign")]
        with self.assertRaisesRegex(Problem, "GOOGLE_REVISION_CHANGED"):
            google.populate(api, "new", pages, TEMPLATE, slot)
        api.get.return_value.execute.side_effect = [dict(snapshot, revisionId="built"), blank,
                                                    dict(blank, revisionId="done")]
        api.batchUpdate.reset_mock()
        api.batchUpdate.return_value.execute.side_effect = None
        api.batchUpdate.return_value.execute.return_value = {"writeControl": {"requiredRevisionId": "done"}}
        with patch.object(google, "readback"):
            google.populate(api, "new", pages, TEMPLATE, slot)
        self.assertTrue(api.batchUpdate.called)
        self.assertFalse(any("createSlide" in r for call in api.batchUpdate.call_args_list
                             for r in call.kwargs["body"]["requests"]))
        self.assertEqual(slot["phase"], "readback")
        api.get.return_value.execute.side_effect = [dict(snapshot, revisionId="done"),
                                                    dict(blank, revisionId="done"),
                                                    dict(blank, revisionId="external-change")]
        with self.assertRaisesRegex(Problem, "GOOGLE_REVISION_CHANGED"):
            google.populate(api, "new", pages, TEMPLATE, slot)

    def test_changed_master_during_copy_stops_before_populating_targets(self):
        receipt = Mock()
        receipt.state = {"master_version": "1"}
        receipt.object.side_effect = [{"id": "folder"}, {"id": "copy"}]
        drive, slides = Mock(), Mock()
        drive.files.return_value.get.return_value.execute.return_value = {
            "mimeType": google.SLIDES, "version": "2", "capabilities": {"canCopy": True}}
        payload = {"parent": "parent", "decks": {"cargo": [asdict(compile_course(sample())["cargo"][0])]}}
        with self.assertRaisesRegex(Problem, "GOOGLE_MASTER_CHANGED"):
            google.publish(payload, TEMPLATE, slides, drive, receipt)
        self.assertEqual(receipt.object.call_count, 2)
        slides.presentations.return_value.batchUpdate.assert_not_called()

    def test_previous_edition_is_verified_before_new_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"old.json"
            previous = google.Receipt(path, {"request": "original"})
            previous.state["objects"] = {"folder": {"id": "original"},
                                         "slides/a": {"id": "a", "revision": "v1", "done": True}}
            previous.save()
            mark = digest([previous.state["run"], "slides/a"]).split(":")[-1]
            drive, slides = Mock(), Mock()
            files = drive.files.return_value
            files.get.return_value.execute.side_effect = [
                {"parents": ["parent"]}, {"parents": ["original"], "appProperties": {"nexusmithCourse": mark}}
            ] * 2
            api = slides.presentations.return_value
            api.get.return_value.execute.side_effect = [{"revisionId": "v1"}, {"revisionId": "changed"}]
            actual = google.prior_edition(path, "parent", slides, drive)
            self.assertEqual(actual["slides"]["slides/a"]["id"], "a")
            with self.assertRaisesRegex(Problem, "GOOGLE_REVISION_CHANGED"):
                google.prior_edition(path, "parent", slides, drive)
            files.create.assert_not_called()
            files.copy.assert_not_called()
            api.batchUpdate.assert_not_called()

    def test_native_template_dimensions_and_artwork(self):
        source = {"pageSize": {"width": {"magnitude": 960, "unit": "PT"},
                               "height": {"magnitude": 540, "unit": "PT"}},
                  "layouts": [{"objectId": "blank", "layoutProperties": {"name": "BLANK"}}]}
        template = google.load_template("master", source)
        page = asdict(compile_course(sample())["cargo"][5])
        requests = list(google.drawing(page, template))
        self.assertEqual(requests[0]["createShape"]["elementProperties"]["transform"]["translateX"], 48)
        self.assertTrue(any("updatePageElementAltText" in r for r in requests))
        source["pageSize"]["height"]["magnitude"] = 900
        with self.assertRaisesRegex(Problem, "INCOMPATIBLE_MASTER"):
            google.load_template("master", source)
