"""Evidence-tracked explanatory 3D scenes with independent readback verification."""

import base64
import json
import math
import os
import re
import struct
from datetime import date
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .brief import Problem, compute, decode, digest, encoded, numeric, phrase, require
from .media_fonts import font_for
from .scene import model as legacy_model
from .scene import scene as legacy_scene
from .workspace import read_local

UNIT_TO_METERS = {
    "mm": Fraction(1, 1000),
    "cm": Fraction(1, 100),
    "m": Fraction(1, 1),
    "in": Fraction(254, 10000),
    "ft": Fraction(3048, 10000),
    "relative": Fraction(1, 1),
}

UNIT_FACTOR_HINTS = (
    (1000.0, "mm_vs_m (1000x)"),
    (0.001, "m_vs_mm (0.001x)"),
    (100.0, "cm_vs_m (100x)"),
    (0.01, "m_vs_cm (0.01x)"),
    (10.0, "cm_vs_mm (10x)"),
    (0.1, "mm_vs_cm (0.1x)"),
    (25.4, "in_vs_mm (25.4x)"),
    (1.0 / 25.4, "mm_vs_in (0.0394x)"),
    (0.0254, "in_vs_m (0.0254x)"),
    (1.0 / 0.0254, "m_vs_in (39.37x)"),
    (0.3048, "ft_vs_m (0.3048x)"),
    (1.0 / 0.3048, "m_vs_ft (3.2808x)"),
)

STATUS_STYLE = {
    ("known", "measured"): ("mat_known_measured", "#2B8A88", (0.169, 0.541, 0.533, 1.0)),
    ("known", "conceptual"): ("mat_known_conceptual", "#4A8FD1", (0.290, 0.561, 0.820, 1.0)),
    ("assumed", "measured"): ("mat_assumed", "#D9913B", (0.851, 0.569, 0.231, 1.0)),
    ("assumed", "conceptual"): ("mat_assumed", "#D9913B", (0.851, 0.569, 0.231, 1.0)),
    ("unknown", "measured"): ("mat_unknown_conceptual", "#D95B5B", (0.851, 0.357, 0.357, 0.55)),
    ("unknown", "conceptual"): ("mat_unknown_conceptual", "#D95B5B", (0.851, 0.357, 0.357, 0.55)),
}

BOX_TRIS = (
    (0, 3, 2), (0, 2, 1),
    (4, 5, 6), (4, 6, 7),
    (0, 1, 5), (0, 5, 4),
    (1, 2, 6), (1, 6, 5),
    (2, 3, 7), (2, 7, 6),
    (3, 0, 4), (3, 4, 7),
)

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}@[0-9]+$")


def configure(commands):
    p = commands.add_parser(
        "model-scene",
        help="Build or independently verify an evidence-tracked explanatory 3D scene",
    )
    p.add_argument("input", type=Path, help="Scene specification JSON or legacy proposal brief JSON")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path, help="New output directory for generated 3D scene package")
    target.add_argument("--check", type=Path, help="Existing output directory to read back and verify")
    p.add_argument(
        "--reexported",
        type=Path,
        help="Optional re-exported .obj or .gltf file to verify against --check",
    )
    p.set_defaults(handler=run_cli)


def _write_new_bytes(folder: Path, name: str, data: bytes):
    require(Path(name).name == name and name not in ("", ".", ".."), "UNSAFE_FILE", name)
    fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def _parse_scale_ratio(text: str) -> Fraction:
    require(isinstance(text, str) and ":" in text, "INVALID_SCALE", "scale.ratio")
    left, sep, right = text.partition(":")
    require(sep == ":" and left and right, "INVALID_SCALE", "scale.ratio")
    num = numeric(left.strip(), "scale.ratio")
    den = numeric(right.strip(), "scale.ratio")
    require(num is not None and den is not None and num > 0 and den > 0, "INVALID_SCALE", "scale.ratio")
    return num / den


def _parse_vec3(mapping, path, *, positive=False):
    require(isinstance(mapping, dict) and set(mapping) == {"x", "y", "z"}, "INVALID_VECTOR", path)
    vals = {}
    for axis in ("x", "y", "z"):
        val = numeric(str(mapping[axis]), f"{path}.{axis}")
        require(val is not None, "INVALID_VECTOR", f"{path}.{axis}")
        if positive:
            require(val > 0, "INVALID_DIMENSION", f"{path}.{axis}")
        vals[axis] = val
    return vals


def _is_legacy_brief(data: dict) -> bool:
    return (
        isinstance(data, dict)
        and "nodes" in data
        and "metrics" in data
        and "flow" in data
        and "parts" not in data
    )


def _from_legacy_brief(spec: dict) -> tuple[dict, dict]:
    """Reproduce the legacy metric comparison model in the extended scene format."""
    report = compute(spec)
    legacy_data = legacy_scene(spec, report)
    evidence = {}
    for row in report["rows"].values():
        ref = row["ref"]
        kind = "fact" if row["type"] == "fact" else "assumption"
        evidence[ref] = {
            "kind": kind,
            "source": row.get("source") or (", ".join(row["basis_refs"]) or "Calculated metric"),
            "scope": row.get("scope", spec.get("scope", "internal")),
            "verified": row["type"] == "fact" and row["exact"] is not None,
            "note": f"{row['label']}: {row['display']} ({row['unit']})",
        }
    items = legacy_data["metrics"]
    parts = []
    for i, item in enumerate(items):
        row = report["rows"][item["id"]]
        ref = row["ref"]
        x_center = Fraction(24, 10) * (Fraction(i) - Fraction(len(items) - 1, 2))
        height_val = Fraction(item["height"]).limit_denominator(10**6)
        abs_h = abs(height_val) if height_val != 0 else Fraction(1, 100)
        y_center = height_val / 2
        dim_status = "assumed"
        parts.append(
            {
                "id": item["id"],
                "label": f"{item['label']} ({item['text']})",
                "category": "metric_bar",
                "shape": "box",
                "dimension_status": dim_status,
                "placement_status": "conceptual",
                "dimensions": {
                    "x": "1.44",
                    "y": f"{float(abs_h):.7f}",
                    "z": "1.44",
                },
                "position": {
                    "x": f"{float(x_center):.7f}",
                    "y": f"{float(y_center):.7f}",
                    "z": "0",
                },
                "dimension_refs": [ref],
                "placement_refs": [ref],
                "asset_refs": ["MAT-LEGACY-001"],
                "notes": [
                    f"Legacy metric comparison bar: {item['label']} = {item['text']} (unit: {item['unit']}).",
                    legacy_data["scale"],
                ],
                "metric": {
                    "unit": item["unit"],
                    "exact": item["value"],
                    "display": item["text"],
                    "height": item["height"],
                },
            }
        )
    relations = []
    for i in range(len(items) - 1):
        relations.append(
            {
                "id": f"REL-METRIC-{i + 1:02d}",
                "from": items[i]["id"],
                "to": items[i + 1]["id"],
                "kind": "adjacent_to",
                "label": f"Metric sequence {i + 1} -> {i + 2}",
                "evidence_refs": [report["rows"][items[i]["id"]]["ref"], report["rows"][items[i + 1]["id"]]["ref"]],
            }
        )
    annotations = [
        {
            "id": f"ANN-METRIC-{i + 1:02d}",
            "target": item["id"],
            "text": f"{item['label']}: {item['text']} [{report['rows'][item['id']]['ref']}]",
            "evidence_refs": [report["rows"][item["id"]]["ref"]],
        }
        for i, item in enumerate(items)
    ]
    audience = spec.get("scope", "internal")
    converted = {
        "format": "nexusmith/model-scene-input@1",
        "mode": "metric_comparison",
        "title": spec["title"],
        "purpose": "Legacy metric comparison 3D bar visualization; relative scale per unit, not CAD",
        "audience": audience,
        "revision": 1,
        "unit": "relative",
        "scale": {
            "ratio": "1:1",
            "export_unit": "relative",
            "note": legacy_data["scale"],
        },
        "orientation": {"up_axis": "Y", "forward_axis": "-Z", "handedness": "right"},
        "delivery": {
            "viewing_formats": ["gltf", "preview_png", "viewer_html"],
            "editable_formats": ["obj", "scene_json"],
            "precision_guarantee": False,
        },
        "evidence": evidence,
        "assets": [
            {
                "id": "MAT-LEGACY-001",
                "name": "Synthetic metric comparison prism material",
                "kind": "procedural_geometry",
                "license": "MIT",
                "attribution": "Generated locally by nexusmith",
                "scope": audience,
                "allowed_uses": ["internal_review", "customer_proposal"],
                "status": "approved",
                "expires_on": None,
                "restrictions": "Relative metric visualization only; different units are not comparable by height.",
            }
        ],
        "parts": parts,
        "relations": relations,
        "annotations": annotations,
    }
    return converted, legacy_data


def build_scene_model(raw_spec: dict, *, as_of: str | None = None) -> tuple[dict, dict | None]:
    """Validate input specification and compile the canonical editable scene model."""
    legacy_data = None
    if _is_legacy_brief(raw_spec):
        spec, legacy_data = _from_legacy_brief(raw_spec)
    else:
        spec = raw_spec

    require(isinstance(spec, dict), "INVALID_REQUEST")
    mode = spec.get("mode", "equipment")
    require(mode in ("equipment", "metric_comparison"), "INVALID_REQUEST", "mode")
    require(phrase(spec.get("title"), 120), "INVALID_REQUEST", "title")
    require(phrase(spec.get("purpose"), 240), "INVALID_REQUEST", "purpose")
    audience = spec.get("audience", "internal")
    require(audience in ("internal", "customer"), "INVALID_REQUEST", "audience")
    revision = spec.get("revision", 1)
    require(type(revision) is int and revision >= 1, "INVALID_REQUEST", "revision")

    source_unit = spec.get("unit")
    require(source_unit in UNIT_TO_METERS, "UNSUPPORTED_UNIT", "unit")
    scale_spec = spec.get("scale")
    require(isinstance(scale_spec, dict), "INVALID_SCALE", "scale")
    scale_ratio_str = scale_spec.get("ratio", "1:1")
    scale_factor = _parse_scale_ratio(scale_ratio_str)
    export_unit = scale_spec.get("export_unit", "relative" if source_unit == "relative" else "m")
    require(export_unit in UNIT_TO_METERS, "UNSUPPORTED_UNIT", "scale.export_unit")
    if source_unit == "relative":
        require(export_unit == "relative", "UNIT_MISMATCH", "scale.export_unit")
    else:
        require(export_unit != "relative", "UNIT_MISMATCH", "scale.export_unit")
    require(phrase(scale_spec.get("note"), 240), "INVALID_SCALE", "scale.note")

    orientation = spec.get("orientation")
    require(isinstance(orientation, dict), "INVALID_ORIENTATION", "orientation")
    up_axis = orientation.get("up_axis", "Y")
    forward_axis = orientation.get("forward_axis", "-Z")
    handedness = orientation.get("handedness", "right")
    require(up_axis in ("Y", "Z"), "INVALID_ORIENTATION", "orientation.up_axis")
    require(forward_axis in ("-Z", "+Z", "-Y", "+Y"), "INVALID_ORIENTATION", "orientation.forward_axis")
    require(handedness in ("right", "left"), "INVALID_ORIENTATION", "orientation.handedness")

    delivery = spec.get("delivery") or {}
    require(isinstance(delivery, dict), "INVALID_REQUEST", "delivery")
    require(
        delivery.get("precision_guarantee", False) is False,
        "PRECISION_NOT_GUARANTEED",
        "delivery.precision_guarantee",
    )
    viewing_formats = delivery.get("viewing_formats", ["gltf", "preview_png", "viewer_html"])
    editable_formats = delivery.get("editable_formats", ["obj", "scene_json"])
    require(
        isinstance(viewing_formats, list)
        and set(viewing_formats) <= {"gltf", "preview_png", "viewer_html"},
        "UNSUPPORTED_FORMAT",
        "delivery.viewing_formats",
    )
    require(
        isinstance(editable_formats, list)
        and set(editable_formats) <= {"obj", "scene_json"},
        "UNSUPPORTED_FORMAT",
        "delivery.editable_formats",
    )

    evidence = spec.get("evidence")
    require(isinstance(evidence, dict) and len(evidence) >= 1, "MISSING_EVIDENCE", "evidence")
    for ref, entry in evidence.items():
        require(REF_RE.fullmatch(ref), "INVALID_REFERENCE", f"evidence.{ref}")
        require(
            isinstance(entry, dict)
            and entry.get("kind") in ("fact", "assumption", "unknown")
            and phrase(entry.get("source"), 240)
            and entry.get("scope") in ("internal", "customer")
            and type(entry.get("verified")) is bool,
            "INVALID_EVIDENCE",
            f"evidence.{ref}",
        )
        if audience == "customer":
            require(entry["scope"] == "customer", "SCOPE_VIOLATION", f"evidence.{ref}", status="denied")

    assets_raw = spec.get("assets")
    require(isinstance(assets_raw, list) and len(assets_raw) >= 1, "MISSING_ASSET_RIGHTS", "assets")
    assets = {}
    check_day = date.fromisoformat(as_of) if as_of else date.today()
    use = "customer_proposal" if audience == "customer" else "internal_review"
    for item in assets_raw:
        require(isinstance(item, dict) and ID_RE.fullmatch(str(item.get("id", ""))), "INVALID_ASSET", "assets")
        aid = item["id"]
        require(aid not in assets, "DUPLICATE_ASSET", f"assets.{aid}")
        require(
            phrase(item.get("name"), 140)
            and item.get("kind") in ("procedural_geometry", "texture", "reference_mesh", "font")
            and phrase(item.get("license"), 100)
            and phrase(item.get("attribution"), 160)
            and item.get("scope") in ("internal", "customer")
            and isinstance(item.get("allowed_uses"), list)
            and bool(item["allowed_uses"])
            and item.get("status") in ("approved", "restricted", "unlicensed", "expired")
            and phrase(item.get("restrictions"), 240),
            "INVALID_ASSET",
            f"assets.{aid}",
        )
        require(item["status"] == "approved", "ASSET_NOT_APPROVED", f"assets.{aid}", status="denied")
        require(use in item["allowed_uses"], "ASSET_USE_DENIED", f"assets.{aid}", status="denied")
        if audience == "customer":
            require(item["scope"] == "customer", "SCOPE_VIOLATION", f"assets.{aid}", status="denied")
        expires = item.get("expires_on")
        if expires is not None:
            exp_date = date.fromisoformat(expires)
            require(exp_date >= check_day, "ASSET_EXPIRED", f"assets.{aid}", status="denied")
        assets[aid] = item

    parts_raw = spec.get("parts")
    require(isinstance(parts_raw, list) and 1 <= len(parts_raw) <= 200, "INVALID_REQUEST", "parts")
    unit_conv = (UNIT_TO_METERS[source_unit] / UNIT_TO_METERS[export_unit]) * scale_factor

    parts = []
    seen_parts = set()
    for p in parts_raw:
        require(isinstance(p, dict), "INVALID_PART", "parts")
        pid = p.get("id", "")
        require(isinstance(pid, str) and ID_RE.fullmatch(pid), "INVALID_PART", f"parts.{pid}")
        require(pid not in seen_parts, "DUPLICATE_PART", f"parts.{pid}")
        seen_parts.add(pid)
        require(phrase(p.get("label"), 120), "INVALID_PART", f"parts.{pid}.label")
        require(phrase(p.get("category", "component"), 60), "INVALID_PART", f"parts.{pid}.category")
        shape = p.get("shape", "box")
        require(shape in ("box", "cylinder"), "UNSUPPORTED_SHAPE", f"parts.{pid}.shape")

        dim_status = p.get("dimension_status")
        place_status = p.get("placement_status")
        require(dim_status in ("known", "assumed", "unknown"), "INVALID_PART", f"parts.{pid}.dimension_status")
        require(place_status in ("measured", "conceptual"), "INVALID_PART", f"parts.{pid}.placement_status")

        dim_refs = p.get("dimension_refs")
        place_refs = p.get("placement_refs")
        asset_refs = p.get("asset_refs")
        require(
            isinstance(dim_refs, list) and dim_refs and all(r in evidence for r in dim_refs),
            "UNBOUND_PART",
            f"parts.{pid}.dimension_refs",
        )
        require(
            isinstance(place_refs, list) and place_refs and all(r in evidence for r in place_refs),
            "UNBOUND_PART",
            f"parts.{pid}.placement_refs",
        )
        require(
            isinstance(asset_refs, list) and asset_refs and all(a in assets for a in asset_refs),
            "MISSING_ASSET_RIGHTS",
            f"parts.{pid}.asset_refs",
        )

        if dim_status == "known":
            require(
                any(evidence[r]["kind"] == "fact" and evidence[r]["verified"] for r in dim_refs),
                "UNVERIFIED_KNOWN_DIMENSION",
                f"parts.{pid}",
            )
            raw_dims = _parse_vec3(p.get("dimensions"), f"parts.{pid}.dimensions", positive=True)
            is_placeholder = False
        elif dim_status == "assumed":
            raw_dims = _parse_vec3(p.get("dimensions"), f"parts.{pid}.dimensions", positive=True)
            is_placeholder = False
        else:
            require(p.get("dimensions") is None, "INVALID_UNKNOWN_DIMENSION", f"parts.{pid}.dimensions")
            require(
                any(evidence[r]["kind"] == "unknown" for r in dim_refs),
                "MISSING_UNKNOWN_EVIDENCE",
                f"parts.{pid}",
            )
            raw_dims = _parse_vec3(
                p.get("placeholder_dimensions"), f"parts.{pid}.placeholder_dimensions", positive=True
            )
            is_placeholder = True

        if place_status == "measured":
            require(
                any(evidence[r]["kind"] == "fact" and evidence[r]["verified"] for r in place_refs),
                "UNVERIFIED_MEASURED_PLACEMENT",
                f"parts.{pid}",
            )

        raw_pos = _parse_vec3(p.get("position"), f"parts.{pid}.position", positive=False)
        rot_raw = p.get("rotation_deg", {"x": "0", "y": "0", "z": "0"})
        rot = _parse_vec3(rot_raw, f"parts.{pid}.rotation_deg", positive=False)

        exp_dims = {axis: round(float(raw_dims[axis] * unit_conv), 7) for axis in ("x", "y", "z")}
        exp_pos = {axis: round(float(raw_pos[axis] * unit_conv), 7) for axis in ("x", "y", "z")}

        notes = list(p.get("notes", []))
        require(all(phrase(n, 240) for n in notes), "INVALID_NOTE", f"parts.{pid}.notes")
        disclaimers = []
        if dim_status == "assumed":
            disclaimers.append("ASSUMED dimensions: unconfirmed; accuracy is not guaranteed.")
        elif dim_status == "unknown":
            disclaimers.append("UNKNOWN dimensions: conceptual placeholder only; accuracy is not guaranteed.")
        if place_status == "conceptual":
            disclaimers.append("CONCEPTUAL placement: illustrative layout only, not a surveyed coordinate.")

        mat_name, color_hex, _ = STATUS_STYLE[(dim_status, place_status)]
        all_refs = list(dict.fromkeys([*dim_refs, *place_refs]))
        part_record = {
            "id": pid,
            "label": p["label"],
            "category": p.get("category", "component"),
            "shape": shape,
            "dimension_status": dim_status,
            "placement_status": place_status,
            "conceptual_placement": place_status == "conceptual",
            "is_placeholder": is_placeholder,
            "accuracy_guaranteed": False,
            "source_dimensions": (
                None if dim_status == "unknown" else {k: str(raw_dims[k]) for k in ("x", "y", "z")}
            ),
            "placeholder_dimensions": (
                {k: str(raw_dims[k]) for k in ("x", "y", "z")} if dim_status == "unknown" else None
            ),
            "source_position": {k: str(raw_pos[k]) for k in ("x", "y", "z")},
            "export_dimensions": exp_dims,
            "export_position": exp_pos,
            "rotation_deg": {k: float(rot[k]) for k in ("x", "y", "z")},
            "dimension_refs": dim_refs,
            "placement_refs": place_refs,
            "evidence_refs": all_refs,
            "asset_refs": asset_refs,
            "material": mat_name,
            "color": p.get("color", color_hex),
            "notes": notes,
            "disclaimers": disclaimers,
        }
        if "metric" in p:
            part_record["metric"] = p["metric"]
        parts.append(part_record)

    relations_raw = spec.get("relations", [])
    require(isinstance(relations_raw, list), "INVALID_RELATION", "relations")
    relations = []
    seen_rels = set()
    for rel in relations_raw:
        require(isinstance(rel, dict), "INVALID_RELATION", "relations")
        rid = rel.get("id", "")
        require(isinstance(rid, str) and ID_RE.fullmatch(rid) and rid not in seen_rels, "INVALID_RELATION", rid)
        seen_rels.add(rid)
        require(
            rel.get("from") in seen_parts
            and rel.get("to") in seen_parts
            and rel["from"] != rel["to"]
            and rel.get("kind") in (
                "mounted_on", "connected_to", "cooled_by", "powered_by",
                "adjacent_to", "clearance_for", "monitors",
            )
            and phrase(rel.get("label"), 140)
            and isinstance(rel.get("evidence_refs"), list)
            and rel["evidence_refs"]
            and all(r in evidence for r in rel["evidence_refs"]),
            "INVALID_RELATION",
            rid,
        )
        relations.append(
            {
                "id": rid,
                "from": rel["from"],
                "to": rel["to"],
                "kind": rel["kind"],
                "label": rel["label"],
                "evidence_refs": rel["evidence_refs"],
            }
        )

    annotations_raw = spec.get("annotations", [])
    require(isinstance(annotations_raw, list), "INVALID_ANNOTATION", "annotations")
    annotations = []
    seen_anns = set()
    valid_targets = seen_parts | seen_rels
    for ann in annotations_raw:
        require(isinstance(ann, dict), "INVALID_ANNOTATION", "annotations")
        aid = ann.get("id", "")
        require(isinstance(aid, str) and ID_RE.fullmatch(aid) and aid not in seen_anns, "INVALID_ANNOTATION", aid)
        seen_anns.add(aid)
        require(
            ann.get("target") in valid_targets
            and phrase(ann.get("text"), 240)
            and isinstance(ann.get("evidence_refs"), list)
            and ann["evidence_refs"]
            and all(r in evidence for r in ann["evidence_refs"]),
            "INVALID_ANNOTATION",
            aid,
        )
        annotations.append(
            {
                "id": aid,
                "target": ann["target"],
                "text": ann["text"],
                "evidence_refs": ann["evidence_refs"],
            }
        )

    scene_data = {
        "format": "nexusmith/model-scene@1",
        "mode": mode,
        "title": spec["title"],
        "purpose": spec["purpose"],
        "audience": audience,
        "revision": revision,
        "accuracy_guaranteed": False,
        "disclaimer": (
            "Explanatory 3D visualization only. Not for manufacturing CAD. "
            "Assumed, unknown, and conceptual placements do not guarantee geometric accuracy."
        ),
        "units": {
            "source_unit": source_unit,
            "export_unit": export_unit,
            "scale_ratio": scale_ratio_str,
            "scale_factor": float(scale_factor),
            "note": scale_spec["note"],
        },
        "orientation": {
            "up_axis": up_axis,
            "forward_axis": forward_axis,
            "handedness": handedness,
        },
        "delivery": {
            "viewing_formats": viewing_formats,
            "editable_formats": editable_formats,
            "precision_guarantee": False,
        },
        "summary": {
            "total_parts": len(parts),
            "known_dimensions": sum(p["dimension_status"] == "known" for p in parts),
            "assumed_dimensions": sum(p["dimension_status"] == "assumed" for p in parts),
            "unknown_dimensions": sum(p["dimension_status"] == "unknown" for p in parts),
            "measured_placements": sum(p["placement_status"] == "measured" for p in parts),
            "conceptual_placements": sum(p["placement_status"] == "conceptual" for p in parts),
        },
        "parts": parts,
        "relations": relations,
        "annotations": annotations,
        "evidence": evidence,
        "assets": assets,
    }
    return scene_data, legacy_data


def _rotate_xyz(vx, vy, vz, rx_deg, ry_deg, rz_deg):
    if rx_deg == 0 and ry_deg == 0 and rz_deg == 0:
        return vx, vy, vz
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    vy, vz = vy * cx - vz * sx, vy * sx + vz * cx
    cy, sy = math.cos(ry), math.sin(ry)
    vx, vz = vx * cy + vz * sy, -vx * sy + vz * cy
    cz, sz = math.cos(rz), math.sin(rz)
    vx, vy = vx * cz - vy * sz, vx * sz + vy * cz
    return vx, vy, vz


def part_mesh(part: dict) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Generate deterministic triangle mesh vertices and indices in export coordinates."""
    dx = part["export_dimensions"]["x"]
    dy = part["export_dimensions"]["y"]
    dz = part["export_dimensions"]["z"]
    px = part["export_position"]["x"]
    py = part["export_position"]["y"]
    pz = part["export_position"]["z"]
    rx = part["rotation_deg"]["x"]
    ry = part["rotation_deg"]["y"]
    rz = part["rotation_deg"]["z"]
    hx, hy, hz = dx / 2.0, dy / 2.0, dz / 2.0

    if part["shape"] == "box":
        local_verts = [
            (-hx, -hy, hz), (hx, -hy, hz), (hx, -hy, -hz), (-hx, -hy, -hz),
            (-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz),
        ]
        tris = list(BOX_TRIS)
    else:
        # 12-segment cylinder hits exact +/-hx and +/-hz extrema at 0, 90, 180, 270 deg.
        segs = 12
        local_verts = []
        for y in (-hy, hy):
            for k in range(segs):
                theta = 2.0 * math.pi * k / segs
                local_verts.append((hx * math.cos(theta), y, hz * math.sin(theta)))
        bottom_center = len(local_verts)
        local_verts.append((0.0, -hy, 0.0))
        top_center = len(local_verts)
        local_verts.append((0.0, hy, 0.0))
        tris = []
        for k in range(segs):
            nxt = (k + 1) % segs
            b0, b1 = k, nxt
            t0, t1 = segs + k, segs + nxt
            tris.append((b0, b1, t1))
            tris.append((b0, t1, t0))
            tris.append((bottom_center, b1, b0))
            tris.append((top_center, t0, t1))

    verts = []
    for vx, vy, vz in local_verts:
        rxv, ryv, rzv = _rotate_xyz(vx, vy, vz, rx, ry, rz)
        verts.append((round(px + rxv, 7), round(py + ryv, 7), round(pz + rzv, 7)))
    return verts, tris


def render_mtl() -> bytes:
    lines = ["# nexusmith/model-scene@1 materials"]
    emitted = set()
    for mat_name, _, rgba in STATUS_STYLE.values():
        if mat_name in emitted:
            continue
        emitted.add(mat_name)
        r, g, b, a = rgba
        lines.extend(
            [
                f"newmtl {mat_name}",
                f"Ka {r * 0.25:.4f} {g * 0.25:.4f} {b * 0.25:.4f}",
                f"Kd {r:.4f} {g:.4f} {b:.4f}",
                "Ks 0.1500 0.1500 0.1500",
                f"d {a:.4f}",
                "",
            ]
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def render_obj(scene_data: dict) -> bytes:
    u = scene_data["units"]
    o = scene_data["orientation"]
    lines = [
        "# nexusmith/model-scene@1",
        f"# mode: {scene_data['mode']}",
        f"# unit: {u['export_unit']}",
        f"# source_unit: {u['source_unit']}",
        f"# scale: {u['scale_ratio']}",
        f"# up_axis: {o['up_axis']}",
        f"# forward_axis: {o['forward_axis']}",
        f"# handedness: {o['handedness']}",
        "# accuracy_guaranteed: false",
        "mtllib model.mtl",
    ]
    vertex_offset = 1
    for part in scene_data["parts"]:
        verts, tris = part_mesh(part)
        lines.extend(
            [
                f"# part_id: {part['id']}",
                f"# label: {part['label']}",
                f"# dimension_status: {part['dimension_status']}",
                f"# placement_status: {part['placement_status']}",
                f"# evidence_refs: {', '.join(part['evidence_refs'])}",
                f"o {part['id']}",
                f"usemtl {part['material']}",
            ]
        )
        lines.extend(f"v {x:.7f} {y:.7f} {z:.7f}" for x, y, z in verts)
        lines.extend(
            f"f {vertex_offset + a} {vertex_offset + b} {vertex_offset + c}" for a, b, c in tris
        )
        vertex_offset += len(verts)
    return ("\n".join(lines) + "\n").encode("utf-8")


def render_gltf(scene_data: dict) -> bytes:
    """Emit a self-contained, spec-compliant glTF 2.0 JSON with embedded binary buffer."""
    blob = bytearray()
    buffer_views = []
    accessors = []
    meshes = []
    nodes = []

    mat_index = {}
    materials = []
    for mat_name, _, rgba in STATUS_STYLE.values():
        if mat_name in mat_index:
            continue
        mat_index[mat_name] = len(materials)
        mat_def = {
            "name": mat_name,
            "pbrMetallicRoughness": {
                "baseColorFactor": [round(c, 4) for c in rgba],
                "metallicFactor": 0.1,
                "roughnessFactor": 0.75,
            },
        }
        if rgba[3] < 1.0:
            mat_def["alphaMode"] = "BLEND"
        materials.append(mat_def)

    def _pad4():
        rem = len(blob) % 4
        if rem:
            blob.extend(b"\x00" * (4 - rem))

    for part in scene_data["parts"]:
        verts, tris = part_mesh(part)
        _pad4()
        pos_offset = len(blob)
        for x, y, z in verts:
            blob.extend(struct.pack("<fff", x, y, z))
        pos_len = len(blob) - pos_offset
        pos_bv = len(buffer_views)
        buffer_views.append(
            {"buffer": 0, "byteOffset": pos_offset, "byteLength": pos_len, "target": 34962}
        )
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        zs = [v[2] for v in verts]
        pos_acc = len(accessors)
        accessors.append(
            {
                "bufferView": pos_bv,
                "componentType": 5126,
                "count": len(verts),
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            }
        )

        _pad4()
        idx_offset = len(blob)
        flat_indices = [idx for tri in tris for idx in tri]
        for idx in flat_indices:
            blob.extend(struct.pack("<H", idx))
        idx_len = len(blob) - idx_offset
        idx_bv = len(buffer_views)
        buffer_views.append(
            {"buffer": 0, "byteOffset": idx_offset, "byteLength": idx_len, "target": 34963}
        )
        idx_acc = len(accessors)
        accessors.append(
            {
                "bufferView": idx_bv,
                "componentType": 5123,
                "count": len(flat_indices),
                "type": "SCALAR",
                "min": [min(flat_indices)],
                "max": [max(flat_indices)],
            }
        )

        mesh_idx = len(meshes)
        meshes.append(
            {
                "name": part["id"],
                "primitives": [
                    {
                        "attributes": {"POSITION": pos_acc},
                        "indices": idx_acc,
                        "material": mat_index[part["material"]],
                    }
                ],
            }
        )
        nodes.append(
            {
                "name": part["id"],
                "mesh": mesh_idx,
                "extras": {
                    "part_id": part["id"],
                    "label": part["label"],
                    "dimension_status": part["dimension_status"],
                    "placement_status": part["placement_status"],
                    "conceptual_placement": part["conceptual_placement"],
                    "evidence_refs": part["evidence_refs"],
                    "accuracy_guaranteed": False,
                },
            }
        )

    uri = "data:application/octet-stream;base64," + base64.b64encode(bytes(blob)).decode("ascii")
    doc = {
        "asset": {
            "version": "2.0",
            "generator": "nexusmith/model_scene",
            "extras": {
                "format": "nexusmith/model-scene@1",
                "title": scene_data["title"],
                "revision": scene_data["revision"],
                "unit": scene_data["units"]["export_unit"],
                "source_unit": scene_data["units"]["source_unit"],
                "scale": scene_data["units"]["scale_ratio"],
                "up_axis": scene_data["orientation"]["up_axis"],
                "forward_axis": scene_data["orientation"]["forward_axis"],
                "handedness": scene_data["orientation"]["handedness"],
                "accuracy_guaranteed": False,
            },
        },
        "scene": 0,
        "scenes": [{"name": scene_data["title"], "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "buffers": [{"byteLength": len(blob), "uri": uri}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _shade_hex(hex_color: str, factor: float) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (
        max(0, min(255, int(r * factor))),
        max(0, min(255, int(g * factor))),
        max(0, min(255, int(b * factor))),
    )


def render_preview_png(scene_data: dict) -> bytes:
    """Render an annotated isometric preview PNG with status legend and disclaimer."""
    im = Image.new("RGB", (1280, 720), "#0F2233")
    draw = ImageDraw.Draw(im)
    f_title = font_for(scene_data["title"], ImageFont.load_default(size=26), "title")
    f_sub = ImageFont.load_default(size=15)
    f_small = ImageFont.load_default(size=13)

    # Header and disclaimer bar
    draw.rectangle((0, 0, 1280, 74), fill="#132D42")
    draw.text((28, 12), f"NEXUSMITH 3D  /  {scene_data['title']}", font=f_title, fill="#E3FAF3")
    u = scene_data["units"]
    o = scene_data["orientation"]
    draw.text(
        (28, 46),
        f"Source unit: {u['source_unit']}  |  Export: {u['export_unit']}  |  Scale: {u['scale_ratio']}  |  "
        f"Orientation: {o['up_axis']}-up ({o['handedness']})  |  EXPLANATORY ONLY - ACCURACY NOT GUARANTEED",
        font=f_small,
        fill="#F5C36A",
    )

    # Compute overall bounds
    all_verts = []
    part_meshes = {}
    for p in scene_data["parts"]:
        verts, tris = part_mesh(p)
        part_meshes[p["id"]] = (verts, tris)
        all_verts.extend(verts)
    xs = [v[0] for v in all_verts] or [0.0]
    ys = [v[1] for v in all_verts] or [0.0]
    zs = [v[2] for v in all_verts] or [0.0]
    cx, cy, cz = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2
    span = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), 0.5)
    zoom = 380.0 / span

    angle = math.radians(-32)
    ca, sa = math.cos(angle), math.sin(angle)
    view_cx, view_cy = 430, 410

    def project(x, y, z):
        dx, dy, dz = x - cx, y - cy, z - cz
        rx = dx * ca - dz * sa
        rz = dx * sa + dz * ca
        sx = view_cx + zoom * rx
        sy = view_cy + zoom * (0.34 * rz - 0.90 * dy)
        depth = rz + 0.25 * dy
        return sx, sy, depth

    # Floor reference grid at y = min(ys)
    floor_y = min(ys)
    for k in range(-2, 3):
        t = k * span * 0.25
        p0 = project(cx - span * 0.6, floor_y, cz + t)
        p1 = project(cx + span * 0.6, floor_y, cz + t)
        draw.line([p0[:2], p1[:2]], fill="#1E3C54", width=1)
        q0 = project(cx + t, floor_y, cz - span * 0.6)
        q1 = project(cx + t, floor_y, cz + span * 0.6)
        draw.line([q0[:2], q1[:2]], fill="#1E3C54", width=1)

    # Draw triangles depth-sorted
    polygons = []
    for p in scene_data["parts"]:
        verts, tris = part_meshes[p["id"]]
        proj = [project(*v) for v in verts]
        outline = "#FFD08A" if p["dimension_status"] != "known" or p["conceptual_placement"] else "#0D1E2C"
        for idx, (a, b, c) in enumerate(tris):
            pts = [proj[a], proj[b], proj[c]]
            depth = (pts[0][2] + pts[1][2] + pts[2][2]) / 3.0
            shade = 0.72 + 0.28 * ((idx % 3) / 2.0)
            polygons.append((depth, [pt[:2] for pt in pts], _shade_hex(p["color"], shade), outline))

    for _, poly, fill_rgb, outline in sorted(polygons, key=lambda item: item[0]):
        draw.polygon(poly, fill=fill_rgb, outline=outline)

    # Relation connectors
    pos_by_id = {p["id"]: p["export_position"] for p in scene_data["parts"]}
    for rel in scene_data["relations"]:
        a = pos_by_id[rel["from"]]
        b = pos_by_id[rel["to"]]
        pa = project(a["x"], a["y"], a["z"])
        pb = project(b["x"], b["y"], b["z"])
        draw.line([pa[:2], pb[:2]], fill="#9BE8D8", width=2)

    # Part callout labels on 3D view
    for p in scene_data["parts"]:
        pos = p["export_position"]
        px, py, _ = project(pos["x"], pos["y"], pos["z"])
        tag = p["id"]
        if p["dimension_status"] != "known":
            tag += f" [{p['dimension_status'].upper()}]"
        draw.text((px, py - 8), tag, font=f_small, fill="#FFFFFF", anchor="mm")

    # Orientation triad
    ox, oy = 68, 650
    draw.line([(ox, oy), (ox + 36, oy + 10)], fill="#FF6B6B", width=2)
    draw.text((ox + 42, oy + 4), "+X", font=f_small, fill="#FF6B6B")
    draw.line([(ox, oy), (ox, oy - 38)], fill="#6BFF95", width=2)
    draw.text((ox - 8, oy - 54), "+Y up", font=f_small, fill="#6BFF95")
    draw.line([(ox, oy), (ox - 28, oy + 18)], fill="#6BB6FF", width=2)
    draw.text((ox - 52, oy + 18), "+Z", font=f_small, fill="#6BB6FF")

    # Right inspector panel
    draw.rectangle((860, 74, 1280, 720), fill="#13293B")
    draw.line([(860, 74), (860, 720)], fill="#2A4C66", width=2)
    draw.text((880, 92), "PARTS & EVIDENCE TRACEABILITY", font=f_sub, fill="#A5F0DC")
    y = 122
    for p in scene_data["parts"][:8]:
        draw.rectangle((880, y + 3, 892, y + 15), fill=p["color"])
        label_font = font_for(p["label"], f_small, f"parts.{p['id']}.label")
        draw.text((902, y), f"{p['id']}  {p['label'][:24]}", font=label_font, fill="#FFFFFF")
        status_line = f"dim={p['dimension_status']} | place={p['placement_status']} | {','.join(p['evidence_refs'])}"
        draw.text((902, y + 17), status_line[:48], font=f_small, fill="#B6CDD9")
        if p["dimension_status"] == "unknown":
            dim_line = "dims: UNKNOWN (placeholder only)"
        else:
            sd = p["source_dimensions"]
            dim_line = f"dims: {sd['x']} x {sd['y']} x {sd['z']} {u['source_unit']}"
        draw.text((902, y + 34), dim_line[:48], font=f_small, fill="#F5C36A" if p["dimension_status"] != "known" else "#88D8C8")
        y += 62

    # Legend at bottom right (2x2 grid)
    draw.text((880, 642), "Legend:", font=f_small, fill="#A5F0DC")
    legend = [
        ("#2B8A88", "Known + Measured"),
        ("#4A8FD1", "Known + Conceptual"),
        ("#D9913B", "Assumed"),
        ("#D95B5B", "Unknown (Placeholder)"),
    ]
    for idx, (col, txt) in enumerate(legend):
        lx = 880 + (idx % 2) * 195
        ly = 664 + (idx // 2) * 22
        draw.rectangle((lx, ly + 2, lx + 10, ly + 12), fill=col)
        draw.text((lx + 15, ly), txt, font=f_small, fill="#D9E8F0")

    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


VIEWER_HTML = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<title>Nexusmith Explanatory 3D Viewer</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0e2030;color:#eaf4f7;font:14px/1.45 system-ui}
header{padding:16px 24px;background:#132d42;border-bottom:2px solid #2b8a88}
h1{margin:0 0 6px;font-size:22px}.warn{color:#f5c36a;font-weight:600}
main{display:grid;grid-template-columns:minmax(340px,1.4fr) 1fr;gap:16px;padding:16px 24px}
section{background:#13293b;border-radius:8px;padding:16px}
canvas{width:100%;height:420px;background:#0b1a27;border-radius:6px;display:block}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:6px 8px;border-bottom:1px solid #25455c;text-align:left}
.badge{display:inline-block;padding:2px 6px;border-radius:4px;font-size:11px;font-weight:600}
.known{background:#2b8a88}.assumed{background:#d9913b;color:#111}.unknown{background:#d95b5b}
.controls{display:flex;gap:12px;align-items:center;margin-top:10px}
@media(max-width:860px){main{grid-template-columns:1fr}}
</style>
<header><h1 id="title"></h1><div id="meta"></div><div class="warn" id="disclaimer"></div></header>
<main>
<section><canvas id="view" width="760" height="420"></canvas>
<div class="controls"><label>Yaw <input id="yaw" type="range" min="-180" max="180" value="-32"></label>
<label>Pitch <input id="pitch" type="range" min="-60" max="60" value="20"></label></div>
<p>Editable source: <code>scene.json</code>, <code>model.obj</code> &middot; Viewing: <code>model.gltf</code>, <code>preview.png</code></p></section>
<section><h2>Parts &amp; Evidence</h2><table id="parts"><thead><tr><th>ID</th><th>Label</th><th>Dims / Place</th><th>Evidence</th></tr></thead><tbody></tbody></table>
<h2>Relations</h2><ul id="rels"></ul><h2>Asset Usage Terms</h2><ul id="rights"></ul></section>
</main>
<script>
"use strict";
const scene=__SCENE__;
const el=id=>document.getElementById(id);
el("title").textContent=scene.title;
el("meta").textContent="Source unit: "+scene.units.source_unit+" | Export: "+scene.units.export_unit+" | Scale: "+scene.units.scale_ratio+" | Up: "+scene.orientation.up_axis+" ("+scene.orientation.handedness+")";
el("disclaimer").textContent=scene.disclaimer;
const tbody=el("parts").querySelector("tbody");
for(const p of scene.parts){
 const tr=document.createElement("tr");
 const cells=[p.id,p.label,p.dimension_status+" / "+p.placement_status,p.evidence_refs.join(", ")];
 cells.forEach((c,i)=>{const td=document.createElement("td");if(i===2){const s=document.createElement("span");s.className="badge "+p.dimension_status;s.textContent=c;td.append(s)}else{td.textContent=c}tr.append(td)});
 tbody.append(tr);
}
for(const r of scene.relations){const li=document.createElement("li");li.textContent=r.id+": "+r.from+" --["+r.kind+"]--> "+r.to+" ("+r.label+") ["+r.evidence_refs.join(", ")+"]";el("rels").append(li)}
for(const a of Object.values(scene.assets)){const li=document.createElement("li");li.textContent=a.id+" ("+a.license+"): "+a.name+" - "+a.restrictions;el("rights").append(li)}
const canvas=el("view"),ctx=canvas.getContext("2d");
function draw(){
 ctx.clearRect(0,0,canvas.width,canvas.height);
 const yaw=Number(el("yaw").value)*Math.PI/180,pitch=Number(el("pitch").value)*Math.PI/180;
 const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
 const pts=[];for(const p of scene.parts){const d=p.export_dimensions,pos=p.export_position;pts.push([pos.x-d.x/2,pos.y-d.y/2,pos.z-d.z/2],[pos.x+d.x/2,pos.y+d.y/2,pos.z+d.z/2])}
 const xs=pts.map(v=>v[0]),ys=pts.map(v=>v[1]),zs=pts.map(v=>v[2]);
 const mx=(Math.min(...xs)+Math.max(...xs))/2,my=(Math.min(...ys)+Math.max(...ys))/2,mz=(Math.min(...zs)+Math.max(...zs))/2;
 const span=Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys),Math.max(...zs)-Math.min(...zs),0.5);
 const scale=260/span;
 const proj=(x,y,z)=>{const dx=x-mx,dy=y-my,dz=z-mz;const rx=dx*cy-dz*sy,rz=dx*sy+dz*cy;const ry=dy*cp-rz*sp,zz=dy*sp+rz*cp;return[canvas.width/2+scale*rx,canvas.height/2-scale*ry,zz]};
 const boxes=scene.parts.map(p=>{const d=p.export_dimensions,q=p.export_position;const c=proj(q.x,q.y,q.z);return{p,c,d,q}}).sort((a,b)=>a.c[2]-b.c[2]);
 for(const {p,d,q} of boxes){
  const hx=d.x/2,hy=d.y/2,hz=d.z/2;
  const v=[[-hx,-hy,hz],[hx,-hy,hz],[hx,-hy,-hz],[-hx,-hy,-hz],[-hx,hy,hz],[hx,hy,hz],[hx,hy,-hz],[-hx,hy,-hz]].map(([a,b,c])=>proj(q.x+a,q.y+b,q.z+c));
  const faces=[[0,1,2,3],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]];
  ctx.fillStyle=p.color;ctx.globalAlpha=p.dimension_status==="unknown"?0.55:0.9;ctx.strokeStyle=p.dimension_status==="known"?"#0b1a27":"#ffd08a";
  for(const f of faces){ctx.beginPath();ctx.moveTo(v[f[0]][0],v[f[0]][1]);for(let i=1;i<4;i++)ctx.lineTo(v[f[i]][0],v[f[i]][1]);ctx.closePath();ctx.fill();ctx.stroke()}
  ctx.globalAlpha=1;ctx.fillStyle="#fff";ctx.font="12px system-ui";const c=proj(q.x,q.y,q.z);ctx.fillText(p.id,c[0]-24,c[1]);
 }
}
el("yaw").oninput=el("pitch").oninput=draw;draw();
</script></html>
"""


def render_viewer_html(scene_data: dict) -> bytes:
    payload = encoded(scene_data).decode("utf-8").replace("<", r"\u003c")
    return VIEWER_HTML.replace("__SCENE__", payload).encode("utf-8")


# ---------------------------------------------------------------------------
# Independent readback parsers & anomaly checks (Requirement #3)
# ---------------------------------------------------------------------------


def _bbox_and_centroid(vertices: list[tuple[float, float, float]]):
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    extents = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    centroid = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0, (min(zs) + max(zs)) / 2.0)
    return extents, centroid


def _expected_part_geometry(scene_data: dict) -> dict[str, dict]:
    expected = {}
    for p in scene_data["parts"]:
        verts, _ = part_mesh(p)
        extents, centroid = _bbox_and_centroid(verts)
        expected[p["id"]] = {
            "label": p["label"],
            "extents": extents,
            "centroid": centroid,
            "dimension_status": p["dimension_status"],
            "placement_status": p["placement_status"],
            "evidence_refs": p["evidence_refs"],
        }
    return expected


def _detect_unit_hint(actual_ext: tuple[float, float, float], exp_ext: tuple[float, float, float]) -> str | None:
    ratios = [a / e for a, e in zip(actual_ext, exp_ext, strict=True) if e > 1e-6 and a > 1e-6]
    if not ratios:
        return None
    avg = sum(ratios) / len(ratios)
    if all(abs(r - avg) / max(avg, 1e-9) < 0.05 for r in ratios):
        for factor, hint in UNIT_FACTOR_HINTS:
            if abs(avg - factor) / factor < 0.05:
                return hint
    return None


def _check_observed_objects(
    source_name: str,
    scene_data: dict,
    header_meta: dict,
    observed: list[dict],
) -> list[dict]:
    """Compare independently parsed geometry + metadata against scene.json expectations."""
    issues = []
    expected = _expected_part_geometry(scene_data)

    # 1. Header/container unit, scale, orientation, disclaimer checks
    if header_meta.get("unit") is not None and header_meta["unit"] != scene_data["units"]["export_unit"]:
        issues.append(
            {
                "file": source_name,
                "code": "UNIT_SCALE_MISMATCH",
                "path": "header.unit",
                "expected": scene_data["units"]["export_unit"],
                "actual": header_meta["unit"],
            }
        )
    if header_meta.get("scale") is not None and header_meta["scale"] != scene_data["units"]["scale_ratio"]:
        issues.append(
            {
                "file": source_name,
                "code": "UNIT_SCALE_MISMATCH",
                "path": "header.scale",
                "expected": scene_data["units"]["scale_ratio"],
                "actual": header_meta["scale"],
            }
        )
    if header_meta.get("up_axis") is not None and header_meta["up_axis"] != scene_data["orientation"]["up_axis"]:
        issues.append(
            {
                "file": source_name,
                "code": "ORIENTATION_MISMATCH",
                "path": "header.up_axis",
                "expected": scene_data["orientation"]["up_axis"],
                "actual": header_meta["up_axis"],
            }
        )
    if (
        header_meta.get("handedness") is not None
        and header_meta["handedness"] != scene_data["orientation"]["handedness"]
    ):
        issues.append(
            {
                "file": source_name,
                "code": "ORIENTATION_MISMATCH",
                "path": "header.handedness",
                "expected": scene_data["orientation"]["handedness"],
                "actual": header_meta["handedness"],
            }
        )
    if header_meta.get("accuracy_guaranteed") is True:
        issues.append(
            {
                "file": source_name,
                "code": "MISSING_DISCLAIMER",
                "path": "header.accuracy_guaranteed",
                "detail": "Explanatory 3D models must not claim accuracy_guaranteed=true.",
            }
        )

    # 2. Missing, duplicate, unexpected parts
    by_id: dict[str, list[dict]] = {}
    for obj in observed:
        by_id.setdefault(obj["id"], []).append(obj)

    for pid in expected:
        if pid not in by_id:
            issues.append({"file": source_name, "code": "MISSING_PART", "part_id": pid})
        elif len(by_id[pid]) > 1:
            issues.append(
                {
                    "file": source_name,
                    "code": "DUPLICATE_PART",
                    "part_id": pid,
                    "count": len(by_id[pid]),
                }
            )
    for pid in by_id:
        if pid not in expected:
            issues.append({"file": source_name, "code": "UNEXPECTED_PART", "part_id": pid})

    # 3. Per-part label, geometry, unit/scale, orientation, and geometric label-swap detection
    tol = 1e-3
    matched_geoms = {}
    for pid, records in by_id.items():
        if pid not in expected:
            continue
        rec = records[0]
        exp = expected[pid]
        verts = rec["vertices"]
        if not verts:
            issues.append({"file": source_name, "code": "EMPTY_GEOMETRY", "part_id": pid})
            continue
        actual_ext, actual_ctr = _bbox_and_centroid(verts)
        matched_geoms[pid] = (actual_ext, actual_ctr)

        # Label metadata check
        if rec.get("label") is not None and rec["label"] != exp["label"]:
            swapped_with = next(
                (other for other, oexp in expected.items() if other != pid and oexp["label"] == rec["label"]),
                None,
            )
            issues.append(
                {
                    "file": source_name,
                    "code": "LABEL_SWAP" if swapped_with else "LABEL_MISMATCH",
                    "part_id": pid,
                    "expected_label": exp["label"],
                    "actual_label": rec["label"],
                    **({"swapped_with": swapped_with} if swapped_with else {}),
                }
            )

        exp_ext, exp_ctr = exp["extents"], exp["centroid"]
        ext_ok = all(abs(a - e) <= max(tol, 1e-3 * abs(e)) for a, e in zip(actual_ext, exp_ext, strict=True))
        ctr_ok = all(abs(a - e) <= max(tol, 1e-3 * abs(e)) for a, e in zip(actual_ctr, exp_ctr, strict=True))
        if ext_ok and ctr_ok:
            continue

        # Check whether geometry actually matches a DIFFERENT part's expected slot (object ID / label swap!)
        geom_match = None
        for other, oexp in expected.items():
            if other == pid:
                continue
            oext, octr = oexp["extents"], oexp["centroid"]
            if all(abs(a - e) <= max(tol, 1e-3 * abs(e)) for a, e in zip(actual_ext, oext, strict=True)) and all(
                abs(a - e) <= max(tol, 1e-3 * abs(e)) for a, e in zip(actual_ctr, octr, strict=True)
            ):
                geom_match = other
                break
        if geom_match is not None:
            issues.append(
                {
                    "file": source_name,
                    "code": "LABEL_SWAP",
                    "part_id": pid,
                    "matches_part_geometry": geom_match,
                    "detail": f"Geometry labeled {pid} matches expected slot of {geom_match}.",
                }
            )
            continue

        # Check Z-up vs Y-up axis swap or vertical inversion
        yz_swapped_ext = (
            abs(actual_ext[0] - exp_ext[0]) <= tol
            and abs(actual_ext[1] - exp_ext[2]) <= max(tol, 1e-3 * exp_ext[2])
            and abs(actual_ext[2] - exp_ext[1]) <= max(tol, 1e-3 * exp_ext[1])
            and abs(exp_ext[1] - exp_ext[2]) > tol
        )
        yz_swapped_ctr = (
            abs(actual_ctr[0] - exp_ctr[0]) <= tol
            and (
                (
                    abs(actual_ctr[1] - exp_ctr[2]) <= max(tol, 1e-3 * abs(exp_ctr[2]))
                    and abs(actual_ctr[2] - exp_ctr[1]) <= max(tol, 1e-3 * abs(exp_ctr[1]))
                )
                or (
                    abs(actual_ctr[1] + exp_ctr[2]) <= max(tol, 1e-3 * abs(exp_ctr[2]))
                    and abs(actual_ctr[2] - exp_ctr[1]) <= max(tol, 1e-3 * abs(exp_ctr[1]))
                )
                or (
                    abs(actual_ctr[1] - exp_ctr[2]) <= max(tol, 1e-3 * abs(exp_ctr[2]))
                    and abs(actual_ctr[2] + exp_ctr[1]) <= max(tol, 1e-3 * abs(exp_ctr[1]))
                )
            )
            and abs(exp_ctr[1] - exp_ctr[2]) > tol
        )
        y_inverted = (
            ext_ok
            and abs(actual_ctr[0] - exp_ctr[0]) <= tol
            and abs(actual_ctr[2] - exp_ctr[2]) <= tol
            and abs(actual_ctr[1] + exp_ctr[1]) <= max(tol, 1e-3 * abs(exp_ctr[1]))
            and abs(exp_ctr[1]) > tol
        )
        if yz_swapped_ext or yz_swapped_ctr or y_inverted:
            issues.append(
                {
                    "file": source_name,
                    "code": "ORIENTATION_MISMATCH",
                    "part_id": pid,
                    "expected_extents": [round(x, 6) for x in exp_ext],
                    "actual_extents": [round(x, 6) for x in actual_ext],
                    "expected_centroid": [round(x, 6) for x in exp_ctr],
                    "actual_centroid": [round(x, 6) for x in actual_ctr],
                }
            )
            continue

        # Check uniform scaling / unit error
        hint = _detect_unit_hint(actual_ext, exp_ext)
        if hint is not None or not ext_ok:
            issue = {
                "file": source_name,
                "code": "UNIT_SCALE_MISMATCH",
                "part_id": pid,
                "expected_extents": [round(x, 6) for x in exp_ext],
                "actual_extents": [round(x, 6) for x in actual_ext],
            }
            if hint is not None:
                issue["suspected_unit_factor"] = hint
            issues.append(issue)
        else:
            issues.append(
                {
                    "file": source_name,
                    "code": "PLACEMENT_MISMATCH",
                    "part_id": pid,
                    "expected_centroid": [round(x, 6) for x in exp_ctr],
                    "actual_centroid": [round(x, 6) for x in actual_ctr],
                }
            )

    return issues


def inspect_obj_bytes(obj_bytes: bytes, scene_data: dict, name: str = "model.obj") -> list[dict]:
    """Independently parse raw Wavefront OBJ bytes and verify against scene_data."""
    text = obj_bytes.decode("utf-8")
    header_meta = {}
    pending_meta = {}
    all_vertices: list[tuple[float, float, float]] = []
    observed: list[dict] = []
    current = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            body = line[1:].strip()
            if ":" in body:
                key, _, val = body.partition(":")
                key, val = key.strip().lower(), val.strip()
                if current is None and key in ("unit", "source_unit", "scale", "up_axis", "forward_axis", "handedness"):
                    header_meta[key] = val
                elif current is None and key == "accuracy_guaranteed":
                    header_meta[key] = val.lower() == "true"
                elif key in ("part_id", "label", "dimension_status", "placement_status", "evidence_refs"):
                    pending_meta[key] = val
            continue
        parts = line.split()
        cmd = parts[0]
        if cmd == "o" and len(parts) >= 2:
            oid = " ".join(parts[1:])
            current = {
                "id": oid,
                "label": pending_meta.get("label"),
                "vertices": [],
                "face_indices": set(),
            }
            pending_meta = {}
            observed.append(current)
        elif cmd == "v" and len(parts) >= 4:
            v = (float(parts[1]), float(parts[2]), float(parts[3]))
            all_vertices.append(v)
            if current is not None:
                current["vertices"].append(v)
        elif cmd == "f" and current is not None:
            for token in parts[1:]:
                idx_str = token.split("/")[0]
                idx = int(idx_str)
                resolved = idx - 1 if idx > 0 else len(all_vertices) + idx
                if 0 <= resolved < len(all_vertices):
                    current["face_indices"].add(resolved)

    # If vertices were declared globally before `o` or shared via faces, resolve via face_indices
    for rec in observed:
        if not rec["vertices"] and rec["face_indices"]:
            rec["vertices"] = [all_vertices[i] for i in sorted(rec["face_indices"])]

    return _check_observed_objects(name, scene_data, header_meta, observed)


def inspect_gltf_bytes(gltf_bytes: bytes, scene_data: dict, name: str = "model.gltf") -> list[dict]:
    """Independently parse raw glTF 2.0 JSON + embedded binary buffer and verify against scene_data."""
    doc = decode(gltf_bytes)
    require(isinstance(doc, dict) and doc.get("asset", {}).get("version") == "2.0", "INVALID_GLTF", name)
    extras = doc.get("asset", {}).get("extras") or {}
    header_meta = {
        "unit": extras.get("unit"),
        "scale": extras.get("scale"),
        "up_axis": extras.get("up_axis"),
        "handedness": extras.get("handedness"),
        "accuracy_guaranteed": extras.get("accuracy_guaranteed"),
    }

    buffers = []
    for buf in doc.get("buffers", []):
        uri = buf.get("uri", "")
        prefix = "data:application/octet-stream;base64,"
        require(uri.startswith(prefix), "UNSUPPORTED_GLTF_BUFFER", name)
        raw = base64.b64decode(uri[len(prefix) :])
        require(len(raw) == buf.get("byteLength"), "INVALID_GLTF", name)
        buffers.append(raw)

    buffer_views = doc.get("bufferViews", [])
    accessors = doc.get("accessors", [])
    meshes = doc.get("meshes", [])
    observed = []

    for node in doc.get("nodes", []):
        nid = node.get("name", "")
        node_extras = node.get("extras") or {}
        verts = []
        if "mesh" in node:
            mesh = meshes[node["mesh"]]
            for prim in mesh.get("primitives", []):
                pos_idx = prim.get("attributes", {}).get("POSITION")
                if pos_idx is None:
                    continue
                acc = accessors[pos_idx]
                bv = buffer_views[acc["bufferView"]]
                buf = buffers[bv["buffer"]]
                offset = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
                count = acc["count"]
                for i in range(count):
                    x, y, z = struct.unpack_from("<fff", buf, offset + i * 12)
                    verts.append((x, y, z))
        observed.append(
            {
                "id": nid,
                "label": node_extras.get("label"),
                "vertices": verts,
            }
        )

    return _check_observed_objects(name, scene_data, header_meta, observed)


def _check_spec_drift(scene_data: dict, raw_spec: dict, *, as_of: str | None = None) -> list[dict]:
    """Detect evidence changes and invalidated asset/evidence scopes after export."""
    if _is_legacy_brief(raw_spec):
        spec, _ = _from_legacy_brief(raw_spec)
    else:
        spec = raw_spec
    issues = []
    audience = spec.get("audience", scene_data.get("audience", "internal"))
    new_evidence = spec.get("evidence") or {}
    old_evidence = scene_data.get("evidence") or {}
    new_assets = {a["id"]: a for a in spec.get("assets", []) if isinstance(a, dict) and "id" in a}
    check_day = date.fromisoformat(as_of) if as_of else date.today()
    use = "customer_proposal" if audience == "customer" else "internal_review"
    if audience != scene_data.get("audience") or spec.get("purpose") != scene_data.get("purpose"):
        issues.append({"file": "scene.json", "code": "SCENE_SCOPE_CHANGED"})

    for part in scene_data.get("parts", []):
        pid = part["id"]
        for ref in part.get("evidence_refs", []):
            if ref not in new_evidence:
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "EVIDENCE_CHANGED",
                        "part_id": pid,
                        "ref": ref,
                        "detail": f"Evidence ref {ref} is no longer present in updated input.",
                    }
                )
                continue
            ev = new_evidence[ref]
            if audience == "customer" and ev.get("scope") != "customer":
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "EVIDENCE_SCOPE_INVALIDATED",
                        "part_id": pid,
                        "ref": ref,
                        "scope": ev.get("scope"),
                        "audience": audience,
                    }
                )
            elif ref in old_evidence and ev != old_evidence[ref]:
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "EVIDENCE_CHANGED",
                        "part_id": pid,
                        "ref": ref,
                        "detail": f"Evidence record {ref} changed after export.",
                    }
                )

        for aid in part.get("asset_refs", []):
            if aid not in new_assets:
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "ASSET_MISSING",
                        "part_id": pid,
                        "asset_id": aid,
                    }
                )
                continue
            asset = new_assets[aid]
            if (
                asset.get("status") != "approved"
                or not isinstance(asset.get("allowed_uses"), list)
                or use not in asset["allowed_uses"]
            ):
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "ASSET_SCOPE_INVALIDATED",
                        "part_id": pid,
                        "asset_id": aid,
                        "status": asset.get("status"),
                    }
                )
            elif audience == "customer" and asset.get("scope") != "customer":
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "ASSET_SCOPE_INVALIDATED",
                        "part_id": pid,
                        "asset_id": aid,
                        "scope": asset.get("scope"),
                        "audience": audience,
                    }
                )
            elif asset.get("expires_on") and date.fromisoformat(asset["expires_on"]) < check_day:
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "ASSET_EXPIRED",
                        "part_id": pid,
                        "asset_id": aid,
                        "expires_on": asset["expires_on"],
                    }
                )

    # Also detect if updated input changed part evidence_refs list (e.g., F-101@1 -> F-101@2)
    new_parts = {p["id"]: p for p in spec.get("parts", []) if isinstance(p, dict) and "id" in p}
    for part in scene_data.get("parts", []):
        pid = part["id"]
        if pid in new_parts:
            np = new_parts[pid]
            new_refs = list(dict.fromkeys([*(np.get("dimension_refs") or []), *(np.get("placement_refs") or [])]))
            if new_refs and new_refs != part.get("evidence_refs"):
                issues.append(
                    {
                        "file": "scene.json",
                        "code": "EVIDENCE_CHANGED",
                        "part_id": pid,
                        "exported_refs": part.get("evidence_refs"),
                        "current_refs": new_refs,
                    }
                )
    return issues


def inspect_scene_directory(
    directory: Path,
    raw_spec: dict | None = None,
    reexported: Path | None = None,
    *,
    as_of: str | None = None,
    input_digest: str | None = None,
) -> dict:
    """Read back scene.json and emitted/re-exported 3D models from disk and inspect them."""
    from .media_set import media_file_issues

    if raw_spec is not None and not _is_legacy_brief(raw_spec) and (
        "scene_json" not in (raw_spec.get("delivery") or {}).get("editable_formats", ["scene_json"])
    ):
        # A compact package may deliberately omit the editable scene.
        scene_data, _ = build_scene_model(raw_spec, as_of=as_of)
    else:
        try:
            scene_data = decode(read_local(directory, "scene.json"))
            require(isinstance(scene_data, dict) and scene_data.get("format") == "nexusmith/model-scene@1", "INVALID_SCENE")
        except (OSError, ValueError, Problem):
            return {
                "status": "needs_input", "delivery": "held", "checked_files": [], "parts_expected": None,
                "issues": [{"code": "INVALID_SCENE", "file": "scene.json"}],
                "accuracy_guaranteed": False, "requires_human_visual_review": True,
            }
    issues = []
    expected_for_check = scene_data

    if raw_spec is not None:
        drift = _check_spec_drift(scene_data, raw_spec, as_of=as_of)
        issues.extend(drift)
        if not any(i["code"] in ("EVIDENCE_SCOPE_INVALIDATED", "ASSET_SCOPE_INVALIDATED", "ASSET_EXPIRED", "ASSET_MISSING") for i in drift):
            expected_for_check, _ = build_scene_model(raw_spec, as_of=as_of)
            if digest(expected_for_check) != digest(scene_data):
                issues.append({"file": "scene.json", "code": "SCENE_INPUT_CHANGED"})

    legacy = _is_legacy_brief(raw_spec) if raw_spec is not None else (
        scene_data["mode"] == "metric_comparison" and "MAT-LEGACY-001" in scene_data["assets"]
    )
    issues.extend(media_file_issues(
        directory, "model_scene", expected_for_check, build_evidence_map, input_digest=input_digest, legacy=legacy,
    ))
    if expected_for_check.get("accuracy_guaranteed") is not False or scene_data.get("accuracy_guaranteed") is not False:
        issues.append({"file": "scene.json", "code": "MISSING_DISCLAIMER", "path": "accuracy_guaranteed"})

    checked_files = []
    if reexported is not None:
        raw = read_local(reexported.parent, reexported.name)
        if reexported.suffix.lower() == ".obj":
            issues.extend(inspect_obj_bytes(raw, expected_for_check, reexported.name))
        elif reexported.suffix.lower() == ".gltf":
            issues.extend(inspect_gltf_bytes(raw, expected_for_check, reexported.name))
        else:
            require(False, "UNSUPPORTED_FORMAT", reexported.name)
        checked_files.append(reexported.name)
    else:
        for name, inspect in (("model.obj", inspect_obj_bytes), ("model.gltf", inspect_gltf_bytes)):
            if (directory / name).exists():
                try:
                    raw = read_local(directory, name)
                except (OSError, Problem):
                    issues.append({"code": "UNSAFE_FILE", "file": name})
                    continue
                issues.extend(inspect(raw, expected_for_check, name))
                checked_files.append(name)

    return {
        "status": "needs_input" if issues else "ok",
        "delivery": "held" if issues else "ready_for_review",
        "checked_files": checked_files,
        "parts_expected": len(expected_for_check["parts"]),
        "issues": issues,
        "accuracy_guaranteed": False,
        "requires_human_visual_review": True,
    }


def build_evidence_map(scene_data: dict, input_digest: str, file_bytes: dict[str, bytes]) -> dict:
    """Machine-readable mapping from output files and scene elements to input refs (for #81 selective refresh)."""
    elements = []
    by_ref: dict[str, dict[str, list[str]]] = {}

    def _register(elem_id: str, kind: str, files: list[str], refs: list[str], asset_refs: list[str] = ()):
        elements.append(
            {
                "element_id": elem_id,
                "kind": kind,
                "files": files,
                "evidence_refs": list(refs),
                "asset_refs": list(asset_refs),
            }
        )
        for ref in [*refs, *asset_refs]:
            bucket = by_ref.setdefault(ref, {"elements": [], "files": []})
            if elem_id not in bucket["elements"]:
                bucket["elements"].append(elem_id)
            for fname in files:
                if fname not in bucket["files"]:
                    bucket["files"].append(fname)

    geom_files = [
        f for f in ("scene.json", "model.obj", "model.mtl", "model.gltf", "preview.png", "viewer.html")
        if f in file_bytes
    ]
    for p in scene_data["parts"]:
        _register(f"part:{p['id']}", "part", geom_files, p["evidence_refs"], p["asset_refs"])
    for rel in scene_data["relations"]:
        rel_files = [f for f in ("scene.json", "preview.png", "viewer.html") if f in file_bytes]
        _register(f"relation:{rel['id']}", "relation", rel_files, rel["evidence_refs"])
    for ann in scene_data["annotations"]:
        ann_files = [f for f in ("scene.json", "viewer.html") if f in file_bytes]
        _register(f"annotation:{ann['id']}", "annotation", ann_files, ann["evidence_refs"])

    files_index = {}
    for fname, raw in sorted(file_bytes.items()):
        linked_elems = [e["element_id"] for e in elements if fname in e["files"]]
        linked_refs = sorted(
            {r for e in elements if fname in e["files"] for r in (*e["evidence_refs"], *e["asset_refs"])}
        )
        files_index[fname] = {
            "digest": digest(raw),
            "bytes": len(raw),
            "elements": linked_elems,
            "refs": linked_refs,
        }

    return {
        "format": "nexusmith/evidence-map@1",
        "module": "model_scene",
        "title": scene_data["title"],
        "revision": scene_data["revision"],
        "input_digest": input_digest,
        "files": files_index,
        "elements": elements,
        "by_ref": by_ref,
    }


def render_rebuild_md(scene_data: dict, input_name: str, input_digest: str, files: list[str]) -> bytes:
    u = scene_data["units"]
    o = scene_data["orientation"]
    lines = [
        f"# Regeneration Procedure: {scene_data['title']}",
        "",
        "## Scope & Precision Notice",
        f"- Purpose: {scene_data['purpose']}",
        f"- Audience: `{scene_data['audience']}` | Revision: `{scene_data['revision']}`",
        "- **Accuracy guarantee**: `false` — Explanatory 3D visualization only; never use as manufacturing CAD.",
        f"- Source unit: `{u['source_unit']}` | Export unit: `{u['export_unit']}` | Scale: `{u['scale_ratio']}`",
        f"- Orientation: `{o['up_axis']}-up`, forward `{o['forward_axis']}`, `{o['handedness']}`-handed",
        "",
        "## Input Provenance",
        f"- Input file: `{input_name}`",
        f"- Input digest: `{input_digest}`",
        "",
        "## Regeneration & Verification Commands",
        "```sh",
        f"nexusmith model-scene {input_name} --out <NEW_DIR>",
        f"nexusmith model-scene {input_name} --check <NEW_DIR>",
        "# To verify an externally re-exported OBJ or glTF model:",
        f"nexusmith model-scene {input_name} --check <NEW_DIR> --reexported <REEXPORTED_MODEL>",
        "```",
        "",
        "## Editable Source vs Viewing Formats",
        "- Editable source: `scene.json`, `model.obj`, `model.mtl`",
        "- Viewing formats: `model.gltf`, `preview.png`, `viewer.html`",
        "- Evidence traceability map (for selective refresh): `evidence-map.json`",
        "- Asset usage terms: `rights.json`",
        "- Readback verification report: `inspection.json`",
        "",
        "## Asset Usage Terms Summary",
    ]
    for asset in scene_data["assets"].values():
        lines.append(
            f"- `{asset['id']}` ({asset['name']}): license `{asset['license']}`, scope `{asset['scope']}`, "
            f"status `{asset['status']}` — {asset['restrictions']}"
        )
    lines.extend(["", "## Generated Files", *[f"- `{f}`" for f in sorted(files)], ""])
    return "\n".join(lines).encode("utf-8")


def generate_scene_package(input_path: Path, out_dir: Path, *, as_of: str | None = None) -> dict:
    """Compile input specification into a complete, verified 3D scene package in a new directory."""
    from .media_set import media_file_issues

    raw_bytes = read_local(input_path.parent, input_path.name)
    input_digest = digest(raw_bytes)
    raw_spec = decode(raw_bytes)
    scene_data, legacy_data = build_scene_model(raw_spec, as_of=as_of)

    require(not out_dir.exists(), "DIRECTORY_NOT_EMPTY", str(out_dir))
    files: dict[str, bytes] = {}
    editable = set(scene_data["delivery"]["editable_formats"])
    viewing = set(scene_data["delivery"]["viewing_formats"])

    if "scene_json" in editable:
        files["scene.json"] = (json.dumps(scene_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if "obj" in editable:
        files["model.obj"] = render_obj(scene_data)
        files["model.mtl"] = render_mtl()
    if legacy_data is not None:
        files["legacy-scene.json"] = (json.dumps(legacy_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        files["legacy-model.obj"] = legacy_model(legacy_data)
    if "gltf" in viewing:
        files["model.gltf"] = render_gltf(scene_data)
    if "preview_png" in viewing:
        files["preview.png"] = render_preview_png(scene_data)
    if "viewer_html" in viewing:
        files["viewer.html"] = render_viewer_html(scene_data)

    rights_doc = {
        "format": "nexusmith/asset-rights@1",
        "title": scene_data["title"],
        "audience": scene_data["audience"],
        "accuracy_guaranteed": False,
        "cad_manufacturing_use": False,
        "disclaimer": scene_data["disclaimer"],
        "assets": list(scene_data["assets"].values()),
    }
    files["rights.json"] = (json.dumps(rights_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    # Independent readback verification on the exact bytes to be emitted
    readback_issues = []
    checked = []
    if "model.obj" in files:
        readback_issues.extend(inspect_obj_bytes(files["model.obj"], scene_data, "model.obj"))
        checked.append("model.obj")
    if "model.gltf" in files:
        readback_issues.extend(inspect_gltf_bytes(files["model.gltf"], scene_data, "model.gltf"))
        checked.append("model.gltf")

    inspection_doc = {
        "status": "needs_input" if readback_issues else "ok",
        "checked_files": checked,
        "parts_expected": len(scene_data["parts"]),
        "issues": readback_issues,
        "accuracy_guaranteed": False,
        "requires_human_visual_review": True,
    }
    files["inspection.json"] = (json.dumps(inspection_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    files["REBUILD.md"] = render_rebuild_md(
        scene_data, input_path.name, input_digest, [*files, "evidence-map.json", "REBUILD.md"]
    )
    evidence_map = build_evidence_map(scene_data, input_digest, files)
    files["evidence-map.json"] = (json.dumps(evidence_map, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    out_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, data in sorted(files.items()):
        _write_new_bytes(out_dir, name, data)

    readback_issues.extend(media_file_issues(
        out_dir, "model_scene", scene_data, build_evidence_map, input_digest=input_digest, legacy=legacy_data is not None,
    ))
    return {
        "status": "needs_input" if readback_issues else "ok",
        "mode": scene_data["mode"],
        "title": scene_data["title"],
        "revision": scene_data["revision"],
        "directory": str(out_dir),
        "summary": scene_data["summary"],
        "accuracy_guaranteed": False,
        "files": sorted(files),
        "issues": readback_issues,
        "delivery": "held" if readback_issues else "ready_for_review",
    }


def run_cli(args):
    if args.check:
        raw = read_local(args.input.parent, args.input.name)
        return inspect_scene_directory(args.check, raw_spec=decode(raw), reexported=args.reexported, input_digest=digest(raw))
    return generate_scene_package(args.input, args.out)
