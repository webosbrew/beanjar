# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""host/core/beanjar/mediacode.py: the codes of the test streams, made into short clips with
qrencode and ffmpeg and read back with zbarimg and multimon-ng, through the codecs the tuner and the
TV suite use; no VM. The clips' tests skip, saying which tool is missing."""

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOP / "host" / "core"))

from beanjar import mediacode as mc  # noqa: E402

TOOLS = ("ffmpeg", "qrencode", "zbarimg", "multimon-ng")
MISSING = [t for t in TOOLS if not shutil.which(t)]
FPS = "30000/1001"


class Payload(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(mc.payload("BJ7-2", 299), "bj:BJ7-2:299")
        self.assertEqual(mc.parse("bj:BJ7-2:299"), ("BJ7-2", 299))
        self.assertEqual(mc.parse("bj:7.1:0\n"), ("7.1", 0))

    def test_not_ours(self):
        for text in ("http://example.com", "bj:x", "bj::1", "bj:a b:1", "xbj:a:1"):
            self.assertIsNone(mc.parse(text), text)

    def test_stream_names(self):
        for bad in ("", "a:b", "Beanjar Eins", "x" * 17, "ビ"):
            with self.assertRaises(mc.Error):
                mc.payload(bad, 0)

    def test_module_grows_for_a_small_view(self):
        self.assertEqual(mc.module_px(480), 4)
        self.assertEqual(mc.module_px(1080), 9)
        # 540 lines seen at 135: 2.5 pixels a module there
        self.assertEqual(mc.module_px(540, 135), 10)
        self.assertEqual(mc.module_px(480, 720), 4)


class Geometry(unittest.TestCase):
    def test_box(self):
        # 1280x720 with codes for 540 lines: 6 pixels a module, at 80,72, the symbol 3 modules in
        self.assertEqual(mc.qr_box(1280, 720, 540), (98, 90, 150))

    def test_code_at(self):
        level = [(74, 68), (74, 179), (185, 179), (185, 68)]
        self.assertEqual(mc.code_at(level), (129.5, 123.5, 111.0, 0))
        clock = [(185, 68), (74, 68), (74, 179), (185, 179)]  # its top left now top right
        self.assertEqual(mc.code_at(clock)[3], 90)

    def test_expected(self):
        full = (0, 0, 1920, 1080)
        # its middle at 173,165 of the clip, 1.5 times that on the screen, half that in the capture
        self.assertEqual(
            mc.code_expected((1280, 720), 540, full, (1920, 1080), (960, 540)),
            (129.75, 123.75, 112.5),
        )
        # turned clockwise into a 540x960 capture: the top left corner goes to the top right
        x, y, side = mc.code_expected((1280, 720), 540, full, (1920, 1080), (540, 960), 90)
        self.assertEqual((x, y, side), (540 - 123.75, 129.75, 112.5))

    def test_misplaced(self):
        self.assertIsNone(mc.code_misplaced((130, 124, 111, 0), (130, 124, 112.5), 0.25, 0.1))
        self.assertIsNone(mc.code_misplaced((150, 124, 111, 0), (130, 124, 112.5), 0.25, 0.1))
        self.assertEqual(
            mc.code_misplaced((259, 247, 221.5, 0), (129.75, 123.75, 112.5), 0.25, 0.1),
            "shown at the wrong place or scale (expected about 130,124 size 112, saw 259,247 "
            "size 222)",
        )
        self.assertIsNotNone(mc.code_misplaced((130, 124, 126, 0), (130, 124, 112.5), 0.25, 0.1))

    def test_place_without_corners(self):
        self.assertEqual(
            mc.code_place([], (960, 540), (1280, 720), 540, (0, 0, 1920, 1080)),
            ["the code's place on screen not read (no corners from zbarimg)"],
        )


class Schedule(unittest.TestCase):
    def test_marks(self):
        self.assertEqual(mc.mark(7, 3), "*0703#")
        self.assertEqual(mc.mark(12, 145), "*1245#")
        with self.assertRaises(mc.Error):
            mc.mark(100, 0)

    def test_schedule(self):
        s = mc.schedule(7, 2)
        self.assertEqual("".join(d for _t, d in s), "*0700#*0701#")
        self.assertEqual(s[0][0], 0)
        self.assertAlmostEqual(s[1][0], 0.12)
        self.assertAlmostEqual(s[6][0], 1.0)
        # the last tones that do not fit are left out
        self.assertEqual("".join(d for _t, d in mc.schedule(7, 1.35)), "*0700#*07")

    def test_marks_of(self):
        ds = list("0#*0703#*07*0704#*0705")
        self.assertEqual(mc.marks_of(ds), [(7, 3), (7, 4)])


class Judging(unittest.TestCase):
    def test_gaps(self):
        self.assertEqual(mc.gaps([1, 2, 3]), [])
        self.assertEqual(mc.gaps([1, 2, 5, 6, 9]), [(3, 4), (7, 8)])
        self.assertEqual(mc.gaps([297, 298, 1, 2], period=300), [(299, 0)])
        self.assertEqual(mc.ranges([(3, 4), (7, 7)]), "3 to 4, 7")

    def test_av_offset(self):
        # frame 0 shown at 10.0, second 0's mark heard at 10.05: the sound 50 ms late
        pictures = [(10.0 + f / 25, f) for f in (0, 25, 60)]
        heard = [(10.05 + s, 7, s) for s in range(3)]
        self.assertEqual(mc.av_offset(pictures, heard, 25), 50)
        # a loop of 10 s: the second 9's mark after frame 0's picture
        self.assertEqual(mc.av_offset([(20.0, 0)], [(19.03, 7, 9)], 25, period=10), 30)
        self.assertEqual(mc.av_offset([(20.0, 0)], [(19.97, 7, 0)], 25), -30)
        self.assertIsNone(mc.av_offset([], heard, 25))


@unittest.skipIf(MISSING, f"missing {', '.join(MISSING)}")
class Clips(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mediacode-")
        self.addCleanup(shutil.rmtree, self.d)

    def ffmpeg(self, *args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)

    def frames(self, clip, scale):
        out = os.path.join(self.d, "frames")
        os.makedirs(out)
        self.ffmpeg("-i", clip, "-vf", f"scale={scale}", os.path.join(out, "%03d.png"))
        return sorted(glob.glob(os.path.join(out, "*.png")))

    def test_picture_through_mpeg2_read_scaled_down(self):
        # the tuner's picture: 704x480 MPEG-2 at 1.5 Mbit/s, with B frames; read at 3/8 of its size
        pattern = mc.write_qr(os.path.join(self.d, "qr"), "BJ14", 60)
        clip = os.path.join(self.d, "v.ts")
        self.ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=s=704x480:r={FPS}:d=2", *mc.qr_input(pattern, FPS),
            "-filter_complex", mc.qr_overlay("0:v", "1:v", "v", 704, 480, shown=180), "-map", "[v]",
            "-c:v", "mpeg2video", "-b:v", "1500000", "-maxrate", "1500000", "-minrate", "1500000",
            "-bufsize", "1835008", "-g", "15", "-bf", "2", clip,
        )  # fmt: skip
        shots = self.frames(clip, "264:180")
        read = mc.read_qr(shots)
        frames = [codes[0][1] for _p, codes in sorted(read.items())]
        self.assertEqual(frames, list(range(60)))
        self.assertTrue(all(codes[0][0] == "BJ14" for codes in read.values()))
        # a dropped stretch is named
        self.assertEqual(mc.ranges(mc.gaps(frames[:20] + frames[41:])), "20 to 40")

    def test_picture_for_a_small_view(self):
        # a 960x540 clip in a quarter of the screen of a 480x270 capture: 240x135
        pattern = mc.write_qr(os.path.join(self.d, "qr"), "file.h264", 25)
        clip = os.path.join(self.d, "v.mp4")
        self.ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=960x540:r=25:d=1", *mc.qr_input(pattern, 25),
            "-filter_complex", mc.qr_overlay("0:v", "1:v", "v", 960, 540, shown=135),
            "-map", "[v]", "-c:v", "libx264", "-b:v", "800k", "-pix_fmt", "yuv420p", clip,
        )  # fmt: skip
        read = mc.read_qr(self.frames(clip, "240:135"))
        self.assertEqual(
            [c[0] for _p, c in sorted(read.items())], [("file.h264", f) for f in range(25)]
        )

    def test_clip(self):
        # the TV suite's lossless clip, encoded as make-clips.sh does, read as the captures see it
        raw = os.path.join(self.d, "raw.mkv")
        self.assertEqual(
            mc.main(["clip", raw, "--stream", "file.h264", "--number", "3", "--seconds", "2",
                     "--shown", "270", "--label", "file H.264+AAC"]),
            0,
        )  # fmt: skip
        clip = os.path.join(self.d, "c.mp4")
        self.ffmpeg(
            "-i", raw, "-c:v", "libx264", "-b:v", "800k", "-c:a", "aac", "-b:a", "96k", clip
        )
        read = mc.read_qr(self.frames(clip, "480:270"))
        self.assertEqual([c[0][1] for _p, c in sorted(read.items())], list(range(50)))
        self.assertEqual(mc.marks_of(mc.digits(clip)), [(3, 0), (3, 1)])

    def capture(self, size, shown, vf, name="cap.png"):
        """A capture of one picture of a size clip whose codes were made for shown lines, made
        from it by the filters vf (the screen's own scaling, placing or turning)."""
        w, h = size
        pattern = mc.write_qr(os.path.join(self.d, f"qr-{name}"), "ndl", 1)
        out = os.path.join(self.d, name)
        self.ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=1:d=1", *mc.qr_input(pattern, 1),
            "-filter_complex", mc.qr_overlay("0:v", "1:v", "v", w, h, shown) + f";[v]{vf}[o]",
            "-map", "[o]", "-frames:v", "1", out,
        )  # fmt: skip
        return out

    def place(self, path, clip, shown, window):
        (code,) = mc.read_qr([path], where=True)[path]
        self.assertEqual(code[:2], ("ndl", 0))
        return mc.code_place([code[2]], mc.picture_size(path), clip, shown, window)

    def test_code_where_the_window_puts_it(self):
        full = (0, 0, 1920, 1080)
        # the ndl and smp apps' clip on the whole screen of a 960x540 capture
        cap = self.capture((1280, 720), 540, "scale=960:540", "full.png")
        self.assertEqual(mc.picture_size(cap), (960, 540))
        self.assertEqual(self.place(cap, (1280, 720), 540, full), [])
        # the decode page's clip in its video element, the middle quarter of the screen
        cap = self.capture((960, 540), 270, "scale=480:270,pad=960:540:160:90", "page.png")
        self.assertEqual(self.place(cap, (960, 540), 270, (320, 180, 960, 540)), [])
        # ... which is not the whole screen
        (why,) = self.place(cap, (960, 540), 270, full)
        self.assertRegex(why, r"^shown at the wrong place or scale \(expected about \d+,\d+ size "
                              r"\d+, saw 228,156 size 61\)$")  # fmt: skip

    def test_code_of_a_zoomed_video(self):
        # the video zoomed to twice the window, its top left kept (as W15U's Esplayer shows it)
        cap = self.capture((1280, 720), 540, "scale=1920:1080,crop=960:540:0:0", "zoom.png")
        (why,) = self.place(cap, (1280, 720), 540, (0, 0, 1920, 1080))
        self.assertIn("expected about 130,124 size 112, saw 259,247 size 22", why)

    def test_code_of_a_little_overscan_passes(self):
        # a TV's 5 % overscan of broadcast, about the middle
        cap = self.capture((704, 480), None, "scale=1008:567,crop=960:540:24:13", "over.png")
        self.assertEqual(self.place(cap, (704, 480), None, (0, 0, 1920, 1080)), [])

    def test_code_of_a_portrait_screen(self):
        # the screen turned a quarter either way: judged against the turned window
        for turn, vf in ((90, "transpose=clock"), (270, "transpose=cclock")):
            cap = self.capture((1280, 720), 540, f"scale=960:540,{vf}", f"turn{turn}.png")
            self.assertEqual(mc.picture_size(cap), (540, 960))
            (code,) = mc.read_qr([cap], where=True)[cap]
            self.assertEqual(code[2][3], turn)
            self.assertEqual(self.place(cap, (1280, 720), 540, (0, 0, 1920, 1080)), [], turn)
        # upside down on a level screen
        cap = self.capture((1280, 720), 540, "scale=960:540,hflip,vflip", "flip.png")
        why = self.place(cap, (1280, 720), 540, (0, 0, 1920, 1080))
        self.assertEqual(why[0], "the code on screen is turned 180 degrees in a landscape capture")

    def test_no_code(self):
        clip = os.path.join(self.d, "plain.png")
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240", "-frames:v", "1", clip)
        self.assertEqual(mc.read_qr([clip]), {clip: []})

    def test_sound_through_ac3_over_a_tone(self):
        # the tuner's sound: AC-3 at 192 kbit/s, the track's tone under the tones; started 333 ms in
        dtmf = os.path.join(self.d, "dtmf.wav")
        mc.write_dtmf(dtmf, 7, 4)
        clip = os.path.join(self.d, "a.ac3")
        self.ffmpeg(
            "-f", "lavfi", "-i", "sine=frequency=554:sample_rate=48000:duration=4", "-i", dtmf,
            "-filter_complex",
            f"[0:a]aformat=channel_layouts=stereo[s];{mc.dtmf_mix('s', '1:a', 'm')};"
            "[m]adelay=333|333[o]",
            "-map", "[o]", "-c:a", "ac3", "-b:a", "192000", clip,
        )  # fmt: skip
        self.assertEqual(mc.marks_of(mc.digits(clip)), [(7, s) for s in range(4)])
        heard = mc.marks(clip)
        self.assertEqual([(n, s) for _t, n, s in heard], [(7, s) for s in range(4)])
        for t, _n, s in heard:
            self.assertAlmostEqual(t, 0.333 + s, delta=0.012)

    def test_two_tracks_tell_apart(self):
        for number in (1, 2):
            dtmf = os.path.join(self.d, f"{number}.wav")
            mc.write_dtmf(dtmf, number, 2)
            clip = os.path.join(self.d, f"{number}.aac")
            self.ffmpeg("-i", dtmf, "-c:a", "aac", "-b:a", "96k", clip)
            self.assertEqual({n for n, _s in mc.marks_of(mc.digits(clip))}, {number})

    def test_silence_has_no_marks(self):
        clip = os.path.join(self.d, "quiet.wav")
        self.ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "2", clip)
        self.assertEqual(mc.digits(clip), [])
        self.assertEqual(mc.marks(clip), [])


@unittest.skipIf(MISSING + [t for t in ("tsp", "tstabcomp") if not shutil.which(t)], "tools")
class TunerStream(unittest.TestCase):
    """The built-in ATSC lineup with codes = true: physical channel 7's stream (7.1 with its
    captions' carrier and two sound tracks, 7.2) made as the tuner makes it and read back."""

    def test_channel_7(self):
        import time

        from beanjar.tuner import atsc, lineup

        with open(lineup.default_path("atsc"), encoding="utf-8") as f:
            text = "codes = true\n" + f.read()
        lu = lineup.parse(text, "atsc.toml", lineup.DEFAULTS_DIR, "atsc")
        d = tempfile.mkdtemp(prefix="mediacode-")
        self.addCleanup(shutil.rmtree, d)
        ts = atsc.make(d, lu, "7", time.time())
        for program, stream, tracks in ((1, "7.1", (1, 2)), (2, "7.2", (3,))):
            frames = os.path.join(d, f"p{program}")
            os.makedirs(frames)
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", ts, "-map", f"0:p:{program}:v", "-t", "1",
                 "-vf", "scale=704:480", os.path.join(frames, "%03d.png")],
                check=True,
            )  # fmt: skip
            read = mc.read_qr(sorted(glob.glob(os.path.join(frames, "*.png"))))
            codes = [c[0] for _p, c in sorted(read.items())]
            self.assertEqual({s for s, _f in codes}, {stream})
            self.assertEqual(mc.gaps([f for _s, f in codes]), [])
            self.assertGreaterEqual(len(codes), 29)
            for k, number in enumerate(tracks):
                wav = os.path.join(d, f"{program}-{k}.wav")
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-i", ts, "-map", f"0:p:{program}:a:{k}",
                     "-t", "3", wav],
                    check=True,
                )  # fmt: skip
                self.assertEqual(mc.marks_of(mc.digits(wav)), [(number, s) for s in range(3)])


if __name__ == "__main__":
    unittest.main()
