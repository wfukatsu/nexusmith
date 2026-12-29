"""Rehearse the three fixed fictional cases locally, without taking live inputs."""

import argparse
import os
import re
import shutil
from html import escape
from io import BytesIO
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith import dashboard, visual_qa
from nexusmith.brief import ROOT, compute, decode, digest, encoded, require
from nexusmith.changes import result
from nexusmith.inspection import inspect
from nexusmith.render import FILES, deck
from nexusmith.service import Service, request, verify
from nexusmith.workspace import Workspace
from tests import (
    fictional_controls,
    fictional_performance,
    fictional_pilot,
    fictional_quality,
    fictional_release,
    modernization_pilot,
)
from tests.fictional_pilot import command
from tests.test_media_set import answer_key

CASES = ("renewal", "bakery", "modernization")
TEMPLATE = ROOT.parent / "docs" / "fictional-portfolio.html"


def export(folder, workspace, state):
    files = workspace.files(state["bundle"])
    folder.mkdir(mode=0o700)
    for name in FILES.values():
        (folder / name).write_bytes(files[name])


def renewal(scratch, folder):
    source = scratch / "replay"
    workspace = Workspace(fictional_pilot.prepare(source))
    state = workspace.read()
    report = result(state)
    costs = [int(state["brief"]["nodes"][ref]["value"]) for ref in ("F-003", "F-002", "F-004")]
    require(
        not verify(workspace, state) and report["verdict"] == "pass"
        and state["brief"]["comparison"]["selected"] == "F-003"
        and costs == [515000, 525000, 550000], "UNEXPECTED_RENEWAL",
    )
    export(folder, workspace, state)
    shutil.copytree(source / "sources", folder / "sources")
    decision = dict(zip(("plan_c", "plan_b", "ceiling"), costs, strict=True))
    return decision, state["brief"], report, state["content_rev"]


def bakery(scratch, folder, render):
    project = scratch / "investment"
    command("demo", "--case", "bakery", *(["--media"] if render else []), "--out", project)
    workspace = Workspace(project)
    before = result(workspace.read())
    key = command("preview", project, "AS-002", "0.25", "--reason", "Fictional margin")["result"]["change_id"]
    service = Service(workspace, confirm=lambda *_: True)
    simulated = service.invoke(request(workspace.read(), "approval.record", challenge_id=key, response="approve"))
    require(simulated["status"] == "ok", "SIMULATION_FAILED")
    command("apply", project, key)
    delta = command("refresh", project)
    command("refresh", project, "--apply", delta["intent"])
    state = workspace.read()
    after = result(state)
    require(
        not verify(workspace, state) and before["verdict"] == "pass" and after["verdict"] == "fail"
        and before["rows"]["E-002"]["display"] == "21.62 months"
        and after["rows"]["E-002"]["display"] == "25.95 months"
        and state["brief"]["nodes"]["AS-005"]["value"] == "24", "UNEXPECTED_PAYBACK",
    )
    media = None
    if render:
        changes = delta["media_elements"]
        updates = {name for name, change in changes.items() if change["action"] == "update"}
        kept = sum(change["action"] == "keep" for change in changes.values())
        require(updates == answer_key() and len(updates) + kept == len(changes) == 157, "UNEXPECTED_IMPACT")
        command("media-set", project, "--out", folder)
        require(command("media-set", project, "--check", folder)["checked"], "UNCHECKED_MEDIA")
        media = {"updated": len(updates), "unchanged": kept}
    else:
        export(folder, workspace, state)
        (folder / "dashboard.html").write_bytes(dashboard.build(state)["index.html"])
    decision = {
        "payback_months": [r["rows"]["E-002"]["display"].split()[0] for r in (before, after)],
        "base_months": after["rows"]["E-001"]["display"].split()[0],
        "daily_orders": [int(state["brief"]["nodes"][ref]["value"]) for ref in ("AS-003", "AS-004")],
        "target_months": int(state["brief"]["nodes"]["AS-005"]["value"]),
        "media": media,
    }
    return decision, state["brief"], after, state["content_rev"]


def modernization(folder):
    data = modernization_pilot.exercise(folder)
    before, after = [data["scenarios"][name]["observed"] for name in ("baseline", "combined")]
    require(
        before[0] == "stage" and after[0] == "replace" and data["holds"] == ["counsel-review"]
        and not data["delivery"] and not data["human_approval"]
        and all(actual == expected for actual, expected in data["checks"].values()), "UNEXPECTED_ROADMAP",
    )
    spec = decode((folder / "combined/brief.json").read_bytes())
    report = compute(spec)
    files = {name: (folder / "combined-review" / name).read_bytes() for name in FILES.values()}
    require(not inspect(files, spec, report, 1), "INVALID_ROADMAP_DRAFT")
    decision = {
        "stage_yen": [before[1], after[1]], "stage_months": [before[2], after[2]],
        "replacement_yen": after[4], "deadline": int(spec["nodes"]["F-004"]["value"]),
        "replacement_months": int(spec["nodes"]["F-016"]["value"]),
        "checks": data["checks"], "holds": data["holds"],
    }
    return decision, spec, report, 1


def render_case(folder, target, spec, report, rev):
    files = {name: (folder / name).read_bytes() for name in FILES.values()}
    reference = BytesIO()
    deck(reference, spec, report, visual=False)
    reports, assets = visual_qa.render_pages(files, spec["flow"], compare=reference.getvalue())
    target.mkdir(mode=0o700, parents=True)
    for stub, record in reports.items():
        pdf = assets.get(stub + ".pdf", b"")
        if record["pages"] and pdf.startswith(b"%PDF-"):
            (target / (stub + ".pdf")).write_bytes(pdf)
        else:
            record["pages"] = []
            if not record["issues"]:
                record["issues"].append(visual_qa.issue("RENDER_FAILED", None, stub))
    state = {"content_rev": rev, "bundle": {"hashes": {k: digest(v) for k, v in files.items()}}}
    check = visual_qa.summarize(state, reports, None, digest(reports))
    comparison = check["comparison"]
    pages = {k: len(item["pages"]) for k, item in reports.items()}
    summary = {
        "current": check["status"], "comparison": comparison["status"], "pages": pages,
        "issues": [item for item in check["issues"] if item.get("file") != "reference"],
        "reference_issues": comparison["reference_issues"],
        "human": check["human"], "reference_human": comparison["reference_human"],
    }
    (target / "summary.json").write_bytes(encoded(summary))
    return summary


def cases(scratch, root, render):
    results, visuals = {}, {}
    for name in CASES:
        folder = root / name
        if name == "renewal":
            decision, spec, report, rev = renewal(scratch, folder)
        elif name == "bakery":
            decision, spec, report, rev = bakery(scratch, folder, render)
        else:
            decision, spec, report, rev = modernization(folder)
            folder = folder / "combined-review"
        results[name] = decision
        if render:
            visuals[name] = render_case(folder, root / "visual" / name, spec, report, rev)
    return results, visuals


def overview(root, result, metrics):
    values = {}
    for name, path in zip(CASES, ("renewal", "bakery", "modernization/combined-review"), strict=True):
        row = metrics["cases"][name]
        for key in ("minutes", "rework_minutes", "quality"):
            values[name + "_" + key] = " → ".join(map(str, row[key]))
        values[name + "_saved"] = round(100 * (1 - row["minutes"][1] / row["minutes"][0]))
        view = result["visuals"].get(name)
        slide = f"visual/{name}/slides.pdf"
        reference = f"visual/{name}/reference.pdf"
        preview = view and view["pages"]["slides"] and (root / slide).is_file()
        values[name + "_slides"] = slide if preview else path + "/" + FILES["slides"]
        values[name + "_preview"] = "PDF" if preview else "PPTX"
        if view and view["pages"]["reference"] and (root / reference).is_file():
            values[name + "_reference"] = reference
    r, b, m = (result["cases"][name] for name in CASES)
    totals = metrics["summary"]
    values.update(
        before=metrics["before_minutes"], after=metrics["after_minutes"],
        reduction=f'{totals["reduction_percent"]:g}', omissions=totals["major_omissions"],
        plan_c=f'{r["plan_c"] / 10000:g}', plan_b=f'{r["plan_b"] / 10000:g}',
        budget=f'{r["ceiling"] / 10000:g}', saving=f'{(r["plan_b"] - r["plan_c"]) / 10000:g}',
        initial=b["payback_months"][0], revised=b["payback_months"][1], target=b["target_months"],
        base=b["base_months"], normal=b["daily_orders"][0], downside=b["daily_orders"][1],
        replacement_months=m["replacement_months"],
        months=m["stage_months"][1], deadline=m["deadline"], replacement=f'{m["replacement_yen"] / 1e8:g}',
        stage=f'{m["stage_yen"][1] / 1e8:g}', roles=result["roles"], answers=result["answers"],
        current_pages=result["current_pages"], reference_pages=result["reference_pages"],
        current_issues=result["current_issues"], reference_issues=result["reference_issues"],
        no_render_hidden="hidden" if result["visuals"] else "",
        media_updated=(b["media"] or {}).get("updated", ""), media_kept=(b["media"] or {}).get("unchanged", ""),
    )
    page = TEMPLATE.read_text(encoding="utf-8")
    if not result["visuals"]:
        page = re.sub(r"<!-- render -->.*?<!-- end -->", "", page, flags=re.DOTALL)
    page = re.sub(
        r'<a href="\$(\w+_reference)" data-unavailable="([^"]+)">[^<]+</a>',
        lambda match: match[0] if match[1] in values else f'<span class="hot">{escape(match[2])}</span>',
        page,
    )
    return Template(page).substitute({k: escape(str(v)) for k, v in values.items()})


def assemble(scratch, root, render):
    decisions, visuals = cases(scratch, root, render)
    metrics = fictional_performance.exercise(root / "performance")
    controls = fictional_controls.exercise(root / "controls")
    quality = fictional_quality.exercise(root / "quality")
    release = fictional_release.exercise(root / "release")
    require(
        all(row["fictional"] is True for row in (metrics, controls, quality, release))
        and not metrics["summary"]["eligible_for_business_reporting"] and metrics["summary"]["measured_yen"] is None
        and metrics["actual_performance"] is None and metrics["actual_approvals"] == release["actual_approvals"] == 0
        and release["distribution"] == "held" and quality["actual"]["human_reviews"] == quality["actual"]["model_calls"] == 0
        and quality["actual"]["billed_yen"] is None and not controls["knowledge"]["official_approval"],
        "FICTIONAL_ONLY",
    )
    summary = {
        "fictional": True, "actual_approvals": 0, "eligible_for_business_reporting": False,
        "distribution": "held", "delivery": False, "cases": decisions, "visuals": visuals,
        "roles": quality["simulation"]["roles"], "answers": quality["simulation"]["answers"],
        "current_pages": sum(sum(v["pages"].values()) - v["pages"]["reference"] for v in visuals.values()),
        "reference_pages": sum(v["pages"]["reference"] for v in visuals.values()),
        "current_issues": sum(len(v["issues"]) for v in visuals.values()),
        "reference_issues": sum(len(v["reference_issues"]) for v in visuals.values()),
        "render_status": "not_run" if not render else "checked" if all(
            v["current"] == v["comparison"] == "checked" for v in visuals.values()
        ) else "blocked",
    }
    (root / "summary.json").write_bytes(encoded(summary))
    (root / "index.html").write_text(overview(root, summary, metrics), encoding="utf-8")
    return summary


def exercise(out: Path, *, render=False):
    """Expose only the completed private review, never a project with simulated approvals."""
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    with TemporaryDirectory(dir=out.parent) as tmp, patch.dict(os.environ, NEXUSMITH_AUTHORITY="", NEXUSMITH_KEY_REF=""):
        root = Path(tmp) / "review"
        root.mkdir(mode=0o700)
        summary = assemble(Path(tmp), root, render)
        for path in root.rglob("*"):
            require(not path.is_symlink(), "UNEXPECTED_LINK")
            path.chmod(0o700 if path.is_dir() else 0o600)
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        root.rename(out)
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path, help="New private review directory")
    cli.add_argument("--render", action="store_true", help="Render Office and draw.io PDFs, 3D and video locally")
    options = cli.parse_args()
    outcome = exercise(options.out, render=options.render)
    print(f"Fictional review only. Visual checks: {outcome['render_status']}. Distribution held.")
    if outcome["render_status"] == "blocked":
        raise SystemExit(1)
