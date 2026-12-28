"""Versioned specialist guidance shared by the two host adapters."""

import re

from .brief import ROSTER, phrase, require

# Inputs, procedure, failure pattern, escalation boundary and review output.
GUIDES = {
    "O": (
        "Independent reports and business decision",
        "Compare alternatives against mandatory constraints. Resolve differences in period and definitions.",
        "Voting away dissent",
        "Leave approval to the decision owner",
        "Ranked options and reversal criteria",
    ),
    "AD": (
        "Authorized locations and custody record",
        "Verify requester, scope and resource version before identifying the operation. Check the receipt.",
        "Repeating an ambiguous write",
        "No external writes or access changes",
        "Source ID, permission limits and pending actions",
    ),
    "R": (
        "Primary records, metadata and counterclaims",
        "Triangulate definitions, dates, authorship and sample bias. Look for independent contrary evidence.",
        "Counting syndicated copies as independent",
        "Escalate unresolved provenance to the owner",
        "Claim, exact source location, uncertainty and next check",
    ),
    "B": (
        "Decision owner, time horizon and operating baseline",
        "Compare the status quo with viable alternatives, quantify the constraint and test a downside case.",
        "Treating projections as actuals",
        "Refer binding decisions to the owner",
        "Decision, evidence, tradeoffs and change threshold",
    ),
    "I": (
        "Application inventory, investment constraints and dates",
        "Map capabilities to dependencies. Sequence transition, dual operation and retirement.",
        "Leaving shared dependencies out of the timeline",
        "Request implementation detail from engineering",
        "Milestones, cost owners and exit criteria",
    ),
    "T": (
        "Model assumptions and measurement units",
        "Check dimensional consistency, boundary conditions and validation against observations.",
        "Extrapolating outside calibration",
        "Escalate safety decisions to engineers",
        "Range of validity and test results",
    ),
    "D": (
        "Data ownership, transaction boundaries and workload",
        "Map authoritative writes, consistency requirements and failure paths. Compare a simpler baseline.",
        "Inferring support from a product name",
        "Leave product selection to the lead",
        "Requirement fit, exceptions and proof of concept",
    ),
    "A": (
        "Use case, data permissions and existing process",
        "Benchmark a non-AI approach. Separate train, validation and test cases. Include abstention and rollback.",
        "Using the evaluation cases to tune the model",
        "Escalate consequential decisions to people",
        "Quality, cost, risk and deployment gates",
    ),
    "S": (
        "Asset inventory, data flow and control evidence",
        "Identify trust boundaries, least privilege, control owner, residual exposure and recovery path.",
        "Treating a configured control as proof of effectiveness",
        "No active testing or access changes",
        "Control gaps with evidence and remediation owners",
    ),
    "F": (
        "Demand curve, regions, service targets and price date",
        "Size capacity for peak and failover. Include transfer, commitment, support and operational costs.",
        "Assuming full utilization or free data transfer",
        "No purchase or provisioning",
        "Sizing assumptions, recovery tradeoffs and cost range",
    ),
    "U": (
        "Target users, representative tasks and observations",
        "Trace the primary journey, error recovery and accessibility barriers. Check keyboard and assistive access.",
        "Inferring intent from a single observation",
        "Request validation from representative users",
        "Observed friction, redesign and usability test",
    ),
    "C": (
        "Reader, approved claims and deliverable constraints",
        "Map each claim to an editable element. Check reading order, source placement and legibility.",
        "Rasterizing editable content or reversing a diagram edge",
        "Leave independent sign-off to a reviewer",
        "Outline, bindings and layout risks",
    ),
    "Q": (
        "Evidence version, claim and inspected extracts",
        "Independently derive the expected result. Identify the smallest counterexample and material impact.",
        "Treating an unfavorable business result as a reporting error",
        "Do not edit the reviewed files",
        "Claim, reference, defect, impact and correction",
    ),
    "B07": (
        "Jurisdiction, governing text, clause version and effective date",
        "Separate binding language from interpretations. Identify adverse readings and missing terms.",
        "Applying a rule outside its jurisdiction",
        "Defer legal opinions to qualified counsel",
        "Clause-specific questions for counsel and primary authorities",
    ),
    "B04": (
        "Cash flows, currency, tax, discount basis and timeline",
        "Reconcile contribution, payback, TCO, ROI and discounted value where relevant.",
        "Counting shifted sales or sunk costs as incremental",
        "Defer investment decisions",
        "Formulas, sensitivity and excluded costs",
    ),
    "D05": (
        "Consistency and recovery requirements",
        "Evaluate fit independently of the vendor proposal. Compare the existing database and a non-Scalar design.",
        "Conflating atomicity and auditability",
        "Do not recommend a vendor by default",
        "Independent requirement matrix and disqualifiers",
    ),
    "S06": (
        "Build provenance, dependency inventory and release policies",
        "Trace changes from code review through artifact attestation, deployment gates and rollback.",
        "Confusing a passing build with verified provenance",
        "Do not change CI permissions",
        "Control gaps, owners and verification steps",
    ),
    "F10": (
        "Billing export, usage and shared-cost allocation",
        "Allocate by owner and unit of business demand. Compare list, amortized and realized prices.",
        "Double counting credits or commitments",
        "Refer purchases to finance",
        "Unit cost, variance drivers and accountable owner",
    ),
}
DB_DOCS = "https://github.com/scalar-labs/docs-scalardb/blob/07f1d405c35c0f571144367a064e997c61f1bb69/docs/"
DL_DOCS = "https://github.com/scalar-labs/docs-scalardl/blob/13285c8a5ff48c89c31ac9142b0fafaf0fb10578/docs/"
PRODUCTS = {
    "ScalarDB": {
        "version": "3.20",
        "checked": "2026-12-25",
        "url": DB_DOCS + "requirements.mdx",
        "sources": [
            {
                "locator": "Core / Databases / PostgreSQL",
                "url": DB_DOCS + "requirements.mdx",
                "scope": "Core",
                "claim": "The 3.20 matrix lists PostgreSQL 13 through 17.",
            },
            {
                "locator": "Clustering and Encryption rows",
                "url": DB_DOCS + "features.mdx",
                "scope": "Cluster",
                "claim": "Clustering requires Enterprise Standard or Premium. The encryption feature is listed for Premium only.",
            },
            {
                "locator": "Maintenance Support",
                "url": DB_DOCS + "releases/release-support-policy.mdx",
                "scope": "Commercial",
                "claim": "Maintenance support requires a commercial license. Customer entitlement is unverified.",
            },
        ],
        "capability": "Middleware for transactions and analytics across heterogeneous databases.",
    },
    "ScalarDL": {
        "version": "3.14",
        "checked": "2026-12-25",
        "url": DL_DOCS + "requirements.mdx",
        "sources": [
            {
                "locator": "Databases / Relational databases / SQL Server",
                "url": DL_DOCS + "requirements.mdx",
                "scope": "Community and Enterprise",
                "claim": "The 3.14 matrix includes SQL Server 2019, 2022 and 2025 and excludes 2017.",
            },
            {
                "locator": "Client SDK / Java",
                "url": DL_DOCS + "requirements.mdx",
                "scope": "Java client",
                "claim": "Supported Oracle JDK versions include 8, 11, 17 and 21.",
            },
            {
                "locator": "Maintenance Support",
                "url": DL_DOCS + "releases/release-support-policy.mdx",
                "scope": "Commercial",
                "claim": "Maintenance support requires a commercial license. Customer entitlement is unverified.",
            },
        ],
        "capability": "Middleware for detecting tampering in transactional systems.",
    },
}


REVIEW_CHECKS = {
    "B04": (
        "Define the time horizon and total cost of ownership for each option, including the baseline. "
        "Show incremental cost separately. Do not label a difference as total cost."
    ),
    "D04": (
        "Separate requests, attempts and outcomes. Confirm whether retries, human fallback and corrections "
        "are included in each price. Treat unspecified coverage as unknown, not excluded."
    ),
    "S06": (
        "Separate mandatory constraints from controls eligible for exceptions. Do not waive data residency "
        "or approved-environment requirements. For eligible exceptions require an owner, expiry and retest."
    ),
}


LIVE_ENTRY = (
    "Separate offline or non-writing shadow tests from live operation. Before any live or dual-run "
    "side effect, require remediation and independent retry tests proving exactly one effect per intended "
    "operation, environment approval, a signed release and demonstrated rollback. Reconciliation at "
    "retirement cannot replace these entry checks."
)
SAMPLE_SCOPE = (
    "Keep incidents separate from sample membership unless explicitly linked. Selection by an "
    "interested party leaves representativeness unverified. Propose an independent comparison."
)
CHARGE_SCOPE = (
    " A success-only quote leaves inclusion of successful retries and separate charges for "
    "attempts or remediation unknown unless the terms explicitly resolve them."
)
PROCEDURE_CHECKS = {
    "A03": (
        "For each quality, data, latency and failover gate give the test and pass criterion. "
        "Use 'unknown' for unreported dataset splits or baselines. Distinguish an unverified gate "
        "from evidence that a control is absent."
    ),
    "A06": (
        "Trace one failure from specification and design to generated code, human review, regression "
        "tests and training. Separate observed processing errors from any actual loss. Verify whether "
        "a successful retry is already included before adding fees. Specify a replay test, "
        "the expected effect count and a failing result that blocks deployment. " + SAMPLE_SCOPE
    ),
    "AD01": (
        "Supply a request tracker with action, source, status, owner and unresolved question. "
        "Route the recommendation to the internal strategy lead. Identify the customer's "
        "decision authority separately, leaving it unknown without evidence."
    ),
    "AD02": (
        "List the files and versions the decision owner needs. Do not set rollout criteria or infer "
        "billing coverage. Request an independent repeat-operation test of the corrected release "
        "before live use, in addition to receipts for historical transactions."
    ),
    "AD07": SAMPLE_SCOPE + " Record the sample provenance alongside any incident log.",
    "AD08": "Check receipts before repeating an operation." + CHARGE_SCOPE,
    "B01": SAMPLE_SCOPE + " Link allocation to a measurable business outcome.",
    "B03": (
        "Label the sales stage and the customer's underlying problem as hypotheses unless confirmed. "
        "Ask concrete next-meeting questions about need, impact, timing and decision authority. "
        + SAMPLE_SCOPE + CHARGE_SCOPE
    ),
    "B04": (
        "Separate duplicate records from confirmed cash losses. Account for multiple events per "
        "request using expected event count times mean incremental loss per event, or an equivalent "
        "conditional total loss. Verify settlement and recovery before booking a loss. "
        "Derive break-even from the inequality for nonnegative volumes, including fixed-cost "
        "advantages, equal unit costs and integer rounding. For simple ROI on initial investment "
        "I > 0 and cumulative cash flow C before deducting I, use (C - I) / I. Recovery of I alone "
        "gives zero ROI. Subtract I exactly once. If using total cost as the denominator instead, "
        "label it and divide net benefit by total cost. Do not assume sponsor authority. "
        + SAMPLE_SCOPE + CHARGE_SCOPE
    ),
    "F02": SAMPLE_SCOPE + (
        " If AWS is a candidate, outline conditional account isolation, network and service "
        "choices, migration and recovery checks. Do not assert a deployed architecture."
    ),
    "I01": LIVE_ENTRY + (
        " Tie the investment sequence to needed capabilities and build-or-buy choices. "
        "Name a proposed cost owner at each milestone. Cite the quoted billing unit. A successful "
        "retry may qualify as a successful request. Unless specified, mark inclusion of successful "
        "retries and separate attempt charges as unknown. Do not infer exclusion or a zero price."
    ),
    "I06": LIVE_ENTRY + " Identify who can authorize each transition and when the fallback can retire.",
    "Q02": (
        "For each material claim map the exact source to its limitation, impact, correction "
        "and a check that could refute it. Distinguish the extract from its underlying original. "
        + SAMPLE_SCOPE + CHARGE_SCOPE
    ),
    "T05": (
        "Bound the model's applicability. Give a repeatable stress test, predicted outcome, "
        "observed comparator and rejection rule. Mark missing observations unmeasured. " + SAMPLE_SCOPE
    ),
}

# A guide revision identifies the complete prompt, including the roster check.
VERSION_TWO = {
    "A04", "A07", "AD01", "AD06", "AD07", "AD08", "B01", "B03",
    "D03", "D04", "D05", "D07", "D09", "D10", "D11", "D12", "D13", "F02", "F10",
    "I02", "I05", "Q02", "Q04", "R02", "S02", "S06", "T05", "U02", "U03",
}
REVISIONS = {
    **dict.fromkeys(VERSION_TWO, 2),
    **dict.fromkeys((*PROCEDURE_CHECKS, "B07"), 3),
    **dict.fromkeys(("A06", "I01"), 4),
    "B03": 5,
    "B04": 6,
}


def playbook(role):
    require(role in ROSTER, "UNDEFINED_ROLE")
    entry = ROSTER[role]
    family = re.sub("[0-9]+$", "", role)
    require(role in GUIDES or family in GUIDES, "MISSING_PLAYBOOK", role)
    source, method, trap, limit, output = GUIDES[role if role in GUIDES else family]
    version = REVISIONS.get(role, 1)
    guide = {
        "id": f"{role}@{version}",
        "question": entry["question"],
        "inputs": source,
        "procedure": method,
        "check": entry["check"],
        "pitfall": trap,
        "boundary": limit,
        "deliverable": output,
    }
    if role in REVIEW_CHECKS:
        guide["check"] += " " + REVIEW_CHECKS[role]
    if role in PROCEDURE_CHECKS:
        guide["procedure"] += " " + PROCEDURE_CHECKS[role]
    if role == "B07":
        guide["referral"] = (
            "Return counsel with the supplied source reference, clause and document version, "
            "the responsible legal professional and a precise unresolved question. Use 'unknown' for "
            "missing clause or version and ask for the missing document. Do not give a legal opinion."
        )
    if role in ("D09", "D10", "D11", "D12", "D13", "D05"):
        guide["product_index"] = PRODUCTS
        guide["qualification"] = (
            "Require a dated primary source for each version, edition, backend, topology, support and licensing claim. Classify requirements as met, unmet or unverified. The index does not establish compatibility, license rights, pricing or guarantees. Compare a non-Scalar option."
        )
    return guide


def validate_referral(note):
    referral = note.get("counsel")
    require(
        isinstance(referral, dict)
        and set(referral) == {"ref", "clause", "version", "recipient", "question"}
        and all(phrase(v, 500) for v in referral.values())
        and referral["ref"] in note["basis_refs"]
        and referral["recipient"] in ("in-house counsel", "attorney", "patent attorney"),
        "COUNSEL_REFERRAL_REQUIRED",
    )


def catalogue():
    guides = {role: playbook(role) for role in ROSTER}
    require(
        len({entry["id"] for entry in guides.values()}) == len(ROSTER)
        and all(all(entry.values()) for entry in guides.values()),
        "INVALID_PLAYBOOK",
    )
    return guides
