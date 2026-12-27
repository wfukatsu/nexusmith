"""Storyboard-driven short-shot explanatory video production, single-shot replacement, and verification."""

import json
import os
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen

from PIL import Image, ImageDraw, ImageFont

from .brief import Problem, decode, digest, numeric, phrase, require
from .media_fonts import font_for
from .workspace import read_local

MAX_SCENES = 12
MAX_SHOT_SECONDS = 15.0
MAX_TOTAL_SECONDS = 60.0
SAFE_MARGIN_X = 32
SAFE_MARGIN_Y = 24

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}@[0-9]+$")
FORBIDDEN_ASSET_KINDS = frozenset({"music", "audio", "real_person", "portrait_photo", "voiceover"})
ALLOWED_ASSET_KINDS = frozenset({"diagram_card", "scene_render", "still_image", "font"})

UNIT_FAMILY = {
    "mm": "length",
    "cm": "length",
    "m": "length",
    "km": "length",
    "in": "length",
    "ft": "length",
    "w": "power",
    "kw": "power",
    "mw": "power",
    "g": "mass",
    "kg": "mass",
    "t": "mass",
    "s": "duration",
    "sec": "duration",
    "min": "duration",
    "hour": "duration",
    "day": "duration",
    "month": "duration",
    "months": "duration",
    "year": "duration",
    "years": "duration",
    "jpy": "currency",
    "usd": "currency",
    "eur": "currency",
    "c": "temperature",
    "f": "temperature",
    "k": "temperature",
    "%": "ratio",
    "ratio": "ratio",
}

THEMES = {
    "navy": {"bg": "#0F2233", "panel": "#153048", "accent": "#47CCAD", "text": "#EAF7F5", "muted": "#A9C5D3"},
    "teal": {"bg": "#0D2B2E", "panel": "#153E42", "accent": "#6BE0C6", "text": "#ECFAF7", "muted": "#B0D5D1"},
    "slate": {"bg": "#1A222D", "panel": "#243040", "accent": "#E6A954", "text": "#F2F6FA", "muted": "#B8C4D0"},
    "charcoal": {"bg": "#181C20", "panel": "#252B31", "accent": "#6BB6FF", "text": "#F2F5F8", "muted": "#B4BEC8"},
}


def configure(commands):
    p = commands.add_parser(
        "film",
        help="Produce, selectively replace a shot in, or independently inspect a short explanatory video",
    )
    p.add_argument("input", type=Path, help="Storyboard and shot specification JSON")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path, help="New output directory for generated shots, subtitles, and video")
    target.add_argument("--check", type=Path, help="Existing film directory to play back and inspect")
    p.add_argument("--replace-shot", metavar="SHOT_ID", help="Re-render only this shot from --from-dir into --out")
    p.add_argument("--from-dir", type=Path, help="Previous film directory used with --replace-shot")
    p.set_defaults(handler=run_cli)


def _write_new_bytes(folder: Path, name: str, data: bytes):
    require(Path(name).name == name and name not in ("", ".", ".."), "UNSAFE_FILE", name)
    fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def _format_vtt_ts(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    secs, rem_ms = divmod(ms, 1000)
    mins, secs = divmod(secs, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours:02d}:{mins:02d}:{secs:02d}.{rem_ms:03d}"


def _format_srt_ts(seconds: float) -> str:
    return _format_vtt_ts(seconds).replace(".", ",")


def _parse_vtt_ts_ms(ts: str) -> int:
    m = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2})\.(\d{3})", ts.strip())
    require(m is not None, "INVALID_SUBTITLE_TIMING", ts)
    h, mn, s, ms = (int(x) for x in m.groups())
    return ((h * 3600 + mn * 60 + s) * 1000) + ms


def _unit_family(unit: str, explicit_group: str | None = None) -> str | None:
    if explicit_group:
        return explicit_group.strip().lower()
    return UNIT_FAMILY.get(unit.strip().lower())


def _canonical_unit(unit: str) -> str:
    low = unit.strip().lower()
    if low == "months":
        return "month"
    if low == "years":
        return "year"
    if low == "days":
        return "day"
    if low == "hours":
        return "hour"
    if low == "orders":
        return "order"
    return low


def _normalize_number(token: str) -> Decimal | None:
    cleaned = token.replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _extract_numeric_tokens(text: str) -> list[Decimal]:
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    results = []
    for raw in re.findall(r"(?<![A-Za-z0-9._+-])-?\d+(?:\.\d+)?(?![A-Za-z0-9.])", cleaned):
        val = _normalize_number(raw)
        if val is not None:
            results.append(val)
    return results


def _extract_number_unit_pairs(text: str) -> list[tuple[Decimal, str]]:
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    pairs = []
    for num_s, unit_s in re.findall(r"(-?\d+(?:\.\d+)?)\s*([A-Za-z%]+(?:/[A-Za-z]+)?)", cleaned):
        val = _normalize_number(num_s)
        if val is not None:
            pairs.append((val, _canonical_unit(unit_s)))
    return pairs


def _scene_source(spec, scene):
    """Bind reuse to the original shot inputs, independently of shifts in the master timeline."""
    refs = set(scene.get("evidence_refs", []))
    refs.update(item["ref"] for item in scene.get("displayed_values", []))
    refs.update(ref for cue in scene.get("subtitles", []) for ref in cue.get("refs", []))
    return digest([
        {key: spec.get(key) for key in ("project", "project_uid", "customer", "customer_id",
                                        "title", "audience", "purpose", "video")},
        scene,
        {ref: spec.get("evidence", {}).get(ref) for ref in refs},
        {aid: spec.get("assets", {}).get(aid) for aid in scene.get("asset_refs", [])},
    ])


def compile_storyboard(spec: dict, input_dir: Path | None = None) -> dict:
    """Validate film spec, enforce short-form & no-music/no-people policy, exclude unauthorized items, and detect holds."""
    require(isinstance(spec, dict), "INVALID_REQUEST")
    require(phrase(spec.get("title"), 120), "INVALID_REQUEST", "title")
    audience = spec.get("audience")
    purpose = spec.get("purpose")
    require(audience in ("internal", "customer"), "INVALID_REQUEST", "audience")
    require(phrase(purpose, 80), "INVALID_REQUEST", "purpose")
    as_of_str = spec.get("as_of")
    require(isinstance(as_of_str, str), "INVALID_REQUEST", "as_of")
    as_of_date = date.fromisoformat(as_of_str)

    video = spec.get("video") or {}
    require(isinstance(video, dict), "INVALID_REQUEST", "video")
    width = video.get("width", 1280)
    height = video.get("height", 720)
    fps = video.get("fps", 24)
    require(type(width) is int and 320 <= width <= 1920 and width % 2 == 0, "INVALID_VIDEO", "video.width")
    require(type(height) is int and 240 <= height <= 1080 and height % 2 == 0, "INVALID_VIDEO", "video.height")
    require(type(fps) is int and 12 <= fps <= 60, "INVALID_VIDEO", "video.fps")
    require(
        video.get("audio", "none") == "none"
        and video.get("music", False) is False
        and video.get("real_people", False) is False,
        "UNSUPPORTED_CONTENT",
        "video",
        status="unsupported",
    )

    evidence = spec.get("evidence")
    require(isinstance(evidence, dict) and len(evidence) >= 1, "MISSING_EVIDENCE", "evidence")
    for ref, entry in evidence.items():
        require(REF_RE.fullmatch(ref), "INVALID_REFERENCE", f"evidence.{ref}")
        require(
            isinstance(entry, dict)
            and phrase(entry.get("label"), 80)
            and phrase(entry.get("unit"), 32)
            and phrase(entry.get("display"), 80)
            and entry.get("scope") in ("internal", "customer")
            and isinstance(entry.get("allowed_purposes"), list)
            and phrase(entry.get("source"), 240),
            "INVALID_EVIDENCE",
            f"evidence.{ref}",
        )
        numeric(str(entry.get("value")), f"evidence.{ref}.value")

    assets = spec.get("assets")
    require(isinstance(assets, dict), "INVALID_REQUEST", "assets")

    scenes_raw = spec.get("scenes")
    require(isinstance(scenes_raw, list) and len(scenes_raw) >= 1, "INVALID_REQUEST", "scenes")
    require(len(scenes_raw) <= MAX_SCENES, "LONG_FORM_UNSUPPORTED", "scenes", status="unsupported")

    # Sort scenes by declared order and verify unique IDs & short-form duration bounds
    ordered_raw = sorted(scenes_raw, key=lambda s: s.get("order", 0))
    total_duration = 0.0
    seen_ids = set()
    for sc in ordered_raw:
        require(isinstance(sc, dict), "INVALID_SCENE", "scenes")
        sid = sc.get("id", "")
        require(isinstance(sid, str) and ID_RE.fullmatch(sid) and sid not in seen_ids, "INVALID_SCENE", sid)
        seen_ids.add(sid)
        dur = sc.get("duration_s")
        require(type(dur) in (int, float) and dur > 0, "INVALID_DURATION", sid)
        require(dur <= MAX_SHOT_SECONDS, "LONG_FORM_UNSUPPORTED", sid, status="unsupported")
        total_duration += float(dur)
    require(total_duration <= MAX_TOTAL_SECONDS, "LONG_FORM_UNSUPPORTED", "duration", status="unsupported")

    excluded_evidence = []
    excluded_assets = []
    holds = []
    compiled_scenes = []
    cursor_s = 0.0

    for idx, sc in enumerate(ordered_raw, 1):
        sid = sc["id"]
        require(phrase(sc.get("goal"), 200), "INVALID_SCENE", f"{sid}.goal")
        sc_audience = sc.get("audience", audience)
        require(sc_audience in ("internal", "customer"), "INVALID_SCENE", f"{sid}.audience")
        require(audience != "customer" or sc_audience == "customer", "SCENE_SCOPE_DENIED", sid, "denied")
        dur = float(sc["duration_s"])
        frames = max(2, round(dur * fps))
        actual_dur = frames / fps
        start_s = cursor_s
        end_s = cursor_s + actual_dur
        cursor_s = end_s
        interval_str = f"{_format_vtt_ts(start_s)} --> {_format_vtt_ts(end_s)}"

        # Filter evidence by audience scope and purpose
        permitted_refs = []
        excluded_ref_set = set()
        for ref in sc.get("evidence_refs", []):
            require(ref in evidence, "INVALID_REFERENCE", f"{sid}.{ref}")
            ev = evidence[ref]
            reason = None
            if audience == "customer" and ev["scope"] != "customer":
                reason = "scope_excluded"
            elif purpose not in ev["allowed_purposes"]:
                reason = "out_of_purpose"
            if reason:
                excluded_ref_set.add(ref)
                excluded_evidence.append(
                    {
                        "shot_id": sid,
                        "ref": ref,
                        "reason": reason,
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                    }
                )
            else:
                permitted_refs.append(ref)

        # Filter displayed values: drop any referencing excluded evidence
        permitted_displays = []
        for dv in sc.get("displayed_values", []):
            require(
                isinstance(dv, dict)
                and dv.get("ref") in evidence
                and phrase(dv.get("label"), 80)
                and phrase(dv.get("text"), 80)
                and phrase(dv.get("unit"), 32),
                "INVALID_DISPLAY_VALUE",
                sid,
            )
            ref = dv["ref"]
            if ref in excluded_ref_set:
                continue
            ev = evidence[ref]
            if (audience == "customer" and ev["scope"] != "customer") or (purpose not in ev["allowed_purposes"]):
                excluded_ref_set.add(ref)
                excluded_evidence.append(
                    {
                        "shot_id": sid,
                        "ref": ref,
                        "reason": "scope_excluded" if (audience == "customer" and ev["scope"] != "customer") else "out_of_purpose",
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                    }
                )
                continue
            item = {
                "ref": ref,
                "label": dv["label"],
                "text": dv["text"],
                "unit": dv["unit"],
                "dimension_group": _unit_family(dv["unit"], ev.get("dimension_group")),
            }
            if "position" in dv:
                item["position"] = dv["position"]
            permitted_displays.append(item)

        # Filter assets & detect missing / expired / revoked holds
        declared_assets = sc.get("asset_refs", [])
        require(isinstance(declared_assets, list), "INVALID_SCENE", f"{sid}.asset_refs")
        permitted_assets = []
        asset_rights_records = []
        shot_held = False

        if not declared_assets:
            shot_held = True
            holds.append(
                {
                    "code": "ASSET_MISSING",
                    "shot_id": sid,
                    "asset_id": None,
                    "start_s": round(start_s, 3),
                    "end_s": round(end_s, 3),
                    "interval": interval_str,
                    "detail": "Scene declares no visual asset.",
                }
            )

        for aid in declared_assets:
            if aid not in assets:
                shot_held = True
                holds.append(
                    {
                        "code": "ASSET_MISSING",
                        "shot_id": sid,
                        "asset_id": aid,
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                        "detail": f"Referenced asset {aid} is missing from asset catalog.",
                    }
                )
                continue

            asset = assets[aid]
            rights = asset.get("rights") or {}
            status = rights.get("status", "unlicensed")
            kind = asset.get("kind", "")

            # Policy exclusion: music / real people
            if (
                asset.get("contains_real_people") is True
                or asset.get("contains_music") is True
                or kind in FORBIDDEN_ASSET_KINDS
                or kind not in ALLOWED_ASSET_KINDS
            ):
                excluded_assets.append(
                    {
                        "shot_id": sid,
                        "asset_id": aid,
                        "reason": "policy_disallowed_content",
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                    }
                )
                continue

            # Expired or revoked asset -> delivery hold with affected interval
            expires_on = rights.get("expires_on")
            is_expired = status == "expired" or (
                isinstance(expires_on, str) and date.fromisoformat(expires_on) < as_of_date
            )
            if is_expired or status == "revoked":
                shot_held = True
                holds.append(
                    {
                        "code": "ASSET_REVOKED" if status == "revoked" else "ASSET_EXPIRED",
                        "shot_id": sid,
                        "asset_id": aid,
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                        "expires_on": expires_on,
                        "as_of": as_of_str,
                        "detail": f"Asset {aid} is {'revoked' if status == 'revoked' else 'expired'} as of {as_of_str}.",
                    }
                )
                continue

            # Unlicensed or out-of-audience/purpose -> exclude
            if (
                status != "licensed"
                or audience not in rights.get("allowed_audiences", [])
                or purpose not in rights.get("allowed_purposes", [])
            ):
                excluded_assets.append(
                    {
                        "shot_id": sid,
                        "asset_id": aid,
                        "reason": "unlicensed" if status != "licensed" else "rights_scope_excluded",
                        "start_s": round(start_s, 3),
                        "end_s": round(end_s, 3),
                        "interval": interval_str,
                    }
                )
                continue

            # File existence check for local still assets
            asset_file = asset.get("file")
            asset_digest = None
            if asset_file is not None:
                resolved_ok = False
                if input_dir is not None and isinstance(asset_file, str):
                    try:
                        asset_digest = digest(read_local(input_dir, asset_file))
                        resolved_ok = True
                    except (OSError, Problem):
                        resolved_ok = False
                if not resolved_ok:
                    shot_held = True
                    holds.append(
                        {
                            "code": "ASSET_MISSING",
                            "shot_id": sid,
                            "asset_id": aid,
                            "start_s": round(start_s, 3),
                            "end_s": round(end_s, 3),
                            "interval": interval_str,
                            "detail": f"Asset file '{asset_file}' is missing or unreadable.",
                        }
                    )
                    continue

            permitted_assets.append(aid)
            asset_rights_records.append(
                {
                    "asset_id": aid,
                    "name": asset.get("name", aid),
                    "kind": kind,
                    "license": rights.get("license", "unspecified"),
                    "status": status,
                    "expires_on": expires_on,
                    "attribution": rights.get("attribution", ""),
                    "file_digest": asset_digest,
                }
            )

        if declared_assets and not permitted_assets and not shot_held:
            shot_held = True
            holds.append(
                {
                    "code": "NO_PERMITTED_ASSET",
                    "shot_id": sid,
                    "asset_id": declared_assets[0],
                    "start_s": round(start_s, 3),
                    "end_s": round(end_s, 3),
                    "interval": interval_str,
                    "detail": "All assets for this scene were excluded due to licensing or policy restrictions.",
                }
            )

        # A cue is one disclosure unit. Removing a reference cannot remove the private text.
        compiled_subs = []
        for sub in sc.get("subtitles", []):
            require(isinstance(sub, dict) and ID_RE.fullmatch(str(sub.get("id", ""))), "INVALID_SUBTITLE", sid)
            sub_refs = sub.get("refs", [])
            require(
                isinstance(sub_refs, list) and all(isinstance(ref, str) and ref in evidence for ref in sub_refs),
                "INVALID_REFERENCE", sid,
            )
            if any(
                (audience == "customer" and evidence[ref]["scope"] != "customer")
                or purpose not in evidence[ref]["allowed_purposes"] for ref in sub_refs
            ):
                shot_held = True
                holds.append({
                    "code": "SUBTITLE_SCOPE_DENIED", "shot_id": sid, "asset_id": None,
                    "cue_id": sub["id"], "start_s": round(start_s, 3), "end_s": round(end_s, 3),
                    "interval": interval_str,
                })
                continue
            rel_start = float(sub["start_s"])
            rel_end = float(sub["end_s"])
            compiled_subs.append(
                {
                    "id": sub["id"],
                    "shot_id": sid,
                    "rel_start_s": round(rel_start, 3),
                    "rel_end_s": round(rel_end, 3),
                    "start_s": round(start_s + rel_start, 3),
                    "end_s": round(start_s + rel_end, 3),
                    "start_tc": _format_vtt_ts(start_s + rel_start),
                    "end_tc": _format_vtt_ts(start_s + rel_end),
                    "text": str(sub.get("text", "")),
                    "refs": sub_refs,
                }
            )

        visual = dict(sc.get("visual") or {})
        theme = visual.get("theme", "navy")
        if theme not in THEMES:
            theme = "navy"
        visual["theme"] = theme
        visual.setdefault("heading", sc["goal"][:48])
        visual.setdefault("diagram", "layout")

        compiled_scenes.append(
            {
                "id": sid,
                "source_digest": _scene_source(spec, sc),
                "order": idx,
                "goal": sc["goal"],
                "audience": sc_audience,
                "duration_s": round(actual_dur, 4),
                "frames": frames,
                "timeline_start_s": round(start_s, 4),
                "timeline_end_s": round(end_s, 4),
                "timeline_range": interval_str,
                "timeline_order": sc.get("timeline_order", idx),
                "timeline_label": sc.get("timeline_label", f"Scene {idx}"),
                "flashback": bool(sc.get("flashback", False)),
                "evidence_refs": permitted_refs,
                "displayed_values": permitted_displays,
                "asset_refs": permitted_assets,
                "asset_rights": asset_rights_records,
                "subtitles": compiled_subs,
                "visual": visual,
                "held": shot_held,
            }
        )

    return {
        "format": "nexusmith/storyboard@1",
        "title": spec["title"],
        "audience": audience,
        "purpose": purpose,
        "as_of": as_of_str,
        "policy": {
            "audio": "none",
            "music": False,
            "real_people": False,
            "max_shot_seconds": MAX_SHOT_SECONDS,
            "max_total_seconds": MAX_TOTAL_SECONDS,
            "long_form_supported": False,
        },
        "video": {"width": width, "height": height, "fps": fps},
        "total_duration_s": round(cursor_s, 4),
        "evidence": {
            k: v
            for k, v in evidence.items()
            if not (audience == "customer" and v["scope"] != "customer") and purpose in v["allowed_purposes"]
        },
        "scenes": compiled_scenes,
        "excluded": {
            "evidence": excluded_evidence,
            "assets": excluded_assets,
        },
        "holds": holds,
        "delivery": "held" if holds else "pending_inspection",
    }


def _draw_diagram(draw: ImageDraw.ImageDraw, diagram: str, box: tuple[int, int, int, int], palette: dict, progress: float):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    draw.rounded_rectangle(box, radius=10, fill=palette["panel"], outline=palette["accent"], width=2)
    if diagram == "layout":
        # Stylized compute rack + cooler bay footprint diagram
        rx0 = x0 + int(w * 0.14)
        ry0 = y0 + int(h * 0.20)
        rx1 = rx0 + int(w * 0.30)
        ry1 = y0 + int(h * 0.78)
        draw.rectangle((rx0, ry0, rx1, ry1), fill="#2B8A88", outline="#E0FAF4", width=2)
        draw.text((rx0 + 12, ry0 + 12), "RACK-01", fill="#FFFFFF", font=ImageFont.load_default(size=18))
        cx0 = rx1 + int(w * 0.06)
        cx1 = cx0 + int(w * 0.22)
        draw.rectangle((cx0, ry0, cx1, ry1), fill="#4A8FD1", outline="#E0FAF4", width=2)
        draw.text((cx0 + 10, ry0 + 12), "COOL-01", fill="#FFFFFF", font=ImageFont.load_default(size=18))
        # Animated dimension arrow
        scan_x = int(rx0 + (cx1 - rx0) * progress)
        draw.line([(rx0, ry1 + 20), (scan_x, ry1 + 20)], fill=palette["accent"], width=3)
    elif diagram == "airflow":
        # Stylized airflow arrow bands
        for row in range(3):
            yy = y0 + int(h * (0.28 + row * 0.22))
            offset = int((progress * 40) % 40)
            draw.line([(x0 + 36, yy), (x1 - 36, yy)], fill="#2D5A6B", width=6)
            draw.line([(x0 + 36 + offset, yy), (min(x1 - 36, x0 + 140 + offset), yy)], fill=palette["accent"], width=6)
    else:
        # Stylized 3-phase timeline bar
        bar_y = y0 + int(h * 0.52)
        draw.line([(x0 + 48, bar_y), (x1 - 48, bar_y)], fill=palette["muted"], width=4)
        fill_end = int(x0 + 48 + (x1 - x0 - 96) * max(0.05, progress))
        draw.line([(x0 + 48, bar_y), (fill_end, bar_y)], fill=palette["accent"], width=6)
        for i in range(3):
            nx = x0 + 48 + int((x1 - x0 - 96) * (i / 2.0))
            draw.ellipse((nx - 12, bar_y - 12, nx + 12, bar_y + 12), fill=palette["accent"], outline="#FFFFFF", width=2)


def render_shot_frame(storyboard: dict, scene: dict, frame_idx: int, still_image: Image.Image | None = None) -> tuple[Image.Image, list[dict]]:
    """Render one frame of a short shot via Pillow and measure every text/element bounding box."""
    w = storyboard["video"]["width"]
    h = storyboard["video"]["height"]
    palette = THEMES[scene["visual"]["theme"]]
    im = Image.new("RGB", (w, h), palette["bg"])
    draw = ImageDraw.Draw(im)

    f_title = ImageFont.load_default(size=max(20, int(h * 0.042)))
    f_sub = ImageFont.load_default(size=max(14, int(h * 0.025)))
    f_metric = ImageFont.load_default(size=max(22, int(h * 0.044)))
    f_small = ImageFont.load_default(size=max(12, int(h * 0.020)))

    boxes: list[dict] = []

    def put_text(elem_id: str, xy: tuple[int, int], text: str, font, fill: str):
        font = font_for(text, font, f"{scene['id']}.{elem_id}")
        bbox = draw.textbbox(xy, text, font=font)
        draw.text(xy, text, font=font, fill=fill)
        boxes.append({"element_id": elem_id, "text": text, "font": font.getname()[0],
                      "bbox": [int(v) for v in bbox]})

    # Header band
    draw.rectangle((SAFE_MARGIN_X, SAFE_MARGIN_Y, w - SAFE_MARGIN_X, SAFE_MARGIN_Y + 86), fill=palette["panel"])
    put_text("header.heading", (SAFE_MARGIN_X + 20, SAFE_MARGIN_Y + 12), scene["visual"]["heading"], f_title, palette["text"])
    meta_line = f"{scene['id']}  |  {scene['timeline_label']}  |  Audience: {scene['audience']}  |  Silent synthetic clip"
    put_text("header.meta", (SAFE_MARGIN_X + 20, SAFE_MARGIN_Y + 54), meta_line, f_small, palette["muted"])

    progress = frame_idx / max(1, scene["frames"] - 1)
    # Left diagram or still asset panel
    diag_box = (SAFE_MARGIN_X, 134, int(w * 0.56), h - 126)
    if still_image is not None:
        resized = still_image.convert("RGB").resize((diag_box[2] - diag_box[0], diag_box[3] - diag_box[1]))
        im.paste(resized, (diag_box[0], diag_box[1]))
        draw.rectangle(diag_box, outline=palette["accent"], width=2)
    else:
        _draw_diagram(draw, scene["visual"]["diagram"], diag_box, palette, progress)
    boxes.append({"element_id": "panel.diagram", "text": scene["visual"]["diagram"], "bbox": list(diag_box)})

    # Right metric cards for displayed_values
    card_x0 = int(w * 0.59)
    card_x1 = w - SAFE_MARGIN_X
    card_y = 134
    for i, dv in enumerate(scene["displayed_values"]):
        if "position" in dv and isinstance(dv["position"], list) and len(dv["position"]) == 2:
            tx, ty = int(dv["position"][0]), int(dv["position"][1])
            put_text(f"display.{dv['ref']}.value", (tx, ty), f"{dv['label']}: {dv['text']}", f_metric, palette["accent"])
            continue
        card_h = 112
        draw.rounded_rectangle((card_x0, card_y, card_x1, card_y + card_h), radius=8, fill=palette["panel"], outline="#2F556E", width=2)
        put_text(f"display.{dv['ref']}.label", (card_x0 + 18, card_y + 12), dv["label"], f_sub, palette["muted"])
        put_text(f"display.{dv['ref']}.value", (card_x0 + 18, card_y + 42), dv["text"], f_metric, palette["accent"])
        put_text(f"display.{dv['ref']}.ref", (card_x0 + 18, card_y + 84), f"Evidence: {dv['ref']}", f_small, palette["text"])
        card_y += card_h + 16

    # Goal caption & progress bar in lower safe band (leaving bottom 84px clean for VTT subtitles)
    bar_y = h - 106
    draw.rectangle((SAFE_MARGIN_X, bar_y, w - SAFE_MARGIN_X, bar_y + 6), fill="#223A4D")
    draw.rectangle(
        (SAFE_MARGIN_X, bar_y, SAFE_MARGIN_X + int((w - 2 * SAFE_MARGIN_X) * progress), bar_y + 6),
        fill=palette["accent"],
    )
    put_text("footer.goal", (SAFE_MARGIN_X, h - 88), f"Goal: {scene['goal']}", f_small, palette["muted"])
    return im, boxes


def encode_shot(storyboard: dict, scene: dict, out_mp4: Path, out_png: Path, still_image: Image.Image | None = None) -> dict:
    """Render an individual short shot to a silent H.264 MP4 and keyframe PNG."""
    ffmpeg = shutil.which("ffmpeg")
    require(ffmpeg, "MISSING_FFMPEG", out_mp4.name, "unsupported")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.mp4", out_mp4.name), "UNSAFE_FILE", out_mp4.name)
    require(out_mp4.parent.is_dir() and not out_mp4.parent.is_symlink(), "UNSAFE_FILE", out_mp4.name)
    w = storyboard["video"]["width"]
    h = storyboard["video"]["height"]
    fps = storyboard["video"]["fps"]
    frames = scene["frames"]
    mid = frames // 2
    measured_boxes = []

    with Popen(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-protocol_whitelist",
            "pipe,file",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            out_mp4.name,
        ],
        cwd=out_mp4.parent,
        stdin=PIPE,
        stderr=DEVNULL,
    ) as proc:
        for i in range(frames):
            im, boxes = render_shot_frame(storyboard, scene, i, still_image=still_image)
            if i == mid:
                im.save(out_png, format="PNG")
                measured_boxes = boxes
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        require(proc.wait(timeout=120) == 0, "ENCODER_FAILED", scene["id"], status="failed")

    mp4_bytes = read_local(out_mp4.parent, out_mp4.name, limit=256_000_000)
    return {
        "format": "nexusmith/shot@1",
        "shot_id": scene["id"],
        "order": scene["order"],
        "width": w,
        "height": h,
        "fps": fps,
        "frames": frames,
        "duration_s": scene["duration_s"],
        "clip": f"shots/{scene['id']}.mp4",
        "keyframe": f"shots/{scene['id']}.png",
        "clip_digest": digest(mp4_bytes),
        "evidence_refs": scene["evidence_refs"],
        "asset_refs": scene["asset_refs"],
        "displayed_values": scene["displayed_values"],
        "elements": measured_boxes,
    }


def render_subtitles(storyboard: dict) -> tuple[bytes, bytes, dict]:
    """Generate WebVTT, SubRip (.srt), and structured subtitle cue list."""
    vtt_lines = ["WEBVTT", ""]
    srt_lines = []
    cues = []
    cue_no = 1
    for sc in storyboard["scenes"]:
        for sub in sc["subtitles"]:
            cues.append(sub)
            vtt_lines.extend([sub["id"], f"{sub['start_tc']} --> {sub['end_tc']}", sub["text"], ""])
            srt_lines.extend(
                [
                    str(cue_no),
                    f"{_format_srt_ts(sub['start_s'])} --> {_format_srt_ts(sub['end_s'])}",
                    sub["text"],
                    "",
                ]
            )
            cue_no += 1
    vtt_bytes = ("\n".join(vtt_lines)).encode("utf-8")
    srt_bytes = ("\n".join(srt_lines)).encode("utf-8")
    return vtt_bytes, srt_bytes, {"format": "nexusmith/subtitles@1", "cues": cues}


def assemble_video(out_dir: Path, shot_ids: list[str]) -> tuple[bytes, bytes]:
    """Assemble individual short shot MP4 clips via FFmpeg concat demuxer without re-encoding."""
    ffmpeg = shutil.which("ffmpeg")
    require(ffmpeg, "MISSING_FFMPEG", "final.mp4", "unsupported")
    require(out_dir.is_dir() and not out_dir.is_symlink(), "UNSAFE_FILE", "out_dir")
    concat_lines = []
    for sid in shot_ids:
        require(ID_RE.fullmatch(sid), "INVALID_SCENE", sid)
        read_local(out_dir / "shots", f"{sid}.mp4", limit=256_000_000)
        concat_lines.append(f"file 'shots/{sid}.mp4'")
    concat_bytes = ("\n".join(concat_lines) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "concat.txt", concat_bytes)

    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            "concat.txt",
            "-c",
            "copy",
            "-an",
            "-movflags",
            "+faststart",
            "final.mp4",
        ],
        cwd=out_dir,
        check=False,
        stdout=DEVNULL,
        stderr=PIPE,
        timeout=120,
    )
    require(proc.returncode == 0, "CONCAT_FAILED", "final.mp4", status="failed")
    return concat_bytes, read_local(out_dir, "final.mp4", limit=256_000_000)


# ---------------------------------------------------------------------------
# Independent playback & consistency inspection (Requirement #3)
# ---------------------------------------------------------------------------


def parse_vtt_bytes(raw: bytes) -> list[dict]:
    """Independently parse WebVTT cues from raw bytes."""
    text = raw.decode("utf-8").replace("\r\n", "\n")
    lines = text.splitlines()
    require(lines and lines[0].strip().startswith("WEBVTT"), "INVALID_SUBTITLE", "subtitles.vtt")
    cues = []
    i = 1
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        cue_id = None
        if "-->" not in line and i + 1 < len(lines) and "-->" in lines[i + 1]:
            cue_id = line
            i += 1
            line = lines[i].strip()
        if "-->" in line:
            left, _, right = line.partition("-->")
            start_tc = left.strip().split()[0]
            end_tc = right.strip().split()[0]
            start_ms = _parse_vtt_ts_ms(start_tc)
            end_ms = _parse_vtt_ts_ms(end_tc)
            i += 1
            body = []
            while i < len(lines) and lines[i].strip() != "":
                body.append(lines[i])
                i += 1
            cues.append(
                {
                    "id": cue_id or f"cue-{len(cues) + 1}",
                    "start_tc": start_tc,
                    "end_tc": end_tc,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": "\n".join(body),
                }
            )
        else:
            i += 1
    return cues


def _safe_media_filename(path: Path) -> tuple[Path, str]:
    """Validate a local media file safely so user paths can never be arbitrary FFmpeg inputs."""
    require(
        isinstance(path, Path)
        and "://" not in str(path)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", path.name) is not None,
        "UNSAFE_FILE",
        str(path.name),
        status="denied",
    )
    # read_local enforces O_NOFOLLOW, regular file, nlink == 1, and size bound.
    try:
        read_local(path.parent, path.name, limit=256_000_000)
    except OSError:
        raise Problem("UNSAFE_FILE", path.name, status="denied") from None
    return path.parent, path.name


def probe_media(path: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    require(ffprobe, "MISSING_FFPROBE", path.name, "unsupported")
    parent, name = _safe_media_filename(path)
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            name,
        ],
        cwd=parent,
        check=False,
        capture_output=True,
        timeout=30,
    )
    require(proc.returncode == 0, "PLAYBACK_PROBE_FAILED", name, status="failed")
    return json.loads(proc.stdout.decode("utf-8"))


def decode_frame_at(video_path: Path, timestamp_s: float, width: int, height: int) -> bytes | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    parent, name = _safe_media_filename(video_path)
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-ss",
            f"{max(0.0, timestamp_s):.3f}",
            "-i",
            name,
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        cwd=parent,
        check=False,
        capture_output=True,
        timeout=30,
    )
    expected_bytes = width * height * 3
    if proc.returncode != 0 or len(proc.stdout) != expected_bytes:
        return None
    return proc.stdout


def _check_film_spec_drift(storyboard: dict, raw_spec: dict) -> tuple[list[dict], list[dict]]:
    """Detect evidence changes and invalidated asset scopes between exported storyboard and updated spec."""
    drift_issues: list[dict] = []
    drift_holds: list[dict] = []
    audience = raw_spec.get("audience", storyboard.get("audience", "internal"))
    purpose = raw_spec.get("purpose", storyboard.get("purpose", ""))
    as_of_str = raw_spec.get("as_of", storyboard.get("as_of"))
    as_of_date = date.fromisoformat(as_of_str) if isinstance(as_of_str, str) else None
    new_ev = raw_spec.get("evidence") or {}
    old_ev = storyboard.get("evidence") or {}
    new_assets = raw_spec.get("assets") or {}
    new_scenes = {s["id"]: s for s in raw_spec.get("scenes", []) if isinstance(s, dict) and "id" in s}

    for sc in storyboard.get("scenes", []):
        sid = sc["id"]
        interval = sc["timeline_range"]
        start_s, end_s = sc["timeline_start_s"], sc["timeline_end_s"]

        fresh = new_scenes.get(sid)
        if (
            fresh is None or audience != storyboard["audience"] or purpose != storyboard["purpose"]
            or (audience == "customer" and fresh.get("audience", audience) != "customer")
        ):
            drift_issues.append({"code": "SCENE_SCOPE_CHANGED", "shot_id": sid, "interval": interval})
        elif sc.get("source_digest") != _scene_source(raw_spec, fresh):
            drift_issues.append({"code": "SCENE_INPUT_CHANGED", "shot_id": sid, "interval": interval})

        # A displayed value or subtitle can cite an original absent from the shot's top-level list.
        used = set(sc.get("evidence_refs", []))
        used.update(item["ref"] for item in sc.get("displayed_values", []))
        used.update(ref for cue in sc.get("subtitles", []) for ref in cue.get("refs", []))
        for ref in sorted(used):
            if ref not in new_ev:
                drift_issues.append(
                    {
                        "code": "EVIDENCE_CHANGED",
                        "shot_id": sid,
                        "ref": ref,
                        "interval": interval,
                        "detail": f"Evidence {ref} was removed or replaced after export.",
                    }
                )
                continue
            ev = new_ev[ref]
            if audience == "customer" and ev.get("scope") != "customer":
                drift_issues.append(
                    {
                        "code": "EVIDENCE_SCOPE_INVALIDATED",
                        "shot_id": sid,
                        "ref": ref,
                        "interval": interval,
                        "scope": ev.get("scope"),
                        "audience": audience,
                    }
                )
            elif purpose and purpose not in ev.get("allowed_purposes", []):
                drift_issues.append(
                    {
                        "code": "EVIDENCE_SCOPE_INVALIDATED",
                        "shot_id": sid,
                        "ref": ref,
                        "interval": interval,
                        "purpose": purpose,
                    }
                )
            elif ref in old_ev and ev != old_ev[ref]:
                drift_issues.append(
                    {
                        "code": "EVIDENCE_CHANGED",
                        "shot_id": sid,
                        "ref": ref,
                        "interval": interval,
                        "exported_display": old_ev[ref].get("display"),
                        "current_display": ev.get("display"),
                    }
                )

        # Check if updated scene switched to newer evidence refs (e.g. F-105@1 -> F-105@2)
        if sid in new_scenes:
            nsc = new_scenes[sid]
            new_permitted = [
                r
                for r in nsc.get("evidence_refs", [])
                if r in new_ev
                and not (audience == "customer" and new_ev[r].get("scope") != "customer")
                and (not purpose or purpose in new_ev[r].get("allowed_purposes", []))
            ]
            if new_permitted != sc.get("evidence_refs", []):
                drift_issues.append(
                    {
                        "code": "EVIDENCE_CHANGED",
                        "shot_id": sid,
                        "interval": interval,
                        "exported_refs": sc.get("evidence_refs", []),
                        "current_refs": new_permitted,
                    }
                )

        # Check asset rights / scope / expiry invalidation after export
        for aid in sc.get("asset_refs", []):
            if aid not in new_assets:
                drift_holds.append(
                    {
                        "code": "ASSET_MISSING",
                        "shot_id": sid,
                        "asset_id": aid,
                        "start_s": start_s,
                        "end_s": end_s,
                        "interval": interval,
                        "detail": f"Asset {aid} is missing from updated spec.",
                    }
                )
                continue
            asset = new_assets[aid]
            rights = asset.get("rights") or {}
            status = rights.get("status", "unlicensed")
            expires_on = rights.get("expires_on")
            is_expired = status == "expired" or (
                as_of_date is not None and isinstance(expires_on, str) and date.fromisoformat(expires_on) < as_of_date
            )
            if is_expired or status == "revoked":
                drift_holds.append(
                    {
                        "code": "ASSET_REVOKED" if status == "revoked" else "ASSET_EXPIRED",
                        "shot_id": sid,
                        "asset_id": aid,
                        "start_s": start_s,
                        "end_s": end_s,
                        "interval": interval,
                        "detail": f"Asset {aid} is no longer valid ({status}) as of {as_of_str}.",
                    }
                )
            elif (
                status != "licensed"
                or audience not in rights.get("allowed_audiences", [])
                or (purpose and purpose not in rights.get("allowed_purposes", []))
                or asset.get("contains_real_people") is True
                or asset.get("contains_music") is True
            ):
                drift_holds.append(
                    {
                        "code": "ASSET_SCOPE_INVALIDATED",
                        "shot_id": sid,
                        "asset_id": aid,
                        "start_s": start_s,
                        "end_s": end_s,
                        "interval": interval,
                        "detail": f"Asset {aid} scope or rights no longer permit audience={audience}, purpose={purpose}.",
                    }
                )
    return drift_issues, drift_holds


def inspect_film_directory(
    directory: Path, raw_spec: dict | None = None, *, initial_readback=False, input_digest=None, input_dir=None,
) -> dict:
    """Independently play back and verify an assembled film directory."""
    try:
        primary = "storyboard.json"
        storyboard = decode(read_local(directory, primary))
        require(isinstance(storyboard, dict) and storyboard.get("format") == "nexusmith/storyboard@1", "INVALID_SCENE")
        primary = "timeline.json"
        timeline = decode(read_local(directory, primary))
        require(isinstance(timeline, dict) and timeline.get("format") == "nexusmith/timeline@1", "INVALID_TIMELINE")
        primary = "subtitles.vtt"
        cues = parse_vtt_bytes(read_local(directory, primary))
    except (OSError, ValueError, Problem):
        return {
            "status": "needs_input", "delivery": "held", "playback": {"checked": False, "decoded_shots": 0},
            "issues": [{"code": "INVALID_MEDIA_FILE", "file": primary}], "review_items": [], "holds": [],
            "affected_intervals": [], "excluded": {"evidence": [], "assets": []},
        }

    issues: list[dict] = []
    review_items: list[dict] = []
    holds = list(storyboard.get("holds", []))

    expected = storyboard
    if raw_spec is not None:
        drift_issues, drift_holds = _check_film_spec_drift(storyboard, raw_spec)
        issues.extend(drift_issues)
        holds.extend(drift_holds)
        if not initial_readback and not drift_issues and not drift_holds and (
            input_dir is not None or not any(a.get("file") for a in raw_spec["assets"].values())
        ):
            expected = compile_storyboard(raw_spec, input_dir)
            if digest(expected) != digest(storyboard):
                issues.append({"code": "STORYBOARD_CHANGED", "file": "storyboard.json"})
    if not initial_readback:
        from .media_set import media_file_issues

        issues.extend(media_file_issues(directory, "film", expected, build_evidence_map, input_digest=input_digest))

    w = storyboard["video"]["width"]
    h = storyboard["video"]["height"]
    total_dur_s = float(storyboard["total_duration_s"])
    total_dur_ms = round(total_dur_s * 1000)

    # 1. Timeline continuity and duration checks
    tl_entries = timeline.get("entries", [])
    prev_end = 0.0
    for idx, entry in enumerate(tl_entries):
        st = float(entry["timeline_start_s"])
        en = float(entry["timeline_end_s"])
        if idx > 0 and st - prev_end > 1e-2:
            issues.append(
                {
                    "code": "TIMELINE_GAP",
                    "shot_id": entry["shot_id"],
                    "previous_end_s": prev_end,
                    "start_s": st,
                }
            )
        elif idx > 0 and prev_end - st > 1e-2:
            issues.append(
                {
                    "code": "TIMELINE_OVERLAP",
                    "shot_id": entry["shot_id"],
                    "previous_end_s": prev_end,
                    "start_s": st,
                }
            )
        prev_end = en

    # 2. Cross-scene chronological timeline order check
    scenes = storyboard.get("scenes", [])
    prev_order = None
    prev_sid = None
    for sc in scenes:
        t_ord = sc.get("timeline_order")
        if prev_order is not None and t_ord is not None and t_ord < prev_order and not sc.get("flashback", False):
                issues.append(
                    {
                        "code": "TIMELINE_INCONSISTENCY",
                        "shot_id": sc["id"],
                        "previous_shot_id": prev_sid,
                        "previous_timeline_order": prev_order,
                        "timeline_order": t_ord,
                        "detail": f"Timeline moved backward from {prev_sid} ({prev_order}) to {sc['id']} ({t_ord}).",
                    }
                )
        prev_order = t_ord
        prev_sid = sc["id"]

    # 3. Cross-scene unit consistency check
    family_units: dict[str, list[tuple[str, str, str]]] = {}
    for sc in scenes:
        for dv in sc.get("displayed_values", []):
            fam = _unit_family(dv["unit"], dv.get("dimension_group"))
            if fam:
                family_units.setdefault(fam, []).append((sc["id"], dv["ref"], _canonical_unit(dv["unit"])))
    for fam, occurrences in family_units.items():
        distinct = sorted({u for _, _, u in occurrences})
        if len(distinct) > 1:
            issues.append(
                {
                    "code": "CROSS_SCENE_UNIT_INCONSISTENCY",
                    "dimension_group": fam,
                    "units": distinct,
                    "occurrences": [{"shot_id": s, "ref": r, "unit": u} for s, r, u in occurrences],
                    "detail": f"Inconsistent {fam} units across scenes: {', '.join(distinct)}.",
                }
            )

    # 4. Subtitle timing, overlap, out-of-range, clipping, and missing checks
    sorted_cues = sorted(cues, key=lambda c: (c["start_ms"], c["end_ms"]))
    sub_font = ImageFont.load_default(size=max(16, int(h * 0.030)))
    dummy_draw = ImageDraw.Draw(Image.new("RGB", (w, h)))
    max_sub_width = int(w * 0.90)

    for idx, cue in enumerate(sorted_cues):
        if cue["end_ms"] <= cue["start_ms"]:
            issues.append({"code": "INVALID_SUBTITLE_TIMING", "cue_id": cue["id"], "start_tc": cue["start_tc"], "end_tc": cue["end_tc"]})
        if cue["end_ms"] > total_dur_ms + 100:
            issues.append(
                {
                    "code": "SUBTITLE_OUT_OF_RANGE",
                    "cue_id": cue["id"],
                    "end_ms": cue["end_ms"],
                    "video_duration_ms": total_dur_ms,
                }
            )
        if not cue["text"].strip():
            issues.append({"code": "SUBTITLE_MISSING", "cue_id": cue["id"], "detail": "Subtitle cue text is empty."})
        if idx > 0 and sorted_cues[idx - 1]["end_ms"] > cue["start_ms"]:
            issues.append(
                {
                    "code": "SUBTITLE_OVERLAP",
                    "previous_cue": sorted_cues[idx - 1]["id"],
                    "cue_id": cue["id"],
                    "overlap_ms": sorted_cues[idx - 1]["end_ms"] - cue["start_ms"],
                }
            )
        lines = cue["text"].splitlines() or [""]
        if len(lines) > 2:
            issues.append(
                {
                    "code": "SCREEN_CLIPPING",
                    "target": f"subtitle:{cue['id']}",
                    "detail": f"Subtitle exceeds 2 lines ({len(lines)} lines) in bottom safe area.",
                }
            )
        for line in lines:
            try:
                face = font_for(line, sub_font, f"subtitle:{cue['id']}")
            except Problem as exc:
                issues.append({"code": exc.code, "target": exc.path, "cue_id": cue["id"]})
                continue
            bbox = dummy_draw.textbbox((0, 0), line, font=face)
            line_w = bbox[2] - bbox[0]
            if line_w > max_sub_width:
                issues.append(
                    {
                        "code": "SCREEN_CLIPPING",
                        "target": f"subtitle:{cue['id']}",
                        "line_width_px": line_w,
                        "max_width_px": max_sub_width,
                        "detail": f"Subtitle line width ({line_w}px) exceeds safe area ({max_sub_width}px).",
                    }
                )

    # 5. Per-shot checks: missing subtitles, displayed value vs subtitle & evidence, screen clipping/overlap
    evidence_catalog = storyboard.get("evidence", {})
    shots_dir = directory / "shots"
    for sc in scenes:
        sid = sc["id"]
        s_start_ms = round(sc["timeline_start_s"] * 1000)
        s_end_ms = round(sc["timeline_end_s"] * 1000)
        overlapping = [c for c in sorted_cues if c["end_ms"] > s_start_ms and c["start_ms"] < s_end_ms and c["text"].strip()]
        expected_cue_ids = [sub["id"] for sub in sc.get("subtitles", [])]
        actual_cue_ids = {c["id"] for c in sorted_cues}
        for cid in expected_cue_ids:
            if cid not in actual_cue_ids:
                issues.append(
                    {
                        "code": "SUBTITLE_MISSING",
                        "shot_id": sid,
                        "cue_id": cid,
                        "interval": sc["timeline_range"],
                        "detail": f"Expected subtitle cue {cid} is missing from subtitles.vtt.",
                    }
                )
        if not overlapping:
            issues.append(
                {
                    "code": "SUBTITLE_MISSING",
                    "shot_id": sid,
                    "interval": sc["timeline_range"],
                    "detail": f"No subtitle covers shot {sid} ({sc['timeline_range']}).",
                }
            )

        combined_sub_text = " ".join(c["text"] for c in overlapping)
        sub_pairs = _extract_number_unit_pairs(combined_sub_text)
        sub_nums = _extract_numeric_tokens(combined_sub_text)

        for dv in sc.get("displayed_values", []):
            ref = dv["ref"]
            if ref in evidence_catalog:
                ev = evidence_catalog[ref]
                if dv["text"].strip() != ev["display"].strip():
                    issues.append(
                        {
                            "code": "EVIDENCE_VALUE_MISMATCH",
                            "shot_id": sid,
                            "ref": ref,
                            "displayed": dv["text"],
                            "evidence_display": ev["display"],
                        }
                    )
            disp_nums = _extract_numeric_tokens(dv["text"])
            disp_unit = _canonical_unit(dv["unit"])
            if disp_nums and overlapping:
                expected_num = disp_nums[0]
                disp_fam = _unit_family(dv["unit"], dv.get("dimension_group"))
                # Check if subtitle states same unit (or same unit family) with a conflicting value or unit
                exact_pair_found = any(n == expected_num and u == disp_unit for n, u in sub_pairs)
                if not exact_pair_found:
                    same_unit_diff_val = [n for n, u in sub_pairs if u == disp_unit and n != expected_num]
                    same_fam_diff_unit = [
                        (n, u) for n, u in sub_pairs if disp_fam and _unit_family(u) == disp_fam and u != disp_unit
                    ]
                    if same_unit_diff_val or same_fam_diff_unit or (expected_num not in sub_nums):
                        issues.append(
                            {
                                "code": "DISPLAY_SUBTITLE_MISMATCH",
                                "shot_id": sid,
                                "ref": ref,
                                "displayed": dv["text"],
                                "subtitle_text": combined_sub_text,
                                "detail": f"Displayed value '{dv['text']}' ({ref}) does not match subtitle.",
                            }
                        )

        # Check shot bounding boxes for screen clipping and text overlap
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
            issues.append({"code": "INVALID_SCENE", "file": "storyboard.json"})
            continue
        if not sc["held"]:
            try:
                shot_meta = decode(read_local(shots_dir, f"{sid}.json"))
            except (OSError, Problem, ValueError):
                issues.append({"code": "INVALID_SHOT_DATA", "shot_id": sid})
                continue
            text_boxes = []
            for elem in shot_meta.get("elements", []):
                x0, y0, x1, y1 = elem["bbox"]
                if x0 < SAFE_MARGIN_X or y0 < SAFE_MARGIN_Y or x1 > w - SAFE_MARGIN_X or y1 > h - SAFE_MARGIN_Y:
                    issues.append(
                        {
                            "code": "SCREEN_CLIPPING",
                            "shot_id": sid,
                            "target": elem["element_id"],
                            "bbox": elem["bbox"],
                            "safe_bounds": [SAFE_MARGIN_X, SAFE_MARGIN_Y, w - SAFE_MARGIN_X, h - SAFE_MARGIN_Y],
                        }
                    )
                if not elem["element_id"].startswith("panel."):
                    text_boxes.append(elem)
            for i in range(len(text_boxes)):
                ax0, ay0, ax1, ay1 = text_boxes[i]["bbox"]
                for j in range(i + 1, len(text_boxes)):
                    bx0, by0, bx1, by1 = text_boxes[j]["bbox"]
                    if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                        issues.append(
                            {
                                "code": "TEXT_OVERLAP",
                                "shot_id": sid,
                                "elements": [text_boxes[i]["element_id"], text_boxes[j]["element_id"]],
                            }
                        )

    # 6. Real playback verification with ffprobe & ffmpeg frame decoding
    playback = {"checked": False, "decoded_shots": 0}
    final_mp4 = directory / "final.mp4"
    if holds:
        playback["withheld_due_to_holds"] = True
    elif not final_mp4.is_file():
        issues.append({"code": "VIDEO_MISSING", "file": "final.mp4"})
    else:
        try:
            probe = probe_media(final_mp4)
        except Problem as exc:
            code = exc.code if exc.code == "UNSAFE_FILE" else "PLAYBACK_PROBE_FAILED"
            issues.append({"code": code, "file": "final.mp4", "detail": f"Unable to probe final.mp4 ({exc.code})."})
            probe = None
        except (OSError, subprocess.SubprocessError, ValueError):
            issues.append({"code": "PLAYBACK_PROBE_FAILED", "file": "final.mp4", "detail": "Unable to probe final.mp4."})
            probe = None
        if probe is not None:
            streams = probe.get("streams", [])
            video_streams = [s for s in streams if s.get("codec_type") == "video"]
            audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
            if not video_streams:
                issues.append({"code": "PLAYBACK_PROBE_FAILED", "file": "final.mp4", "detail": "No video stream found."})
            else:
                vs = video_streams[0]
                if vs.get("width") != w or vs.get("height") != h:
                    issues.append(
                        {
                            "code": "RESOLUTION_MISMATCH",
                            "expected": [w, h],
                            "actual": [vs.get("width"), vs.get("height")],
                        }
                    )
            if audio_streams:
                issues.append(
                    {
                        "code": "UNEXPECTED_AUDIO_STREAM",
                        "file": "final.mp4",
                        "detail": "Explanatory video must be silent (no music or audio stream).",
                    }
                )
            probed_dur = float((probe.get("format") or {}).get("duration", 0.0))
            if abs(probed_dur - total_dur_s) > 0.25:
                issues.append(
                    {
                        "code": "TIMELINE_DURATION_MISMATCH",
                        "expected_s": total_dur_s,
                        "actual_s": round(probed_dur, 4),
                    }
                )

            decoded_count = 0
            for sc in scenes:
                mid_s = (sc["timeline_start_s"] + sc["timeline_end_s"]) / 2.0
                rgb = decode_frame_at(final_mp4, mid_s, w, h)
                if rgb is None:
                    issues.append(
                        {
                            "code": "PLAYBACK_DECODE_FAILED",
                            "shot_id": sc["id"],
                            "timestamp_s": round(mid_s, 3),
                        }
                    )
                else:
                    decoded_count += 1
                    sample = rgb[:: max(3, (len(rgb) // 300) * 3)]
                    if len(set(sample)) <= 1:
                        issues.append({"code": "BLANK_FRAME", "shot_id": sc["id"], "timestamp_s": round(mid_s, 3)})
            playback = {
                "checked": True,
                "file": "final.mp4",
                "duration_s": round(probed_dur, 4),
                "audio_streams": len(audio_streams),
                "decoded_shots": decoded_count,
            }

    review_items.extend(
        [
            {"kind": "human_visual_review", "target": "final.mp4", "check": "Verify diagram clarity, color contrast, and subtitle readability during playback."},
            {"kind": "human_editorial_review", "target": "storyboard.json", "check": "Confirm narrative pacing, audience tone, and scope of excluded items."},
        ]
    )

    delivery = "held" if (holds or issues) else "ready_for_review"
    return {
        "status": "needs_input" if (holds or issues) else "ok",
        "delivery": delivery,
        "playback": playback,
        "holds": holds,
        "affected_intervals": [
            {"shot_id": h_item["shot_id"], "asset_id": h_item["asset_id"], "code": h_item["code"], "interval": h_item["interval"]}
            for h_item in holds
        ],
        "excluded": storyboard.get("excluded", {"evidence": [], "assets": []}),
        "issues": issues,
        "review_items": review_items,
    }


def build_evidence_map(storyboard: dict, input_digest: str, file_digests: dict[str, str]) -> dict:
    """Machine-readable mapping from output elements/files to versioned input refs (for #81 selective refresh)."""
    elements = []
    by_ref: dict[str, dict[str, list[str]]] = {}

    def _add(elem_id: str, kind: str, files: list[str], ev_refs: list[str], asset_refs: list[str] = ()):
        elements.append(
            {
                "element_id": elem_id,
                "kind": kind,
                "files": files,
                "evidence_refs": list(ev_refs),
                "asset_refs": list(asset_refs),
            }
        )
        for ref in [*ev_refs, *asset_refs]:
            bucket = by_ref.setdefault(ref, {"elements": [], "files": []})
            if elem_id not in bucket["elements"]:
                bucket["elements"].append(elem_id)
            for fname in files:
                if fname not in bucket["files"]:
                    bucket["files"].append(fname)

    has_final = "final.mp4" in file_digests
    for sc in storyboard["scenes"]:
        sid = sc["id"]
        shot_files = [
            f
            for f in (f"shots/{sid}.mp4", f"shots/{sid}.json", f"shots/{sid}.png", "storyboard.json", "timeline.json")
            if f in file_digests
        ]
        if has_final:
            shot_files.append("final.mp4")
        _add(f"shot:{sid}", "shot", shot_files, sc["evidence_refs"], sc["asset_refs"])
        for dv in sc["displayed_values"]:
            _add(f"display:{sid}:{dv['ref']}", "displayed_value", shot_files, [dv["ref"]], sc["asset_refs"])
        for sub in sc["subtitles"]:
            sub_files = [f for f in ("subtitles.vtt", "subtitles.srt", "subtitles.json", "storyboard.json") if f in file_digests]
            _add(f"subtitle:{sub['id']}", "subtitle", sub_files, sub["refs"])

    files_index = {}
    for fname, fdig in sorted(file_digests.items()):
        linked_elems = [e["element_id"] for e in elements if fname in e["files"]]
        linked_refs = sorted(
            {r for e in elements if fname in e["files"] for r in (*e["evidence_refs"], *e["asset_refs"])}
        )
        files_index[fname] = {"digest": fdig, "elements": linked_elems, "refs": linked_refs}

    return {
        "format": "nexusmith/evidence-map@1",
        "module": "film",
        "title": storyboard["title"],
        "as_of": storyboard["as_of"],
        "input_digest": input_digest,
        "files": files_index,
        "elements": elements,
        "by_ref": by_ref,
    }


def render_rebuild_md(storyboard: dict, input_name: str, input_digest: str, replaced_shot: str | None = None) -> bytes:
    lines = [
        f"# Regeneration & Single-Shot Replacement Procedure: {storyboard['title']}",
        "",
        "## Production Policy",
        f"- Audience: `{storyboard['audience']}` | Purpose: `{storyboard['purpose']}` | As of: `{storyboard['as_of']}`",
        "- Silent synthetic explanatory video only (`audio: none`, `music: false`, `real_people: false`).",
        f"- Short-form cap: <= {int(MAX_SHOT_SECONDS)}s per shot, <= {int(MAX_TOTAL_SECONDS)}s total (long-form bulk generation is out of scope).",
        "",
        "## Input Provenance",
        f"- Input file: `{input_name}`",
        f"- Input digest: `{input_digest}`",
    ]
    if replaced_shot:
        lines.append(f"- Selective replacement applied to shot: `{replaced_shot}` (other shots preserved byte-for-byte)")
    lines.extend(
        [
            "",
            "## Commands",
            "```sh",
            "# Full production from storyboard:",
            f"nexusmith film {input_name} --out <NEW_DIR>",
            "",
            "# Replace a single shot while preserving unchanged shots:",
            "nexusmith film <UPDATED_INPUT.json> --from-dir <PREV_DIR> --replace-shot <SHOT_ID> --out <NEXT_DIR>",
            "",
            "# Independent playback and consistency inspection:",
            f"nexusmith film {input_name} --check <NEW_DIR>",
            "```",
            "",
            "## Shot Timeline",
        ]
    )
    for sc in storyboard["scenes"]:
        status = "HELD" if sc["held"] else "OK"
        lines.append(
            f"- `{sc['id']}` ({sc['timeline_range']}, {sc['duration_s']}s, {status}): "
            f"{sc['goal']} | refs: {', '.join(sc['evidence_refs']) or 'none'}"
        )
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def _load_still_asset(spec: dict, scene: dict, input_dir: Path) -> Image.Image | None:
    for aid in scene["asset_refs"]:
        asset = spec["assets"].get(aid)
        if asset and asset.get("file"):
            raw = read_local(input_dir, asset["file"])
            expected = next(item["file_digest"] for item in scene["asset_rights"] if item["asset_id"] == aid)
            require(digest(raw) == expected, "STALE_ASSET", scene["id"], "conflict")
            from io import BytesIO

            with Image.open(BytesIO(raw)) as img:
                return img.copy()
    return None


def produce_film(
    input_path: Path,
    out_dir: Path,
    *,
    replace_shot: str | None = None,
    from_dir: Path | None = None,
) -> dict:
    """Produce individual short shots, subtitles, timeline, assembled MP4, evidence map, and inspection report."""
    raw_bytes = read_local(input_path.parent, input_path.name)
    input_digest = digest(raw_bytes)
    spec = decode(raw_bytes)
    storyboard = compile_storyboard(spec, input_dir=input_path.parent)

    if replace_shot is not None:
        require(from_dir is not None and from_dir.is_dir(), "PREVIOUS_DIR_REQUIRED", "from_dir")
        require(any(sc["id"] == replace_shot for sc in storyboard["scenes"]), "UNKNOWN_SHOT", replace_shot)
        original = read_local(from_dir, "storyboard.json")
        previous = decode(original)
        previous_files = decode(read_local(from_dir, "evidence-map.json"))["files"]
        require(
            digest(original) == previous_files["storyboard.json"]["digest"]
            and previous["audience"] == storyboard["audience"] and previous["purpose"] == storyboard["purpose"],
            "PREVIOUS_SCOPE_MISMATCH", status="denied",
        )
        prior_scenes = {sc["id"]: sc for sc in previous["scenes"]}
    elif from_dir is not None:
        require(False, "INVALID_REQUEST", "from_dir requires --replace-shot")

    require(not out_dir.exists(), "DIRECTORY_NOT_EMPTY", str(out_dir))
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    shots_dir = out_dir / "shots"
    shots_dir.mkdir(mode=0o700, exist_ok=False)

    file_digests: dict[str, str] = {}
    timeline_entries = []
    preserved_shots = []
    rendered_shots = []

    for sc in storyboard["scenes"]:
        sid = sc["id"]
        if sc["held"]:
            timeline_entries.append(
                {
                    "order": sc["order"],
                    "shot_id": sid,
                    "clip": None,
                    "held": True,
                    "timeline_start_s": sc["timeline_start_s"],
                    "timeline_end_s": sc["timeline_end_s"],
                    "duration_s": sc["duration_s"],
                    "frames": sc["frames"],
                }
            )
            continue

        reuse = (
            replace_shot is not None
            and sid != replace_shot
            and from_dir is not None
            and (from_dir / "shots" / f"{sid}.mp4").is_file()
            and (from_dir / "shots" / f"{sid}.json").is_file()
            and (from_dir / "shots" / f"{sid}.png").is_file()
        )
        if reuse:
            old = prior_scenes.get(sid)
            require(
                old and not old.get("held") and old.get("source_digest") == sc["source_digest"]
                and old["asset_rights"] == sc["asset_rights"],
                "STALE_SHOT", sid, "conflict",
            )
            prev_shots = from_dir / "shots"
            mp4_bytes = read_local(prev_shots, f"{sid}.mp4")
            png_bytes = read_local(prev_shots, f"{sid}.png")
            meta_bytes = read_local(prev_shots, f"{sid}.json")
            require(
                all(previous_files[f"shots/{sid}.{fmt}"]["digest"] == digest(raw)
                    for fmt, raw in (("mp4", mp4_bytes), ("png", png_bytes), ("json", meta_bytes))),
                "STALE_SHOT", sid, "conflict",
            )
            shot_meta = decode(meta_bytes)
            require(
                shot_meta.get("width") == storyboard["video"]["width"]
                and shot_meta.get("height") == storyboard["video"]["height"]
                and shot_meta.get("fps") == storyboard["video"]["fps"],
                "SHOT_FORMAT_MISMATCH",
                sid,
            )
            _write_new_bytes(shots_dir, f"{sid}.mp4", mp4_bytes)
            _write_new_bytes(shots_dir, f"{sid}.png", png_bytes)
            _write_new_bytes(shots_dir, f"{sid}.json", meta_bytes)
            preserved_shots.append(sid)
        else:
            still = _load_still_asset(spec, sc, input_path.parent)
            shot_meta = encode_shot(
                storyboard,
                sc,
                shots_dir / f"{sid}.mp4",
                shots_dir / f"{sid}.png",
                still_image=still,
            )
            mp4_bytes = (shots_dir / f"{sid}.mp4").read_bytes()
            png_bytes = (shots_dir / f"{sid}.png").read_bytes()
            meta_bytes = (json.dumps(shot_meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            _write_new_bytes(shots_dir, f"{sid}.json", meta_bytes)
            rendered_shots.append(sid)

        file_digests[f"shots/{sid}.mp4"] = digest(mp4_bytes)
        file_digests[f"shots/{sid}.png"] = digest(png_bytes)
        file_digests[f"shots/{sid}.json"] = digest(meta_bytes)
        timeline_entries.append(
            {
                "order": sc["order"],
                "shot_id": sid,
                "clip": f"shots/{sid}.mp4",
                "clip_digest": shot_meta["clip_digest"],
                "held": False,
                "source_in_s": 0.0,
                "source_out_s": sc["duration_s"],
                "timeline_start_s": sc["timeline_start_s"],
                "timeline_end_s": sc["timeline_end_s"],
                "duration_s": sc["duration_s"],
                "frames": sc["frames"],
            }
        )

    timeline_doc = {
        "format": "nexusmith/timeline@1",
        "title": storyboard["title"],
        "fps": storyboard["video"]["fps"],
        "width": storyboard["video"]["width"],
        "height": storyboard["video"]["height"],
        "total_duration_s": storyboard["total_duration_s"],
        "entries": timeline_entries,
    }
    timeline_bytes = (json.dumps(timeline_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "timeline.json", timeline_bytes)
    file_digests["timeline.json"] = digest(timeline_bytes)

    vtt_bytes, srt_bytes, subs_doc = render_subtitles(storyboard)
    subs_json_bytes = (json.dumps(subs_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "subtitles.vtt", vtt_bytes)
    _write_new_bytes(out_dir, "subtitles.srt", srt_bytes)
    _write_new_bytes(out_dir, "subtitles.json", subs_json_bytes)
    file_digests["subtitles.vtt"] = digest(vtt_bytes)
    file_digests["subtitles.srt"] = digest(srt_bytes)
    file_digests["subtitles.json"] = digest(subs_json_bytes)

    if not storyboard["holds"]:
        concat_bytes, final_bytes = assemble_video(out_dir, [sc["id"] for sc in storyboard["scenes"]])
        file_digests["concat.txt"] = digest(concat_bytes)
        file_digests["final.mp4"] = digest(final_bytes)

    storyboard_bytes = (json.dumps(storyboard, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "storyboard.json", storyboard_bytes)
    file_digests["storyboard.json"] = digest(storyboard_bytes)

    inspection = inspect_film_directory(out_dir, raw_spec=spec, initial_readback=True)
    storyboard["delivery"] = inspection["delivery"]
    # Refresh storyboard.json is not needed because inspection.json records final delivery status
    inspection_bytes = (json.dumps(inspection, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "inspection.json", inspection_bytes)
    file_digests["inspection.json"] = digest(inspection_bytes)

    rebuild_bytes = render_rebuild_md(storyboard, input_path.name, input_digest, replaced_shot=replace_shot)
    _write_new_bytes(out_dir, "REBUILD.md", rebuild_bytes)
    file_digests["REBUILD.md"] = digest(rebuild_bytes)

    ev_map = build_evidence_map(storyboard, input_digest, file_digests)
    ev_map_bytes = (json.dumps(ev_map, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_new_bytes(out_dir, "evidence-map.json", ev_map_bytes)
    file_digests["evidence-map.json"] = digest(ev_map_bytes)

    from .media_set import media_file_issues

    index_issues = media_file_issues(out_dir, "film", storyboard, build_evidence_map, input_digest=input_digest)
    if index_issues:
        inspection["issues"].extend(index_issues)
        inspection.update(status="needs_input", delivery="held")

    return {
        "status": inspection["status"],
        "title": storyboard["title"],
        "directory": str(out_dir),
        "delivery": inspection["delivery"],
        "total_duration_s": storyboard["total_duration_s"],
        "rendered_shots": rendered_shots,
        "preserved_shots": preserved_shots,
        "holds": inspection["holds"],
        "affected_intervals": inspection["affected_intervals"],
        "excluded": inspection["excluded"],
        "issues": inspection["issues"],
        "review_items": inspection["review_items"],
        "playback": inspection["playback"],
        "files": sorted(file_digests),
    }


def run_cli(args):
    if args.check:
        require(args.replace_shot is None and args.from_dir is None, "INVALID_REQUEST")
        raw = read_local(args.input.parent, args.input.name)
        return inspect_film_directory(args.check, decode(raw), input_digest=digest(raw), input_dir=args.input.parent)
    return produce_film(args.input, args.out, replace_shot=args.replace_shot, from_dir=args.from_dir)
