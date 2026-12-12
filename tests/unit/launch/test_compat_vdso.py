# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The 32-bit vDSO per target (targets.compat_vdso) and the launcher's compat_vdso=0
(docs/dev/architecture/build-and-boot.md, "The 32-bit vDSO")."""

import unittest

from beanjar.firmware import targets

# The releases whose libdbgfrwk reads each loaded object's DT_SYMTAB and DT_STRTAB as addresses,
# without the object's load base: right for libraries, whose dynamic sections glibc relocates, a
# fault on the vDSO's (W16R's, sha256 ef5007d5..., at 0xfce0: tvservice's RootInit). Every build
# in these releases' firmwares does (W15A/B 68539e06, W15H and W16K/M/N/P cea81991, W15L
# cedc9cad, W15M and W16R ef5007d5, W15U eb3dcb5e, WT1H/WT1M f4cc999f, NC4H bc0a4e2a, NC5U
# c50be988 and c7efafa4, SS1A cc2d1d29); from dreadlocks2 on every build adds dlpi_addr first.
WALK_WITHOUT_BASE = ("afro", "beehive", "dreadlocks", "netcast4", "netcast45", "simplesmart")


class CompatVdsoTest(unittest.TestCase):
    def test_vulnerable_libdbgfrwk_has_no_vdso(self):
        for target in targets.all_targets():
            if target[1] in WALK_WITHOUT_BASE:
                with self.subTest(targets.name(target)):
                    self.assertFalse(targets.compat_vdso(target))

    def test_default_on(self):
        """A target that does not say has the vDSO (its stock kernel's setting unknown)."""
        self.assertTrue(targets.Target((), (), None, False, False, False).compat_vdso)


if __name__ == "__main__":
    unittest.main()
