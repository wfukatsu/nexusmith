"""Check disclosure boundaries using only synthetic local materials."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import dashboard, film, model_scene
from nexusmith.brief import ROOT, Problem, decode, digest, encoded

FIXTURES = Path(__file__).resolve().parents[1] / "nexusmith" / "examples"


class DashboardDisclosure(unittest.TestCase):
    def test_internal_receipt_narrows_public_graph_and_mixed_scenario_free_text(self):
        spec = decode((ROOT / "examples/maintenance.json").read_bytes())
        spec["scope"] = "customer"
        state = {
            "brief": spec, "versions": dict.fromkeys(spec["nodes"], 1), "project_uid": "fixture",
            "content_rev": 1, "sources": {}, "audience": "customer",
            "imports": {"fixture": {
                "scope": "internal", "provider": "box", "ref": "EXT-001@1", "version": "1",
                "resource": "fixture", "bindings": {"line-1": "F-012"}, "revoked": False,
                "valid_until": "2100-01-01T00:00:00+00:00", "excerpts": {"line-1": "PRIVATE-FEE"},
            }},
        }
        definition = {"downside": {"inputs": {
            "F-012": {"value": "170000000", "basis": "PRIVATE-AMOUNT"},
            "F-013": {"value": "560000000", "basis": "Public input"},
        }, "note": "PRIVATE-NOTE"}}
        public = b"".join(dashboard.build(state, definition).values())
        for secret in (b"PRIVATE", b"F-012", b"E-003", b"CR-001", b"120000000", b"170000000"):
            self.assertNotIn(secret, public)
        self.assertIn(b"Public input", public)
        self.assertIn(b"PRIVATE-NOTE", dashboard.build(state, definition, "internal")["index.html"])
        state["imports"]["fixture"]["scope"] = "customer"
        self.assertIn(b"F-012", dashboard.build(state, definition)["index.html"])
        spec["nodes"]["F-012"]["scope"] = "internal"
        self.assertNotIn(b"PRIVATE-NOTE", dashboard.build(state, definition)["index.html"])


class MediaDisclosure(unittest.TestCase):
    def setUp(self):
        self.spec = decode((FIXTURES / "film-bay.json").read_bytes())

    def test_internal_scene_and_changed_audience_cannot_be_reused(self):
        original = film.compile_storyboard(self.spec)
        self.spec["scenes"][0]["audience"] = "internal"
        with self.assertRaisesRegex(Problem, "SCENE_SCOPE_DENIED"):
            film.compile_storyboard(self.spec)
        changed, _ = film._check_film_spec_drift(original, self.spec)
        self.assertIn("SCENE_SCOPE_CHANGED", [issue["code"] for issue in changed])

    def test_restricted_subtitle_only_or_mixed_reference_removes_entire_cue(self):
        for refs in (["F-103@1"], ["F-101@1", "F-103@1"]):
            for denied in ({"scope": "internal"}, {"allowed_purposes": ["internal_review"]}):
                with self.subTest(refs=refs, denied=denied):
                    spec = deepcopy(self.spec)
                    spec["scenes"][0]["subtitles"][0].update(refs=refs, text="PRIVATE-CUE")
                    before = film.compile_storyboard(spec)
                    spec["evidence"]["F-103@1"].update(denied)
                    after = film.compile_storyboard(spec)
                    self.assertEqual(after["delivery"], "held")
                    self.assertNotIn(b"PRIVATE-CUE", encoded(after))
                    self.assertNotIn(b"PRIVATE-CUE", film.render_subtitles(after)[0])
                    drift, _ = film._check_film_spec_drift(before, spec)
                    self.assertTrue(any(i["shot_id"] == "SHOT-01" and i["code"] == "EVIDENCE_SCOPE_INVALIDATED"
                                        for i in drift))
        self.spec["scenes"][0]["subtitles"][0]["refs"] = ["F-UNKNOWN@1"]
        with self.assertRaisesRegex(Problem, "INVALID_REFERENCE"):
            film.compile_storyboard(self.spec)

    def test_replacement_rejects_foreign_or_tampered_shot_before_copying(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "prior"
            shots = original / "shots"
            shots.mkdir(parents=True)
            data = {"storyboard.json": encoded(film.compile_storyboard(self.spec))}
            for extension in ("json", "mp4", "png"):
                data["shots/SHOT-01." + extension] = b"PRIVATE-FRAME"
            for name, value in data.items():
                (original / name).write_bytes(value)
            (original / "evidence-map.json").write_bytes(encoded({
                "files": {k: {"digest": digest(v)} for k, v in data.items()}
            }))
            path = root / "input.json"
            for index, change in enumerate(({"project_uid": "different-case"}, {})):
                path.write_bytes(encoded(dict(self.spec, **change)))
                if not change:
                    (shots / "SHOT-01.mp4").write_bytes(b"tampered")
                out = root / f"trial-{index}"
                with self.assertRaisesRegex(Problem, "STALE_SHOT"), patch.object(film, "encode_shot") as run:
                    film.produce_film(path, out, replace_shot="SHOT-02", from_dir=original)
                run.assert_not_called()
                self.assertFalse((out / "shots" / "SHOT-01.mp4").exists())

    def test_scene_checks_license_uses_and_expiration_on_creation_and_reinspection(self):
        spec = decode((FIXTURES / "model-scene-bay.json").read_bytes())
        baseline, _ = model_scene.build_scene_model(spec)
        for update, creation, drift in (
            ({"allowed_uses": ["internal_review"]}, "ASSET_USE_DENIED", "ASSET_SCOPE_INVALIDATED"),
            ({"expires_on": "2000-01-01"}, "ASSET_EXPIRED", "ASSET_EXPIRED"),
        ):
            with self.subTest(update=update):
                changed = deepcopy(spec)
                changed["assets"][0].update(update)
                with self.assertRaisesRegex(Problem, creation):
                    model_scene.build_scene_model(changed)
                findings = model_scene._check_spec_drift(baseline, changed)
                self.assertIn(drift, [item["code"] for item in findings])

    def test_completed_media_requires_original_sidecars_and_exact_inventory(self):
        with TemporaryDirectory() as tmp:
            for label, source, generate, inspect, sidecar in (
                ("scene", "model-scene-bay.json", model_scene.generate_scene_package,
                 model_scene.inspect_scene_directory, "rights.json"),
                ("film", "film-bay.json", film.produce_film, film.inspect_film_directory, "subtitles.srt"),
            ):
                with self.subTest(module=label):
                    original = FIXTURES / source
                    folder = Path(tmp) / label
                    spec = decode(original.read_bytes())
                    self.assertEqual(generate(original, folder)["status"], "ok")
                    self.assertEqual(inspect(folder, spec)["status"], "ok")
                    side = folder / sidecar
                    saved = side.read_bytes()
                    side.write_bytes(b"PRIVATE-SIDECAR")
                    report = inspect(folder, spec)
                    self.assertEqual(report["delivery"], "held")
                    self.assertIn({"code": "MEDIA_FILE_CHANGED", "file": sidecar}, report["issues"])
                    side.write_bytes(saved)
                    extra = (folder / "shots" if label == "film" else folder) / ".private"
                    extra.write_bytes(b"do not include")
                    self.assertIn("MEDIA_INVENTORY_CHANGED", [i["code"] for i in inspect(folder, spec)["issues"]])
                    extra.unlink()
                    (folder / "evidence-map.json").unlink()
                    self.assertIn("INVALID_MEDIA_INDEX", [i["code"] for i in inspect(folder, spec)["issues"]])
