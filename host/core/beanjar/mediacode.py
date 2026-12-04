# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Codes in test streams, which a check reads back to know what plays rather than that something
lit up or made a sound: the tuner lineup's services and the TV suite's clips carry them.

- Picture: every frame has a QR code in its top left corner, on its own white quiet zone, with
  the payload bj:<stream>:<frame> (stream: a short name unique per clip or per tuner service;
  frame: the frame's number from 0). It tells the stream, the order of its frames, drops and
  freezes.
- Sound: DTMF at the start of every second: *, the track's number in two digits, the second
  modulo 100 in two digits, #, each tone TONE_S long with GAP_S between, over the track's own
  sound (or silence). Each sound track of a stream (a language) has its own number.

Making: qrencode draws the codes (one PNG a frame, which ffmpeg overlays, qr_overlay()), and
write_dtmf() writes the tones as a WAV, which ffmpeg mixes in (dtmf_mix()). Reading: zbarimg (zbar-tools)
reads the QR codes of pictures, multimon-ng the DTMF of a recording. No encoder or decoder of a
code here: these are Debian's tools."""

import array
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
import xml.etree.ElementTree as ET


class Error(Exception):
    pass


PREFIX = "bj"
STREAM_RE = re.compile(r"[A-Za-z0-9.\-]{1,16}")

# the QR code: version 2 holds 26 bytes at level M, more than bj:<16>:<5 digits> needs, and a fixed
# version keeps the code the same size in every frame
QR_VERSION, QR_LEVEL = 2, "M"
QR_MARGIN = 3  # modules of quiet zone around it (qrencode draws it white)
QR_MODULES = 17 + 4 * QR_VERSION + 2 * QR_MARGIN
MIN_SHOWN_PX = 2.5


def payload(stream, frame):
    """The QR code's text of the stream's frame."""
    if not STREAM_RE.fullmatch(stream):
        raise Error(f"{stream!r}: a stream's name is 1 to 16 letters, digits, '.' or '-'")
    return f"{PREFIX}:{stream}:{frame}"


def parse(text):
    """(stream, frame) of a QR code's text, None for one not ours."""
    m = re.fullmatch(rf"{PREFIX}:({STREAM_RE.pattern}):(\d+)", text.strip())
    return (m.group(1), int(m.group(2))) if m else None


def module_px(height, shown=None):
    """The QR code's module, in pixels of a picture height lines high: a code about a quarter of the
    picture high (at 480 lines 4 pixels a module, 124 in all); bigger where the picture is seen
    scaled down to shown lines, so that a module is MIN_SHOWN_PX there, the least zbarimg reads
    through MPEG-2 at 1.5 Mbit/s and a scaler at any phase of its grid (2 read in every frame of
    a test with the code on whole pixels and not on half ones, 2.5 on both)."""
    px = max(3, round(height / 120))
    if shown and shown < height:
        px = max(px, math.ceil(MIN_SHOWN_PX * height / shown))
    return px


def qr_place(width, height):
    """(x, y) of the code's top left corner: a sixteenth of the picture in from the left and a tenth
    from the top (below the clock testsrc2 draws there), inside
    a TV's overscan."""
    return width // 16, height // 10


def qr_box(width, height, shown=None):
    """(x, y, side) of the code's symbol (inside its quiet zone, as a reader's corners have it) in
    the clip's picture, width x height pixels: qr_overlay()'s code at qr_place() and module_px()."""
    px = module_px(height, shown)
    x, y = qr_place(width, height)
    return x + QR_MARGIN * px, y + QR_MARGIN * px, (QR_MODULES - 2 * QR_MARGIN) * px


def code_at(points):
    """(cx, cy, side, turn) of a code's corners as zbarimg gives them, its own top left first, then
    on round the symbol: its centre, its mean side, and how far its top edge is turned clockwise
    from level, in whole quarters (0, 90, 180 or 270 degrees)."""
    n = len(points)
    cx = sum(x for x, _y in points) / n
    cy = sum(y for _x, y in points) / n
    side = sum(math.dist(points[i], points[(i + 1) % n]) for i in range(n)) / n
    # zbar goes down the left edge first, so the last point is the top right corner
    (x0, y0), (x1, y1) = points[0], points[-1]
    turn = round(math.degrees(math.atan2(y1 - y0, x1 - x0)) / 90) % 4 * 90
    return cx, cy, side, turn


def code_expected(clip, shown, window, screen, capture, turn=0):
    """(cx, cy, side) where the clip's code (clip: (width, height), its codes made for shown) is in
    a capture (width, height) of a screen (width, height, level) whose window (x, y, width, height
    in the screen's pixels) shows the clip stretched to it; turn: the screen turned clockwise by
    that many degrees in the capture (a portrait set), the window with it."""
    cw, ch = clip
    x, y, side = qr_box(cw, ch, shown)
    wx, wy, ww, wh = window
    level = (capture[1], capture[0]) if turn % 180 else tuple(capture)
    sx, sy = level[0] / screen[0], level[1] / screen[1]
    ex = (wx + (x + side / 2) * ww / cw) * sx
    ey = (wy + (y + side / 2) * wh / ch) * sy
    es = side * (ww / cw * sx + wh / ch * sy) / 2
    W, H = level
    ex, ey = {0: (ex, ey), 90: (H - ey, ex), 180: (W - ex, H - ey), 270: (ey, W - ex)}[turn % 360]
    return ex, ey, es


def code_misplaced(seen, expected, place, scale):
    """Why the code seen (code_at()) is not where expected (code_expected()), or None: its centre
    off by more than place of the expected side, or its side off by more than scale of it."""
    cx, cy, side, _turn = seen
    ex, ey, es = expected
    off = math.hypot(cx - ex, cy - ey)
    if off > place * es or abs(side - es) > scale * es:
        return (
            f"shown at the wrong place or scale (expected about {ex:.0f},{ey:.0f} size {es:.0f}, "
            f"saw {cx:.0f},{cy:.0f} size {side:.0f})"
        )
    return None


# how far a code on screen may be from where its window puts it: its centre within PLACE_TOL of
# its side, its side within SCALE_TOL of it. Measured: 49 captures of passing TV suite decode and
# ndl cases (5 targets, webOS 3.5 to 24) read within 0.01 of the side in place and 0.02 in size
# (a reader's corners are pixel centres, a pixel in); Live TV, which overscans broadcast (3 % on
# a webOS 24 set, 5.5 % on a webOS 6 one), within 0.16 and 0.04. A video zoomed to twice its
# window: 1.6 and 0.97 off.
PLACE_TOL = 0.25
SCALE_TOL = 0.1


def code_place(seen, capture, clip, shown, window, screen=(1920, 1080)):
    """[why] the codes seen (code_at() of each capture that has the clip's code) are not where the
    window (code_expected()'s clip, shown, window and screen) puts them in captures of capture
    (width, height); judged by their median size, against the window turned as the codes are
    when the capture stands on end (a portrait set). [] when they are right."""
    if not seen:
        return ["the code's place on screen not read (no corners from zbarimg)"]
    turns = {}
    for c in seen:
        turns[c[3]] = turns.get(c[3], 0) + 1
    turn = max(turns, key=turns.get)
    portrait = capture[1] > capture[0]
    bad = []
    # a level screen shows it level, one stood on end a quarter turned either way
    if (turn % 180 == 0) if portrait else turn:
        shape = "portrait" if portrait else "landscape"
        bad.append(f"the code on screen is turned {turn} degrees in a {shape} capture")
        turn = 90 if portrait else 0
    mine = sorted((c for c in seen if c[3] == turn), key=lambda c: c[2]) or sorted(
        seen, key=lambda c: c[2]
    )
    exp = code_expected(clip, shown, window, screen, capture, turn)
    why = code_misplaced(mine[len(mine) // 2], exp, PLACE_TOL, SCALE_TOL)
    return bad + ([why] if why else [])


def picture_size(path):
    """(width, height) of a PPM (P6) or PNG picture, from its header."""
    with open(path, "rb") as f:
        head = f.read(64)
    if head.startswith(b"\x89PNG"):
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    m = re.match(rb"P[36]\s+(?:#[^\n]*\s+)*(\d+)\s+(\d+)", head)
    if not m:
        raise Error(f"{path}: not a PPM or PNG picture")
    return int(m.group(1)), int(m.group(2))


def tool(name):
    """The path of the external tool, Error naming its Debian package if it is missing."""
    path = shutil.which(name)
    if not path:
        package = {"zbarimg": "zbar-tools"}.get(name, name)
        raise Error(f"{name} is not installed (Debian: {package})")
    return path


def write_qr(folder, stream, frames):
    """The QR codes of the stream's frames 0 to frames - 1, one PNG each in folder, one pixel a
    module; the image2 pattern of them (ffmpeg -start_number 0 -i PATTERN)."""
    qrencode = tool("qrencode")
    os.makedirs(folder, exist_ok=True)
    for f in range(frames):
        cmd = [qrencode, "-t", "PNG", "-v", str(QR_VERSION), "-l", QR_LEVEL]
        cmd += ["-s", "1", "-m", str(QR_MARGIN), "-o", os.path.join(folder, f"{f}.png")]
        r = subprocess.run(cmd + [payload(stream, f)], capture_output=True, text=True, check=False)
        if r.returncode:
            raise Error(f"qrencode: {r.stderr.strip() or f'exit status {r.returncode}'}")
    return os.path.join(folder, "%d.png")


def qr_input(pattern, fps):
    """ffmpeg's input options of write_qr()'s codes at the picture's rate."""
    return ["-framerate", str(fps), "-start_number", "0", "-i", pattern]


def qr_overlay(picture, codes, out, width, height, shown=None):
    """The filter graph part that puts the codes (ffmpeg's [codes] pad, qr_input()) on the picture
    ([picture], width x height) as [out]: scaled up to module_px(height, shown), at qr_place()."""
    px = module_px(height, shown)
    x, y = qr_place(width, height)
    return (
        f"[{codes}]scale=iw*{px}:ih*{px}:flags=neighbor,format=yuv420p[{out}q];"
        f"[{picture}][{out}q]overlay={x}:{y}:shortest=1:eof_action=endall,format=yuv420p[{out}]"
    )


# ---- DTMF ----

TONE_S, GAP_S = 0.080, 0.040
LEVEL = 0.2  # each of a tone's two sines; with a lavfi sine (1/8) under it, no clipping
LOW = {"1": 697, "2": 697, "3": 697, "A": 697, "4": 770, "5": 770, "6": 770, "B": 770}
LOW |= {"7": 852, "8": 852, "9": 852, "C": 852, "*": 941, "0": 941, "#": 941, "D": 941}
HIGH = {"1": 1209, "4": 1209, "7": 1209, "*": 1209, "2": 1336, "5": 1336, "8": 1336, "0": 1336}
HIGH |= {"3": 1477, "6": 1477, "9": 1477, "#": 1477, "A": 1633, "B": 1633, "C": 1633, "D": 1633}
DECODE_RATE = 22050  # multimon-ng's input rate


def mark(number, second):
    """The digits sent at the start of the second."""
    if not 0 <= number <= 99:
        raise Error(f"{number}: a track's number is 0 to 99")
    return f"*{number:02d}{second % 100:02d}#"


def schedule(number, seconds):
    """(start in seconds, digit) of every tone of a track seconds long."""
    out = []
    for s in range(math.ceil(seconds)):
        for i, d in enumerate(mark(number, s)):
            t = s + i * (TONE_S + GAP_S)
            if t + TONE_S <= seconds:
                out.append((t, d))
    return out


def _tones(digits, n, rate):
    """n samples (floats) with the (start s, digit) tones in them."""
    buf = [0.0] * n
    for t, d in digits:
        a = round(t * rate)
        w1, w2 = 2 * math.pi * LOW[d] / rate, 2 * math.pi * HIGH[d] / rate
        for j in range(min(round(TONE_S * rate), n - a)):
            buf[a + j] = LEVEL * (math.sin(w1 * j) + math.sin(w2 * j))
    return buf


def _write_wav(path, samples, rate):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(array.array("h", (round(v * 32767) for v in samples)).tobytes())


def write_dtmf(path, number, seconds, rate=48000):
    """A mono WAV seconds long with the track's DTMF schedule() over silence."""
    _write_wav(path, _tones(schedule(number, seconds), round(seconds * rate), rate), rate)


def dtmf_mix(sound, dtmf, out):
    """The filter graph part that mixes the tones ([dtmf], write_dtmf()) into the sound ([sound]) as
    [out], as long as the sound, neither scaled down."""
    return (
        f"[{dtmf}]aformat=channel_layouts=stereo[{out}d];"
        f"[{sound}][{out}d]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[{out}]"
    )


# ---- reading ----


def read_qr(paths, where=False):
    """{path: [(stream, frame), ...]} of our codes in each picture (a list: one picture may show
    several streams), read with zbarimg; a picture with none has []. where: (stream, frame,
    code_at()) each, where the code is in the picture."""
    paths = list(paths)
    out = {p: [] for p in paths}
    zbarimg = tool("zbarimg")
    for at in range(0, len(paths), 200):
        part = paths[at : at + 200]
        r = subprocess.run(
            [zbarimg, "-q", "--xml", "-Sdisable", "-Sqrcode.enable", *part],
            capture_output=True,
            text=True,
            check=False,
        )
        # 0: codes read, 4: none in the pictures
        if r.returncode not in (0, 4):
            raise Error(f"zbarimg: {r.stderr.strip() or f'exit status {r.returncode}'}")
        if not r.stdout.strip():
            continue
        root = ET.fromstring(re.sub(r"xmlns=(['\"]).*?\1", "", r.stdout, count=1))
        for src in root.iter("source"):
            href = src.get("href")
            for sym in src.iter("symbol"):
                data = sym.find("data")
                code = parse(data.text or "") if data is not None else None
                if not code or href not in out:
                    continue
                if where:
                    poly = sym.find("polygon")
                    pts = poly.get("points", "").split() if poly is not None else []
                    pts = [tuple(float(v) for v in p.split(",")) for p in pts]
                    code = (*code, code_at(pts) if len(pts) >= 3 else None)
                out[href].append(code)
    return out


def _pcm(path):
    """The recording's samples (mono, DECODE_RATE, signed 16 bits) as an array, through ffmpeg."""
    r = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            path,
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(DECODE_RATE),
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if r.returncode:
        raise Error(f"ffmpeg {path}: {r.stderr.decode(errors='replace').strip()[-500:]}")
    pcm = array.array("h")
    pcm.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return pcm


def _multimon(pcm):
    """The digits multimon-ng hears in the samples, in order."""
    r = subprocess.run(
        [tool("multimon-ng"), "-q", "-c", "-a", "DTMF", "-t", "raw", "-"],
        input=pcm.tobytes(),
        capture_output=True,
        check=False,
    )
    if r.returncode:
        raise Error(f"multimon-ng: exit status {r.returncode}")
    return re.findall(r"^DTMF: (\S)", r.stdout.decode(errors="replace"), re.M)


def digits(path):
    """The DTMF digits in the recording, in order."""
    return _multimon(_pcm(path))


def marks_of(ds):
    """[(number, second)] of the whole marks (*NNSS#) in a digit sequence."""
    return [(int(m[:2]), int(m[2:])) for m in re.findall(r"\*(\d{4})#", "".join(ds))]


# where a * starts: the recording cut into WINDOW_S windows every STEP_S, each after a SEPARATOR
# tone (D, which no mark has) in its own silence, all in one multimon-ng run; the windows that
# hear a * are a run whose middle is the tone's
WINDOW_S, STEP_S, SEPARATOR = 0.040, 0.005, "D"
QUIET_S = 0.030


def _separated(pcm, starts, n):
    rate = DECODE_RATE
    quiet = [0.0] * round(QUIET_S * rate)
    sep = array.array(
        "h",
        (
            round(v * 32767)
            for v in quiet + _tones([(0, SEPARATOR)], round(TONE_S * rate), rate) + quiet
        ),
    )
    out = array.array("h")
    for a in starts:
        out += sep
        out += pcm[a : a + n]
    return out + sep


def _windows_hearing(pcm, starts, n, digit):
    """The starts of the windows of n samples in which multimon-ng hears digit."""
    heard, i = set(), -1
    for d in _multimon(_separated(pcm, starts, n)):
        if d == SEPARATOR:
            i += 1
        elif d == digit and 0 <= i < len(starts):
            heard.add(starts[i])
    return heard


def marks(path):
    """[(start in seconds, number, second)] of the whole marks in the recording, start the time its
    * begins in it (to about STEP_S)."""
    pcm = _pcm(path)
    rate, n, step = DECODE_RATE, round(WINDOW_S * DECODE_RATE), round(STEP_S * DECODE_RATE)
    heard = sorted(_windows_hearing(pcm, list(range(0, max(1, len(pcm) - n + 1), step)), n, "*"))
    runs = []
    for a in heard:
        # windows that miss the tone now and then inside it (a loud sound under it) are one run
        if runs and a - runs[-1][-1] <= TONE_S * rate / 2:
            runs[-1].append(a)
        else:
            runs.append([a])
    out = []
    for run in runs:
        middle = (run[0] + run[-1] + n) / 2  # the window's middles' middle
        start = middle - TONE_S * rate / 2
        if out and start / rate - out[-1][0] < 0.5:
            continue  # a piece of the mark already found
        a = max(0, round(start - 0.02 * rate))
        found = marks_of(_multimon(pcm[a : a + round(0.75 * rate)]))
        if found:
            out.append((round(start / rate, 4), *found[0]))
    return out


# ---- judging ----


def gaps(frames, period=None):
    """The (first, last) ranges of frame numbers missing between consecutive frames read in order
    (a stream that loops every period frames counts on past its end); [] when none is missing."""
    out = []
    for a, b in zip(frames, frames[1:], strict=False):
        step = (b - a) % period if period else b - a
        if step > 1:
            out.append(
                ((a + 1) % period if period else a + 1, (b - 1) % period if period else b - 1)
            )
    return out


def ranges(pairs):
    """'120 to 180, 200' of (first, last) ranges."""
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in pairs)


def scratch_dir(near):
    """A temporary folder beside the path near (on its disk, not a RAM-backed /tmp)."""
    return tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(near)) or None)


def av_offset(pictures, heard, fps, period=100):
    """The sound's lead over the picture, in ms (positive: the sound is late), of pictures [(time,
    frame)] and marks heard [(time, number, second)] on one clock: each picture's frame 0 and each
    mark's second 0 put on that clock, the medians compared, modulo period seconds (a loop's, or
    the marks' 100); None without both."""
    from fractions import Fraction
    from statistics import median

    if not pictures or not heard:
        return None
    rate = float(Fraction(str(fps)))

    def wrap(x):
        x %= period
        return x - period if x > period / 2 else x

    ref = pictures[0][0] - pictures[0][1] / rate
    video = median(wrap(t - f / rate - ref) for t, f in pictures)
    sound = median(wrap(t - s - ref) for t, _n, s in heard)
    return round(wrap(sound - video) * 1000)


# ---- a coded test clip, for the scripts that encode the TV suite's clips ----


def clip(out, stream, number, size, fps, seconds, shown=None, label=None, tone=1000, sound=True):
    """A lossless test clip at out (Matroska: FFV1 and PCM) seconds long: testsrc2 at size and fps,
    the label and the media time drawn near the bottom if given, the stream's QR codes (seen at
    shown lines at the least), and a tone of tone Hz with the track number's DTMF (sound False: no
    sound). The TV suite's clips are encoded from it (tests/regress/video/make-clips.sh, the SMP
    check's pack.sh)."""
    from fractions import Fraction

    w, h = (int(x) for x in size.split("x"))
    frames = math.ceil(seconds * Fraction(str(fps)))
    with scratch_dir(out) as tmp:
        pattern = write_qr(os.path.join(tmp, "qr"), stream, frames)
        draw = ""
        if label:
            font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if os.path.exists(font):
                text = label.replace("'", "’").replace(":", "\\:")
                draw = (
                    f",drawtext=fontfile={font}:text='{text} %{{pts\\:hms}}':fontsize={h // 11}:"
                    "fontcolor=white:box=1:boxcolor=black@0.7:x=(w-tw)/2:y=h-th-30"
                )
        args = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}"]
        args += qr_input(pattern, fps)
        graph = f"[0:v]format=yuv420p{draw}[p];" + qr_overlay("p", "1:v", "v", w, h, shown)
        maps = ["-map", "[v]", "-c:v", "ffv1"]
        if sound:
            wav = os.path.join(tmp, "dtmf.wav")
            write_dtmf(wav, number, seconds)
            args += [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={tone}:sample_rate=48000:duration={seconds}",
            ]
            args += ["-i", wav]
            graph += ";[2:a]aformat=channel_layouts=stereo[s];" + dtmf_mix("s", "3:a", "a")
            maps += ["-map", "[a]", "-c:a", "pcm_s16le"]
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", graph, *maps, "-t",
             str(seconds), out],
            capture_output=True,
            text=True,
            check=False,
        )  # fmt: skip
        if r.returncode:
            raise Error(f"ffmpeg: {r.stderr.strip()[-500:]}")


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="a coded test clip (mediacode.clip)")
    sub = ap.add_subparsers(dest="verb", required=True)
    c = sub.add_parser("clip", help="a lossless coded test clip (FFV1 and PCM in Matroska)")
    c.add_argument("out")
    c.add_argument("--stream", required=True, help="the name in its QR codes")
    c.add_argument("--number", type=int, default=1, help="the sound's DTMF number")
    c.add_argument("--size", default="960x540")
    c.add_argument("--fps", default="25")
    c.add_argument("--seconds", type=float, default=10)
    c.add_argument("--shown", type=int, help="the fewest lines the picture is seen at")
    c.add_argument("--label", help="drawn near the bottom with the media time")
    c.add_argument("--no-sound", action="store_true")
    a = ap.parse_args(argv)
    try:
        clip(a.out, a.stream, a.number, a.size, a.fps, a.seconds, a.shown, a.label,
             sound=not a.no_sound)  # fmt: skip
    except Error as e:
        print(f"mediacode: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
