"""Cross-media provenance for generated Office files and native scenario media."""

from pathlib import Path

from . import dashboard
from .brief import Problem, decode, digest, encoded, require
from .changes import result
from .organization import access
from .protection import check_output, write_output
from .prototype import explorer, timestamp
from .render import deck, ledger
from .scene import scene
from .service import require_verified_draft
from .visuals import graphics
from .workspace import Workspace, read_local


def media_file_issues(directory, module):
    """Validate a completed export, including sidecars and otherwise invisible extra files."""
    try:
        index = decode(read_local(directory, "evidence-map.json"))
        files = index["files"]
        required = {"inspection.json", "REBUILD.md"} | (
            {"storyboard.json", "timeline.json", "subtitles.vtt", "subtitles.srt", "subtitles.json"}
            if module == "film" else {"scene.json", "rights.json"}
        )
        require(
            index["format"] == "nexusmith/evidence-map@1" and index["module"] == module
            and isinstance(files, dict) and required <= files.keys(),
            "INVALID_MEDIA_INDEX",
        )
        names = {path.name for path in directory.iterdir()}
        if module == "film":
            shots = directory / "shots"
            require(shots.is_dir() and not shots.is_symlink(), "INVALID_MEDIA_INDEX")
            names.remove("shots")
            names.update("shots/" + path.name for path in shots.iterdir())
        issues = []
        if names != files.keys() | {"evidence-map.json"}:
            issues.append({"code": "MEDIA_INVENTORY_CHANGED", "file": "evidence-map.json"})
        for name, entry in files.items():
            require(name in names, "MISSING_MEDIA_FILE")
            path = directory / name
            if digest(read_local(path.parent, path.name)) != entry["digest"]:
                issues.append({"code": "MEDIA_FILE_CHANGED", "file": name})
        return issues
    except (OSError, TypeError, KeyError, ValueError, Problem):
        return [{"code": "INVALID_MEDIA_INDEX", "file": "evidence-map.json"}]


def configure(commands):
    cmd = commands.add_parser("media-set", help="Bind an internal Office and media review copy to one revision")
    cmd.add_argument("workspace", type=Path)
    group = cmd.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", type=Path)
    cmd.set_defaults(handler=run)


def elements(spec, report, revision):
    entries = ledger(spec, report, revision, media=True)["entries"]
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
    for name, (_, shape) in graphics(deck(None, spec, report)).items():
        metadata = decode(shape._element.nvSpPr.cNvPr.get("descr"))
        basis = [item["ref"].split("@")[0] for item in metadata["basis"]]
        bind("proposal.pptx#" + name, basis,
             [shape.text, metadata, shape.left, shape.top, shape.width, shape.height])
    for i, node in enumerate(spec["flow"]):
        bind(f"flow.drawio#n{i}", [], node)
        if i:
            bind(f"flow.drawio#e{i}", [], [i - 1, i])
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


def impact(old_spec, old, old_rev, spec, current, rev):
    before = elements(old_spec, old, old_rev)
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
    links = elements(state["brief"], result(state), state["content_rev"])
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
