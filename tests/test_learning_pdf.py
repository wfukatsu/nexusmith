"""Portable learner exports and end-to-end coverage without any online provider."""

import json
import shutil
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt
from pypdf import PdfReader

from nexusmith.brief import Problem, digest, encoded
from nexusmith.learning import compile_course
from nexusmith.learning_pdf import verify_links
from nexusmith.learning_pptx import check_deck, render
from nexusmith.learning_review import PERSPECTIVES, layout_findings
from nexusmith.learning_workflow import (
    DEFAULTS,
    collect_exercises,
    exercise_report,
    intake,
    make_bundle,
    verified_delivery,
)
from tests.test_learning_slides import cli, sample

AVAILABLE = all(shutil.which(n) for n in ("soffice", "pdftotext", "pdftoppm"))


class Exports(unittest.TestCase):
    def test_exercise_claims_require_exact_archives(self):
        files = {"exercises/orders.zip": b"first"}
        report = exercise_report(files, {})
        self.assertEqual(report["orders"]["status"], "untested")
        report["orders"].update(status="partial", evidence="Only checked the first order.")
        self.assertEqual(exercise_report(files, report), report)
        with self.assertRaisesRegex(Problem, "STALE_EXERCISE_CHECK"):
            exercise_report({"exercises/orders.zip": b"changed"}, report)
        with self.assertRaisesRegex(Problem, "UNKNOWN_EXERCISE"):
            exercise_report({}, report)

    def test_widescreen_master_stays_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/(sample()["title"]+" master.pptx")
            status, error = cli("--master", file, "--validate")
            self.assertNotEqual(status, 0)
            self.assertEqual(error["issues"][0]["code"], "MASTER_UNAVAILABLE")
            deck = Presentation()
            deck.slides.add_slide(deck.slide_layouts[0])
            deck.save(file)
            pages = compile_course(sample())["cargo"]
            with self.assertRaisesRegex(Problem, "INCOMPATIBLE_MASTER"):
                render(pages, file)
            deck.slide_width = Pt(960)
            deck.slide_height = Pt(540)
            deck.save(file)
            before = file.read_bytes()
            output = render(pages, file)
            check_deck(output, pages, file)
            self.assertEqual(file.read_bytes(), before)
            self.assertEqual(len(Presentation(BytesIO(output)).slides), len(pages))
            deck.slide_master.background.fill.solid()
            deck.slide_master.background.fill.fore_color.rgb = RGBColor.from_string("224766")
            deck.save(file)
            with self.assertRaisesRegex(Problem, "SLIDE_MASTER_CHANGED"):
                check_deck(output, pages, file)

    def test_reject_unsafe_archive_and_private_production_files(self):
        with self.assertRaisesRegex(Problem, "INVALID_LEARNER_FILE"):
            make_bundle({"production/sources.json": b"draft"})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ZipFile(root/"example.zip", "w") as z:
                z.writestr("../moved.txt", "bad")
            with self.assertRaisesRegex(Problem, "INVALID_EXERCISE_PATH"):
                collect_exercises(root)
            for names, error in [
                (["data/production/lesson.pptx"], "PRIVATE_EXERCISE_FILE"),
                (["Review-Report.xlsx"], "PRIVATE_EXERCISE_FILE"),
                (["data/order.csv", "Data/ORDER.csv"], "DUPLICATE_EXERCISE_PATH"),
                (["data", "data/orders.csv"], "INVALID_EXERCISE"),
                (["data//orders.csv"], "INVALID_EXERCISE_PATH"),
            ]:
                with ZipFile(root/"example.zip", "w") as z:
                    for name in names:
                        z.writestr(name, "example")
                with self.assertRaisesRegex(Problem, error):
                    collect_exercises(root)

    def test_missing_and_overflowing_text_and_empty_lower_slide(self):
        from defusedxml.ElementTree import fromstring

        from nexusmith.learning import Page
        page = Page("test", "concept", "Title", "Source")
        page.add("Title", 36, 3, 170, 35, 18)
        rendered = fromstring('<page width="720" height="405"/>')
        image = Image.new("L", (720, 405), 255)
        self.assertEqual(layout_findings(page, rendered, image), ["EXCESS_WHITESPACE", "TEXT_MISSING"])
        rendered = fromstring('<page width="720" height="405"><word xMin="10" xMax="122" '
                              'yMin="6" yMax="21">Title</word></page>')
        findings = layout_findings(page, rendered, image)
        self.assertIn("TEXT_OVERFLOW", findings)
        self.assertIn("GLYPH_BLANK", findings)

    @unittest.skipUnless(AVAILABLE, "Offline rendering tools required")
    def test_native_slides_only_requires_an_exact_reviewed_destination_and_master(self):
        with tempfile.TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError):
            root = Path(tmp)
            draft = root/"course"
            intake({**DEFAULTS, "destination": "parent", "formats": ["google"]}, root/"prefs")
            status, info = cli("--course", draft, "--settings", root/"prefs")
            self.assertEqual(status, 0, info)
            args = "--google", "parent", "--receipt", root/"receipt.json", "--upload-from", draft
            native = *args, "--google-master", "bundled"
            with patch("nexusmith.learning_google.services") as services:
                self.assertEqual(cli(*native)[1]["issues"][0]["code"], "FINALIZED_COURSE_REQUIRED")
                services.assert_not_called()
                for role in PERSPECTIVES:
                    path = draft/"production"/(role+".jsonl")
                    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
                    for row in rows:
                        row.update(decision="pass", evidence=f"Synthetic {role} fixture for {row['page']}")
                    path.write_bytes(b"".join(encoded(row)+b"\n" for row in rows))
                code, result = cli("--finalize", draft)
                self.assertEqual(code, 0, result)
                self.assertEqual(result["files"], [])
                for extra in ((), ("--google-master", "different")):
                    self.assertEqual(cli(*args, *extra)[1]["issues"][0]["code"], "MASTER_SELECTION_MISMATCH")
                services.assert_not_called()
                slides, drive = Mock(), Mock()
                services.return_value = slides, drive
                drive.files.return_value.get.return_value.execute.return_value = {
                    "mimeType": "application/vnd.google-apps.folder", "capabilities": {"canAddChildren": True}}
                with patch("nexusmith.learning_google.publish", return_value={}) as publish:
                    self.assertEqual(cli(*native)[0], 0)
                    self.assertEqual(set(publish.call_args.args[0]["decks"]), {"cargo", "orders"})
                    self.assertEqual(publish.call_args.args[0]["uploads"], {})

    @unittest.skipUnless(AVAILABLE, "Offline rendering tools required")
    def test_build_review_release_and_recheck_offline(self):
        with tempfile.TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError):
            root = Path(tmp)
            draft, prefs, exercises = root/"course", root/"state", root/"exercise-input"
            exercises.mkdir()
            with ZipFile(exercises/"orders.zip", "w") as z:
                z.writestr("orders/example.json", '{"count":99}')
            preferences = {**DEFAULTS, "formats": [*DEFAULTS["formats"], "exercises"], "destination": "parent"}
            intake(preferences, prefs)
            self.assertEqual(cli("--course", draft)[1]["issues"][0]["code"], "INTAKE_REQUIRED")
            status, info = cli("--course", draft, "--settings", prefs, "--exercises", exercises)
            self.assertEqual(status, 0, info)
            self.assertEqual(info["render_issues"], {})
            progress = cli("--review-status", draft)[1]
            self.assertEqual(progress["remaining"], 3*sum(row["slides"] for row in info["decks"]))
            self.assertEqual(cli("--finalize", draft)[1]["issues"][0]["code"], "INCOMPLETE_COURSE_REVIEW")
            self.assertFalse((draft/"delivery").exists())
            prod = draft/"production"
            for role in PERSPECTIVES:
                path = prod/(role+".jsonl")
                records = [json.loads(line) for line in path.read_text().splitlines()]
                for record in records:
                    record.update(decision="pass", evidence="Integration fixture "+record["page"])
                path.write_bytes(b"".join(encoded(row)+b"\n" for row in records))
            with patch.object(Path, "rename", side_effect=OSError("Simulated interruption")):
                self.assertNotEqual(cli("--finalize", draft)[0], 0)
            self.assertFalse((draft/"delivery").exists())
            self.assertTrue((prod/"release.json").is_file())
            code, result = cli("--finalize", draft)
            self.assertEqual(code, 0, result)
            self.assertEqual(result["exercise_status"], {"orders": "untested"})
            self.assertTrue((prod/"review-report.xlsx").is_file())
            delivery = draft/"delivery"
            summary = {"input_digest": digest(sample())}
            files = verified_delivery(draft, summary)
            scenes = compile_course(sample())
            scenes["orders"][0].boxes[0].text = "An unreviewed change"
            with self.assertRaisesRegex(Problem, "STALE_COURSE_SCENES"):
                verified_delivery(draft, summary, decks=scenes)
            with self.assertRaisesRegex(Problem, "DRIVE_DESTINATION_MISMATCH"):
                verified_delivery(draft, summary, destination="other")
            with self.assertRaisesRegex(Problem, "UNREQUESTED_GOOGLE_SLIDES"):
                verified_delivery(draft, summary, destination="parent", master="bundled")
            slides, drive = Mock(), Mock()
            drive.files.return_value.get.return_value.execute.return_value = {
                "mimeType": "application/vnd.google-apps.folder", "capabilities": {"canAddChildren": True}}
            with patch("nexusmith.learning_google.services", return_value=(slides, drive)), \
                    patch("nexusmith.learning_google.publish", return_value={}) as publish:
                args = "--google", "parent", "--receipt", root/"receipt.json", "--upload-from", draft
                self.assertEqual(cli(*args)[0], 0)
                self.assertEqual(publish.call_args.args[0]["decks"], {})
                self.assertEqual(publish.call_args.args[0]["uploads"], files)
                slides.presentations.assert_not_called()
            for artifact, reason in [(next((prod/"orders").glob("*.png")), "STALE_PREVIEW"),
                                     (prod/"review-report.xlsx", "RELEASE_RECORD_CHANGED")]:
                previous = artifact.read_bytes()
                artifact.write_bytes(b"changed")
                with patch("nexusmith.learning_google.services") as services:
                    self.assertEqual(cli(*args)[1]["issues"][0]["code"], reason)
                    services.assert_not_called()
                artifact.write_bytes(previous)
            combined = PdfReader(delivery/"pdf/complete-course.pdf")
            self.assertEqual(len(combined.pages), 36)
            link = combined.pages[23]["/Annots"][-1].get_object()
            self.assertEqual(link["/Dest"][0], combined.pages[24].indirect_reference)
            single = PdfReader(delivery/"pdf/cargo.pdf")
            self.assertEqual(single.pages[-1]["/Annots"][-1].get_object()["/A"]["/F"], "orders.pdf")
            with self.assertRaisesRegex(Problem, "BAD_PDF_LINK"):
                verify_links(files["pdf/cargo.pdf"], [[] for _ in single.pages], [])
            with ZipFile(delivery/"course-bundle.zip") as z:
                self.assertTrue({"study-guide.pdf", "exercises/orders.zip", "pdf/complete-course.pdf"}
                                <= set(z.namelist()))
                self.assertNotIn("production/course.json", z.namelist())
                self.assertNotIn("exercise-checks.json", z.namelist())
                self.assertEqual(z.read("slides/orders.pptx"), files["slides/orders.pptx"])
            (delivery/"study-guide.pdf").write_bytes(b"changed")
            with self.assertRaisesRegex(Problem, "COURSE_ARTIFACT_CHANGED"):
                verified_delivery(draft, summary)
            next((prod/"orders").glob("*.png")).write_bytes(b"changed")
            self.assertEqual(cli("--review-status", draft)[1]["issues"][0]["code"], "STALE_PREVIEW")
