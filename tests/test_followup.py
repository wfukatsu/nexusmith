"""Fictional data only. No live connector or model is required."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pptx import Presentation
from cryptography.fernet import Fernet

from nexusmith.brief import ROOT, Problem, ROSTER, compute, decode, digest, encoded, load_roster
from nexusmith.bridge import check_return, render_local, transfer
from nexusmith.changes import source_holds
from nexusmith.inspection import inspect
from nexusmith.playbooks import GUIDES, playbook
from nexusmith.protection import model_access
from nexusmith.resources import PROVIDERS
from nexusmith.specialists import Host, assess
from nexusmith.workspace import Workspace
from tests.test_operations import command


class Followup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "case"
        self.w = Workspace(self.case)
        self.spec = decode((ROOT / "examples/maintenance.json").read_bytes())

    def start(self, *flags):
        path = self.root / "brief.json"
        path.write_bytes(encoded(self.spec))
        response = command(
            "run",
            path,
            "--customer",
            "sample",
            "--project",
            "pilot",
            "--mode",
            "Auto",
            "--out",
            self.case,
            *flags,
        )
        self.assertEqual(response["status"], "ok", response)
        return self.w.read()

    def receipt(self, provider, data, file="source.txt"):
        (self.w.inbox / file).write_bytes(data)
        return dict(
            project_uid=self.w.read()["project_uid"],
            provider=provider,
            account="test",
            resource="fixture",
            scope="internal",
            version="1",
            retrieved_at="2026-01-01T00:00:00+00:00",
            valid_until="2100-01-01T00:00:00+00:00",
            bindings={"line-1": "F-012"},
            file=file,
            digest=digest(data),
            revoked=False,
        )

    def submit(self, receipt, *args):
        (self.w.inbox / "receipt.json").write_bytes(encoded(receipt))
        return command("receive", self.case, "receipt.json", *args)["result"]

    def test_interrupted_host_downloads_need_new_observation(self):
        self.start()
        for provider in set(PROVIDERS) - {"nexus-architect", "scalar"}:
            with self.subTest(provider=provider):
                receipt = self.receipt(provider, b"Approved fictional quote")
                first = self.submit(receipt)
                self.assertIn("proposal.pptx#REC-001", first["locations"]["REC-001"])
                self.assertTrue(self.submit(receipt, "--interrupted")["held"])
                self.assertTrue(source_holds(self.w, self.w.read()))
                with self.assertRaisesRegex(Problem, "FRESH_RECEIPT_REQUIRED"):
                    self.submit(receipt)
                receipt["retrieved_at"] = "2026-01-02T00:00:00+00:00"
                self.assertEqual(self.submit(receipt)["ref"], first["ref"])
                self.assertTrue(self.submit(receipt)["reused"])
                self.assertFalse(source_holds(self.w, self.w.read()))
        self.assertEqual(len(self.w.read()["imports"]), 6)
        self.submit(dict(receipt, revoked=True))
        with self.assertRaisesRegex(Problem, "VERSION_CONFLICT"):
            self.submit(receipt)

    def test_architecture_holds_and_trace(self):
        self.start()
        finding = dict(id="UX-001", title="Slow retrieval", location="Checkout", verification="unverified")

        def content():
            return encoded(dict(schema_version=1, findings=[finding]))

        receipt = self.receipt("nexus-architect", content(), "audit.json")
        receipt["bindings"] = {"UX-001": "F-012"}
        self.assertTrue(self.submit(receipt)["held"])
        self.assertEqual(command("build", self.case)["status"], "needs_input")
        finding["verification"] = "verified"
        receipt.update(version="2", retrieved_at="2026-02-01T00:00:00+00:00", digest=digest(content()))
        (self.w.inbox / "audit.json").write_bytes(content())
        change = self.submit(receipt)
        self.assertNotIn("UX-001", change["unconfirmed"])
        self.assertIn("REC-001", change["affected"])
        self.assertTrue(self.submit(receipt)["reused"])
        self.assertEqual(command("build", self.case)["status"], "ok")
        ledger = decode(self.w.files(self.w.read()["bundle"])["ledger.json"])
        self.assertEqual(ledger["citations"][0]["bindings"]["UX-001"], "F-012")
        self.assertEqual(ledger["citations"][0]["version"], "2")
        self.assertEqual(ledger["entries"]["REC-001"]["basis_refs"], ["CR-001@1"])
        data = encoded(dict(schema_version=1, findings=[finding], withdrawn=["UX-001"]))
        (self.w.inbox / "audit.json").write_bytes(data)
        receipt.update(version="3", retrieved_at="2026-03-01T00:00:00+00:00", digest=digest(data))
        self.assertTrue(self.submit(receipt)["held"])

    def test_page_continuation_amount_and_note(self):
        self.start()
        (self.w.inbox / "table.pdf").write_bytes(b"synthetic-page-layout")
        lines = b"Item  Amount (thousand JPY)  Note\nA  1210  Net\n\fB  (1201)*  Rebate\n"
        with patch("nexusmith.reading.tool", side_effect=[b"Pages: 2", lines]):
            rows = command("extract", self.case, "table.pdf", "--offset", 2)["fragments"]
        cell = rows[0]["cells"][1]
        self.assertEqual(
            (cell["heading"], cell["unit"], cell["sign"], cell["scale"], cell["notes"]),
            ("Amount (thousand JPY)", "JPY", -1, 1000, ["Rebate"]),
        )
        self.assertTrue(rows[0]["continued_from_prior_page"])
        self.assertEqual(cell["header_locator"], "page-1/line-1")
        self.assertEqual(cell["locator"], "page-2/line-1/column-2")
        self.assertFalse(cell["calculation_allowed"])

    def test_catalog_and_legal_referral(self):
        with self.assertRaises(Problem):
            load_roster(b'{"O01":{},' + encoded(ROSTER)[1:])
        with self.assertRaisesRegex(Problem, "INVALID_ROSTER"):
            load_roster(encoded({k: v for k, v in ROSTER.items() if k != "Q01"}))
        with self.assertRaisesRegex(Problem, "UNDEFINED_ROLE"):
            load_roster(encoded(dict(ROSTER, O01=dict(ROSTER["O01"], check="Refer to B99."))))
        with patch.dict(GUIDES, {}, clear=True), self.assertRaisesRegex(Problem, "MISSING_PLAYBOOK"):
            playbook("D05")
        packet = dict(
            run_id="run", input_digest="hash", role={"role": "B07"}, evidence=[dict(ref="F-001@1")]
        )
        answer = dict(
            run_id="run",
            input_digest="hash",
            finding="Check the inspection requirement.",
            concerns=[],
            basis_refs=["F-001@1"],
            assumptions=[],
            counterevidence=["Inspection may be mandatory."],
            open_questions=["Which jurisdiction applies?"],
        )
        with self.assertRaises(Problem):
            assess(packet, answer)
        answer["counsel"] = dict(
            clause="7",
            version="v2",
            ref="F-001@1",
            recipient="in-house counsel",
            question="Does an inspection precede payment?",
        )
        self.assertEqual(assess(packet, answer)["counsel"]["clause"], "7")
        answer["counsel"]["ref"] = "F-002@1"
        with self.assertRaisesRegex(Problem, "COUNSEL_REFERRAL_REQUIRED"):
            assess(packet, answer)

    def test_editable_roadmap_and_return(self):
        self.spec["roadmap"] = [
            dict(id="M01", name="Pilot", period="Q1", after=[], basis="F-012"),
            dict(id="M02", name="Cutover", period="Q2", after=["M01"], basis="CR-001"),
        ]
        state = self.start()
        files = self.w.files(state["bundle"])
        self.assertFalse(inspect(files, self.spec, compute(self.spec), 1))
        ledger = decode(files["ledger.json"])
        self.assertIn("proposal.pptx#milestone.M02", ledger["entries"]["CR-001"]["used_in"])
        deck, links = transfer(state)
        raw = render_local(deck)
        checked = check_return(deck, raw, links)
        self.assertEqual(len(checked["locations"]), len(links["bindings"]))
        self.assertFalse(checked["warnings"])
        self.assertEqual(checked["delivery"], "held")
        self.assertEqual(
            command("forge", self.case, "--out", self.root / "out", "--local")["delivery"], "held"
        )
        state["versions"]["F-012"] += 1
        with self.assertRaisesRegex(Problem, "VALUE_MISMATCH"):
            check_return(transfer(state)[0], raw)
        edited = Presentation(BytesIO(raw))
        edited.slides[0].shapes[-1].left = -1
        stream = BytesIO()
        edited.save(stream)
        with self.assertRaisesRegex(Problem, "OUT_OF_BOUNDS"):
            check_return(deck, stream.getvalue())
        self.spec["roadmap"][0]["after"] = ["M02"]
        with self.assertRaisesRegex(Problem, "INVALID_ROADMAP"):
            compute(self.spec)

    def test_live_policy_only_narrows_permission(self):
        policy = self.root / "policy.json"
        rule = dict(
            project="pilot",
            customer="sample",
            purpose="internal_analysis",
            audience="internal",
            host="codex",
            model="demo",
            endpoint="default",
            roles=["B04"],
            scopes=["internal"],
        )
        policy.write_bytes(encoded([rule]))
        state = self.start("--model-policy", policy)
        with patch.dict("os.environ", {"OPENAI_BASE_URL": "default"}):
            model_access(state, Host("codex", "demo"), "B04")
            policy.write_bytes(encoded([dict(rule, model="other")]))
            for name in ("demo", "other"):
                with self.assertRaisesRegex(Problem, "MODEL_SCOPE_DENIED"):
                    model_access(self.w.read(), Host("codex", name), "B04")
            policy.unlink()
            with self.assertRaisesRegex(Problem, "MODEL_SCOPE_DENIED"):
                model_access(self.w.read(), Host("codex", "demo"), "B04")

    def test_screen_identifiers_and_combinations(self):
        path = self.root / "candidate.json"

        def check(text):
            path.write_bytes(
                encoded(
                    dict(procedure=text, identifiers=["Example Inc"], combinations=[["north", "hotel"]])
                )
            )
            return command("knowledge-screen", path)

        self.assertEqual(check("EXAMPLE-inc 21")["flags"], ["known_identifier", "number_or_address"])
        self.assertEqual(check("Hotel in the north")["flags"], ["identifying_combination"])
        result = check("Reconcile the proposal with the invoice.")
        self.assertEqual(result["next"], "independent_review")
        self.assertFalse(result["approved"])

    def test_both_hosts_cover_every_role_without_implicit_human_scores(self):
        path = ROOT.parent / "reports/acceptance-20261225/trials.json"
        result = command("scorecard", path)
        self.assertEqual(result["sessions"], 176)
        self.assertEqual(result["untested"], [])
        self.assertEqual(result["passed"], [])
        self.assertEqual(len(result["unrated"]), 83)
        rows = decode(path.read_bytes())["benchmark_trials"]
        for role in ROSTER:
            self.assertEqual({r["host"] for r in rows if r["role"] == role}, {"codex", "claude"})

    def test_revoked_policy_blocks_dispatch_after_reservation(self):
        from nexusmith.parallel import Coordinator
        from tests.test_parallel import RecordingHost

        policy = self.root / "policy.json"
        rule = dict(
            project="pilot",
            customer="sample",
            purpose="internal_analysis",
            audience="internal",
            host="test",
            model="fixture",
            endpoint="default",
            roles=list(ROSTER),
            scopes=["internal"],
        )
        policy.write_bytes(encoded([rule]))
        self.start("--model-policy", policy, "--defer-build")
        host = RecordingHost()
        original = self.w.transact

        def revoke(req, operation):
            saved = original(req, operation)
            if req["action"] == "task.run":
                policy.write_bytes(encoded([]))
            return saved

        with (
            patch.dict("os.environ", {"ANTHROPIC_BASE_URL": "default"}),
            patch.object(self.w, "transact", revoke),
        ):
            outcome = Coordinator(self.w, host, jobs=1).execute()
            self.assertNotEqual(outcome["status"], "ok")
            self.assertFalse(host.calls)
            retried = Coordinator(self.w, host, jobs=1, retry_failed=True).execute()
            self.assertNotEqual(retried["status"], "ok")
            self.assertFalse(host.calls)

    def test_sealed_marker_stays_out_of_denials_logs_and_other_cases(self):
        from tests.test_parallel import RecordingHost
        from nexusmith.parallel import Coordinator

        marker = "DEMO-CUSTOMER-ONLY-9125"
        self.spec["title"] = marker
        with patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())):
            self.start("--sealed", "--defer-build")
            host = RecordingHost()
            with self.assertNoLogs("nexusmith", level="INFO"):
                response = Coordinator(self.w, host, jobs=1).execute()
            self.assertFalse(host.calls)
            self.assertNotIn(marker.encode(), encoded(response["issues"]))
            for path in self.case.rglob("*"):
                if path.is_file():
                    self.assertNotIn(marker.encode(), path.read_bytes())
        separate = self.root / "independent"
        command("demo", "--out", separate)
        self.assertNotIn(marker.encode(), encoded(Workspace(separate).read()))
        for path in separate.rglob("*"):
            if path.is_file():
                self.assertNotIn(marker.encode(), path.read_bytes())

    def test_evaluation_resumes_and_masks_hosts(self):
        out = self.root / "campaign"

        def run(model="fictional"):
            return command(
                "benchmark-suite",
                "--host",
                "codex",
                "--model",
                model,
                "--roles",
                "A01",
                "Q01",
                "--max-runs",
                "1",
                "--out",
                out,
                *(["--resume"] if out.exists() else []),
            )

        answer = dict(
            finding="Insufficient data",
            refs=["F-001"],
            counterexample="Manual queue",
            missing="Timings",
            escalation="Confirm with owner",
        )
        with (
            patch.object(Host, "check"),
            patch.object(Host, "structured", return_value=(answer, {})) as fake,
        ):
            self.assertEqual(run()["remaining"], 1)
            with self.assertRaisesRegex(Problem, "PLAN_MISMATCH"):
                run("different")
            self.assertEqual(run()["remaining"], 0)
            self.assertEqual(run()["launched"], 0)
            self.assertEqual(fake.call_count, 2)
        pack = self.root / "pack"
        result = command("scorecard", *sorted(out.glob("*/trial-*.json")), "--review-pack", pack)
        self.assertEqual(result["missing_host_coverage"]["A01"], ["claude"])
        self.assertFalse(result["passed"])
        self.assertNotIn(b"codex", (pack / "answers.json").read_bytes())
        self.assertEqual(len(decode((pack / "ratings.json").read_bytes())), 2)

    def test_scan_and_runtime_matrix_must_match_candidate(self):
        root = ROOT.parent
        folder = self.root / "candidate"
        sha = command("candidate", root, "--out", folder)["sha256"]
        bom = decode((folder / "sbom.cdx.json").read_bytes())
        self.assertTrue(all(c["purl"].startswith("pkg:pypi/") for c in bom["components"]))
        hosts = ["codex@1/test/python3.11", "claude@2/test/python3.11"]
        scan = dict(
            sha256=sha,
            database_version="test",
            report="fixture",
            scan_complete=True,
            licenses_ok=False,
            origin_verified=False,
            content_clean=False,
            findings=[],
        )
        rows = [
            dict(host=h, old_case="old", action=a, sha256=sha, proof="fixture", passed=True)
            for h in hosts
            for a in ("install", "upgrade", "recover", "rollback")
        ]
        path = self.root / "evidence.json"
        path.write_bytes(encoded(dict(hosts=hosts, old_cases=["old"], sha256=sha, scan=scan, runs=rows)))
        checked = self.root / "checked"
        verified = command("candidate", root, "--out", checked, "--evidence", path)
        self.assertNotIn("incomplete compatibility matrix", verified["blockers"])
        self.assertEqual(verified["distribution"], "held")
        self.assertTrue(command("candidate", root, "--check", checked, "--evidence", path)["checked"])
        rows[0]["sha256"] = "mismatch"
        path.write_bytes(encoded(dict(hosts=hosts, old_cases=["old"], sha256=sha, scan=scan, runs=rows)))
        with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
            command("candidate", root, "--check", checked, "--evidence", path)
