"""Project-bound, read-only receipts from host connectors and architecture analysis."""

from datetime import UTC, datetime
from pathlib import Path

from .brief import Problem, decode, digest, encoded, phrase, require
from .changes import invalidate, result
from .intake import fragments
from .service import request
from .workspace import Workspace

PROVIDERS = ("drive", "box", "mail", "slack", "github", "gitlab", "nexus-architect", "scalar")
POLLABLE = ("drive", "box", "github", "gitlab")
MANUAL = ("mail", "slack")
RECHECKABLE = POLLABLE + MANUAL
IDENTITY = ("project_uid", "provider", "account", "resource")


def configure(commands):
    p = commands.add_parser("source-check", help="Start or complete a scoped host and manual metadata check")
    p.add_argument("workspace", type=Path)
    phase = p.add_mutually_exclusive_group(required=True)
    phase.add_argument("--begin", action="store_true", help="Hold registered files during the check")
    phase.add_argument("--finish", metavar="INBOX_FILE", help="Apply observations for both target lists")
    p.set_defaults(handler=source_check)
    p = commands.add_parser(
        "receive", help="Register a host connector receipt or a revocation from the project inbox"
    )
    p.add_argument("workspace", type=Path)
    p.add_argument("receipt")
    options = p.add_mutually_exclusive_group()
    options.add_argument(
        "--interrupted",
        action="store_true",
        help="Hold a registered resource until a fresh, complete receipt is verified",
    )
    options.add_argument(
        "--notice", action="store_true", help="Process a scoped metadata-only notice from a trusted host"
    )
    options.add_argument(
        "--observe", action="store_true",
        help="Compare host or manual metadata with a registered source, without fetching its body",
    )
    options.add_argument(
        "--reauthorized", action="store_true", help="Record a fresh host grant after revocation"
    )
    p.set_defaults(handler=receive)
    p = commands.add_parser(
        "fit", help="Reconcile independent, source-linked assessments of Scalar requirements"
    )
    p.add_argument("workspace", type=Path)
    p.add_argument("assessment", help="An assessment JSON file in the project inbox")
    p.set_defaults(handler=fit)


def fit(args):
    from .changes import source_holds

    w = Workspace(args.workspace)
    s = w.read()
    require(not source_holds(w, s), "SOURCE_UNVERIFIED")
    assessment = decode(w.read_file(w.inbox, args.assessment, 500_000))
    require(
        assessment["project_uid"] == s["project_uid"] and assessment["revision"] == s["content_rev"],
        "SCOPE_DENIED",
        status="denied",
    )
    return requirements(assessment, s.get("imports", {}).values())


def requirements(assessment, imports):
    sources = {
        r["ref"]: r for r in imports if r["provider"] == "scalar" and not unavailable(r)
    }
    require(phrase(assessment["non_scalar"], 500) and assessment["requirements"], "MISSING_ALTERNATIVE")
    rows = []
    for item in assessment["requirements"]:
        require(phrase(item["question"], 500), "INVALID_REQUIREMENT")
        opinions = [item[role] for role in ("D09", "D05")]
        statuses = set()
        references = []
        for opinion in opinions:
            status = opinion["status"]
            require(status in ("met", "unmet", "unverified") and phrase(opinion["reason"], 500))
            source = sources.get(opinion.get("ref"))
            location = opinion.get("locator")
            if (
                not source
                or location not in source["excerpts"]
                or source["version"] != opinion.get("version")
            ):
                status = "unverified"
            else:
                references.append(
                    {
                        "ref": source["ref"],
                        "resource": source["resource"],
                        "version": source["version"],
                        "as_of": source["retrieved_at"],
                        "locator": location,
                        "excerpt": source["excerpts"][location],
                    }
                )
            statuses.add(status)
        rows.append(
            {
                "question": item["question"],
                "status": next(iter(statuses)) if len(statuses) == 1 else "unverified",
                "sources": references,
                "disagreement": len(statuses) > 1,
                "opinions": opinions,
            }
        )
    return {"requirements": rows, "alternative": assessment["non_scalar"], "needs_review": True}


def expired(item):
    return datetime.fromisoformat(item["valid_until"]) <= datetime.now(UTC)


def unavailable(item, *, allow_pending=False):
    return bool(
        item["revoked"] or item.get("checking") or item.get("interrupted") or item.get("unconfirmed")
        or (not allow_pending and item.get("pending_targets")) or expired(item)
    )


def holds(workspace, state, *, allow_pending=False):
    blocked = []
    for item in state.get("imports", {}).values():
        try:
            if (
                unavailable(item, allow_pending=allow_pending)
                or digest(workspace.read_file(workspace.inbox, item["file"], 8_000_000)) != item["digest"]
            ):
                blocked.append(item["ref"])
        except (ValueError, OSError, Problem):
            blocked.append(item["ref"])
    return blocked


def extract_source(receipt, data):
    if receipt["provider"] == "nexus-architect":
        doc = decode(data)
        require(
            doc.get("schema_version") == 1 and isinstance(doc.get("findings"), list), "UNSUPPORTED_VERSION"
        )
        rows = {}
        for finding in doc["findings"]:
            key = finding["id"]
            require(phrase(key) and key not in rows, "AMBIGUOUS_ELEMENT")
            rows[key] = {
                k: finding[k]
                for k in (
                    "title",
                    "description",
                    "severity",
                    "recommendation",
                    "evidence_ref",
                    "location",
                    "runtime_outcome",
                    "unresolved",
                )
                if k in finding
            }
            rows[key]["verification"] = finding.get("verification", "unverified")
            rows[key]["withdrawn"] = key in doc.get("withdrawn", [])
        return rows
    return dict(fragments(data, Path(receipt["file"]).suffix.lower()))


def impact(state, bindings):
    from .render import has_formula_links, ledger

    report = result(state)
    bundle = state.get("bundle")
    entries = ledger(
        state["brief"], report, state["content_rev"], (bundle or {}).get("media", False),
        formula_links=not bundle or has_formula_links(bundle),
    )["entries"]
    affected = set(bindings)
    for key, row in entries.items():
        if affected.intersection(ref.partition("@")[0] for ref in row.get("basis_refs", [])):
            affected.add(key)
    return {"affected": sorted(affected), "locations": {k: entries[k]["used_in"] for k in sorted(affected)}}


def receive(args):
    from .organization import access

    workspace = Workspace(args.workspace)
    state = workspace.read()
    access(state, "edit")
    receipt = decode(workspace.read_file(workspace.inbox, args.receipt, 2_000_000))
    require(
        receipt["project_uid"] == state["project_uid"] and receipt["provider"] in PROVIDERS,
        "SCOPE_DENIED",
        status="denied",
    )
    identity = {k: receipt[k] for k in IDENTITY}
    require(all(phrase(v, 300) for v in identity.values()))
    key = digest(identity)
    if getattr(args, "observe", False):
        return observe_remote(workspace, state, key, identity, receipt)
    if getattr(args, "notice", False):
        return record_notice(workspace, state, key, receipt)
    require(type(receipt["revoked"]) is bool)
    renewed = getattr(args, "reauthorized", False)
    prior = {}
    if not receipt["revoked"] and not getattr(args, "interrupted", False):
        prior = workspace.prior_resources(state)

    def register(s, r):
        sources = s.setdefault("imports", {})
        old = sources.get(key)
        if renewed:
            require(old and old["revoked"] and not receipt["revoked"], "INVALID_REAUTHORIZATION")
        if receipt["revoked"] or getattr(args, "interrupted", False):
            require(old, "INVALID_REFERENCE")
            reason = "revoked" if receipt["revoked"] else "interrupted"
            if old.get(reason):
                return {"ref": old["ref"], "reused": True, "held": True}, False
            affected = impact(s, old["bindings"].values())
            old[reason] = True
            old[f"{reason}_at"] = datetime.now(UTC).isoformat()
            invalidate(s)
            s["content_rev"] += 1
            return dict(ref=old["ref"], held=True, **{reason: True}, **affected), True
        required = {
            "version",
            "retrieved_at",
            "valid_until",
            "scope",
            "file",
            "digest",
            "bindings",
            "revoked",
        }
        require(set(receipt) == required | identity.keys(), "INVALID_RECEIPT")
        require(phrase(receipt["version"], 140) and receipt["scope"] in ("internal", "customer"))
        copies = prior.get(key, set())
        if old:
            require(not old["revoked"] or renewed, "REAUTHORIZATION_REQUIRED", status="denied")
            require(all(version != receipt["version"] for _, version in copies), "STALE_SOURCE")
        now = datetime.now(UTC)
        retrieved = datetime.fromisoformat(receipt["retrieved_at"])
        until = datetime.fromisoformat(receipt["valid_until"])
        require(
            retrieved.tzinfo and until.tzinfo and retrieved <= now < until,
            "SOURCE_UNVERIFIED",
        )
        if receipt["provider"] in RECHECKABLE:
            require(not s.get("source_check"), "SOURCE_CHECK_PENDING")
        if old and old.get("notice"):
            event = old["notice"]
            require(retrieved > datetime.fromisoformat(event["observed_at"]), "FRESH_RECEIPT_REQUIRED")
            require(
                not old.get("expected_version") or receipt["version"] == old["expected_version"],
                "STALE_SOURCE",
            )
        raw = workspace.read_file(workspace.inbox, receipt["file"], 8_000_000)
        require(digest(raw) == receipt["digest"], "STALE_SOURCE")
        rows = extract_source(receipt, raw)
        bindings = receipt["bindings"]
        require(
            isinstance(bindings, dict) and bindings and set(bindings) <= rows.keys(), "INVALID_REFERENCE"
        )
        require(all(v in s["brief"]["nodes"] for v in bindings.values()), "INVALID_REFERENCE")
        selected = {k: rows[k] for k in bindings}
        unconfirmed = []
        if receipt["provider"] == "nexus-architect":
            for locator, finding in selected.items():
                target = bindings[locator]
                if finding["withdrawn"] or (
                    not target.startswith("AS-")
                    and (finding["verification"] != "verified" or finding.get("unresolved"))
                ):
                    unconfirmed.append(locator)
            if old:
                missing = (old["bindings"].keys() | set(old.get("unconfirmed", []))) - bindings.keys()
                unconfirmed.extend(sorted(missing))
        require(len(encoded(selected)) <= 100_000, "TOO_MANY_FRAGMENTS")
        if old and old["version"] == receipt["version"]:
            if renewed:
                require(
                    retrieved > last_event(old)
                    and all(
                        old[k] == v
                        for k, v in receipt.items()
                        if k not in ("retrieved_at", "valid_until", "revoked")
                    ),
                    "FRESH_RECEIPT_REQUIRED",
                )
                old.update(receipt, interrupted=False)
                for field in ("notice", "revoked_at", "interrupted_at", "expected_version"):
                    old.pop(field, None)
                invalidate(s)
                s["content_rev"] += 1
                return dict(
                    ref=old["ref"],
                    reauthorized=True,
                    held=bool(old.get("unconfirmed") or old.get("pending_targets")),
                    **impact(s, bindings.values()),
                ), True
            timed_out = expired(old)
            if old.get("interrupted") or timed_out:
                cutoff = old["valid_until"] if timed_out else old["retrieved_at"]
                require(
                    not old["revoked"]
                    and all(
                        old[k] == v for k, v in receipt.items() if k not in ("retrieved_at", "valid_until")
                    )
                    and retrieved > max(datetime.fromisoformat(cutoff), last_event(old)),
                    "FRESH_RECEIPT_REQUIRED",
                )
                old.update(receipt, interrupted=False)
                old.pop("notice", None)
                old.pop("interrupted_at", None)
                invalidate(s)
                s["content_rev"] += 1
                return dict(
                    ref=old["ref"],
                    resumed=True,
                    refreshed=timed_out,
                    held=bool(old.get("unconfirmed") or old.get("pending_targets")),
                    **impact(s, bindings.values()),
                ), True
            require(not old["revoked"] and all(old[k] == v for k, v in receipt.items()), "VERSION_CONFLICT")
            return {
                "ref": old["ref"],
                "reused": True,
                "held": bool(old.get("unconfirmed") or old.get("pending_targets")),
            }, False
        pending = set()
        if old:
            copies.add((old["file"], old["version"]))
            require(
                retrieved > last_event(old),
                "STALE_SOURCE",
            )
            if receipt["provider"] not in ("nexus-architect", "scalar"):
                pending.update(old.get("pending_targets", []))
                for location in old["bindings"].keys() | bindings.keys():
                    if old["bindings"].get(location) != bindings.get(location) or (
                        old["excerpts"].get(location) != selected.get(location)
                    ):
                        pending.update(m[location] for m in (old["bindings"], bindings) if location in m)
        index = old["index"] if old else len(sources) + 1
        revision = old["revision"] + 1 if old else 1
        ref = f"EXT-{index:03}@{revision}"
        sources[key] = dict(
            receipt,
            prior_copies=[list(pair) for pair in sorted(copies)],
            ref=ref,
            index=index,
            revision=revision,
            excerpts=selected,
            unconfirmed=unconfirmed,
            pending_targets=sorted(pending),
        )
        affected = set(bindings.values()) | (set(old["bindings"].values()) if old else set())
        invalidate(s)
        s["content_rev"] += 1
        return dict(
            ref=ref,
            **impact(s, affected),
            previous=old["ref"] if old else None,
            review_required=True,
            held=bool(unconfirmed or pending),
            pending_targets=sorted(pending),
            unconfirmed=unconfirmed,
        ), True

    return workspace.transact(request(state, "resource.receive", receipt=receipt), register)


def observation_notice(identity, observation):
    code = observation.get("status")
    required = set(identity) | {"observed_at", "status"}
    require(
        identity["provider"] in RECHECKABLE
        and type(code) is int and (code in (0, 200) or 400 <= code <= 599)
        and set(observation) == (required | {"version"} if code == 200 else required)
        and (code != 200 or phrase(observation["version"], 140)),
        "INVALID_OBSERVATION",
    )
    event = "changed" if code == 200 else "revoked" if code in (401, 403) else "unavailable"
    notice = dict(identity, event=event, observed_at=observation["observed_at"])
    if code == 200:
        notice["version"] = observation["version"]
    return notice


def observe_remote(workspace, state, key, identity, observation):
    """Translate the authorized host's lookup into a hold, never a grant."""
    notice = observation_notice(identity, observation)
    old = state.get("imports", {}).get(key)
    require(old, "INVALID_REFERENCE")
    if notice.get("version") == old["version"]:
        # An available response after a hold cannot override the expected
        # version, clear an interruption, or renew an expired receipt.
        seen = notice_time(notice["observed_at"])
        require(seen > last_event(old), "STALE_NOTICE")
        if old["revoked"] or old.get("interrupted") or expired(old):
            # Match batch checks: a successful lookup is a freshness boundary,
            # never a replacement for a fresh receipt or a grant.
            def remember(s, _):
                require(s["workflow_rev"] == state["workflow_rev"], "STALE_REVISION")
                row = s["imports"][key]
                row["checked_at"] = notice["observed_at"]
                return {"ref": row["ref"], "reused": True, "held": True}, True

            return workspace.transact(request(state, "resource.receive", notice=notice), remember)

        # No content is returned. Recheck the grant even on a held source.
        from .organization import access

        latest = workspace.read()
        access(latest, "edit")
        require(latest["workflow_rev"] == state["workflow_rev"], "STALE_REVISION")
        return {
            "operation_id": request(state, "resource.receive")["operation_id"],
            "status": "ok", "committed": False, "issues": [], "content_rev": state["content_rev"],
            "workflow_rev": state["workflow_rev"],
            "result": {"ref": old["ref"], "reused": True, "held": old["ref"] in holds(workspace, state)},
        }
    return record_notice(workspace, state, key, notice)


def notice_time(timestamp):
    try:
        observed = datetime.fromisoformat(timestamp)
    except (ValueError, TypeError):
        raise Problem("INVALID_NOTICE") from None
    require(observed.tzinfo and observed <= datetime.now(UTC), "INVALID_NOTICE")
    return observed


def last_event(item):
    return max(
        datetime.fromisoformat(stamp)
        for stamp in (
            item["retrieved_at"], item.get("notice", {}).get("observed_at"),
            item.get("revoked_at"), item.get("interrupted_at"), item.get("checked_at"),
        )
        if stamp
    )


def apply_notice(old, notice):
    if notice["event"] == "changed":
        old["expected_version"] = notice["version"]
    if notice["event"] == "revoked":
        old["revoked"] = True
        old["revoked_at"] = notice["observed_at"]
    elif not old["revoked"]:
        old["interrupted"] = True
    old["notice"] = notice


def source_check(args):
    """Keep a durable hold across host interruption. Never treat a lookup as a grant."""
    from .organization import access

    workspace = Workspace(args.workspace)
    state = workspace.read()
    access(state, "edit")
    batch = None if args.begin else decode(workspace.read_file(workspace.inbox, args.finish, 2_000_000))

    def update(s, req):
        require(s["workflow_rev"] == state["workflow_rev"], "STALE_REVISION")
        rows = {k: v for k, v in s.get("imports", {}).items() if v["provider"] in RECHECKABLE}
        require(rows, "NO_REGISTERED_FILES")
        if args.begin:
            check = {"id": req["operation_id"], "started_at": datetime.now(UTC).isoformat()}
            s["source_check"] = check
            # Never route manually registered messages to the connector lookup queue.
            targets = []
            manual_targets = []
            for row in rows.values():
                row["checking"] = True
                queue = manual_targets if row["provider"] in MANUAL else targets
                queue.append({k: row[k] for k in IDENTITY})
            return {**check, "targets": targets, "manual_targets": manual_targets}, True

        check = s.get("source_check")
        require(
            check and isinstance(batch, dict) and set(batch) == {"id", "observations"}
            and batch["id"] == check["id"] and isinstance(batch["observations"], list)
            and len(batch["observations"]) == len(rows),
            "INCOMPLETE_SOURCE_CHECK",
        )
        pending = set(rows)
        changed = []
        for obs in batch["observations"]:
            require(isinstance(obs, dict) and all(k in obs for k in IDENTITY), "INVALID_OBSERVATION")
            identity = {k: obs[k] for k in IDENTITY}
            key = digest(identity)
            require(key in pending, "SCOPE_DENIED", status="denied")
            pending.remove(key)
            row = rows[key]
            notice = observation_notice(identity, obs)
            seen = notice_time(notice["observed_at"])
            require(seen >= datetime.fromisoformat(check["started_at"]), "STALE_NOTICE")
            require(seen > last_event(row), "STALE_NOTICE")
            if notice.get("version") != row["version"]:
                apply_notice(row, notice)
                changed.append({
                    "ref": row["ref"], "event": notice["event"],
                    **impact(s, row["bindings"].values()),
                })
            row["checked_at"] = notice["observed_at"]
            row.pop("checking", None)
        del s["source_check"]
        if changed:
            invalidate(s)
            s["content_rev"] += 1
        return {"checked": len(rows), "events": changed, "held": sorted(holds(workspace, s))}, True

    return workspace.transact(request(state, "resource.receive", check=batch), update)


def record_notice(workspace, state, key, notice):
    """Hold on a connector event without requesting any restricted file contents."""
    fields = {"project_uid", "provider", "account", "resource", "event", "observed_at"}
    changed = notice.get("event") == "changed"
    require(
        notice.get("event") in ("changed", "unavailable", "revoked")
        and set(notice) == (fields | {"version"} if changed else fields)
        and (not changed or phrase(notice["version"], 140)),
        "INVALID_NOTICE",
    )
    observed = notice_time(notice["observed_at"])

    def hold(s, _):
        old = s.get("imports", {}).get(key)
        require(old, "INVALID_REFERENCE")
        prior = old.get("notice")
        if prior == notice:
            return {"ref": old["ref"], "reused": True, "held": True}, False
        require(observed > last_event(old), "STALE_NOTICE")
        # While revoked, retain later events so an earlier receipt cannot restore
        # access or supersede a more recent change to the expected version.
        if not old["revoked"] and changed and notice["version"] == old["version"]:
            require(not prior, "STALE_NOTICE")
            return {"ref": old["ref"], "reused": True, "held": old["ref"] in holds(workspace, s)}, False
        affected = impact(s, old["bindings"].values())
        apply_notice(old, notice)
        invalidate(s)
        s["content_rev"] += 1
        return dict(ref=old["ref"], held=True, event=notice["event"], **affected), True

    return workspace.transact(request(state, "resource.receive", notice=notice), hold)


def citations(state):
    return [
        {k: row[k] for k in ("ref", "provider", "resource", "version", "scope", "bindings", "excerpts")}
        for row in state.get("imports", {}).values()
        if not unavailable(row)
    ]
