"""Run a disconnected control rehearsal and retain only anonymous, fictional counts."""

import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet

from nexusmith.brief import ROOT, Problem, decode, digest, encoded, require
from nexusmith.changes import source_holds
from nexusmith.organization import access
from nexusmith.workspace import Workspace
from tests import test_rollout
from tests.test_operations import command

PROVIDERS = ("drive", "box", "github", "gitlab")


def denied(code, fn, *args):
    try:
        fn(*args)
    except Problem as error:
        require(error.code == code, "UNEXPECTED_CONTROL_FAILURE")
        return
    raise Problem("EXPECTED_DENIAL_MISSING")


def create(folder, customer, project, *flags):
    result = command(
        "run",
        ROOT / "examples/maintenance.json",
        "--customer",
        customer,
        "--project",
        project,
        "--mode",
        "Auto",
        "--out",
        folder,
        *flags,
    )
    require(result["status"] == "ok", "CONTROL_START_FAILED")
    return Workspace(folder)


def submit(workspace, receipt, *flags):
    (workspace.inbox / "receipt.json").write_bytes(encoded(receipt))
    return command("receive", workspace.root, "receipt.json", *flags)["result"]


def source_access(root):
    workspace = create(root / "sources", "fictional-one", "renewal")
    other = create(root / "other", "fictional-two", "renewal", "--defer-build")
    origin = workspace.read()["project_uid"]
    today = datetime.now(UTC)
    receipts = {}
    for provider in PROVIDERS:
        data = f"Synthetic maintenance evidence from {provider}".encode()
        receipt = {
            "project_uid": origin,
            "provider": provider,
            "account": "sandbox",
            "resource": "synthetic-reference",
            "file": f"{provider}.txt",
            "version": "1",
            "retrieved_at": (today - timedelta(days=2)).isoformat(),
            "valid_until": (today + timedelta(days=2)).isoformat(),
            "scope": "internal",
            "bindings": {"line-1": "F-012"},
            "digest": digest(data),
            "revoked": False,
        }
        (workspace.inbox / receipt["file"]).write_bytes(data)
        initial = submit(workspace, receipt)
        require(
            "proposal.pptx#REC-001" in initial["locations"]["REC-001"],
            "NO_SOURCE_LINEAGE",
        )
        denied("SCOPE_DENIED", submit, other, receipt)
        require(
            submit(workspace, receipt, "--interrupted")["held"],
            "FAILED_INTERRUPTION_HOLD",
        )
        denied("FRESH_RECEIPT_REQUIRED", submit, workspace, receipt)
        receipt["retrieved_at"] = (today - timedelta(days=1)).isoformat()
        require(submit(workspace, receipt)["ref"] == initial["ref"], "DUPLICATE_SOURCE")
        receipts[provider] = receipt

    def observe(status):
        plan = command("source-check", workspace.root, "--begin")["result"]
        rows = [
            dict(
                target,
                status=status,
                observed_at=datetime.now(UTC).isoformat(),
                **({"version": "1"} if status == 200 else {}),
            )
            for target in plan["targets"]
        ]
        batch = {"id": plan["id"], "observations": rows}
        (workspace.inbox / "metadata.json").write_bytes(encoded(batch))
        return command("source-check", workspace.root, "--finish", "metadata.json")[
            "result"
        ]

    revoked = observe(403)
    count = len(PROVIDERS)
    require(
        len(revoked["events"]) == count
        and len(revoked["held"]) == count
        and all(
            e["event"] == "revoked" and "REC-001" in e["affected"]
            for e in revoked["events"]
        ),
        "MISSING_REVOCATION",
    )
    require(
        command("build", workspace.root)["status"] == "needs_input", "BUILD_NOT_HELD"
    )
    require(observe(200)["held"] == revoked["held"], "POLL_GRANTED_ACCESS")
    for receipt in receipts.values():
        denied("SOURCE_UNVERIFIED", command, "extract", workspace.root, receipt["file"])
        denied("REAUTHORIZATION_REQUIRED", submit, workspace, receipt)
        receipt["retrieved_at"] = datetime.now(UTC).isoformat()
        require(
            submit(workspace, receipt, "--reauthorized")["reauthorized"],
            "REAUTHORIZATION_FAILED",
        )
        require(submit(workspace, receipt)["reused"], "DUPLICATE_SOURCE")
    state = workspace.read()
    require(
        len(state["imports"]) == count
        and not source_holds(workspace, state)
        and not other.read().get("imports"),
        "SCOPE_ISOLATION_FAILED",
    )
    require(command("build", workspace.root)["status"] == "ok", "RESTORED_BUILD_FAILED")
    return {
        "providers": list(PROVIDERS),
        "external_requests": 0,
        "interrupted_resumed": count,
        "cross_project_denied": count,
        "revoked": len(revoked["held"]),
        "explicitly_reauthorized": count,
        "duplicate_imports": len(state["imports"]) - count,
    }


def encrypted_backup(root):
    data = root / "retention"
    data.mkdir(mode=0o700)
    record = root / "baseline.json"
    marker = b"synthetic-private-annex-339"
    # A fresh in-memory test cipher never reaches the credential adapter.
    with (
        TemporaryDirectory(dir=data) as tmp,
        patch(
            "nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())
        ) as vault,
    ):
        scratch = Path(tmp)
        case = scratch / "original"
        backup = scratch / "backup"
        workspace = create(case, "fictional-three", "sealed", "--sealed")
        source = scratch / "annex.txt"
        source.write_bytes(marker)
        require(command("ingest", case, source)["protected"], "UNPROTECTED_INPUT")
        shutil.copytree(case, backup)
        record.write_bytes(
            encoded(
                command("retention-audit", data, "--deadline", "2000-01-01T00:00:00Z")
            )
        )
        copies = [
            f for location in (case, backup) for f in location.rglob("*") if f.is_file()
        ]
        require(
            copies and all(marker not in f.read_bytes() for f in copies),
            "PLAINTEXT_LEAK",
        )
        expected = workspace.files(workspace.read()["bundle"])
        vault.side_effect = Problem("VAULT_KEY_REQUIRED", status="denied")
        actions = ("history", "resume", "verify", "build", "package", "export")
        for location in (case, backup):
            for action in actions:
                flags = ("--out", scratch / "export") if action == "export" else ()
                denied("VAULT_KEY_REQUIRED", command, action, location, *flags)
        require(not (scratch / "export").exists(), "EXPORT_AFTER_REVOCATION")
        vault.side_effect = None
        restored = Workspace(backup)
        require(
            command("verify", backup)["status"] == "ok"
            and restored.files(restored.read()["bundle"]) == expected
            and restored.read_file(restored.inbox, source.name) == marker,
            "RESTORE_MISMATCH",
        )
    check = command("retention-audit", data, "--baseline", record)
    require(
        check["empty"] and not check["physical_erasure_verified"], "INCOMPLETE_CLEANUP"
    )
    return {
        "copies_checked": 2,
        "operations_denied": len(actions) * 2,
        "source_restored": True,
        "artifacts_restored": len(expected),
        "plaintext_marker_matches": 0,
        "remaining_entries": check["entries"],
        "physical_erasure_verified": False,
    }


def managed_access():
    # Reuse the isolated issuer and temporary grant paths from the signed-grant tests.
    issuer = test_rollout.Rollout()
    try:
        issuer.setUp()
        issuer.create("--knowledge", "guide@2")
        original = issuer.w.read()
        for permission in ("approve", "verify"):
            denied("SELF_REVIEW_DENIED", access, original, permission)
        issuer.issue(subject="reviewer", permissions=["read", "verify"])
        require(
            access(issuer.w.read(), "verify")["subject"] == "reviewer",
            "REASSIGNMENT_FAILED",
        )
        require(
            command("build", issuer.case)["status"] == "denied", "UNAUTHORIZED_BUILD"
        )
        for change in (
            {"revoked": True},
            {"customer_id": "foreign"},
            {"project_id": "foreign"},
            {"expires": issuer.now - 1},
        ):
            issuer.issue(**change)
            denied("GRANT_DENIED", issuer.w.read)
        issuer.issue()
        actor = {
            "self_review_denials": 2,
            "reassigned_verify": True,
            "unauthorized_build_denied": True,
            "invalid_grants_denied": 4,
            "live_identity": False,
        }

        # Same reviewed procedure, two independent projects and two issuer grant files.
        first = issuer.case
        issuer.grant = issuer.root / "second-grant.json"
        authority = decode(issuer.authority.read_bytes())
        issuer.authority.write_bytes(encoded(dict(authority, grant=str(issuer.grant))))
        scope = {"customer_id": "fictional-other", "project_id": "beta"}
        issuer.issue(**scope)
        second = create(
            issuer.root / "second",
            "fictional-other",
            "beta",
            "--authority",
            issuer.authority,
            "--knowledge",
            "guide@2",
        )
        ids = [original["project_uid"], second.read()["project_uid"]]
        registry = issuer.root / "inventory.json"
        registry.write_bytes(encoded({"ref": "guide@2", "projects": ids}))

        def audit(*locations):
            return command(
                "knowledge-impact", "guide@2", *locations, "--registry", registry
            )

        require(
            audit(first, second.root)["all_active_and_accounted_for"],
            "INVENTORY_MISMATCH",
        )
        require(
            audit(first)["inventory"]["unchecked"] == ids[1:], "MISSING_USE_UNDETECTED"
        )
        changes = (
            {"reviewer": "new-peer"},
            {"state": "retired"},
            {"expires": issuer.now - 1},
            {"ref": "guide@3"},
        )
        for change in changes:
            issuer.issue(**scope, knowledge=[dict(issuer.note, **change)])
            result = audit(first, second.root)
            require(
                result["reassess"] == ids[1:]
                and not result["all_active_and_accounted_for"]
                and result["inventory"]["matched"]
                and issuer.note["procedure"] not in str(result)
                and command("resume", second.root)["result"]["bundle"] is None,
                "INVALID_KNOWLEDGE_HOLD",
            )
        return actor, {
            "projects": len(ids),
            "incomplete_inventory_detected": True,
            "withdrawal_cases": len(changes),
            "unrelated_projects_held": 0,
            "official_approval": False,
        }
    finally:
        require(issuer.doCleanups(), "ISSUER_CLEANUP_FAILED")


def exercise(root: Path):
    """Run sequentially in a test process. Only the fictional aggregate persists."""
    root.mkdir(mode=0o700)
    with (
        TemporaryDirectory(dir=root) as temp,
        patch.dict(os.environ, NEXUSMITH_AUTHORITY="", NEXUSMITH_KEY_REF=""),
    ):
        scratch = Path(temp)
        sources = source_access(scratch)
        encrypted = encrypted_backup(scratch)
        actor, knowledge = managed_access()
    report = {
        "fictional": True,
        "scope": "isolated_local_simulation",
        "source_access": sources,
        "encrypted_backup": encrypted,
        "actor_access": actor,
        "knowledge": knowledge,
        "external_holds": [
            "provider_revocation",
            "organization_audit",
            "backup_disposal_evidence",
            "organization_identity",
            "knowledge_owner_approval",
            "authoritative_inventory",
        ],
    }
    with (root / "summary.json").open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(encoded(report))
    return report
