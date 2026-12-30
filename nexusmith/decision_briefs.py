"""Role-specific guidance for two bounded decisions. No authority to act."""

from .brief import require
from .playbooks import playbook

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


def decision_guide(role, decision, revision=2):
    require(
        isinstance(decision, str) and role in DUTIES.get(decision, {}),
        "INVALID_DECISION_ROLE",
    )
    require(type(revision) is int and revision in (1, 2), "INVALID_GUIDE_REVISION")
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
