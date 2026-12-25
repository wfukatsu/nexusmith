"""Single-host dispatch reference. The trusted host supplies the connector and policy."""
import fcntl
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


class Blocked(RuntimeError):
    pass


@dataclass(frozen=True)
class Lease:
    task_id: str
    run_id: str
    generation: int


@dataclass(frozen=True)
class Operation:
    operation_id: str
    action: str
    destination: str
    purpose: str
    payload: str


@dataclass(frozen=True)
class Connector:
    send: Callable[[Operation, str | None], str]
    idempotent: bool = False
    lookup: Callable[[Operation], tuple[str, str | None]] | None = None


def digest(*fields):
    return sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


class Dispatch:
    def __init__(self, path, project_uid, *, clock, authorize, authorize_lookup=None):
        self.path = Path(path).resolve()
        self.project = project_uid
        self.clock = clock
        self.authorize = authorize
        self.authorize_lookup = authorize if authorize_lookup is None else authorize_lookup
        with self._write() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                project TEXT, task TEXT, run TEXT, generation INTEGER, expires REAL NOT NULL,
                PRIMARY KEY(project, task, generation), UNIQUE(project, run))""")
            db.execute("""CREATE TABLE IF NOT EXISTS operations (
                project TEXT, op TEXT, purpose TEXT NOT NULL, intent TEXT NOT NULL,
                state TEXT NOT NULL, receipt TEXT, run TEXT, generation INTEGER,
                idempotent INTEGER, can_lookup INTEGER,
                PRIMARY KEY(project, op), UNIQUE(project, purpose))""")

    @contextmanager
    def _write(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    @contextmanager
    def _exclusive(self, op):
        # Serialise reconciliation with a live sender without holding a DB
        # transaction over I/O. Never unlink a lock file while it can be used.
        key = digest(self.project, op.operation_id)
        with self.path.with_name(f"{self.path.name}-{key}.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Blocked(f"{op.operation_id}: in progress") from exc
            yield key

    def _latest(self, db, task):
        return db.execute("""SELECT * FROM runs WHERE project=? AND task=?
                             ORDER BY generation DESC LIMIT 1""", (self.project, task)).fetchone()

    def start(self, task_id, run_id, expires):
        with self._write() as db:
            return self._start(db, task_id, run_id, expires)

    def _start(self, db, task_id, run_id, expires):
        last = self._latest(db, task_id)
        generation = last["generation"] + 1 if last else 1
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?)",
                   (self.project, task_id, run_id, generation, expires))
        return Lease(task_id, run_id, generation)

    def _check(self, db, lease, op):
        latest = self._latest(db, lease.task_id)
        if (not latest or latest["run"] != lease.run_id
                or latest["generation"] != lease.generation or not self.authorize(op)
                or not self.clock() < latest["expires"]):
            raise Blocked(f"{op.operation_id}: invalid lease or authorization")

    def _row(self, db, op):
        return db.execute("SELECT * FROM operations WHERE project=? AND op=?",
                          (self.project, op)).fetchone()

    def status(self, operation_id):
        with self._write() as db:
            row = self._row(db, operation_id)
            return row["state"] if row else None

    def _match(self, db, op, *, create=False):
        # Purpose is a stable business identity assigned before retries.
        if not all((op.operation_id, op.action, op.destination, op.purpose)):
            raise ValueError("missing operation identity")
        purpose = digest(op.action, op.destination, op.purpose)
        intent = digest(purpose, op.payload)
        if create:
            db.execute("""INSERT INTO operations(project,op,purpose,intent,state)
                          VALUES (?,?,?,?,'prepared') ON CONFLICT DO NOTHING""",
                       (self.project, op.operation_id, purpose, intent))
        row = db.execute("SELECT * FROM operations WHERE project=? AND purpose=?",
                         (self.project, purpose)).fetchone()
        if not row or row["op"] != op.operation_id or row["intent"] != intent:
            reference = row["op"] if row else op.operation_id
            raise Blocked(f"{reference}: verify the original operation and intent")
        return row

    def _finish(self, op, state, receipt=None):
        with self._write() as db:
            db.execute("UPDATE operations SET state=?, receipt=? WHERE project=? AND op=?",
                       (state, receipt, self.project, op.operation_id))

    def execute(self, lease, op, connector):
        with self._exclusive(op) as key:
            with self._write() as db:
                self._check(db, lease, op)
                row = self._match(db, op, create=True)
                if row["state"] == "succeeded":
                    return row["receipt"]
                claim = db.execute("""UPDATE operations
                    SET state='executing',run=?,generation=?,idempotent=?,can_lookup=?
                    WHERE project=? AND op=? AND state IN ('prepared','rejected')""",
                    (lease.run_id, lease.generation, connector.idempotent,
                     connector.lookup is not None, self.project, op.operation_id))
                if claim.rowcount != 1:
                    raise Blocked(f"{op.operation_id}: reconcile before sending")
            # Commit the claim before starting any external call. A crash at
            # any point after commit requires reconciliation on restart.
            try:
                with self._write() as db:
                    self._check(db, lease, op)
            except Blocked:
                self._finish(op, "rejected")
                raise
            try:
                receipt = connector.send(op, key if connector.idempotent else None)
                if not isinstance(receipt, str) or not receipt:
                    raise ValueError("missing receipt")
            except Exception:
                self._finish(op, "unknown")
                raise
            self._finish(op, "succeeded", receipt)
            return receipt

    def reconcile(self, op, connector):
        with self._exclusive(op):
            if not self.authorize_lookup(op):
                raise Blocked(f"{op.operation_id}: lookup not authorized")
            with self._write() as db:
                row = self._match(db, op)
                if row["state"] not in ("unknown", "held", "executing"):
                    return row["receipt"]
            # Lookup must prove absence, including pending requests. A search
            # with zero hits is inconclusive. No write is made by this method.
            if connector.lookup:
                try:
                    outcome, receipt = connector.lookup(op)
                except Exception as exc:
                    self._finish(op, "held")
                    raise Blocked(f"{op.operation_id}: verify outcome manually") from exc
                if outcome == "created" and isinstance(receipt, str) and receipt:
                    self._finish(op, "succeeded", receipt)
                    return receipt
                if outcome == "absent" and receipt is None:
                    self._finish(op, "rejected")
                    return None
            self._finish(op, "held")
            raise Blocked(f"{op.operation_id}: verify outcome manually at {op.destination}")
