#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tests/regress/tv.sh's log readers (smp_lines, ndl_lines) over rotated files, run in a shell."""

import gzip
import os
import re
import subprocess
import tempfile
import unittest

TV_SH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "tests",
    "regress",
    "tv.sh",
)


def helpers():
    with open(TV_SH) as f:
        src = f.read()
    out = []
    for name in ("log_all", "smp_lines", "ndl_lines"):
        m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", src, re.S | re.M)
        out.append(m.group(0))
    # zcat as the guest has it
    return "".join(out)


def run(fn, *args):
    r = subprocess.run(
        ["sh", "-c", helpers() + fn + ' "$@"', "sh", *args], capture_output=True, text=True
    )
    return r.stdout.splitlines()


class TvLogsTest(unittest.TestCase):
    def make(self, d):
        log = os.path.join(d, "messages")
        # three rotations: 3 the oldest, 0 the newest; the check's window spans all of them
        with gzip.open(log + ".3.gz", "wt") as f:
            f.write("x SMPCHECK old\nnoise\n")
        with gzip.open(log + ".2.gz", "wt") as f:
            f.write("x SMPCHECK LOADCOMPLETED\n")
        with gzip.open(log + ".10.gz", "wt") as f:
            f.write("x SMPCHECK oldest\n")
        with gzip.open(log + ".0.gz", "wt") as f:
            f.write("x SMPCHECK mid\n")
        with open(log + ".1", "w") as f:
            f.write("x SMPCHECK plain\n")
        with open(log, "w") as f:
            f.write("x SMPCHECK now\nother\n")
        return log

    def test_smp_lines_reads_every_rotated_file_oldest_first(self):
        with tempfile.TemporaryDirectory() as d:
            got = run("smp_lines", self.make(d))
        self.assertEqual(
            [x.split()[-1] for x in got],
            ["oldest", "old", "LOADCOMPLETED", "plain", "mid", "now"],
        )

    def test_ndl_lines_from_the_run_token_across_files(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "messages")
            with gzip.open(log + ".1.gz", "wt") as f:
                f.write("NDLCHECK run=a\nNDLCHECK a-line\nNDLCHECK run=b start\n")
            with gzip.open(log + ".0.gz", "wt") as f:
                f.write("NDLCHECK b-line\n")
            with open(log, "w") as f:
                f.write("NDLCHECK api=x\n")
            self.assertEqual(
                run("ndl_lines", log, "run=b"),
                ["NDLCHECK run=b start", "NDLCHECK b-line", "NDLCHECK api=x"],
            )

    def test_no_such_log(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run("smp_lines", os.path.join(d, "none")), [])


if __name__ == "__main__":
    unittest.main()
