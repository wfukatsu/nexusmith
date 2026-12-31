"""Private production workspaces, explicit preferences, and verified learner bundles."""

import os
import re
from dataclasses import asdict
from io import BytesIO
from pathlib import Path, PurePosixPath
from stat import S_IFDIR, S_IFMT, S_IFREG
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .brief import decode, digest, encoded, require, translate_failures
from .learning_pptx import check_deck, render
from .learning_review import (
    PERSPECTIVES,
    inspect_render,
    load_reviews,
    review_workbook,
    templates,
)
from .ux_trial import write_new
from .visual_qa import clean, command
from .workspace import read_input_file, read_local

DEFAULTS = {
    "audience": "beginners", "objective": "apply the course goals independently",
    "mode": "self-study", "sources": "provided material", "depth": "task-based",
    "master": "bundled", "design": "diagram-led", "illustration": "flat",
    "formats": ["pptx", "pdf", "combined", "guide", "zip"], "destination": "local",
}
FORMATS = {"pptx", "pdf", "combined", "guide", "zip", "exercises", "google"}
PREFERENCES = set(DEFAULTS) | {"google_master_id"}
PRIVATE_FILES = {"review-report.xlsx", "intake.json", "release.json", "exercise-checks.json",
                 "learning-plan.md", "sources.json", *(role+".jsonl" for role in PERSPECTIVES)}


def drive_parent(destination):
    """Recognize an exact Drive folder ID or a folder link from the intake."""
    link = re.fullmatch(r"https://drive\.google\.com/drive/(?:u/\d+/)?folders/"
                        r"([A-Za-z0-9_-]+)/?(?:\?[^#]*)?", destination)
    if link:
        return link[1]
    if destination != "local" and re.fullmatch(r"[A-Za-z0-9_-]+", destination):
        return destination
    return None


def resolve_preferences(choices):
    require(isinstance(choices, dict) and choices.keys() <= PREFERENCES, "UNKNOWN_PREFERENCE")
    resolved = {}
    for field, value in choices.items():
        if value == "auto":
            require(field in DEFAULTS, "INVALID_PREFERENCE", field)
            value = DEFAULTS[field]
        if field == "formats":
            require(isinstance(value, list) and value and all(isinstance(v, str) for v in value)
                    and set(value) <= FORMATS and ("zip" not in value or set(value) - {"zip", "google"})
                    and len(value) == len(set(value)), "INVALID_FORMATS")
        else:
            require(isinstance(value, str) and value.strip() and len(value) <= 1000,
                    "INVALID_PREFERENCE", field)
        resolved[field] = value
    if "master" in resolved:
        require(resolved["master"] in ("bundled", "pptx", "google"), "INVALID_PREFERENCE", "master")
    if "illustration" in resolved:
        require(resolved["illustration"] in ("flat", "outline"), "INVALID_PREFERENCE", "illustration")
    if "google_master_id" in resolved:
        require(resolved["google_master_id"] != "bundled" and
                re.fullmatch(r"[A-Za-z0-9_-]+", resolved["google_master_id"]),
                "INVALID_PREFERENCE", "google_master_id")
    missing = [k for k in DEFAULTS if k not in resolved]
    if "google" in resolved.get("formats", []):
        if "destination" in resolved:
            require(drive_parent(resolved["destination"]), "DRIVE_PARENT_REQUIRED")
        require(resolved.get("master") != "pptx", "MASTER_SELECTION_MISMATCH")
        if resolved.get("master") == "google" and "google_master_id" not in resolved:
            missing.append("google_master_id")
    return {"choices": choices, "resolved": resolved, "missing": missing}


def intake(answers, target, reuse=None):
    """Persist only explicit answers. Silence leaves a field open."""
    require(isinstance(answers, dict), "UNKNOWN_PREFERENCE")
    existing = settings(reuse, ready=False) if reuse else {}
    choices = dict(existing.get("choices", {}))
    choices.update(answers)
    if "master" in answers and answers["master"] != "google" and "google_master_id" not in answers:
        choices.pop("google_master_id", None)
    state = resolve_preferences(choices)
    missing = state["missing"]
    write_new(target, {"intake.json": encoded(state)})
    return {"status": "needs_input" if missing else "ok", "missing": missing,
            "delegated": [k for k, v in choices.items() if v == "auto"], "settings": str(target)}


def settings(folder, ready=True):
    require(folder is not None, "INTAKE_REQUIRED")
    state = decode(read_local(folder, "intake.json"))
    require(isinstance(state, dict) and state == resolve_preferences(state.get("choices")), "INTAKE_CHANGED")
    if ready:
        require(not state["missing"], "INCOMPLETE_INTAKE")
    return state


def collect_exercises(folder):
    require(folder and folder.is_dir() and not folder.is_symlink(), "EXERCISES_REQUIRED")
    assets = {}
    for file in sorted(folder.iterdir()):
        require(re.fullmatch(r"[a-z][a-z0-9_-]*\.zip", file.name), "INVALID_EXERCISE_NAME")
        data = read_local(folder, file.name)
        with ZipFile(BytesIO(data)) as z:
            require(z.namelist() and len(set(z.namelist())) == len(z.namelist()) and
                    sum(i.file_size for i in z.infolist()) < 64_000_000, "INVALID_EXERCISE")
            entries = {}
            for item in z.infolist():
                name = PurePosixPath(item.filename)
                require(name.parts and not name.is_absolute() and ".." not in name.parts
                        and str(name)+("/" if item.is_dir() else "") == item.filename
                        and re.fullmatch(r"[A-Za-z0-9_./-]+", item.filename)
                        and S_IFMT(item.external_attr >> 16) in (0, S_IFDIR if item.is_dir() else S_IFREG),
                        "INVALID_EXERCISE_PATH")
                key = PurePosixPath(str(name).casefold())
                require("production" not in key.parts and key.name not in PRIVATE_FILES,
                        "PRIVATE_EXERCISE_FILE")
                require(key not in entries, "DUPLICATE_EXERCISE_PATH")
                entries[key] = item.is_dir()
            require(not all(entries.values()) and all(
                entries.get(parent, True) for path in entries for parent in path.parents
            ), "INVALID_EXERCISE")
            require(z.testzip() is None, "CORRUPT_EXERCISE")
        assets["exercises/"+file.name] = data
    require(assets, "EXERCISES_REQUIRED")
    return assets


def make_bundle(assets):
    require(bool(assets), "EMPTY_LEARNER_BUNDLE")
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as z:
        for name, buf in sorted(assets.items()):
            require(re.fullmatch(r"(?:slides/[a-z][a-z0-9_-]*\.pptx|pdf/[a-z][a-z0-9_-]*\.pdf|"
                                 r"exercises/[a-z][a-z0-9_-]*\.zip|study-guide\.pdf)", name),
                    "INVALID_LEARNER_FILE")
            z.writestr(ZipInfo(name), buf, compress_type=ZIP_DEFLATED)
    with ZipFile(stream) as z:
        require(sorted(z.namelist()) == sorted(assets)
                and all(z.read(name) == buf for name, buf in assets.items()), "BUNDLE_MISMATCH")
    return stream.getvalue()


def write_tree(root, assets):
    for name, buf in assets.items():
        file = root/name
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with file.open("xb") as stream:
            stream.write(buf)


def exercise_report(assets, checks):
    """Keep test evidence tied to the exact archive that was exercised."""
    report = {}
    for path, data in assets.items():
        item = Path(path).stem
        report[item] = {"status": "untested", "evidence": "", "digest": digest(data)}
    require(checks.keys() <= report.keys(), "UNKNOWN_EXERCISE")
    for key, check in checks.items():
        require(check["digest"] == report[key]["digest"], "STALE_EXERCISE_CHECK", key)
        report[key] = check
    return report


def course_plan(spec, prefs, master):
    lines = ["# "+spec["title"], "", "## Learning brief", ""]
    for field in ("audience", "objective", "mode", "depth", "sources", "master", "design", "illustration"):
        lines.append(f"- {field.capitalize()} — {prefs[field]}")
    lines.append("- Theme — "+spec.get("theme", "ocean"))
    if master:
        lines.append(f"- Master preview — {master} ({digest(read_input_file(master))})")
    for t in spec["topics"]:
        lines += ["", "## "+t["title"], "", t["goal"]]
        for s in t["sections"]:
            lines += ["", "### "+s["title"], "", s["goal"]]
            for lesson in s["lessons"]:
                lines.append("- "+lesson["title"])
                for key in ("before", "point", "example", "question", "check"):
                    if key in lesson:
                        lines.append(f"  - {key.capitalize()} — {lesson[key]}")
            lines += ["", s["summary"], "", s["quiz"]["question"],
                      "", s["application"]["question"], "", s["application"]["solution"]]
    return "\n".join(lines).encode()


def scene_digest(decks):
    """Bind the review to the actual ordered content, graphics, notes and links."""
    return digest([[key, [asdict(page) for page in scenes]] for key, scenes in decks.items()])


def create_draft(root, args, spec, decks, summary):
    from .learning_pdf import convert, portable, study_guide

    state = settings(args.settings)
    prefs = state["resolved"]
    require(prefs["master"] == "bundled" and not args.master or
            prefs["master"] in ("pptx", "google") and args.master, "MASTER_SELECTION_MISMATCH")
    require(spec.get("illustration_style", "flat") == prefs["illustration"], "ILLUSTRATION_STYLE_MISMATCH")
    formats = prefs["formats"]
    require(not {"complete-course", "study-guide", "slides", "exercises", "pdf"}.intersection(decks),
            "RESERVED_TOPIC_ID")
    require(all(s.get("application") for t in spec["topics"] for s in t["sections"]),
            "APPLICATION_REQUIRED")
    prod = root/"production"
    prod.mkdir(mode=0o700)
    slides = {}
    for topic, scenes in decks.items():
        data = render(scenes, args.master)
        check_deck(data, scenes, args.master)
        slides[topic+".pptx"] = data
    source = {**slides}
    if "guide" in formats:
        source["study-guide.docx"] = study_guide(spec)
    raw = convert(source)
    files = {"slides/"+k: v for k, v in slides.items()}
    files["slides/index.json"] = encoded(summary)
    pages = {}
    for topic, scenes in decks.items():
        path = "pdf/"+topic+".pdf"
        files[path] = portable(decks, raw, [topic])
        write_tree(prod, {path: files[path]})
        for row in inspect_render(prod/path, scenes, prod/topic):
            pages[topic+"/"+row["key"]] = row
    if "combined" in formats:
        files["pdf/complete-course.pdf"] = portable(decks, raw, list(decks))
    if "guide" in formats:
        files["study-guide.pdf"] = raw["study-guide.docx"]
    if "exercises" in formats:
        exercises = collect_exercises(args.exercises)
        files.update(exercises)
        files["exercise-checks.json"] = encoded(exercise_report(exercises, spec.get("exercise_checks", {})))
    else:
        require(not args.exercises, "UNREQUESTED_EXERCISES")
    files.update({"intake.json": encoded(state), "course.json": encoded(spec),
                  "sources.json": encoded(spec["sources"]), "learning-plan.md": course_plan(spec, prefs, args.master)})
    write_tree(prod, {k: v for k, v in files.items() if not k.startswith("pdf/") or k == "pdf/complete-course.pdf"})
    if "guide" in formats:
        text = clean(command("pdftotext", "-layout", prod/"study-guide.pdf", "-").decode())
        for t in spec["topics"]:
            for s in t["sections"]:
                require(all(clean(v) in text for v in s["application"].values()), "INCOMPLETE_STUDY_GUIDE")
    manifest = {"build_id": uuid4().hex, "scenes": scene_digest(decks),
                "hashes": {k: digest(v) for k, v in files.items()}, "pages": pages,
                "input_digest": summary["input_digest"], "formats": formats}
    revision = digest(manifest)
    write_tree(prod, {"manifest.json": encoded(manifest),
                      **{r+".jsonl": templates(pages, revision, r) for r in PERSPECTIVES}})
    return revision, pages


def read_artifacts(root, hashes):
    result = {}
    for name, expected in hashes.items():
        require(re.fullmatch(r"(?:[a-z][a-z0-9_-]*/)?[a-z][a-z0-9_.-]*", name), "INVALID_ARTIFACT_PATH")
        path = root/name
        data = read_local(path.parent, path.name, 512_000_000)
        require(digest(data) == expected, "COURSE_ARTIFACT_CHANGED", name)
        result[name] = data
    return result


def select_outputs(files, formats):
    selected = {}
    for name, buf in files.items():
        if name.startswith("slides/") and name.endswith(".pptx"):
            category = "pptx"
        elif name.startswith("pdf/"):
            category = "combined" if name == "pdf/complete-course.pdf" else "pdf"
        elif name.startswith("exercises/"):
            category = "exercises"
        elif name == "study-guide.pdf":
            category = "guide"
        else:
            continue
        if category in formats:
            selected[name] = buf
    if "zip" in formats:
        selected["course-bundle.zip"] = make_bundle(selected)
    return selected


def review_snapshot(prod, summary, decks):
    """Use the same checks for local release, status and remote delivery."""
    manifest = decode(read_local(prod, "manifest.json"))
    require(summary["input_digest"] == manifest["input_digest"], "STALE_COURSE")
    files = read_artifacts(prod, manifest["hashes"])
    require(digest(files["course.json"]) == manifest["input_digest"], "STALE_COURSE")
    if decks is None:
        from .learning import compile_course
        decks = compile_course(decode(files["course.json"]))
    require(manifest.get("scenes") == scene_digest(decks), "STALE_COURSE_SCENES")
    pages = manifest["pages"]
    require(pages.keys() == {k+"/"+p.key for k, group in decks.items() for p in group},
            "INCOMPLETE_COURSE")
    for key, page in pages.items():
        image = read_local(prod/key.split("/")[0], page["preview"])
        require(digest(image) == page["image_digest"], "STALE_PREVIEW", key)
    revision = digest(manifest)
    records, progress = load_reviews(prod, pages, revision)
    return manifest, files, revision, records, progress


def save_release_records(prod, temp, artifacts):
    """Resume an interrupted finalization only when its private files match this run."""
    for name, data in artifacts.items():
        stage = temp/name
        stage.write_bytes(data)
        try:
            os.link(stage, prod/name)
        except FileExistsError:
            require(read_local(prod, name) == data, "RELEASE_RECORD_CHANGED", name)
        finally:
            stage.unlink()


def workflow(args, spec, decks, summary):
    root = (args.course or args.review_status or args.finalize).absolute()
    prod = root/"production"
    with translate_failures("COURSE_WORKFLOW_FAILED"):
        if args.course:
            require(not os.path.lexists(root), "DIRECTORY_NOT_EMPTY")
            with TemporaryDirectory(dir=root.parent) as temp:
                draft = Path(temp)/"draft"
                draft.mkdir(mode=0o700)
                revision, pages = create_draft(draft, args, spec, decks, summary)
                require(not os.path.lexists(root), "DIRECTORY_NOT_EMPTY")
                draft.rename(root)
            return {**summary, "status": "ok", "stage": "review", "revision": revision,
                    "render_issues": {k: v["issues"] for k, v in pages.items() if v["issues"]},
                    "production": str(prod)}
        manifest, files, revision, records, progress = review_snapshot(prod, summary, decks)
        if args.review_status:
            return {"status": "ok", "revision": revision, **progress}
        require(progress["complete"], "INCOMPLETE_COURSE_REVIEW")
        outputs = select_outputs(files, manifest["formats"])
        hashes = {key: digest(buf) for key, buf in outputs.items()}
        report = review_workbook(manifest["pages"], records)
        receipt = {"input_digest": summary["input_digest"], "revision": revision,
                   "reviews": digest(records), "report": digest(report), "hashes": hashes}
        target = root/"delivery"
        require(not os.path.lexists(target), "DIRECTORY_NOT_EMPTY")
        with TemporaryDirectory(dir=root) as temp:
            stage = Path(temp)/"files"
            stage.mkdir(mode=0o700)
            write_tree(stage, outputs)
            read_artifacts(stage, hashes)
            save_release_records(prod, Path(temp), {"review-report.xlsx": report, "release.json": encoded(receipt)})
            stage.rename(target)
        return {"status": "ok", "stage": "reviewed", "delivery": str(target), **progress,
                "files": sorted(outputs), "exercise_status": {
                    key: item["status"] for key, item in decode(files.get("exercise-checks.json", b"{}")).items()
                }}


def verified_delivery(root, summary, *, decks=None, destination=None, master=None):
    """Allow uploads only from a complete, still-current, reviewed delivery."""
    require(root is not None, "FINALIZED_COURSE_REQUIRED")
    prod = root/"production"
    require((prod/"release.json").is_file() and (root/"delivery").is_dir(), "FINALIZED_COURSE_REQUIRED")
    receipt = decode(read_local(prod, "release.json"))
    manifest, files, revision, records, progress = review_snapshot(prod, summary, decks)
    require(receipt["input_digest"] == summary["input_digest"] and receipt["revision"] == revision,
            "STALE_COURSE")
    require(progress["complete"] and digest(records) == receipt["reviews"], "STALE_REVIEW")
    require(digest(read_local(prod, "review-report.xlsx")) == receipt["report"], "RELEASE_RECORD_CHANGED")
    if destination is not None:
        prefs = decode(files["intake.json"])["resolved"]
        require(drive_parent(prefs["destination"]) == destination, "DRIVE_DESTINATION_MISMATCH")
        if "google" in manifest["formats"]:
            expected = "bundled" if prefs["master"] == "bundled" else prefs.get("google_master_id")
            require(master and master == expected, "MASTER_SELECTION_MISMATCH")
        else:
            require(master is None, "UNREQUESTED_GOOGLE_SLIDES")
    approved = select_outputs(files, manifest["formats"])
    actual = read_artifacts(root/"delivery", receipt["hashes"])
    require(actual == approved, "DELIVERY_BYTES_CHANGED")
    return actual
