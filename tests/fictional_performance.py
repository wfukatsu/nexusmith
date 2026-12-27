"""Exercise matched outcome reporting with invented numbers. Never a business result or approval."""

from copy import deepcopy
from pathlib import Path

from nexusmith.brief import ROOT, Problem, decode, require
from nexusmith.discovery import save
from nexusmith.outcomes import STAGES, summarize

BASELINE = ROOT.parent / "tests" / "fixtures" / "outcomes.json"
# Fixture order is kept so that the 900 to 540 minute totals stay unchanged.
CASES = {"fictional-1": "renewal", "fictional-3": "bakery", "fictional-2": "modernization"}
SYNTHETIC_YEN = {"renewal": 240, "bakery": 310, "modernization": 290}


def inputs():
    """Rename the baseline cases and give them deliberately mixed synthetic observations."""
    data = decode(BASELINE.read_bytes())
    require(data["fictional"] is True, "FICTIONAL_INPUT_REQUIRED")
    rows = {CASES[row["id"]]: dict(row, id=CASES[row["id"]]) for row in data["cases"]}
    for name, row in rows.items():
        row["yen"] = SYNTHETIC_YEN[name]
    # Modernization is the unfavourable case: more rework, lower quality, one omission.
    worse = rows["modernization"]
    worse["after"] = dict(worse["after"], research=65, correction=45)
    worse.update(quality_after=74, major=1)
    data["cases"] = [rows[name] for name in ("renewal", "bakery", "modernization")]
    for label, period in zip(("year-ago", "current"), data["cohorts"], strict=True):
        names = {}
        for kind in ("proposals", "deals"):
            for row in period[kind]:
                names.setdefault(row["id"], f"fictional-{label}-{kind[:-1]}-{len(names) + 1}")
                row["id"] = names[row["id"]]
        for row in period["deals"]:
            row["proposal"] = names[row["proposal"]]
    return data


def checked_summary(data):
    """Stop before exporting any simulated result that looks like a business observation."""
    report = summarize(data)
    require(
        report["fictional"] is True
        and report["eligible_for_business_reporting"] is False
        and report["measured_yen"] is None
        and report["verified_targets"] == {"30": None, "50": None},
        "FICTIONAL_ONLY",
    )
    return report


def variant(data, change, expected_rejection=None):
    """Check the exact rejection for each invalid control, and fail on any other error."""
    copy = deepcopy(data)
    change(copy)
    try:
        report = checked_summary(copy)
    except Problem as problem:
        if expected_rejection is None:
            raise
        require(problem.code == expected_rejection, "WRONG_OUTCOME_REJECTION", expected_rejection)
        return {"fictional": True, "rejected": problem.code}
    require(expected_rejection is None, "MISSING_OUTCOME_REJECTION", expected_rejection)
    return {
        "fictional": report["fictional"],
        "limitations": report["limitations"],
        "eligible_for_business_reporting": report["eligible_for_business_reporting"],
        "reduction_percent": report["reduction_percent"],
        "targets": report["targets"],
        "verified_targets": report["verified_targets"],
        "simulated_yen": report["simulated_yen"],
        "matched": report["matched"],
        "year_ago": report["prior"],
        "current": report["current"],
        "conversion_change_points": report["conversion_change_points"],
    }


def slower(minutes):
    def change(data):
        data["cases"][2]["after"]["production"] += minutes

    return change


def scenarios(data):
    def no_cost(d):
        d["cases"][1]["yen"] = None

    def unmatched(d):
        d["cases"][1]["comparable"] = False

    def early(d):
        d["as_of"] = "2026-09-28"  # 89 days after the current cohort closes

    def small(d):
        del d["cohorts"][1]["proposals"][2]

    def conflict(d):
        d["cohorts"][1]["deals"][1]["qualified"] = False

    def shared(d):
        d["cohorts"][1]["deals"][2]["id"] = d["cohorts"][0]["deals"][0]["id"]

    return {
        "missing_cost_evidence": variant(data, no_cost),
        "missing_matched_case": variant(data, unmatched),
        "incomplete_cohort": variant(data, early),
        "small_cohort": variant(data, small),
        "threshold_30_met": variant(data, slower(90)),
        "threshold_30_missed": variant(data, slower(91)),
        "threshold_50_met": variant(data, slower(-90)),
        "threshold_50_missed": variant(data, slower(-89)),
        "conflicting_duplicate": variant(data, conflict, "CONFLICTING_DEAL"),
        "opportunity_in_both_cohorts": variant(data, shared, "DUPLICATE_COHORT_ID"),
    }


def exercise(root: Path) -> dict:
    root.mkdir(mode=0o700, exist_ok=False)
    data = inputs()
    save(root, "input.json", data)
    report = checked_summary(data)
    before, after = (report["human_totals"][label] for label in ("before", "after"))
    result = {
        "fictional": True,
        "actual_performance": None,
        "actual_approvals": 0,
        "before_minutes": before,
        "after_minutes": after,
        "simulated_labor_minutes_saved": before - after,
        "simulated_yen": report["simulated_yen"],
        "rework_minutes": [report["human_minutes"][label]["correction"] for label in ("before", "after")],
        "cases": {
            row["id"]: {
                "fictional": True,
                "minutes": [sum(row[label][stage] for stage in STAGES) for label in ("before", "after")],
                "rework_minutes": [row["before"]["correction"], row["after"]["correction"]],
                "quality": [row["quality_before"], row["quality_after"]],
                "major_omissions": row["major"],
                "simulated_yen": row["yen"],
            }
            for row in data["cases"]
        },
        "observation_days": report["observation_days"],
        "duplicate_records": report["current"]["duplicate_records"],
        "summary": report,
        "scenarios": scenarios(data),
    }
    save(root, "summary.json", result)
    return result
