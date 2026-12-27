"""Never report a .notdef rectangle as a rendered Japanese label or subtitle."""

import shutil
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageFont

from nexusmith import film, model_scene
from nexusmith.brief import Problem, decode, encoded
from nexusmith.media_fonts import font_for

FIXTURES = Path(__file__).resolve().parents[1] / "nexusmith" / "examples"
TITLE = "\u4fdd\u5b88\u66f4\u65b0"
LABEL = "\u30e9\u30c3\u30af\u306e\u9ad8\u3055"


def storyboard():
    spec = decode((FIXTURES / "film-bay.json").read_bytes())
    spec["scenes"] = spec["scenes"][:1]
    shot = spec["scenes"][0]
    shot["visual"]["heading"] = TITLE
    shot["displayed_values"][0]["label"] = LABEL
    shot["subtitles"][0]["text"] = LABEL + " 2000 mm"
    return spec


class MediaFontTests(unittest.TestCase):
    def japanese(self):
        try:
            return font_for(TITLE + LABEL, ImageFont.load_default(size=26), "title")
        except Problem as error:
            self.assertEqual(error.code, "MISSING_GLYPH")
            self.skipTest("Japanese font unavailable")

    def test_latin_needs_no_system_fonts(self):
        font = ImageFont.load_default(size=20)
        with patch("nexusmith.media_fonts.local_faces", side_effect=AssertionError):
            self.assertIs(font_for("Rack height 2000 mm", font, "label"), font)

    def test_label_and_heading_fail_with_element_reference(self):
        raw = decode((FIXTURES/"model-scene-bay.json").read_bytes())
        scene, _ = model_scene.build_scene_model(raw)
        board = film.compile_storyboard(storyboard())
        scene["parts"][0]["label"] = LABEL
        with patch("nexusmith.media_fonts.local_faces", return_value=()):
            with self.assertRaisesRegex(Problem, "MISSING_GLYPH") as failure:
                model_scene.render_preview_png(scene)
            self.assertEqual(failure.exception.path, "parts."+scene["parts"][0]["id"]+".label")
            with self.assertRaisesRegex(Problem, "MISSING_GLYPH") as failure:
                film.render_shot_frame(board, board["scenes"][0], 1)
            self.assertEqual(failure.exception.path, "SHOT-01.header.heading")

    def test_installed_face_draws_distinct_glyphs_and_both_media(self):
        font = self.japanese()
        self.assertEqual(len({bytes(font.getmask(c)) for c in TITLE}), len(TITLE))
        scene, _ = model_scene.build_scene_model(decode((FIXTURES/"model-scene-bay.json").read_bytes()))
        scene["title"] = TITLE
        scene["parts"][0]["label"] = LABEL
        preview = Image.open(BytesIO(model_scene.render_preview_png(scene)))
        self.assertEqual(preview.size, (1280, 720))
        board = film.compile_storyboard(storyboard())
        _, boxes = film.render_shot_frame(board, board["scenes"][0], 0)
        title = next(row for row in boxes if row["element_id"] == "header.heading")
        self.assertEqual(title["text"], TITLE)
        self.assertEqual(title["font"], font.getname()[0])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_short_clip_and_missing_subtitle_font(self):
        self.japanese()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"shot.json"
            source.write_bytes(encoded(storyboard()))
            folder = Path(tmp)/"review"
            info = film.produce_film(source, folder)
            self.assertTrue(info["playback"]["checked"])
            self.assertFalse(info["issues"])
            self.assertIn(LABEL, (folder/"subtitles.vtt").read_text())
            with patch("nexusmith.media_fonts.local_faces", return_value=()):
                problems = film.inspect_film_directory(folder)["issues"]
            self.assertIn(("MISSING_GLYPH", "subtitle:SUB-01-1"),
                          {(row["code"], row.get("target")) for row in problems})
