#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The soak step without a VM: tests/regress/lib/soak.py's sampling of a made-up /proc and its
judgement of recorded samples (`pytest tests/unit/regress/test_soak.py`)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "regress", "lib")
)
import soak


def proc_tree(root, procs, avail_kb=1000000):
    """procs: {pid: (comm, cmdline, pss_kb)} under root, as /proc has them."""
    (Path(root) / "meminfo").write_text(f"MemTotal: 4000000 kB\nMemAvailable: {avail_kb} kB\n")
    for pid, (comm, cmd, pss) in procs.items():
        d = Path(root) / str(pid)
        d.mkdir()
        (d / "comm").write_text(comm + "\n")
        (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
        (d / "smaps_rollup").write_text(f"Rss: 1 kB\nPss: {pss} kB\nPss_Anon: 1 kB\n")


def series(seconds, step, start_mb, mb_per_hour, role="qemu", extra=None):
    """Recorded samples every `step` s for `seconds`: a role's PSS rising at mb_per_hour."""
    out = []
    t = 0
    while t <= seconds:
        pss = {role: start_mb + mb_per_hour * t / 3600.0}
        pss.update(extra or {})
        out.append({"t": 1000.0 + t, "avail_mb": 2000.0, "pss_mb": pss, "pids": {role: 1}})
        t += step
    return out


class Sampling(unittest.TestCase):
    def test_roles_by_comm_and_command_line(self):
        c = soak.classify
        self.assertEqual(c("qemu-system-aar", "qemu-system-aarch64 -m 2G"), "qemu")
        self.assertEqual(c("vhost-user-gpu", "/usr/libexec/vhost-user-gpu"), "vhost-user-gpu")
        self.assertEqual(
            c("media-helper", "build/media-helper/media-helper --log x"), "media-helper"
        )
        self.assertEqual(c("beanjar-vnc", "beanjar-vnc --size 1920x1080"), "beanjar-vnc")
        self.assertEqual(c("python3", "python3 -m beanjar vnc pipe tv"), "pipe")
        self.assertEqual(c("python3", "python3 -m beanjar vnc video-pipe tv"), "video-pipe")
        self.assertEqual(c("python3", "python3 -m beanjar vnc audio-pipe tv"), "audio-pipe")
        self.assertIsNone(c("python3", "python3 -m beanjar vnc start tv"))
        self.assertIsNone(c("bash", "bash"))

    def test_take_sums_pss_per_role(self):
        with tempfile.TemporaryDirectory() as d:
            proc_tree(
                d,
                {
                    11: ("qemu-system-aar", "qemu-system-aarch64", 512 * 1024),
                    12: ("beanjar-vnc", "beanjar-vnc", 20 * 1024),
                    13: ("python3", "python3 -m beanjar vnc pipe tv", 10 * 1024),
                    14: ("python3", "python3 -m beanjar vnc pipe tv", 6 * 1024),
                    15: ("sshd", "sshd", 4 * 1024),
                },
                avail_kb=2048 * 1024,
            )
            s = soak.take(d, now=5.0, uid=os.getuid())
        self.assertEqual(s["t"], 5.0)
        self.assertEqual(s["avail_mb"], 2048.0)
        self.assertEqual(s["pss_mb"], {"qemu": 512.0, "beanjar-vnc": 20.0, "pipe": 16.0})
        self.assertEqual(s["pids"]["pipe"], 2)


class Slope(unittest.TestCase):
    def test_exact_line(self):
        pts = [(t, 100 + t * 0.01) for t in range(0, 600, 10)]
        self.assertAlmostEqual(soak.slope_per_hour(pts), 36.0, places=6)

    def test_flat_and_degenerate(self):
        self.assertAlmostEqual(soak.slope_per_hour([(0, 5), (10, 5), (20, 5)]), 0.0)
        self.assertIsNone(soak.slope_per_hour([(0, 5)]))
        self.assertIsNone(soak.slope_per_hour([(3, 5), (3, 6)]))

    def test_warmup_is_not_in_the_slope(self):
        # a fill in the first quarter (a process loading its caches), flat after
        samples = series(1000, 10, 100, 0)
        for s in samples[:20]:
            s["pss_mb"]["qemu"] = 50 + (s["t"] - 1000) * 0.2
        res = soak.judge_segment(samples, {"qemu": 5.0})
        self.assertLess(abs(res["qemu"]["slope"]), 0.5)
        self.assertTrue(res["qemu"]["ok"])


class Judge(unittest.TestCase):
    def segments(self, qemu_rate, vnc_rate=0.0):
        extra = {"beanjar-vnc": 30.0, "pipe": 20.0, "video-pipe": 20.0, "audio-pipe": 20.0}
        remote = series(600, 10, 500, qemu_rate, extra=extra)
        for s in remote:
            s["pss_mb"]["beanjar-vnc"] = 30 + vnc_rate * (s["t"] - 1000) / 3600
        local = series(600, 10, 500, 0.0, extra={"viewer": 60.0})
        return {"remote-video": remote, "local-video": local}

    def test_clean_run_passes(self):
        ok, lines, _res, bad = soak.judge(self.segments(2.0), {"qemu": 10.0})
        self.assertTrue(ok, bad)
        self.assertEqual(bad, [])
        self.assertTrue(any("qemu" in ln and "ok" in ln for ln in lines))

    def test_growing_process_is_named_with_its_slope(self):
        ok, _lines, _res, bad = soak.judge(self.segments(0.0, vnc_rate=120.0), {"beanjar-vnc": 50})
        self.assertFalse(ok)
        self.assertEqual(len(bad), 1)
        self.assertIn("remote-video: beanjar-vnc grows +120.0 MB/h (limit 50)", bad[0])

    def test_missing_front_end_process_fails(self):
        segs = self.segments(0.0)
        for s in segs["local-video"]:
            del s["pss_mb"]["viewer"]
        ok, _lines, _res, bad = soak.judge(segs, {})
        self.assertFalse(ok)
        self.assertIn("local-video: viewer not seen", bad)

    def test_too_few_samples_is_not_a_pass(self):
        segs = {"remote-home": series(30, 10, 500, 0.0)}
        ok, _lines, res, bad = soak.judge(segs, {})
        self.assertFalse(ok)
        self.assertIsNone(res["remote-home"]["qemu"]["slope"])
        self.assertTrue(any("no slope" in b for b in bad))

    def test_available_memory_is_reported_not_judged(self):
        segs = self.segments(0.0)
        for i, s in enumerate(segs["remote-video"]):
            s["avail_mb"] = 2000.0 - i * 10  # falls 3600 MB/h
        ok, lines, res, _bad = soak.judge(segs, {})
        self.assertGreater(res["remote-video"]["avail"]["slope"], 1000)
        self.assertTrue(ok)
        self.assertTrue(any("avail" in ln and "[info]" in ln for ln in lines))

    def test_limits_are_per_role_with_a_default(self):
        res = soak.judge_segment(series(600, 10, 500, 20.0), {"qemu": 25.0})
        self.assertEqual(res["qemu"]["limit"], 25.0)
        self.assertTrue(res["qemu"]["ok"])
        res = soak.judge_segment(series(600, 10, 500, 20.0, role="vhost-user-gpu"), {})
        self.assertEqual(res["vhost-user-gpu"]["limit"], soak.DEFAULT_LIMIT)


if __name__ == "__main__":
    unittest.main()
