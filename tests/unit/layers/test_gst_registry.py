# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The k6hp soc layer's boot step (guest/layers/soc/k6hp/rootfs/usr/sbin/emulator-gst-registry):
GStreamer's frozen registries are dropped when the omx plugin set or gstomx.conf differs from the
stamp, so the stockaudio layer can be turned on and off either way."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
ROOTFS = TOP / "guest/layers/soc/k6hp/rootfs"
SCRIPT = ROOTFS / "usr/sbin/emulator-gst-registry"
UNIT = ROOTFS / "etc/systemd/system/emulator-gst-registry.service"
STOCKAUDIO = TOP / "guest/layers/stockaudio/rootfs"

CONF = "[omxh264dec]\ncomponent-name=omx_vdec\n"


def boot(tmp_path, plugins=()):
    """One run of the script as the soc unit does: the firmware's gstomx.conf and these plugins."""
    conf = tmp_path / "gstomx.conf"
    conf.write_text(CONF)
    r = subprocess.run(
        ["sh", SCRIPT, conf],
        env={
            "REG": str(tmp_path / "reg"),
            "JAILS": str(tmp_path / "jail"),
            "PLUGINS": " ".join(str(p) for p in plugins),
            "PATH": "/usr/bin:/bin",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout


def caches(tmp_path):
    reg = tmp_path / "reg"
    jail = tmp_path / "jail/com.example.app/mnt/lg/flash/data"
    jail.mkdir(parents=True, exist_ok=True)
    for d in (reg, jail):
        (d / "gst_1_0_registry.arm.bin").write_text("cache")
    (jail / "other").write_text("kept")


def left(tmp_path):
    return sorted(f.name for f in tmp_path.rglob("*registry*.bin"))


def test_on_to_off_drops_the_registries(tmp_path):
    (tmp_path / "reg").mkdir()
    stock = tmp_path / "libgstomx.so"
    emu = tmp_path / "libgstemuomx.so"
    stock.write_text("stock")
    emu.write_text("emu")
    # the stockaudio layer's boot: its stamp is over its halves and both plugins
    caches(tmp_path)
    boot(tmp_path, [stock, emu])
    caches(tmp_path)
    # stockaudio taken off: the emu plugin is gone
    emu.unlink()
    assert "registries dropped" in boot(tmp_path, [stock, emu])
    assert left(tmp_path) == []
    assert (tmp_path / "jail/com.example.app/mnt/lg/flash/data/other").read_text() == "kept"


def test_off_to_off_keeps_them(tmp_path):
    (tmp_path / "reg").mkdir()
    stock = tmp_path / "libgstomx.so"
    stock.write_text("stock")
    boot(tmp_path, [stock, tmp_path / "libgstemuomx.so"])
    caches(tmp_path)
    assert "dropped" not in boot(tmp_path, [stock, tmp_path / "libgstemuomx.so"])
    assert len(left(tmp_path)) == 2


def test_off_to_on_drops_them(tmp_path):
    (tmp_path / "reg").mkdir()
    stock = tmp_path / "libgstomx.so"
    emu = tmp_path / "libgstemuomx.so"
    stock.write_text("stock")
    boot(tmp_path, [stock, emu])
    caches(tmp_path)
    emu.write_text("emu")
    assert "registries dropped" in boot(tmp_path, [stock, emu])
    assert left(tmp_path) == []


def test_stamp_file_is_stockaudios(tmp_path):
    (tmp_path / "reg").mkdir()
    boot(tmp_path)
    assert (tmp_path / "reg/.emulator-stockaudio").read_text().strip()


def test_unit_skips_where_stockaudio_is():
    unit = UNIT.read_text()
    assert "ConditionPathExists=!/usr/sbin/emulator-stockaudio" in unit
    assert (STOCKAUDIO / "usr/sbin/emulator-stockaudio").is_file()
    assert "After=mount-readwrite.service" in unit and "DefaultDependencies=no" in unit
    assert "Before=sysinit.target umediaserver.service" in unit
    assert "ExecStart=/usr/sbin/emulator-gst-registry /etc/xdg/gstomx.conf" in unit
    link = ROOTFS / "etc/systemd/system/sysinit.target.wants/emulator-gst-registry.service"
    assert link.is_symlink() and link.resolve() == UNIT.resolve()
    # the stockaudio unit's script hands the stamp to the shared one
    assert "emulator-gst-registry" in (STOCKAUDIO / "usr/sbin/emulator-stockaudio").read_text()
