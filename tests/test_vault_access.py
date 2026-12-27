"""Offline checks of vault selection and fresh case key reads."""

import os
import subprocess
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from nexusmith.brief import Problem
from nexusmith.protection import cipher, keyring


class VaultAccess(unittest.TestCase):
    @patch("nexusmith.protection.subprocess.run")
    def test_default_vault_is_exclusive_and_each_read_disables_the_cache(self, fetch):
        original = "op://API Key/Case 01/credential"
        alternate = "op://Case vault/Case 01/credential"
        with patch.dict(os.environ, NEXUSMITH_KEY_REF=original, OP_CACHE="true"):
            os.environ.pop("NEXUSMITH_KEY_VAULT", None)
            with self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"):
                keyring(alternate)
            fetch.assert_not_called()
            fetch.return_value.stdout = Fernet.generate_key()
            encrypted = cipher().encrypt(b"fictional")
            fetch.side_effect = subprocess.CalledProcessError(1, "op")
            with self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED") as refused:
                cipher()
            self.assertEqual(refused.exception.status, "denied")
            fetch.side_effect = None
            self.assertEqual(cipher().decrypt(encrypted), b"fictional")
            self.assertEqual(fetch.call_count, 3)
            for invocation in fetch.call_args_list:
                self.assertEqual(invocation.args[0], ["op", "read", "--cache=false", original])
                self.assertEqual(invocation.kwargs["stderr"], subprocess.DEVNULL)
                self.assertTrue(invocation.kwargs["check"])

    @patch("nexusmith.protection.subprocess.run")
    def test_explicit_vault_replaces_the_default_without_fallback(self, fetch):
        fetch.return_value.stdout = Fernet.generate_key()
        for vault in ("Case vault", "fictional-vault_001", "abcdefghijklmnopqrstuvwxyz"):
            ref = f"op://{vault}/case.key-1/credential"
            with self.subTest(vault=vault), patch.dict(
                os.environ, NEXUSMITH_KEY_VAULT=vault, NEXUSMITH_KEY_REF=ref
            ):
                fetch.reset_mock()
                cipher()
                self.assertEqual(fetch.call_args.args[0][-1], ref)
                with self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"):
                    keyring("op://API Key/case.key-1/credential")
                fetch.assert_called_once()

    @patch("nexusmith.protection.subprocess.run")
    def test_ambiguous_references_fail_before_calling_the_cli(self, fetch):
        for vault, item in (
            ("", "item"), ("..", "item"), ("vault/other", "item"), ("vault ", "item"),
            ("vault", "a/b"), ("vault", "item?attribute=id"), ("vault", "case#field"),
            ("vault", "item\nnext"), ("vault", "."), ("vault", " "), ("vault", "a\x00b"),
        ):
            with (
                self.subTest(vault=vault, item=item),
                patch.dict(os.environ, NEXUSMITH_KEY_VAULT=vault),
                self.assertRaisesRegex(Problem, "VAULT_KEY_REQUIRED"),
            ):
                keyring(f"op://{vault}/{item}/credential")
        fetch.assert_not_called()
