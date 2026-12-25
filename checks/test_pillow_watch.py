import unittest

from checks.pillow_watch import ADVISORY, inspect


class ReleaseWatch(unittest.TestCase):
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
