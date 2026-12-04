#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The stock media plugin files of each target's firmware (tests/regress/tv-expect's [media_files])
against the stand-ins its soc layer installs (tests/regress/lib/mediafiles.py): a target that
works with a media API (a media.<api> state works) has a stand-in at every stock path, so no gstcool.conf
rank or default sink can choose LG's hardware element; a target with none working only has its gaps
listed. And the checklist's media item, judged from the guest's facts."""

import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import checklist  # noqa: E402
import mediafiles  # noqa: E402
import tvsuite  # noqa: E402


def claimed(target):
    """Whether any media.<api> state of the target works."""
    return any(
        k.startswith("media.") and c.state == "works"
        for k, c in tvsuite.lane_states(target).items()
    )


class StaticTest(unittest.TestCase):
    def test_every_target_file_has_the_table(self):
        missing = [
            t for t in tvsuite.expect_targets() if "media_files" not in tvsuite.load_expect(t)
        ]
        self.assertFalse(
            missing,
            "no [media_files] in tests/regress/tv-expect (tests/regress/tv-expect-gen.py "
            "--table media_files --target T): " + ", ".join(missing),
        )

    def test_claimed_targets_have_every_stand_in(self):
        """The failure names each target and file: the stock plugin that would run in place of
        ours, and what gstcool.conf picks from it."""
        failures = []
        for t in tvsuite.expect_targets():
            if claimed(t):
                failures += [m for _, _, m in mediafiles.gaps(t)]
        self.assertFalse(
            failures,
            "stock media plugins with no stand-in in the soc layer (guest/layers/soc/<chip>/"
            "meson.build gst_plugin_dir, gst_elements; the sets in guest/layers/soc/src/video/"
            "meson.build):\n  " + "\n  ".join(failures),
        )

    def test_unclaimed_gaps_are_listed(self):
        """Targets that claim no media API may have gaps; they are printed, not failed."""
        notes = []
        for t in tvsuite.expect_targets():
            if not claimed(t):
                notes += [m for kind, _, m in mediafiles.gaps(t) if kind == "file"]
        if notes and os.environ.get("MEDIA_GAPS"):
            print("\nmedia gaps of targets that claim no media API:\n  " + "\n  ".join(notes))

    def test_soc_layer_reading(self):
        pdir, files, name = mediafiles.layer_plugins("m16pp-goldilocks")
        self.assertEqual((pdir, name), ("usr/lib/gstreamer-1.0", "lx-m16pp"))
        self.assertIn("usr/lib/gstreamer-1.0/libgstaudiosink_new-1.0.so", files)
        # chosen by the release (o22: webos_reached) and the chip (soc)
        self.assertEqual(mediafiles.layer_plugins("o22-ombre")[2], "lx-o22n2")
        self.assertEqual(mediafiles.layer_plugins("o22n-queue")[2], "lx-o22-queue-dts")
        # by the firmware's answers (fw_path): W15M's plugin directory, K8's rvscale
        self.assertEqual(mediafiles.layer_plugins("m14-beehive")[0], "usr/lib/gstreamer-1.0")
        self.assertEqual(mediafiles.layer_plugins("m14-afro")[0], "mnt/lg/res/lglib/gstreamer-1.0")
        self.assertIn(
            "usr/lib/gstreamer-1.0/libgstrvscale.so", mediafiles.layer_plugins("k8hp-queue")[1]
        )
        self.assertNotIn(
            "usr/lib/gstreamer-1.0/libgstrvscale.so", mediafiles.layer_plugins("k6lp-jhericurl")[1]
        )
        # inherited from the base chip's table: O18 reads M16P3's
        self.assertEqual(
            mediafiles.layer_plugins("o18-goldilocks2"),
            (
                "usr/lib/gstreamer-1.0",
                [
                    "usr/lib/gstreamer-1.0/libgstlxaudiodec.so",
                    "usr/lib/gstreamer-1.0/libgstlxaudiosink.so",
                    "usr/lib/gstreamer-1.0/libgstlxvideodec.so",
                    "usr/lib/gstreamer-1.0/libgstlxvideosink.so",
                ],
                "lx-m16p3",
            ),
        )

    def test_a_missing_stand_in_is_named(self):
        """W18H before its _new audio elements: the stock plugins and what gstcool.conf picks of them."""
        table = {
            "stock": [
                {"path": "usr/lib/gstreamer-1.0/libgstaudiodec-1.0.so", "ranks": {"audio_dec": 0}},
                {
                    "path": "usr/lib/gstreamer-1.0/libgstaudiodec_new-1.0.so",
                    "ranks": {"aac_audiodec": 290, "audio_dec": 0},
                },
                {
                    "path": "usr/lib/gstreamer-1.0/libgstaudiosink_new-1.0.so",
                    "sinks": ["audiosink"],
                },
            ]
        }
        with unittest.mock.patch.object(
            mediafiles,
            "layer_plugins",
            return_value=(
                "usr/lib/gstreamer-1.0",
                ["usr/lib/gstreamer-1.0/libgstaudiodec-1.0.so"],
                "lx",
            ),
        ):
            out = mediafiles.gaps("m16pp-goldilocks", table)
        msgs = [m for _, _, m in out]
        self.assertEqual([k for k, _, _ in out], ["file", "rank", "file", "rank"])
        self.assertIn(
            "m16pp-goldilocks: stock usr/lib/gstreamer-1.0/libgstaudiodec_new-1.0.so has no stand-in",
            msgs[0],
        )
        self.assertIn("gstcool.conf ranks aac_audiodec 290", msgs[1])
        self.assertIn("default sink audiosink", msgs[3])


TABLE = {
    "stock": [
        {"path": "usr/lib/gstreamer-1.0/libgstlxvideodec.so"},
        {"path": "usr/lib/gstreamer-1.0/libgstlxaudiosink.so"},
    ],
    "picks": {"video_dec": "omx_lxvideodec", "audio_sink": "audiosink"},
}


def facts(files, picks):
    return {
        "media_file": [f"usr/lib/gstreamer-1.0/{f} {s}" for f, s in files],
        "media_pick": picks,
    }


class JudgeTest(unittest.TestCase):
    def test_ours(self):
        f = facts(
            [("libgstlxvideodec.so", "ours"), ("libgstlxaudiosink.so", "ours")],
            [
                "video_dec omx_lxvideodec /usr/lib/gstreamer-1.0/libgstlxvideodec.so primary + 34 (290)",
                "audio_sink audiosink /usr/lib/gstreamer-1.0/libgstlxaudiosink.so primary (256)",
            ],
        )
        self.assertEqual(mediafiles.judge(f, TABLE, True)[0], "PASS")

    def test_stock_fails_a_claimed_target_and_warns_otherwise(self):
        f = facts(
            [("libgstlxvideodec.so", "stock"), ("libgstlxaudiosink.so", "stock")],
            [
                "video_dec omx_lxvideodec /usr/lib/gstreamer-1.0/libgstlxvideodec.so primary (256)",
                "audio_sink audiosink /usr/lib/gstreamer-1.0/libgstlxaudiosink.so primary (256)",
            ],
        )
        status, why = mediafiles.judge(f, TABLE, True)
        self.assertEqual(status, "FAIL")
        self.assertIn("usr/lib/gstreamer-1.0/libgstlxvideodec.so is stock", why)
        self.assertIn("video_dec omx_lxvideodec is stock", why)
        self.assertEqual(mediafiles.judge(f, TABLE, False)[0], "WARN")

    def test_a_pick_elsewhere_warns(self):
        f = facts(
            [("libgstlxvideodec.so", "ours"), ("libgstlxaudiosink.so", "ours")],
            [
                "video_dec omx_lxvideodec /usr/lib/gstreamer-1.0/libgstomx-1.0.so primary (256)",
                "audio_sink audiosink none none",
            ],
        )
        status, why = mediafiles.judge(f, TABLE, True)
        self.assertEqual(status, "WARN")
        self.assertIn("resolves to usr/lib/gstreamer-1.0/libgstomx-1.0.so", why)

    def test_no_stock_files(self):
        self.assertEqual(mediafiles.judge({}, {"stock": []}, True)[0], "PASS")

    def test_checklist_item(self):
        text = "\n".join(
            [
                "media_file=usr/lib/gstreamer-1.0/libgstlxvideodec.so stock",
                "media_file=usr/lib/gstreamer-1.0/libgstlxaudiosink.so ours",
                "CHECKLIST FACTS END",
            ]
        )
        items = dict((i, s) for i, s, _ in checklist.judge(text, "dvb", (TABLE, False)))
        self.assertEqual(items["media"], "WARN")
        self.assertNotIn("media", dict((i, s) for i, s, _ in checklist.judge(text, "dvb")))


if __name__ == "__main__":
    unittest.main()
