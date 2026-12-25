import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

from nexusmith.delivery import Blocked, Connector, Dispatch, Lease, Operation


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "operations.sqlite"
        self.now = 10
        self.allow = True
        self.sends = []
        self.store = self.session()
        self.lease = self.store.start("TASK-001", "RUN-001", expires=30)
        self.op = Operation("OP-001", "internal.issue", "team/repo", "case-1", "approved body")
        self.connector = Connector(self.send, idempotent=True)

    def session(self):
        return Dispatch(self.path, "project-a", clock=lambda: self.now,
                        authorize=lambda op: self.allow and op == self.op)

    def send(self, op, key):
        self.sends.append((op, key))
        return "receipt-001"

    def test_at39_only_one_session_can_send(self):
        barrier = Barrier(2)
        def run():
            session = self.session()
            barrier.wait(timeout=5)
            try:
                return session.execute(self.lease, self.op, self.connector)
            except Blocked:
                return None
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: run(), range(2)))
        self.assertIn("receipt-001", outcomes)
        self.assertEqual(len(self.sends), 1)
        self.assertTrue(self.sends[0][1])
        self.assertEqual(self.session().execute(self.lease, self.op, self.connector), "receipt-001")
        self.assertEqual(len(self.sends), 1)

    def test_at39_inflight_operation_excludes_replacement_run(self):
        started, finish = Event(), Event()
        def delayed(op, key):
            started.set()
            finish.wait(timeout=5)
            return self.send(op, key)
        with ThreadPoolExecutor(1) as pool:
            attempt = pool.submit(self.store.execute, self.lease, self.op, Connector(delayed))
            self.assertTrue(started.wait(timeout=5))
            try:
                other = self.session()
                new = other.start("TASK-001", "RUN-002", expires=40)
                with self.assertRaises(Blocked):
                    other.execute(new, self.op, self.connector)
                with self.assertRaises(Blocked):
                    other.reconcile(self.op, Connector(self.send, lookup=lambda op: ("absent", None)))
            finally:
                finish.set()
            self.assertEqual(attempt.result(timeout=5), "receipt-001")
        self.assertEqual(len(self.sends), 1)

    def test_at40_generation_run_deadline_and_rights(self):
        self.now = 30
        with self.assertRaises(Blocked):
            self.store.execute(self.lease, self.op, self.connector)
        new = self.session().start("TASK-001", "RUN-002", expires=50)
        for invalid in (self.lease, Lease("TASK-001", "RUN-002", 1),
                        Lease("TASK-001", "other", new.generation)):
            with self.assertRaises(Blocked):
                self.store.execute(invalid, self.op, self.connector)
        self.allow = False
        with self.assertRaises(Blocked):
            self.store.execute(new, self.op, self.connector)
        self.assertFalse(self.sends)

    def test_at40_revocation_between_claim_and_send(self):
        permission = iter([True, False])
        worker = Dispatch(self.path, "project-a", clock=lambda: self.now,
                          authorize=lambda op: next(permission))
        with self.assertRaises(Blocked):
            worker.execute(self.lease, self.op, self.connector)
        self.assertEqual(worker.status("OP-001"), "rejected")
        self.assertFalse(self.sends)

    def test_at40_interrupted_sender_must_reconcile_after_restart(self):
        def stopped(op, key):
            raise SystemExit()
        with self.assertRaises(SystemExit):
            self.store.execute(self.lease, self.op, Connector(stopped))
        other = self.session()
        self.assertEqual(other.status("OP-001"), "executing")
        with self.assertRaises(Blocked):
            other.execute(self.lease, self.op, self.connector)
        with self.assertRaisesRegex(Blocked, "OP-001.*manually"):
            other.reconcile(self.op, Connector(self.send, lookup=lambda op: ("unknown", None)))
        self.assertEqual(other.status("OP-001"), "held")
        self.assertFalse(self.sends)

    def test_unknown_needs_positive_evidence_before_retry(self):
        def timeout(op, key):
            self.sends.append((op, key))
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.store.execute(self.lease, self.op, Connector(timeout))
        other = self.session()
        with self.assertRaisesRegex(Blocked, "OP-001"):
            other.reconcile(self.op, self.connector)
        self.assertEqual(other.status("OP-001"), "held")
        with self.assertRaises(Blocked):
            other.execute(self.lease, self.op, self.connector)
        self.assertEqual(len(self.sends), 1)
        other.reconcile(self.op, Connector(self.send, lookup=lambda op: ("absent", None)))
        self.allow = False
        with self.assertRaises(Blocked):
            other.execute(self.lease, self.op, self.connector)
        self.allow = True
        other.execute(self.lease, self.op, self.connector)
        self.assertEqual(len(self.sends), 2)

    def test_new_id_or_payload_cannot_bypass_unknown(self):
        def timeout(op, key):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.store.execute(self.lease, self.op, Connector(timeout))
        self.allow = False
        with self.assertRaises(Blocked):
            self.store.reconcile(self.op, Connector(self.send, lookup=lambda op: self.fail("lookup")))
        self.assertEqual(self.store.status("OP-001"), "unknown")
        other = Dispatch(self.path, "project-a", clock=lambda: self.now, authorize=lambda op: True)
        for op in (Operation("OP-002", "internal.issue", "team/repo", "case-1", "retry"),
                   Operation("OP-001", "internal.issue", "team/repo", "changed", "modified")):
            with self.assertRaises(Blocked):
                other.execute(self.lease, op, self.connector)
        other.reconcile(self.op, Connector(self.send, lookup=lambda op: ("created", "id-9")))
        self.assertEqual(other.execute(self.lease, self.op, self.connector), "id-9")
        self.assertFalse(self.sends)
