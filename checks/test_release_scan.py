"""Release checks use local, synthetic archives only."""

import unittest
from io import BytesIO
from zipfile import ZipFile

from checks.release_scan import check_wheel
from nexusmith.brief import Problem


def archive(files):
    stream = BytesIO()
    with ZipFile(stream, "w") as output:
        for key, value in files.items():
            output.writestr(key, value)
    return stream.getvalue()


class ReleaseScan(unittest.TestCase):
    def test_mit_notice_and_application_payload_must_match(self):
        prefix = "nexusmith-1.dist-info/"
        plugin = archive({"LICENSE": "notice", "nexusmith/cli.py": "code"})
        files = {
            prefix + "METADATA": "Name: nexusmith\nLicense-Expression: MIT\n",
            prefix + "licenses/LICENSE": "notice",
            "nexusmith/cli.py": "code",
        }
        check_wheel(plugin, archive(files))
        for key, value, code in (
            (prefix + "METADATA", "Name: nexusmith\n", "LICENSE_MISMATCH"),
            (prefix + "licenses/LICENSE", "other", "LICENSE_MISMATCH"),
            ("nexusmith/cli.py", "changed", "WHEEL_CONTENT_MISMATCH"),
            ("other.py", "extra", "WHEEL_CONTENT_MISMATCH"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(Problem, code):
                check_wheel(plugin, archive({**files, key: value}))
