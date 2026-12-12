#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's own broadcast, without a VM or tools: the lineup file format (beanjar/tuner/lineup.py)
and its errors, the built-in lineups as files, a lineup set and reset in a VM's state; a user's
transport stream (beanjar/tuner/user_stream.py): its errors and warnings on small synthesised streams, and
the loop over it (tuner.RecordedStream: cuts, continuity counters and the discontinuity
indicator over the wrap); the CLI's lineup and --stream for a VM on another host."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "host", "core"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tests", "lib"))

import hostfake
from beanjar.access import remote
from beanjar.cli import main
from beanjar.tuner import antenna, band, lineup, mux, user_stream
from beanjar.tuner import arib as arib

ATSC_MIN = """
broadcast = "atsc"

[[rf]]
channel = 20
tsid = 2020

[[rf.services]]
major = 20
minor = 1
name = "MINE"
source_id = 2001
events = [{ title = "Show", minutes = 30 }]
"""

ARIB_MIN = """
broadcast = "arib"

[[rf]]
channel = 30
network_id = 0x7FD1
tsid = 0x7FD1
area_code = 0x5A5
remote_key = 3

[[rf.services]]
service_id = 0x0408
name = "テスト"
bml = "page"
events = [{ title = "番組", minutes = 60, text = "説明" }]
"""


def parse(text, base="/nonexistent", **kw):
    return lineup.parse(text, "t.toml", base, **kw)


class FormatTest(unittest.TestCase):
    def test_builtin_lineups(self):
        atsc = lineup.default("atsc")
        self.assertEqual([rf["rf"] for rf in atsc["rf"]], ["7", "14", "33", "C78"])
        self.assertEqual(
            [(rf["medium"], rf.get("modulation")) for rf in atsc["rf"]],
            [("air", None)] * 3 + [("cable", "qam256")],
        )
        svc = atsc["rf"][0]["services"][0]
        self.assertEqual(
            {k: svc[k] for k in ("major", "minor", "name", "source_id", "program")},
            {"major": 7, "minor": 1, "name": "BJ7", "source_id": 7001, "program": 1},
        )
        self.assertEqual((svc["picture"], svc["sound"], svc["label"]),
                         ({"pattern": "testsrc2"},
                          [{"tone": 520, "language": "eng"}, {"tone": 650, "language": "spa"}],
                          True))  # fmt: skip
        self.assertEqual(svc["captions"]["language"], "eng")
        self.assertTrue(os.path.isfile(svc["captions"]["file"]))
        self.assertIn(svc["captions"]["file"], lineup.paths(atsc))
        self.assertEqual(svc["events"][0]["minutes"], 60)
        arib_lu = lineup.default("arib")
        rf = arib_lu["rf"][0]
        self.assertEqual(
            (rf["channel"], rf["network_id"], rf["tsid"], rf["area_code"], rf["remote_key"]),
            (27, 0x7FD0, 0x7FD0, 0x5A5, 1),
        )
        self.assertEqual(rf["services"][0]["service_id"], 0x0400)
        self.assertTrue(os.path.isfile(os.path.join(rf["services"][0]["bml"], "startup.bml")))
        # the built-in lineups are the tuner's
        self.assertEqual(antenna.ATSC.channels, ["7", "14", "33", "C78"])
        self.assertEqual(antenna.ATSC.services("7"), ["7.1 BJ7", "7.2 BJ7-2"])
        self.assertEqual(antenna.ATSC.services("C78"), ["78.1 BJC78"])
        self.assertEqual(antenna.ARIB.services("27"), ["1 ビーンジャー１"])
        dvb = lineup.default("dvb")
        self.assertEqual(
            [(rf["rf"], rf["system"]) for rf in dvb["rf"]], [("21", "t"), ("C38", "c")]
        )
        self.assertEqual(
            [(s["service_id"], s["lcn"], s["name"]) for rf in dvb["rf"] for s in rf["services"]],
            [
                (0x2001, 1, "Beanjar Eins"),
                (0x2002, 2, "Beanjar Zwei"),
                (0x3001, 10, "Beanjar Kabel"),
            ],
        )
        self.assertEqual((dvb["timezone"], dvb["country"]), ("Europe/London", "GBR"))
        self.assertEqual([rf["onid"] for rf in dvb["rf"]], [0x233A, 0xFF02])
        self.assertEqual(
            (dvb["rf"][1]["modulation"], dvb["rf"][1]["symbol_rate"]), ("qam256", 6900000)
        )
        self.assertEqual(antenna.DVB.services("21"), ["1 Beanjar Eins", "2 Beanjar Zwei"])

    def test_round_trip(self):
        """A built-in lineup installed and read back is the same lineup: the same key, values and
        files."""
        for b in ("atsc", "arib", "dvb"):
            with tempfile.TemporaryDirectory() as d:
                dest = os.path.join(d, "lineup")
                got = lineup.install(lineup.default_path(b), dest, b)
                want = lineup.default(b)
                self.assertEqual(got["key"], want["key"], b)
                self.assertEqual(lineup.public(got), lineup.public(want))
                self.assertEqual(got["text"], want["text"])
                for p in lineup.paths(got):
                    self.assertTrue(p.startswith(dest + os.sep), p)

    def test_defaults_and_values(self):
        lu = parse(ATSC_MIN)
        (svc,) = lu["rf"][0]["services"]
        self.assertEqual(svc["long_name"], "MINE")
        self.assertEqual(svc["program"], 1)
        self.assertEqual(svc["picture"], {"pattern": "testsrc2"})
        self.assertTrue(svc["label"])  # a test pattern is labelled; a picture of the user's not
        own = parse(ATSC_MIN + 'picture = { image = "a.png" }\n', check_files=False)
        self.assertFalse(own["rf"][0]["services"][0]["label"])
        self.assertEqual(svc["events"], [{"title": "Show", "minutes": 30, "text": ""}])
        self.assertEqual(lu["timezone"], "America/New_York")
        self.assertEqual(lu["video"], lineup.default("atsc")["video"])  # the built-in's
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "page"))
            with open(os.path.join(d, "page", "startup.bml"), "wb") as f:
                f.write(b"<bml/>")
            lu = parse(ARIB_MIN, d)
            rf = lu["rf"][0]
            self.assertEqual((rf["ts_name"], rf["network_name"]), ("テスト", "テスト"))
            self.assertEqual(rf["services"][0]["provider"], "テスト")
            self.assertEqual(rf["services"][0]["bml"], os.path.join(d, "page"))
            self.assertEqual(lineup.public(lu)["rf"][0]["services"][0]["bml"], "page")
            # the key follows a file's content
            key = lu["key"]
            with open(os.path.join(d, "page", "startup.bml"), "wb") as f:
                f.write(b"<bml>other</bml>")
            os.utime(os.path.join(d, "page", "startup.bml"), ns=(1, 1))
            self.assertNotEqual(parse(ARIB_MIN, d)["key"], key)

    def test_codes(self):
        """codes = true: each service's stream name (its channel number as the set shows it) and its
        tracks' numbers over the lineup; without the key, no codes and no "code" keys at all."""
        self.assertFalse(lineup.default("atsc")["codes"])
        self.assertNotIn("code", lineup.default("atsc")["rf"][0]["services"][0])
        with open(lineup.default_path("atsc"), encoding="utf-8") as f:
            text = "codes = true\n" + f.read()
        lu = parse(text, lineup.DEFAULTS_DIR)
        got = [(s["code"], [t["code"] for t in s["sound"]]) for rf in lu["rf"]
               for s in rf["services"]]  # fmt: skip
        self.assertEqual(
            got, [("7.1", [1, 2]), ("7.2", [3]), ("14.1", [4]), ("33.1", [5]), ("c78.1", [6])]
        )
        self.assertNotEqual(lu["key"], lineup.default("atsc")["key"])
        self.assertEqual(lineup.public(lu)["rf"][0]["services"][0]["code"], "7.1")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "page"))
            with open(os.path.join(d, "page", "startup.bml"), "wb") as f:
                f.write(b"<bml/>")
            # remote key 3, service 0x0408 (its number in the TS 0): 031
            (svc,) = parse("codes = true\n" + ARIB_MIN, d)["rf"][0]["services"]
            self.assertEqual(svc["code"], "031")
        with self.assertRaises(lineup.Error):
            parse("codes = 1\n" + ATSC_MIN)

    def test_codes_tones_clear_of_dtmf(self):
        """With codes, a tone on (or within 2.5 % of) a DTMF frequency, or whose second or third
        harmonic is, is refused: it hides the marks. Every built-in lineup keeps clear."""
        tone = ATSC_MIN.replace("source_id = 2001\n", "source_id = 2001\nsound = { tone = 770 }\n")
        parse(tone)  # without codes, any tone
        with self.assertRaises(lineup.Error) as e:
            parse("codes = true\n" + tone)
        self.assertIn(
            "rf[0].services[0].sound[0].tone: 770 Hz is within 2.5% of the DTMF frequency 770 Hz",
            str(e.exception),
        )
        with self.assertRaises(lineup.Error):
            parse("codes = true\n" + tone.replace("770", "710"))  # 1.9 % above 697: no marks heard
        with self.assertRaises(lineup.Error) as e:
            parse("codes = true\n" + tone.replace("770", "600"))
        self.assertIn("600 Hz's harmonic 2 (1200 Hz) is within 2.5% of the DTMF frequency 1209 Hz",
                      str(e.exception))  # fmt: skip
        parse("codes = true\n" + tone.replace("770", "720"))
        for name in sorted(os.listdir(lineup.DEFAULTS_DIR)):
            if not name.endswith(".toml"):
                continue
            with open(os.path.join(lineup.DEFAULTS_DIR, name), encoding="utf-8") as f:
                parse("codes = true\n" + f.read(), lineup.DEFAULTS_DIR, check_files=False)

    def test_errors(self):
        cases = [
            ("broadcast = 'isdb'\n[[rf]]\n", "broadcast: 'isdb': atsc, arib, dvb"),
            (ATSC_MIN.replace("tsid = 2020", "tsid = 2020\ncolour = 1"), "rf[0]: unknown key colour"),
            (ATSC_MIN.replace("source_id = 2001\n", ""), "rf[0].services[0]: source_id is missing"),
            (ATSC_MIN.replace("channel = 20", "channel = 40"), "rf[0].channel: 40 is out of range"),
            (ATSC_MIN.replace('"MINE"', '"TOOLONGNAME"'), "is longer than 7 characters"),
            (ATSC_MIN.replace("events = [{ title = \"Show\", minutes = 30 }]", "events = []"),
             "events: must be a list of one event or more"),
            (ATSC_MIN + 'picture = "life"\n', "no test pattern 'life'"),
            (ATSC_MIN + 'picture = { image = "../x.png" }\n', "stays inside the lineup file's folder"),
            (ATSC_MIN + 'picture = { image = "/x.png" }\n', "give it relative to the lineup file"),
            (ATSC_MIN + 'picture = { video = "clip.mp4" }\n', "clip.mp4: no such file"),
            (ATSC_MIN + "sound = { tone = 5 }\n", "sound.tone: 5 is out of range"),
            (ATSC_MIN + "sound = [{ tone = 400 }, { tone = 500 }]\n",
             "sound[1]: language is missing"),
            (ATSC_MIN + 'sound = [{ tone = 400 }, { tone = 500, language = "eng" }]\n',
             "language eng is given twice"),
            (ATSC_MIN + 'sound = { tone = 400, language = "English" }\n',
             "an ISO 639-2 language code"),
            (ATSC_MIN + "sound = [" + ", ".join(
                f'{{ tone = {400 + n}, language = "{c}" }}' for n, c in enumerate(("eng", "spa", "fra", "deu"))
            ) + "]\n", "a list of 1 to 3"),
            (ATSC_MIN + "sound = []\n", "a list of 1 to 3"),
            (ATSC_MIN + 'captions = { file = "cc.scc" }\n', "cc.scc: no such file"),
            (ATSC_MIN + 'captions = { file = "cc.scc", service = 2 }\n', "unknown key service"),
            (ARIB_MIN + 'captions = { file = "cc.scc" }\n', "unknown key captions"),
            (ATSC_MIN + ATSC_MIN.split("broadcast = \"atsc\"\n")[1], "RF 20 is given twice"),
            (ATSC_MIN.replace("channel = 20", 'channel = 20\nmedium = "sky"'), "medium: 'sky': air or cable"),
            (ATSC_MIN.replace("channel = 20", "channel = 20\nmodulation = \"qam64\""),
             "a cable channel's"),
            (ATSC_MIN.replace("channel = 20", 'channel = 136\nmedium = "cable"'),
             "rf[0].channel: 136 is out of range (1 to 135)"),
            (ATSC_MIN.replace("channel = 20", 'channel = 20\nmedium = "cable"\nmodulation = "qam1024"'),
             "modulation: 'qam1024': qam64 or qam256"),
            ('timezone = "Mars/Base"\n' + ATSC_MIN, "no time zone"),
            ("broadcast = 'atsc'\nrf = [", "not TOML"),
            (ARIB_MIN.replace("remote_key = 3", "remote_key = 13").replace('bml = "page"\n', ""),
             "remote_key: 13 is out of range"),
            (ARIB_MIN, "page: no such folder"),
        ]  # fmt: skip
        for text, want in cases:
            with self.subTest(want=want), self.assertRaises(lineup.Error) as e:
                parse(text)
            self.assertIn(want, str(e.exception))
        with self.assertRaises(lineup.Error) as e:
            parse(ATSC_MIN, broadcast="arib")
        self.assertIn(
            "the lineup is atsc, the board's broadcast standard is arib", str(e.exception)
        )
        # tracks: the first one's language defaults to the standard's, the others name theirs
        lu = parse(ATSC_MIN + 'sound = [{ tone = 400 }, { file = "b.ac3", language = "spa" }]\n'
                   'captions = { file = "cc.scc", language = "spa" }\n', check_files=False)  # fmt: skip
        svc = lu["rf"][0]["services"][0]
        self.assertEqual(svc["sound"], [{"tone": 400, "language": "eng"},
                                        {"file": "/nonexistent/b.ac3", "language": "spa"}])  # fmt: skip
        self.assertEqual(svc["captions"], {"file": "/nonexistent/cc.scc", "language": "spa"})
        self.assertEqual(lineup.paths(lu), ["/nonexistent/b.ac3", "/nonexistent/cc.scc"])
        self.assertIsNone(parse(ATSC_MIN)["rf"][0]["services"][0]["captions"])
        arib_lu = parse(ARIB_MIN, check_files=False)
        self.assertEqual(
            arib_lu["rf"][0]["services"][0]["sound"], [{"tone": 1000, "language": "jpn"}]
        )
        # a lineup whose files are elsewhere (a host fed from another machine)
        self.assertEqual(parse(ARIB_MIN, check_files=False)["rf"][0]["rf"], "30")

    def test_bml_folder_needs_startup(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "page"))
            with open(os.path.join(d, "page", "menu.bml"), "wb") as f:
                f.write(b"<bml/>")
            with self.assertRaises(lineup.Error) as e:
                parse(ARIB_MIN, d)
            self.assertIn("no startup.bml", str(e.exception))

    def test_arib_tables_of_several_services(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "page"))
            with open(os.path.join(d, "page", "startup.bml"), "wb") as f:
                f.write(b"<bml/>")
            text = ARIB_MIN + (
                '\n[[rf.services]]\nservice_id = 0x0409\nname = "二"\n'
                'events = [{ title = "x", minutes = 30 }]\n'
            )
            lu = parse(text, d)
            rf = lu["rf"][0]
            mods = [arib.service_module(s) for s in rf["services"]]
            self.assertIsNotNone(mods[0])
            self.assertIsNone(mods[1])
            t = arib._tables(rf, 1_800_000_000, mods)
            self.assertIn('service_id="1032" program_map_PID="0x1F0"', t["pat"])
            self.assertIn('service_id="1033" program_map_PID="0x1F1"', t["pat"])
            self.assertIn("0x740", t["pmt0"])
            self.assertNotIn("data_component", t["pmt1"])
            self.assertIn('PCR_PID="0x121"', t["pmt1"])
            self.assertIn('remote_control_key_id="3"', t["nit"])
            self.assertIn(f'value="{band.jp_uhf_hz(30)}"', t["nit"])
            self.assertEqual(t["eit"].count("<EIT "), 2)

    def test_arib_second_sound_track(self):
        """A second AAC track: its own PID and component tag in the PMT, and in each event an
        audio component of its language beside the main one."""
        text = ARIB_MIN.replace(
            'bml = "page"\n', 'sound = [{ tone = 500 }, { tone = 600, language = "eng" }]\n'
        )
        rf = parse(text)["rf"][0]
        t = arib._tables(rf, 1_800_000_000, [None])
        self.assertIn(
            'elementary_PID="0x112">\n    <stream_identifier_descriptor component_tag="0x10"',
            t["pmt0"],
        )
        self.assertIn(
            'elementary_PID="0x113">\n    <stream_identifier_descriptor component_tag="0x11"',
            t["pmt0"],
        )
        self.assertIn('component_tag="0x10" stream_type="0x0F" main_component="true"', t["eit"])
        self.assertIn('component_tag="0x11" stream_type="0x0F" main_component="false"', t["eit"])
        self.assertIn('ISO_639_language_code="eng"', t["eit"])
        keep, remap = mux.ff_remap(
            rf["services"], lambda i, k: arib.video_pid(i) if k is None else arib.audio_pid(i, k)
        )
        self.assertEqual(remap, ["256=273", "257=274", "258=275"])


# ---- streams ----


def ts_packet(pid, payload=b"", start=False, cc=0, tsc=0, pcr=None, disc=False):
    head = bytes([0x47, (0x40 if start else 0) | (pid >> 8), pid & 0xFF])
    adapt = b""
    if pcr is not None:
        base, ext = pcr // 300, pcr % 300
        field = bytes([
            (base >> 25) & 0xFF, (base >> 17) & 0xFF, (base >> 9) & 0xFF, (base >> 1) & 0xFF,
            ((base & 1) << 7) | 0x7E | (ext >> 8), ext & 0xFF,
        ])  # fmt: skip
        adapt = bytes([7, 0x10 | (0x80 if disc else 0)]) + field
    afc = (2 if adapt else 0) | (1 if payload or not adapt else 0)
    head += bytes([(tsc << 6) | (afc << 4) | (cc & 0xF)])
    body = adapt + ((b"\x00" + payload) if start else payload)
    return head + body + b"\xff" * (184 - len(body))


def psi(table_id, body):
    length = len(body) + 4
    sec = bytes([table_id, 0xB0 | (length >> 8), length & 0xFF]) + body
    return sec + mux.crc32_mpeg(sec).to_bytes(4, "big")


PAT = psi(0x00, b"\x00\x01\xc1\x00\x00" + b"\x00\x01\xe1\x00")  # program 1, PMT 0x100


def nit(tag, freq_field):
    desc = bytes([tag, len(freq_field)]) + freq_field
    entry = b"\x00\x01\x00\x01" + bytes([0xF0 | (len(desc) >> 8), len(desc) & 0xFF]) + desc
    body = (
        b"\x00\x01\xc1\x00\x00"
        + b"\xf0\x00"
        + bytes([0xF0 | (len(entry) >> 8), len(entry)])
        + entry
    )
    return psi(0x40, body)


def stream(path, seconds=2.0, rate=188 * 8 * 100, tsc_at=None, pat=True, pcr=True, extra=()):
    """A small stream: 100 packets a second at rate, PAT every 10, PCR on 0x100 every 5, video
    payload on 0x100 starting a PES every 10, and extra packets (PSI) first."""
    pkts = list(extra)
    n = int(seconds * rate / 8 / 188)
    per_tick = 27_000_000 * 188 * 8 // rate
    for i in range(len(pkts), n):
        if pat and i % 10 == 0:
            pkts.append(ts_packet(0, PAT, start=True, cc=i // 10))
        elif pcr and i % 5 == 1:
            pkts.append(ts_packet(0x100, b"", pcr=i * per_tick, cc=i))
        else:
            tsc = 2 if tsc_at is not None and i >= tsc_at else 0
            pkts.append(ts_packet(0x101, b"v" * 10, start=i % 10 == 2, cc=i, tsc=tsc))
    with open(path, "wb") as f:
        f.write(b"".join(pkts))
    return pkts


class StreamCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "rec.ts")

    def check(self, broadcast="atsc", ch=20):
        center = band.center_hz(broadcast, str(ch))
        return user_stream.inspect(self.path, broadcast, center, ch)

    def error(self, want, **kw):
        with self.assertRaises(antenna.Error) as e:
            self.check(**kw)
        self.assertIn(want, str(e.exception))

    def test_good(self):
        stream(self.path)
        rec = self.check()
        self.assertEqual((rec["packets"], rec["rate"], rec["programs"]), (200, 188 * 8 * 100, [1]))
        self.assertEqual(rec["pcr_pids"], [0x100])
        self.assertEqual(rec["seconds"], 2.0)
        self.assertEqual(rec["cuts"][str(0x101)], [2, 192])  # the first and last PES starts
        self.assertIn("neither a NIT nor ATSC PSIP", rec["warnings"][0])
        self.assertIn("no STT", rec["warnings"][1])

    def test_not_packets(self):
        stream(self.path)
        with open(self.path, "ab") as f:
            f.write(b"\x47" * 10)
        self.error("not a whole number of 188-byte packets")
        with open(self.path, "wb") as f:
            f.write(b"\x47" * 192 * 10)
        self.error("192-byte M2TS")

    def test_unsynced(self):
        pkts = stream(self.path)
        pkts[7] = b"\x00" + pkts[7][1:]
        with open(self.path, "wb") as f:
            f.write(b"".join(pkts))
        self.error("packet 7 (byte 1316) has no sync byte 0x47")

    def test_scrambled(self):
        stream(self.path, tsc_at=50)  # at 0.5 s
        self.error("scrambled (transport_scrambling_control 2 on PID 0x0101 at 0.5 s)")
        self.error("B-CAS")
        stream(self.path, seconds=8, tsc_at=700)  # at 7 s: past the first seconds
        self.assertIn("scrambled packets from 7 s on", self.check()["warnings"][-1])

    def test_no_pat_no_pcr(self):
        stream(self.path, pat=False)
        self.error("no PAT")
        stream(self.path, pcr=False)
        self.error("no PCR")

    def test_standard_and_frequency(self):
        # ISDB-T delivery: area/guard/mode, then UHF 30 in 1/7 MHz
        isdbt = nit(0xFA, b"\x5a\x56" + round(band.jp_uhf_hz(30) * 7 / 1e6).to_bytes(2, "big"))
        tot = bytes([0x70, 0x70, 0x05]) + mux.jst_time(1_800_000_000)
        extra = [ts_packet(0x10, isdbt, start=True), ts_packet(0x14, tot, start=True)]
        stream(self.path, extra=extra)
        self.assertEqual(self.check("arib", 30)["warnings"], [])
        self.assertEqual(self.check("arib", 30)["standard"], ["arib"])
        w = self.check("arib", 31)["warnings"]
        self.assertIn("delivery descriptor gives 575.143 MHz and RF 31 is 581.143 MHz", w[0])
        w = self.check("atsc", 20)["warnings"]
        self.assertIn("tables are ISDB-T (NIT) and the board's broadcast standard is atsc", w[0])
        dvbt = nit(0x5A, (474_000_000 // 10).to_bytes(4, "big") + b"\x00" * 7)
        stream(self.path, extra=[ts_packet(0x10, dvbt, start=True)])
        w = self.check("arib", 30)["warnings"]
        self.assertIn("tables are DVB (NIT)", w[0])
        self.assertIn("gives 474.000 MHz", w[1])
        self.assertIn("no TDT or TOT", w[2])


class LoopTest(unittest.TestCase):
    def test_wrap(self):
        """Over the wrap: each PID from its first start to before its last, the counters on, and
        the first PCR after the wrap marked as a discontinuity."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rec.ts")
            pkts = stream(path, seconds=1.0)
            rec = user_stream.inspect(path, "atsc")
            s = antenna.RecordedStream(path, rec, clock={})
            out = s.next(3.05)  # three loops and a bit
            self.assertEqual(s.loops, 3)
            got = [out[i : i + 188] for i in range(0, len(out), 188)]

            def pid_of(p):
                return ((p[1] & 0x1F) << 8) | p[2]

            def kept(i):
                cut = rec["cuts"].get(str(pid_of(pkts[i])))
                return cut is None or cut[0] <= i < cut[1]

            loop = [i for i in range(len(pkts)) if kept(i)]
            self.assertEqual(len(got), 3 * len(loop) + len([i for i in loop if i < 5]))
            ccs = {}
            for i, p in enumerate(got):
                if p[3] & 0x10:
                    pid = pid_of(p)
                    if pid in ccs:
                        self.assertEqual(p[3] & 0xF, (ccs[pid] + 1) & 0xF, f"packet {i}")
                    ccs[pid] = p[3] & 0xF
            disc = [i for i, p in enumerate(got) if p[3] & 0x20 and p[5] & 0x10 and p[5] & 0x80]
            first_pcr = loop.index(1)  # the file's first PCR packet
            self.assertEqual(disc, [k * len(loop) + first_pcr for k in (1, 2, 3)])
            # after each wrap the video starts with a PES start
            first_video = next(n for n, i in enumerate(loop) if pid_of(pkts[i]) == 0x101)
            for k in (1, 2):
                self.assertTrue(got[k * len(loop) + first_video][1] & 0x40)

    def test_first_loop_unchanged_but_cuts(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rec.ts")
            pkts = stream(path, seconds=1.0)
            rec = user_stream.inspect(path, "atsc")
            s = antenna.RecordedStream(path, rec, clock={})
            out = s.next(0.99)
            got = [out[i : i + 188] for i in range(0, len(out), 188)]
            want = []
            for i, p in enumerate(pkts[:99]):
                cut = rec["cuts"].get(str(((p[1] & 0x1F) << 8) | p[2]))
                if cut is None or cut[0] <= i < cut[1]:
                    want.append(p)
            self.assertEqual(len(got), len(want))

            # the PAT's packets, whose counters run on, are as they were
            def pat(ps):
                return [p for p in ps if p[1] & 0x1F == 0 and p[2] == 0]

            self.assertEqual(pat(got), pat(want))


# ---- a VM's lineup and streams ----


class VM:
    name = "tv"

    def __init__(self, d):
        self.state_dir = os.path.join(d, "state")
        self.run_dir = os.path.join(d, "run")
        self.library = mock.Mock(root=d)
        self.library.vms = lambda: [self]

    def target(self):
        return ("o22", "queue")


class VmTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.vm = VM(tmp.name)
        self.tree = mock.Mock()
        self.tree.cache.return_value = os.path.join(tmp.name, "cache")
        self.made = []
        for name, value in (
            ("has_tuner", lambda target: True),
            ("vm_broadcast", lambda vm: "atsc"),
            ("make", lambda cache, channels, hint="", lu=None: self.made.append((lu.own, list(channels)))),
        ):  # fmt: skip
            p = mock.patch.object(antenna, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_set_show_reset(self):
        src = os.path.join(self.dir, "mine")
        os.makedirs(src)
        with open(os.path.join(src, "lineup.toml"), "w") as f:
            f.write(ATSC_MIN + 'picture = { image = "art/logo.png" }\n')
        os.makedirs(os.path.join(src, "art"))
        with open(os.path.join(src, "art", "logo.png"), "wb") as f:
            f.write(b"png")
        antenna.save_map(self.vm.state_dir, ["7", "14"])
        data = antenna.lineup_set(self.vm, self.tree, os.path.join(src, "lineup.toml"))
        self.assertEqual((data["lineup"], data["unmapped"]), ("own", ["7", "14"]))
        self.assertEqual(antenna.mapped(self.vm.state_dir), [])
        shutil.rmtree(src)  # the VM no longer depends on the user's files
        shown = antenna.lineup_show(self.vm)
        self.assertEqual(
            shown["values"]["rf"][0]["services"][0]["picture"], {"image": "art/logo.png"}
        )
        self.assertIn('name = "MINE"', shown["text"])
        st = antenna.status(self.vm)
        self.assertEqual(
            [(c["channel"], c["services"]) for c in st["channels"]], [("20", ["20.1 MINE"])]
        )
        self.assertEqual(st["lineup"], "own")
        antenna.change(self.vm, self.tree, add=["20"])
        self.assertEqual(self.made[-1], (True, ["20"]))
        with self.assertRaises(antenna.Error):
            antenna.change(self.vm, self.tree, add=["7"])  # not the own lineup's
        data = antenna.lineup_reset(self.vm, self.tree)
        self.assertEqual((data["lineup"], data["unmapped"]), ("built-in", ["20"]))
        self.assertEqual(antenna.lineup_show(self.vm)["text"], lineup.default("atsc")["text"])

    def cached(self, *names):
        cache = os.path.join(self.dir, "cache")
        os.makedirs(cache, exist_ok=True)
        for n in names:
            with open(os.path.join(cache, n), "wb") as f:
                f.write(b"ts")
        return cache

    def test_cache_keeps_what_a_lineup_refers_to(self):
        builtin = lineup.default("atsc")["key"][:8]
        other = "0" * 8
        cache = self.cached(
            f"rf07-{builtin}-aaaa.ts",  # the built-in lineup's
            f"loop07-{builtin}-aaaa.ts",
            f"rf20-{other}-bbbb.ts",  # a lineup no one has
            f"loop20-{other}-bbbb.ts",
            f"isdbt30-{other}-cccc.ts",
            "notes.txt",
        )
        # the own lineup being set: its streams stay, the earlier edit's go
        spec = lineup.parse(ATSC_MIN, "-", os.getcwd(), "atsc")
        mine = spec["key"][:8]
        self.cached(f"rf20-{mine}-dddd.ts", f"loop20-{mine}-dddd.ts")
        antenna.lineup_set(self.vm, self.tree, "-", ATSC_MIN)
        self.assertEqual(
            sorted(os.listdir(cache)),
            sorted(
                [
                    f"rf07-{builtin}-aaaa.ts",
                    f"loop07-{builtin}-aaaa.ts",
                    f"rf20-{mine}-dddd.ts",
                    f"loop20-{mine}-dddd.ts",
                    "notes.txt",
                ]
            ),
        )
        # reset: the own lineup's streams go too, the built-in ones stay
        antenna.lineup_reset(self.vm, self.tree)
        self.assertEqual(
            sorted(os.listdir(cache)),
            sorted([f"rf07-{builtin}-aaaa.ts", f"loop07-{builtin}-aaaa.ts", "notes.txt"]),
        )

    def test_cache_keeps_another_vms_lineup(self):
        spec = lineup.parse(ATSC_MIN, "-", os.getcwd(), "atsc")
        theirs = VM(os.path.join(self.dir, "other"))
        self.vm.library.vms = lambda: [self.vm, theirs]
        lineup.install("-", os.path.join(theirs.state_dir, antenna.LINEUP_DIR), "atsc", ATSC_MIN)
        cache = self.cached(f"rf20-{spec['key'][:8]}-eeee.ts")
        antenna.lineup_reset(self.vm, self.tree)
        self.assertEqual(os.listdir(cache), [f"rf20-{spec['key'][:8]}-eeee.ts"])
        # and a mirror of a VM on another host is a lineup in use too
        mirror = antenna.remote_dir(self.dir, "pi", "tv")
        self.vm.library.vms = lambda: [self.vm]
        shutil.rmtree(theirs.state_dir)
        lineup.install("-", os.path.join(mirror, antenna.LINEUP_DIR), "atsc", ATSC_MIN)
        antenna.prune_cache(self.tree, self.vm.library)
        self.assertEqual(len(os.listdir(cache)), 1)
        shutil.rmtree(mirror)
        antenna.prune_cache(self.tree, self.vm.library)
        self.assertEqual(os.listdir(cache), [])

    def test_set_of_another_standard(self):
        with self.assertRaises(antenna.Error) as e:
            antenna.lineup_set(self.vm, self.tree, "-", ARIB_MIN)
        self.assertIn(
            "the lineup is arib, the board's broadcast standard is atsc", str(e.exception)
        )

    def test_fed_lineup_keeps_only_the_file(self):
        with mock.patch.object(antenna, "vm_broadcast", lambda vm: "arib"):
            data = antenna.lineup_set(
                self.vm, self.tree, "-", ARIB_MIN, fed=True
            )  # page/ is elsewhere
            self.assertEqual(data["lineup"], "own")
            lu = antenna.vm_lineup(self.vm.state_dir, "arib")
            self.assertEqual(lu.channels, ["30"])
            with self.assertRaises(mux.Error) as e:
                lu.make("/nonexistent", "30", 0)
            self.assertIn("machine that feeds this VM", str(e.exception))

    def test_stream_map_and_unmap(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path)
        data = antenna.change(self.vm, self.tree, add=["20"], stream=rec_path)
        self.assertIn("no STT", " ".join(data["warnings"]))
        (c,) = [c for c in data["channels"] if c["channel"] == "20"]
        self.assertEqual((c["mapped"], c["stream"], c["services"]), (True, "rec.ts", ["program 1"]))
        copied = os.path.join(self.vm.state_dir, antenna.STREAMS_DIR, "rf20.ts")
        self.assertTrue(os.path.isfile(copied))
        os.unlink(rec_path)  # played from the VM's state
        recorded = antenna.streams(self.vm.state_dir)
        self.assertEqual(recorded["20"]["path"], copied)
        player = antenna.Player("/nonexistent", print, antenna.ATSC, lambda: recorded)
        ready = player.ready(["20"])
        self.assertIsInstance(ready[antenna.ATSC.tuning("20")], antenna.RecordedStream)
        self.assertEqual(
            antenna.channels_of([antenna.ATSC.tuning("20")], antenna.ATSC, recorded), ["20"]
        )
        antenna.change(self.vm, self.tree, remove=["20"])
        self.assertFalse(os.path.exists(copied))
        self.assertEqual(antenna.streams(self.vm.state_dir), {})
        with self.assertRaises(antenna.Error):
            antenna.change(self.vm, self.tree, add=["37"], stream=rec_path)

    def test_bad_stream_is_not_kept(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path, tsc_at=0)
        with self.assertRaises(antenna.Error) as e:
            antenna.change(self.vm, self.tree, add=["20"], stream=rec_path)
        self.assertIn("scrambled", str(e.exception))
        self.assertEqual(antenna.mapped(self.vm.state_dir), [])
        self.assertFalse(
            os.path.exists(os.path.join(self.vm.state_dir, antenna.STREAMS_DIR, "rf20.ts"))
        )


class RemoteTest(unittest.TestCase):
    """lineup set and map --stream for HOST/NAME: the files stay here (the feed's directory for
    the VM), the host gets the lineup's TOML and the stream's name (--fed)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        env = {
            "XDG_CONFIG_HOME": os.path.join(tmp.name, "config"),
            "BEANJAR_LIBRARY": os.path.join(tmp.name, "lib"),
            "XDG_RUNTIME_DIR": tmp.name,
        }
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.calls = []
        mock.patch.object(remote, "transport", self.transport).start()
        self.made = mock.patch.object(antenna, "make").start()
        self.start = mock.patch.object(antenna, "start_feed").start()
        mock.patch.object(antenna, "stop_feed").start()
        self.addCleanup(mock.patch.stopall)
        remote.add_host("pi", "ssh://pi.example")

    def transport(self, argv, stdin=None, on_stderr=None, timeout=None):
        words = argv[argv.index("--") + 2].split()[1:]
        if version := hostfake.version_reply(argv):
            return version
        self.calls.append((words, stdin))
        channels = [{"channel": "20", "center_hz": 491000000, "delsys": 11, "mapped": True,
                     "services": [], "stream": None}]  # fmt: skip
        data = {
            "name": "tv", "tuner": True, "broadcast": "atsc", "lineup": "own",
            "channels": channels, "tuned_hz": None, "sent_packets": 0, "connected": True,
            "fed": False, "feed_socket": "/l/tv/run/tuner-feed.sock",
        }  # fmt: skip
        if words[2] == "lineup":
            data = {"name": "tv", "broadcast": "atsc", "lineup": "own", "text": ATSC_MIN,
                    "values": lineup.public(parse(ATSC_MIN)), "unmapped": []}  # fmt: skip
        return 0, json.dumps(data).encode(), ""

    def beanjar(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main.main(["--repo", self.dir, *argv])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def mirror(self):
        return antenna.remote_dir(os.path.join(self.dir, "lib"), "pi", "tv")

    def test_lineup_set(self):
        path = os.path.join(self.dir, "mine.toml")
        with open(path, "w") as f:
            f.write(ATSC_MIN)
        rc, out, err = self.beanjar("io", "tuner", "lineup", "set", "pi/tv", path)
        self.assertEqual(rc, 0, err)
        words, stdin = self.calls[-1]
        self.assertEqual(
            words, ["io", "tuner", "lineup", "set", "local/tv", "-", "--fed", "--json"]
        )
        self.assertEqual(stdin.decode(), ATSC_MIN)
        self.assertTrue(
            os.path.isfile(os.path.join(self.mirror(), antenna.LINEUP_DIR, "lineup.toml"))
        )
        self.assertEqual(self.made.call_args.args[1], ["20"])  # the mapped channel, made here
        self.assertIn("its own ATSC lineup: RF 20 (1 service)", out)
        rc, _out, err = self.beanjar("io", "tuner", "lineup", "reset", "pi/tv")
        self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(os.path.join(self.mirror(), antenna.LINEUP_DIR)))

    def test_map_stream(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path)
        rc, _out, err = self.beanjar("io", "tuner", "map", "pi/tv", "20", "--stream", rec_path)
        self.assertEqual(rc, 0, err)
        self.assertIn("no STT", err)
        words, _stdin = self.calls[-1]
        self.assertEqual(
            words, ["io", "tuner", "map", "local/tv", "20", "--fed", "--stream", "rec.ts", "--json"]
        )
        self.assertTrue(os.path.isfile(os.path.join(self.mirror(), antenna.STREAMS_DIR, "rf20.ts")))
        self.assertEqual(self.start.call_args.kwargs["content"], self.mirror())
        self.made.assert_not_called()
        rc, _out, err = self.beanjar(
            "io", "tuner", "map", "pi/tv", "20", "21", "--stream", rec_path
        )
        self.assertEqual(rc, 2)
        self.assertIn("one physical channel", err)
        self.assertEqual(self.beanjar("io", "tuner", "unmap", "pi/tv", "all")[0], 0)
        self.assertFalse(
            os.path.exists(os.path.join(self.mirror(), antenna.STREAMS_DIR, "rf20.ts"))
        )

    def test_lineup_files_reach_the_feed(self):
        """The lineup's files are copied into the mirror the feed reads, and the lineup the feed
        loads from it is the one the streams were made for here (the same key)."""
        src = os.path.join(self.dir, "src")
        os.makedirs(os.path.join(src, "art"))
        with open(os.path.join(src, "art", "logo.png"), "wb") as f:
            f.write(b"png")
        path = os.path.join(src, "lineup.toml")
        with open(path, "w") as f:
            f.write(ATSC_MIN + 'picture = { image = "art/logo.png" }\n')
        rc, _out, err = self.beanjar("io", "tuner", "lineup", "set", "pi/tv", path)
        self.assertEqual(rc, 0, err)
        shutil.rmtree(src)  # the feed does not depend on the user's folder
        with open(os.path.join(self.mirror(), antenna.LINEUP_DIR, "art", "logo.png"), "rb") as f:
            self.assertEqual(f.read(), b"png")
        fed = antenna.lineup_for_systems(self.mirror(), {antenna.SYS_ATSC})
        self.assertTrue(fed.own)
        self.assertEqual(fed.spec["key"], self.made.call_args.kwargs["lu"].spec["key"])

    def test_lineup_with_a_missing_file_asks_nothing_of_the_host(self):
        path = os.path.join(self.dir, "mine.toml")
        with open(path, "w") as f:
            f.write(ATSC_MIN + 'picture = { image = "art/nope.png" }\n')
        calls = len(self.calls)
        rc, _out, err = self.beanjar("io", "tuner", "lineup", "set", "pi/tv", path)
        self.assertNotEqual(rc, 0)
        self.assertIn("nope.png", err)
        self.assertEqual([w for w, _ in self.calls[calls:] if w[3] == "set"], [])
        self.assertFalse(os.path.exists(os.path.join(self.mirror(), antenna.LINEUP_DIR)))

    def test_lineup_from_stdin(self):
        with mock.patch("sys.stdin", io.StringIO(ATSC_MIN)):
            rc, _out, err = self.beanjar("io", "tuner", "lineup", "set", "pi/tv", "-")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.calls[-1][1].decode(), ATSC_MIN)
        self.assertIsNotNone(antenna.own_lineup(self.mirror()))

    def test_stream_is_copied_whole_and_read_by_the_feed(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path)
        self.beanjar("io", "tuner", "map", "pi/tv", "20", "--stream", rec_path)
        with (
            open(rec_path, "rb") as a,
            open(os.path.join(self.mirror(), antenna.STREAMS_DIR, "rf20.ts"), "rb") as b,
        ):
            self.assertEqual(a.read(), b.read())
        rec = antenna.streams(self.mirror())["20"]
        self.assertTrue(os.path.isfile(rec["path"]))
        self.assertEqual(
            antenna.mapped(self.mirror()), []
        )  # the map is the host's; the feed asks it

    def test_map_without_stream_goes_back_to_the_lineup(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path)
        self.beanjar("io", "tuner", "map", "pi/tv", "7", "--stream", rec_path)
        rc, _out, err = self.beanjar("io", "tuner", "map", "pi/tv", "7")
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            self.calls[-1][0], ["io", "tuner", "map", "local/tv", "7", "--fed", "--json"]
        )
        self.assertEqual(self.made.call_args.args[1], ["7"])  # the lineup's stream, made here
        self.assertEqual(antenna.streams(self.mirror()), {})
        self.assertFalse(
            os.path.exists(os.path.join(self.mirror(), antenna.STREAMS_DIR, "rf07.ts"))
        )

    def test_host_refusal_is_reported(self):
        rec_path = os.path.join(self.dir, "rec.ts")
        stream(rec_path)
        refusing = lambda argv, *a, **k: hostfake.version_reply(argv) or (1, b"", "no such VM\n")  # noqa: E731
        with mock.patch.object(remote, "transport", refusing):
            rc, _out, err = self.beanjar("io", "tuner", "map", "pi/tv", "20", "--stream", rec_path)
        self.assertNotEqual(rc, 0)
        self.assertIn("no such VM", err)


if __name__ == "__main__":
    unittest.main()
