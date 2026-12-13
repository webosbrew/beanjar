# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The initramfs's stock-files step (guest/initramfs/rootfs/init): a layer's etc/emulator/stock-files
names rootfs paths whose stock file is copied into the per-VM layer, above the soc layer's. The
step is cut out of /init and run by sh against a fake rootfs and layers."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
INIT = TOP / "guest/initramfs/rootfs/init"
START = "# --- stock files a layer takes back"
END = "# --- overlay ---"


def step():
    text = INIT.read_text()
    return text[text.index(START) : text.index(END)]


def run(tmp_path, layers, lists):
    rootfs = tmp_path / "lower/rootfs"
    (rootfs / "usr/lib/gstreamer-1.0").mkdir(parents=True)
    (rootfs / "usr/lib/gstreamer-1.0/libgstomx.so").write_text("stock omx")
    (rootfs / "usr/lib/gstreamer-1.0/libgstrtkalsa.so").write_text("stock alsa")
    (rootfs / "usr/lib/gstreamer-1.0/libgstdvo.so").write_text("stock dvo")
    (rootfs / "usr/lib/link.so").symlink_to("gstreamer-1.0/libgstdvo.so")
    run_layers = tmp_path / "run/layers"
    for name in layers:
        (run_layers / name).mkdir(parents=True)
    for name, text in lists.items():
        (run_layers / name / "etc/emulator").mkdir(parents=True)
        (run_layers / name / "etc/emulator/stock-files").write_text(text)
    script = step().replace("/run/layers", str(run_layers)).replace("/lower/rootfs", str(rootfs))
    r = subprocess.run(
        ["sh", "-c", 'log() { echo "$*"; }\n' + script],
        env={"LAYERS": " ".join(layers), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    vm = run_layers / "vm"
    copied = sorted(str(p.relative_to(vm)) for p in vm.rglob("*") if p.is_file())
    return copied, r.stdout


def test_inert_without_the_file(tmp_path):
    copied, out = run(tmp_path, ["soc", "vm"], {})
    assert copied == [] and out == ""


def test_listed_paths_copied_and_logged(tmp_path):
    copied, out = run(
        tmp_path,
        ["soc", "stockaudio", "vm"],
        {
            "stockaudio": "# the stock plugins\n/usr/lib/gstreamer-1.0/libgstomx.so\n\n"
            "usr/lib/gstreamer-1.0/libgstrtkalsa.so\n"
        },
    )
    assert copied == [
        "usr/lib/gstreamer-1.0/libgstomx.so",
        "usr/lib/gstreamer-1.0/libgstrtkalsa.so",
    ]
    vm = tmp_path / "run/layers/vm"
    assert (vm / "usr/lib/gstreamer-1.0/libgstomx.so").read_text() == "stock omx"
    assert "stock-files (stockaudio): usr/lib/gstreamer-1.0/libgstomx.so" in out
    assert "stock-files (stockaudio): usr/lib/gstreamer-1.0/libgstrtkalsa.so" in out


def test_bad_paths_are_errors_and_copy_nothing(tmp_path):
    copied, out = run(
        tmp_path,
        ["stockaudio", "vm"],
        {
            "stockaudio": "usr/lib/gstreamer-1.0/*.so\nusr/lib/../lib/gstreamer-1.0/libgstdvo.so\n"
            "usr/lib/gstreamer-1.0/missing.so\nusr/lib/link.so\nusr/lib/gstreamer-1.0\n"
        },
    )
    assert copied == []
    assert out.count("error") == 5, out
