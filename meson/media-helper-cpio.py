#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media helper for the bare-metal board's initramfs (option rk3399_kernel): a cpio segment
appended to build/rk3399/initramfs.cpio.gz, never to a VM's initramfs.

    media-helper-cpio.py --program FILE --ffmpeg DIR --package PKG... --cache DIR --out FILE
                         --depfile FILE --gen-init-cpio PROG --gzip PROG [--arch arm64]
                         [--prefix /opt/media-helper]

FILE is the helper built for the board (arm64, linked against DIR/lib, beanjar-vendor's
ffmpeg-helper for arm64: the same FFmpeg the arm64 hosts' helper loads). It and every shared
library it needs go under PREFIX, as meson/epkfs-cpio.py lays out epkfs:

  PREFIX/bin/media-helper
  PREFIX/lib/<soname>               FFmpeg's from DIR/lib, the rest from Debian's packages: each
                                    PKG (the Debian packages of FFmpeg's own dependencies), the
                                    library packages they depend on, and so on
  PREFIX/lib/ld-linux-aarch64.so.1  the loader it runs with: PREFIX/lib/ld-linux-aarch64.so.1
                                    --library-path PREFIX/lib PREFIX/bin/media-helper ...
                                    (guest/initramfs/board/bin/board-media)

The packages are fetched with `apt-get download PKG:ARCH` into DIR (--cache) and kept, as for
epkfs. The cpio is `gen_init_cpio -t 0 | gzip -9n`.
"""

import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile

from common import write_depfile

LOADER = "ld-linux-aarch64.so.1"


def depends(deb):
    out = subprocess.run(
        ["dpkg-deb", "-f", deb, "Depends"], capture_output=True, text=True, check=True
    ).stdout
    names = []
    for item in out.split(","):
        name = item.split("|")[0].strip().split(" ")[0].split(":")[0]
        if name:
            names.append(name)
    return names


def fetch(pkg, arch, cache):
    """The cached .deb of pkg:arch (or of pkg, an Architecture: all package such as
    libdrm-common), downloaded into cache if there is none."""

    def cached():
        return sorted(
            glob.glob(os.path.join(cache, f"{glob.escape(pkg)}_*_{arch}.deb"))
            + glob.glob(os.path.join(cache, f"{glob.escape(pkg)}_*_all.deb"))
        )

    found = cached()
    if not found:
        r = subprocess.run(
            ["apt-get", "download", f"{pkg}:{arch}"], cwd=cache, capture_output=True, text=True
        )
        if r.returncode:
            r = subprocess.run(
                ["apt-get", "download", pkg], cwd=cache, capture_output=True, text=True
            )
        if r.returncode:
            sys.exit(f"media-helper-cpio.py: apt-get download {pkg}:{arch}: {r.stderr.strip()}")
        found = cached()
        if not found:
            sys.exit(f"media-helper-cpio.py: apt-get download {pkg}:{arch} left no .deb")
    return found[-1]


def needed(path):
    out = subprocess.run(
        ["readelf", "-dW", path], capture_output=True, text=True, check=True
    ).stdout
    return re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", out)


def sonames(top, libs):
    """Each shared library file under top by name (realpath), first found wins."""
    if not os.path.isdir(top):
        return
    for n in sorted(os.listdir(top)):
        f = os.path.join(top, n)
        if ".so" in n and os.path.isfile(f):
            libs.setdefault(n, os.path.realpath(f))


def main():
    p = argparse.ArgumentParser(prog="media-helper-cpio.py", description=__doc__.split("\n\n")[0])
    for name in (
        "--program",
        "--ffmpeg",
        "--cache",
        "--out",
        "--depfile",
        "--gen-init-cpio",
        "--gzip",
    ):
        p.add_argument(name, required=True)
    p.add_argument("--package", action="append", default=[])
    p.add_argument("--arch", default="arm64")
    p.add_argument("--prefix", default="/opt/media-helper")
    a = p.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    debs, seen, todo = [], set(), list(a.package) + ["libc6"]
    while todo:
        pkg = todo.pop(0)
        if pkg in seen or not pkg.startswith(("lib", "zlib")):
            continue
        seen.add(pkg)
        d = fetch(pkg, a.arch, a.cache)
        debs.append(d)
        todo += depends(d)
    triplet = f"{'aarch64' if a.arch == 'arm64' else a.arch}-linux-gnu"
    with tempfile.TemporaryDirectory(
        prefix="media-helper-cpio-", dir=os.path.dirname(os.path.abspath(a.out))
    ) as tmp:
        root = os.path.join(tmp, "root")
        for d in debs:
            subprocess.run(["dpkg-deb", "-x", d, root], check=True)
        libs = {}
        sonames(os.path.join(a.ffmpeg, "lib"), libs)  # FFmpeg's own first
        for d in ("lib", "usr/lib"):
            for sub in ("", triplet):
                sonames(os.path.join(root, d, sub), libs)
        if LOADER not in libs:
            sys.exit(f"media-helper-cpio.py: no {LOADER} in the packages")
        take, todo = {LOADER: libs[LOADER]}, needed(a.program)
        while todo:
            so = todo.pop(0)
            if so in take:
                continue
            if so not in libs:
                sys.exit(f"media-helper-cpio.py: {so} is in none of the packages (--package)")
            take[so] = libs[so]
            todo += needed(libs[so])
        pre = a.prefix.rstrip("/")
        lines = []
        parts = pre.strip("/").split("/")
        for i in range(len(parts)):
            lines.append(f"dir /{'/'.join(parts[: i + 1])} 0755 0 0")
        lines += [
            f"dir {pre}/bin 0755 0 0",
            f"dir {pre}/lib 0755 0 0",
            f"file {pre}/bin/media-helper {os.path.abspath(a.program)} 0755 0 0",
        ]
        lines += [f"file {pre}/lib/{so} {take[so]} 0755 0 0" for so in sorted(take)]
        listing = os.path.join(tmp, "list")
        with open(listing, "w") as f:
            f.write("\n".join(lines) + "\n")
        cpio = subprocess.run(
            [a.gen_init_cpio, "-t", "0", listing], stdout=subprocess.PIPE, check=True
        ).stdout
        gz = subprocess.run([a.gzip, "-9n"], input=cpio, stdout=subprocess.PIPE, check=True).stdout
    tmp_out = a.out + ".tmp"
    with open(tmp_out, "wb") as f:
        f.write(gz)
    os.replace(tmp_out, a.out)
    write_depfile(a.depfile, a.out, debs + [a.program, __file__])
    print(f"media-helper-cpio.py: the helper with {len(take)} libraries, {len(gz)} bytes")


if __name__ == "__main__":
    main()
