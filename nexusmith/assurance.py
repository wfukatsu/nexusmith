"""Check independently issued evidence. No reviewer, model or identity is impersonated here."""

import os
import re
from pathlib import Path
from types import SimpleNamespace

from .brief import Problem, digest, phrase, require
from .changes import result, source_holds
from .organization import access
from .protection import model_access
from .workspace import Workspace

_UNCONFIRMED_IDENTITIES = {
    "auto", "default", "latest", "na", "nil", "none", "null", "pending", "tbd",
    "unavailable", "unconfirmed", "unknown", "unset", "unverified",
    "notapplicable", "notavailable", "notconfirmed", "notknown", "notprovided", "notset", "notverified",
}


def _explicit_identity(value):
    if not phrase(value, 200) or any(char.isspace() for char in value):
        return False
    # Normalize only for placeholder detection. Run IDs are opaque and must still match exactly.
    token = "".join(char for char in value if char.isalnum()).casefold()
    return bool(token) and token not in _UNCONFIRMED_IDENTITIES


def target(s):
    """A review is specific to one immutable set of inputs, authors, runs and deliverables."""
    require(s.get("bundle") and s["bundle"]["rev"] == s["content_rev"], "NO_ARTIFACT")
    keys = (
        "project_uid", "workflow_id", "policy_ref", "content_rev", "brief", "bundle",
        "sources", "imports", "knowledge", "authors", "tasks", "submissions", "executions",
        "model_policy", "audience", "versions", "dissent", "decisions",
    )
    return {
        "target": digest({key: s.get(key) for key in keys}),
        "revision": s["content_rev"],
        "evidence": sorted(row["ref"] for row in result(s)["rows"].values()),
        "artifacts": sorted(s["bundle"]["refs"].values()),
        "scope": ["content", "diagram", "formulas", "sources"],
    }


def runtime(item):
    """Only signed, explicit model identities on supported hosts count as execution evidence."""
    require(
        isinstance(item, dict)
        and item.get("host") in ("codex", "claude")
        and all(_explicit_identity(item.get(key)) for key in ("run_id", "model"))
        and re.fullmatch(r"[a-zA-Z0-9._:/-]+", item["model"]),
        "INDEPENDENCE_UNVERIFIED",
    )
    return item["host"], item["model"].casefold()


def check_runs(s, proof):
    verifier = proof["verifier"]
    platform = runtime(verifier)
    # The adapter must confirm actual runtime identities for every participating creator.
    # A selected CLI model or an unbound return file alone cannot establish independence.
    creators = {
        key for key, note in s["submissions"].items()
        if note["role"] not in ("Q01", "Q03", "Q04")
    }
    require(creators and set(proof["creators"]) == creators, "INDEPENDENCE_UNVERIFIED")
    for key in creators:
        run = s["executions"][key]
        actual = proof["creators"][key]
        require(
            run["status"] == "accepted"
            and run["role"] == s["submissions"][key]["role"]
            and runtime(actual) == runtime(run) != platform
            and actual["run_id"] == run["run_id"] != verifier["run_id"],
            "INDEPENDENCE_UNVERIFIED",
        )
    require(s.get("model_policy"), "MODEL_SCOPE_DENIED")
    model_access(s, SimpleNamespace(name=verifier["host"], model=verifier["model"]), "Q04")
    endpoint = "OPENAI_BASE_URL" if verifier["host"] == "codex" else "ANTHROPIC_BASE_URL"
    require(verifier["endpoint"] == os.environ.get(endpoint, "default"), "MODEL_SCOPE_DENIED")


def attestation(s, level):
    """Re-read the managed grant on every check. Never accept an unsigned local score."""
    try:
        require(os.environ.get("NEXUSMITH_AUTHORITY") and s.get("authority"), "AUTHORITY_REQUIRED")
        grant = access(s, "verify")
        proof = grant["assurance"]
        expected = target(s)
        require(
            s.get("authors") and all(proof[k] == v for k, v in expected.items())
            and type(proof["revision"]) is int
            and proof["reviewer"] == grant["subject"]
            and proof["level"] == level
            and proof["decision"] in ("approve", "reject")
            and phrase(proof["response"], 4000),
            "INDEPENDENCE_UNVERIFIED",
        )
        record = dict(
            expected, reviewer=grant["subject"], issuer=grant["issuer"],
            response=proof["response"], decision=proof["decision"], proof=digest(proof),
        )
        if level == "L3":
            require(proof["kind"] == "model", "INDEPENDENCE_UNVERIFIED")
            check_runs(s, proof)
            record["runtime"] = {
                k: proof["verifier"][k] for k in ("host", "model", "run_id")
            }
        else:
            require(
                level == "L4" and proof["kind"] == "human"
                and proof["qualified"] is True and phrase(proof["qualification"], 500)
                and proof["participated"] is False,
                "INDEPENDENCE_UNVERIFIED",
            )
            record["qualification"] = proof["qualification"]
        return record
    except (Problem, KeyError, AttributeError, TypeError, ValueError):
        return None


def minimum(s, requested="L2"):
    """A live grant may raise the floor on an existing project, never silently lower it."""
    grant = access(s) if s.get("authority") else None
    active = (grant or {}).get("minimum_review", "L1")
    require(active in ("L1", "L2", "L3", "L4"), "GRANT_DENIED", status="denied")
    return max(requested, s.get("required_independence", "L1"), active)


def current(s):
    record = s.get("review") or {}
    level = record.get("level", "L1")
    if record.get("issues") or level < minimum(s):
        return False
    if level == "L2":
        return True
    proof = record.get("attestation")
    return bool(proof and proof["decision"] == "approve" and proof == attestation(s, level))


def assurance(args):
    from .service import Service, request, verify

    w = Workspace(args.workspace)
    s = w.read()
    grant = access(s, "verify")
    require(not source_holds(w, s), "SOURCE_UNVERIFIED")
    require(s.get("bundle"), "NO_ARTIFACT")
    if args.check:
        return Service(w).invoke(request(
            s, "review.run", target_refs=list(s["bundle"]["refs"].values()),
            checks=["all"], min_independence=args.level,
        ))
    require(not verify(w, s), "RECHECK_REQUIRED")
    challenge = dict(target(s), level=minimum(s, args.level))
    require(grant == access(s, "verify"), "GRANT_CHANGED", status="denied")
    return {"challenge": challenge, "sent": False}


def configure(commands):
    from .handover import handover

    parser = commands.add_parser("assurance", help="Prepare or verify an independent review challenge")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--level", choices=("L3", "L4"), required=True)
    parser.add_argument("--check", action="store_true")
    parser.set_defaults(handler=assurance)
    parser = commands.add_parser("handover-check", help="Inspect audience separation and draft a local checklist")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--recipient", action="append", help="Replace the list of recipient aliases")
    parser.add_argument("--out", type=Path, help="New private directory for the draft and checklist")
    parser.set_defaults(handler=handover)
