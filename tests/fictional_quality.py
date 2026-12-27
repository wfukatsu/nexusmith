"""Exercise the scorecard with generated controls, no provider or human activity."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from nexusmith.brief import Problem, digest, encoded, require
from nexusmith.discovery import save
from nexusmith.evaluation import CASE, RUBRIC, assignment, scorecard
from nexusmith.playbooks import catalogue

HOST_COST = {"codex": 10, "claude": 20}
INTERRUPTED = "simulation-interrupted"
PENDING = "simulation-claude-B04"
FAILED = "simulation-codex-D05"


class Control:
    """Supply scorecard input bytes without ever writing grades or invoices to disk."""

    def __init__(self, data):
        self.raw = encoded(data)

    def read_bytes(self):
        return self.raw


def campaign(folder):
    grades, machine, bills = {}, {}, {}
    trials = []
    for role in sorted(catalogue()):
        guide, prompt = assignment(role)
        for host, yen in HOST_COST.items():
            key = f"simulation-{host}-{role}"
            receipt = {
                "id": key, "host": host, "model": "fictional-control", "role": role,
                "guide": guide["id"], "case": digest(CASE), "prompt": digest(prompt),
            }
            save(folder, f"attempt-{key}.json", {"attempt": receipt})
            if key == PENDING:
                save(folder, f"attempt-{INTERRUPTED}.json", {"attempt": dict(receipt, id=INTERRUPTED)})
            row = dict(receipt, seconds=1, answer={
                "finding": f"Fictional scoring control for {role}.",
                "refs": ["F-001", "F-003"], "counterexample": "Two refunds were duplicated.",
                "missing": "No baseline.", "escalation": "Ask the fictional owner.",
            })
            trials.append(row)
            grade = dict.fromkeys(RUBRIC, 2)
            grade.update(reviewer="fictional-control", answer_digest=digest(row), critical=False)
            machine[key] = [
                dict(grade, kind="ai", reviewer="simulation-a"),
                dict(grade, kind="ai", reviewer="simulation-b", critical=key == PENDING),
            ]
            if key != PENDING:
                grades[key] = dict(grade, critical=key == FAILED)
            bills[key] = {"source": f"Fictional charge {key}", "yen": yen}
    save(folder, "trial-controls.json", {"benchmark_trials": trials})
    # Keep the previous control outside the active campaign's trial file patterns.
    current = next(row for row in trials if row["id"] == FAILED)
    old = dict(current, id="simulation-prior", guide="D05@simulation-prior", prompt=digest("prior"))
    save(folder, "prior.json", {"trial": old})
    previous_grade = dict(grades[FAILED], critical=False, answer_digest=digest(old))
    return grades, machine, bills, {old["id"]: previous_grade}


def verify_controls(folder):
    grades, machine, bills, baseline = campaign(folder)

    def score(*ratings, invoices=(), compare=False):
        return scorecard(SimpleNamespace(
            reports=[folder / "prior.json", folder] if compare else [folder],
            ratings=list(map(Control, ratings)),
            ai_ratings=[Control(machine)], bills=list(map(Control, invoices)),
        ))

    automatic = score()
    ai = automatic["ai_review"]
    require(automatic["total"] == 83 and automatic["current_sessions"] == 166
            and not automatic["missing_host_coverage"] and not automatic["untested"]
            and automatic["rated"] == 0 and not automatic["passed"]
            and ai["double_checked"] == 166 and ai["priority"] == [PENDING],
            "FICTIONAL_COVERAGE_MISMATCH")
    partial = score(grades, invoices=[bills])
    require(partial["rated"] == 165 and partial["pending_reviews"] == 1
            and partial["unrated"] == ["B04"] and partial["failed"] == ["D05"]
            and len(partial["passed"]) == 81 and partial["invoice_total_yen"] is None
            and partial["billing"]["missing"] == [INTERRUPTED]
            and partial["billing"]["without_answer"] == [INTERRUPTED]
            and not partial["billing"]["without_launch_record"], "FICTIONAL_PARTIAL_MISMATCH")
    omitted = {INTERRUPTED: {"source": "Fictional interrupted attempt", "yen": 5}}
    full = score(grades, grades, invoices=[bills, omitted, bills])
    require(full["attempts"] == full["billed"] == 167 and full["rated"] == 165
            and full["invoice_total_yen"] == 2495 and full["sessions"] == 166
            and sum(group["yen"] for group in full["comparisons"]) == full["invoice_total_yen"],
            "FICTIONAL_INVOICE_MISMATCH")
    trend = score(baseline, grades, compare=True)
    require(trend["current_sessions"] == full["sessions"] and trend["regression_comparisons"] == 1
            and [r["criterion"] for r in trend["regressions"]] == ["critical_rate"],
            "FICTIONAL_REGRESSION_MISMATCH")

    checks = {
        "RATING_CONFLICT": lambda: score(grades, {FAILED: dict(grades[FAILED], critical=False)}),
        "STALE_RATING": lambda: score({FAILED: dict(grades[FAILED], answer_digest=digest("stale"))}),
        "BILL_CONFLICT": lambda: score(invoices=[bills, {PENDING: dict(bills[PENDING], yen=1)}]),
        "DUPLICATE_INVOICE_LINE": lambda: score(invoices=[bills, {INTERRUPTED: bills[PENDING]}]),
    }
    for code, action in checks.items():
        try:
            action()
        except Problem as exc:
            if exc.code != code:
                raise
        else:
            raise Problem("FICTIONAL_CONFLICT_ACCEPTED", code)
    return {
        "roles": full["total"], "hosts": sorted(HOST_COST), "answers": full["sessions"],
        "attempts": full["attempts"], "interrupted": len(full["billing"]["without_answer"]),
        "double_scored_controls": ai["double_checked"], "critical_disagreements": ai["critical"],
        "passed_from_ai_only": len(automatic["passed"]),
        "control_grades": full["rated"], "pending_controls": full["pending_reviews"],
        "historical_comparisons": trend["regression_comparisons"],
        "seeded_regressions_detected": len(trend["regressions"]),
        "role_controls": {key: len(full[key]) for key in ("passed", "failed", "unrated")},
        "missing_invoices_before": partial["missing_invoices"],
        "total_before_yen": partial["invoice_total_yen"],
        "missing_invoices_after": full["missing_invoices"],
        "total_after_yen": full["invoice_total_yen"], "rejections": sorted(checks),
    }


def exercise(root: Path):
    """Return only non-importable aggregate counts, with actual measurements left unknown."""
    root.mkdir(mode=0o700)
    with TemporaryDirectory(prefix="fictional-scorecard-") as tmp:
        simulation = verify_controls(Path(tmp))
    report = {
        "fictional": True, "status": "held", "simulation": simulation,
        "actual": {"model_calls": 0, "human_reviews": 0, "billed_yen": None, "quality": "unmeasured"},
        "holds": [
            "Generated controls cannot establish real model quality or regressions.",
            "Independent human scoring and matching provider invoices are still required.",
        ],
    }
    save(root, "summary.json", report)
    return report
