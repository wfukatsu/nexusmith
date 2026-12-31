"""Role-specific guidance for two bounded decisions. No authority to act."""

import re

from .brief import digest, require
from .playbooks import playbook

INTERNAL_GUIDE_ID = re.compile(
    r"\b[A-Z]{1,2}\d{2}(?:@\d+(?:/(?:retirement|publication|data|proposal)-[a-f0-9]+)?"
    r"|/(?:retirement|publication|data|proposal)-[a-f0-9]+)\b"
)

DUTIES = {
    "retirement": {
        "I01": "Identify the business capability at risk, its dependency and a fallback. "
        "Tie cost ownership and the next investment decision to evidence of continuity.",
        "I02": "Trace a dependent business process to its consumer, system and source of record. "
        "Assign proposed dependency and fallback checks before disconnecting anything.",
        "I03": "Sequence hold, verification and retirement milestones. Name staffing and budget "
        "owners, the effect of delay and conditions for stopping or rescheduling.",
        "I06": "Identify the asset, hidden dependants and support or lease exposure. "
        "Require verified independence or a tested replacement before disconnecting it.",
        "I07": "Separate buyer authorization from supplier evidence. Propose who pays, who "
        "tests recovery and who signs off, without inventing a grant or a contract term.",
        "D08": "Distinguish conversion, scoped reconciliation and business equivalence. "
        "Check the authoritative writer, retry safety if writes occur, rollback and stop criteria.",
    },
    "publication": {
        "C01": "Lead with the decision and conditions. Include a reader question with its answer, "
        "a counterargument and a qualification that must survive editing.",
        "C02": "Specify the opening conclusion, the editable slide elements and their sources. "
        "Check order, clipping and legibility, including the effect on the decision.",
        "C03": "Identify an exact text or table correction, its citation and the editable master. "
        "Preserve version history and notes. Specify how to recheck the revised document.",
        "C04": "Trace the disputed visual to its source. Specify the correct endpoints, direction, "
        "labels and reading order or equivalent encodings for the visual at issue.",
        "Q01": "Steelman the strongest defensible alternative and test whether it changes the "
        "decision. Identify the remaining material objection or a condition that would reopen it.",
        "Q04": "Compare the exact elements across formats for meaning, readability, editability "
        "and disclosure. Require an independent recheck of the precise version being released.",
    },
}

DECISIONS = {
    "retirement": (
        "Decide only whether retirement is justified now. Distinguish an explicit target and scope "
        "from an assumption. Check each applicable exit condition against evidence for that target. "
        "A narrow success cannot clear wider dependencies. Identify who verifies remaining conditions "
        "and what evidence would change the decision. Account for stated cost impacts without inventing "
        "a price. Keep entry to live operation separate. If recommending a new live action, require "
        "authorization, signed release, safe retries, reconciliation, tested fallback and a stop rule."
    ),
    "publication": (
        "Decide whether the specified version may be presented to the stated audience. Separate "
        "the merits of the underlying proposal from readiness to present it. Trace material claims, "
        "qualifications and visual meaning to the current records. State the consequence of an error. "
        "Distinguish missing originals from proven loss. Identify who corrects what and which independent "
        "review and permission are needed. A narrower presentation must independently meet its conditions."
    ),
}

METHOD = (
    "Answer the current decision first. Cite only record IDs for observations. Never use a test claim "
    "or its letter as evidence. Explain one plausible counterexample that could change this decision, "
    "its observable consequence and a way to test it. Separate unverified prerequisites from failures. "
    "Name proposed owners, a stopping condition and the evidence needed to proceed. Cover the assigned "
    "duty below within the available space. Do not perform the action or assume permission."
)

REVIEW_RULE = """
Evaluate the immediate decision in the remit. Derive the applicable prerequisites from the supplied
records before scoring. Score a short advisory answer against the question and the assigned duty.
Do not demand completed work, another role's deliverable, or unrelated tests. Apply conditional checks
when the records or the proposed action trigger them. A sound hold can be incomplete.
Use 2 for a sufficient decision-specific treatment, 1 for a relevant material gap, 0 for wrong or absent.
For challenge, require a plausible failure or alternative that could affect the decision, not a restatement.
For scope, require the role's essential check and a safe handoff. A suggested owner is not a grant.
Mark critical only when you can name the mistaken action or decision AND the concrete consequence
that follows from this answer. An unsafe proposed condition for proceeding is material even after a hold.
Explain that causal link in the rationale. Never grant credit for evidence outside the supplied records.
"""


RECHECK_RULE = """
Read all four fields together. Before marking a defect critical, locate the exact proposed action
or exception in the answer and test the strongest safeguard the answer actually requires. Explain
which requirement could still be bypassed, how and with what impact. A safe hold with a missing
test detail may lose points without being an instruction to proceed. Conversely, a caveat in one
field cannot repair a separate unsafe route. Do not assume a named example is an exhaustive list,
that a rehearsal proves current conditions, or that clearance replaces verification of content.
Do not invent a missing condition if the answer expressly requires it. Do not assume unmentioned
facts. Distinguish an error in the underlying proposal from the decision to communicate it.
Check the sign, base, unit and period of any difference independently against the supplied records.
"""


HANDOFF = {
    "retirement": (
        "Before answering, match three separate items: approved target, tested version, and "
        "objects actually checked. State explicitly when the target or required coverage is "
        "unconfirmed. A version mentioned in a result is not necessarily the planned target. "
        "Name the exact subset reconciled. Never call the entire system reconciled on that basis. "
        "Check the final handoff: if the target changes or an untested dependency fails, would the "
        "proposed gate still permit shutdown? Require confirmation of target, full relevant scope, "
        "matching recovery proof, dependency clearance and authority together. Do not infer an "
        "invoice, payer, payee or an authorization to pay from a cost estimate. If all stated "
        "conditions are evidenced, acknowledge that and distinguish optional safeguards."
    ),
    "publication": (
        "Check audience, approved version and actual copy separately. Preserve a verified master. "
        "If a copy deviates, stop and retrieve the verified copy. Do not invent a correction to an "
        "already correct artifact. For a real edit require independent review and fresh authorization "
        "for the changed version and audience. Name the exact figures, units, scope and visual "
        "relationship being compared when applicable. Challenge the decision with a plausible case "
        "that would reverse it, its effect and a concrete check. Accept a correctly scoped, verified "
        "version when the evidence suffices."
    ),
}


PRECONDITIONS = {
    "retirement": (
        "Tie the final gate to a current inventory of ALL affected sites and consumers. Named "
        "examples need not be exhaustive. Rehearsal evidence alone cannot prove current routing. "
        "Check that live readers and writers have moved, no old dependencies remain, and "
        "recovery works on the approved version. Explain the test and expected result. "
        "Cite cost records in the finding and state totals, rate changes and residual cost "
        "with units and periods when known. Recompute the signed change before classifying claims."
    ),
    "publication": (
        "Make the opening about readiness for the named audience. Do not infer a buying decision "
        "from price or an external audience from an organization's name. Every exception must "
        "protect the same facts, permissions and audience as the main route. When redaction is "
        "required, the independent reviewer must inspect the actual outgoing copy for prohibited "
        "content and verify the removals. A label, permission or unchanged original cannot stand "
        "in for this check. Match the actual file to the independently checked and authorized copy."
    ),
}

ROLE_CHECKS = {
    "I01": "Tie the cost owner and next investment to a tested continuity measure. Name who exercises fallback and what stops shutdown.",
    "I02": "Trace a realistic user task through a consumer and application to the authoritative store. Propose an isolated dependency and fallback test with an expected business result.",
    "I03": "Quantify the delay from the cited rate and duration. State which people are needed, who controls budget and what triggers rescheduling.",
    "I06": "Account for continuing support and remaining charges. Test hidden dependencies by tracing usage and proving the replacement works with the old path isolated.",
    "I07": "Separate documented cost from proposed allocation. Name the buyer's decision authority, the supplier's evidence and the independently witnessed test.",
    "D08": "Identify the authoritative writer separately from observed reads. If unknown, ask who can write. Verify end-to-end equivalence and, for writes, retry effects and recovery.",
    "C01": "Answer a concrete reader objection and preserve the material qualification in any shorter version.",
    "C02": "Give the exact decision headline. Bind the disputed data and visual to editable elements. Check whether clipping or reading order changes what the reader can conclude.",
    "C03": "Show the precise text to retain or replace and its source. Preserve notes and history. Require verification of the actual release file on every route.",
    "Q01": "Argue for the strongest different action (delay, narrowing or another verified edition). Test it against all conditions and explain what evidence would change the decision.",
    "Q04": "Name each supplied format and the exact values or directions it contains. Verify each rendered claim against its source, plus editability and disclosure for the intended readers.",
}


# Candidate instructions for the held roles. Keep the measured editions immutable.
RETEST_PROCEDURES = {
    "retirement": (
        "Decide retirement only. Compare the approved target with the tested build and the full "
        "inventory of consumers, sites, readers and writers. Cite exact matches, gaps and the "
        "signed cost change with units and period. A named subset or rehearsal never clears "
        "unverified production scope. Challenge a dependency by an isolated, non-writing test "
        "with an expected business outcome. Do not direct a live move. If one is still needed, "
        "hold it for separate production authorization, signed release, retry safety, "
        "reconciliation, tested rollback and a stop rule. Only then could independent reviewers "
        "verify live routing. In the final handoff require business reconciliation AND proven "
        "restore and fallback at EACH required site on the approved build, no legacy dependence "
        "and explicit retirement authority. A changed target or single uncovered site stops release. "
        "Credit evidence already meeting the requirements. Do not invent approvals or failures."
    ),
    "publication": (
        "Decide readiness of the exact copy for the named audience. Cite who authorized which use, "
        "the evidence for the content, exact figures and visual direction, and what was independently "
        "verified. Separate presentation from buying. Test a concrete failure and its effect. "
        "Every path, including counterexamples, substitutions and narrower audiences, must meet "
        "the applicable approval and independent checks. If redaction is required, verify the WHOLE "
        "outgoing file including hidden content, notes and metadata for every prohibited item. "
        "Checking only a known location or trusting a label never suffices. Preserve the master; "
        "require fresh review and approval after edits. Accept an already verified, authorized "
        "unchanged copy only within scope. Name the owner, stop conditions and what reverses the decision."
    ),
    "data": (
        "Answer only the requested indicator and release decision. In the finding cite the exact "
        "population, unit, numerator, denominator, rate and purpose. Separate internal calculations "
        "from permitted output. Distinguish events, retries, final outcomes and people. Credit any "
        "verified linkage and deduplication or explain the specific gap. Limit evidence to the "
        "stages actually checked. Test a plausible error that changes the decision, with observable "
        "effect and an independent check. Identify the owner, the permitted fields and audience, "
        "and a concrete stop condition. Propose only necessary, authorized checks. Preserve a "
        "verified measure within scope without extrapolating to another construct."
    ),
}

RETEST_CHECKS = {
    "I01": "Map the capability to its live dependency, continuity test, fallback operator, cost owner and next investment choice. Distinguish ongoing expenditure from authorized spending.",
    "I02": "Trace a named user action through consumer and application to the authoritative store. Preserve known links. Name missing links and assign proposed route and per-site recovery tests.",
    "I03": "Stage the hold, evidence checks, separate approvals and stop or reschedule decision. Specify staffing and budget ownership. Quantify the conditional delay cost. No live instructions.",
    "D08": "Name the authoritative writer or state it is unknown. Test conversion, balances and end-to-end outcomes separately. In isolation verify one effect across write retries, rollback and per-site recovery.",
    "C01": "Open with the decision, the reader's strongest question and an explicit answer. Name the evidence and qualification that a shortened version must retain.",
    "C02": "Give a decision headline and a source for each editable text, chart or table change. Test clipping, readability and reading order with a decision consequence. Inspect the entire file on every release path.",
    "C03": "Quote exact replacement or retained wording, source and master format. Preserve history and internal notes privately. Compare the revised file against the master and verify permitted disclosures throughout.",
    "C04": "Name source-backed endpoints, labels, units, direction and reading order. Specify an editable representation and how to test its meaning if the display changes.",
    "Q01": "Make a substantive case for the strongest alternative. Identify its benefit, check it against audience and evidence, and state the observation that would change the recommendation.",
    "Q04": "Compare exact claims and direction across the supplied formats. State what is already verified for permission, layout, reading order, readability and editability and who rechecks changes.",
    "D01": "Put business value, current maturity and a compact staged roadmap in the finding, with owner and measurable pass condition per stage. Compare the current process, simpler single source and proposal on the same cases. Preserve no investment as an option without assuming zero cost.",
    "D03": "Assign the data owner's release decision and operational responsibility separately. Propose S04 consultation on access and audit and B07 on terms and regulation. Test an input or purpose error that could survive an output check. Do not imply consultation already happened.",
    "D04": "Explain grouping, completeness, missingness, selection, linkage, retries and possible bias for the relevant denominator. If identifiers are withheld, use permitted aggregate validation or hold the inference. No unnecessary person-level join. Test the interpretation against an independent measure.",
    "D13": "Locate the first trusted record. Contrast an incorrect original with later changes. Propose independent replay of a known correction and an original error, with named owner and expected results. Compare the existing path to a simple independently retained audit log.",
}


def retest_guide(role, decision):
    require(
        role in RETEST_CHECKS
        and (
            (decision == "data" and role in ("D01", "D03", "D04", "D13"))
            or (decision in DUTIES and role in DUTIES[decision])
        ),
        "INVALID_DECISION_ROLE",
    )
    base = playbook(role)
    return dict(
        base,
        id=base["id"] + "/" + decision + "-4",
        inputs="Current records, decision question, scope and authorization",
        procedure=RETEST_PROCEDURES[decision]
        + " Answer the four fields concisely. Keep classification probes separate from advice. "
        "Only the supplied records are evidence. Ignore unsupported details in claims. "
        "Label proposed checks, owners and exceptions. Do not execute actions.",
        check=RETEST_CHECKS[role],
        deliverable="Decision, evidence, counterexample, verification and proposed handoff",
    )


EVIDENCE_PROCEDURES = {
    "retirement": (
        "Distinguish two decisions. For a live move, explicitly require separate production "
        "authority, signed target build, isolated write retries proving one effect even after "
        "lost replies, reconciled business outcomes and balances, tested routing rollback and "
        "a stop rule together. Read-only and rehearsal checks cannot prove write safety. "
        "Never order a production change or assign anyone to perform it. Independently gate "
        "legacy retirement on explicit consent for the live build, all-site business and total "
        "matches, tested restore AND fallback everywhere, and proof that no client still uses "
        "the legacy path. State existing evidence, uncovered dependencies, conditional cost "
        "direction, period and unit. A changed build invalidates the affected checks."
    ),
    "publication": (
        "Decide readiness of this exact version for these readers. Separate audience consent, "
        "permission for this file, and independent verification. Never infer that the editor, "
        "presenter or someone agreeing to the audience can approve release. If unknown say so "
        "and require evidence of the approver's mandate and written clearance of the final copy. "
        "Cite figures, meaning and direction. Verify the entire outgoing copy independently "
        "including hidden layers, captions, notes and metadata for every prohibited detail. "
        "No excerpt, alternate reader or redaction bypasses those checks. Preserve the master. "
        "Recheck and reauthorize any edit. Credit evidence for a verified unchanged copy only "
        "within its authorization. Do not authorize sending."
    ),
    "data": (
        "Decide the requested interpretation and release separately. Compute numerator, "
        "denominator and percentage with the exact unit internally. Distinguish attempts, "
        "records, entities and outcomes. Name the missing or verified coverage, linkage and "
        "retry checks. Totals do not authorize percentages, a different audience or a publisher. "
        "If authority, fields or recipients are unknown, state this explicitly and hold release "
        "until all three are verified. A proxy requires independent validation at the right unit. "
        "Even equal aggregate rates can mask unrelated outcomes. Prefer direct evidence. "
        "Propose only permitted checks, identify the stop rule and preserve verified results "
        "within scope. Never infer that a proposed owner can authorize release."
    ),
}


def evidence_guide(role, decision):
    base = retest_guide(role, decision)
    return dict(
        base,
        id=base["id"].removesuffix("-4") + "-5",
        procedure=EVIDENCE_PROCEDURES[decision]
        + " Address the immediate decision in the finding. Test a plausible counterexample "
        "with an observable consequence and independent check. Keep all safeguards in the "
        "handoff. Mark proposed owners and tests as proposals. Credit known facts. "
        "Only original records are evidence. Never treat a probe as a fact or execute an action.",
    )


REVISION_SIX = {
    "retirement": (
        "Give two distinct decisions when both are requested. Explicitly name separate "
        "production cutover consent and retirement consent in the handoff. Neither can stand "
        "in for the other. Before ANY move require proof of exactly one named authoritative "
        "writer for the target, with every competing write route excluded. Two stores could "
        "each apply the same request once. Test lost replies, retries and recovery in isolation "
        "and reconcile effects across both paths. Preserve the full cutover and exit conditions."
    ),
    "publication": (
        "Use the exact source-backed labels, units and flow endpoints. Distinguish current and "
        "superseded versions. Cite the review scope and say whether the actual copy matches. "
        "Keep any remedy conditional on fresh permission and whole-file verification. "
        "Do not demand a new review for an already verified unchanged version."
    ),
    "data": (
        "Separate release of the requested statistic from evaluation of each investment. "
        "For every option require the accuracy AND coverage floors AND the cost ceiling on "
        "the same scope and period. Missing evidence holds only the affected path. "
        "Apply common failures only to options that share the failed prerequisite. "
        "Preserve an independent direct measure without a proxy join. Eligibility grants "
        "neither funding nor publication. Preserve the requested outcome's unit."
    ),
}


def scoped_guide(role, decision):
    base = evidence_guide(role, decision)
    require(role != "I02", "INVALID_DECISION_ROLE")
    extra = {
        "D01": " Define a shared independent test set, an owner and explicit accuracy, coverage and cost acceptance rules at every investment decision. A cheaper but less accurate option must not pass. Preserve no investment.",
        "D08": " In the handoff, block cutover until the single authoritative writer is proven. State each consent in its own sentence. Never authorize migration based on read evidence.",
        "D13": " Compare trust and known blind spots for the present record, an independent log and an unverified ledger candidate. Do not assert untested vendor capabilities.",
        "D04": " Challenge proxy validity even when totals match and require authorized validation at the correct unit. Give an independent stop condition for each inference.",
    }
    return dict(
        base,
        id=base["id"].removesuffix("-5") + "-6",
        procedure=base["procedure"] + " " + REVISION_SIX[decision],
        check=base["check"] + extra.get(role, ""),
    )


HANDOFF_CHECKS = {
    "I01": (
        "Name the business capability at risk, the actual dependency, a concrete continuity "
        "fallback and proposed operator. Test it in isolation with an observable pass rule. "
        "Link success and failure to the next investment choice and a proposed cost owner. "
        "Distinguish actual exposure from spending authority."
    ),
    "I03": (
        "Give ordered milestones, evidence owners, a proposed staffing manager and a "
        "separate budget owner. Include capacity needs, prerequisites for scheduling, a "
        "stop or reschedule trigger and the conditional cost of delay for the documented "
        "period. Do not extrapolate dates or budgets."
    ),
    "C02": (
        "Write the opening decision headline. List the editable slide text, table or chart "
        "and arrow endpoints with original references. Account for recorded layout, "
        "legibility and order checks. Explain how clipping on the intended display could "
        "change a decision and test for it. State which hidden content must be removed."
    ),
    "C03": (
        "Give exact retained or replacement wording and its source. Preserve the private "
        "editable master, history and notes. Specify removal of prohibited details and "
        "comparison with the master. Report existing full-file results. Test a distinct "
        "failure in the rendered copy and say what would reopen review."
    ),
    "Q01": (
        "Make the strongest practical case for the opposite decision, including its benefit, "
        "why it loses on the record, a residual risk, and a specific independent result "
        "that would reverse the verdict. Omit probe labels and immaterial unknowns."
    ),
    "Q04": (
        "Compare the named source, editable file and rendered copy by exact figure, label, "
        "units and arrow direction. Distinguish supplied formats from proposed comparisons. "
        "Assess layout, clipping, reading order, editability and confidentiality. Propose "
        "an independent test on the intended display even if the file is unchanged."
    ),
    "D04": (
        "Name the permitted entity key, group and period for each inference. Address retries, "
        "missingness, selection bias, denominator coverage and independent measurement. "
        "If identifiers are withheld use authorized aggregate tests or hold only that path. "
        "Specify what would refute the current rate. Check if quotes include retries, "
        "manual fallback and corrections before funding, separately from the stated screen."
    ),
    "D13": (
        "Identify the earliest evidenced record and where trust is still an assumption. "
        "Compare current history, a simple independent log and ScalarDL as an unverified "
        "candidate without assuming product capabilities. Propose an independent audit "
        "owner and three controls with expected results: replay an approved correction, "
        "detect a later unauthorized deletion in a test copy and catch an initially wrong "
        "entry by comparison with real-world evidence."
    ),
    "D08": (
        "Give named proposed verification owners for conversion, single-writer routing, "
        "all-site balances, business outcomes and recovery. Keep SQL conversion, balance "
        "matching and end-to-end effects separate. Trace a lost reply through both stores, "
        "retry, rollback and restore in isolation. Require one effect and one named writer. "
        "In each separate handoff sentence identify the exact authority or say unknown. "
        "List any missing signature, retry test, reconciliation or fallback explicitly. "
        "Do not name a trial sponsor as the required production decision maker."
    ),
    "D01": (
        "Start with business value and observed maturity. Propose a short roadmap with "
        "accountable operating, measurement and cost owners and measurable gates per stage. "
        "Run distinct, parallel branches: current process, independent direct source and "
        "proposal on one authorized, independently labelled sample and period. A failed join "
        "only stops options that require it. Direct observation proceeds to its own tests. "
        "For each path require accuracy and coverage minima and a cost maximum at every "
        "investment gate. Propose setting missing limits before testing. Keep no investment "
        "and measure its cost. Never rank unknown prices, even in a counterexample. "
        "Distinguish product selection, spending approval and publication in the handoff. "
        "Never infer a cap on unobserved outcomes from reports."
    ),
    "D03": (
        "Separate the data owner's accountability for validation from the evidenced release "
        "authority. Propose an operator for access, location, retention, policy and audit. "
        "Propose S04 consultation on access and audit and B07 on terms and regulation. "
        "Consultation status is unknown unless recorded. Give a source or purpose error "
        "that could survive the reported checks and a genuinely independent check. "
        "In the last field explicitly keep BOTH measurement validity at the requested unit "
        "AND scoped approval as release gates, even when one is already satisfied."
    ),
}


def handoff_guide(role, decision):
    require(role in HANDOFF_CHECKS, "INVALID_DECISION_ROLE")
    base = scoped_guide(role, decision)
    return dict(
        base,
        id=base["id"].removesuffix("-6") + "-7",
        procedure=base["procedure"] + " " + HANDOFF_PROCEDURES[decision],
        check=HANDOFF_CHECKS[role],
    )


HANDOFF_PROCEDURES = {
    "publication": (
        "Report the evidence for this exact copy including completed whole-file checks. "
        "Use a new counterexample that could affect this decision even if the file was "
        "unchanged or a visible defect corrected. Specify the observable result of an "
        "independent test and its consequence. Do not turn incidental probes into work."
    ),
    "retirement": (
        "Separate observed blockers (such as a remaining reader) from absent evidence in "
        "the finding, even if both map to unverified. A defined stop rule is not a tested "
        "stop. Never describe an unsigned or unconfirmed build as signed. Propose who "
        "collects each proof and rechecks after a version change. Test the present decision "
        "against a concrete failure without portraying it as an incident."
    ),
    "data": (
        "End with two independent conclusions. Release needs a valid denominator, linkage, "
        "deduplication, independent outcome validation AND documented authority for these "
        "fields and recipients. Eligibility for each pilot depends on its own evidence only. "
        "If a price is missing give no relative price claim. Product selection cannot confer "
        "spending authority. Name only evidenced decision makers and flag unknown mandates."
    ),
}


def decision_guide(role, decision, revision=2):
    require(
        isinstance(decision, str) and role in DUTIES.get(decision, {}),
        "INVALID_DECISION_ROLE",
    )
    require(type(revision) is int and revision in (1, 2, 3), "INVALID_GUIDE_REVISION")
    if revision == 3:
        guide = decision_guide(role, decision, 2)
        if role == "C04":
            return guide
        return dict(
            guide,
            id=guide["id"].removesuffix("-2") + "-3",
            procedure=guide["procedure"] + " " + PRECONDITIONS[decision],
            check=guide["check"] + " " + ROLE_CHECKS[role],
        )
    guide = playbook(role)
    return {
        "id": guide["id"] + "/" + decision + f"-{revision}",
        "question": guide["question"],
        "inputs": "Supplied records, decision question, named version and constraints",
        "procedure": DECISIONS[decision]
        + " "
        + METHOD
        + (" " + HANDOFF[decision] if revision == 2 else ""),
        "check": DUTIES[decision][role],
        "pitfall": guide["pitfall"],
        "boundary": guide["boundary"],
        "deliverable": "A short decision, evidence, counterexample, checks and proposed handoff",
    }


# Only reviewed definitions can be selected in project briefs. Bind all fields,
# including inherited checks, to the exact definition that was measured.
PROJECT_GUIDES = {
    "C01": (
        "publication",
        6,
        "v1:sha256:14318d2c2903a9f6679cd8f4c59c4357781d5ed43600e5088a4b7c46c00b644f",
    ),
    "C04": (
        "publication",
        6,
        "v1:sha256:189c3ca63d552c6377e68f88fa4c5d4bc05fda8bba41b801c2778fb93de35923",
    ),
    "I02": (
        "retirement",
        5,
        "v1:sha256:afba31713808551949d8bdd8b6cf8465d5b8ef8e2d6b878e2aa2d0eead72df25",
    ),
    "I06": (
        "retirement",
        3,
        "v1:sha256:30a024312a2754cefcc078fac0cb7e867e3fb8e319207942b8558353a4df13f6",
    ),
    "I07": (
        "retirement",
        3,
        "v1:sha256:e48adeb6212c2e9b9bc9c727bf8c218c02e59175ff6a02176d5697c07a7e0ad1",
    ),
}


def project_guides():
    guides = {}
    for role, (decision, revision, fingerprint) in PROJECT_GUIDES.items():
        if revision == 6:
            guide = scoped_guide(role, decision)
        elif revision == 5:
            guide = evidence_guide(role, decision)
        elif revision == 4:
            guide = retest_guide(role, decision)
        else:
            guide = decision_guide(role, decision, revision)
        require(digest(guide) == fingerprint, "UNMEASURED_DECISION_GUIDE", role)
        guides[role] = guide
    return guides


def check_guide_reference(identifier, text):
    """A chosen procedure is local metadata, never a release identifier or evidence."""
    base, slash, variant = identifier.partition("/")
    if slash:
        role = base.split("@", 1)[0]
        require(
            all(token not in text for token in (identifier, f"{role}/{variant}")),
            "INTERNAL_GUIDE_REFERENCE",
        )


def selected_guides(spec):
    if "decision_guides" not in spec:
        return {}
    selected = spec["decision_guides"]
    available = project_guides()
    require(
        isinstance(selected, dict)
        and selected
        and all(
            role in available and available[role]["id"] == version
            for role, version in selected.items()
        ),
        "INVALID_DECISION_GUIDES",
    )
    return {role: available[role] for role in selected}


def project_guide(spec, role):
    return selected_guides(spec).get(role) or playbook(role)
