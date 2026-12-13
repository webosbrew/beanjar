# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the tuner checks (tests/regress/tuner/run-watch.py, run-tracks.py) see and hear of a running
VM, read by the codes in its lineup's streams (a lineup with codes = true, host/core/beanjar/
mediacode.py): which channel's picture is on screen and that its frames advance (the QR codes,
zbarimg), which sound track plays without dropouts (the DTMF marks, multimon-ng), and the sound's
offset from the picture.

Watch opens a headless viewer for the check (beanjar viewer open NAME --headless): it records the
media audio (--media-wav, written in real time, silence included, at the presentation clock) and
captures the picture every CAPTURE_MS. The WAV's size is looked at every POLL_S, which puts its
samples on this machine's clock, and so do the captures' modification times: the marks and the
pictures on one clock give the A/V offset. The media helper serves one viewer at a time: with
another viewer holding the media (scripts/regress --viewer's window), ours hears nothing, so Watch
says so (refused) and the checks take pictures with beanjar screenshot instead and judge the sound
by the helper's decoded counts, which is all they can see then.

The judges are plain functions of what was read, for the unit tests (tests/unit/regress/
test_mediawatch.py)."""

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from fractions import Fraction
from statistics import median

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))

from beanjar import mediacode  # noqa: E402

CAPTURE_MS = 1000  # a capture a second: a loop of 10 s or 5 s is never ambiguous
CAPTURE_SIZE = "960x540"  # a 480-line picture full screen: 1.1 times its size, the code readable
POLL_S = 0.25
WAV_HEADER = 44  # the viewer's media WAV: a 44-byte header, then 32-bit float stereo at 48 kHz
WAV_RATE, WAV_FRAME = 48000, 8
MIN_FPS = 10  # frames a second the codes must advance at (the channels are 25 or 29.97)
REFUSED = "a second viewer refused"  # the media helper's line (media-helper.c, viewer_accept)


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    e.setdefault("QT_QPA_PLATFORM", "offscreen")
    return e


def beanjar(*words, timeout=120):
    return subprocess.run(
        [os.environ.get("BEANJAR", "beanjar"), *words],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env(),
        stdin=subprocess.DEVNULL,
        check=False,
    )


def log(name, file):
    """The text of the VM's host-side log file (run/...), on whichever host it runs; "" for none."""
    r = beanjar("log", "show", name, file, "--json")
    if r.returncode:
        return ""
    try:
        return json.loads(r.stdout)["text"]
    except (ValueError, KeyError, TypeError):
        return ""


# ---- the lineup's codes ----


def lineup_codes(name):
    """The codes of the lineup in effect on the VM (beanjar io tuner lineup show): {"streams":
    [stream name, ...], "tracks": {number: (stream name, language)}, "fps": the pictures' rate,
    "loop": seconds}; None when the lineup has no codes (codes = true), or cannot be read."""
    r = beanjar("io", "tuner", "lineup", "show", name, "--json")
    try:
        values = json.loads(r.stdout)["values"]
    except (ValueError, KeyError, TypeError):
        return None
    return codes_of(values)


def codes_of(values):
    """lineup_codes() of a lineup's values (lineup.public)."""
    if not values.get("codes"):
        return None
    streams, tracks = [], {}
    for rf in values["rf"]:
        for s in rf["services"]:
            if s.get("code"):
                streams.append(s["code"])
            for t in s["sound"]:
                if t.get("code") is not None:
                    tracks[t["code"]] = (s.get("code"), t["language"])
    return {
        "streams": streams,
        "tracks": tracks,
        "fps": values["video"]["fps"],
        "size": values["video"]["size"],
        "loop": values["loop_seconds"],
    }


# ---- the viewer ----


class ViewerExited(RuntimeError):
    """The viewer process ended: what it recorded is not a watch."""


class Watch:
    """A headless viewer on the VM for the check, recording into a folder of its own."""

    def __init__(self, name, keep=None):
        self.name = name
        self.dir = keep or tempfile.mkdtemp(prefix="mediawatch-")
        self.owned = keep is None
        os.makedirs(self.dir, exist_ok=True)
        self.wav = os.path.join(self.dir, "media.wav")
        self.capture = os.path.join(self.dir, "capture.ppm")
        self.polls = []  # (time, frames in the WAV)
        self.refused = None  # why the viewer hears nothing, or None
        self.opened = False
        self.pid = None
        self.exited = False  # the viewer process ended while it was being read
        self._stop = threading.Event()
        self._thread = None

    def open(self):
        """Opens the viewer; False (and refused says why) when it cannot have the media."""
        before = log(self.name, "run/media/media-sessions.log").count(REFUSED)
        r = beanjar(
            "viewer", "open", self.name, "--json", "--headless", "--no-audio", "--media-silent",
            "--tv-volume", "follow", "--size", CAPTURE_SIZE, "--media-wav", self.wav,
            "--screenshot", self.capture, "--screenshot-every", str(CAPTURE_MS),
        )  # fmt: skip
        if r.returncode:
            self.refused = f"viewer open: {(r.stderr or r.stdout).strip()[-300:]}"
            return False
        self.opened = True
        try:
            self.pid = int(json.loads(r.stdout)["viewer"])
        except (ValueError, KeyError, TypeError):
            self.pid = None
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()
        time.sleep(3)  # connected, the session replayed
        if not self.alive():
            self.close()
            raise ViewerExited(
                "the viewer exited right after it started (its usage or error is in the VM's "
                "run/viewer log)"
            )
        if log(self.name, "run/media/media-sessions.log").count(REFUSED) > before:
            self.refused = "another viewer holds the media (the media helper refused ours)"
            self.close()
            return False
        return True

    def check(self):
        """Raises ViewerExited when the viewer ended since open()."""
        if self.exited or not self.alive():
            raise ViewerExited("the viewer exited while it was being read")

    def alive(self):
        """False once the viewer process has ended (it opened, so a missing one is a failure)."""
        if not self.pid:
            return True
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        try:
            with open(f"/proc/{self.pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return True

    def _poll(self):
        while not self._stop.is_set():
            if not self.alive():
                self.exited = True
            try:
                size = os.stat(self.wav).st_size
            except OSError:
                size = 0
            if size > WAV_HEADER:
                self.polls.append((time.time(), (size - WAV_HEADER) // WAV_FRAME))
            self._stop.wait(POLL_S)

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self.opened:
            beanjar("viewer", "close", self.name, timeout=60)
            self.opened = False

    def cleanup(self):
        if self.owned:
            shutil.rmtree(self.dir, ignore_errors=True)

    def captures(self, since=0.0):
        """[(time, path)] of the captures written at or after since, in order."""
        base = os.path.splitext(self.capture)[0]
        out = []
        for p in glob.glob(f"{base}-*.ppm"):
            t = os.stat(p).st_mtime
            if t >= since:
                out.append((t, p))
        return sorted(out)

    def epoch(self):
        """This machine's time of the WAV's first sample, from its growth; None before any."""
        if not self.polls:
            return None
        # a poll sees what was written by then; the writes come 10 ms at a time
        return median(t - frames / WAV_RATE for t, frames in self.polls)

    def heard(self):
        """[(time, number, second)] of the DTMF marks recorded, on this machine's clock."""
        e = self.epoch()
        if e is None or not os.path.exists(self.wav):
            return []
        return [(e + t, n, s) for t, n, s in mediacode.marks(self.wav)]


def pictures(shots, places=None):
    """[(time, [(stream, frame), ...])] of [(time, path)] pictures, their codes read; places (a
    list) gets (stream, mediacode.code_at(), (width, height)) of each picture's first code."""
    read = mediacode.read_qr([p for _t, p in shots], where=True)
    out = []
    for t, p in shots:
        codes = read.get(p, [])
        out.append((t, [c[:2] for c in codes]))
        if codes and places is not None:
            places.append((codes[0][0], codes[0][2], mediacode.picture_size(p)))
    return out


def screenshots(name, folder, seconds, every=2.0):
    """[(time, path)] of beanjar screenshot taken every seconds apart for seconds, each timed at
    the middle of its call: the pictures when the check's own viewer cannot have the media."""
    out, end, i = [], time.monotonic() + seconds, 0
    while time.monotonic() < end:
        path = os.path.join(folder, f"shot-{i:03d}.png")
        t0 = time.time()
        r = beanjar("screenshot", name, path)
        if not r.returncode:
            out.append(((t0 + time.time()) / 2, path))
        i += 1
        time.sleep(max(0.0, every - (time.time() - t0)))
    return out


# ---- the judges ----


def judge_picture(seen, codes, expected=None, places=None):
    """(numbers, failures) of the pictures seen [(time, [(stream, frame)])]: a code of the lineup's
    (codes: lineup_codes()) in them, the channel expected (a stream name) if given, frames that
    advance between pictures, at least MIN_FPS a second (counted on past the loop's end), and,
    with places (pictures()'), the channel's code where Live TV's whole screen puts it."""
    read = [(t, c[0]) for t, c in seen if c]
    shown = Counter(s for _t, (s, _f) in read)
    numbers = {"pictures": len(seen), "read": len(read), "shown": dict(shown)}
    if not read:
        return numbers, [f"no code read in {len(seen)} pictures: not a channel of the lineup"]
    fails = []
    foreign = sorted(s for s in shown if s not in codes["streams"])
    if foreign:
        fails.append(f"channel {', '.join(foreign)} is not the lineup's")
    if expected and set(shown) != {expected}:
        fails.append(f"channel {', '.join(sorted(shown))} shown, {expected} expected")
    fps = Fraction(str(codes["fps"]))
    period = round(codes["loop"] * fps)
    rates, frozen = [], []
    for (t1, (s1, f1)), (t2, (s2, f2)) in zip(read, read[1:], strict=False):
        if s1 != s2 or t2 <= t1:
            continue
        step = (f2 - f1) % period
        if step == 0:
            frozen.append(f1)
        rates.append(step / (t2 - t1))
    numbers["frames_per_s"] = round(median(rates), 1) if rates else None
    if frozen:
        fails.append(f"the picture froze at frame {', '.join(map(str, sorted(set(frozen))))}")
    if rates and median(rates) < MIN_FPS:
        fails.append(f"the frames advance {numbers['frames_per_s']} a second")
    if not rates:
        fails.append("fewer than two pictures of one channel read: no advance to measure")
    if places:
        fails += picture_place(places, codes, expected or shown.most_common(1)[0][0])
    return numbers, fails


def picture_place(places, codes, stream):
    """[why] the stream's code in places (pictures()') is not where the lineup's picture (its
    size, codes made for its own height) puts it on the whole screen (mediacode.code_place)."""
    at = [a for s, a, _size in places if s == stream and a]
    size = next(size for s, _a, size in places if s == stream) if at else places[0][2]
    w, h = (int(v) for v in str(codes["size"]).split("x"))
    return mediacode.code_place(at, size, (w, h), None, (0, 0, 1920, 1080))


def label(codes, number):
    stream, language = codes["tracks"].get(number, (None, None))
    return f"{stream} {language}" if stream else f"track {number}"


def judge_sound(heard, codes, expected, seconds):
    """(numbers, failures) of the marks heard [(time, number, second)] over a recording of seconds:
    the track number expected's alone, every second of it (counted on past the loop's end)."""
    numbers = Counter(n for _t, n, _s in heard)
    out = {"marks": len(heard), "tracks": {label(codes, n): k for n, k in numbers.items()}}
    want = label(codes, expected)
    if not heard:
        return out, [f"no DTMF heard in {seconds:.0f} s: {want} silent, muted or not playing"]
    fails = []
    others = [label(codes, n) for n in numbers if n != expected]
    if others:
        fails.append(f"track {want} expected, {', '.join(others)} heard")
    mine = [s for _t, n, s in heard if n == expected]
    if mine:
        missing = mediacode.gaps(mine, codes["loop"])
        if missing:
            fails.append(f"seconds {mediacode.ranges(missing)} of {want} not heard")
    # the first and the last second may be cut by the recording's edges
    if len(mine) < seconds - 3:
        fails.append(f"{len(mine)} marks of {want} in {seconds:.0f} s")
    return out, fails


def av_offset(seen, heard, codes, number):
    """The sound's lag behind the picture in ms (mediacode.av_offset) of the pictures of the track
    number's channel seen and its marks heard."""
    stream = codes["tracks"].get(number, (None, None))[0]
    pics = [(t, c[0][1]) for t, c in seen if c and c[0][0] == stream]
    marks = [m for m in heard if m[1] == number]
    return mediacode.av_offset(pics, marks, codes["fps"], codes["loop"])


def track_of(heard, t_from, t_to):
    """The track numbers whose marks were heard between t_from and t_to: Counter."""
    return Counter(n for t, n, _s in heard if t_from <= t <= t_to)


PHASE_WAIT_S = 20.0  # how long a check waits for a switched track's marks to be heard
MIN_PHASE_MARKS = 2  # marks of the expected track that end that wait early


def valid_marks(heard, codes, tracks):
    """(marks, invalid): the marks heard [(time, number, second)] that are the stream's own, a track
    number in tracks and a second inside the loop, and how many were not (a mark decoded from
    noise or a mixed sound reads as a track the stream does not have, or a second past its loop)."""
    good = [m for m in heard if m[1] in tracks and 0 <= m[2] < codes["loop"]]
    return good, len(heard) - len(good)


def phase_counts(heard, codes, tracks, t_from, t_to):
    """(Counter of track number -> valid marks heard between t_from and t_to, invalid marks)."""
    good, bad = valid_marks([m for m in heard if t_from <= m[0] <= t_to], codes, tracks)
    return Counter(n for _t, n, _s in good), bad


def phase_heard(counts, expected, least=1):
    """True when the expected track is at least least of the valid marks counted and most of them."""
    mine = counts.get(expected, 0)
    return mine >= least and mine * 2 > sum(counts.values())


def judge_phase(heard, codes, tracks, expected, t_from, t_to, name="phase"):
    """(numbers, failures) of the valid marks heard between t_from and t_to: the track number
    expected in most of them; marks that are not the stream's are dropped and only counted."""
    counts, bad = phase_counts(heard, codes, tracks, t_from, t_to)
    out = {"marks": {label(codes, n): c for n, c in counts.items()}, "invalid marks": bad}
    want = label(codes, expected)
    if not counts:
        return out, [f"{name}: nothing heard, {want} expected (invalid marks: {bad})"]
    if not phase_heard(counts, expected):
        got = ", ".join(f"{label(codes, n)} {c}" for n, c in counts.most_common())
        return out, [f"{name}: track {want} expected, heard {got} (invalid marks: {bad})"]
    return out, []


def ppm_to_png(src, dst):
    from PIL import Image

    Image.open(src).save(dst)


def first_track(codes, stream):
    """The number of the stream's first sound track (its main one), or None."""
    for n, (s, _lang) in sorted(codes["tracks"].items()):
        if s == stream:
            return n
    return None


# ISO 639-1 (a webOS locale's language) to the ISO 639-2/B codes the lineups' tracks carry
ISO639_2 = {
    "en": "eng",
    "de": "deu",
    "es": "spa",
    "it": "ita",
    "fr": "fra",
    "ja": "jpn",
    "ko": "kor",
}


def heard_track(codes, stream, locale=None):
    """The track a set plays first on the stream: the first in the language of locale (the set's
    audio locale, "en-GB"), where the stream has one; else its first (its main one); None for a
    stream without tracks. W22O's DVB set (en-GB) plays a service's eng track over a deu one listed
    first."""
    lang = ISO639_2.get((locale or "").split("-")[0].lower())
    tracks = [(n, lg) for n, (s, lg) in sorted(codes["tracks"].items()) if s == stream]
    for n, lg in tracks:
        if lang and lg == lang:
            return n
    return tracks[0][0] if tracks else None


def tracks_of(codes, stream):
    """The stream's track numbers, in order."""
    return [n for n, (s, _l) in sorted(codes["tracks"].items()) if s == stream]
