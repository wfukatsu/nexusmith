"""Exercise GitHub and Box access changes offline at the host receipt boundary."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import digest, encoded, require
from nexusmith.changes import source_holds
from nexusmith.service import Service, request
from tests.fictional_controls import create, denied, submit
from tests.test_operations import command

# These are scenarios, not guarantees about live provider error codes.
DENIALS = {"github": 404, "box": 403}
OWNER = "fixture-owner"
READER = "fixture-reader"


class MockShare:
    """A private file. Only the owner can change its contents or reader membership."""

    def __init__(self, provider, project):
        self.target = {
            "provider": provider,
            "project_uid": project,
            "account": READER,
            "resource": "private-quote",
        }
        self.shared = None  # Access has never been granted.
        self.online = True
        self.revision = 0
        self.publish(OWNER, 120_000_000)

    def set_reader(self, actor, allowed):
        require(actor == OWNER, "OWNER_REQUIRED")
        require(
            type(allowed) is bool and (allowed or self.shared is True), "INVALID_GRANT"
        )
        self.shared = allowed

    def publish(self, actor, amount):
        require(actor == OWNER, "OWNER_REQUIRED")
        self.revision += 1
        self.data = f"Annual maintenance quote: {amount} JPY".encode()
        self.version = (
            "blob-" + digest(self.data)[-16:]
            if self.target["provider"] == "github"
            else str(self.revision)
        )

    def status(self, actor):
        if not self.online:
            return 0
        if actor == OWNER or (actor == READER and self.shared):
            return 200
        return DENIALS[self.target["provider"]]

    def observe(self, target):
        require(target == self.target, "SCOPE_DENIED")
        status = self.status(target["account"])
        row = dict(target, observed_at=datetime.now(UTC).isoformat(), status=status)
        if status == 200:
            row["version"] = self.version
        return row

    def confirm_revocation(self, actor):
        # File absence or a network interruption alone cannot establish revocation.
        require(
            actor == OWNER and self.online and self.shared is False, "NOT_CONFIRMED"
        )
        return dict(
            self.target, event="revoked", observed_at=datetime.now(UTC).isoformat()
        )

    def fetch(self, workspace):
        require(
            workspace.read()["project_uid"] == self.target["project_uid"],
            "SCOPE_DENIED",
        )
        require(self.status(READER) == 200, "FETCH_DENIED")
        now = datetime.now(UTC)
        file = f"quote-{self.revision}.txt"
        (workspace.inbox / file).write_bytes(self.data)
        return dict(
            self.target,
            file=file,
            version=self.version,
            retrieved_at=now.isoformat(),
            valid_until=(now + timedelta(days=1)).isoformat(),
            digest=digest(self.data),
            scope="internal",
            bindings={"line-1": "F-012"},
            revoked=False,
        )


def poll(workspace, share):
    plan = command("source-check", workspace.root, "--begin")["result"]
    require(
        plan["targets"] == [share.target] and not plan["manual_targets"], "WRONG_TARGET"
    )
    observation = share.observe(plan["targets"][0])
    batch = {"id": plan["id"], "observations": [observation]}
    (workspace.inbox / "check.json").write_bytes(encoded(batch))
    return command("source-check", workspace.root, "--finish", "check.json")["result"]


def check_hold(workspace, receipt, ref):
    state = command("resume", workspace.root)["result"]
    require(
        state["held_sources"] == [ref]
        and state["bundle"] is None
        and state["verdict"] == "unknown",
        "RESUME_NOT_HELD",
    )
    denied("SOURCE_UNVERIFIED", command, "extract", workspace.root, receipt["file"])
    require(
        command("build", workspace.root)["status"] == "needs_input", "BUILD_NOT_HELD"
    )
    out = workspace.root.parent / "blocked-export"
    denied("RECHECK_REQUIRED", command, "export", workspace.root, "--out", out)
    require(not out.exists(), "UNEXPECTED_EXPORT")


def build_verified(workspace):
    require(command("build", workspace.root)["status"] == "ok", "BUILD_FAILED")
    require(command("verify", workspace.root)["status"] == "ok", "VERIFICATION_FAILED")


def check_export(workspace, share, ref, changed):
    destination = (
        workspace.root.parent / f"export-{share.target['provider']}-{share.revision}"
    )
    files = command("export", workspace.root, "--out", destination)["files"]
    ledger = json.loads((destination / "ledger.json").read_bytes())
    amount = "121000000" if changed else "120000000"
    require(
        ledger["entries"]["F-012"]["value"] == amount and len(ledger["citations"]) == 1,
        "WRONG_EXPORTED_QUOTE",
    )
    citation = ledger["citations"][0]
    require(
        citation["ref"] == ref
        and citation["provider"] == share.target["provider"]
        and citation["resource"] == share.target["resource"]
        and citation["version"] == share.version
        and citation["bindings"] == {"line-1": "F-012"}
        and citation["excerpts"]["line-1"] == share.data.decode(),
        "WRONG_EXPORTED_CITATION",
    )
    return len(files)


def review_correction(workspace, receipt, ref):
    """Simulate a review only inside this temporary fictional project."""
    preview = command(
        "preview",
        workspace.root,
        "F-012",
        "121000000",
        "--reason",
        "Fictional correction",
    )["result"]
    require(
        preview["source_reviews"]
        == [{"ref": ref, "version": receipt["version"], "targets": ["F-012"]}],
        "WRONG_REVIEW_SCOPE",
    )
    change = preview["change_id"]
    approval = Service(workspace, confirm=lambda *_: True).invoke(
        request(
            workspace.read(), "approval.record", challenge_id=change, response="approve"
        )
    )
    require(approval["status"] == "ok", "MOCK_REVIEW_FAILED")
    require(
        command("apply", workspace.root, change)["status"] == "ok", "CORRECTION_FAILED"
    )
    require(
        workspace.read()["brief"]["nodes"]["F-012"]["value"] == "121000000",
        "WRONG_AMOUNT",
    )


def rehearse(root, provider):
    workspace = create(root / provider, "fictional-one", "renewal", "--defer-build")
    other = create(
        root / (provider + "-other"), "fictional-two", "renewal", "--defer-build"
    )
    share = MockShare(provider, workspace.read()["project_uid"])
    denied("FETCH_DENIED", share.fetch, workspace)
    share.set_reader(OWNER, True)
    receipt = share.fetch(workspace)
    initial = submit(workspace, receipt)
    ref = initial["ref"]
    require("proposal.pptx#REC-001" in initial["locations"]["REC-001"], "NO_LINEAGE")
    denied("SCOPE_DENIED", submit, other, receipt)
    build_verified(workspace)

    share.online = False
    interrupted = poll(workspace, share)
    require(interrupted["events"][0]["event"] == "unavailable", "WRONG_OUTAGE_EVENT")
    require(interrupted["held"] == [ref], "OUTAGE_NOT_HELD")
    denied("NOT_CONFIRMED", share.confirm_revocation, OWNER)
    share.online = True
    require(poll(workspace, share)["held"] == [ref], "POLL_RESUMED_SOURCE")
    denied("FRESH_RECEIPT_REQUIRED", submit, workspace, receipt)
    receipt = share.fetch(workspace)
    require(submit(workspace, receipt)["resumed"], "INTERRUPTION_NOT_CLEARED")
    build_verified(workspace)

    cycles = []
    for changed in (False, True):
        share.set_reader(OWNER, False)
        denied("FETCH_DENIED", share.fetch, workspace)
        require(share.status(OWNER) == 200, "OWNER_LOST_ACCESS")
        event = poll(workspace, share)["events"][0]
        expected = "unavailable" if DENIALS[provider] == 404 else "revoked"
        require(
            event["event"] == expected and "REC-001" in event["affected"],
            "WRONG_ACCESS_EVENT",
        )
        before_notice = next(iter(workspace.read()["imports"].values()))
        require(
            before_notice["revoked"] == (expected == "revoked"),
            "WRONG_REVOCATION_STATE",
        )
        check_hold(workspace, receipt, ref)
        notice = share.confirm_revocation(OWNER)
        require(submit(workspace, notice, "--notice")["held"], "NOTICE_NOT_HELD")
        require(submit(workspace, notice, "--notice")["reused"], "DUPLICATE_NOTICE")
        denied("SCOPE_DENIED", submit, other, notice, "--notice")
        if changed:
            share.publish(OWNER, 121_000_000)
        share.set_reader(OWNER, True)
        restored = poll(workspace, share)
        require(restored["held"] == [ref], "POLL_REAUTHORIZED_SOURCE")
        require(
            [row["event"] for row in restored["events"]]
            == (["changed"] if changed else []),
            "WRONG_CHANGE_EVENT",
        )
        check_hold(workspace, receipt, ref)
        denied("FRESH_RECEIPT_REQUIRED", submit, workspace, receipt, "--reauthorized")
        fresh = share.fetch(workspace)
        denied("REAUTHORIZATION_REQUIRED", submit, workspace, fresh)
        accepted = submit(workspace, fresh, "--reauthorized")
        if changed:
            require(
                accepted["previous"] == ref
                and accepted["ref"] != ref
                and accepted["held"]
                and accepted["pending_targets"] == ["F-012"],
                "CORRECTION_NOT_HELD",
            )
            require(
                command("build", workspace.root)["status"] == "needs_input",
                "BUILD_NOT_HELD",
            )
            review_correction(workspace, fresh, accepted["ref"])
            denied(
                "SUPERSEDED_SOURCE", command, "extract", workspace.root, receipt["file"]
            )
        else:
            require(
                accepted["ref"] == ref
                and accepted["reauthorized"]
                and not accepted["held"],
                "REAUTHORIZATION_FAILED",
            )
        receipt, ref = fresh, accepted["ref"]
        require(submit(workspace, receipt)["reused"], "DUPLICATE_RECEIPT")
        state = workspace.read()
        require(
            len(state["imports"]) == 1 and not source_holds(workspace, state),
            "RESTORE_FAILED",
        )
        build_verified(workspace)
        exported = check_export(workspace, share, ref, changed)
        cycles.append(
            {
                "changed_while_revoked": changed,
                "lookup_event": event["event"],
                "source_count_after_retry": len(state["imports"]),
                "correction_reviewed": bool(accepted.get("pending_targets")),
                "exported_files": exported,
            }
        )
    require(not other.read().get("imports"), "CROSS_PROJECT_IMPORT")
    return {"interruption_resumed": True, "cycles": cycles}


def exercise():
    """Use no live identities. Remove all workspace contents even if a check fails."""
    blocked = AssertionError("Offline rehearsal only")
    with (
        TemporaryDirectory() as temp,
        patch.dict(os.environ, NEXUSMITH_AUTHORITY="", NEXUSMITH_KEY_REF=""),
        patch("socket.socket.connect", side_effect=blocked),
        patch("socket.getaddrinfo", side_effect=blocked),
        patch("nexusmith.specialists.Host.structured", side_effect=blocked),
        patch("nexusmith.protection.keyring", side_effect=blocked),
    ):
        results = {name: rehearse(Path(temp), name) for name in DENIALS}
    return {
        "fictional": True,
        "scope": "offline_mock",
        "live_provider_verified": False,
        "human_approvals": 0,
        "providers": results,
    }


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2, sort_keys=True))
