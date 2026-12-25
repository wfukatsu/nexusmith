"""Project-level, retry-aware effort and externally reconciled spending."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from .brief import decode, phrase, require
from .workspace import Workspace


def configure(commands):
    parser = commands.add_parser("usage", help="Summarize distinct attempts and reconcile billed usage")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--bills", type=Path)
    parser.set_defaults(handler=usage)
    parser = commands.add_parser(
        "compare", help="Compare a solo run with a specialist team on one benchmark"
    )
    parser.add_argument("input", type=Path)
    parser.set_defaults(handler=lambda a: compare(decode(a.input.read_bytes())))


def compare(data):
    from .comparison import Benchmark, Cost, Trial, Work, compare_teams, select

    require(len(data) == 2, "INVALID_COMPARISON")
    trials = []
    for row in data:
        entry = dict(row)
        entry["benchmark"] = Benchmark(**entry["benchmark"])
        entry["cost"] = Cost(**entry["cost"])
        entry["work"] = tuple(Work(**w) for w in entry["work"])
        trials.append(Trial(**entry))
    if trials[0].benchmark != trials[1].benchmark:
        return {"comparable": False, "reason": "Different fixture, outputs, task, or rubric"}
    decision = select(compare_teams(*trials))
    return {
        "comparable": True,
        "selected": decision.selected.method if decision.selected else None,
        "reason": decision.reason,
        "runs": [
            {
                "method": t.method,
                "staffing": t.staffing,
                "quality": t.quality,
                "critical": t.critical,
                "corrections": t.corrections,
                "retries": t.retries,
                "seconds": t.elapsed_seconds,
                "ai_seconds": t.ai_seconds,
                "wait_seconds": t.wait_seconds,
                "human_seconds": t.human_seconds,
                "correction_seconds": t.correction_seconds,
                "cost_kind": t.cost.kind,
                "yen": t.cost.yen,
                "basis": t.cost.basis,
                "limitations": reasons,
            }
            for t, reasons in decision.comparison
        ],
    }


def usage(args):
    workspace = Workspace(args.workspace)
    state = workspace.read()
    records = {}
    with workspace.connect() as db:
        for row in db.execute("SELECT snapshot FROM log ORDER BY seq"):
            snapshot = workspace.unpack(row[0])
            for rec in snapshot.get("executions", {}).values():
                records[rec["run_id"]] = rec
    bills = {}
    if args.bills:
        invoice = decode(args.bills.read_bytes())
        bills = invoice["runs"]
        require(
            invoice["project_uid"] == state["project_uid"] and set(bills) <= records.keys(), "INVALID_BILL"
        )
    intervals = []
    runs = []
    total = Decimal(0)
    for key, r in records.items():
        bill = bills.get(key)
        elapsed = None
        if r.get("finished_at"):
            start, end = [datetime.fromisoformat(r[f]).timestamp() for f in ("started_at", "finished_at")]
            require(start <= end, "INVALID_INTERVAL")
            intervals.append((start, end))
            elapsed = round(end - start, 3)
        if bill:
            require(
                set(bill) == {"yen", "source"} and phrase(bill["source"]) and isinstance(bill["yen"], str),
                "INVALID_BILL",
            )
            amount = Decimal(bill["yen"])
            require(amount.is_finite() and amount >= 0, "INVALID_BILL")
            total += amount
        runs.append(
            dict(
                run=key,
                seconds=elapsed,
                bill=bill,
                **{
                    k: r.get(k)
                    for k in (
                        "host",
                        "model",
                        "role",
                        "status",
                        "attempt",
                        "tokens",
                        "stage",
                        "started_at",
                        "finished_at",
                    )
                },
            )
        )
    active = 0
    stop = 0
    for a, b in sorted(intervals):
        active += max(0, b - max(stop, a))
        stop = max(stop, b)
    span = stop - min(a for a, b in intervals) if intervals else 0
    return {
        "project_uid": state["project_uid"],
        "attempts": runs,
        "elapsed_seconds": round(span, 3),
        "active_seconds": round(active, 3),
        "summed_seconds": round(sum(b - a for a, b in intervals), 3),
        "gap_seconds": round(span - active, 3),
        "incomplete": len(runs) - len(intervals),
        "confirmed_yen": str(total) if runs and all(r["bill"] for r in runs) else None,
        "unpriced": sum(not r["bill"] for r in runs),
    }
