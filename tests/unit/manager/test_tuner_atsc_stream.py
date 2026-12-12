# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The ATSC stream the host's tuner makes (beanjar/tuner/atsc.py make): a cold cache against a
warm one, and the checks that decide whether a made stream is kept.

The stream is read back with the mature tools, not with our own parsers: ffprobe for the programs
and their elementary streams, TSDuck's tsanalyze for rate, PIDs and services, and tstables for
the PSI/PSIP sections and how often each repeats (A/53 part 3 and A/65: PAT and PMT every 100 ms,
the MGT within 150 ms, the TVCT or CVCT within 400 ms, the STT within 1 s). A class that needs
ffmpeg, tsp, tstabcomp or those tools is skipped when one is missing. The publish checks (a bad
stream is not kept) use stand-ins for the generator and need no tools.

Run: pytest tests/unit/manager/test_tuner_atsc_stream.py"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "host", "core"))

from beanjar.tuner import atsc, lineup, mux

ATSC = lineup.default("atsc")
NOW = 1_800_000_000
PACKET_S = 188 * 8 / atsc.MUX_RATE  # one packet's time on the wire at the mux rate
CHECKERS = ("ffprobe", "tsanalyze", "tstables")
MISSING = atsc.tools() + [t for t in CHECKERS if not shutil.which(t)]


def tool(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return r.stdout + r.stderr


def probe(path):
    return json.loads(
        tool(["ffprobe", "-v", "error", "-show_programs", "-show_streams", "-of", "json", path])
    )


def analyze(path):
    return json.loads(tool(["tsanalyze", "--json", path]))


def tables(path, *pids):
    """{table name: [packet index of each section's first packet]} of the PIDs, as tstables finds
    them (a section with a bad CRC is not one)."""
    cmd = ["tstables", "--all-sections", "--packet-index"]
    for p in pids:
        cmd += ["-p", str(p)]
    seen = {}
    text = tool(cmd + [path])
    for m in re.finditer(r"First TS packet: ([\d,]+), last: [\d,]+\n\* (\w+)", text):
        seen.setdefault(m.group(2), []).append(int(m.group(1).replace(",", "")))
    return seen


def section_set(path):
    """The distinct PSI/PSIP sections (hex) of every non-A/V PID: what a receiver scans."""
    out = tool(
        [
            "tstables",
            "--all-once",
            "-p",
            "0-0x2f",
            "-p",
            "0x1d00-0x1fff",
            "--log-hexa-line=S:",
            path,
        ]
    )
    return {line for line in out.splitlines() if line.startswith("S:")}


def gaps(index):
    return [(b - a) * PACKET_S for a, b in zip(index, index[1:])]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def loops(cache):
    return sorted(n for n in os.listdir(cache) if n.startswith("loop"))


@unittest.skipIf(MISSING, f"needs {', '.join(MISSING)}")
class ColdAndWarmTest(unittest.TestCase):
    """Channel 7 (two services, three sound tracks and captions) and C78 (cable, a CVCT) made into
    a cold cache, again into a cache that has only the loop, and again into a second cold one."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="atsc-stream-")
        cls.cold, cls.warm, cls.cold2 = (os.path.join(cls.tmp, n) for n in ("a", "b", "c"))
        cls.path, cls.cable = {}, {}
        for ch, into in (("7", cls.path), ("C78", cls.cable)):
            into["cold"] = atsc.make(cls.cold, ATSC, ch, NOW)
        # a warm cache: the made loops are there, the streams are not
        os.makedirs(cls.warm)
        for name in loops(cls.cold):
            shutil.copy(os.path.join(cls.cold, name), cls.warm)
        for ch, into in (("7", cls.path), ("C78", cls.cable)):
            into["warm"] = atsc.make(cls.warm, ATSC, ch, NOW)
            into["cold2"] = atsc.make(cls.cold2, ATSC, ch, NOW)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_warm_loop_gives_the_same_bytes(self):
        """The loop is the only part that costs time; with it cached the tables are laid over the
        same loop and the stream is the same file, bit for bit."""
        for made in (self.path, self.cable):
            self.assertNotEqual(made["cold"], made["warm"])
            self.assertEqual(os.path.basename(made["cold"]), os.path.basename(made["warm"]))
            self.assertEqual(sha(made["cold"]), sha(made["warm"]))

    def test_cold_caches_give_the_same_tables_and_layout(self):
        """Two cold caches encode their own loops (the picture's bytes may differ), but a receiver
        sees the same sections on the same PIDs and the same programs."""
        for made in (self.path, self.cable):
            self.assertEqual(section_set(made["cold"]), section_set(made["cold2"]))
            a, b = probe(made["cold"]), probe(made["cold2"])
            self.assertEqual(a["programs"], b["programs"])
            self.assertEqual(os.path.getsize(made["cold"]), os.path.getsize(made["cold2"]))

    def test_a_gradients_picture_is_made_the_same_twice(self):
        """RF 33 has FFmpeg's gradients picture, whose colors and line are random unless given:
        two cold caches make the same bytes."""
        with tempfile.TemporaryDirectory(prefix="atsc-gradients-") as tmp:
            a, b = (atsc.make(os.path.join(tmp, n), ATSC, "33", NOW) for n in ("a", "b"))
            self.assertEqual(sha(a), sha(b))

    def test_a_cached_stream_is_not_made_again(self):
        path = self.path["cold"]
        before = os.stat(path).st_mtime_ns
        self.assertEqual(atsc.make(self.cold, ATSC, "7", NOW), path)
        self.assertEqual(os.stat(path).st_mtime_ns, before)
        # and needs no tools to be handed out
        with mock.patch.object(atsc, "tools", return_value=["tsp"]):
            self.assertEqual(atsc.make(self.cold, ATSC, "7", NOW), path)

    def test_cache_holds_the_stream_and_its_loop_only(self):
        names = sorted(n for n in os.listdir(self.cold) if not n.startswith("."))
        self.assertEqual(
            [n.split("-")[0] for n in names], sorted(["loop07", "loopC78", "rf07", "rfC78"])
        )
        self.assertEqual(len(names), 4)  # no .work directory or .tmp left over

    def test_programs_and_elementary_streams(self):
        """ffprobe: each service is a program with its PMT, MPEG-2 video of the lineup's size and
        rate, and AC-3 sound at 48 kHz in the lineup's languages, on the documented PIDs."""
        want = ATSC["video"]
        for ch, made in (("7", self.path), ("C78", self.cable)):
            rf = mux.channel(ATSC, ch)
            programs = probe(made["cold"])["programs"]
            self.assertEqual(len(programs), len(rf["services"]))
            for i, (p, svc) in enumerate(zip(programs, rf["services"])):
                self.assertEqual((p["program_id"], p["pmt_pid"]), (svc["program"], atsc.pmt_pid(i)))
                video = [s for s in p["streams"] if s["codec_type"] == "video"]
                audio = [s for s in p["streams"] if s["codec_type"] == "audio"]
                self.assertEqual(len(video), 1)
                self.assertEqual(
                    (video[0]["codec_name"], video[0]["id"], video[0]["r_frame_rate"]),
                    ("mpeg2video", hex(atsc.video_pid(i)), want["fps"]),
                )
                self.assertEqual(f"{video[0]['width']}x{video[0]['height']}", want["size"])
                self.assertEqual(
                    [(a["codec_name"], a["sample_rate"], a["tags"]["language"]) for a in audio],
                    [("ac3", "48000", t["language"]) for t in svc["sound"]],
                )
                self.assertEqual(
                    [a["id"] for a in audio],
                    [hex(atsc.audio_pid(i, k)) for k in range(len(svc["sound"]))],
                )

    def test_documented_pids(self):
        """The PID plan of the module's docstring for channel 7: PMT 0x20 and 0x21, video 0x31 and
        0x35, a service's sound at 0x34 + 4i with the further tracks in the gap below it."""
        seen = {
            p["program_id"]: (p["pmt_pid"], sorted(int(s["id"], 16) for s in p["streams"]))
            for p in probe(self.path["cold"])["programs"]
        }
        self.assertEqual(seen, {1: (0x20, [0x31, 0x32, 0x34]), 2: (0x21, [0x35, 0x38])})

    def test_rate_duration_and_ts_health(self):
        """tsanalyze: a constant 5 Mb/s of 20 s, one transport stream with the lineup's id and
        services, every PID referenced, none of its packets broken."""
        for ch, made in (("7", self.path), ("C78", self.cable)):
            rf = mux.channel(ATSC, ch)
            a = analyze(made["cold"])
            ts = a["ts"]
            self.assertEqual(ts["bitrate"], atsc.MUX_RATE)
            self.assertEqual(ts["pcr-bitrate"], atsc.MUX_RATE)
            self.assertEqual(round(ts["duration"]), atsc.SECONDS)
            self.assertEqual(ts["bytes"], os.path.getsize(made["cold"]))
            self.assertEqual(ts["packets"]["invalid-syncs"], 0)
            self.assertEqual(ts["packets"]["transport-errors"], 0)
            self.assertEqual(ts["pids"]["unreferenced"], 0)
            self.assertEqual(ts["id"], rf["tsid"])
            self.assertEqual(
                sorted(s["name"] for s in a["services"]), sorted(s["name"] for s in rf["services"])
            )
            for i, svc in enumerate(sorted(a["services"], key=lambda s: s["id"])):
                self.assertEqual(svc["pmt-pid"], atsc.pmt_pid(i))
                self.assertEqual(svc["pcr-pid"], atsc.video_pid(i))
            # the constant rate is made with null packets: 20 s of 5 Mb/s
            self.assertAlmostEqual(
                ts["packets"]["total"], atsc.MUX_RATE * atsc.SECONDS / (188 * 8), delta=300
            )

    def test_psip_tables_and_the_virtual_channels(self):
        """tstables: the base PID 0x1FFB carries MGT, RRT, STT and the TVCT on the air or the CVCT
        on cable, never the other; the EIT and ETT PIDs of the four blocks carry theirs."""
        for ch, made, vct, other in (
            ("7", self.path, "TVCT", "CVCT"),
            ("C78", self.cable, "CVCT", "TVCT"),
        ):
            base = tables(made["cold"], atsc.BASE_PID)
            self.assertEqual(set(base), {"MGT", "RRT", "STT", vct})
            self.assertNotIn(other, base)
            for k in range(4):
                self.assertIn("EIT", tables(made["cold"], atsc.eit_pid(k)), f"EIT-{k}")
                self.assertIn("ETT", tables(made["cold"], atsc.ett_pid(k)), f"ETT-{k}")
            pat = tables(made["cold"], 0)
            self.assertEqual(set(pat), {"PAT"})

    def test_repetition_rates(self):
        """A/53 part 3 and A/65 set how often a scanning receiver finds each table; the mean is
        what the generator controls, a single gap may stretch where a picture frame is large; the
        STT's every gap is within A/65's once a second and the TVCT's or CVCT's within its 400 ms."""
        limits = {  # table: (pids, nominal seconds, largest mean, largest single gap)
            "PAT": ((0,), 0.1, 0.105, 0.2),
            "PMT": ((atsc.pmt_pid(0),), 0.1, 0.105, 0.2),
            "MGT": ((atsc.BASE_PID,), 0.09, 0.15, 0.6),
            "STT": ((atsc.BASE_PID,), 0.85, 1.0, 1.0),
        }
        for ch, made, vct in (("7", self.path, "TVCT"), ("C78", self.cable, "CVCT")):
            per = dict(limits, **{vct: ((atsc.BASE_PID,), 0.3, 0.4, 0.4)})
            for name, (pids, _nominal, mean_max, gap_max) in per.items():
                index = tables(made["cold"], *pids)[name]
                g = gaps(index)
                self.assertGreater(len(index), 10, f"{ch} {name}")
                self.assertLessEqual(sum(g) / len(g), mean_max, f"{ch} {name} mean")
                self.assertGreaterEqual(sum(g) / len(g), 0.8 * _nominal, f"{ch} {name} mean")
                self.assertLessEqual(max(g), gap_max, f"{ch} {name} largest gap")

    def test_validate_agrees_with_tsduck(self):
        """The in-tree section check counts the same tables TSDuck finds, and every CRC is good."""
        for made in (self.path, self.cable):
            r = atsc.validate(made["cold"])
            self.assertEqual((r["bad_crc"], r["mgt_mismatch"]), (0, []))
            self.assertEqual(r["packets"], os.path.getsize(made["cold"]) // 188)
            found = tables(made["cold"], 0, *range(0x20, 0x22), 0x1FFB, *range(0x1D00, 0x1D04),
                           *range(0x1E00, 0x1E04))  # fmt: skip
            self.assertEqual(r["tables"], {k: len(v) for k, v in found.items()})

    def test_a_broken_section_is_seen_by_both(self):
        with open(self.path["cold"], "rb") as f:
            data = bytearray(f.read())
        pat = next(
            o for o in range(0, len(data), 188) if data[o + 1] & 0x40 and data[o + 1] & 0x1F == 0
            and data[o + 2] == 0
        )  # fmt: skip
        n = 3 + (((data[pat + 6] & 0xF) << 8) | data[pat + 7])  # section after the pointer field
        data[pat + 5 + n - 1] ^= 0xFF  # its CRC's last byte
        path = os.path.join(self.tmp, "broken.ts")
        with open(path, "wb") as f:
            f.write(data)
        good = atsc.validate(self.path["cold"])
        bad = atsc.validate(path)
        self.assertEqual((bad["ok_crc"], bad["bad_crc"]), (good["ok_crc"] - 1, 1))
        self.assertEqual(len(tables(path, 0)["PAT"]), len(tables(self.path["cold"], 0)["PAT"]) - 1)


class FakeGenerator:
    """make with the generator replaced: the loop is a small file, tsp copies a stream chosen by
    the test, so what is under test is make's own checks and housekeeping."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="atsc-make-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = os.path.join(self.tmp, "cache")
        self.stream = b""
        self.runs = []

        self.loops_made = 0

        def loop(_lu, _rf, path):
            self.loops_made += 1
            with open(path, "wb") as f:
                f.write(b"loop")

        def tsp(_lu, _rf, _d, _loop, out):
            self.runs.append(out)
            with open(out, "wb") as f:
                f.write(self.stream)

        for name, fn in (("tools", lambda: []), ("_make_loop", loop), ("_tsp", tsp),
                         ("_write_tables", lambda *a: None)):  # fmt: skip
            p = mock.patch.object(atsc, name, fn)
            p.start()
            self.addCleanup(p.stop)


def packet(pid, payload):
    head = bytes([0x47, 0x40 | (pid >> 8), pid & 0xFF, 0x10])
    return head + b"\x00" + payload + b"\xff" * (183 - len(payload))


def long_section(table_id, body):
    length = len(body) + 4
    sec = bytes([table_id, 0xB0 | (length >> 8), length & 0xFF]) + body
    return sec + mux.crc32_mpeg(sec).to_bytes(4, "big")


def psip_stream(drop=(), bad_crc=False):
    """The tables a made stream must hold, one section each, minus the table names in drop."""
    pat = long_section(0x00, b"\x03\xf6\xc1\x00\x00\x00\x01\xe0\x20")
    mgt = long_section(0xC7, b"\x00\x00\xc1\x00\x00\x00\x00\x00\xf0\x00")
    parts = {
        "PAT": (0, pat),
        "MGT": (atsc.BASE_PID, mgt),
        "TVCT": (atsc.BASE_PID, long_section(0xC8, b"\x03\xf6\xc1\x00\x00\x00\x00\x00")),
        "STT": (atsc.BASE_PID, long_section(0xCD, b"\x00\x00\xc1\x00\x00\x00" + bytes(7))),
        "EIT": (0x1D00, long_section(0xCB, b"\x1b\x59\xc1\x00\x00\x00\x00")),
    }
    out = b""
    for name, (pid, sec) in parts.items():
        if name in drop:
            continue
        if bad_crc and name == "PAT":
            sec = sec[:-1] + bytes([sec[-1] ^ 1])
        out += packet(pid, sec)
    return out


class PublishChecksTest(FakeGenerator, unittest.TestCase):
    def test_a_complete_stream_is_kept(self):
        self.stream = psip_stream()
        path = atsc.make(self.cache, ATSC, "14", NOW)
        self.assertEqual(path, atsc.stream_path(self.cache, ATSC, "14", NOW))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), self.stream)

    def test_a_stream_missing_a_table_is_refused_and_not_kept(self):
        for table in ("PAT", "TVCT", "MGT", "STT", "EIT"):
            with self.subTest(table):
                self.stream = psip_stream(drop=(table,))
                with self.assertRaisesRegex(mux.Error, f"no {table}"):
                    atsc.make(self.cache, ATSC, "14", NOW)
                self.assertEqual([n for n in os.listdir(self.cache) if n.endswith(".ts")],
                                 [n for n in os.listdir(self.cache) if n.startswith("loop")])  # fmt: skip

    def test_cable_wants_a_cvct(self):
        self.stream = psip_stream()  # a TVCT, as on the air
        with self.assertRaisesRegex(mux.Error, "no CVCT"):
            atsc.make(self.cache, ATSC, "C78", NOW)

    def test_a_bad_crc_is_refused_and_leaves_nothing_behind(self):
        self.stream = psip_stream(bad_crc=True)
        with self.assertRaisesRegex(mux.Error, "does not validate"):
            atsc.make(self.cache, ATSC, "14", NOW)
        left = sorted(os.listdir(self.cache))
        self.assertFalse([n for n in left if n.startswith("rf") or n.endswith(".work")], left)

    def test_a_stream_without_sections_is_refused(self):
        self.stream = b""
        with self.assertRaisesRegex(mux.Error, "does not validate"):
            atsc.make(self.cache, ATSC, "14", NOW)

    def test_an_error_does_not_cache_a_failed_attempt(self):
        self.stream = psip_stream(drop=("EIT",))
        with self.assertRaises(mux.Error):
            atsc.make(self.cache, ATSC, "14", NOW)
        self.stream = psip_stream()
        path = atsc.make(self.cache, ATSC, "14", NOW)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(len(self.runs), 2)

    def test_without_tools_it_says_what_to_install(self):
        with mock.patch.object(atsc, "tools", return_value=["tsp", "ffmpeg"]):
            with self.assertRaisesRegex(mux.Error, "no tsp, ffmpeg on this host: install TSDuck"):
                atsc.make(self.cache, ATSC, "14", NOW)
        self.assertFalse(os.path.exists(self.cache))


class CacheKeepingTest(FakeGenerator, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.stream = psip_stream()

    def ts(self):
        return sorted(n for n in os.listdir(self.cache) if n.endswith(".ts"))

    def test_loop_is_made_once_and_shared_by_the_blocks(self):
        atsc.make(self.cache, ATSC, "14", NOW)
        atsc.make(self.cache, ATSC, "14", NOW + 3 * 3600)
        self.assertEqual(len(loops(self.cache)), 1)
        self.assertEqual(self.loops_made, 1)

    def test_whoever_gets_the_lock_second_finds_the_stream_made(self):
        """Two VMs needing the same stream: the one that waited on the lock makes nothing."""
        import contextlib

        path = atsc.stream_path(self.cache, ATSC, "14", NOW)

        @contextlib.contextmanager
        def other_got_it_first(cache, prefix):
            with open(path, "wb") as f:
                f.write(b"made by the other")
            yield

        with mock.patch.object(atsc, "cache_lock", other_got_it_first):
            self.assertEqual(atsc.make(self.cache, ATSC, "14", NOW), path)
        self.assertEqual((self.runs, self.loops_made), ([], 0))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"made by the other")

    def test_a_new_block_makes_a_new_stream_and_drops_the_old_one(self):
        old = atsc.make(self.cache, ATSC, "14", NOW)
        new = atsc.make(self.cache, ATSC, "14", atsc.block0(NOW) + 3 * 3600)
        self.assertNotEqual(old, new)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        # within one block the stream stays
        self.assertEqual(atsc.make(self.cache, ATSC, "14", atsc.block0(NOW) + 3 * 3600 + 5), new)

    def test_other_channels_and_lineups_streams_stay(self):
        other = dict(ATSC, key="deadbeef" + ATSC["key"][8:])
        keep = [atsc.make(self.cache, ATSC, "7", NOW), atsc.make(self.cache, other, "14", NOW)]
        atsc.make(self.cache, ATSC, "14", NOW)
        atsc.make(self.cache, ATSC, "14", atsc.block0(NOW) + 3 * 3600)
        for path in keep:
            self.assertTrue(os.path.exists(path), path)

    def test_key_follows_the_lineup_channel_and_block(self):
        a = atsc.stream_key(ATSC, "7", NOW)
        self.assertEqual(atsc.stream_key(ATSC, "7", NOW + 60), a)
        self.assertNotEqual(atsc.stream_key(ATSC, "14", NOW), a)
        self.assertNotEqual(atsc.stream_key(ATSC, "7", NOW + 3 * 3600), a)
        self.assertNotEqual(atsc.stream_key(dict(ATSC, key="0" * 16), "7", NOW), a)

    def test_prune_removes_only_other_lineups_streams_and_loops(self):
        other = dict(ATSC, key="deadbeef" + ATSC["key"][8:])
        atsc.make(self.cache, ATSC, "7", NOW)
        atsc.make(self.cache, other, "7", NOW)
        for name in ("notes.txt", "rf07-zzzz.ts"):
            open(os.path.join(self.cache, name), "w").close()
        gone = atsc.prune(self.cache, {ATSC["key"][:8]})
        self.assertEqual(len(gone), 2)  # the stream and the loop of the other lineup
        self.assertTrue(all(n.split("-")[1] == "deadbeef" for n in gone), gone)
        self.assertEqual(atsc.prune(os.path.join(self.tmp, "none"), set()), [])
        self.assertTrue(os.path.exists(os.path.join(self.cache, "notes.txt")))
