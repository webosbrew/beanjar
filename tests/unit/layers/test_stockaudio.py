# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The stockaudio layer's boot step (guest/layers/stockaudio/rootfs/usr/sbin/emulator-stockaudio):
the stock gstomx.conf split by component-name, the audio sections for the stock plugin and the
video ones for ours, and rtk.ko's write log turned on."""

import configparser
import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
LAYER = TOP / "guest/layers/stockaudio"
SCRIPT = LAYER / "rootfs/usr/sbin/emulator-stockaudio"

CONF = """[omxh264dec]
type-name=GstOMXH264Dec
core-name=libomx_core.so
component-name=omx_vdec
rank=257
sink-template-caps=video/x-h264

[omxaacdec]
type-name=GstOMXAACDec
core-name=libomx_core.so
component-name=omx_adec
rank=257

[omxopusdec]
type-name=GstOMXOPUSDec
component-name=omx_adec
rank=257
hacks=no-disable-outport;audio-asymmetric-buffer

[omxh265dec]
type-name=GstOMXH265Dec
component-name=omx_vdec
rank=257
"""


def run(tmp_path, log_writable=True):
    src = tmp_path / "gstomx.conf"
    src.write_text(CONF)
    log = tmp_path / "write_log"
    adsp = tmp_path / "adsp_output"
    if log_writable:
        log.write_text("0\n")
        adsp.write_text("N\n")
    r = subprocess.run(
        ["sh", SCRIPT],
        env={
            "SRC": str(src),
            "OUT": str(tmp_path / "out"),
            "LOG": str(log),
            "ADSP": str(adsp),
            "PATH": "/usr/bin:/bin",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout, log


def sections(path):
    c = configparser.ConfigParser(interpolation=None)
    c.read(path)
    return {s: dict(c[s]) for s in c.sections()}


def test_split_by_component(tmp_path):
    out, log = run(tmp_path)
    stock = sections(tmp_path / "out/stock/gstomx.conf")
    emu = sections(tmp_path / "out/emu/gstomx.conf")
    assert list(stock) == ["omxaacdec", "omxopusdec"]
    assert list(emu) == ["omxh264dec", "omxh265dec"]
    # each section whole, as the stock file has it
    assert stock["omxopusdec"]["hacks"] == "no-disable-outport;audio-asymmetric-buffer"
    assert emu["omxh264dec"]["sink-template-caps"] == "video/x-h264"
    assert "2 omx_adec sections" in out and "2 omx_vdec sections" in out
    assert log.read_text().strip() == "rtkaudio"
    assert (tmp_path / "adsp_output").read_text().strip() == "1"


def test_without_rtk_log(tmp_path):
    out, log = run(tmp_path, log_writable=False)
    assert not log.exists() and "write log" not in out
    assert not (tmp_path / "adsp_output").exists() and "stands in" not in out


def test_layer_takes_back_the_stock_plugins():
    lines = (LAYER / "rootfs/etc/emulator/stock-files").read_text().splitlines()
    paths = [p for p in lines if p and not p.startswith("#")]
    assert paths == [
        "usr/lib/gstreamer-1.0/libgstomx.so",
        "usr/lib/gstreamer-1.0/libgstrtkalsa.so",
    ]
    env = (LAYER / "rootfs/etc/systemd/system.conf.d/91-emulator-stockaudio.conf").read_text()
    assert "XDG_CONFIG_DIRS=/run/emulator/gstomx/stock:/etc/xdg" in env
