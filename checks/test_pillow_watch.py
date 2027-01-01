import json
import os
import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler

from checks.pillow_watch import ADVISORY, ADVISORY_URL, fetch, inspect, main


class ReleaseWatch(unittest.TestCase):
    @patch.dict(os.environ, {"PILLOW_WATCH_TOKEN": "fixture"})
    @patch("checks.pillow_watch.urlopen", side_effect=lambda *_args, **_kwargs: BytesIO(b"{}"))
    def test_authentication_is_limited_to_the_original_advisory_request(self, opened):
        fetch(ADVISORY_URL)
        request = opened.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture")
        redirected = HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://example.org/redirect"
        )
        self.assertFalse(redirected.has_header("Authorization"))
        for url in ("https://pypi.org/pypi/pillow/json", ADVISORY_URL + "/other"):
            fetch(url)
            self.assertFalse(opened.call_args.args[0].has_header("Authorization"))
        del os.environ["PILLOW_WATCH_TOKEN"]
        fetch(ADVISORY_URL)
        self.assertFalse(opened.call_args.args[0].has_header("Authorization"))

    @patch("checks.pillow_watch.urlopen")
    def test_unavailable_advisory_is_not_a_clean_check(self, opened):
        opened.side_effect = HTTPError(ADVISORY_URL, 403, "rate limited", {}, None)
        self.addCleanup(opened.side_effect.close)
        with self.assertRaises(HTTPError):
            main()
        opened.assert_called_once()

    def setUp(self):
        self.entry = {
            "package": {"name": "Pillow", "ecosystem": "pip"},
            "vulnerable_version_range": "<= 13.0.0",
            "first_patched_version": None,
        }
        self.advisory = {"ghsa_id": ADVISORY, "withdrawn_at": None, "vulnerabilities": [self.entry]}
        self.project = {
            "info": {"name": "pillow", "version": "13.0.0"},
            "urls": [
                {"packagetype": "bdist_wheel", "yanked": tag == "cp314", "filename": f"pillow-13.0.0-{tag}-test.whl"}
                for tag in ("cp311", "cp314")
            ],
        }

    def test_changes_trigger_review_without_releasing(self):
        result = inspect(self.advisory, self.project)
        self.assertFalse(result["review_required"])
        self.assertEqual(result["wheel_tags_seen"], ["cp311"])
        for record, key, changed in [
            (self.advisory, "withdrawn_at", "later"),
            (self.entry, "first_patched_version", "13.0.1"),
            (self.entry, "vulnerable_version_range", "< 14"),
            (self.project["info"], "version", "13.0.1"),
        ]:
            previous, record[key] = record[key], changed
            result = inspect(self.advisory, self.project)
            self.assertTrue(result["review_required"])
            self.assertEqual(result["distribution"], "held")
            record[key] = previous

    def test_missing_or_ambiguous_advisory_is_not_success(self):
        for entries in ([], [self.entry, self.entry]):
            with self.assertRaises(ValueError):
                inspect(dict(self.advisory, vulnerabilities=entries), self.project)
        with self.assertRaises(KeyError):
            inspect(self.advisory, {})

    def test_published_fix_requires_reinspection_in_both_runtimes(self):
        self.entry["first_patched_version"] = "13.0.1"
        self.project["info"]["version"] = "13.0.1"
        self.project["urls"] = [
            {"packagetype": "bdist_wheel", "yanked": False, "filename": f"pillow-13.0.1-{tag}-test.whl"}
            for tag in ("cp311", "cp314")
        ]
        output = StringIO()
        with (
            patch("checks.pillow_watch.fetch", side_effect=[self.advisory, self.project]),
            redirect_stdout(output),
            self.assertRaisesRegex(SystemExit, "Review #50"),
        ):
            main()
        result = json.loads(output.getvalue())
        self.assertTrue(result["review_required"])
        self.assertEqual(result["wheel_tags_seen"], ["cp311", "cp314"])
        self.assertEqual(result["distribution"], "held")
