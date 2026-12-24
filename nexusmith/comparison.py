"""Offline evaluation. No result from this module grants production access."""
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction


@dataclass(frozen=True)
class Benchmark:
    fixture: str
    outputs: str
    rubric: str
    task: str
    minimum_quality: int
    minimum_independence: int

    def __post_init__(self):
        if not all("@" in item for item in (self.fixture, self.outputs, self.rubric)):
            raise ValueError("unversioned benchmark")
        if not self.task or not 0 <= self.minimum_quality <= 100 or self.minimum_independence < 0:
            raise ValueError("incomplete criteria")


@dataclass(frozen=True)
class Cost:
    kind: str
    yen: int | None
    basis: str = ""

    def __post_init__(self):
        if self.kind not in ("measured", "estimated", "unknown"):
            raise ValueError("cost kind")
        if self.kind == "unknown":
            if self.yen is not None:
                raise ValueError("unknown is not zero")
        elif type(self.yen) is not int or self.yen < 0 or (self.kind == "estimated" and not self.basis):
            raise ValueError("cost amount or estimation basis")


@dataclass(frozen=True)
class Work:
    actor: str
    start: int
    stop: int
    correction: bool = False


def _union_seconds(work):
    ends = {}
    seconds = 0
    for w in sorted(work, key=lambda item: item.start):
        previous = ends.get(w.actor, 0)
        seconds += max(0, w.stop - max(previous, w.start))
        ends[w.actor] = max(previous, w.stop)
    return seconds


@dataclass(frozen=True)
class Trial:
    benchmark: Benchmark
    method: str
    staffing: str
    quality: int
    critical: int
    corrections: int
    retries: int
    cost: Cost
    permitted: bool
    independence: int
    elapsed_seconds: int
    ai_seconds: int
    wait_seconds: int
    work: tuple[Work, ...]

    def __post_init__(self):
        counts = (self.quality, self.critical, self.corrections, self.retries, self.independence,
                  self.elapsed_seconds, self.ai_seconds, self.wait_seconds)
        if (any(type(n) is not int or n < 0 for n in counts) or self.quality > 100
                or self.staffing not in ("solo", "team") or "@" not in self.method
                or any(not w.actor or not 0 <= w.start <= w.stop <= self.elapsed_seconds for w in self.work)):
            raise ValueError("invalid trial")

    @property
    def human_seconds(self):
        return _union_seconds(self.work)

    @property
    def correction_seconds(self):
        return _union_seconds(w for w in self.work if w.correction)


@dataclass(frozen=True)
class Decision:
    selected: Trial | None
    comparison: tuple[tuple[Trial, tuple[str, ...]], ...]
    reason: str


def select(trials):
    trials = tuple(trials)
    if len({r.benchmark for r in trials}) != 1:
        raise ValueError("expected one common benchmark")
    rows, eligible = [], []
    for row in trials:
        reasons = []
        if row.staffing == "solo":
            reasons.append("evaluation only")
        if row.permitted is not True:
            reasons.append("use not permitted")
        if row.independence < row.benchmark.minimum_independence:
            reasons.append("independence")
        if row.critical or row.quality < row.benchmark.minimum_quality:
            reasons.append("quality")
        if row.cost.yen is None:
            reasons.append("cost unknown")
        rows.append((row, tuple(reasons)))
        if not reasons:
            eligible.append(row)
    if not eligible:
        return Decision(None, tuple(rows), "no eligible method")
    chosen = min(eligible, key=lambda r: (r.cost.yen, r.cost.kind != "measured", r.human_seconds,
                                          r.elapsed_seconds, r.retries, -r.quality, r.method))
    return Decision(chosen, tuple(rows), "eligible minimum cost, measured first on ties, "
                    "then human time, elapsed time, retries, quality and versioned method")


def compare_teams(solo, team):
    if solo.benchmark != team.benchmark or (solo.staffing, team.staffing) != ("solo", "team"):
        raise ValueError("incompatible comparison")
    return solo, team


def reduction(baseline, actual, *, comparable=True):
    if not comparable or not baseline or actual is None:
        return None
    if baseline < 0 or actual < 0:
        raise ValueError("negative work time")
    return Fraction(baseline - actual, baseline)


@dataclass(frozen=True)
class Proposal:
    key: str
    presented: date


@dataclass(frozen=True)
class Deal:
    key: str
    proposal: str
    accepted: date
    qualified: bool = True


def conversion(proposals, deals, start, end, as_of):
    """Group revisions by first presentation. Each opportunity has one primary proposal."""
    window = timedelta(days=90)
    if start >= end or as_of < end + window:
        raise ValueError("invalid or incomplete observation period")
    first = {}
    for row in proposals:
        first[row.key] = min(first.get(row.key, row.presented), row.presented)
    cohort = {key: when for key, when in first.items() if start <= when < end}
    unique, converted = {}, set()
    for deal in deals:
        if not deal.qualified:
            continue
        if unique.setdefault(deal.key, deal) != deal:
            raise ValueError("conflicting primary attribution or acceptance date")
    count = 0
    for deal in unique.values():
        day = cohort.get(deal.proposal)
        if day and day <= deal.accepted < day + window:
            converted.add(deal.proposal)
            count += 1
    rate = Fraction(len(converted), len(cohort)) if cohort else None
    return len(cohort), len(converted), count, rate
