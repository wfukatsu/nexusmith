import json
import sys
import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from nexusmith.artifacts import Artifact, Confirmation
from nexusmith.brief import ROOT, Problem
from nexusmith.distribution import assemble, verification_inputs
from nexusmith.project import Project
from nexusmith.release import (
    Component,
    ExceptionReview,
    Finding,
    Release,
    Run,
    Scan,
    assess,
    evidence,
)
from tests.test_operations import command
from tests.test_project import CHANGE, EDITOR, HUMAN, SESSIONS, SOURCE, example


def archive(name="nexusmith/example.py", data=b"ok"):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr(name, data)
    return out.getvalue()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.bundle = archive()
        digest = sha256(self.bundle).hexdigest()
        hosts = ("claude-code@fixture-1", "codex@fixture-1")
        self.release = Release("fixture-1", "commit-1", digest, ("nexusmith/example.py",),
                               (Component("test-lib", "1.2", "MIT"),), hosts, ("case-v1",))
        self.scan = Scan(digest, "db@1", "scan@1", True, True, True, True)
        self.runs = tuple(Run(digest, host, "case-v1", action, True, "proof-" + action)
                          for host in hosts for action in ("install", "upgrade", "recover", "rollback"))

    def gate(self, **changes):
        args = {"release": self.release, "bundle": self.bundle, "scan": self.scan,
                    "runs": self.runs, "today": "2026-12-24"}
        return assess(**dict(args, **changes))

    def test_diagnostics_separate_optional_tools_from_distribution_holds(self):
        from importlib.metadata import PackageNotFoundError

        with patch("nexusmith.distribution.shutil.which", return_value=None), \
                patch("subprocess.Popen", side_effect=AssertionError("unexpected host")):
            with patch("nexusmith.distribution.distribution") as package:
                package.return_value.version = "0.1.0"
                package.return_value.requires = ["Pillow>=11"]
                with patch("nexusmith.distribution.inventory", return_value=(
                    (Component("pillow", "13.0.0", "fixture"),), []
                )):
                    report = command("doctor")
                    self.assertEqual((report["status"], report["roles"]), ("ok", 83))
                    self.assertTrue(report["pillow"]["in_reviewed_range"])
                    self.assertEqual(report["distribution"], "held")
                    needed = command("doctor", "--require", "film", "--require", "claude")
                    self.assertEqual(needed["status"], "needs_input")
                    self.assertEqual(needed["required_but_missing"], ["claude", "ffmpeg", "ffprobe"])
                package.side_effect = PackageNotFoundError("fixture")
                missing = command("doctor")
                self.assertEqual(missing["status"], "needs_input")
                self.assertIsNone(missing["pillow"]["in_reviewed_range"])
                self.assertEqual(missing["authorization"], "none")

    def test_mit_notice_is_in_the_plugin_and_inventory(self):
        root = Path(__file__).resolve().parents[1]
        license_text = (root / "LICENSE").read_bytes()
        release, bundle, inventory = assemble(root)
        self.assertIn("LICENSE", release.files)
        self.assertIn(b"Copyright (c) 2026", license_text)
        self.assertIn(b"permission notice shall be included", license_text)
        self.assertEqual(json.loads(inventory)["files"]["LICENSE"], sha256(license_text).hexdigest())
        with ZipFile(BytesIO(bundle)) as archive:
            self.assertEqual(archive.read("LICENSE"), license_text)
            self.assertIn(b'license = "MIT"', archive.read("pyproject.toml"))

    def test_candidate_requires_exact_directory_contents_without_following_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            folder = parent / "candidate"
            command("candidate", ROOT.parent, "--out", folder)

            def rejected(path=folder):
                with self.assertRaisesRegex(Problem, "CANDIDATE_MISMATCH"):
                    command("candidate", ROOT.parent, "--check", path)

            alias = parent / "alias"
            alias.symlink_to(folder, target_is_directory=True)
            rejected(alias)
            extra = folder / ".extra"
            extra.write_text("unrelated")
            rejected()
            extra.unlink()
            extra.mkdir()
            rejected()
            extra.rmdir()
            for target in (folder / "plugin.zip", parent / "absent"):
                extra.symlink_to(target)
                rejected()
                extra.unlink()

            for path in sorted(folder.iterdir()):
                with self.subTest(file=path.name):
                    saved = path.rename(parent / path.name)
                    rejected()
                    path.symlink_to(saved)
                    rejected()
                    path.unlink()
                    path.write_bytes(saved.read_bytes() + b" ")
                    rejected()
                    saved.replace(path)
            self.assertTrue(command("candidate", ROOT.parent, "--check", folder)["checked"])

    def test_pillow_hold_does_not_depend_on_a_scanner_claim(self):
        for version in ("12.3.0", "13.0.0"):
            release = replace(self.release, components=(Component("Pillow", version, "MIT-CMU"),))
            blocker = "unresolved: CVE-2026-137940"
            self.assertIn(blocker, self.gate(release=release))
            scan = replace(self.scan, findings=(Finding("CVE-2026-137940", "Recheck", None),))
            self.assertEqual(self.gate(release=release, scan=scan).count(blocker), 1)

    def test_installed_scan_coverage_is_checked_per_python(self):
        source = Path(__file__).resolve().parents[1] / "reports/acceptance-20261225"
        saved = json.loads((source / "evidence.json").read_text())
        runtime = f"{sys.version_info.major}.{sys.version_info.minor}"
        fixture = source / f"sbom-{runtime}.cdx.json"
        components = tuple(
            Component(c["name"], c["version"], "fixture")
            for c in json.loads(fixture.read_text())["components"]
        ) if fixture.exists() else self.release.components
        release = replace(self.release, sha256=saved["sha256"], components=components)
        _, clean, _ = verification_inputs(release, source / "evidence.json")
        self.assertTrue(clean.scan_complete, clean.coverage_errors)
        self.assertFalse(clean.licenses_ok)
        self.assertFalse(clean.origin_verified)
        self.assertFalse(clean.content_clean)
        self.assertEqual([f.identifier for f in clean.findings], ["CVE-2026-137940"])
        if fixture.exists():
            different = replace(release, components=components[1:])
            _, wrong, _ = verification_inputs(different, source / "evidence.json")
            self.assertFalse(wrong.scan_complete)
            self.assertIn("not installed", " ".join(wrong.coverage_errors))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            saved["scan"]["findings"] = []
            path = folder / "evidence.json"
            path.write_text(json.dumps(saved))
            for file in source.glob("sbom-*.cdx.json"):
                (folder / file.name).write_bytes(file.read_bytes())

            def check(mutate):
                report = json.loads((source / "scan.json").read_text())
                mutate(report, report["scans"][0], report["scans"][0]["packages"])
                (folder / "scan.json").write_text(json.dumps(report))
                return verification_inputs(release, path)[1]

            def silence(report, *_):
                for row in report["scans"]:
                    row["findings"] = []

            scan = check(silence)
            self.assertEqual([f.identifier for f in scan.findings], ["CVE-2026-137940"])
            partial = dict(saved, hosts=[host for host in saved["hosts"] if not host.startswith("codex@")
                                        or "/python3.14" not in host])
            path.write_text(json.dumps(partial))
            scan = check(silence)
            self.assertFalse(scan.scan_complete)
            self.assertIn("missing codex python3.14 installation", scan.coverage_errors)
            path.write_text(json.dumps(saved))

            for expected, mutate in (
                ("missing python3.14", lambda d, r, p: d["scans"].pop()),
                ("duplicate python3.11", lambda d, r, p: d["scans"].append(r)),
                ("unexpected python3.13", lambda d, r, p: r.update(runtime="3.13")),
                ("missing pkg:", lambda d, r, p: p.pop()),
                ("duplicate scanner", lambda d, r, p: p.append(p[0])),
                ("empty scanner", lambda d, r, p: p.clear()),
                ("unexpected pkg:pypi/test@1", lambda d, r, p: p.append("pkg:pypi/test@1")),
                ("SBOM hash mismatch", lambda d, r, p: r.update(sbom_sha256="wrong")),
                ("scan for different candidate", lambda d, r, p: d.update(sha256="wrong")),
            ):
                with self.subTest(expected=expected):
                    scan = check(mutate)
                    self.assertFalse(scan.scan_complete)
                    self.assertIn(expected, " ".join(scan.coverage_errors))
                    self.assertIn("CVE-2026-137940", [f.identifier for f in scan.findings])
            scan = check(lambda d, r, p: p.__setitem__(0, p[0].partition("@")[0] + "@0"))
            self.assertTrue(any("missing pkg:" in issue for issue in scan.coverage_errors))
            self.assertTrue(any("unexpected pkg:" in issue for issue in scan.coverage_errors))
            sbom = folder / "sbom-3.11.cdx.json"
            bom = json.loads(sbom.read_text())
            bom["metadata"]["component"]["hashes"][0]["content"] = "other"
            bom["components"][0]["version"] = "0"
            bom["components"].append(bom["components"][-1])
            sbom.write_text(json.dumps(bom))
            scan = check(lambda d, r, p: r.update(sbom_sha256=sha256(sbom.read_bytes()).hexdigest()))
            for message in ("SBOM for different candidate", "inconsistent SBOM PURL", "duplicate SBOM"):
                self.assertIn(message, " ".join(scan.coverage_errors))
            sbom.unlink()
            self.assertIn("python3.11: missing", " ".join(check(lambda *_: None).coverage_errors))

    def test_at55_sbom_and_evidence_are_bound_to_the_artifact(self):
        self.assertFalse(self.gate())
        with tempfile.TemporaryDirectory() as tmp:
            evidence(Path(tmp), self.release, self.bundle, self.scan, self.runs, "2026-12-24")
            bom = json.loads((Path(tmp) / "sbom.cdx.json").read_text())
            record = json.loads((Path(tmp) / "verification.json").read_text())
            self.assertEqual(bom["components"][0]["licenses"][0]["license"]["name"], "MIT")
            self.assertEqual(bom["components"][0]["version"], "1.2")
            self.assertEqual(bom["metadata"]["component"]["hashes"][0]["content"], self.release.sha256)
            self.assertEqual(record["release"]["revision"], "commit-1")
            self.assertEqual(len(record["runs"]), 8)
            self.assertFalse(record["blockers"])
            with self.assertRaises(FileExistsError):
                evidence(Path(tmp), self.release, self.bundle, self.scan, self.runs, "2026-12-24")

    def test_at55_tampering_mixing_and_missing_inspection(self):
        self.assertTrue(self.gate(bundle=archive(data=b"changed")))
        for name in (".env", "cases/customer.json", "internal/lessons.json", "../unsafe"):
            data = archive(name)
            h = sha256(data).hexdigest()
            errors = self.gate(bundle=data, release=replace(self.release, sha256=h, files=(name,)),
                               scan=replace(self.scan, sha256=h))
            self.assertIn("unexpected files", errors)
        for key in ("licenses_ok", "scan_complete", "origin_verified", "content_clean"):
            self.assertTrue(self.gate(scan=replace(self.scan, **{key: False})))
        self.assertTrue(self.gate(scan=replace(self.scan, sha256="other")))
        self.assertTrue(self.gate(release=replace(self.release, components=(Component("x","1",""),))))

    def test_at55_vulnerability_exception_has_a_deadline(self):
        defect = Finding("example-id", "no fix", None)
        scan = replace(self.scan, findings=(defect,))
        self.assertTrue(self.gate(scan=scan))
        approval = ExceptionReview("reviewer", "2026-12-25", "isolated test build")
        approved = replace(scan, findings=(replace(defect, exception=approval),))
        self.assertFalse(self.gate(scan=approved))
        self.assertTrue(self.gate(scan=approved, today="2026-12-25"))
        self.assertTrue(self.gate(scan=replace(scan, findings=(
            replace(defect, exception=replace(approval, approver="")),))))

    def test_at55_every_host_and_old_case_requires_all_four_checks(self):
        for i, run in enumerate(self.runs):
            for bad in (replace(run, passed=False), replace(run, sha256="other"), replace(run, proof="")):
                self.assertTrue(self.gate(runs=(*self.runs[:i], bad, *self.runs[i+1:])))
        self.assertTrue(self.gate(release=replace(self.release, old_cases=("case-v1", "case-v2"))))
        self.assertTrue(self.gate(runs=self.runs[:-1]))

    def test_at55_host_adapter_fixture_upgrade_resume_and_rollback(self):
        # Exercise the shared adapter and old case on disk, without launching either host.
        for target in self.release.hosts:
            host = target.split("@")[0]
            with self.subTest(host=host), tempfile.TemporaryDirectory() as root:
                old = Path(root) / "old.json"
                candidate = Path(root) / "new.json"
                original = {"amount": "600000000", "notes": "human"}
                Artifact.create(old, original, {"amount": "E-003@1"})
                saved = old.read_bytes()
                candidate.write_bytes(saved)
                doc = Artifact.attach(candidate, {"amount": "E-003@1"})
                project = Project(example(), actors=SESSIONS)
                project.detect(SOURCE, "F-012@1", "SRC-0042@2", "change_detected", value=100000000)
                plan = project.preview(EDITOR, [CHANGE])
                edits = {"amount": ("500000000", "E-003@2")}
                panel = Confirmation(project, plan, doc, edits)
                panel.respond(HUMAN, panel.show(host), "hold")
                # Re-open the staged copy and review again after the interruption.
                resumed = Artifact.attach(candidate, {"amount": "E-003@1"})
                panel = Confirmation(project, plan, resumed, edits)
                panel.respond(HUMAN, panel.show(host), "approve")
                project.apply(EDITOR, plan)
                merge = resumed.preview(edits)
                candidate.write_text(json.dumps(dict(original, amount="500000000")))
                resumed.confirm_merge(merge, keep=())
                self.assertEqual(dict(resumed.base.elements)["notes"], "human")
                self.assertEqual(dict(resumed.base.bindings)["amount"], "E-003@2")
                self.assertEqual(sum(e.action == "applied" for e in project.events), 1)
                restored = Artifact.attach(old, {"amount": "E-003@1"})
                self.assertEqual(old.read_bytes(), saved)
                self.assertEqual(dict(restored.base.elements), original)
