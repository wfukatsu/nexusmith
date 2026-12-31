"""Evaluate trusted release evidence offline. This module does not publish builds."""

import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
from io import BytesIO
from itertools import product
from zipfile import BadZipFile, ZipFile

from packaging.requirements import Requirement

# https://github.com/advisories/GHSA-rr9w-vmjp-9cg9
PILLOW_ADVISORY = Requirement("Pillow<=13.0.0")


@dataclass(frozen=True)
class Component:
    name: str
    version: str
    license: str


@dataclass(frozen=True)
class Release:
    version: str
    revision: str
    sha256: str
    files: tuple[str, ...]
    components: tuple[Component, ...]
    hosts: tuple[str, ...]
    old_cases: tuple[str, ...]


@dataclass(frozen=True)
class ExceptionReview:
    approver: str
    recheck: str
    reason: str


@dataclass(frozen=True)
class Finding:
    identifier: str
    remediation: str
    exception: ExceptionReview | None


@dataclass(frozen=True)
class Scan:
    sha256: str
    database_version: str
    report: str
    scan_complete: bool
    licenses_ok: bool
    origin_verified: bool
    content_clean: bool
    findings: tuple[Finding, ...] = ()
    coverage_errors: tuple[str, ...] = ()
    report_sha256: str = ""


@dataclass(frozen=True)
class Run:
    sha256: str
    host: str
    old_case: str
    action: str
    passed: bool
    proof: str


PLUGIN_FILES = frozenset(
    (
        "LICENSE",
        "pyproject.toml",
        "nexusmith/roles.json",
        "scripts/nexusmith",
        "skills/proposal/SKILL.md",
        "skills/learning-slides/SKILL.md",
        "skills/learning-slides/references/intake.md",
        "skills/learning-slides/references/workflow.md",
        "skills/learning-slides/references/review-checklist.md",
        "skills/learning-slides/assets/themes/ocean.json",
        "skills/learning-slides/assets/themes/plum.json",
        "skills/learning-slides/assets/illustrations/shipment.json",
        "skills/learning-slides/assets/illustrations/decision.json",
        "docs/learning-slides.md",
        "nexusmith/learning.schema.json",
        "docs/examples/learning-slides.ja.json",
        "docs/examples/learning-slides.en.json",
        "docs/guide.md",
        "docs/implementation.md",
        "docs/analysis-packs.md",
        "docs/assurance.md",
        "docs/data-ai.md",
        "docs/experience.md",
        "docs/infra-risk.md",
        "docs/media.md",
        "docs/quality.md",
        "docs/readiness.md",
        "docs/scene-media.md",
        "docs/strategy.md",
        "docs/visuals.md",
        "nexusmith/examples/dashboard-scenarios.json",
        "nexusmith/examples/decision-register.json",
        "nexusmith/examples/decision-answer.json",
        "nexusmith/examples/decision-transition-register.json",
        "nexusmith/examples/decision-transition-answer.json",
        "nexusmith/examples/decision-investment-register.json",
        "nexusmith/examples/decision-investment-answer.json",
        "nexusmith/examples/film-bay.json",
        "nexusmith/examples/model-scene-bay.json",
        "nexusmith/examples/ux-trial.json",
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".codex-plugin/plugin.json",
        ".agents/plugins/marketplace.json",
        "nexusmith/examples/bakery.json",
        "nexusmith/examples/maintenance.json",
        "nexusmith/examples/cash-flows.json",
        "nexusmith/examples/modernization.json",
        "schemas/exchange-1.0.schema.json",
    )
)


def _contents_match(bundle, files):
    # No extraction. Require both a separately approved inventory and a
    # narrow list of paths for the Python reference distribution.
    try:
        with ZipFile(BytesIO(bundle)) as archive:
            names = archive.namelist()
            return (
                bool(names)
                and len(names) == len(set(names))
                and sorted(names) == sorted(files)
                and all(
                    name in PLUGIN_FILES
                    or re.fullmatch(r"nexusmith/[a-z_]+\.py|schemas/[\w.-]+\.json", name)
                    for name in names
                )
                and not any(
                    (f.external_attr >> 16) & 0o170000 == 0o120000 or f.flag_bits & 1
                    for f in archive.infolist()
                )
            )
    except BadZipFile:
        return False


def assess(release, bundle, scan, runs, today):
    """Return every release blocker. Scanner and host results come from trusted jobs."""
    errors = []
    digest = sha256(bundle).hexdigest()
    if not release.version or not release.revision or release.sha256 != digest:
        errors.append("unverified build")
    if not _contents_match(bundle, release.files):
        errors.append("unexpected files")
    if not release.components or any(not all((c.name, c.version, c.license)) for c in release.components):
        errors.append("incomplete inventory")
    if not (scan.sha256 == digest and scan.report and scan.database_version and scan.scan_complete is True):
        errors.append("missing or unrelated scan")
    errors.extend(scan.coverage_errors)
    for check in ("licenses_ok", "origin_verified", "content_clean"):
        if getattr(scan, check) is not True:
            errors.append(check)
    for finding in scan.findings:
        exception = finding.exception
        if not (
            finding.identifier
            and finding.remediation
            and exception
            and exception.approver
            and exception.reason
            and date.fromisoformat(exception.recheck) > date.fromisoformat(today)
        ):
            errors.append(f"unresolved: {finding.identifier}")
    # The advisory has no approved exception. An incomplete scan must not hide it.
    blocker = "unresolved: CVE-2026-137940"
    if blocker not in errors and any(
        component.name.lower() == "pillow"
        and PILLOW_ADVISORY.specifier.contains(component.version, prereleases=True)
        for component in release.components
    ):
        errors.append(blocker)
    expected = set(product(release.hosts, release.old_cases, ("install", "upgrade", "recover", "rollback")))
    observed = {
        (r.host, r.old_case, r.action) for r in runs if r.sha256 == digest and r.passed is True and r.proof
    }
    if (
        not expected
        or observed != expected
        or len(runs) != len(expected)
        or any("@" not in host for host in release.hosts)
        or not all(release.old_cases)
    ):
        errors.append("incomplete compatibility matrix")
    return tuple(errors)


def evidence(folder, release, bundle, scan, runs, today):
    """Save both blocked and successful verification runs in fresh directories."""
    errors = assess(release, bundle, scan, runs, today)
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "name": "nexusmith",
                "version": release.version,
                "hashes": [{"alg": "SHA-256", "content": sha256(bundle).hexdigest()}],
            }
        },
        "components": [
            {
                "type": "library",
                "name": c.name,
                "version": c.version,
                "purl": f"pkg:pypi/{c.name}@{c.version}",
                "licenses": [{"license": {"name": c.license}}],
            }
            for c in release.components
        ],
    }
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = (json.dumps(bom, ensure_ascii=False, indent=2) + "\n").encode()
    with (folder / "sbom.cdx.json").open("xb") as stream:
        stream.write(data)
    record = {
        "release": asdict(release),
        "scan": asdict(scan),
        "runs": [asdict(r) for r in runs],
        "checked_at": today,
        "sbom_sha256": sha256(data).hexdigest(),
        "blockers": errors,
    }
    with (folder / "verification.json").open("x", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
    return errors
