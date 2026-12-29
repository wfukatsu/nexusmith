"""Cross-media provenance for generated Office files and native scenario media."""

import re
from pathlib import Path

from . import dashboard
from .brief import Problem, decode, digest, encoded, require
from .changes import result
from .organization import access
from .protection import check_output, write_output
from .prototype import explorer, timestamp
from .render import deck, has_formula_links, ledger
from .scene import scene
from .service import require_verified_draft
from .visuals import graphics
from .workspace import Workspace, read_local


def media_file_issues(directory, module, model, rebuild, *, input_digest=None, legacy=False):
    """Rebuild the complete index without using any path supplied by the index."""
    try:
        index = decode(read_local(directory, "evidence-map.json"))
        source = index["input_digest"]
        require(
            re.fullmatch(r"v1:sha256:[0-9a-f]{64}", source)
            and (input_digest is None or source == input_digest),
            "INVALID_MEDIA_INDEX",
        )
        names = {path.name for path in directory.iterdir()}
        expected = {"inspection.json", "REBUILD.md"}
        if module == "film":
            from .film import ID_RE

            expected.update({"storyboard.json", "timeline.json", "subtitles.vtt", "subtitles.srt", "subtitles.json"})
            if not model["holds"]:
                expected.update({"concat.txt", "final.mp4"})
            seen = set()
            for shot in model["scenes"]:
                sid = shot["id"]
                require(ID_RE.fullmatch(sid) and sid not in seen, "INVALID_MEDIA_INDEX")
                seen.add(sid)
                if not shot["held"]:
                    expected.update(f"shots/{sid}.{ext}" for ext in ("mp4", "json", "png"))
            shots = directory / "shots"
            require(not shots.is_symlink() and shots.is_dir(), "INVALID_MEDIA_INDEX")
            names.remove("shots")
            names.update("shots/" + path.name for path in shots.iterdir())
        else:
            require(module == "model_scene", "INVALID_MEDIA_INDEX")
            expected.add("rights.json")
            formats = {
                "scene_json": ("scene.json",), "obj": ("model.obj", "model.mtl"),
                "gltf": ("model.gltf",), "preview_png": ("preview.png",), "viewer_html": ("viewer.html",),
            }
            for kind in ("editable_formats", "viewing_formats"):
                for fmt in model["delivery"][kind]:
                    expected.update(formats[fmt])
            if legacy:
                expected.update({"legacy-model.obj", "legacy-scene.json"})
        if names != expected | {"evidence-map.json"}:
            return [{"code": "MEDIA_INVENTORY_CHANGED", "file": "evidence-map.json"}]
        files = index["files"]
        require(isinstance(files, dict) and expected == files.keys(), "INVALID_MEDIA_INDEX")
        issues = []
        contents = {}
        for name in sorted(expected):
            path = directory / name
            raw = read_local(path.parent, path.name, limit=256_000_000 if name.endswith(".mp4") else 32_000_000)
            actual = digest(raw)
            if actual != files[name]["digest"]:
                issues.append({"code": "MEDIA_FILE_CHANGED", "file": name})
            contents[name] = actual if module == "film" else raw
        if not issues and encoded(rebuild(model, source, contents)) != encoded(index):
            issues.append({"code": "INVALID_MEDIA_INDEX", "file": "evidence-map.json"})
        return issues
    except (OSError, TypeError, KeyError, ValueError, AttributeError, Problem):
        return [{"code": "INVALID_MEDIA_INDEX", "file": "evidence-map.json"}]


def configure(commands):
    cmd = commands.add_parser("media-set", help="Bind an internal Office and media review copy to one revision")
    cmd.add_argument("workspace", type=Path)
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", type=Path)
    cmd.set_defaults(handler=run)


def elements(spec, report, revision, *, formula_links=True, prior_design=False, overview=True):
    snapshot = ledger(spec, report, revision, media=True, formula_links=formula_links)
    entries = snapshot["entries"]
    rows = report["rows"]
    links = {}

    def bind(locator, keys, value):
        stack = list(keys)
        seen = set()
        while stack:
            key = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            stack.extend(rows[key].get("inputs", []))
        refs = sorted(rows[key]["ref"] for key in seen)
        links[locator] = {"refs": refs, "content": digest(value)}

    groups = {}
    for key, entry in entries.items():
        for locator in entry["used_in"]:
            if locator == "comparison.mp4":
                continue
            if locator.startswith("proposal.docx#"):
                locator = locator.split("@")[0]
            groups.setdefault(locator, []).append(key)
    for locator, keys in groups.items():
        basis = [key for key in keys if key in rows]
        if "REC-001" in keys:
            basis.extend(ref.split("@")[0] for ref in entries["REC-001"]["basis_refs"])
        bind(locator, basis, [entries[key] for key in keys])
    # A flow label lives in the ledger's flow array, outside the numeric graph.
    # Version that exact value so an unrelated quote revision leaves the diagram alone.
    flow_refs = []
    for i, node in enumerate(snapshot["flow"]["nodes"]):
        flow_refs.append(f"ledger.json#/flow/nodes/{i}@{digest(node)}")
        links[f"flow.drawio#n{i}"] = {"refs": [flow_refs[i]], "content": digest(node)}
        if i:
            links[f"flow.drawio#e{i}"] = {"refs": flow_refs[i - 1:i + 1], "content": digest([i - 1, i])}
    presentation = deck(None, spec, report, prior_design=prior_design, overview=overview)
    for name, (_, shape) in graphics(presentation).items():
        metadata = decode(shape._element.nvSpPr.cNvPr.get("descr"))
        basis = [item["ref"].split("@")[0] for item in metadata["basis"]]
        locator = "proposal.pptx#" + name
        bind(locator, basis, [shape.text, metadata, shape.left, shape.top, shape.width, shape.height])
        if "flow_indices" in metadata:
            links[locator]["refs"] = [flow_refs[i] for i in metadata["flow_indices"]]
    for key, row in rows.items():
        bind(f"index.html#{key}", [key], row)
    preview = {"project_uid": "preview", "sources": {}, "brief": spec, "content_rev": revision,
               "versions": {k: int(r["ref"].split("@")[1]) for k, r in rows.items()}}
    controls = dashboard.evidence(dashboard.model(preview, {}, "internal"), {})
    for control in controls["elements"]:
        keys = [ref.split("@")[0] for ref in control["refs"]]
        bind("dashboard.html#" + control["id"], keys, [rows[k] for k in keys])
    data = scene(spec, report)
    for metric in data["metrics"]:
        # The scale also depends on the highest magnitude within this unit.
        peers = [m["id"] for m in data["metrics"] if m["unit"] == metric["unit"]]
        bind("model.obj#" + metric["id"], peers, metric)
    frame = 0
    for i, shot in enumerate(data["shots"], 1):
        start = timestamp(frame, data["fps"])
        frame += shot["frames"]
        end = timestamp(frame, data["fps"])
        bind(f"comparison.mp4#shot-{i}", spec["metrics"], [shot, data["metrics"]])
        bind(f"comparison.vtt#{start}-{end}", spec["metrics"], [m["text"] for m in data["metrics"]])
    return links


def impact(old_spec, old, old_rev, spec, current, rev, *, old_formula_links=True):
    before = elements(old_spec, old, old_rev, formula_links=old_formula_links)
    after = elements(spec, current, rev)
    decisions = {}
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if a == b:
            action = "keep"
        elif a is None or b is None or (a["content"] == b["content"] and a["refs"] != b["refs"]):
            action = "review"
        else:
            action = "update"
        decisions[key] = {"action": action, "before": (a or {}).get("refs", []),
                          "after": (b or {}).get("refs", [])}
    return decisions


def review_files(workspace, state):
    require(state.get("bundle", {}).get("media"), "MEDIA_REQUIRED")
    require_verified_draft(workspace, state)
    files = workspace.files(state["bundle"])
    require({n: digest(b) for n, b in files.items()} == state["bundle"]["hashes"], "STALE_ARTIFACT")
    files.update(explorer(state))
    files["dashboard.html"] = dashboard.build(state, audience="internal")["index.html"]
    links = elements(
        state["brief"], result(state), state["content_rev"], formula_links=has_formula_links(state["bundle"]),
        prior_design=state["bundle"].get("visuals") is True,
        overview=state["bundle"].get("visuals") == 3,
    )
    files["elements.json"] = encoded(links)
    files["media-index.json"] = encoded({
        "format": "nexusmith/media-review@1", "scope": "internal-review",
        "project": digest(state["project_uid"]), "revision": state["content_rev"],
        "files": {n: digest(b) for n, b in files.items()},
    })
    return files


def run(args):
    workspace = Workspace(args.workspace)
    state = workspace.read()
    grant = access(state, "read" if args.check else "export")
    files = review_files(workspace, state)
    if args.check:
        require({p.name for p in args.check.iterdir()} == files.keys(), "INCOMPLETE_MEDIA")
        for name, data in files.items():
            require(read_local(args.check, name) == data, "STALE_MEDIA", name)
        require(check_output(workspace, state, "read") == grant, "GRANT_CHANGED", status="denied")
    else:
        write_output(workspace, state, args.out, files, grant)
    return {"revision": state["content_rev"], "manifest": digest(files["media-index.json"]),
            "files": sorted(files), "checked": bool(args.check), "internal_only": True}
