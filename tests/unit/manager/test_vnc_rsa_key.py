# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The VM's own RSA-AES key for beanjar-vnc (identity/vnc.rsa.pem): made once, kept 0600, loaded by
neatvnc's PEM reader (PKCS#1), dropped with a new identity."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar.vm import identity, keys  # noqa: E402


@unittest.skipUnless(shutil.which("openssl"), "openssl")
class VncRsaKey(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="vnc-rsa-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def test_made_once_and_kept(self):
        path = keys.ensure_vnc_rsa_key(self.d)
        self.assertEqual(path, os.path.join(self.d, "vnc.rsa.pem"))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path) as f:
            first = f.read()
        self.assertTrue(
            first.startswith("-----BEGIN RSA PRIVATE KEY-----\n"), "PKCS#1, as neatvnc loads"
        )
        self.assertEqual(keys.ensure_vnc_rsa_key(self.d), path)
        with open(path) as f:
            self.assertEqual(f.read(), first, "kept across starts")

    def test_loose_mode_tightened_and_junk_replaced(self):
        path = keys.ensure_vnc_rsa_key(self.d)
        os.chmod(path, 0o644)
        keys.ensure_vnc_rsa_key(self.d)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path, "w") as f:
            f.write("not a key\n")
        keys.ensure_vnc_rsa_key(self.d)
        with open(path) as f:
            self.assertTrue(f.readline().startswith("-----BEGIN RSA PRIVATE KEY"))

    def test_new_identity_drops_it(self):
        keys.ensure_vnc_rsa_key(self.d)
        self.assertIn(keys.VNC_RSA_KEY, keys.renewed())
        identity.renew_keys(self.d, "tv", "02:42:be:00:00:01")
        self.assertFalse(os.path.exists(os.path.join(self.d, keys.VNC_RSA_KEY)))


if __name__ == "__main__":
    unittest.main()
