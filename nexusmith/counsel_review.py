"""Versioned legal intake. This module never grants permission to act."""

import os
from datetime import date
from pathlib import Path

from .brief import digest, phrase, require
from .organization import read_authority, signed


def example():
    contract = {
        "version": "draft-1", "jurisdiction": "Fictional region",
        "scope": "Internal evaluation of synthetic order records",
        "clauses": {
            "retention": {"location": "2.1", "text": "Erase test copies after the pilot."},
            "rights": {"location": "3.1", "text": "Use of outputs is limited to internal evaluation."},
        },
    }
    questions = [
        {
            "id": "Q1@1", "clause": "retention", "source": "Draft schedule A, item 2",
            "fact": "The pilot uses nightly snapshots.", "concern": "An archive may survive closure.",
            "amendment": "Specify backup expiry and deletion evidence.",
            "question": "What deletion evidence must cover the backup tier?",
            "recipient": "Privacy counsel", "blocks": ["Enable parallel operation"],
        },
        {
            "id": "Q2@1", "clause": "rights", "source": "Draft licence, annex B",
            "fact": "The output includes a vendor diagram.", "concern": "Reuse may be restricted.",
            "amendment": "List the permitted distribution channels.",
            "question": "Can a pilot diagram be reused in the customer pack?",
            "recipient": "IP counsel", "blocks": ["Include the supplier diagram"],
        },
    ]
    return {"project": "synthetic-modernization", "fictional": True, "as_of": "2026-12-20",
            "versions": [contract], "requests": [
                {**q, "version": "draft-1", "requested": "2026-12-12"} for q in questions
            ], "responses": [], "preparation": ["Draft an internal inventory of backup locations"]}


def valid_texts(values):
    return isinstance(values, list) and all(phrase(item, 1000) for item in values)


def attested(data, response, request, original):
    if data["fictional"] or response["kind"] != "counsel" or not os.getenv("NEXUSMITH_AUTHORITY"):
        return False
    grant = signed(read_authority(Path(os.environ["NEXUSMITH_AUTHORITY"])))
    proof = digest([data["project"], original, request, response])
    return (
        grant.get("project_id") == data["project"] and "read" in grant["permissions"]
        and "counsel" in grant["permissions"] and grant["subject"] == response["respondent"]
        and grant.get("counsel_response") == proof
    )


def changes(versions, request):
    start = list(versions).index(request["version"])
    original = versions[request["version"]]
    clause = request["clause"]
    if not all((request["source"], original["scope"], original["jurisdiction"], original["clauses"].get(clause))):
        return "unknown scope"
    for rev in list(versions.values())[start + 1:]:
        if any(rev[k] != original[k] for k in ("jurisdiction", "scope")):
            return "contract scope changed"
        if rev["clauses"].get(clause) != original["clauses"][clause]:
            return "clause moved, edited or removed"
    return None


def analyze(data):
    as_of = date.fromisoformat(data["as_of"])
    require(type(data["fictional"]) is bool and phrase(data["project"]) and valid_texts(data["preparation"])
            and data["versions"] and data["requests"], "INVALID_INTAKE")
    versions = {}
    for v in data["versions"]:
        require(phrase(v["version"]) and v["version"] not in versions and isinstance(v["clauses"], dict)
                and all(v[key] is None or phrase(v[key], 2000) for key in ("jurisdiction", "scope")),
                "INVALID_CONTRACT")
        for key, clause in v["clauses"].items():
            require(phrase(key) and all(phrase(clause[k], 8000) for k in ("location", "text")),
                    "INVALID_CLAUSE")
        versions[v["version"]] = v
    current = next(reversed(versions))
    requests, active, latest = {}, {}, {}
    questions, history, decisions, findings = [], [], [], []
    for item in data["requests"]:
        ref = item["id"]
        base, sep, rev = ref.rpartition("@")
        require(phrase(base) and sep and rev == str(active.get(base, 0) + 1)
                and item["version"] in versions and date.fromisoformat(item["requested"]) <= as_of
                and (item["source"] is None or phrase(item["source"], 1000))
                and all(phrase(item[k], 4000) for k in ("clause", "fact", "concern", "amendment",
                                                        "question", "recipient"))
                and valid_texts(item["blocks"]) and item["blocks"], "INVALID_QUESTION")
        if base in active:
            prior = requests[f"{base}@{active[base]}"]
            require(list(versions).index(prior["version"]) <= list(versions).index(item["version"])
                    and date.fromisoformat(prior["requested"]) <= date.fromisoformat(item["requested"]),
                    "STALE_QUESTION")
        active[base] = int(rev)
        requests[ref] = item
        original = versions[item["version"]]
        clause = original["clauses"].get(item["clause"], {})
        questions.append([ref, item["version"], item["requested"], original["jurisdiction"],
                          original["scope"], item["clause"], clause.get("location"), clause.get("text"),
                          *(item[k] for k in ("source", "fact", "concern", "amendment", "question", "recipient"))])
    for answer in data["responses"]:
        ref = answer["request"]
        require(ref in requests and answer["kind"] in ("hypothesis", "counsel", "simulation")
                and all(phrase(answer[k], 4000) for k in ("respondent", "reference", "answer", "conditions"))
                and valid_texts(answer["open"]), "INVALID_RESPONSE")
        item = requests[ref]
        issued = date.fromisoformat(answer["answered"])
        require(date.fromisoformat(item["requested"]) <= issued <= as_of
                and issued <= date.fromisoformat(answer["expires"])
                and (ref not in latest or issued > date.fromisoformat(latest[ref][0]["answered"])),
                "INVALID_RESPONSE_DATE")
        confirmed = attested(data, answer, item, versions[item["version"]])
        label = "Attested response" if confirmed else "Unverified " + answer["kind"]
        latest[ref] = (answer, confirmed)
        history.append([ref, label, *(answer[k] for k in ("respondent", "answered", "expires", "answer",
                                                         "conditions", "reference", "open"))])
    pending = []
    for base, number in active.items():
        ref = f"{base}@{number}"
        item = requests[ref]
        answer, confirmed = latest.get(ref, (None, False))
        reason = changes(versions, item)
        if not reason:
            if not answer:
                reason = "awaiting counsel"
            elif as_of > date.fromisoformat(answer["expires"]):
                reason = "response expired"
            elif answer["open"]:
                reason = "unresolved questions"
            elif not confirmed:
                reason = "no attested response"
        if reason:
            findings.append(f"{ref}: {reason}")
            pending.extend(item["blocks"])
        decisions.append([ref, current, data["as_of"], reason or "Conditions require human sign-off",
                          item["blocks"], "No permission to proceed"])
    return {
        "status": "held" if pending else "ok",
        "summary": "Consultation only. Human review of each condition and decision remains mandatory.",
        "findings": findings, "pending_consultation": sorted(set(pending)), "authorized": False,
        "tables": [
            {"name": "Questions", "headers": ["Request", "Version", "Requested", "Jurisdiction",
             "Scope", "Clause", "Location", "Text", "Primary reference", "Fact", "Interpretation to test",
             "Proposed edit", "Question", "Recipient"], "rows": questions},
            {"name": "Answer history", "headers": ["Request", "Assurance", "Respondent", "Answered",
             "Valid through", "Response", "Conditions", "Reference", "Open points"], "rows": history},
            {"name": "Decisions", "headers": ["Request", "Current version", "As of", "Reason",
             "Dependent decisions", "Permission"], "rows": decisions},
            {"name": "Preparation", "headers": ["Work independent of responses"],
             "rows": [[x] for x in data["preparation"]]},
        ],
    }
