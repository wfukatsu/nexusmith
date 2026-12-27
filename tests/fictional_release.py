"""Run offline release-candidate and readiness exercises with synthetic controls only."""

import argparse
import json
import tomllib
from argparse import Namespace
from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from nexusmith import distribution, readiness, release
from nexusmith.brief import ROOT, Problem, decode, require

SOURCE = ROOT.parent
CURRENT_ADVISORY = "unresolved: CVE-2026-137940"
SIMULATED_ADVISORY = "CVE-2099-00001"
RIGHTS_HOLD = "third-party rights and name review pending"
MIT_REQUIRED_SNIPPETS = (
    b"MIT License\n\nCopyright (c) ",
    b"Permission is hereby granted",
    b"permission notice shall be included",
    b'THE SOFTWARE IS PROVIDED "AS IS"',
)


def _reasons(tier: dict, area: str | None = None) -> list[str]:
    return [hold["reason"] for hold in tier["holds"] if area in (None, hold["area"])]


def _capture_problem(fn) -> str:
    try:
        fn()
    except Problem as exc:
        return exc.code
    raise AssertionError("Expected Problem to be raised")


def _build_synthetic_archive(name: str = "nexusmith/example.py", data: bytes = b"synthetic") -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(name, data)
    return stream.getvalue()


def _write_synthetic_evidence(
    folder: Path,
    candidate_release: release.Release,
    today_iso: str,
    future_iso: str,
    extra_findings: list[dict] | None = None,
) -> tuple[Path, dict]:
    """Create ephemeral synthetic evidence for the current candidate without patched fakes."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    digest = candidate_release.sha256
    packages = [f"pkg:pypi/{c.name}@{c.version}" for c in candidate_release.components]
    bom = {
        "bomFormat": "CycloneDX",
        "metadata": {
            "component": {
                "name": "nexusmith",
                "hashes": [{"alg": "SHA-256", "content": digest}],
            }
        },
        "components": [
            {"name": c.name, "version": c.version, "purl": purl}
            for c, purl in zip(candidate_release.components, packages, strict=True)
        ],
    }
    bom_bytes = json.dumps(bom).encode("utf-8")
    bom_hash = sha256(bom_bytes).hexdigest()
    scan_rows = []
    for runtime in ("3.11", "3.14"):
        (folder / f"sbom-{runtime}.cdx.json").write_bytes(bom_bytes)
        scan_rows.append(
            {
                "runtime": runtime,
                "tool": "synthetic-exercise",
                "created": today_iso,
                "findings": list(extra_findings or []),
                "packages": packages,
                "sbom_sha256": bom_hash,
            }
        )
    (folder / "scan.json").write_text(
        json.dumps({"sha256": digest, "scans": scan_rows}),
        encoding="utf-8",
    )
    hosts = [
        f"{host}@0.0.0/synthetic/python{runtime}"
        for host in ("codex", "claude")
        for runtime in ("3.11", "3.14")
    ]
    records = []
    for area in readiness.RECORDS:
        proof = json.dumps({"fictional": True, "area": area}).encode("utf-8")
        (folder / f"{area}.json").write_bytes(proof)
        records.append(
            {
                "area": area,
                "candidate": digest,
                "passed": True,
                "file": f"{area}.json",
                "file_sha256": sha256(proof).hexdigest(),
            }
        )
    payload = {
        "sha256": digest,
        "hosts": hosts,
        "old_cases": ["synthetic-case-v1"],
        "runs": [
            {
                "sha256": digest,
                "host": host,
                "old_case": "synthetic-case-v1",
                "action": action,
                "passed": True,
                "proof": f"synthetic-{action}",
            }
            for host in hosts
            for action in ("install", "upgrade", "recover", "rollback")
        ],
        "scan": {
            "sha256": digest,
            "database_version": "synthetic-db",
            "report": "scan.json",
            "scan_complete": True,
            "licenses_ok": True,
            "origin_verified": True,
            "content_clean": True,
            "findings": [],
        },
        "rollout": {
            "synthetic": True,
            "records": records,
            "decisions": [
                {
                    "tier": tier,
                    "topic": topic,
                    "state": "approved",
                    "approver": "Synthetic reviewer",
                    "reference": "synthetic-exercise-record",
                    "recheck": future_iso,
                    "candidate": digest,
                }
                for tier in ("internal", "customer_trial")
                for topic in readiness.TIERS[tier]["approvals"]
            ],
            "uses": [],
        },
    }
    evidence_path = folder / "evidence.json"
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")
    return evidence_path, payload


def _read_local_packaging(source: Path) -> dict:
    pyproject_raw = (source / "pyproject.toml").read_bytes()
    license_raw = (source / "LICENSE").read_bytes()
    project = tomllib.loads(pyproject_raw.decode("utf-8"))["project"]
    claude_plugin = decode((source / ".claude-plugin/plugin.json").read_bytes())
    codex_plugin = decode((source / ".codex-plugin/plugin.json").read_bytes())
    claude_market = decode((source / ".claude-plugin/marketplace.json").read_bytes())
    codex_market = decode((source / ".agents/plugins/marketplace.json").read_bytes())
    return {
        "pyproject_raw": pyproject_raw,
        "license_raw": license_raw,
        "project": project,
        "claude_plugin": claude_plugin,
        "codex_plugin": codex_plugin,
        "claude_market": claude_market,
        "codex_market": codex_market,
    }


def exercise(root: Path) -> dict:
    """Validate the current candidate and synthetic release controls offline.

    Expects `root` to be a new absent directory, creates it with mode 0700,
    uses temporary directories for candidate archives and proof fixtures, and
    writes only `summary.json` into `root`.
    """
    target = Path(root)
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    target.chmod(0o700)

    today = date.today()
    today_iso = today.isoformat()
    future_iso = (today + timedelta(days=90)).isoformat()

    meta = _read_local_packaging(SOURCE)
    project = meta["project"]
    license_raw = meta["license_raw"]
    pyproject_raw = meta["pyproject_raw"]

    current_release, bundle_bytes, inventory_bytes = distribution.assemble(SOURCE)
    inventory_data = decode(inventory_bytes)
    pillow_component = next((c for c in current_release.components if c.name == "pillow"), None)
    pillow_vulnerable = bool(
        pillow_component
        and release.PILLOW_ADVISORY.specifier.contains(pillow_component.version, prereleases=True)
    )

    with ZipFile(BytesIO(bundle_bytes)) as archive:
        archive_license = archive.read("LICENSE")
        archive_pyproject = archive.read("pyproject.toml")
        archive_hosts = {
            host: decode(archive.read(f".{host}-plugin/plugin.json")) for host in ("claude", "codex")
        }

    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()

        # 1. Real current candidate without external evidence.
        real_bundle = work / "real-candidate"
        built = distribution.candidate(
            Namespace(root=SOURCE, out=real_bundle, check=None, evidence=None)
        )
        verified = distribution.candidate(
            Namespace(root=SOURCE, out=None, check=real_bundle, evidence=None)
        )
        baseline = readiness.readiness(
            Namespace(root=SOURCE, candidate=real_bundle, evidence=None),
            today=today_iso,
        )

        # 2. Control: changed candidate (tampered candidate directory + release.assess tamper checks).
        tampered_inventory = real_bundle / "inventory.json"
        original_inventory = tampered_inventory.read_bytes()
        tampered_inventory.write_bytes(original_inventory + b" ")
        changed_candidate_error = _capture_problem(
            lambda: distribution.candidate(
                Namespace(root=SOURCE, out=None, check=real_bundle, evidence=None)
            )
        )
        changed_readiness_error = _capture_problem(
            lambda: readiness.readiness(
                Namespace(root=SOURCE, candidate=real_bundle, evidence=None),
                today=today_iso,
            )
        )
        tampered_inventory.write_bytes(original_inventory)

        mini_bundle = _build_synthetic_archive()
        mini_digest = sha256(mini_bundle).hexdigest()
        mini_hosts = ("claude@0.0.0/synthetic/python3.11", "codex@0.0.0/synthetic/python3.11")
        mini_release = release.Release(
            version="0.0.0-synthetic",
            revision="synthetic-rev",
            sha256=mini_digest,
            files=("nexusmith/example.py",),
            components=(release.Component("synthetic-lib", "1.0.0", "MIT"),),
            hosts=mini_hosts,
            old_cases=("synthetic-case",),
        )
        mini_scan = release.Scan(mini_digest, "synthetic-db", "scan.json", True, True, True, True)
        mini_runs = tuple(
            release.Run(mini_digest, host, "synthetic-case", action, True, f"synthetic-{action}")
            for host in mini_hosts
            for action in ("install", "upgrade", "recover", "rollback")
        )
        assess_tampered = list(
            release.assess(
                mini_release,
                _build_synthetic_archive(data=b"tampered"),
                mini_scan,
                mini_runs,
                today_iso,
            )
        )
        unsafe_bundle = _build_synthetic_archive(name=".env", data=b"SECRET=1")
        unsafe_digest = sha256(unsafe_bundle).hexdigest()
        assess_unapproved_path = list(
            release.assess(
                replace(mini_release, sha256=unsafe_digest, files=(".env",)),
                unsafe_bundle,
                replace(mini_scan, sha256=unsafe_digest),
                tuple(replace(r, sha256=unsafe_digest) for r in mini_runs),
                today_iso,
            )
        )

        # 3. Control: synthetic-only evidence and synthetic approvals never clear real tiers.
        syn_evidence, syn_payload = _write_synthetic_evidence(
            work / "synthetic-evidence", current_release, today_iso, future_iso
        )
        syn_bundle = work / "synthetic-candidate"
        distribution.candidate(
            Namespace(root=SOURCE, out=syn_bundle, check=None, evidence=syn_evidence)
        )
        syn_readiness = readiness.readiness(
            Namespace(root=SOURCE, candidate=syn_bundle, evidence=syn_evidence),
            today=today_iso,
        )

        # 4. Control: simulated known vulnerability via readiness and release.assess.
        vuln_evidence, _ = _write_synthetic_evidence(
            work / "vuln-evidence",
            current_release,
            today_iso,
            future_iso,
            extra_findings=[{"VulnerabilityID": SIMULATED_ADVISORY}],
        )
        vuln_bundle = work / "vuln-candidate"
        distribution.candidate(
            Namespace(root=SOURCE, out=vuln_bundle, check=None, evidence=vuln_evidence)
        )
        vuln_readiness = readiness.readiness(
            Namespace(root=SOURCE, candidate=vuln_bundle, evidence=vuln_evidence),
            today=today_iso,
        )
        assess_pillow_hold = list(
            release.assess(
                replace(
                    mini_release,
                    components=(release.Component("Pillow", "13.0.0", "MIT-CMU"),),
                ),
                mini_bundle,
                mini_scan,
                mini_runs,
                today_iso,
            )
        )
        expired_finding = release.Finding(
            SIMULATED_ADVISORY,
            "Simulated remediation pending",
            release.ExceptionReview("Synthetic reviewer", today_iso, "Expired synthetic waiver"),
        )
        assess_expired_exception = list(
            release.assess(
                mini_release,
                mini_bundle,
                replace(mini_scan, findings=(expired_finding,)),
                mini_runs,
                today_iso,
            )
        )

        # 5. Controls on rollout records and decisions (missing/failed audit, expired/mismatched approval).
        def reassess_rollout(**overrides) -> dict:
            mutated = deepcopy(syn_payload)
            mutated["rollout"].update(overrides)
            syn_evidence.write_text(json.dumps(mutated), encoding="utf-8")
            return readiness.readiness(
                Namespace(root=SOURCE, candidate=syn_bundle, evidence=syn_evidence),
                today=today_iso,
            )

        access_rec, recovery_rec = syn_payload["rollout"]["records"]
        missing_audit = reassess_rollout(records=[recovery_rec])
        failed_audit = reassess_rollout(
            records=[access_rec, {**access_rec, "passed": False}, recovery_rec]
        )
        changed_audit_file = reassess_rollout(
            records=[access_rec, {**access_rec, "file_sha256": "0" * 64}, recovery_rec]
        )

        base_decisions = syn_payload["rollout"]["decisions"]
        expired_approval = reassess_rollout(
            decisions=[{**base_decisions[0], "recheck": today_iso}, *base_decisions[1:]]
        )
        wrong_candidate_approval = reassess_rollout(
            decisions=[{**base_decisions[0], "candidate": "0" * 64}, *base_decisions[1:]]
        )
        conflicting_approval = reassess_rollout(decisions=[base_decisions[0], *base_decisions])
        unapproved_fictional_use = reassess_rollout(
            uses=[{"tier": "fictional", "information": ["fictional", "internal"]}]
        )

    baseline_evidence = baseline["evidence"]
    baseline_tiers = baseline["tiers"]
    syn_tiers = syn_readiness["tiers"]
    vuln_tiers = vuln_readiness["tiers"]
    expected_vuln_hold = f"unresolved: {SIMULATED_ADVISORY}"
    known_holds = {CURRENT_ADVISORY} if pillow_vulnerable else set()
    synthetic_only = ["no organization evidence, or synthetic evidence only"]

    def consistent_evidence(report, expected_vulnerabilities):
        # A malformed scan, missing audit or failed host run would also hold distribution.
        # Rule those out before attributing a hold to an advisory or synthetic approval.
        expected = {
            "vulnerabilities": expected_vulnerabilities,
            "dependencies_rights": {RIGHTS_HOLD},
        }
        for area in readiness.AREAS:
            item = report["evidence"][area]
            holds = expected.get(area, set())
            if set(item["holds"]) != holds or item["status"] != ("held" if holds else "shown"):
                return False
        return True

    mit_notice_ok = (
        project.get("license") == "MIT"
        and project.get("license-files") == ["LICENSE"]
        and all(snippet in license_raw for snippet in MIT_REQUIRED_SNIPPETS)
        and archive_license == license_raw
        and archive_pyproject == pyproject_raw
        and inventory_data["files"].get("LICENSE") == sha256(license_raw).hexdigest()
    )
    packaging_manifests_ok = (
        project.get("name") == "nexusmith"
        and bool(project.get("version"))
        and project.get("scripts", {}).get("nexusmith") == "nexusmith.cli:main"
        and meta["claude_plugin"]["version"] == project["version"]
        and meta["codex_plugin"]["version"] == project["version"]
        and archive_hosts["claude"]["version"] == project["version"]
        and archive_hosts["codex"]["version"] == project["version"]
        and meta["claude_market"]["name"] == "nexusmith"
        and meta["codex_market"]["name"] == "nexusmith"
    )
    inventory_ok = (
        bool(current_release.components)
        and all(all((c.name, c.version, c.license)) for c in current_release.components)
        and inventory_data["sha256"] == current_release.sha256
        and bool(inventory_data["dependencies"])
        and built["sha256"] == verified["sha256"] == current_release.sha256
        and built["checked"] is False
        and verified["checked"] is True
    )
    missing_evidence_holds_ok = (
        built["distribution"] == "held"
        and baseline["distribution"] == "held"
        and baseline["synthetic"] is None
        and baseline["authorization"].startswith("none")
        and baseline_evidence["candidate"]["status"] == "shown"
        and all(
            baseline_evidence[area]["status"] == "held"
            for area in readiness.AREAS
            if area != "candidate"
        )
        and RIGHTS_HOLD in built["blockers"]
        and "missing or unrelated scan" in built["blockers"]
        and "incomplete compatibility matrix" in built["blockers"]
        and baseline_tiers["fictional"]["use"] == "allowed"
        and RIGHTS_HOLD in [item["reason"] for item in baseline_tiers["fictional"]["carried"]]
        and baseline_tiers["internal"]["use"] == "held"
        and baseline_tiers["customer_trial"]["use"] == "held"
        and "distribution held" in _reasons(baseline_tiers["customer_trial"])
    )
    current_advisory_held_ok = (
        (CURRENT_ADVISORY in built["blockers"]) == pillow_vulnerable
        and (CURRENT_ADVISORY in baseline_evidence["vulnerabilities"]["holds"]) == pillow_vulnerable
        and consistent_evidence(syn_readiness, known_holds)
    )
    synthetic_approval_held_ok = (
        syn_readiness["synthetic"] is True
        and syn_readiness["distribution"] == "held"
        and syn_tiers["fictional"]["use"] == "allowed"
        and syn_tiers["internal"]["use"] == "held"
        and syn_tiers["customer_trial"]["use"] == "held"
        and _reasons(syn_tiers["internal"], "approvals") == synthetic_only
        and _reasons(syn_tiers["customer_trial"], "approvals") == synthetic_only
        and RIGHTS_HOLD in _reasons(syn_tiers["internal"])
        and "distribution held" in _reasons(syn_tiers["customer_trial"])
    )
    simulated_vuln_held_ok = (
        consistent_evidence(vuln_readiness, known_holds | {expected_vuln_hold})
        and expected_vuln_hold in _reasons(vuln_tiers["internal"], "vulnerabilities")
        and expected_vuln_hold in _reasons(vuln_tiers["customer_trial"], "vulnerabilities")
        and vuln_tiers["internal"]["use"] == "held"
        and vuln_tiers["customer_trial"]["use"] == "held"
        and CURRENT_ADVISORY in assess_pillow_hold
        and expected_vuln_hold in assess_expired_exception
    )
    changed_candidate_rejected_ok = (
        changed_candidate_error == "CANDIDATE_MISMATCH"
        and changed_readiness_error == "CANDIDATE_MISMATCH"
        and "unverified build" in assess_tampered
        and "unexpected files" in assess_unapproved_path
    )
    audit_controls_ok = (
        missing_audit["evidence"]["access_audit"]["status"] == "held"
        and "no record for this candidate" in missing_audit["evidence"]["access_audit"]["holds"]
        and missing_audit["tiers"]["internal"]["use"] == "held"
        and "recorded check did not pass" in failed_audit["evidence"]["access_audit"]["holds"]
        and "record file missing or changed"
        in changed_audit_file["evidence"]["access_audit"]["holds"]
    )
    approval_controls_ok = (
        expired_approval["tiers"]["internal"]["decisions"]["owner"]
        == "approval past its recheck date"
        and wrong_candidate_approval["tiers"]["internal"]["decisions"]["owner"]
        == "approval for a different candidate"
        and conflicting_approval["tiers"]["internal"]["decisions"]["owner"]
        == "conflicting decisions"
        and unapproved_fictional_use["tiers"]["fictional"]["use"] == "held"
        and "unapproved use of internal information"
        in _reasons(unapproved_fictional_use["tiers"]["fictional"], "information")
    )

    checks = {
        "mit_notice_and_archive_match": mit_notice_ok,
        "local_packaging_manifests_consistent": packaging_manifests_ok,
        "candidate_inventory_and_recheck_verified": inventory_ok,
        "missing_evidence_holds_real_tiers": missing_evidence_holds_ok,
        "current_advisory_status_enforced": current_advisory_held_ok,
        "synthetic_approval_never_clears_real_tiers": synthetic_approval_held_ok,
        "simulated_known_vulnerability_held": simulated_vuln_held_ok,
        "changed_candidate_rejected": changed_candidate_rejected_ok,
        "missing_and_invalid_audit_held": audit_controls_ok,
        "expired_mismatched_and_scope_violation_held": approval_controls_ok,
    }
    failed = [name for name, passed in checks.items() if passed is not True]
    require(not failed, "FICTIONAL_RELEASE_CHECK_FAILED", ", ".join(failed))

    summary = {
        "fictional": True,
        "issues": [46, 50, 83],
        "distribution": baseline["distribution"],
        "actual_approvals": 0,
        "authorization": baseline["authorization"],
        "assessed_at": today_iso,
        "packaging": {
            "name": project["name"],
            "version": project["version"],
            "license": project["license"],
            "license_files": list(project["license-files"]),
            "hosts": ["claude", "codex"],
            "candidate_sha256": current_release.sha256,
            "files": len(current_release.files),
            "components": len(current_release.components),
            "dependency_edges": len(inventory_data["dependencies"]),
            "unasserted_licenses": list(baseline["unasserted_licenses"]),
            "pillow_version": pillow_component.version if pillow_component else None,
            "pillow_advisory_active": pillow_vulnerable,
        },
        "real_candidate": {
            "sha256": baseline["sha256"],
            "distribution": baseline["distribution"],
            "synthetic": baseline["synthetic"],
            "blockers": list(built["blockers"]),
            "evidence_status": {
                area: info["status"] for area, info in baseline_evidence.items()
            },
            "tier_use": {tier: info["use"] for tier, info in baseline_tiers.items()},
            "held_conditions": {
                "unresolved_names_and_rights": RIGHTS_HOLD
                in baseline_evidence["dependencies_rights"]["holds"],
                "org_access": baseline_evidence["access_audit"]["status"] == "held",
                "real_approval": all(
                    baseline_tiers[tier]["use"] == "held"
                    for tier in ("internal", "customer_trial")
                ),
                "current_advisory": CURRENT_ADVISORY
                in baseline_evidence["vulnerabilities"]["holds"],
            },
        },
        "controls": {
            "synthetic_approval": {
                "synthetic": syn_readiness["synthetic"],
                "distribution": syn_readiness["distribution"],
                "tier_use": {tier: info["use"] for tier, info in syn_tiers.items()},
                "internal_approval_holds": _reasons(syn_tiers["internal"], "approvals"),
                "advisory_held_despite_clean_scan": CURRENT_ADVISORY
                in syn_readiness["evidence"]["vulnerabilities"]["holds"],
            },
            "simulated_vulnerability": {
                "synthetic_id": SIMULATED_ADVISORY,
                "vulnerability_holds": list(vuln_readiness["evidence"]["vulnerabilities"]["holds"]),
                "tier_use": {tier: info["use"] for tier, info in vuln_tiers.items()},
                "assess_pillow_blockers": assess_pillow_hold,
                "assess_expired_exception_blockers": assess_expired_exception,
            },
            "changed_candidate": {
                "candidate_check_error": changed_candidate_error,
                "readiness_error": changed_readiness_error,
                "assess_tampered_blockers": assess_tampered,
                "assess_unapproved_path_blockers": assess_unapproved_path,
            },
            "missing_and_invalid_audit": {
                "missing_holds": list(missing_audit["evidence"]["access_audit"]["holds"]),
                "failed_holds": list(failed_audit["evidence"]["access_audit"]["holds"]),
                "changed_file_holds": list(changed_audit_file["evidence"]["access_audit"]["holds"]),
                "tier_use_when_missing": {
                    tier: info["use"] for tier, info in missing_audit["tiers"].items()
                },
            },
            "expired_and_mismatched_approval": {
                "expired_owner_decision": expired_approval["tiers"]["internal"]["decisions"][
                    "owner"
                ],
                "wrong_candidate_owner_decision": wrong_candidate_approval["tiers"]["internal"][
                    "decisions"
                ]["owner"],
                "conflicting_owner_decision": conflicting_approval["tiers"]["internal"][
                    "decisions"
                ]["owner"],
                "fictional_unapproved_info_use": unapproved_fictional_use["tiers"]["fictional"][
                    "use"
                ],
                "fictional_unapproved_info_holds": _reasons(
                    unapproved_fictional_use["tiers"]["fictional"], "information"
                ),
            },
        },
        "checks": checks,
    }

    summary_path = target / "summary.json"
    with summary_path.open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    summary_path.chmod(0o600)
    return summary


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="New private exercise directory")
    print(json.dumps(exercise(cli.parse_args().out), indent=2))


if __name__ == "__main__":
    main()
