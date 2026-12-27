import os
import unittest
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nexusmith.brief import Problem
from nexusmith.cli import execute, parser
from nexusmith.discovery import discover
from tests.test_discovery import FIXTURES, Script

HOSTS = ("codex", "claude")


class DiscoveryAccessTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "study"
        self.authority = self.root / "authority.json"

    def arguments(self, host):
        return Namespace(
            sources=[FIXTURES / "meeting.md"], research=[FIXTURES / "quotes.txt"], host=host, model=None,
            max_runs=4, timeout=180, out=self.out,
        )

    def managed(self):
        return patch.dict(os.environ, NEXUSMITH_AUTHORITY=str(self.authority))

    def unmanaged(self):
        return patch.dict(os.environ, NEXUSMITH_AUTHORITY="")

    def refuse(self, call):
        with self.assertRaises(Problem) as caught:
            call()
        problem = caught.exception
        self.assertEqual((problem.code, problem.status, problem.path), ("AUTHORITY_REQUIRED", "denied", ""))
        for private in (str(self.root), "meeting.md", "quotes.txt"):
            self.assertNotIn(private, str(problem))
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_managed_session_stops_before_sources_hosts_and_output(self):
        for name in HOSTS:
            with (
                self.subTest(host=name), self.managed(),
                patch("nexusmith.discovery.read_local") as read,
                patch("nexusmith.discovery.documents") as documents,
                patch("nexusmith.discovery.Host") as host,
                patch("nexusmith.specialists.shutil.which") as which,
                patch("subprocess.run") as run, patch("subprocess.Popen") as popen,
            ):
                self.refuse(lambda name=name: discover(self.arguments(name)))
                # A second attempt and the command line reach the same refusal.
                self.refuse(lambda name=name: discover(self.arguments(name)))
                self.refuse(lambda name=name: execute(parser().parse_args([
                    "discover", str(FIXTURES / "meeting.md"), "--research", str(FIXTURES / "quotes.txt"),
                    "--host", name, "--out", str(self.out),
                ])))
                for unused in (read, documents, host, which, run, popen):
                    unused.assert_not_called()

    def test_managed_session_refuses_a_supplied_host_and_other_invalid_options(self):
        class Recording(Script):
            calls = 0

            def check(self):
                type(self).calls += 1

            def structured(self, prompt, schema, cancelled):
                type(self).calls += 1
                return super().structured(prompt, schema, cancelled)

        for name in HOSTS:
            args = self.arguments(name)
            args.max_runs, args.budget_yen, args.max_yen_per_run = 0, -1, None
            args.sources = [self.root / "missing.md"]
            with self.subTest(host=name), self.managed():
                self.refuse(lambda args=args: discover(args, Recording()))
        self.assertEqual(Recording.calls, 0)

    def test_signed_looking_material_does_not_unlock_a_managed_session(self):
        self.authority.write_text('{"issuer": "Fixture", "grant": "signed"}')
        args = self.arguments("codex")
        args.authority, args.model_policy, args.project = self.authority, self.authority, "fixture"
        with self.managed(), self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"):
            discover(args, Script())
        self.assertFalse(self.out.exists())

    def test_fictional_discovery_still_runs_without_management_and_after_a_refusal(self):
        for name in HOSTS:
            with self.subTest(host=name):
                with self.managed(), self.assertRaisesRegex(Problem, "AUTHORITY_REQUIRED"):
                    discover(self.arguments(name), Script())
                with self.unmanaged():
                    result = discover(self.arguments(name), Script())
                self.assertEqual((result["status"], result["result"]["sessions"]), ("ok", 4))
                self.assertTrue((self.out / "brief.json").is_file())
                for item in self.out.iterdir():
                    item.unlink()
                self.out.rmdir()
        env = {k: v for k, v in os.environ.items() if k != "NEXUSMITH_AUTHORITY"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(discover(self.arguments("claude"), Script())["status"], "ok")


if __name__ == "__main__":
    unittest.main()
