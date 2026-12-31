"""Build a reproducible, local review candidate without signing or publishing it."""

import os
import re
import shutil
import sys
import tomllib
from collections import Counter
from dataclasses import replace
from datetime import date
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from .brief import Problem, decode, encoded, require, translate_failures
from .release import (
    PILLOW_ADVISORY,
    PLUGIN_FILES,
    Component,
    Finding,
    Release,
    Run,
    Scan,
    evidence,
)
from .workspace import read_local

MODULES = [
    "__init__", "__main__", "advisory", "artifacts", "bridge", "brief",
    "calculation_inputs", "changes", "cli", "comparison", "contracts",
    "delivery", "discovery", "distribution", "edits", "evaluation", "exchange",
    "finance", "inspection", "intake", "knowledge", "ledger", "organization",
    "outcomes", "parallel", "playbooks", "project", "protection", "prototype",
    "reading", "refresh", "release", "render", "resources", "review_forms",
    "reviewer", "runtime", "scene", "service", "sources", "specialists",
    "telemetry", "workspace",
    "advice_pack", "assurance", "counsel_review", "handover", "strategy",
    "strategy_graph", "strategy_output", "visuals", "visual_qa", "dissent",
    "ai_strategy", "data_strategy", "finops", "risk_review",
    "media_set", "film", "model_scene", "media_fonts",
    "dashboard", "readiness", "staffing", "ux_trial", "judge_policy", "judging",
    "decision_briefs", "decision_checks",
    "learning", "learning_google", "learning_pptx", "learning_pdf",
    "learning_review", "learning_workflow",
]


OPTIONAL_TOOLS = {
    "learning-slides": ("soffice", "pdftotext", "pdftoppm"),
    "visual-qa": ("soffice", "drawio", "pdftotext", "pdftoppm", "pdffonts"),
    "film": ("ffmpeg", "ffprobe"),
    "codex": ("codex",),
    "claude": ("claude",),
}


def doctor(args):
    """Report local installation problems without touching a case or starting a host."""
    from .playbooks import catalogue

    missing = {feature: [name for name in tools if not shutil.which(name)]
               for feature, tools in OPTIONAL_TOOLS.items()}
    required = sorted({tool for feature in args.require for tool in missing[feature]})
    version = None
    packages = {}
    issues = []
    try:
        installed = distribution("nexusmith")
        version = installed.version
        require(installed.requires, "MISSING_DEPENDENCY_METADATA")
        components, _ = inventory(installed.requires)
        packages = {item.name: item.version for item in components}
        require("pillow" in packages, "MISSING_DEPENDENCY_METADATA")
    except PackageNotFoundError:
        issues.append("PACKAGE_NOT_INSTALLED")
    except Problem as error:
        issues.append(error.code)

    pillow = packages.get("pillow")
    affected = None if not pillow else PILLOW_ADVISORY.specifier.contains(pillow, prereleases=True)
    return {
        "status": "needs_input" if issues or required else "ok",
        "python": sys.version.split()[0], "version": version, "roles": len(catalogue()),
        "packages_checked": len(packages), "installation_issues": issues,
        "missing_tools": missing, "required_but_missing": required,
        "pillow": {"version": pillow, "in_reviewed_range": affected},
        "distribution": "held", "authorization": "none",
    }


def configure(commands):
    diagnostic = commands.add_parser("doctor", help="Check installed dependencies and optional tools offline")
    diagnostic.add_argument("--require", action="append", default=[], choices=sorted(OPTIONAL_TOOLS))
    diagnostic.set_defaults(handler=doctor)
    p = commands.add_parser(
        "candidate", help="Build or check a private plugin archive, inventory and release holds"
    )
    p.add_argument("root", type=Path)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path)
    target.add_argument("--check", type=Path)
    p.add_argument(
        "--evidence", type=Path, help="Trusted compatibility and scan results for this exact archive"
    )
    p.set_defaults(handler=candidate)


def inventory(requirements):
    todo = [("nexusmith", req) for req in requirements]
    components = {}
    edges = set()
    while todo:
        parent, item = todo.pop()
        req = Requirement(item)
        if req.marker and not req.marker.evaluate({"extra": ""}):
            continue
        require(not req.extras and not req.url, "UNSUPPORTED_DEPENDENCY")
        key = canonicalize_name(req.name)
        dist = distribution(key)
        require(req.specifier.contains(dist.version, prereleases=True), "VERSION_MISMATCH", key)
        edges.add((parent, key))
        if key in components:
            continue
        meta = dist.metadata
        license_name = meta.get("License-Expression") or meta.get("License")
        if not license_name or len(license_name) > 140:
            license_name = " / ".join(
                c.split(" :: ")[-1]
                for c in meta.get_all("Classifier", [])
                if c.startswith("License :: OSI Approved ::")
            )
        components[key] = Component(key, dist.version, license_name or "NOASSERTION")
        todo.extend((key, s) for s in dist.requires or [])
    return tuple(components[k] for k in sorted(components)), sorted(edges)


def assemble(root):
    names = set(PLUGIN_FILES)
    names.update("nexusmith/" + name + ".py" for name in MODULES)
    require({p.stem for p in (root / "nexusmith").glob("*.py")} == set(MODULES), "UNREVIEWED_MODULE")
    raw = {}
    for name in sorted(names):
        path = root / name
        require(root.resolve() in path.resolve().parents, "UNSAFE_FILE")
        if name in ("nexusmith/__main__.py", "nexusmith/__init__.py"):
            require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "UNSAFE_FILE")
            raw[name] = path.read_bytes()
        else:
            raw[name] = read_local(path.parent, path.name)
    project = tomllib.loads(raw["pyproject.toml"].decode())["project"]
    require(
        project.get("license") == "MIT"
        and project.get("license-files") == ["LICENSE"]
        and raw["LICENSE"].startswith(b"MIT License\n\nCopyright (c) ")
        and b"Permission is hereby granted" in raw["LICENSE"]
        and b'THE SOFTWARE IS PROVIDED "AS IS"' in raw["LICENSE"],
        "LICENSE_MISMATCH",
    )
    for host in ("claude", "codex"):
        manifest = decode(raw[f".{host}-plugin/plugin.json"])
        require(
            manifest["version"] == project["version"]
            and manifest["name"] == project["name"] == "nexusmith",
            "HOST_MISMATCH",
        )
    require(
        b"name: proposal" in raw["skills/proposal/SKILL.md"]
        and b"name: learning-slides" in raw["skills/learning-slides/SKILL.md"]
        and project["scripts"]["nexusmith"] == "nexusmith.cli:main",
        "HOST_MISMATCH",
    )
    components, edges = inventory(project["dependencies"])
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in raw.items():
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if name == "scripts/nexusmith" else 0o100644) << 16
            archive.writestr(info, data)
    bundle = stream.getvalue()
    hashes = {k: sha256(v).hexdigest() for k, v in raw.items()}
    revision = sha256(encoded(hashes)).hexdigest()
    release = Release(
        project["version"],
        revision,
        sha256(bundle).hexdigest(),
        tuple(raw),
        components,
        (),
        (),
    )
    return release, bundle, encoded({"sha256": release.sha256, "files": hashes, "dependencies": edges})


def package_gaps(runtime, raw, row, release):
    """Validate a runtime's installed CycloneDX inventory before comparing PURLs."""
    errors = []
    if sha256(raw).hexdigest() != row["sbom_sha256"]:
        errors.append("SBOM hash mismatch")
    bom = decode(raw)
    app = bom["metadata"]["component"]
    if (
        bom["bomFormat"] != "CycloneDX"
        or app["name"] != "nexusmith"
        or [h["content"] for h in app["hashes"] if h["alg"] == "SHA-256"] != [release.sha256]
    ):
        errors.append("SBOM for different candidate")
    expected = []
    for component in bom["components"]:
        name, version = component["name"], component["version"]
        require(isinstance(name, str) and name and isinstance(version, str) and version)
        purl = f"pkg:pypi/{canonicalize_name(name)}@{version}"
        if component["purl"] != purl:
            errors.append(f"inconsistent SBOM PURL for {purl}")
        expected.append(purl)
    actual = row["packages"]
    require(isinstance(actual, list) and all(isinstance(p, str) and p for p in actual))
    if runtime == f"{sys.version_info.major}.{sys.version_info.minor}":
        installed = {f"pkg:pypi/{c.name}@{c.version}" for c in release.components}
        errors.extend(f"missing from SBOM {p}" for p in sorted(installed - set(expected)))
        errors.extend(f"not installed {p}" for p in sorted(set(expected) - installed))
    for label, packages in (("SBOM", expected), ("scanner", actual)):
        if not packages:
            errors.append(f"empty {label} inventory")
        for purl, count in sorted(Counter(packages).items()):
            if count > 1:
                errors.append(f"duplicate {label} package {purl}")
    errors.extend(f"missing {p}" for p in sorted(set(expected) - set(actual)))
    errors.extend(f"unexpected {p}" for p in sorted(set(actual) - set(expected)))
    return [f"python{runtime}: {error}" for error in errors]


def checked_scan(directory, release, scan):
    """Derive coverage from the requested hosts, not a caller's success flag."""
    environments = {
        (host.partition("@")[0], re.search(r"/python(\d+\.\d+)", host)[1]) for host in release.hosts
    }
    runtimes = {"3.11", "3.14"} | {runtime for _, runtime in environments}
    errors = []
    for runtime in sorted(runtimes):
        for host in ("codex", "claude"):
            if (host, runtime) not in environments:
                errors.append(f"missing {host} python{runtime} installation")
    found = {f.identifier: f for f in scan.findings}
    report_hash = ""
    invalid = (OSError, ValueError, TypeError, KeyError, AttributeError, Problem, RecursionError)
    try:
        raw = read_local(directory, scan.report)
        report_hash = sha256(raw).hexdigest()
        report = decode(raw)
        if report["sha256"] != release.sha256:
            errors.append("scan for different candidate")
        rows = report["scans"]
        require(isinstance(rows, list))
        seen = Counter(row["runtime"] for row in rows)
        for runtime in sorted(runtimes - seen.keys()):
            errors.append(f"missing python{runtime} scan")
        for runtime, count in sorted(seen.items()):
            if runtime not in runtimes:
                errors.append(f"unexpected python{runtime} scan")
            if count > 1:
                errors.append(f"duplicate python{runtime} scan")
        for row in rows:
            runtime = row["runtime"]
            if runtime not in runtimes:
                continue
            try:
                require(row["tool"] and row["created"] and isinstance(row["findings"], list))
                for result in row["findings"]:
                    key = result["VulnerabilityID"]
                    require(isinstance(key, str) and key)
                    found.setdefault(key, Finding(key, "Review scanner finding", None))
                raw = read_local(directory, f"sbom-{runtime}.cdx.json")
                errors.extend(package_gaps(runtime, raw, row, release))
                # Check every installed runtime even when the scanner omits a known advisory.
                for component in decode(raw)["components"]:
                    if canonicalize_name(
                        component["name"]
                    ) == "pillow" and PILLOW_ADVISORY.specifier.contains(
                        component["version"], prereleases=True
                    ):
                        key = "CVE-2026-137940"
                        found.setdefault(key, Finding(key, "Update Pillow and rescan both runtimes", None))
            except invalid:
                errors.append(f"python{runtime}: missing or invalid SBOM or scanner data")
    except invalid:
        errors.append("missing or invalid scan report")
    return replace(
        scan,
        findings=tuple(found.values()),
        scan_complete=scan.scan_complete is True and not errors,
        coverage_errors=tuple(errors),
        report_sha256=report_hash,
    )


def verification_inputs(release, path):
    if path is None:
        return release, Scan(release.sha256, "", "", False, False, False, False), []
    data = decode(read_local(path.parent, path.name))
    require(data["sha256"] == release.sha256, "CANDIDATE_MISMATCH")
    hosts, previous = tuple(data["hosts"]), tuple(data["old_cases"])
    require(
        len(set(hosts)) == len(hosts)
        and len(set(previous)) == len(previous)
        and {h.partition("@")[0] for h in hosts} == {"claude", "codex"}
        and previous
        and all(
            re.fullmatch(r"(?:claude|codex)@[0-9][\w.-]*/[\w.-]+/python\d+\.\d+(?:\.\d+)?", h)
            for h in hosts
        )
        and all(re.fullmatch(r"[\w.-]+", version) for version in previous),
        "INVALID_MATRIX",
    )
    runs = [Run(**item) for item in data["runs"]]
    source = data["scan"]
    require(
        source["sha256"] == release.sha256 and all(row.sha256 == release.sha256 for row in runs),
        "CANDIDATE_MISMATCH",
    )
    findings = tuple(Finding(row["identifier"], row["remediation"], None) for row in source["findings"])
    scan = Scan(**dict(source, findings=findings))
    release = replace(release, hosts=hosts, old_cases=previous)
    return release, checked_scan(path.parent, release, scan), runs


def write(folder, release, bundle, manifest, day, results=None):
    release, scan, runs = verification_inputs(release, results)
    blockers = evidence(folder, release, bundle, scan, runs, day)
    for name, data in (("plugin.zip", bundle), ("inventory.json", manifest)):
        with (folder / name).open("xb") as stream:
            stream.write(data)
    return blockers


def _candidate_files(folder):
    """List the entire candidate, including hidden entries, without following links."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.scandir(fd) as entries:
            names = set()
            for entry in entries:
                require(entry.is_file(follow_symlinks=False), "CANDIDATE_MISMATCH")
                names.add(entry.name)
            return names
    finally:
        os.close(fd)


def candidate(args):
    from tempfile import TemporaryDirectory

    release, bundle, manifest = assemble(args.root)
    day = date.today().isoformat()
    if args.check:
        with TemporaryDirectory() as tmp:
            expected = Path(tmp) / "expected"
            with translate_failures("CANDIDATE_MISMATCH"):
                names = _candidate_files(args.check)
                day = decode(read_local(args.check, "verification.json"))["checked_at"]
                date.fromisoformat(day)
            blockers = write(expected, release, bundle, manifest, day, args.evidence)
            with translate_failures("CANDIDATE_MISMATCH"):
                files = list(expected.iterdir())
                require(names == {file.name for file in files}, "CANDIDATE_MISMATCH")
                for file in files:
                    require(
                        read_local(args.check, file.name) == file.read_bytes(), "CANDIDATE_MISMATCH", file.name
                    )
    else:
        require(not args.out.exists(), "DIRECTORY_NOT_EMPTY")
        blockers = write(args.out, release, bundle, manifest, day, args.evidence)
    return {
        "sha256": release.sha256,
        "components": len(release.components),
        "files": len(release.files),
        "checked": bool(args.check),
        "distribution": "held",
        "blockers": [*blockers, "third-party rights and name review pending"],
    }
