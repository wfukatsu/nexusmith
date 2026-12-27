"""Local rendering controls for fictional encrypted projects."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet

from nexusmith import visual_qa
from nexusmith.brief import ROOT, Problem, decode
from nexusmith.workspace import Workspace
from tests.test_operations import command


class SealedRender(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.case = self.root / "case"
        self.out = self.root / "pages"
        self.enterContext(patch("nexusmith.protection.cipher", return_value=Fernet(Fernet.generate_key())))
        command("run", ROOT / "examples/maintenance.json", "--customer", "fictional", "--project", "sample",
                "--mode", "Auto", "--sealed", "--out", self.case)
        self.files = set(self.case.iterdir())

    def review(self):
        return command("visual-qa", self.case, "--compare", "--out", self.out)

    def test_sources_and_renderer_profiles_are_private_and_removed_before_export(self):
        commands = []

        def render(tool, *args, env):
            scratch = Path(env["TMPDIR"])
            self.assertEqual(scratch.parent, self.case)
            self.assertTrue(scratch.name.startswith(".render-"))
            self.assertEqual(scratch.stat().st_mode & 0o777, 0o700)
            self.assertEqual(Path(env["HOME"]), scratch)
            self.assertNotIn("NEXUSMITH_KEY_REF", env)
            for field in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
                self.assertEqual(Path(env[field]).parent, scratch)
            if args != ("--version",):
                source = args[-1]
                self.assertEqual(source.parent, scratch)
                self.assertEqual(source.stat().st_mode & 0o077, 0)
                self.assertTrue(source.read_bytes())
                commands.append((tool, source.name))
                (scratch / "profile").mkdir(exist_ok=True)
                (scratch / "profile" / "tmp").write_bytes(b"fictional")
            return b"Renderer"

        def inspect(name, raw, flow, root, stub, output, *, env):
            self.assertEqual(Path(env["TEMP"]), root)
            return {"pages": [{"page": 1}], "issues": []}

        with (
            patch.dict(os.environ, {"NEXUSMITH_KEY_REF": "fictional"}),
            patch.object(visual_qa, "command", side_effect=render),
            patch.object(visual_qa, "inspect_pdf", side_effect=inspect),
        ):
            result = self.review()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(commands, [
            ("soffice", "slides.pptx"), ("soffice", "document.docx"), ("soffice", "workbook.xlsx"),
            ("drawio", "diagram.drawio"), ("soffice", "reference.pptx"),
        ])
        self.assertEqual(set(self.case.iterdir()), self.files)
        report = decode((self.out / "report.json").read_bytes())
        self.assertEqual(report["temporary_render"], {
            "location": "workspace", "removed": True, "physical_erasure_verified": False,
        })
        self.assertTrue(result["plaintext"])

    def test_renderer_errors_and_unexpected_interruptions_do_not_leave_inputs(self):
        with (
            patch.object(visual_qa, "command", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.review()
        self.assertFalse(self.out.exists())
        self.assertEqual(set(self.case.iterdir()), self.files)
        with patch.object(visual_qa, "command", side_effect=FileNotFoundError):
            result = self.review()
        self.assertEqual(result["visual_status"], "blocked")
        self.assertEqual(set(self.case.iterdir()), self.files)

    def test_cleanup_failure_holds_export_and_does_not_silently_retry(self):
        before = Workspace(self.case).read()["workflow_rev"]
        with (
            patch.object(visual_qa, "command", side_effect=FileNotFoundError),
            patch.object(visual_qa.shutil, "rmtree", side_effect=PermissionError("private path")),
            self.assertRaisesRegex(Problem, "RENDER_CLEANUP_REQUIRED") as problem,
        ):
            self.review()
        self.assertEqual(problem.exception.status, "denied")
        self.assertFalse(self.out.exists())
        self.assertEqual(Workspace(self.case).read()["workflow_rev"], before)
        left = list(self.case.glob(".render-*"))
        self.assertEqual(len(left), 1)
        with (
            patch.object(visual_qa, "command") as renderer,
            self.assertRaisesRegex(Problem, "RENDER_CLEANUP_REQUIRED"),
        ):
            self.review()
        renderer.assert_not_called()
        self.assertTrue(left[0].is_dir())

    def test_refuse_untrusted_parent_and_leave_foreign_symlinks_alone(self):
        link = self.root / "link"
        link.symlink_to(self.case, target_is_directory=True)
        public = self.root / "public"
        public.mkdir()
        public.chmod(0o755)
        for target in (public, link):
            with (
                self.assertRaisesRegex(Problem, "PRIVATE_DIRECTORY_REQUIRED"),
                visual_qa.render_directory(target),
            ):
                self.fail("Untrusted parent accepted")
        sentinel = self.root / "sentinel"
        sentinel.write_bytes(b"untouched")
        with visual_qa.render_directory(self.case) as directory:
            (directory / "external").symlink_to(sentinel)
        self.assertEqual(sentinel.read_bytes(), b"untouched")
        self.assertEqual(set(self.case.iterdir()), self.files)

    def test_replaced_scratch_is_not_deleted_or_reported_clean(self):
        with (
            self.assertRaisesRegex(Problem, "RENDER_CLEANUP_REQUIRED"),
            visual_qa.render_directory(self.case) as directory,
        ):
            directory.rename(self.case / ".render-moved")
            directory.mkdir()
            foreign = directory / "foreign"
            foreign.write_bytes(b"untouched")
        self.assertEqual(foreign.read_bytes(), b"untouched")
