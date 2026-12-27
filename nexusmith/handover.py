"""Inspect private local drafts and select an exact, audience-specific attachment list."""

import os
import re
from io import BytesIO
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring

from .assurance import current
from .brief import Problem, digest, encoded, require, translate_failures
from .changes import result, source_holds
from .organization import access
from .protection import write_output
from .render import FILES
from .workspace import Workspace

SHAREABLE = {FILES[k] for k in ("slides", "document", "workbook", "diagram")}
INTERNAL = {FILES["analysis"], FILES["questions"]}
MANAGEMENT = {FILES["ledger"]}
# Only the exact printer defaults shipped in the pinned python-pptx template are expected.
PRINTER_DEFAULT = "v1:sha256:d7768f87e07d29634782e448ece1cddd05a52b9499254222b1190bc8f6dc579e"


def local(tag):
    return tag.rsplit("}", 1)[-1]


def inspect_xml(root, path):
    for index, node in enumerate(root.iter(), 1):
        name = local(node.tag)
        attrs = {local(k): v for k, v in node.attrib.items()}
        point = f"{path}#{index}"
        if name == "sheet" and attrs.get("state", "visible") != "visible":
            yield "HIDDEN_SHEET", point
        if (
            (attrs.get("hidden") in ("true", "1") and not (
                name == "definedName" and attrs.get("name") == "_xlnm._FilterDatabase"
                and re.fullmatch(r"Cost!\$A\$1:\$F\$\d+", node.text or "")
            ))
            or name in ("vanish", "webHidden")
            or (name == "sld" and attrs.get("show") in ("false", "0"))
        ):
            yield "HIDDEN_CONTENT", point
        if name in ("ins", "del", "delText", "moveFrom", "moveTo", "trackRevisions") or name.endswith("Change"):
            yield "TRACKED_REVISION", point
        if name in ("comment", "commentReference", "commentRangeStart", "cm", "threadedComment"):
            yield "COMMENT", point
        if name in ("oleObject", "externalData", "altChunk", "embeddedObject", "control"):
            yield "EMBEDDED_DATA", point
        if name == "Relationship" and (
            attrs.get("TargetMode", "").lower() == "external"
            or re.match(r"(?i)([a-z][a-z0-9+.-]*:|//|\\\\)", attrs.get("Target", ""))
        ):
            yield "EXTERNAL_REFERENCE", point
        if name in ("f", "instrText", "fldSimple", "definedName") and re.search(
            r"(?i)(https?://|file:|\\\\|\[[^\]]+\]|HYPERLINK|INCLUDETEXT|INCLUDEPICTURE|WEBSERVICE|DDE)",
            (node.text or "") + attrs.get("instr", ""),
        ):
            yield "EXTERNAL_REFERENCE", point


def office(data):
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        require(
            len(members) < 4096
            and len({m.filename.casefold() for m in members}) == len(members)
            and sum(m.file_size for m in members) <= 32_000_000
            and "[Content_Types].xml" in archive.namelist()
            and not archive.comment,
            "UNINSPECTABLE_FORMAT",
        )
        for i, member in enumerate(members, 1):
            path = member.filename.casefold()
            # Show structural locations only. An arbitrary member name may itself contain a secret.
            location = f"part[{i}]"
            if re.fullmatch(r"(ppt/notesslides/notesslide\d+|xl/workbook|word/document|xl/worksheets/sheet\d+)\.xml", path):
                location = member.filename
            require(not member.flag_bits & 1 and not member.comment, "UNINSPECTABLE_FORMAT")
            if "notesslides/" in path and path.endswith(".xml"):
                yield "SPEAKER_NOTES", location
            if "comment" in path or "/persons/" in path:
                yield "COMMENT", location
            if "revision" in path:
                yield "TRACKED_REVISION", location
            if any(token in path for token in ("embeddings/", "vbaproject", "activex/", "pivotcache/", "customdata/")):
                yield "EMBEDDED_DATA", location
            if "externallinks/" in path or path.endswith("connections.xml") or "/querytables/" in path:
                yield "EXTERNAL_REFERENCE", location
            if path.endswith((".xml", ".rels", ".vml")):
                xml = archive.read(member)
                if b"<!--" in xml:
                    yield "COMMENT", location
                root = fromstring(xml)
                if path.startswith("customxml/") and not (
                    (path == "customxml/item1.xml" and local(root.tag) == "Sources" and not len(root))
                    or (path == "customxml/itemprops1.xml" and local(root.tag) == "datastoreItem")
                    or (path == "customxml/_rels/item1.xml.rels" and local(root.tag) == "Relationships")
                ):
                    yield "EMBEDDED_DATA", location
                if path.startswith("customxml/") and "".join(root.itertext()).strip():
                    yield "EMBEDDED_DATA", location
                yield from inspect_xml(root, location)
            elif path == "ppt/printersettings/printersettings1.bin":
                require(digest(archive.read(member)) == PRINTER_DEFAULT, "UNINSPECTABLE_FORMAT")
            elif not path.endswith((".png", ".jpeg", ".jpg")):
                yield "UNINSPECTABLE_FORMAT", location


def scan(name, data):
    """Never echo comments, cell values, link targets or other private data."""
    findings = []
    try:
        with translate_failures("UNINSPECTABLE_FORMAT"):
            if name in SHAREABLE and name != FILES["diagram"]:
                for issue in office(data):
                    findings.append(issue)
                    if len(findings) >= 64:
                        break
            elif name == FILES["diagram"]:
                root = fromstring(data)
                require(root.tag == "mxfile" and root.find("diagram/mxGraphModel/root") is not None,
                        "UNINSPECTABLE_FORMAT")
                for i, node in enumerate(root.iter(), 1):
                    if "link" in node.attrib or "image=" in node.get("style", ""):
                        findings.append(("EXTERNAL_REFERENCE", f"element[{i}]"))
                    if node.get("visible") == "0" or node.get("collapsed") == "1":
                        findings.append(("HIDDEN_CONTENT", f"element[{i}]"))
                if b"<!--" in data:
                    findings.append(("COMMENT", "diagram"))
            elif name not in INTERNAL | MANAGEMENT:
                findings.append(("UNINSPECTABLE_FORMAT", "file"))
    except Problem:
        findings.append(("UNINSPECTABLE_FORMAT", "file"))
    return [{"code": code, "file": name, "path": path} for code, path in dict.fromkeys(findings)]


def inventory(s):
    """The approval covers all originals, the exact allowed subset and the recipients."""
    bundle = s["bundle"]
    grant = access(s) or {}
    review = s.get("review") or {}
    files = {}
    for name, checksum in bundle["hashes"].items():
        audience = (
            s["audience"] if name in SHAREABLE else
            "internal" if name in INTERNAL else
            "management" if name in MANAGEMENT else "unverified"
        )
        files[name] = {
            "audience": audience, "revision": bundle["rev"], "hash": checksum,
            "original": bundle["refs"][name], "review": review.get("ref"),
        }
    return {
        "audience": s["audience"], "recipients": s.get("recipients", []),
        "sharing": {
            "project": s["project_uid"], "purpose": s["purpose"], "policy": s["policy_ref"],
            "scope": s["brief"].get("scope", "internal"), "human_delivery_only": True,
            "sources": digest([s["sources"], s.get("imports"), s.get("knowledge")]),
            "grant": digest({key: grant.get(key) for key in (
                "issuer", "subject", "permissions", "groups", "handover_recipients",
            )}),
        },
        "files": files,
        "attachments": {k: v["hash"] for k, v in files.items() if v["audience"] == s["audience"]},
        "management": {"review": digest(review), "visual": digest(s.get("visual_qa"))},
    }


def manifest(w, s):
    require(s.get("bundle"), "NO_ARTIFACT")
    require(not source_holds(w, s), "SOURCE_UNVERIFIED")
    info = inventory(s)
    problems = []
    files = w.files(s["bundle"])
    for name, item in info["files"].items():
        if name not in files or digest(files[name]) != item["hash"]:
            problems.append({"code": "STALE_ARTIFACT", "file": name})
        if name in files:
            problems.extend(scan(name, files[name]))
    if not current(s) or s["bundle"]["rev"] != s["content_rev"]:
        problems.append({"code": "REVIEW_REQUIRED"})
    if s["audience"] == "customer":
        if not info["recipients"]:
            problems.append({"code": "RECIPIENT_REQUIRED"})
        grant = access(s) or {}
        if "handover_recipients" in grant:
            allowed = grant["handover_recipients"]
            if not isinstance(allowed, list) or not all(alias in allowed for alias in info["recipients"]):
                problems.append({"code": "RECIPIENT_DENIED"})
        if (
            info["sharing"]["scope"] != "customer"
            or any(i["scope"] != "customer" for i in s.get("imports", {}).values())
            or any(v["scope"] != "customer" for v in result(s)["rows"].values())
        ):
            problems.append({"code": "SCOPE_DENIED"})
    info["issues"] = problems
    return info


def exact_copy(w, package):
    """Check both the allowed files and the actual directory, including unexpected attachments."""
    try:
        path = w.root / package["directory"]
        return (
            not path.is_symlink()
            and set(os.listdir(path)) == set(package["hashes"])
            and {k: digest(v) for k, v in w.files(package).items()} == package["hashes"]
        )
    except (OSError, KeyError, Problem):
        return False


def valid_package(w, s):
    from .service import gate

    package = s.get("package") or {}
    if package.get("status") != "ready":
        return False
    try:
        gate(s, "handover")
        info = manifest(w, s)
        return (
            not info["issues"] and package.get("manifest") == info
            and package.get("hashes") == info["attachments"] and exact_copy(w, package)
        )
    except Problem:
        return False


def handover(args):
    from .service import request, verify

    w = Workspace(args.workspace)
    s = w.read()
    if args.recipient:
        recipients = sorted(args.recipient)
        require(
            len(recipients) == len(set(recipients)) <= 50
            and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", alias) for alias in recipients),
            "INVALID_RECIPIENT",
        )

        def assign(state, req):
            require(not source_holds(w, state), "SOURCE_UNVERIFIED")
            if state.get("recipients") != req["recipients"]:
                state["recipients"] = req["recipients"]
                state["confirmations"].pop("handover", None)
                state["package"] = None
            return {"recipients": recipients}, True

        w.transact(request(s, "handover.plan", recipients=recipients), assign)
        s = w.read()
    grant = access(s, "approve" if args.out else "read")
    info = manifest(w, s)
    info["issues"].extend(verify(w, s))
    ready = not info["issues"] and valid_package(w, s)
    if (s.get("package") or {}).get("status") == "ready" and not ready:
        info["issues"].append({"code": "PACKAGE_RECHECK_REQUIRED"})
    info.update(ready=ready, sent=False)
    require(grant == access(s, "approve" if args.out else "read"), "GRANT_CHANGED", status="denied")
    if args.out:
        require(ready, "PACKAGE_NOT_READY")
        draft = (
            "Local draft only. Confirm recipient identities and permissions before sending.\n"
            + "Recipients: " + ", ".join(info["recipients"]) + "\n"
            + "Please review the attached proposal materials.\n"
            + "\n".join("- " + name for name in sorted(info["attachments"])) + "\n"
        )
        write_output(w, s, args.out, {
            "delivery-draft.txt": draft.encode(),
            "checklist.json": encoded(dict(info, review=s["review"], visual=s.get("visual_qa"))),
        }, grant, "approve")
    return info
