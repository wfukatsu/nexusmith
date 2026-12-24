"""Rules for a structured brief, expert returns and the rationale of one REC."""
from dataclasses import dataclass
from itertools import product

# The host classifies the question into explicit topics before planning.
ROLES = {
    "format": (), "recommendation": ("Q01",), "finance": ("B04", "Q03"),
    "workbook": ("B04", "Q03", "Q04"), "slides": ("C02", "Q04"),
    "document": ("C03", "Q04"), "diagram": ("C04", "Q04"),
    "strategy": ("B01",), "sales": ("B03",), "legal": ("B07",),
    "data": ("D01",), "scalar": ("D01", "D05", "D09"),
    "ai": ("A01",), "security": ("S02",), "research": ("R01", "Q02"),
    "roadmap": ("I03",), "devsecops": ("S06",), "ux": ("U03",),
    "infrastructure": ("F01",), "finops": ("F10",),
}


@dataclass(frozen=True)
class Brief:
    topics: tuple[str, ...]
    outputs: tuple[str, ...]
    budget: int | None = None
    deadline: int | None = None


@dataclass(frozen=True, order=True)
class Candidate:
    person: str
    role: str
    cost: int
    duration: int
    allowed: bool = True


@dataclass(frozen=True)
class Team:
    candidates: tuple
    assignments: tuple
    reasons: tuple
    next_step: str

    @property
    def feasible(self):
        return bool(self.assignments) and not self.next_step

    def missing(self, submitted, reasons):
        return tuple((role, reasons.get(role) or "not submitted", "O01")
                     for role, _ in self.candidates if not self.feasible or role not in submitted)

    def confirm(self, brief, candidates):
        if not self.feasible or self != staff(brief, candidates):
            raise PermissionError("replan before approval")
        return self.assignments

    def complete(self, results):
        accepted = {role for role, result in results.items() if result.action == "accept"}
        return self.feasible and not self.missing(accepted, {})


def staff(brief, candidates):
    required = {"O01"}
    for tag in (*brief.topics, *brief.outputs):
        if tag not in ROLES:
            raise ValueError(f"unclassified requirement: {tag}")
        required.update(ROLES[tag])
    eligible = {role: [] for role in sorted(required)}
    reasons = []
    for item in sorted(candidates):
        if item.cost < 0 or item.duration < 0 or not item.person:
            raise ValueError("invalid candidate")
        if item.role not in required:
            reason = "not required"
        elif not item.allowed:
            reason = "permission"
        elif brief.deadline is not None and item.duration > brief.deadline:
            reason = "deadline"
        else:
            eligible[item.role].append(item)
            continue
        reasons.append((item.role, item.person, reason))

    # Small phase-level roster. Minimise cost, then elapsed parallel time,
    # then stable identity. One person cannot supply two independent roles.
    best = choice = None
    for team in product(*eligible.values()):
        if len({c.person for c in team}) != len(team):
            continue
        cost = sum(c.cost for c in team)
        if brief.budget is not None and cost > brief.budget:
            continue
        score = (cost, max(c.duration for c in team), team)
        if best is None or score < best:
            best, choice = score, team
    options = tuple((role, tuple(c.person for c in rows)) for role, rows in eligible.items())
    if choice is None:
        missing = tuple(role for role, names in options if not names)
        reasons.append((missing, "missing capability" if missing else "independence or budget"))
        return Team(options, (), tuple(reasons), "O01: split work or request a qualified human")
    for rows in eligible.values():
        for c in rows:
            reasons.append((c.role, c.person, "selected" if c in choice else "lower ranked team"))
    return Team(options, tuple((c.role, c.person) for c in choice), tuple(reasons), "")


RUBRICS = {
    "B01": ("customer_value", "alternatives", "success"),
    "B03": ("customer_need", "decision_maker", "next_check"),
    "B04": ("assumptions", "comparable_costs", "sensitivity"),
    "D01": ("business_use", "owner", "quality"),
    "A01": ("evaluation_data", "risks", "without_ai"),
    "S02": ("assets", "controls", "residual_risk"),
    "B07": ("jurisdiction", "clause", "questions_for_counsel"),
}


@dataclass(frozen=True)
class Claim:
    ref: str
    question: str
    findings: tuple[tuple[str, str], ...]
    needs_human: bool = False


@dataclass(frozen=True)
class Gap:
    claim: str
    sources: tuple
    missing: tuple


@dataclass(frozen=True)
class Assessment:
    action: str
    owner: str
    issues: tuple


def evaluate(role, claims, question, verified_sources, *, retries=0, limit=2):
    """The assessor supplies supported criterion/source pairs after reviewing content."""
    claims = tuple(claims)
    gaps = []
    handoff = False
    for claim in claims:
        covered = {criterion for criterion, ref in claim.findings if ref in verified_sources}
        missing = [item for item in RUBRICS[role] if item not in covered]
        if claim.question != question:
            missing.append("customer_question")
        if any(ref not in verified_sources for _, ref in claim.findings):
            missing.append("unverified_source")
        if claim.needs_human:
            handoff = True
            missing.append("authority")
        if missing:
            gaps.append(Gap(claim.ref, tuple(ref for _, ref in claim.findings), tuple(missing)))
    if not claims:
        gaps.append(Gap(question, (), ("missing_report",)))
    if handoff:
        return Assessment("human", "counsel" if role == "B07" else "decision maker", tuple(gaps))
    if not gaps:
        return Assessment("accept", "O01", ())
    if retries >= limit:
        return Assessment("stop", "O01", tuple(gaps))
    return Assessment("research", role, tuple(gaps))


@dataclass(frozen=True)
class Rebuttal:
    key: str
    severity: str
    objection: str


ROUTE = {"Critical": "rebuild", "High": "research", "Medium": "confirm", "Low": "edit"}


class Findings:
    """Q01 review of a specific recommendation revision."""
    def __init__(self, target):
        self.target = target
        self._history = []
        self._open = {}
        self._revision = None

    @property
    def history(self):
        return tuple(self._history)

    def examine(self, revision, alternatives, objections):
        if (revision.split("@")[0] != self.target or "@" not in revision
                or set(dict(alternatives)) != {"stay", "defer", "competitor", "failure"}
                or any(not reason.strip() for _, reason in alternatives)):
            raise ValueError("incomplete counteranalysis")
        pending = {r.key: r for r in objections}
        if len(pending) != len(objections) or any(
                not r.objection or r.severity not in ROUTE for r in objections):
            raise ValueError("invalid objection")
        if self._revision is not None:
            if int(revision.split("@")[1]) <= int(self._revision.split("@")[1]):
                raise ValueError("resolve existing findings explicitly")
            # A revised proposal alone cannot clear an outstanding objection.
            if not self._open.items() <= pending.items():
                raise ValueError("carry unresolved objections into the new review")
        self._revision, self._open = revision, pending
        self._history.append((revision, tuple(alternatives), tuple(objections)))

    def route(self, key):
        return ROUTE[self._open[key].severity]

    def resolve(self, key, revision, evidence, reason):
        if revision != self._revision or not evidence or not reason.strip():
            raise ValueError("recheck requires the reviewed revision and evidence")
        del self._open[key]
        self._history.append((revision, key, evidence, reason))

    def blockers(self, revision):
        if self._revision != revision:
            return ("Q01 review required",)
        return tuple(f"{r.key}: {self.route(r.key)}" for r in self._open.values()
                     if r.severity != "Low")


@dataclass(frozen=True)
class Question:
    ref: str
    text: str
    reason: str
    criterion: str
    parent: str | None = None


@dataclass(frozen=True)
class Hypothesis:
    ref: str
    question: str
    status: str
    reason: str
    evidence: tuple[str, ...]
    alternative: str


@dataclass(frozen=True)
class Action:
    ref: str
    decision_maker: str
    owner: str
    effect: str
    measure: str


@dataclass(frozen=True)
class Measure:
    ref: str
    baseline: str
    criterion: str
    method: str
    frequency: str


@dataclass(frozen=True)
class Case:
    recommendation: str
    questions: tuple[Question, ...]
    hypotheses: tuple[Hypothesis, ...]
    actions: tuple[Action, ...]
    measures: tuple[Measure, ...]

    def trace(self, ledger_refs):
        """Validate a REC's linked records, retaining the ledger as numeric authority."""
        rows = self.questions + self.hypotheses + self.actions + self.measures
        index = {r.ref: r for r in rows}
        questions = {q.ref: q for q in self.questions}
        if (len(index) != len(rows) or sum(q.parent is None for q in self.questions) != 1
                or not self.actions or not self.hypotheses):
            raise ValueError("missing or duplicate case record")
        refs = {self.recommendation}
        for q in self.questions:
            if not q.reason or not q.text:
                raise ValueError("unexplained question")
            refs.add(q.criterion)
            seen = set()
            while q.parent is not None:
                if q.ref in seen or q.parent not in questions:
                    raise ValueError("invalid question tree")
                seen.add(q.ref)
                q = questions[q.parent]
        for h in self.hypotheses:
            if (h.status not in ("accepted", "revised", "rejected") or not h.reason
                    or not h.evidence or h.question not in questions):
                raise ValueError("unsupported hypothesis")
            refs.update((*h.evidence, h.alternative))
        for a in self.actions:
            if not isinstance(index.get(a.measure), Measure) or not all((a.decision_maker, a.owner, a.effect)):
                raise ValueError("incomplete action")
        for m in self.measures:
            if not m.method or not m.frequency:
                raise ValueError("missing measurement plan")
            refs.update((m.criterion, m.baseline))
        if not refs <= set(ledger_refs):
            raise ValueError("missing ledger reference")
        return index
