import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from nexusmith.delivery import Blocked, Connector, Dispatch, Operation
from nexusmith.runtime import Commit, Runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "runtime.sqlite"
        self.now = 1
        self.intent = Commit("CHG-1", 17, "APR-1", "intent-1", ("review", "produce"))
        self.runtime = self.session()

    def session(self, path=None):
        dispatch = Dispatch(path or self.path, "A", clock=lambda: self.now, authorize=lambda op: True)
        return Runtime(dispatch, approve=lambda change: change == self.intent)

    def limits(self, project=1000, workflow=1000):
        self.runtime.configure("W", {"JPY": project, "tokens": 500},
                              {"JPY": workflow, "tokens": 400})

    def start(self, session, run, amount=700):
        return session.start("W", "task-" + run, run, 10, {"JPY": amount, "tokens": 50})

    def test_at46_one_insufficient_scope_rolls_back_everything(self):
        for i, limits in enumerate(((500, 1000), (1000, 500))):
            self.limits(*limits)
            with self.assertRaises(Blocked):
                self.start(self.runtime, f"run-{i}")
            self.assertEqual(self.runtime.remaining("W", "JPY"), limits)
            self.assertEqual(self.runtime.remaining("W", "tokens"), (500, 400))
        self.limits()
        self.assertEqual(self.start(self.runtime, "run-0").generation, 1)

    def test_at46_concurrent_reservation_and_idempotent_settlement(self):
        self.limits()
        barrier = Barrier(2)
        def run(name):
            session = self.session()
            barrier.wait(timeout=5)
            try:
                return self.start(session, name)
            except Blocked:
                return None
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(run, ["r1", "r2"]))
        winner, = [lease for lease in results if lease]
        self.assertEqual(self.runtime.remaining("W", "JPY"), (300, 300))
        for _ in range(2):
            self.session().settle(winner.run_id, {"JPY": 400, "tokens": 40})
        self.assertEqual(self.runtime.remaining("W", "JPY"), (600, 600))
        self.assertEqual(self.runtime.remaining("W", "tokens"), (460, 360))
        with self.assertRaises(Blocked):
            self.runtime.settle(winner.run_id, {"JPY": 0, "tokens": 0})

    def test_at46_unknown_cost_cancel_and_overrun(self):
        self.limits()
        self.start(self.runtime, "r")
        self.runtime.settle("r", None)
        self.assertEqual(self.session().remaining("W", "JPY"), (300, 300))
        with self.assertRaises(Blocked):
            self.runtime.settle("r", {"JPY": 0, "tokens": 0})
        self.runtime.settle("r", {"JPY": 0, "tokens": 0}, evidence="confirmed cancelled")
        self.assertEqual(self.runtime.remaining("W", "JPY"), (1000, 1000))
        self.start(self.runtime, "r2")
        self.runtime.settle("r2", {"JPY": 720, "tokens": 40})
        self.assertEqual(self.runtime.remaining("W", "JPY"), (280, 280))
        with self.assertRaises(Blocked):
            self.start(self.runtime, "r3", 50)

    def test_at50_recovery_race_and_lost_commit_reply(self):
        barrier = Barrier(2)
        def resume(_):
            session = self.session()
            barrier.wait(timeout=5)
            return session.recover(self.intent)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(resume, range(2))), [18, 18])
        self.assertEqual(self.session().recover(self.intent), 18)
        self.assertEqual(self.runtime.counts(), (1, 1, 2))
        with self.assertRaises(Blocked):
            self.runtime.recover(Commit("CHG-1", 17, "APR-1", "altered", ("review",)))
        self.assertEqual(self.runtime.counts(), (1, 1, 2))

    def test_at50_interruption_before_followups_rolls_back_approval_and_revision(self):
        with self.runtime.dispatch._write() as db:
            db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON followups
                        BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
            self.runtime.recover(self.intent)
        self.assertEqual(self.session().counts(), (0, 0, 0))
        with self.runtime.dispatch._write() as db:
            db.execute("DROP TRIGGER interrupt")
        self.assertEqual(self.session().recover(self.intent), 18)
        self.assertEqual(self.runtime.counts(), (1, 1, 2))

    def test_at50_migrate_during_unknown_outcome_and_expired_run(self):
        calls = []
        def timeout(op, key):
            calls.append(op.operation_id)
            self.now = 10
            raise TimeoutError()
        self.limits()
        lease = self.start(self.runtime, "r")
        op = Operation("OP-1", "issue", "internal", "case-1", "body")
        with self.assertRaises(TimeoutError):
            self.runtime.dispatch.execute(lease, op, Connector(timeout))
        migrated = self.path.with_name("migrated.sqlite")
        source, target = sqlite3.connect(self.path), sqlite3.connect(migrated)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        session = self.session(migrated)
        with self.assertRaisesRegex(Blocked, "OP-1"):
            session.recover(self.intent)
        with self.assertRaisesRegex(Blocked, "OP-1"):
            session.start("W", "task-r", "next", 20, {"JPY": 100, "tokens": 10}, resuming=True)
        with self.assertRaises(Blocked):
            session.dispatch.execute(lease, op, Connector(timeout))
        self.assertEqual(session.counts(), (0, 0, 0))
        session.dispatch.reconcile(op, Connector(timeout, lookup=lambda _: ("created", "R-1")))
        self.assertEqual(session.recover(self.intent), 18)
        self.assertEqual(session.start("W", "task-r", "next", 20, {"JPY": 100, "tokens": 10},
                                       resuming=True).generation, 2)
        self.assertEqual(session.counts(), (1, 1, 2))
        self.assertEqual(calls, ["OP-1"])
