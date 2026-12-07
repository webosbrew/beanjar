#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Load the modern LX plugins on the host, per LX_REL (a codename), and check the observed stock surfaces.

Evidence: gst-inspect of each firmware's own plugins (W22O 04.40 live, 13.30, 33.31 and 43.21, W23O
13.40 and W24G 33.20 under qemu-arm): lxvideodec primary with H.264, H.265, MPEG and VP9, aac_audiodec
and audiosink secondary; from W24G on a pointer-valued svp-handle action, GeneratingVideoHash, es-bypass
and queue-max-length; W22O ponytail and queue add and drop what LX25 and LX26 list; the
ponytail and queue builds that keep DTS (LX_DTS: W24G 33.31 and 43.21, W23O 44.00, in the guest) keep
dts-seamless and add dts_audiodec. W21K kisscurl's (LX_REL kisscurl, gst-inspect of 03.70.25 under qemu-arm,
W21O 03.70.05's the same) are these elements under the older audio plugin names, lxaudiodec and
lxaudiosink, with GstLx* types, an unsigned low-delay and low-latency-temp on the video sink,
ac4-dialog-enhance-level in place of the dialog-enhancement limits and no pcm-bypass. This checks
registration and property types, not device playback. The factories, ranks and templates are each
release's stock tables (src/stock.h, the gst_stock of a target of that release); the media caps check
(tests/regress/media-caps-check.py) compares those with the firmware.
"""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

video = Path(__file__).resolve().parents[1]
top = video.parents[4]
sys.path.insert(0, str(top / "host/core"))
from beanjar.firmware.targets import WEBOS_ORDER  # noqa: E402


def since(release, codename):
    """Whether release is codename or a later one in LG's order."""
    return WEBOS_ORDER.index(release) >= WEBOS_ORDER.index(codename)


# src/props.h's WEBOS_* positions are those of WEBOS_ORDER
header = (video / "src/props.h").read_text()
for position, codename in enumerate(WEBOS_ORDER):
    assert re.search(rf"#define WEBOS_{codename.upper()}\s+{position}\n", header), codename
assert len(re.findall(r"#define WEBOS_\w+\s+\d+", header)) == len(WEBOS_ORDER)
sets = {
    "lxvideodec": ["lxvideodec", "esdec", "streaminfo", "mediaport"],
    "lxvideosink": ["lxvideosink", "essink", "esdec", "streaminfo", "mediaport"],
    "lgaudiodec": ["audiodec", "esdec", "mediaport"],
    "lgaudiosink": ["audiosink", "essink", "esdec", "streaminfo", "mediaport"],
}
flags = subprocess.check_output(
    [
        "pkg-config",
        "--cflags",
        "--libs",
        "gstreamer-1.0",
        "gstreamer-base-1.0",
        "gstreamer-audio-1.0",
        "gstreamer-video-1.0",
    ],
    text=True,
).split()
# tokens that must, and must not, be in each factory's gst-inspect per LX_REL
COMMON = {
    "lxvideodec": [
        "Rank                     primary (256)",
        "is-svp",
        "svp-handle",
        "video/x-h264",
        "video/x-h265",
        "hvc1",
        "video/mpeg",
        "video/x-vp8",
        "video/x-vp9",
        "video/x-av1",
    ],
    "lxvideosink": ["preroll-pts", "window-id"],
    "aac_audiodec": ["Rank                     secondary (128)", "audio/mpeg", "default-prl"],
    "audiosink": ["Rank                     secondary (128)"],
}
W24G = {
    "lxvideodec": ["gpointer arg0", "GeneratingVideoHash"],
    "aac_audiodec": ["es-bypass"],
    "audiosink": ["queue-max-length", "es-bypass-done"],
}
# W22O ponytail (33.31): added, and gone since; W22O queue (43.21): added
LX25 = {
    "lxvideosink": ["variable-speed-playback"],
    "aac_audiodec": ["downmix", "sound-system"],
    "audiosink": ["variable-speed-playback"],
}
LX25_GONE = {
    "lxvideosink": ["interleaving-type", "thumbnail-stretch", '"last-sample"'],
}
# W22O ponytail's audio builds dropped DTS; LX_DTS's keep it
DTS = {"aac_audiodec": ["dts-seamless"]}
# W21K kisscurl: present there only, and gone from mullet on
LX21 = {
    "lxvideosink": ["low-latency-temp"],
    "aac_audiodec": ["ac4-dialog-enhance-level", "lxaudiodecaac0", "Codec/Decoder/Audio/Hardware"],
    "audiosink": ["Sink/Audio/Hardware"],
}
LX21_GONE = {
    "aac_audiodec": ["dialog-enhancement-gain", "dialog-enhancement-limit-change"],
    "audiosink": ["pcm-bypass"],
}
LX26 = {
    "lxvideodec": ["enable-corrupted-check-using-av1-order-hint"],
    "lxvideosink": ["transfer-until-pts", "video-sink-offset", "video-frame-info"],
    "audiosink": ["channel-map", "audio-sample-drop"],
}
# the stock tables of each release (a gst_stock of guest/layers/soc/o20n, o22)
STOCK = {
    ("kisscurl", False): "o20n-kisscurl",
    ("mullet", False): "o22-number1",
    ("number1", False): "o22-number1",
    ("ombre", False): "o22-ombre",
    ("ponytail", False): "o22-ponytail",
    ("queue", False): "o22-queue",
    ("ponytail", True): "o22n-ponytail",
    ("queue", True): "o22n-queue",
}
for rel, dts in (
    ("kisscurl", False),
    ("mullet", False),
    ("number1", False),
    ("ombre", False),
    ("ponytail", False),
    ("queue", False),
    ("ponytail", True),
    ("queue", True),
):
    stock = video / "stock" / STOCK[rel, dts]
    with tempfile.TemporaryDirectory(prefix="beanjar-modern-lx-") as directory:
        for plugin, sources in sets.items():
            if rel == "kisscurl":
                plugin = plugin.replace("lgaudio", "lxaudio")
            table = "gst" + plugin + ".h"
            subprocess.run(
                [
                    "cc",
                    "-shared",
                    "-fPIC",
                    "-DO22N2_MEDIA",
                    f"-DLX_REL=WEBOS_{rel.upper()}",
                    *(["-DLX_DTS"] if dts else []),
                    '-DESSINK_TYPE_NAME="EsSink-' + plugin + '"',
                    f'-DSTOCK_TABLE="{STOCK[rel, dts]}/{table}"',
                    "-I" + str(video / "stock"),
                    "-Wno-deprecated-declarations",
                    "-I" + str(top / "include"),
                    *[str(video / "src" / (source + ".c")) for source in sources],
                    "-o",
                    directory + "/libgst" + plugin + ".so",
                    *flags,
                ],
                check=True,
            )
        env = dict(os.environ, GST_PLUGIN_PATH=directory, GST_REGISTRY=directory + "/registry.bin")
        for factory, expected in COMMON.items():
            output = subprocess.check_output(["gst-inspect-1.0", factory], env=env, text=True)
            assert directory in output, (rel, factory, "stock plugin was loaded instead")
            for token in expected + (W24G.get(factory, []) if since(rel, "ombre") else []):
                assert token in output, (rel, factory, token)
            if not since(rel, "ombre"):
                for token in W24G.get(factory, []):
                    assert token not in output, (rel, factory, token)
                if factory == "lxvideodec":
                    assert "guint arg0" in output, (rel, factory)
            for table, present in (
                (LX25, since(rel, "ponytail")),
                (LX25_GONE, not since(rel, "ponytail")),
                (DTS, not since(rel, "ponytail") or dts),
                (LX26, since(rel, "queue")),
                (LX21, rel == "kisscurl"),
                (LX21_GONE, rel != "kisscurl"),
            ):
                for token in table.get(factory, []):
                    assert (token in output) == present, (rel, factory, token)
        drc = subprocess.check_output(["gst-inspect-1.0", "aac_audiodec"], env=env, text=True)
        default = re.search(r"drc-mode\s*:.*?Default: (\d+)", drc, re.S).group(1)
        assert default == ("0" if rel == "mullet" else "2147483647"), (rel, default)
        # its sink template is all of audio/mpeg, MP3 included, as the stock one's
        assert "mpegversion" not in drc, (rel, "aac_audiodec's sink caps narrowed")
        app_flags = subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "gstreamer-app-1.0"], text=True
        ).split()
        probe = directory + "/es-preservation"
        subprocess.run(
            ["cc", str(video / "tests/es-preservation.c"), "-o", probe, *app_flags], check=True
        )
        subprocess.run([probe], env=env, timeout=10, check=True)
        audiodec = "lxaudiodec" if rel == "kisscurl" else "lgaudiodec"
        output = subprocess.check_output(["gst-inspect-1.0", audiodec], env=env, text=True)
        # every decoder of the stock plugin, DTS where its build has it
        table = (stock / f"gst{audiodec}.h").read_text()
        factories = table.count("G_N_ELEMENTS(stock_templates_")
        assert f"{factories} features" in output, (rel, dts, factories, output)
        has_dts = '"dts_audiodec"' in table
        # W22O 43.21's other factories: same properties and rank as aac_audiodec, own caps
        aac = subprocess.check_output(["gst-inspect-1.0", "aac_audiodec"], env=env, text=True)
        props = aac[aac.index("Element Properties:") :]
        prefix = "lx" if rel == "kisscurl" else "lg"
        for factory, caps, name in (
            (
                "ac3_audiodec",
                ["audio/x-ac3", "audio/x-eac3", "audio/x-private1-ac3"],
                prefix + "audiodecac3-0",
            ),
            ("opus_audiodec", ["audio/x-opus"], prefix + "audiodecopus0"),
            ("vorbis_audiodec", ["audio/x-vorbis"], prefix + "audiodecvorbis0"),
            ("flac_audiodec", ["audio/x-flac"], prefix + "flacaudiodecflac0"),
            *(
                [
                    (
                        "dts_audiodec",
                        [
                            "audio/x-dts",
                            "audio/x-private1-dts",
                            "audio/x-dtsx",
                            "audio/x-dtsh",
                            "audio/x-dtse",
                            "audio/x-dtsl",
                        ],
                        "lgaudiodecdts0",
                    )
                ]
                if has_dts
                else []
            ),
        ):
            output = subprocess.check_output(["gst-inspect-1.0", factory], env=env, text=True)
            assert directory in output, (rel, factory, "stock plugin was loaded instead")
            assert "Rank                     secondary (128)" in output, (rel, factory)
            for token in caps + [name]:
                assert token in output, (rel, factory, token)
            assert (
                output[output.index("Element Properties:") :].replace(name, prefix + "audiodecaac0")
                == props
            ), (rel, factory, "properties differ from aac_audiodec")
print(
    "PASS: four modern plugins load for LX_REL kisscurl to queue and ponytail and queue with DTS, with every stock factory of each release's tables; names, ranks and property/action types match"
)
