"""Focused tests for storyboard-driven short-shot film production and verification (#80)."""

import argparse
import copy
import json
import tempfile
import unittest
from pathlib import Path

from nexusmith import film
from nexusmith.brief import Problem, decode

FIXTURE = Path(__file__).resolve().parents[1] / "nexusmith" / "examples" / "film-bay.json"


def _run_cli(argv):
    root = argparse.ArgumentParser(prog="nexusmith")
    commands = root.add_subparsers(dest="command", required=True)
    film.configure(commands)
    args = root.parse_args(argv)
    return args.handler(args)


def _write_json(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


class FilmTests(unittest.TestCase):
    def test_cli_build_playback_and_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-film"
            res = _run_cli(["film", str(FIXTURE), "--out", str(out)])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["delivery"], "ready_for_review")
            self.assertEqual(res["issues"], [])
            self.assertEqual(res["holds"], [])
            self.assertEqual(res["rendered_shots"], ["SHOT-01", "SHOT-02", "SHOT-03"])
            self.assertEqual(res["preserved_shots"], [])
            self.assertTrue(res["playback"]["checked"])
            self.assertEqual(res["playback"]["audio_streams"], 0)
            self.assertEqual(res["playback"]["decoded_shots"], 3)

            for name in (
                "storyboard.json",
                "timeline.json",
                "concat.txt",
                "subtitles.vtt",
                "subtitles.srt",
                "subtitles.json",
                "final.mp4",
                "inspection.json",
                "evidence-map.json",
                "REBUILD.md",
                "shots/SHOT-01.mp4",
                "shots/SHOT-02.mp4",
                "shots/SHOT-03.mp4",
                "shots/SHOT-01.json",
                "shots/SHOT-01.png",
            ):
                self.assertTrue((out / name).is_file(), name)

            # Verify CLI --check independently passes on clean build
            checked = _run_cli(["film", str(FIXTURE), "--check", str(out)])
            self.assertEqual(checked["status"], "ok")
            self.assertEqual(checked["delivery"], "ready_for_review")
            self.assertEqual(checked["issues"], [])
            self.assertTrue(checked["review_items"])

            # Verify machine-readable evidence map for selective refresh #81
            ev_map = decode((out / "evidence-map.json").read_bytes())
            self.assertEqual(ev_map["format"], "nexusmith/evidence-map@1")
            self.assertEqual(ev_map["module"], "film")
            self.assertIn("F-105@1", ev_map["by_ref"])
            self.assertIn("shot:SHOT-02", ev_map["by_ref"]["F-105@1"]["elements"])
            self.assertIn("subtitle:SUB-02-1", ev_map["by_ref"]["F-105@1"]["elements"])
            self.assertIn("shots/SHOT-02.mp4", ev_map["by_ref"]["F-105@1"]["files"])

    def test_excludes_unlicensed_assets_and_out_of_purpose_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = decode(FIXTURE.read_bytes())
            spec["evidence"]["F-900@1"] = {
                "label": "Internal margin",
                "value": "35",
                "unit": "%",
                "display": "35%",
                "dimension_group": "ratio",
                "scope": "internal",
                "allowed_purposes": ["internal_review"],
                "source": "Internal finance note",
            }
            spec["assets"]["AST-UNLIC"] = {
                "name": "Unlicensed Stock Overlay",
                "kind": "diagram_card",
                "contains_real_people": False,
                "contains_music": False,
                "file": None,
                "rights": {
                    "status": "unlicensed",
                    "license": "unknown",
                    "allowed_audiences": ["internal"],
                    "allowed_purposes": ["internal_review"],
                    "expires_on": None,
                    "attribution": "Unverified",
                },
            }
            spec["scenes"][0]["evidence_refs"].append("F-900@1")
            spec["scenes"][0]["displayed_values"].append(
                {"ref": "F-900@1", "label": "Internal margin", "text": "35%", "unit": "%"}
            )
            spec["scenes"][0]["asset_refs"].append("AST-UNLIC")

            in_path = _write_json(Path(tmp) / "filtered.json", spec)
            out = Path(tmp) / "filtered-out"
            res = _run_cli(["film", str(in_path), "--out", str(out)])

            self.assertEqual(res["status"], "ok")
            self.assertTrue(any(e["ref"] == "F-900@1" and e["reason"] == "scope_excluded" for e in res["excluded"]["evidence"]))
            self.assertTrue(any(a["asset_id"] == "AST-UNLIC" and a["reason"] == "unlicensed" for a in res["excluded"]["assets"]))

            sb = decode((out / "storyboard.json").read_bytes())
            self.assertNotIn("F-900@1", sb["scenes"][0]["evidence_refs"])
            self.assertNotIn("AST-UNLIC", sb["scenes"][0]["asset_refs"])
            self.assertNotIn("F-900@1", [d["ref"] for d in sb["scenes"][0]["displayed_values"]])

    def test_single_shot_replacement_preserves_untouched_shots(self):
        with tempfile.TemporaryDirectory() as tmp:
            dir1 = Path(tmp) / "v1"
            _run_cli(["film", str(FIXTURE), "--out", str(dir1)])
            s1_before = (dir1 / "shots" / "SHOT-01.mp4").read_bytes()
            s2_before = (dir1 / "shots" / "SHOT-02.mp4").read_bytes()
            s3_before = (dir1 / "shots" / "SHOT-03.mp4").read_bytes()

            # Update only SHOT-02 with revised cooling capacity ref F-105@2 and +0.5s duration
            updated = decode(FIXTURE.read_bytes())
            updated["evidence"]["F-105@2"] = {
                "label": "Cooling capacity",
                "value": "22",
                "unit": "kW",
                "display": "22 kW",
                "dimension_group": "power",
                "scope": "customer",
                "allowed_purposes": ["customer_proposal", "internal_review"],
                "source": "Fictional In-Row Cooler IC-400 thermal rating rev 2",
            }
            updated["scenes"][1]["duration_s"] = 2.5
            updated["scenes"][1]["evidence_refs"] = ["F-103@1", "F-105@2"]
            updated["scenes"][1]["displayed_values"][1] = {
                "ref": "F-105@2",
                "label": "Cooling capacity",
                "text": "22 kW",
                "unit": "kW",
            }
            updated["scenes"][1]["subtitles"][0] = {
                "id": "SUB-02-1",
                "start_s": 0.1,
                "end_s": 2.4,
                "text": "The 400 mm in-row cooler now supplies 22 kW of capacity.",
                "refs": ["F-103@1", "F-105@2"],
            }
            upd_path = _write_json(Path(tmp) / "v2.json", updated)
            dir2 = Path(tmp) / "v2"

            res = _run_cli(
                ["film", str(upd_path), "--from-dir", str(dir1), "--replace-shot", "SHOT-02", "--out", str(dir2)]
            )
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["preserved_shots"], ["SHOT-01", "SHOT-03"])
            self.assertEqual(res["rendered_shots"], ["SHOT-02"])
            self.assertEqual(res["total_duration_s"], 6.5)

            # Untouched shots are preserved byte-for-byte; replaced shot changed
            self.assertEqual((dir2 / "shots" / "SHOT-01.mp4").read_bytes(), s1_before)
            self.assertEqual((dir2 / "shots" / "SHOT-03.mp4").read_bytes(), s3_before)
            self.assertNotEqual((dir2 / "shots" / "SHOT-02.mp4").read_bytes(), s2_before)

            # Master subtitle timeline shifted cleanly for SHOT-03 (starts at 4.5s + 0.1s = 4.6s)
            vtt = (dir2 / "subtitles.vtt").read_text(encoding="utf-8")
            self.assertIn("00:00:04.600 --> 00:00:06.400", vtt)
            self.assertIn("22 kW", vtt)

    def test_detects_playback_subtitle_clipping_unit_and_timeline_anomalies(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Displayed value vs subtitle discrepancy
            spec_mismatch = decode(FIXTURE.read_bytes())
            spec_mismatch["scenes"][0]["subtitles"][0]["text"] = "Phase 1 verifies the 2500 mm primary rack footprint."
            p1 = _write_json(Path(tmp) / "mismatch.json", spec_mismatch)
            r1 = _run_cli(["film", str(p1), "--out", str(Path(tmp) / "out-mismatch")])
            self.assertEqual(r1["status"], "needs_input")
            self.assertEqual(r1["delivery"], "held")
            self.assertTrue(any(i["code"] == "DISPLAY_SUBTITLE_MISMATCH" for i in r1["issues"]))

            # 2. Subtitle overlap
            spec_overlap = decode(FIXTURE.read_bytes())
            spec_overlap["scenes"][0]["subtitles"].append(
                {"id": "SUB-01-2", "start_s": 1.2, "end_s": 2.0, "text": "Overlapping caption.", "refs": []}
            )
            p2 = _write_json(Path(tmp) / "overlap.json", spec_overlap)
            r2 = _run_cli(["film", str(p2), "--out", str(Path(tmp) / "out-overlap")])
            self.assertTrue(any(i["code"] == "SUBTITLE_OVERLAP" for i in r2["issues"]))

            # 3. Missing subtitle
            spec_missing = decode(FIXTURE.read_bytes())
            spec_missing["scenes"][1]["subtitles"] = []
            p3 = _write_json(Path(tmp) / "missing-sub.json", spec_missing)
            r3 = _run_cli(["film", str(p3), "--out", str(Path(tmp) / "out-missing-sub")])
            self.assertTrue(any(i["code"] == "SUBTITLE_MISSING" and i.get("shot_id") == "SHOT-02" for i in r3["issues"]))

            # 4. Screen clipping (off-screen display coordinate AND overly long subtitle line)
            spec_clip = decode(FIXTURE.read_bytes())
            spec_clip["scenes"][0]["displayed_values"][0]["position"] = [1210, 690]
            spec_clip["scenes"][2]["subtitles"][0]["text"] = (
                "Estimated payback is 14 months " + "and this single subtitle line intentionally exceeds the safe frame width " * 3
            )
            p4 = _write_json(Path(tmp) / "clip.json", spec_clip)
            r4 = _run_cli(["film", str(p4), "--out", str(Path(tmp) / "out-clip")])
            clip_targets = [i.get("target", "") for i in r4["issues"] if i["code"] == "SCREEN_CLIPPING"]
            self.assertTrue(any(t.startswith("display.") for t in clip_targets))
            self.assertTrue(any(t.startswith("subtitle:") for t in clip_targets))

            # 5. Cross-scene unit inconsistency (mm in SHOT-01 vs m in SHOT-02)
            spec_unit = decode(FIXTURE.read_bytes())
            spec_unit["evidence"]["F-103@1"]["value"] = "0.4"
            spec_unit["evidence"]["F-103@1"]["unit"] = "m"
            spec_unit["evidence"]["F-103@1"]["display"] = "0.4 m"
            spec_unit["scenes"][1]["displayed_values"][0]["text"] = "0.4 m"
            spec_unit["scenes"][1]["displayed_values"][0]["unit"] = "m"
            spec_unit["scenes"][1]["subtitles"][0]["text"] = "The 0.4 m in-row cooler supplies 18 kW of capacity."
            p5 = _write_json(Path(tmp) / "unit.json", spec_unit)
            r5 = _run_cli(["film", str(p5), "--out", str(Path(tmp) / "out-unit")])
            self.assertTrue(any(i["code"] == "CROSS_SCENE_UNIT_INCONSISTENCY" and i.get("dimension_group") == "length" for i in r5["issues"]))

            # 6. Cross-scene timeline inconsistency (Phase 3 before Phase 2)
            spec_tl = decode(FIXTURE.read_bytes())
            spec_tl["scenes"][1]["timeline_order"] = 3
            spec_tl["scenes"][2]["timeline_order"] = 2
            p6 = _write_json(Path(tmp) / "tl.json", spec_tl)
            r6 = _run_cli(["film", str(p6), "--out", str(Path(tmp) / "out-tl")])
            self.assertTrue(any(i["code"] == "TIMELINE_INCONSISTENCY" and i.get("shot_id") == "SHOT-03" for i in r6["issues"]))

    def test_missing_or_expired_asset_holds_delivery_with_affected_intervals(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Expired asset in SHOT-02
            spec_exp = decode(FIXTURE.read_bytes())
            spec_exp["assets"]["AST-THERMAL"]["rights"]["expires_on"] = "2026-12-01"
            p_exp = _write_json(Path(tmp) / "expired.json", spec_exp)
            out_exp = Path(tmp) / "out-expired"
            r_exp = _run_cli(["film", str(p_exp), "--out", str(out_exp)])

            self.assertEqual(r_exp["status"], "needs_input")
            self.assertEqual(r_exp["delivery"], "held")
            self.assertFalse((out_exp / "final.mp4").exists())
            self.assertTrue(any(h["code"] == "ASSET_EXPIRED" and h["shot_id"] == "SHOT-02" for h in r_exp["holds"]))
            self.assertEqual(r_exp["affected_intervals"][0]["interval"], "00:00:02.000 --> 00:00:04.000")

            # Missing local file asset in SHOT-03
            spec_miss = decode(FIXTURE.read_bytes())
            spec_miss["assets"]["AST-TIMELINE"]["file"] = "does-not-exist.png"
            p_miss = _write_json(Path(tmp) / "missing.json", spec_miss)
            out_miss = Path(tmp) / "out-missing"
            r_miss = _run_cli(["film", str(p_miss), "--out", str(out_miss)])

            self.assertEqual(r_miss["status"], "needs_input")
            self.assertEqual(r_miss["delivery"], "held")
            self.assertFalse((out_miss / "final.mp4").exists())
            self.assertTrue(any(h["code"] == "ASSET_MISSING" and h["shot_id"] == "SHOT-03" for h in r_miss["holds"]))
            self.assertEqual(r_miss["affected_intervals"][0]["interval"], "00:00:04.000 --> 00:00:06.000")

    def test_rejects_long_form_music_and_real_people(self):
        # Single shot > 15s
        spec_long_shot = decode(FIXTURE.read_bytes())
        spec_long_shot["scenes"][0]["duration_s"] = 20.0
        with self.assertRaises(Problem) as ctx:
            film.compile_storyboard(spec_long_shot)
        self.assertEqual(ctx.exception.code, "LONG_FORM_UNSUPPORTED")
        self.assertEqual(ctx.exception.status, "unsupported")

        # Total duration > 60s across 5 x 14s = 70s
        spec_long_total = decode(FIXTURE.read_bytes())
        base_scene = copy.deepcopy(spec_long_total["scenes"][0])
        spec_long_total["scenes"] = [
            dict(base_scene, id=f"SHOT-{i:02d}", order=i, duration_s=14.0) for i in range(1, 6)
        ]
        with self.assertRaises(Problem) as ctx:
            film.compile_storyboard(spec_long_total)
        self.assertEqual(ctx.exception.code, "LONG_FORM_UNSUPPORTED")

        # Music or real people rejected
        spec_music = decode(FIXTURE.read_bytes())
        spec_music["video"]["music"] = True
        with self.assertRaises(Problem) as ctx:
            film.compile_storyboard(spec_music)
        self.assertEqual(ctx.exception.code, "UNSUPPORTED_CONTENT")

        spec_people = decode(FIXTURE.read_bytes())
        spec_people["video"]["real_people"] = True
        with self.assertRaises(Problem) as ctx:
            film.compile_storyboard(spec_people)
        self.assertEqual(ctx.exception.code, "UNSUPPORTED_CONTENT")

    def test_playback_corruption_and_unexpected_audio_detected(self):
        import shutil
        import subprocess

        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-play"
            _run_cli(["film", str(FIXTURE), "--out", str(out)])

            # 1. Corrupt final.mp4 -> PLAYBACK_PROBE_FAILED
            corrupt_dir = Path(tmp) / "corrupt"
            shutil.copytree(out, corrupt_dir)
            (corrupt_dir / "final.mp4").write_bytes(b"not-an-mp4-stream")
            rep_corrupt = _run_cli(["film", str(FIXTURE), "--check", str(corrupt_dir)])
            self.assertEqual(rep_corrupt["status"], "needs_input")
            self.assertEqual(rep_corrupt["delivery"], "held")
            self.assertTrue(any(i["code"] == "PLAYBACK_PROBE_FAILED" for i in rep_corrupt["issues"]))

            # 2. Inject silent audio track into final.mp4 -> UNEXPECTED_AUDIO_STREAM
            audio_dir = Path(tmp) / "with-audio"
            shutil.copytree(out, audio_dir)
            with_audio = audio_dir / "with_audio.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error",
                    "-i", str(audio_dir / "final.mp4"),
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-shortest", "-c:v", "copy", "-c:a", "aac",
                    str(with_audio),
                ],
                check=True,
                timeout=30,
            )
            with_audio.replace(audio_dir / "final.mp4")
            rep_audio = _run_cli(["film", str(FIXTURE), "--check", str(audio_dir)])
            self.assertEqual(rep_audio["status"], "needs_input")
            self.assertEqual(rep_audio["delivery"], "held")
            self.assertTrue(any(i["code"] == "UNEXPECTED_AUDIO_STREAM" for i in rep_audio["issues"]))

    def test_changed_evidence_and_invalidated_asset_scope_after_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-v1"
            _run_cli(["film", str(FIXTURE), "--out", str(out)])

            # 1. Evidence changed after export (F-105@1 value updated 18 kW -> 24 kW)
            changed = decode(FIXTURE.read_bytes())
            changed["evidence"]["F-105@1"]["value"] = "24"
            changed["evidence"]["F-105@1"]["display"] = "24 kW"
            p_changed = _write_json(Path(tmp) / "changed.json", changed)
            rep_changed = _run_cli(["film", str(p_changed), "--check", str(out)])
            self.assertEqual(rep_changed["status"], "needs_input")
            self.assertEqual(rep_changed["delivery"], "held")
            self.assertTrue(
                any(i["code"] == "EVIDENCE_CHANGED" and i.get("shot_id") == "SHOT-02" and i.get("ref") == "F-105@1" for i in rep_changed["issues"])
            )

            # 2. Asset scope invalidated after export (AST-THERMAL restricted to internal only)
            scoped = decode(FIXTURE.read_bytes())
            scoped["assets"]["AST-THERMAL"]["rights"]["allowed_audiences"] = ["internal"]
            p_scoped = _write_json(Path(tmp) / "scoped.json", scoped)
            rep_scoped = _run_cli(["film", str(p_scoped), "--check", str(out)])
            self.assertEqual(rep_scoped["status"], "needs_input")
            self.assertEqual(rep_scoped["delivery"], "held")
            self.assertTrue(
                any(h["code"] == "ASSET_SCOPE_INVALIDATED" and h.get("shot_id") == "SHOT-02" and h.get("asset_id") == "AST-THERMAL" for h in rep_scoped["holds"])
            )
            self.assertEqual(rep_scoped["affected_intervals"][0]["interval"], "00:00:02.000 --> 00:00:04.000")

    def test_non_ascii_labels_and_subtitles(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = decode(FIXTURE.read_bytes())
            spec["title"] = "\u30e2\u30b8\u30e5\u30e9\u30fc\u51b7\u5374\u30d9\u30a4\u6982\u8981"
            spec["scenes"][0]["visual"]["heading"] = "\u30d9\u30a4\u914d\u7f6e\u3068\u30e9\u30c3\u30af\u9ad8\u3055"
            spec["scenes"][0]["displayed_values"][0]["label"] = "\u30e9\u30c3\u30af\u9ad8\u3055"
            spec["scenes"][0]["subtitles"][0]["text"] = "\u30d5\u30a7\u30fc\u30ba1\u3067\u30e9\u30c3\u30af\u9ad8\u3055 2000 mm \u3092\u78ba\u8a8d\u3057\u307e\u3059\u3002"
            spec["scenes"][1]["displayed_values"][0]["label"] = "\u51b7\u5374\u5e45"
            spec["scenes"][1]["displayed_values"][1]["label"] = "\u51b7\u5374\u80fd\u529b"
            spec["scenes"][1]["subtitles"][0]["text"] = "\u5e45 400 mm \u306e\u51b7\u5374\u30e6\u30cb\u30c3\u30c8\u304c 18 kW \u3092\u4f9b\u7d66\u3057\u307e\u3059\u3002"
            spec["scenes"][2]["displayed_values"][0]["label"] = "\u60f3\u5b9a\u56de\u53ce\u671f\u9593"
            spec["scenes"][2]["subtitles"][0]["text"] = "\u60f3\u5b9a\u56de\u53ce\u671f\u9593\u306f 14 months \u3067\u3059\u3002"

            p_jp = _write_json(Path(tmp) / "film-jp.json", spec)
            out = Path(tmp) / "film-jp-out"
            res = _run_cli(["film", str(p_jp), "--out", str(out)])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["issues"], [])
            vtt = (out / "subtitles.vtt").read_text(encoding="utf-8")
            self.assertIn("\u30e9\u30c3\u30af\u9ad8\u3055 2000 mm", vtt)

            # Verify non-ASCII subtitle mismatch is still caught
            spec_bad = copy.deepcopy(spec)
            spec_bad["scenes"][0]["subtitles"][0]["text"] = "\u30d5\u30a7\u30fc\u30ba1\u3067\u30e9\u30c3\u30af\u9ad8\u3055 2600 mm \u3092\u78ba\u8a8d\u3057\u307e\u3059\u3002"
            p_jp_bad = _write_json(Path(tmp) / "film-jp-bad.json", spec_bad)
            res_bad = _run_cli(["film", str(p_jp_bad), "--out", str(Path(tmp) / "film-jp-bad-out")])
            self.assertTrue(any(i["code"] == "DISPLAY_SUBTITLE_MISMATCH" for i in res_bad["issues"]))

    def test_ffmpeg_rejects_arbitrary_user_paths_and_handles_special_out_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Symlinked final.mp4 is refused before ffprobe/ffmpeg runs
            out = Path(tmp) / "bay-base"
            _run_cli(["film", str(FIXTURE), "--out", str(out)])
            target = out / "shots" / "SHOT-01.mp4"
            sym = Path(tmp) / "linked.mp4"
            sym.symlink_to(target)
            with self.assertRaises(Problem) as ctx:
                film.probe_media(sym)
            self.assertEqual(ctx.exception.code, "UNSAFE_FILE")

            # 2. Flag-like or protocol-like filenames are rejected before invoking ffprobe/ffmpeg
            for bad_name in ("-i", "http://127.0.0.1/test.mp4", "concat:a|b", "../escape.mp4"):
                with self.assertRaises(Problem) as ctx:
                    film.probe_media(Path(tmp) / bad_name)
                self.assertIn(ctx.exception.code, ("UNSAFE_FILE", "INVALID_REFERENCE"))

            # 3. Asset file path traversal is treated as missing/unreadable and never passed to ffmpeg
            spec_trav = decode(FIXTURE.read_bytes())
            spec_trav["assets"]["AST-LAYOUT"]["file"] = "../model-scene-bay.json"
            p_trav = _write_json(Path(tmp) / "trav.json", spec_trav)
            res_trav = _run_cli(["film", str(p_trav), "--out", str(Path(tmp) / "out-trav")])
            self.assertEqual(res_trav["delivery"], "held")
            self.assertTrue(any(h["code"] == "ASSET_MISSING" and h["asset_id"] == "AST-LAYOUT" for h in res_trav["holds"]))

            # 4. Special characters in parent output dir (e.g., leading dash and colon) work safely because
            # ffmpeg runs with cwd=out_dir and fixed safe basenames.
            tricky_out = Path(tmp) / "-tricky:dir" / "out"
            tricky_out.parent.mkdir(mode=0o700)
            res_tricky = _run_cli(["film", str(FIXTURE), "--out", str(tricky_out)])
            self.assertEqual(res_tricky["status"], "ok")
            self.assertTrue(res_tricky["playback"]["checked"])


if __name__ == "__main__":
    unittest.main()
