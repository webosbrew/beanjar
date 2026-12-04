#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The capture-screen and capture-vt steps of scripts/regress --tv without a VM: the screenshot API
by release, the plan by state, the judges on the facts tv.sh prints and on pictures made from the
test app's canvas pattern (a BMP as the screenshot APIs write it, an NV12 and NV16 frame as video60
converts one), and the firmware target files' capture states."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import tvsuite  # noqa: E402
from beanjar.firmware import targets  # noqa: E402

PAT = tvsuite.pattern()
W, H = tvsuite.CAPTURE_SIZE


def canvas(w=W, h=H, bg=None):
    """The test app's canvas pattern as the screen shows it (PIL RGB)."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (w, h), tuple(bg or PAT["modes"]["canvas"]))
    d = ImageDraw.Draw(im)
    for p in PAT["patches"]:
        x, y, pw, ph = p["rect"]
        d.rectangle([x * w, y * h, (x + pw) * w - 1, (y + ph) * h - 1], fill=tuple(p["rgb"]))
    return im


def to_yc(im, nv12=True):
    """im as video60 writes a frame (lgemu capture.c lgemu_capture_to_yc), packed: Y, then CbCr."""
    w, h = im.size
    px = im.load()
    y = bytearray(w * h)
    for j in range(h):
        for i in range(w):
            r, g, b = px[i, j]
            y[j * w + i] = ((66 * r + 129 * g + 25 * b + 128) >> 8) + 16
    dy = 2 if nv12 else 1
    c = bytearray()
    for j in range(0, h, dy):
        for i in range(0, w, 2):
            s = [px[i + col, j + row] for row in range(dy) for col in range(2)]
            r, g, b = (sum(p[k] for p in s) // len(s) for k in range(3))
            c += bytes(
                (
                    ((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128,
                    ((112 * r - 94 * g - 18 * b + 128) >> 8) + 128,
                )
            )
    return bytes(y + c)


def facts(text_lines):
    return "\n".join(text_lines + ["TV FACTS END"])


def vt_text(rcs=None, frame=f"{W} {H} nv12 sum=0x1234", crashes=""):
    rcs = rcs or {}
    lines = ["crashes_before=a.1 ", "vt.dump=3 initEx"]
    for c in tvsuite.VT_CALLS:
        rc = rcs.get(c, "0")
        if rc is None:
            break
        lines.append(
            f"vt.{c}={rc}"
            + (" stride=320 plane=0,0,320,180 active=0,0,320,180" if c == "plane" else "")
        )
    lines += ["probe_rc=0", f"vt.frame={frame}", "copied=vt.yuv", f"crashes=a.1 {crashes}"]
    return facts(lines)


class Plan(unittest.TestCase):
    def test_screen_api_by_release(self):
        self.assertEqual(tvsuite.screen_api("m14-afro"), "tv.capture")
        self.assertEqual(tvsuite.screen_api("o18-goldilocks2"), "tv.capture")
        self.assertEqual(tvsuite.screen_api("k6lp-jhericurl"), "capture")
        self.assertEqual(tvsuite.screen_api("o22n2-spacebuns"), "capture")
        self.assertIsNone(tvsuite.screen_api("h13-netcast4"))

    def test_plan_by_state(self):
        for key in ("capture.screen", "capture.vt"):
            self.assertEqual(
                tvsuite.capture_plan(key, "graphics", targets.CapState("works")), ([], "run")
            )
            self.assertEqual(tvsuite.capture_plan(key, "graphics", targets.UNKNOWN), ([], "try"))
            self.assertEqual(tvsuite.capture_plan(key, "graphics", None), ([], "try"))
            un = targets.CapState("unimplemented", reason="x")
            self.assertEqual(tvsuite.capture_plan(key, "graphics", un)[1], "try")
            self.assertEqual(
                tvsuite.capture_plan(key, "headless", targets.UNKNOWN), ([], "not run")
            )
            no = targets.CapState("unsupported", evidence="no libvtcapture.so.1 in the firmware")
            items, mode = tvsuite.capture_plan(key, "headless", no)
            self.assertEqual(mode, "skip")
            self.assertEqual(items[0][:2], (f"{key}.blended", "SKIP"))
            self.assertIn("no libvtcapture.so.1", items[0][2])

    def test_target_states(self):
        """The releases before captureservice have no libvtcapture: vt unsupported, the screen API
        (tv.capture) left to be checked; NetCast has neither."""
        for p in targets.all_targets():
            n = targets.name(p)
            st = targets.capability_states(p)
            if p[1] in targets.WEBOS_ORDER and tvsuite.screen_api(n) == "tv.capture":
                self.assertEqual(st["capture.vt"].state, "unsupported", n)
                self.assertNotEqual(st["capture.screen"].state, "unsupported", n)
            if p[1] in ("netcast4", "netcast45"):
                self.assertEqual(st["capture.vt"].state, "unsupported", n)
                self.assertEqual(st["capture.screen"].state, "unsupported", n)


class Screen(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def img(self, im, name="screen.bmp"):
        path = os.path.join(self.dir.name, name)
        im.save(path)
        return tvsuite.image_facts(path)

    def text(
        self, answer='{"returnValue":true,"capturedWidth":320,"capturedHeight":180}', crashes=""
    ):
        return facts(
            [
                "crashes_before=",
                "luna_rc=0",
                "took_ms=420",
                f"answer={answer}",
                f"crashes={crashes}",
            ]
        )

    def verdicts(self, items):
        return {n: s for n, s, _ in items}

    def test_pattern_passes(self):
        items = tvsuite.judge_capture_screen(self.text(), self.img(canvas()), "capture")
        self.assertEqual(
            self.verdicts(items),
            {"capture.screen.blended": "PASS", "capture.screen.crash": "PASS"},
            items,
        )
        self.assertIn("capture BLENDED bmp", items[0][2])
        self.assertIn("420 ms", items[0][2])

    def test_tv_capture_names(self):
        items = tvsuite.judge_capture_screen(
            self.text('{"returnValue":true}'), self.img(canvas()), "tv.capture"
        )
        self.assertEqual(items[0][1], "PASS")
        self.assertIn("tv.capture SCREEN BMP", items[0][2])

    def test_error_answer_fails(self):
        a = '{"returnValue":false,"errorCode":"ERROR_INTERNAL","errorText":"x"}'
        items = tvsuite.judge_capture_screen(self.text(a), None, "capture")
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn("ERROR_INTERNAL", items[0][2])

    def test_black_or_wrong_picture_fails(self):
        black = canvas(bg=(0, 0, 0))
        black.paste((0, 0, 0), (0, 0, W, H))
        items = tvsuite.judge_capture_screen(self.text(), self.img(black), "capture")
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn("black", items[0][2])
        # the patches swapped left to right: each patch's place shows another colour
        items = tvsuite.judge_capture_screen(
            self.text(), self.img(canvas().transpose(0)), "capture"
        )  # FLIP_LEFT_RIGHT
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn("red median", items[0][2])

    def test_size_checked(self):
        items = tvsuite.judge_capture_screen(self.text(), self.img(canvas(640, 360)), "capture")
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn("640x360, not the 320x180 asked", items[0][2])

    def test_no_file(self):
        items = tvsuite.judge_capture_screen(self.text(), None, "capture")
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn("no picture", items[0][2])

    def test_crash_and_unfinished(self):
        items = tvsuite.judge_capture_screen(
            self.text(crashes="captureservice.812"), None, "capture"
        )
        self.assertEqual(
            items[1], ("capture.screen.crash", "FAIL", "crash reports: captureservice.812")
        )
        items = tvsuite.judge_capture_screen("answer=", None, "capture")
        self.assertIn("did not end", items[0][2])


class Vt(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def frame(self, im, fmt="nv12"):
        path = os.path.join(self.dir.name, f"vt-{fmt}.yuv")
        with open(path, "wb") as f:
            f.write(to_yc(im, fmt == "nv12"))
        return tvsuite.vt_image(path, im.size[0], im.size[1], fmt)

    def verdicts(self, items):
        return {n: s for n, s, _ in items}

    def test_frames_pass(self):
        for fmt in ("nv12", "nv16"):
            img = self.frame(canvas(), fmt)
            self.assertNotIn("error", img)
            items = tvsuite.judge_capture_vt(vt_text(frame=f"{W} {H} {fmt}"), img)
            self.assertEqual(
                self.verdicts(items),
                {
                    "capture.vt.calls": "PASS",
                    "capture.vt.blended": "PASS",
                    "capture.vt.crash": "PASS",
                },
                (fmt, items),
            )

    def test_colours_back_within_a_level(self):
        """BT.601 limited range there and back: the pattern's colours come back within 3 levels."""
        img = self.frame(canvas())
        for p in PAT["patches"]:
            got = img["patches"][p["name"]]["median"]
            self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(got, p["rgb"])), (p["name"], got))

    def test_failed_call_named(self):
        items = tvsuite.judge_capture_vt(vt_text({"init": "11"}), None)
        self.assertEqual(items[0], ("capture.vt.calls", "FAIL", "vtCapture_init returned 11"))
        self.assertEqual(items[1][:2], ("capture.vt.blended", "FAIL"))

    def test_missing_line_names_last_call(self):
        text = vt_text({"process": None}).replace("probe_rc=0", "probe_rc=139")
        items = tvsuite.judge_capture_vt(text, None)
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn(
            "no vt.process line (the probe's last call: plane), probe_rc=139", items[0][2]
        )

    def test_no_suite(self):
        items = tvsuite.judge_capture_vt(
            facts(["crashes_before=", "suite=absent", "crashes="]), None
        )
        self.assertEqual(
            items[0], ("capture.vt.calls", "FAIL", f"no {tvsuite.VT_SUITE} to run the calls in")
        )

    def test_short_frame(self):
        path = os.path.join(self.dir.name, "short.yuv")
        with open(path, "wb") as f:
            f.write(b"\x10" * 100)
        img = tvsuite.vt_image(path, W, H, "nv12")
        self.assertIn("a 320x180 nv12 frame is 86400", img["error"])
        items = tvsuite.judge_capture_vt(vt_text(), img)
        self.assertEqual(items[1][1], "FAIL")

    def test_old_library_not_checkable(self):
        """1.0.0-29 and -38 cannot select the blended location: the probe asks video (2), which
        needs a playing video this step does not start."""
        text = vt_text().replace("vt.dump=3 initEx", "vt.dump=2 no-initEx")
        items = tvsuite.judge_capture_vt(text, None)
        self.assertEqual(items[1][:2], ("capture.vt.blended", "FAIL"))
        self.assertIn("before 1.0.0-56 has no blended location", items[1][2])
        self.assertEqual(items[0][1], "PASS")

    def test_old_library_video_pass(self):
        """With the video pass (the clip playing): its calls, the clip's code on the frame, and the
        crash reports over both runs."""
        old = vt_text().replace("vt.dump=3 initEx", "vt.dump=2 no-initEx")
        vtext = vt_text(frame="960 540 nv12 sum=1").replace(
            "vt.dump=3 initEx", "vt.dump=2 no-initEx"
        )
        codes = dict(size=[960, 540], nonblack=0.9, codes=[["h264", 41]])
        items = tvsuite.judge_capture_vt(old, None, video=(vtext, codes))
        self.assertEqual(
            self.verdicts(items),
            {"capture.vt.calls": "PASS", "capture.vt.video": "PASS", "capture.vt.crash": "PASS"},
            items,
        )
        self.assertIn("stream h264 frame 41", items[1][2])
        self.assertIn("location 2", items[0][2])
        miss = dict(size=[960, 540], nonblack=0.02, codes=[])
        items = tvsuite.judge_capture_vt(old, None, video=(vtext, miss))
        self.assertEqual(items[1][:2], ("capture.vt.video", "FAIL"))
        self.assertIn("no QR code of the clip", items[1][2])
        failed = (
            vt_text({"plane": "-61"})
            .replace("tries", "x")
            .replace("probe_rc=0", "tries=10\nprobe_rc=0")
        )
        items = tvsuite.judge_capture_vt(old, None, video=(failed, None))
        self.assertEqual(
            items[0], ("capture.vt.calls", "FAIL", "vtCapture_plane returned -61 after 10 runs")
        )
        self.assertEqual(items[1][:2], ("capture.vt.video", "FAIL"))

    def test_codes_of_a_frame(self):
        """vt_codes reads the clip's QR code from a frame made of one of its pictures."""
        import shutil

        sys.path.insert(0, os.path.join(TOP, "host", "core"))
        from beanjar import mediacode

        if not shutil.which("qrencode") or not shutil.which("zbarimg"):
            self.skipTest("qrencode and zbarimg are needed")
        from PIL import Image

        d = self.dir.name
        mediacode.write_qr(d, "h264", 8)
        qr = Image.open(os.path.join(d, "7.png"))
        im = Image.new("RGB", (960, 540), (40, 40, 40))
        qr = qr.convert("RGB").resize((400, 400), Image.NEAREST)
        im.paste(qr, (280, 70))
        path = os.path.join(d, "vt-video.yuv")
        with open(path, "wb") as f:
            f.write(to_yc(im))
        got = tvsuite.vt_codes(path, 960, 540, "nv12")
        self.assertEqual(got["codes"], [["h264", 7]], got)

    def test_frame_judged_after_a_teardown_failure(self):
        """A frame the probe wrote is judged even where a later call hung (W24G's release)."""
        text = vt_text({"release": None}).replace("probe_rc=0", "probe_rc=143")
        items = tvsuite.judge_capture_vt(text, self.frame(canvas()))
        self.assertEqual(items[0][1], "FAIL")
        self.assertIn(
            "no vt.release line (the probe's last call: finalize), probe_rc=143", items[0][2]
        )
        self.assertEqual(items[1][:2], ("capture.vt.blended", "PASS"))

    def test_crash(self):
        items = tvsuite.judge_capture_vt(
            vt_text(crashes="vtCaptureTestSuite.77"), self.frame(canvas())
        )
        self.assertEqual(
            items[-1], ("capture.vt.crash", "FAIL", "crash reports: vtCaptureTestSuite.77")
        )


if __name__ == "__main__":
    unittest.main()
