#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The netboot base's per-board boot entries, from an extlinux.conf u-boot-menu wrote."""

import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / "scripts/rockpi4-netboot/kernel-hook-boards"
APPEND = "root=/dev/nfs nfsroot=10.0.0.1:/base,nfsvers=3,tcp ip=dhcp console=ttyS2,1500000"
MAC = "22:da:f7:af:c4:ef"


def label(name, kver, gz=False, full=True, rescue=False):
    """One u-boot-menu entry; the .gz copies are listed as kernels without initrd and fdt."""
    k = f"/vmlinuz-{kver}" + (".gz" if gz else "")
    lines = [f"label {name}{'r' if rescue else ''}", f"\tmenu label Debian {kver}", f"\tlinux {k}"]
    if full:
        lines += [
            f"\tinitrd /initrd.img-{kver}",
            f"\tfdt /dtbs/{kver}/rockchip/rk3399-rock-pi-4a.dtb",
        ]
    lines.append(f"\tappend {APPEND}{' single' if rescue else ''}\n")
    return "\n".join(lines)


@pytest.mark.skipif(not shutil.which("linux-version"), reason="linux-version not installed")
def test_gz_copies_are_not_entries(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "boot/extlinux").mkdir(parents=True)
    (tmp_path / "etc/rockpi4-netboot.conf").write_text("STATE_EXPORT=/state\nRPI_CMDLINE=x\n")
    (tmp_path / "etc/rockpi4-netboot.boards").write_text(f"rockpi4a-1 {MAC}\n")
    for v in ("6.12.113+deb13-arm64", "7.3.4+deb13-arm64"):
        for f in (f"vmlinuz-{v}", f"vmlinuz-{v}.gz", f"initrd.img-{v}"):
            (tmp_path / "boot" / f).write_text("x")
    # the shape u-boot-menu gave it: each kernel's .gz copy listed ahead of the kernel
    conf = "default l0\nmenu title U-Boot menu\nprompt 1\ntimeout 30\n\n\n" + "\n".join(
        [
            label("l0", "7.3.4+deb13-arm64", gz=True, full=False),
            label("l0", "7.3.4+deb13-arm64", gz=True, full=False, rescue=True),
            label("l1", "7.3.4+deb13-arm64"),
            label("l1", "7.3.4+deb13-arm64", rescue=True),
            label("l2", "6.12.113+deb13-arm64", gz=True, full=False),
            label("l3", "6.12.113+deb13-arm64"),
        ]
    )
    (tmp_path / "boot/extlinux/extlinux.conf").write_text(conf)
    subprocess.run(
        ["sh", str(HOOK)], check=True, env={"ROCKPI4_ROOT": str(tmp_path), "PATH": "/usr/bin:/bin"}
    )

    out = (tmp_path / "boot/pxelinux.cfg" / ("01-" + MAC.replace(":", "-"))).read_text()
    assert "default l1\n" in out
    assert [ln.split()[1] for ln in out.splitlines() if ln.startswith("label ")] == [
        "l1",
        "l1r",
        "l3",
    ]
    for e in out.split("\nlabel ")[1:]:
        assert "\tinitrd /initrd.img-" in e and "\tfdt /dtbs/" in e
        assert f"{APPEND}" in e
        assert "systemd.hostname=rockpi4a-1 rockpi4.state=/state/rockpi4a-1" in e
        assert any(
            ln.startswith("\tlinux /vmlinuz-") and ln.endswith(".gz") for ln in e.splitlines()
        )
