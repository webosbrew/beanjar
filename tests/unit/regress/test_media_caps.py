#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media caps check's reading and judging (tests/regress/lib/mediacaps.py), without firmware:
capsprobe's output, the comparison of two plugin files' factories, the recorded differences of
tests/regress/media-caps.toml (well formed, every target a target) and how they accept, and fail
as stale. The check itself, on each target's firmware, is tests/regress/media-caps-check.py."""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import mediacaps  # noqa: E402
import tvsuite  # noqa: E402

needs_gst = pytest.mark.skipif(
    not mediacaps.gst(), reason="no GStreamer for Python (python3-gst-1.0)"
)

RAW = "audio/x-raw, format=(string)S16LE, rate=(int)[ 1, 384000 ], channels=(int)[ 1, 8 ]"
STOCK = f"""fail stat /dev/lg/logm0!!
P\tlgaudiodec\t/r/usr/lib/gstreamer-1.0/libgstlgaudiodec.so
F\taac_audiodec\t128\tAAC audio decoder\tCodec/Decoder/Audio
T\taac_audiodec\tsink\talways\tsink\taudio/mpeg
T\taac_audiodec\tsrc\talways\tsrc\t{RAW}
F\twma_audiodec\t128\tWMA audio decoder\tCodec/Decoder/Audio
T\twma_audiodec\tsink\talways\tsink\taudio/x-wma
"""


def ours(aac_sink="audio/mpeg", rank=128, extra=""):
    return mediacaps.parse_probe(
        "P\tlgaudiodec\t/b/libgstlgaudiodec.so\n"
        f"F\taac_audiodec\t{rank}\tAAC audio decoder\tCodec/Decoder/Audio\n"
        f"T\taac_audiodec\tsrc\talways\tsrc\t{RAW}\n"
        f"T\taac_audiodec\tsink\talways\tsink\t{aac_sink}\n" + extra
    )


def test_parse_probe():
    p = mediacaps.parse_probe(STOCK)
    assert p.plugin == "lgaudiodec" and not p.error
    assert sorted(p.factories) == ["aac_audiodec", "wma_audiodec"]
    aac = p.factories["aac_audiodec"]
    assert (aac.rank, aac.long_name, aac.klass) == (128, "AAC audio decoder", "Codec/Decoder/Audio")
    assert aac.templates[("sink", "sink")] == ("always", "audio/mpeg")
    assert (
        mediacaps.parse_probe("E\tliblogs.so.2: cannot open\n").error == "liblogs.so.2: cannot open"
    )
    assert mediacaps.parse_probe("noise only\n").error == "no output"


@needs_gst
def test_compare_equal_and_factory_sets():
    stock = mediacaps.parse_probe(STOCK)
    got = mediacaps.compare("o22-queue", stock, ours())
    assert [(d.element, d.what) for d in got] == [("wma_audiodec", "missing")]
    got = mediacaps.compare(
        "o22-queue", stock, ours(rank=256, extra="F\tdts_audiodec\t128\tx\ty\n")
    )
    assert {(d.element, d.what) for d in got} == {
        ("wma_audiodec", "missing"),
        ("dts_audiodec", "extra"),
        ("aac_audiodec", "rank"),
    }


@needs_gst
def test_narrowed_template_fails():
    """The narrowing that stopped MP3: aac_audiodec taking only AAC, stock all of audio/mpeg."""
    stock = mediacaps.parse_probe(STOCK)
    got = mediacaps.compare(
        "o22-queue", stock, ours(aac_sink="audio/mpeg, mpegversion=(int){ 2, 4 }")
    )
    sink = [d for d in got if d.what == "sink"]
    assert len(sink) == 1 and sink[0].element == "aac_audiodec"
    assert "ours narrower" in sink[0].detail
    # equal caps written differently are equal
    got = mediacaps.compare("o22-queue", stock, ours(aac_sink="audio/mpeg; audio/mpeg"))
    assert not [d for d in got if d.what == "sink"]
    wide = mediacaps.caps_relation("audio/x-ac3", "audio/x-ac3; audio/x-eac3")
    assert wide.startswith("ours wider")


def known(tmp_path, text):
    p = tmp_path / "known.toml"
    p.write_text(text)
    return mediacaps.load_known(str(p), known_targets=["o22-queue", "o22-ombre", "k8hp-queue"])


def test_known_entries_judge(tmp_path):
    entries = known(
        tmp_path,
        """
[[intended]]
targets = ["o22-*"]
elements = ["dvbin"]
what = "missing"
reason = "Dolby Vision is left out"

[[drift]]
targets = ["o22-queue"]
elements = ["*_audiodec"]
what = "missing"
issue = 519
reason = "LX audio decoders not registered"
""",
    )
    D = mediacaps.Difference
    diffs = [
        D("o22-queue", "dvbin", "missing", ""),
        D("o22-queue", "wma_audiodec", "missing", ""),
        D("o22-queue", "aac_audiodec", "sink", "ours narrower"),
    ]
    unrecorded, recorded, stale = mediacaps.judge(diffs, entries, {"o22-queue", "o22-ombre"})
    assert unrecorded == [diffs[2]]
    assert [e.kind for _, e in recorded] == ["intended", "drift"]
    # o22-ombre was checked and shows no dvbin difference: the entry is stale there
    assert stale == [
        "o22-ombre: dvbin missing: recorded in [[intended]] entry 1 (missing of dvbin), not seen"
    ]
    # a target not checked (no firmware) makes nothing stale
    assert mediacaps.judge(diffs, entries, {"o22-queue"})[2] == []


@pytest.mark.parametrize(
    "text, word",
    [
        (
            '[[drift]]\ntargets = ["o22-queue"]\nelements = ["x"]\nwhat = "sink"\nreason = "r"\n',
            "issue",
        ),
        (
            '[[intended]]\ntargets = ["o22-queue"]\nelements = ["x"]\nwhat = "sink"\nreason = ""\n',
            "no reason",
        ),
        (
            '[[intended]]\ntargets = ["o22-queue"]\nelements = ["x"]\nwhat = "caps"\nreason = "r"\n',
            "what",
        ),
        (
            '[[intended]]\ntargets = ["w99"]\nelements = ["x"]\nwhat = "sink"\nreason = "r"\n',
            "names no target",
        ),
        ("[[other]]\n", "unknown table"),
    ],
)
def test_known_rejects(tmp_path, text, word):
    with pytest.raises(mediacaps.KnownError, match=word):
        known(tmp_path, text)


def test_the_tracked_file_is_well_formed():
    entries = mediacaps.load_known(known_targets=tvsuite.expect_targets())
    assert all(e.reason for e in entries)


def test_suggest_groups_by_targets(tmp_path):
    D = mediacaps.Difference
    text = mediacaps.suggest(
        [
            D("o22-queue", "wma_audiodec", "missing", "stock registers it"),
            D("o22-queue", "amr_audiodec", "missing", "stock registers it"),
            D("o22-ombre", "amr_audiodec", "missing", "stock registers it"),
        ]
    )
    entries = known(tmp_path, text)
    assert [(e.targets, e.elements) for e in entries] == [
        (["o22-ombre", "o22-queue"], ["amr_audiodec"]),
        (["o22-queue"], ["wma_audiodec"]),
    ]
