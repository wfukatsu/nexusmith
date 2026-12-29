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
        project = """[project]
version = "1.0"
requires-python = ">=3.11"
dependencies = ["Pillow>=11,<14"]
[project.scripts]
nexusmith = "nexusmith.cli:main"
"""
        plugin = archive({"LICENSE": "notice", "nexusmith/cli.py": "code", "pyproject.toml": project})
        metadata = ("Name: nexusmith\nLicense-Expression: MIT\nVersion: 1.0\n"
                    "Requires-Python: >=3.11\nRequires-Dist: pillow<14,>=11\n")
        files = {
            prefix + "METADATA": metadata,
            prefix + "entry_points.txt": "[console_scripts]\nnexusmith = nexusmith.cli:main\n",
            prefix + "licenses/LICENSE": "notice",
            "nexusmith/cli.py": "code",
        }
        check_wheel(plugin, archive(files))
        for key, value, code in (
            (prefix + "METADATA", "Name: nexusmith\n", "LICENSE_MISMATCH"),
            (prefix + "licenses/LICENSE", "other", "LICENSE_MISMATCH"),
            (prefix + "METADATA", metadata.replace("1.0", "2.0"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "METADATA", metadata.replace("3.11", "3.14"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "METADATA", metadata.replace("<14", "<15"), "WHEEL_METADATA_MISMATCH"),
            (prefix + "entry_points.txt", "[console_scripts]\nnexusmith = other:main\n",
             "WHEEL_ENTRY_POINT_MISMATCH"),
            ("nexusmith/cli.py", "changed", "WHEEL_CONTENT_MISMATCH"),
            ("other.py", "extra", "WHEEL_CONTENT_MISMATCH"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(Problem, code):
                check_wheel(plugin, archive({**files, key: value}))
