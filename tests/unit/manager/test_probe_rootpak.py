# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The rootfs probes read a NetCast or SimpleSmart firmware's root.pak, which has no rootfs.pak."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "host", "core"))

from beanjar.firmware import probe  # noqa: E402


@unittest.skipUnless(shutil.which("mksquashfs") and shutil.which("unsquashfs"), "no squashfs-tools")
class RootPakTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        src = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(src, "usr", "lib"))
        open(os.path.join(src, "usr", "lib", "libteec.so"), "w").close()
        self.fw = os.path.join(self.tmp, "fw")
        os.mkdir(self.fw)
        subprocess.run(
            ["mksquashfs", src, os.path.join(self.fw, "root.pak"), "-quiet", "-noappend"],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def test_rootfs_has_reads_root_pak(self):
        self.assertTrue(probe.rootfs_has(self.fw, "/usr/lib/libteec.so"))
        self.assertFalse(probe.rootfs_has(self.fw, "usr/lib/missing.so"))

    def test_no_root_image_names_every_kind(self):
        os.remove(os.path.join(self.fw, "root.pak"))
        with self.assertRaisesRegex(ValueError, "rootfs.pak, root.pak or super.pak"):
            probe.rootfs_has(self.fw, "usr/lib/libteec.so")


if __name__ == "__main__":
    unittest.main()
