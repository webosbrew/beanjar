#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The tuner scan check's crash judgement: a crash report scan.sh lists at its end and not at its
start is the scan's (run-scan.py fails on it); one from before the scan is not."""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))

spec = importlib.util.spec_from_file_location(
    "run_scan", os.path.join(TOP, "tests", "regress", "tuner", "run-scan.py")
)
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)

# a crashd report's name as W21P's utp-dvb abort left it
REPORT = (
    "RDXDErr3_utp-dvb__Linux Crash: utp-dvb crashes at location \x02lib\x02libc-2.28.so "
    "(__libc_do_syscall+0x5) [0xf7b24866]____utp-dvb.6974.7SpGiG.gz"
)


class ScanCrashes(unittest.TestCase):
    def test_a_report_made_during_the_scan_is_new(self):
        r = scan.parse(
            "crashes_before=webappmgr.12 \nscan_s=15\ncrashes=webappmgr.12 utp-dvb.6974 \n"
            "--- raw\ncrashes=ignored.1\n"
        )
        self.assertEqual(scan.new_crashes(r), ["utp-dvb.6974"])

    def test_none_without_new_reports(self):
        r = scan.parse("crashes_before=a.1 \ncrashes=a.1 \n")
        self.assertEqual(scan.new_crashes(r), [])
        self.assertEqual(scan.new_crashes(scan.parse("crashes_before=\ncrashes=\n")), [])

    def test_scan_sh_lists_reports_as_process_and_pid(self):
        # scan.sh's crash_list, run on a directory holding the report
        with open(os.path.join(TOP, "tests", "regress", "tuner", "scan.sh")) as f:
            body = re.search(r"^crash_list\(\) \{\n(.*?)\n\}", f.read(), re.M | re.S).group(1)
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, REPORT), "w").close()
            body = body.replace("/var/log/reports/librdx", d)
            out = subprocess.run(["sh", "-c", body], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.split(), ["utp-dvb.6974"])


if __name__ == "__main__":
    unittest.main()
