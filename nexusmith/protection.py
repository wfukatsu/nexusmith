"""Opt-in protection at rest and explicit restrictions for model sessions."""

import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .brief import Problem, decode, digest, require
from .workspace import Workspace, read_local


def keyring(ref):
    """Recheck access on every use, including retries within a long-lived host."""
    from cryptography.fernet import Fernet

    # Select exactly one vault from the operator's environment, never from case data.
    vault = os.environ.get("NEXUSMITH_KEY_VAULT", "API Key")
    segment = r"[A-Za-z0-9_. -]+"
    match = re.fullmatch(rf"op://({segment})/({segment})/credential", ref) if isinstance(ref, str) else None
    require(
        match
        and match[1] == vault
        and all(part == part.strip() and part not in (".", "..") for part in match.groups()),
        "VAULT_KEY_REQUIRED",
        status="denied",
    )
    try:
        key = subprocess.run(
            ["op", "read", "--cache=false", ref],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=25,
            check=True,
        ).stdout.strip()
        return Fernet(key)
    except (ValueError, OSError, subprocess.SubprocessError):
        raise Problem("VAULT_KEY_REQUIRED", status="denied") from None


def cipher():
    return keyring(os.environ.get("NEXUSMITH_KEY_REF", ""))


def open_bytes(data):
    from cryptography.fernet import InvalidToken

    try:
        return cipher().decrypt(data)
    except InvalidToken:
        raise Problem("VAULT_AUTHENTICATION_FAILED", status="denied") from None


def model_access(state, host, role):
    if "model_policy" not in state:
        return
    policy = state["model_policy"]
    if state.get("model_policy_path"):
        path = Path(state["model_policy_path"])
        try:
            active = decode(read_local(path.parent, path.name))
            require(isinstance(active, list), "INVALID_MODEL_POLICY")
            # A policy replacement can narrow a grant but cannot extend it.
            policy = [rule for rule in policy if rule in active]
        except (OSError, ValueError, Problem, RecursionError):
            raise Problem("MODEL_SCOPE_DENIED", role, "denied") from None
    endpoint = os.environ.get(
        "OPENAI_BASE_URL" if host.name == "codex" else "ANTHROPIC_BASE_URL", "default"
    )
    scopes = {
        row.get("scope", state["brief"].get("scope", "internal"))
        for row in state["brief"]["nodes"].values()
    }
    scopes.add(state["brief"].get("scope", "internal"))
    scopes.update(i["scope"] for i in state.get("imports", {}).values())
    scopes.update(i["scope"] for i in state.get("knowledge", {}).values())
    require(
        any(
            rule.get("project") == state["project_id"]
            and rule.get("customer") == state["customer_id"]
            and rule.get("purpose") == state["purpose"]
            and rule.get("audience") == state["audience"]
            and rule.get("host") == host.name
            and rule.get("model") == host.model
            and host.model
            and rule.get("endpoint") == endpoint
            and role in rule.get("roles", [])
            and scopes <= set(rule.get("scopes", []))
            for rule in policy
        ),
        "MODEL_SCOPE_DENIED",
        role,
        "denied",
    )


def configure(commands):
    p = commands.add_parser(
        "retention-audit", help="Inventory or recheck a dedicated private storage directory without deleting data"
    )
    p.add_argument("directory", type=Path)
    audit = p.add_mutually_exclusive_group(required=True)
    audit.add_argument("--deadline", help="Record the retention deadline as an ISO timestamp with offset")
    audit.add_argument("--baseline", type=Path, help="Recheck the directory against a previous inventory")
    p.set_defaults(handler=retention_audit)
    p = commands.add_parser(
        "access-check", help="Check the configured test key or project grant without writing files"
    )
    p.add_argument("--key", action="store_true", help="Test encryption and a fresh read from 1Password")
    p.add_argument("--customer", help="Expected customer for the managed grant")
    p.add_argument("--project", help="Expected project for the managed grant")
    p.set_defaults(handler=access_check)
    p = commands.add_parser("ingest", help="Copy a selected file into a private project inbox")
    p.add_argument("workspace", type=Path)
    p.add_argument("file", type=Path)
    p.set_defaults(handler=ingest)
    p = commands.add_parser(
        "export", help="Write a new private plaintext copy of a verified draft or package"
    )
    p.add_argument("workspace", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--package", action="store_true")
    p.set_defaults(handler=export)


def retention_audit(args):
    """Check only immediate directory entries, including hidden files and dangling links."""
    now = datetime.now(UTC)
    directory = args.directory
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(
            info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "PRIVATE_DIRECTORY_REQUIRED", status="denied",
        )
        identity = digest([str(directory.resolve()), info.st_dev, info.st_ino, info.st_uid])
        with os.scandir(fd) as items:
            count = sum(1 for _ in items)
    finally:
        os.close(fd)
    if args.baseline:
        baseline = decode(read_local(args.baseline.parent, args.baseline.name, 8192))
        require(
            isinstance(baseline, dict) and baseline.get("directory_id") == identity
            and baseline.get("phase") == "inventory" and type(baseline.get("entries")) is int
            and baseline["entries"] > 0 and baseline.get("empty") is False
            and baseline.get("physical_erasure_verified") is False,
            "INVALID_RETENTION_BASELINE",
        )
        try:
            observed = datetime.fromisoformat(baseline.get("observed_at"))
        except (TypeError, ValueError):
            raise Problem("INVALID_RETENTION_BASELINE") from None
        require(observed.tzinfo is not None and observed <= now, "INVALID_RETENTION_BASELINE")
        deadline = baseline.get("deadline")
    else:
        require(count > 0, "EMPTY_RETENTION_BASELINE")
        deadline = args.deadline
    try:
        expires = datetime.fromisoformat(deadline)
    except (TypeError, ValueError):
        raise Problem("INVALID_RETENTION_DEADLINE") from None
    require(expires.tzinfo is not None, "INVALID_RETENTION_DEADLINE")
    if args.baseline:
        require(baseline.get("overdue") is (expires <= observed), "INVALID_RETENTION_BASELINE")
    return {
        "phase": "recheck" if args.baseline else "inventory",
        "directory_id": identity, "entries": count, "observed_at": now.isoformat(),
        "deadline": expires.isoformat(), "overdue": bool(count and expires <= now),
        "empty": count == 0, "physical_erasure_verified": False,
    }


def access_check(args):
    """A preflight for project creation, never a substitute for authorization at runtime."""
    from .organization import access, read_authority

    require(
        bool(args.project) == bool(args.customer) and (args.key or args.project), "CHECK_TARGET_REQUIRED"
    )
    result = {"grant": "not_checked", "key": "not_checked"}
    if args.project:
        config = Path(os.environ.get("NEXUSMITH_AUTHORITY", ""))
        require(config.is_absolute(), "AUTHORITY_REQUIRED", status="denied")
        state = {
            "authority": read_authority(config),
            "customer_id": args.customer,
            "project_id": args.project,
            "purpose": "internal_analysis",
            "project_uid": "preflight",
        }
        access(state, "edit")
        result["grant"] = "read_edit_verified"
    if args.key:
        probe = os.urandom(32)
        require(
            open_bytes(cipher().encrypt(probe)) == probe, "VAULT_AUTHENTICATION_FAILED", status="denied"
        )
        result["key"] = "round_trip_verified"
    return result


def ingest(args):
    from .organization import access
    from .service import request

    w = Workspace(args.workspace)
    initial = w.read()
    grant = access(initial, "edit")
    data = read_local(args.file.parent, args.file.name)
    path = w.inbox / args.file.name
    require(w.inbox.is_dir() and not w.inbox.is_symlink(), "INVALID_REFERENCE")
    payload = w.protect(data)
    result = {"name": path.name, "version": digest(data), "protected": w.sealed}
    req = request(initial, "source.ingest", **result)
    # Never leave a partially written source at the name used by a receipt.
    with TemporaryDirectory(dir=w.inbox) as scratch:
        pending = Path(scratch) / "payload"
        with os.fdopen(os.open(pending, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        def publish(current, _):
            require(
                current["workflow_rev"] == initial["workflow_rev"]
                and access(current, "edit") == grant,
                "RECHECK_REQUIRED", status="denied",
            )
            os.link(pending, path)
            return result, True

        try:
            return w.transact(req, publish)["result"]
        except BaseException:
            # A final grant check or a database commit can fail after linking.
            # Never remove a pre-existing file or a concurrent replacement.
            try:
                if os.path.samestat(pending.stat(), path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass
            raise


def check_output(workspace, state, permission):
    """Recheck the current grant, revision and sources after long-running work."""
    from .changes import source_holds
    from .organization import access

    current = workspace.read()
    grant = access(current, permission)
    if permission == "approve":
        from .handover import valid_package

        require(valid_package(workspace, current), "PACKAGE_NOT_READY", status="denied")
    require(
        current["project_uid"] == state["project_uid"]
        and current["workflow_rev"] == state["workflow_rev"]
        and current["content_rev"] == state["content_rev"]
        and not source_holds(workspace, current),
        "RECHECK_REQUIRED",
        status="denied",
    )
    return grant


def write_output(workspace, state, directory, files, grant, permission="export"):
    """Keep incomplete plaintext private and discard it on failure or withdrawal."""
    require(not os.path.lexists(directory), "DIRECTORY_NOT_EMPTY")
    require(check_output(workspace, state, permission) == grant, "GRANT_CHANGED", status="denied")
    with TemporaryDirectory(dir=directory.parent) as scratch:
        stage = Path(scratch) / "files"
        stage.mkdir(mode=0o700)
        for name, data in files.items():
            require(Path(name).name == name and name not in ("", ".", ".."), "INVALID_REFERENCE")
            fd = os.open(stage / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
        require(check_output(workspace, state, permission) == grant, "GRANT_CHANGED", status="denied")
        require(not os.path.lexists(directory), "DIRECTORY_NOT_EMPTY")
        stage.rename(directory)


def export(args):
    from .organization import access
    from .service import status, verify

    w = Workspace(args.workspace)
    s = w.read()
    permission = "approve" if args.package else "export"
    grant = access(s, permission)
    require(not verify(w, s), "RECHECK_REQUIRED")
    bundle = s["bundle"]
    if args.package:
        progress, _ = status(w, s)
        require((progress.get("package") or {}).get("status") == "ready", "PACKAGE_NOT_READY")
        bundle = s["package"]
    files = w.files(bundle)
    require({n: digest(v) for n, v in files.items()} == bundle["hashes"], "RECHECK_REQUIRED")
    write_output(w, s, args.out, files, grant, permission)
    return {"directory": str(args.out), "plaintext": True, "files": list(files)}
