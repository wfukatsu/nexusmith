"""Verify externally signed organization grants. The CLI never issues its own credentials."""

import base64
import logging
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .brief import Problem, decode, digest, encoded, phrase, require
from .workspace import read_local


def validate_authority(authority):
    require(
        isinstance(authority, dict)
        and set(authority) == {"issuer", "public_key", "grant"}
        and phrase(authority["issuer"])
        and isinstance(authority["grant"], str)
        and Path(authority["grant"]).is_absolute()
        and isinstance(authority["public_key"], str),
        "INVALID_AUTHORITY",
    )
    return authority


def read_authority(config):
    return validate_authority(decode(read_local(config.parent, config.name)))


def signed(authority):
    """Read a fresh, short-lived grant provisioned by the organization's identity adapter."""
    path = Path(authority["grant"])
    try:
        # A managed installation may pin its trust root outside all project folders.
        managed = os.environ.get("NEXUSMITH_AUTHORITY")
        if managed:
            config = Path(managed)
            require(
                config.is_absolute() and decode(read_local(config.parent, config.name)) == authority,
                "UNTRUSTED_AUTHORITY",
                status="denied",
            )
        envelope = decode(read_local(path.parent, path.name, 500_000))
        claims = envelope["claims"]
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(authority["public_key"], validate=True))
        key.verify(base64.b64decode(envelope["signature"], validate=True), encoded(claims))
        now = time.time()
        require(
            claims["issuer"] == authority["issuer"]
            and type(claims["uid"]) is int
            and claims["uid"] == os.getuid()
            and all(type(claims[k]) in (int, float) for k in ("issued", "expires"))
            and claims["issued"] <= now < claims["expires"]
            and claims["expires"] - claims["issued"] <= 3600
            and claims["revoked"] is False
            and phrase(claims["subject"])
            and all(
                isinstance(claims[k], list)
                and all(phrase(value) for value in claims[k])
                and len(set(claims[k])) == len(claims[k])
                for k in ("permissions", "groups")
            ),
            "GRANT_DENIED",
            status="denied",
        )
        return claims
    except (KeyError, ValueError, TypeError, OSError, InvalidSignature, AttributeError, Problem):
        raise Problem("GRANT_DENIED", status="denied") from None


@contextmanager
def cli_audit():
    """Send access decisions to stderr independently of workspace commits."""
    logger = logging.getLogger("nexusmith.access")
    previous = logger.level
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("event=%(name)s time=%(created).6f %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
        handler.close()


def access(state, permission="read"):
    if "authority" not in state and not os.environ.get("NEXUSMITH_AUTHORITY"):
        return None
    subject = "unverified"
    decision = "denied"
    try:
        require("authority" in state, "AUTHORITY_REQUIRED", status="denied")
        grant = signed(state["authority"])
        subject = digest(grant["subject"])
        require(
            all(state[k] == grant.get(k) for k in ("customer_id", "project_id", "purpose"))
            and permission in grant["permissions"]
            and "read" in grant["permissions"],
            "GRANT_DENIED",
            status="denied",
        )
        if permission in ("approve", "verify"):
            from .knowledge import independent

            require(
                all(independent(grant["subject"], author) for author in state.get("authors", [])),
                "SELF_REVIEW_DENIED",
                status="denied",
            )
        decision = "allowed"
        return grant
    finally:
        logging.getLogger("nexusmith.access").info(
            "project=%s subject=%s permission=%s decision=%s",
            digest(state["project_uid"]) if state.get("project_uid") else "unverified",
            subject,
            permission if permission in ("read", "edit", "verify", "approve", "export") else "unknown",
            decision,
        )


def operation_permission(state, req):
    action = req["action"]
    if action in ("project.open", "project.status", "project.resume"):
        return "read"
    if action in ("approval.record", "decision.record", "package.prepare", "artifact.confirm_merge", "handover.plan"):
        return "approve"
    if action == "review.run" or (
        action == "task.run"
        and state["tasks"].get(req.get("task_ref"), {}).get("role") in {"Q01", "Q03", "Q04"}
    ):
        return "verify"
    return "edit"


def approved_knowledge(grant):
    from .knowledge import independent

    entries = {}
    seen = set()
    candidates = grant.get("knowledge", [])
    require(isinstance(candidates, list), "INVALID_KNOWLEDGE")
    for item in candidates:
        # A withdrawn copy of the same version must never leave an approved copy active.
        require(
            isinstance(item, dict)
            and phrase(item.get("ref"), 500)
            and re.fullmatch(r"[\w.-]+@[1-9]\d*", item["ref"])
            and item["ref"] not in seen,
            "INVALID_KNOWLEDGE",
        )
        seen.add(item["ref"])
        if not (
            item.get("scope") in grant["groups"]
            and item.get("state") == "approved"
            and type(item.get("expires")) in (int, float)
            and item.get("expires", 0) > time.time()
            and item.get("sanitized") is True
            and item.get("reidentification_reviewed") is True
            and independent(item.get("owner"), item.get("reviewer"), item.get("approver"))
            and all(phrase(item.get(k), 500) for k in ("ref", "owner", "reviewer", "approver", "test", "procedure"))
        ):
            continue
        entries[item["ref"]] = {k: item[k] for k in ("ref", "scope", "procedure", "expires")}
        # Keep a binding to the review, not the identities or test details in the reusing project.
        entries[item["ref"]]["review_binding"] = digest(
            {key: item[key] for key in ("owner", "reviewer", "approver", "test")}
        )
        if "approval_digest" in item:
            require(
                isinstance(item["approval_digest"], str)
                and re.fullmatch(r"v1:sha256:[0-9a-f]{64}", item["approval_digest"]),
                "INVALID_KNOWLEDGE",
            )
            entries[item["ref"]]["approval_digest"] = item["approval_digest"]
    return entries


def enroll(state, policy):
    if "template" in policy:
        chosen = policy["template"]
        row = {k: v for k, v in chosen.items() if k not in ("digest", "reason")}
        expected = select_template(
            [row],
            state["customer_id"],
            row["industry"] if row["industry"] != "*" else None,
            policy["startup"]["audience"],
            media=policy["startup"]["required_outputs"],
        )
        require(chosen == expected and policy["brief"]["profile"] == chosen["profile"], "INVALID_TEMPLATE")
        state["template"] = chosen
    if "authority" not in policy:
        access(state, "edit")
        require("knowledge" not in policy, "GRANT_DENIED", status="denied")
        return None
    authority = validate_authority(policy["authority"])
    state.update(authority=authority, authors=[], actors=[])
    grant = access(state, "edit")
    if "minimum_review" in grant:
        require(grant["minimum_review"] in ("L2", "L3", "L4"), "GRANT_DENIED", status="denied")
        state["required_independence"] = grant["minimum_review"]
    approved = approved_knowledge(grant)
    refs = policy.get("knowledge", [])
    require(isinstance(refs, list) and set(refs) <= approved.keys(), "INACTIVE_KNOWLEDGE", status="denied")
    state["knowledge"] = {k: approved[k] for k in refs}
    return grant


def invalid_knowledge(state):
    if not state.get("knowledge"):
        return []
    active = approved_knowledge(access(state))
    return [k for k, v in state["knowledge"].items() if active.get(k) != v]


def select_template(catalog, customer, industry, audience, version=None, media=None):
    choices = []
    for row in catalog:
        require(
            set(row) - {"media", "elements", "checks"}
            == {"id", "version", "customer", "industry", "audiences", "profile", "accent", "required"},
            "INVALID_TEMPLATE",
        )
        require(
            all(phrase(row[k]) for k in ("id", "version", "customer", "industry"))
            and isinstance(row["audiences"], list)
            and set(row["audiences"]) <= {"internal", "customer"},
            "INVALID_TEMPLATE",
        )
        if {"media", "elements", "checks"} & row.keys():
            formats = {
                "slides",
                "document",
                "workbook",
                "diagram",
                "questions",
                "analysis",
                "ledger",
                "model",
                "video",
            }
            require(
                isinstance(row.get("media"), list)
                and row["media"]
                and len(set(row["media"])) == len(row["media"])
                and set(row["media"]) <= formats
                and isinstance(row.get("elements"), dict)
                and isinstance(row.get("checks"), dict)
                and row["elements"].keys() == row["checks"].keys() == set(row["media"]),
                "INVALID_TEMPLATE",
            )
            for medium in row["media"]:
                require(
                    all(
                        isinstance(row[field][medium], list)
                        and row[field][medium]
                        and all(phrase(v) for v in row[field][medium])
                        for field in ("elements", "checks")
                    ),
                    "INVALID_TEMPLATE",
                )
            if media and not set(media) <= set(row["media"]):
                continue
        if (
            row["customer"] not in ("*", customer)
            or row["industry"] not in ("*", industry)
            or audience not in row["audiences"]
        ):
            continue
        if version and row["id"] + "@" + row["version"] != version:
            continue
        rank = (row["customer"] == customer, row["industry"] == industry)
        choices.append((rank, row))
    require(choices, "NO_AUTHORIZED_TEMPLATE", status="denied")
    priority = max(rank for rank, _ in choices)
    winners = [r for rank, r in choices if rank == priority]
    require(len(winners) == 1, "AMBIGUOUS_TEMPLATE")
    picked = winners[0]
    require(
        picked["profile"] in ("technical", "executive")
        and set(picked["required"]) == {"inputs", "sources", "formulas"}
        and len(picked["accent"]) == 6
        and all(c in "0123456789ABCDEF" for c in picked["accent"]),
        "INVALID_TEMPLATE",
    )
    return dict(
        **picked,
        reason="customer" if priority[0] else "industry" if priority[1] else "common",
        digest=digest(picked),
    )


def configure(parser):
    parser.add_argument(
        "--authority", type=Path, help="Pinned issuer, Ed25519 verification key and managed grant path"
    )
    parser.add_argument(
        "--knowledge", action="append", default=[], help="Reviewed knowledge ref from the signed grant"
    )
    parser.add_argument("--templates", type=Path)
    parser.add_argument("--industry")
    parser.add_argument("--template", help="Explicit template ID and version joined by @")


def attach(args, request):
    policy = request["initial_policy"]
    managed = os.environ.get("NEXUSMITH_AUTHORITY")
    if args.authority or managed:
        config = args.authority or Path(managed)
        policy["authority"] = read_authority(config)
    if args.knowledge:
        require(args.authority or managed, "GRANT_DENIED", status="denied")
        policy["knowledge"] = args.knowledge
    require(not args.template or args.templates, "NO_AUTHORIZED_TEMPLATE")
    if args.templates:
        chosen = select_template(
            decode(args.templates.read_bytes()),
            args.customer,
            args.industry,
            args.audience,
            args.template,
            policy["startup"]["required_outputs"],
        )
        require(not args.profile or args.profile == chosen["profile"], "PROFILE_CONFLICT")
        spec = policy["brief"]
        spec["profile"] = chosen["profile"]
        policy["template"] = chosen
