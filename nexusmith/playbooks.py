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


LIVE_ENTRY_ROLES = {"I01", "I03", "I04", "I05", "I06", "I07"}
LIVE_ENTRY = (
    "Separate offline or non-writing shadow tests from live operation. Before any live or dual-run "
    "side effect, require remediation and independent retry tests: exactly one effect per authorized "
    "operation, zero for ineligible requests. Require environment approval, a signed release and demonstrated rollback. "
    "Report only observed coverage. Finite tests cannot guarantee all failure paths. Require a design review, "
    "reconciliation and a stop condition for residual risk. Retirement checks cannot replace entry checks."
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

AUTHORITY = (
    "Identify the requester separately from the authorized decision maker. Leave decision rights "
    "unconfirmed without a grant. Label suggested owners and handoffs as proposals."
)
EFFECTS = (
    "Test zero effects for an ineligible request and one per authorized operation across retries. "
    "Check settlement and reversal receipts before inferring payouts or loss from duplicate records."
)
SETTLEMENT_SCOPE = (
    "A duplicate incident alone neither proves nor disproves once-only settlement. Leave the affected "
    "processing stage and record type unknown until the authorization, write and settlement IDs are linked."
)
DATA_REVIEW = {
    "D01": (
        "In the finding include a short maturity assessment and staged roadmap. Compare the current "
        "process, a single-store baseline and the proposal. Give one falsifiable proof of concept: "
        "lose the acknowledgement after an authorized write, retry and reconcile against settlement. "
        "State the owner and pass criterion for every stage. " + EFFECTS + " " + SAMPLE_SCOPE
    ),
    "D05": (
        "Distinguish a recorded duplicate from a confirmed duplicate settlement. Classify external "
        "financial effects as unverified without settlement receipts. Block rollout pending reconciliation "
        "without assuming either a loss or a product defect. " + SETTLEMENT_SCOPE
    ),
    "D10": (
        "For each product claim cite the supplied index locator and check date or mark the claim unverified. "
        "Name the requirement and acceptance test for each candidate component. "
        + SETTLEMENT_SCOPE + " " + SAMPLE_SCOPE
    ),
}
OUTCOME_CHECKS = {
    **DATA_REVIEW,
    "S06": (
        "Verify eligibility and authorization independently of the request ID. " + EFFECTS
        + " Include rejected and interrupted operations in the release tests. Unknown linkage is not evidence "
        "of a separate incident."
    ),
}
FOLLOW_UP = {
    "C01": AUTHORITY + " State who must verify authority before presenting the decision for approval.",
    "F01": (
        "Compare deployment options at the same peak load. Give a conditional capacity calculation, "
        "failure scenario, recovery tradeoff and the evidence that would reverse the choice."
        + CHARGE_SCOPE
    ),
    "F08": (
        "Compare managed and self-operated platforms. Show how release automation, on-call coverage "
        "and incident work affect staffing. Separate observed defects from proven financial loss."
    ),
    "I04": LIVE_ENTRY + (
        " For each maturity claim name the relevant versioned specification, publication, standard "
        "or implementation to check and the result that would contradict the claim."
    ),
    "I06": "Test retirement against unresolved dependencies, recovery and operating costs." + CHARGE_SCOPE,
    "I07": LIVE_ENTRY + " Assign buyer and supplier responsibilities at entry and exit. " + AUTHORITY,
    "Q01": EFFECTS + (
        " Compare the strongest competing course of action. Name the assumption it would overturn "
        "and the remaining independent blockers even if it succeeds."
    ),
    "Q02": EFFECTS + " Verify eligibility against the authorizing record before counting effects.",
    "U05": (
        "Propose a specific component and state transition. Define reusable typography, spacing and "
        "color tokens, a non-color error cue, keyboard focus and a test with an observable pass condition."
    ),
}

SOURCE_TRACE = (
    "Map each action to the supplied source ID, version, authority, owner, status and next check. "
    "Keep internal instructions out of the evidence. Do not issue a rollout verdict."
)
PRESENTATION = (
    "Place the decision and its strongest counterexample explicitly. Bind each claim to an editable "
    "element and source. Specify a reading-order, clipping and claim-to-source check."
)
MEASUREMENT = (
    "Verify the target unit, denominator and baseline independently. Missing timing evidence says "
    "nothing about the existence of a cost baseline. Label any proposed metric as provisional."
)
USER_EVIDENCE = (
    "Distinguish technical incidents from observed user friction. Without user evidence, label "
    "the interaction, actor and cause as hypotheses and propose an observation that could refute them."
)
DOMAIN_CHECKS = {
    "A01": "Rank use cases against a simpler process change. Show who takes over on failure and what training changes.",
    "A02": "Test a simpler baseline on independently selected cases. Specify a rejection threshold and evidence source.",
    "A03": "Compare two conditional hosting options under the same quality, load and failure tests.",
    "A04": "Compare one agent and delegation on matched inputs, error recovery, accuracy and total workload.",
    "A05": "Sketch chunking, indexing, memory isolation and a test for stale or unsupported citations.",
    "A06": EFFECTS + " Block a release on any discrepancy, including an effect on a rejected or abstained case.",
    "AD01": SOURCE_TRACE,
    "AD02": SOURCE_TRACE + " Inventory each original, its format, permitted use and missing versions.",
    "AD03": SOURCE_TRACE + " Separate requests from commitments. Supply a draft reply and flag unsent actions.",
    "AD04": SOURCE_TRACE + " Link the branch and commit to the build, checks and release artifact, or flag each gap.",
    "AD05": SOURCE_TRACE + " Mark dates tentative until backed by a recorded commitment.",
    "AD07": "Distinguish document revisions from operations and chargeable events.",
    "AD08": SOURCE_TRACE + " State the permitted tool, service, operation and scope for each request.",
    "AD09": "Document permitted retention and the observed outcome separately. Confirm acknowledgement status before inferring a cause.",
    "B02": "Propose a conditional offering, buyer, revenue unit and observable reason to reject the business model.",
    "B03": MEASUREMENT,
    "B05": MEASUREMENT + " Test whether the proposed industry analogy applies to this operation.",
    "B06": "Distinguish incidents from projected losses. Give a risk owner, early warning and mitigation test.",
    "C02": PRESENTATION + " Name the conclusion on the opening slide.",
    "C03": PRESENTATION + " Check the specific table cell or sentence against the underlying record.",
    "C04": PRESENTATION + " Test arrow direction and labels against the source process.",
    "C06": "Show the adverse evidence in a specific shot and caption. Plan transitions, narration and rights checks.",
    "D02": "Define identifiers and lineage for requests, operations and settlements. Verify their cardinalities.",
    "D04": "State which identifiers link observations to the denominator. Withhold the rate when the join is unknown.",
    "D05": "Compare plausible data platforms against a simpler baseline for freshness, ownership and consistency.",
    "D06": "Test a single relational store against distributed and non-relational options under the same failure.",
    "D07": "Trace one proposed event through capture, deduplication, replay and reconciliation. Compare a batch alternative.",
    "D11": "Test a candidate analytics integration and a simpler option on identical freshness and lineage needs.",
    "D12": "Trace authorization, transaction boundaries, compensation and a lost acknowledgement. " + EFFECTS,
    "D13": "Compare an indexed candidate with a simpler audit trail. Identify where each can and cannot establish authenticity.",
    "F03": "Outline conditional tenant, identity and management boundaries. Test one recovery assumption.",
    "F04": "Propose project isolation, connectivity and a measurable failure or recovery test.",
    "F05": "Propose tenancy and network boundaries. Check migration and reuse against actual asset and license records.",
    "F06": "Show conditional capacity and failover sizing with units and the measurements needed to verify it.",
    "F07": "Compare redundant paths under a link failure. Specify a provisional latency target and measurement method.",
    "F09": "Separate proposed service objectives from measured results and quantify the evidence needed for failover.",
    "F11": "Reconcile baseline and replacement costs over identical periods. Track missing rates and exit costs.",
    "I01": "Verify that incident evidence supports prioritization before assigning a rollout stage.",
    "I02": "Connect each architecture dependency to an owner and test the fallback before live processing.",
    "I03": LIVE_ENTRY + " Provide annual staffing and budget drivers, retirement criteria and a fallback trigger.",
    "I05": LIVE_ENTRY + " Define pilot exit, expansion and termination tests for each build or buy option.",
    "O01": "State the decision question and compare ranked alternatives on the same criteria. " + AUTHORITY,
    "Q03": EFFECTS + " Reconcile measured losses separately from downside scenarios.",
    "Q04": "Bind each apparent discrepancy to the exact element and source, or mark unavailable artifacts uninspected.",
    "R01": "Seek evidence that could disprove the claim. Separate a possible expense from an incurred expense.",
    "R02": "Specify how originals, extracted text, summaries, versions and retrieval indexes remain linked.",
    "R03": "Identify the exact claim, location, confidence, invalidation scope and a source that could contradict it.",
    "S03": AUTHORITY + " Trace the proposed permission boundary and evidence of effective access.",
    "S04": "Separate a recorded integrity incident from financial impact. Reconcile it with authorization evidence.",
    "S06": "Identify the build and independent release evidence required before enabling any live effects.",
    "S07": "Specify the permitted data flow and an audit record that would establish isolation.",
    "T05": "Declare each uncertain model input and test both boundary cases.",
    "U02": USER_EVIDENCE + " Map proposed handoffs and measurable recovery conditions.",
    "U03": USER_EVIDENCE + " Compare the primary task and recovery path.",
    "U06": USER_EVIDENCE + " Include a keyboard and screen-reader recovery test with success criteria.",
    "U07": USER_EVIDENCE + " Provide an editable example with states, transitions and an observable usability test.",
    "U05": USER_EVIDENCE,
}
PRICE_CHECKS = {
    "Q01", "A02", "AD07", "D07", "F06", "F09", "F11", "R01", "T05", "U02", "U03",
}
BUNDLED_COSTS = CHARGE_SCOPE.strip() + (
    " Verify which costs are bundled in a success price before declaring any cost excluded."
)
# Each entry preserves the order of the separately evaluated prompt revisions.
EVIDENCE_REVISIONS = {
    "B07": (
        "Keep intake volume distinct from completed work when assessing a proposed commitment.",
        SAMPLE_SCOPE + CHARGE_SCOPE,
    ),
    "D01": (
        "A missing baseline does not establish that no individual measurements exist.",
        (
            "Keep the finding under 3,000 characters. Use one concise line per stage with its "
            "owner and pass criterion. Put evidence requests in the missing field."
        ),
        (
            "Check the evidence for each metric separately. If only a time baseline is missing, "
            "leave the measurement status of other metrics open."
        ),
        (
            "Apply the same gates to each alternative independently. A failed alternative cannot "
            "disqualify another unless the failed prerequisite is shared. Retain a no-go outcome."
        ),
    ),
    "D03": (
        BUNDLED_COSTS,
        "Separate arrivals from completions. Cite only the source that supports each quantity.",
    ),
    "D08": (
        (
            "Separate omissions in the supplied excerpt from defects in the full proposal. "
            "Ask for the record owner and authoritative writer if the excerpt does not identify them."
        ),
        SAMPLE_SCOPE,
        EFFECTS + " Reconcile the effect count against the authorization for each request.",
    ),
    "AD06": (SAMPLE_SCOPE + " Request the record that links each incident to a particular test case.",),
    **dict.fromkeys(("A01", "F04", "F05"), (BUNDLED_COSTS,)),
}

UNVERIFIED = (
    "Separate a failed check from a check whose result is absent. Describe what the supplied "
    "record leaves open, including any testing or observations that may exist elsewhere."
)
INCIDENT_LINK = (
    "Require a record linking incidents to the evaluated population before attributing them to "
    "a test, dividing by its sample size or drawing conclusions about users."
)
PRICE_SCOPE = (
    "Distinguish the priced outcome from the chargeable event. An eventual success can involve "
    "multiple attempts. Verify bundled work, separate charges and minimums before assuming "
    "any item is excluded, unpaid or free at zero successes."
)
SOURCE_LIMITS = {
    "AD03": "Record a request, an accepted commitment and a grant of authority separately. Cite each status.",
    "A05": UNVERIFIED,
    "B06": UNVERIFIED + " " + PRICE_SCOPE,
    "D08": PRICE_SCOPE + " Verify incident authorization separately from the intended acceptance test.",
    "D09": PRICE_SCOPE,
    "D11": "Rate the proposed capability itself. Knowing the workload does not prove it fits. " + INCIDENT_LINK,
    "D13": PRICE_SCOPE,
    "F10": INCIDENT_LINK + " " + PRICE_SCOPE + " Verify allocation rules with the owner.",
    "I01": "Specify the required outcome first. Test simpler alternatives before calling a proposed technology necessary.",
    "Q02": (
        "Verify decision authority separately from sponsorship. Distinguish a requested target from "
        "an approved threshold. Confirm the metric, comparator and boundary before testing it."
    ),
    "Q03": PRICE_SCOPE,
    "S01": INCIDENT_LINK + " " + SETTLEMENT_SCOPE + " Describe financial exposure separately from realized loss.",
    "S04": PRICE_SCOPE,
    "S05": INCIDENT_LINK,
    "U04": INCIDENT_LINK + " " + UNVERIFIED,
    "U06": UNVERIFIED,
    "U07": PRICE_SCOPE,
}

ACCEPTANCE_CHECKS = {
    "A06": (
        "Map each acceptance criterion to its own result, tested revision and source. A green build "
        "only establishes the build outcome. Mark any missing functional or rollback result unverified."
    ),
    "S06": (
        "Match the tested revision and test scope to each release criterion. A green build alone "
        "cannot establish acceptance. Require evidence of isolation before any shadow run."
    ),
    "I03": (
        "Before scheduling a shadow run, verify isolation of live writes, dispatch and notifications "
        "separately. Require blocked routes and observed event counts for this revision. Missing logs "
        "do not establish zero impact. Name the owner, stop rule and fallback for an unexpected effect."
    ),
}

# A guide revision identifies the complete prompt, including the roster check.
EVIDENCE_BOUNDARIES = {
    "A05": (
        "Tie each retrieval design choice to a cited constraint. Specify chunk boundaries and version "
        "links, retrieval and embedding choices, and whether graph traversal adds value over a simpler "
        "index. State what would justify those choices, how permissions apply and what test would "
        "stop deployment. Label proposed thresholds separately from approved ones."
    ),
    "D09": (
        "Classify only explicit product requirements against the named edition and version. Report "
        "build observations, missing measurements and governance decisions separately. If the product "
        "or terms are unspecified, identify the licensing and fit evidence needed for each alternative. "
        "Give a scenario that reverses the preferred option and a test that distinguishes the two."
    ),
    "S04": (
        "List observed participants separately from owners with proven authority. Trace a disputed "
        "effect to the original request, authorization, actor and audit events before attributing a "
        "cause. Label hypothetical sequences explicitly and keep unobserved outcomes out of the facts."
    ),
}

TEST_SCOPE = {
    "D09": (
        "Keep a separate observation list. Never put a build, packaging or demonstration in the "
        "fit table unless that exact result is required. Do not attach a sample size, version or "
        "population to a test merely because it appears nearby. For each option, sketch the proposed "
        "authoritative write and failure behavior even if compatibility remains unknown."
    ),
}

DECISION_RIGHTS = {
    "D09": (
        "Apply the same evidence standard to the existing system and every alternative. Missing "
        "test records mean the outcome is unknown, not that testing never occurred. A requested "
        "date or job title does not establish decision authority. Cite a delegation or identify the "
        "decision owner as unconfirmed, and mark any suggested responsibility as a proposal."
    ),
}

RECORD_SCOPE = {
    "R03": (
        "Trace a missing vote separately from the approval status. Verify who holds authority, "
        "whether that vote is necessary and whether an alternative authorization exists."
    ),
    "U06": (
        "A successful build alone establishes neither inclusion nor exclusion of accessibility "
        "checks. Ask for the test inventory and results by task and assistive technology."
    ),
}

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
    # The priority pilot and the broader revision used distinct prompts.
    version = REVISIONS.get(role, 1)
    if role in FOLLOW_UP:
        version += 1
    if role in DOMAIN_CHECKS or role in PRICE_CHECKS:
        version += 1
    if role in LIVE_ENTRY_ROLES or role in OUTCOME_CHECKS:
        version += 1
    # A second review tightened the data roles after their initial pilot.
    if role in DATA_REVIEW:
        version += 1
    revisions = EVIDENCE_REVISIONS.get(role, ())
    version += len(revisions)
    if role in SOURCE_LIMITS:
        version += 1
    if role in ACCEPTANCE_CHECKS:
        version += 1
    refinements = [
        group[role]
        for group in (EVIDENCE_BOUNDARIES, TEST_SCOPE, DECISION_RIGHTS, RECORD_SCOPE)
        if role in group
    ]
    version += len(refinements)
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
    if role in FOLLOW_UP:
        guide["procedure"] += " " + FOLLOW_UP[role]
    if role in DOMAIN_CHECKS:
        guide["procedure"] += " " + DOMAIN_CHECKS[role]
    if role in OUTCOME_CHECKS:
        guide["procedure"] += " " + OUTCOME_CHECKS[role]
    for revision in revisions:
        guide["procedure"] += " " + revision
    if role in SOURCE_LIMITS:
        guide["procedure"] += " " + SOURCE_LIMITS[role]
    if role in ACCEPTANCE_CHECKS:
        guide["procedure"] += " " + ACCEPTANCE_CHECKS[role]
    for instruction in refinements:
        guide["procedure"] += " " + instruction
    if role in PRICE_CHECKS:
        guide["check"] += CHARGE_SCOPE
    if (role in FOLLOW_UP or role in DOMAIN_CHECKS) and SAMPLE_SCOPE not in guide["procedure"]:
        guide["check"] += " " + SAMPLE_SCOPE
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
