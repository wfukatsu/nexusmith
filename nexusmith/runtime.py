"""Atomic phase budgets and recovery journal in the dispatch database."""
from dataclasses import dataclass

from .delivery import Blocked, digest


@dataclass(frozen=True)
class Commit:
    change: str
    base: int
    approval: str
    intent: str
    tasks: tuple[str, ...]


def _amounts(values):
    if not values or any(not k or type(v) is not int or v < 0 for k, v in values.items()):
        raise ValueError("require non-negative integer amounts and units")


class Runtime:
    def __init__(self, dispatch, *, approve):
        self.dispatch = dispatch
        self.project = dispatch.project
        self.approve = approve
        with dispatch._write() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS limits_by_scope(
                project TEXT, scope TEXT, unit TEXT, ceiling INTEGER NOT NULL,
                PRIMARY KEY(project, scope, unit))""")
            db.execute("""CREATE TABLE IF NOT EXISTS reservations(
                project TEXT, run TEXT, scope TEXT, unit TEXT, amount INTEGER NOT NULL,
                actual INTEGER, state TEXT NOT NULL, evidence TEXT,
                PRIMARY KEY(project, run, scope, unit))""")
            db.execute("""CREATE TABLE IF NOT EXISTS commits(
                project TEXT, change_id TEXT, version INTEGER, fingerprint TEXT,
                PRIMARY KEY(project, change_id), UNIQUE(project, version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS consumed(
                project TEXT, approval TEXT, change_id TEXT, PRIMARY KEY(project, approval))""")
            db.execute("""CREATE TABLE IF NOT EXISTS followups(
                project TEXT, change_id TEXT, task TEXT, PRIMARY KEY(project, change_id, task))""")

    def configure(self, workflow, project_limits, workflow_limits):
        _amounts(project_limits)
        _amounts(workflow_limits)
        if project_limits.keys() != workflow_limits.keys():
            raise ValueError("inconsistent dimensions")
        with self.dispatch._write() as db:
            for scope, values in (("project", project_limits), ("workflow/" + workflow, workflow_limits)):
                db.executemany("""INSERT INTO limits_by_scope VALUES(?,?,?,?)
                    ON CONFLICT(project,scope,unit) DO UPDATE SET ceiling=excluded.ceiling""",
                    ((self.project, scope, k, v) for k, v in values.items()))

    def _balance(self, db, scope):
        rows = db.execute("""SELECT l.unit, l.ceiling - COALESCE(SUM(COALESCE(r.actual,r.amount)),0)
                             FROM limits_by_scope l LEFT JOIN reservations r USING(project,scope,unit)
                             WHERE l.project=? AND l.scope=? GROUP BY l.unit,l.ceiling""",
                          (self.project, scope))
        return dict(rows)

    def remaining(self, workflow, dimension):
        with self.dispatch._write() as db:
            return tuple(self._balance(db, scope)[dimension] for scope in ("project", "workflow/" + workflow))

    def _ensure_reconciled(self, db):
        pending = db.execute("""SELECT op FROM operations WHERE project=?
            AND state IN ('unknown','held','executing') ORDER BY op LIMIT 1""", (self.project,)).fetchone()
        if pending:
            raise Blocked(f"reconcile {pending['op']} before resume")

    def start(self, workflow, task, run, expires, amounts, *, resuming=False):
        _amounts(amounts)
        with self.dispatch._write() as db:
            if resuming:
                self._ensure_reconciled(db)
            if self.dispatch.clock() >= expires:
                raise Blocked("expired run")
            for scope in ("project", "workflow/" + workflow):
                balance = self._balance(db, scope)
                overrun = db.execute("""SELECT 1 FROM reservations
                    WHERE project=? AND scope=? AND actual>amount LIMIT 1""", (self.project, scope)).fetchone()
                if (overrun or amounts.keys() != balance.keys()
                        or any(v > balance[k] for k, v in amounts.items())):
                    raise Blocked(f"check budget: {scope}")
                db.executemany("""INSERT INTO reservations(project,run,scope,unit,amount,state)
                    VALUES(?,?,?,?,?,'reserved')""",
                    ((self.project, run, scope, k, v) for k, v in amounts.items()))
            return self.dispatch._start(db, task, run, expires)

    def settle(self, run, actual, *, evidence=None):
        if actual is not None:
            _amounts(actual)
        with self.dispatch._write() as db:
            rows = db.execute("SELECT * FROM reservations WHERE project=? AND run=?",
                              (self.project, run)).fetchall()
            if not rows or (actual is not None and {r["unit"] for r in rows} != actual.keys()):
                raise ValueError("unreserved run or missing dimension")
            if rows[0]["state"] == "settled":
                if actual is None or any(r["actual"] != actual[r["unit"]] for r in rows):
                    raise Blocked("inconsistent settlement")
                return
            if actual is None:
                db.execute("UPDATE reservations SET state='unknown' WHERE project=? AND run=?",
                           (self.project, run))
            else:
                if rows[0]["state"] == "unknown" and not evidence:
                    raise Blocked("cost reconciliation required")
                db.executemany("""UPDATE reservations SET state='settled',actual=?,evidence=?
                    WHERE project=? AND run=? AND unit=?""",
                    ((v, evidence, self.project, run, k) for k, v in actual.items()))
            # Interrupted and settled attempts cannot be used to initiate new writes.
            db.execute("UPDATE runs SET expires=MIN(expires,?) WHERE project=? AND run=?",
                       (self.dispatch.clock(), self.project, run))

    def recover(self, change):
        """Replay a host-authorized commit marker, its approval and follow-up queue together."""
        key = (self.project, change.change)
        fingerprint = digest(change.base, change.approval, change.intent, change.tasks)
        with self.dispatch._write() as db:
            self._ensure_reconciled(db)
            stored = db.execute("SELECT * FROM commits WHERE project=? AND change_id=?", key).fetchone()
            if stored:
                if stored["fingerprint"] != fingerprint:
                    raise Blocked("different recovery intent")
                return stored["version"]
            head = db.execute("SELECT MAX(version) FROM commits WHERE project=?", (self.project,)).fetchone()[0]
            used = db.execute("SELECT 1 FROM consumed WHERE project=? AND approval=?",
                              (self.project, change.approval)).fetchone()
            if used or (head is not None and head != change.base) or not self.approve(change):
                raise Blocked("stale revision or invalid approval")
            db.execute("INSERT INTO commits VALUES(?,?,?,?)", (*key, change.base + 1, fingerprint))
            db.execute("INSERT INTO consumed VALUES(?,?,?)", (self.project, change.approval, change.change))
            db.executemany("INSERT INTO followups VALUES(?,?,?)", ((*key, task) for task in change.tasks))
            return change.base + 1

    def counts(self):
        with self.dispatch._write() as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {table} WHERE project=?", (self.project,)).fetchone()[0]
                         for table in ("commits", "consumed", "followups"))
