"""Focused tests for evidence-tracked explanatory 3D scenes (#79)."""

import argparse
import copy
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from nexusmith import model_scene
from nexusmith.brief import ROOT, Problem, compute, decode
from nexusmith.scene import model as legacy_model
from nexusmith.scene import scene as legacy_scene

FIXTURE = Path(__file__).resolve().parents[1] / "nexusmith" / "examples" / "model-scene-bay.json"


def _run_cli(argv):
    root = argparse.ArgumentParser(prog="nexusmith")
    commands = root.add_subparsers(dest="command", required=True)
    model_scene.configure(commands)
    args = root.parse_args(argv)
    return args.handler(args)


class ModelSceneTests(unittest.TestCase):
    def test_cli_build_and_normal_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-3d"
            res = _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["mode"], "equipment")
            self.assertEqual(res["delivery"], "ready_for_review")
            self.assertFalse(res["accuracy_guaranteed"])
            self.assertEqual(res["issues"], [])

            expected_files = {
                "scene.json",
                "model.obj",
                "model.mtl",
                "model.gltf",
                "preview.png",
                "viewer.html",
                "rights.json",
                "inspection.json",
                "evidence-map.json",
                "REBUILD.md",
            }
            self.assertTrue(expected_files <= set(res["files"]))
            for name in expected_files:
                self.assertTrue((out / name).is_file(), name)

            # Verify PNG preview is readable via Pillow
            with Image.open(BytesIO((out / "preview.png").read_bytes())) as img:
                self.assertEqual(img.size, (1280, 720))

            # Verify HTML viewer is offline CSP-locked and carries disclaimer
            html = (out / "viewer.html").read_text(encoding="utf-8")
            self.assertIn("default-src 'none'", html)
            self.assertIn("Modular Edge Cooling Bay", html)

            # Verify CLI --check succeeds on clean generated output
            checked = _run_cli(["model-scene", str(FIXTURE), "--check", str(out)])
            self.assertEqual(checked["status"], "ok")
            self.assertEqual(checked["issues"], [])
            self.assertEqual(checked["parts_expected"], 5)

            # Non-overwrite safety: reusing existing --out fails
            with self.assertRaises(Problem) as ctx:
                _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])
            self.assertEqual(ctx.exception.code, "DIRECTORY_NOT_EMPTY")

    def test_known_vs_conceptual_and_unconfirmed_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-status"
            _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])
            scene_data = decode((out / "scene.json").read_bytes())

            self.assertFalse(scene_data["accuracy_guaranteed"])
            self.assertEqual(
                scene_data["summary"],
                {
                    "total_parts": 5,
                    "known_dimensions": 3,
                    "assumed_dimensions": 1,
                    "unknown_dimensions": 1,
                    "measured_placements": 2,
                    "conceptual_placements": 3,
                },
            )
            by_id = {p["id"]: p for p in scene_data["parts"]}
            self.assertFalse(by_id["PART-RACK-01"]["conceptual_placement"])
            self.assertEqual(by_id["PART-RACK-01"]["disclaimers"], [])
            self.assertTrue(by_id["PART-SENS-01"]["conceptual_placement"])
            self.assertTrue(any("CONCEPTUAL" in d for d in by_id["PART-SENS-01"]["disclaimers"]))
            self.assertEqual(by_id["PART-PDU-01"]["dimension_status"], "assumed")
            self.assertTrue(any("ASSUMED" in d for d in by_id["PART-PDU-01"]["disclaimers"]))
            self.assertEqual(by_id["PART-DUCT-01"]["dimension_status"], "unknown")
            self.assertIsNone(by_id["PART-DUCT-01"]["source_dimensions"])
            self.assertTrue(by_id["PART-DUCT-01"]["is_placeholder"])
            self.assertTrue(any("UNKNOWN" in d for d in by_id["PART-DUCT-01"]["disclaimers"]))

            # Reject claiming precision_guarantee=true
            bad = decode(FIXTURE.read_bytes())
            bad["delivery"]["precision_guarantee"] = True
            with self.assertRaises(Problem) as ctx:
                model_scene.build_scene_model(bad)
            self.assertEqual(ctx.exception.code, "PRECISION_NOT_GUARANTEED")

            # Reject marking unverified assumption as known dimension
            bad_known = decode(FIXTURE.read_bytes())
            bad_known["parts"][2]["dimension_status"] = "known"
            with self.assertRaises(Problem) as ctx:
                model_scene.build_scene_model(bad_known)
            self.assertEqual(ctx.exception.code, "UNVERIFIED_KNOWN_DIMENSION")

            # Reject internal evidence or unlicensed asset in customer scene
            bad_scope = decode(FIXTURE.read_bytes())
            bad_scope["evidence"]["F-101@1"]["scope"] = "internal"
            with self.assertRaises(Problem) as ctx:
                model_scene.build_scene_model(bad_scope)
            self.assertEqual(ctx.exception.code, "SCOPE_VIOLATION")

            bad_asset = decode(FIXTURE.read_bytes())
            bad_asset["assets"][0]["status"] = "unlicensed"
            with self.assertRaises(Problem) as ctx:
                model_scene.build_scene_model(bad_asset)
            self.assertEqual(ctx.exception.code, "ASSET_NOT_APPROVED")

    def test_readback_anomalies_obj_and_gltf(self):
        raw_spec = decode(FIXTURE.read_bytes())
        scene_data, _ = model_scene.build_scene_model(raw_spec)
        good_obj = model_scene.render_obj(scene_data)
        good_gltf = model_scene.render_gltf(scene_data)

        # Normal cases pass
        self.assertEqual(model_scene.inspect_obj_bytes(good_obj, scene_data), [])
        self.assertEqual(model_scene.inspect_gltf_bytes(good_gltf, scene_data), [])

        # 1. Missing part (OBJ & glTF)
        obj_lines = good_obj.decode("utf-8").splitlines()
        cut_start = obj_lines.index("# part_id: PART-COOL-01")
        cut_end = obj_lines.index("# part_id: PART-PDU-01")
        missing_obj = ("\n".join(obj_lines[:cut_start] + obj_lines[cut_end:]) + "\n").encode("utf-8")
        codes = {i["code"] for i in model_scene.inspect_obj_bytes(missing_obj, scene_data)}
        self.assertIn("MISSING_PART", codes)

        gltf_doc = decode(good_gltf)
        gltf_missing = copy.deepcopy(gltf_doc)
        gltf_missing["nodes"] = [n for n in gltf_missing["nodes"] if n["name"] != "PART-COOL-01"]
        codes = {i["code"] for i in model_scene.inspect_gltf_bytes(json.dumps(gltf_missing).encode(), scene_data)}
        self.assertIn("MISSING_PART", codes)

        # 2. Duplicate part (OBJ & glTF)
        rack_start = obj_lines.index("# part_id: PART-RACK-01")
        rack_end = obj_lines.index("# part_id: PART-COOL-01")
        dup_obj = ("\n".join(obj_lines + obj_lines[rack_start:rack_end]) + "\n").encode("utf-8")
        codes = {i["code"] for i in model_scene.inspect_obj_bytes(dup_obj, scene_data)}
        self.assertIn("DUPLICATE_PART", codes)

        gltf_dup = copy.deepcopy(gltf_doc)
        gltf_dup["nodes"].append(copy.deepcopy(gltf_dup["nodes"][0]))
        codes = {i["code"] for i in model_scene.inspect_gltf_bytes(json.dumps(gltf_dup).encode(), scene_data)}
        self.assertIn("DUPLICATE_PART", codes)

        # 3. Unit / scale error (1000x mm exported as meters in OBJ)
        scaled_lines = []
        for line in obj_lines:
            if line.startswith("v "):
                _, x, y, z = line.split()
                scaled_lines.append(f"v {float(x) * 1000:.4f} {float(y) * 1000:.4f} {float(z) * 1000:.4f}")
            else:
                scaled_lines.append(line)
        unit_bad_obj = ("\n".join(scaled_lines) + "\n").encode("utf-8")
        unit_issues = model_scene.inspect_obj_bytes(unit_bad_obj, scene_data)
        self.assertTrue(any(i["code"] == "UNIT_SCALE_MISMATCH" and "1000x" in i.get("suspected_unit_factor", "") for i in unit_issues))

        # 4. Orientation error (Z-up swap of Y and Z in OBJ + wrong up_axis in glTF)
        zup_lines = []
        for line in obj_lines:
            if line.startswith("v "):
                _, x, y, z = line.split()
                zup_lines.append(f"v {x} {z} {y}")
            else:
                zup_lines.append(line)
        zup_obj = ("\n".join(zup_lines) + "\n").encode("utf-8")
        orient_issues = model_scene.inspect_obj_bytes(zup_obj, scene_data)
        self.assertTrue(any(i["code"] == "ORIENTATION_MISMATCH" for i in orient_issues))

        gltf_orient = copy.deepcopy(gltf_doc)
        gltf_orient["asset"]["extras"]["up_axis"] = "Z"
        orient_gltf_issues = model_scene.inspect_gltf_bytes(json.dumps(gltf_orient).encode(), scene_data)
        self.assertTrue(any(i["code"] == "ORIENTATION_MISMATCH" for i in orient_gltf_issues))

        # 5. Label swap: metadata swap in glTF AND pure object-name swap in comment-stripped OBJ
        gltf_swap = copy.deepcopy(gltf_doc)
        gltf_swap["nodes"][0]["extras"]["label"], gltf_swap["nodes"][1]["extras"]["label"] = (
            gltf_swap["nodes"][1]["extras"]["label"],
            gltf_swap["nodes"][0]["extras"]["label"],
        )
        swap_gltf_issues = model_scene.inspect_gltf_bytes(json.dumps(gltf_swap).encode(), scene_data)
        self.assertTrue(any(i["code"] == "LABEL_SWAP" for i in swap_gltf_issues))

        # Strip comments and swap `o PART-RACK-01` <-> `o PART-COOL-01`
        swapped_obj_lines = []
        for line in obj_lines:
            if line.startswith("#"):
                continue
            if line == "o PART-RACK-01":
                swapped_obj_lines.append("o PART-COOL-01")
            elif line == "o PART-COOL-01":
                swapped_obj_lines.append("o PART-RACK-01")
            else:
                swapped_obj_lines.append(line)
        swapped_obj = ("\n".join(swapped_obj_lines) + "\n").encode("utf-8")
        swap_obj_issues = model_scene.inspect_obj_bytes(swapped_obj, scene_data)
        self.assertTrue(any(i["code"] == "LABEL_SWAP" and i.get("matches_part_geometry") in ("PART-RACK-01", "PART-COOL-01") for i in swap_obj_issues))

        # Verify CLI --check --reexported catches the anomaly from disk
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay"
            _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])
            bad_path = Path(tmp) / "reexported-zup.obj"
            bad_path.write_bytes(zup_obj)
            report = _run_cli(["model-scene", str(FIXTURE), "--check", str(out), "--reexported", str(bad_path)])
            self.assertEqual(report["status"], "needs_input")
            self.assertTrue(any(i["code"] == "ORIENTATION_MISMATCH" for i in report["issues"]))

    def test_legacy_metric_comparison_reproduction(self):
        bakery_path = ROOT / "examples" / "bakery.json"
        spec = decode(bakery_path.read_bytes())
        expected_legacy_obj = legacy_model(legacy_scene(spec, compute(spec)))

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "legacy-bakery"
            res = _run_cli(["model-scene", str(bakery_path), "--out", str(out)])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["mode"], "metric_comparison")
            self.assertEqual(res["issues"], [])
            self.assertEqual((out / "legacy-model.obj").read_bytes(), expected_legacy_obj)

            ev_map = decode((out / "evidence-map.json").read_bytes())
            self.assertIn("E-001@1", ev_map["by_ref"])
            self.assertIn("part:E-001", ev_map["by_ref"]["E-001@1"]["elements"])

    def test_evidence_map_supports_selective_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-map"
            _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])
            ev_map = decode((out / "evidence-map.json").read_bytes())
            self.assertEqual(ev_map["format"], "nexusmith/evidence-map@1")
            self.assertEqual(ev_map["module"], "model_scene")
            self.assertIn("UNK-301@1", ev_map["by_ref"])
            self.assertEqual(
                set(ev_map["by_ref"]["UNK-301@1"]["elements"]),
                {"part:PART-DUCT-01", "relation:REL-004", "annotation:ANN-002"},
            )
            self.assertIn("model.gltf", ev_map["by_ref"]["UNK-301@1"]["files"])
            self.assertIn("model.obj", ev_map["by_ref"]["UNK-301@1"]["files"])

    def test_changed_evidence_and_invalidated_asset_scope_after_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bay-exported"
            _run_cli(["model-scene", str(FIXTURE), "--out", str(out)])

            # 1. Evidence changed after export (updated revision ref F-101@2 and changed source note)
            changed = decode(FIXTURE.read_bytes())
            changed["evidence"]["F-101@2"] = copy.deepcopy(changed["evidence"]["F-101@1"])
            changed["evidence"]["F-101@2"]["source"] = "Fictional Rack Series-42 datasheet rev 2, p.2"
            changed["parts"][0]["dimension_refs"] = ["F-101@2"]
            changed["parts"][0]["dimensions"]["y"] = "2200"
            p_changed = Path(tmp) / "changed.json"
            p_changed.write_text(json.dumps(changed, ensure_ascii=False, indent=2), encoding="utf-8")

            rep_changed = _run_cli(["model-scene", str(p_changed), "--check", str(out)])
            self.assertEqual(rep_changed["status"], "needs_input")
            self.assertEqual(rep_changed["delivery"], "held")
            codes = {i["code"] for i in rep_changed["issues"]}
            self.assertIn("EVIDENCE_CHANGED", codes)
            self.assertIn("UNIT_SCALE_MISMATCH", codes)

            # 2. Asset scope invalidated after export (MAT-001 downgraded to internal)
            scoped = decode(FIXTURE.read_bytes())
            scoped["assets"][0]["scope"] = "internal"
            p_scoped = Path(tmp) / "scoped.json"
            p_scoped.write_text(json.dumps(scoped, ensure_ascii=False, indent=2), encoding="utf-8")

            rep_scoped = _run_cli(["model-scene", str(p_scoped), "--check", str(out)])
            self.assertEqual(rep_scoped["status"], "needs_input")
            self.assertEqual(rep_scoped["delivery"], "held")
            self.assertTrue(
                any(i["code"] == "ASSET_SCOPE_INVALIDATED" and i.get("asset_id") == "MAT-001" for i in rep_scoped["issues"])
            )

    def test_non_ascii_labels_roundtrip_and_swap_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = decode(FIXTURE.read_bytes())
            spec["title"] = "\u30e2\u30b8\u30e5\u30e9\u30fc\u51b7\u5374\u30d9\u30a4\u69cb\u6210"
            spec["parts"][0]["label"] = "\u4e3b\u8a08\u7b97\u30e9\u30c3\u30af"
            spec["parts"][1]["label"] = "\u30a4\u30f3\u30ed\u30a6\u51b7\u5374\u30e2\u30b8\u30e5\u30fc\u30eb"
            spec["annotations"][0]["text"] = "\u691c\u8a3c\u6e08\u307f 600 x 2000 x 1000 mm \u5916\u5f62"
            p_jp = Path(tmp) / "bay-jp.json"
            p_jp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            out = Path(tmp) / "bay-jp-out"
            res = _run_cli(["model-scene", str(p_jp), "--out", str(out)])
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["issues"], [])

            checked = _run_cli(["model-scene", str(p_jp), "--check", str(out)])
            self.assertEqual(checked["status"], "ok")

            # Swap non-ASCII labels in glTF and verify LABEL_SWAP detection
            scene_data = decode((out / "scene.json").read_bytes())
            gltf_doc = decode((out / "model.gltf").read_bytes())
            gltf_doc["nodes"][0]["extras"]["label"], gltf_doc["nodes"][1]["extras"]["label"] = (
                gltf_doc["nodes"][1]["extras"]["label"],
                gltf_doc["nodes"][0]["extras"]["label"],
            )
            issues = model_scene.inspect_gltf_bytes(json.dumps(gltf_doc, ensure_ascii=False).encode("utf-8"), scene_data)
            self.assertTrue(any(i["code"] == "LABEL_SWAP" for i in issues))


if __name__ == "__main__":
    unittest.main()
