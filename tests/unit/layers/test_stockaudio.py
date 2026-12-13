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
GSTREG = TOP / "guest/layers/soc/k6hp/rootfs/usr/sbin/emulator-gst-registry"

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


def run(tmp_path, log_writable=True, conf=CONF):
    src = tmp_path / "gstomx.conf"
    src.write_text(conf)
    (tmp_path / "reg").mkdir(exist_ok=True)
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
            "BIND": "",
            "REG": str(tmp_path / "reg"),
            "JAILS": str(tmp_path / "jail"),
            "PLUGINS": "",
            "GSTREG": str(GSTREG),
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


def test_registries_dropped_when_the_halves_change(tmp_path):
    reg = tmp_path / "reg"
    jail = tmp_path / "jail/com.example.app/mnt/lg/flash/data"
    jail.mkdir(parents=True)

    def caches():
        for d in (reg, jail):
            (d / "gst_1_0_registry.arm.bin").write_text("cache")
        (jail / "other").write_text("kept")

    def left():
        return sorted(str(f.relative_to(tmp_path)) for f in tmp_path.rglob("*registry*"))

    reg.mkdir()
    caches()
    out, _ = run(tmp_path)
    assert "registries dropped" in out and left() == []
    assert (jail / "other").read_text() == "kept"
    # the same halves at the next boot: the caches built since stay
    caches()
    out, _ = run(tmp_path)
    assert "registries dropped" not in out and len(left()) == 2
    # other halves: dropped again
    out, _ = run(tmp_path, conf=CONF.replace("rank=257", "rank=256"))
    assert "registries dropped" in out and left() == []


def test_halves_where_jailed_apps_read_them():
    """A native app's jail has no /run: the stock plugin's half is bound over the file the jail
    copies, ours is where the jail mounts /usr/share and our plugin is built to look."""
    script = SCRIPT.read_text()
    assert "OUT=${OUT:-/usr/share/emulator/gstomx}" in script
    assert "BIND=${BIND-$SRC}" in script and "SRC=${SRC:-/etc/xdg/gstomx.conf}" in script
    assert 'mount --bind "$OUT/stock/gstomx.conf" "$BIND"' in script
    video = (TOP / "guest/layers/soc/src/video/meson.build").read_text()
    assert '-DRTK_OMX_SPLIT_CONF_DIR="/usr/share/emulator/gstomx/emu"' in video
    assert not (LAYER / "rootfs/etc/systemd/system.conf.d").exists()
    unit = (LAYER / "rootfs/etc/systemd/system/emulator-stockaudio.service").read_text()
    assert "After=mount-readwrite.service" in unit
