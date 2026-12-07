#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""epkfs for the bare-metal board's initramfs (option rk3399_epkfs): a cpio segment appended to
build/rk3399/initramfs.cpio.xz, never to a VM's initramfs.

    epkfs-cpio.py --deb DEB --cache DIR --out FILE --depfile FILE
                  --gen-init-cpio PROG --gzip PROG [--arch arm64] [--prefix /opt/epkfs]

DEB is a Debian package of epkfs for the board (arm64; webosbrew/epkfs's own packaging). Its
program and every shared library it needs, as Debian ships them, go under PREFIX:

  PREFIX/bin/epkfs
  PREFIX/lib/<soname>               each library the program needs, and those they need, by the
                                    name the loader asks for (no symbolic links)
  PREFIX/lib/ld-linux-aarch64.so.1  the dynamic loader, which the board runs epkfs with:
                                    PREFIX/lib/ld-linux-aarch64.so.1 --library-path PREFIX/lib
                                    PREFIX/bin/epkfs --keys PREFIX/AES.key ...
                                    (guest/initramfs/board/bin/board-boot)
  PREFIX/AES.key                    the package's key list

The libraries come from the library packages (lib*, zlib*) DEB depends on, and theirs, fetched
with `apt-get download PKG:ARCH` into DIR, where they are kept: the build machine needs ARCH as an
apt architecture (dpkg --add-architecture), not the packages installed. Nothing of a package is
changed. The cpio is `gen_init_cpio -t 0 | gzip -9n`, the same bytes for the same packages.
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
    """The package names of deb's Depends (the first of alternatives, without versions)."""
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
    """The cached .deb of pkg:arch, downloaded into cache if there is none."""
    found = sorted(glob.glob(os.path.join(cache, f"{glob.escape(pkg)}_*_{arch}.deb")))
    if not found:
        r = subprocess.run(
            ["apt-get", "download", f"{pkg}:{arch}"], cwd=cache, capture_output=True, text=True
        )
        if r.returncode:
            sys.exit(f"epkfs-cpio.py: apt-get download {pkg}:{arch}: {r.stderr.strip()}")
        found = sorted(glob.glob(os.path.join(cache, f"{glob.escape(pkg)}_*_{arch}.deb")))
        if not found:
            sys.exit(f"epkfs-cpio.py: apt-get download {pkg}:{arch} left no .deb in {cache}")
    return found[-1]


def needed(path):
    """The DT_NEEDED sonames of an ELF file."""
    out = subprocess.run(
        ["readelf", "-dW", path], capture_output=True, text=True, check=True
    ).stdout
    return re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", out)


def main():
    p = argparse.ArgumentParser(prog="epkfs-cpio.py", description=__doc__.split("\n\n")[0])
    for name in ("--deb", "--cache", "--out", "--depfile", "--gen-init-cpio", "--gzip"):
        p.add_argument(name, required=True)
    p.add_argument("--arch", default="arm64")
    p.add_argument("--prefix", default="/opt/epkfs")
    a = p.parse_args()
    deb = os.path.abspath(a.deb)
    if not os.path.isfile(deb):
        sys.exit(f"epkfs-cpio.py: {deb}: no such package (option rk3399_epkfs)")
    os.makedirs(a.cache, exist_ok=True)
    debs, seen, todo = [deb], set(), depends(deb)
    while todo:
        pkg = todo.pop(0)
        if pkg in seen or not pkg.startswith(("lib", "zlib")):
            continue
        seen.add(pkg)
        d = fetch(pkg, a.arch, a.cache)
        debs.append(d)
        todo += depends(d)
    with tempfile.TemporaryDirectory(
        prefix="epkfs-cpio-", dir=os.path.dirname(os.path.abspath(a.out))
    ) as tmp:
        root = os.path.join(tmp, "root")
        for d in debs:
            subprocess.run(["dpkg-deb", "-x", d, root], check=True)
        prog = os.path.join(root, "usr", "bin", "epkfs")
        keys = os.path.join(root, "usr", "share", "epkfs", "AES.key")
        for f in (prog, keys):
            if not os.path.isfile(f):
                sys.exit(f"epkfs-cpio.py: {deb} has no {os.path.relpath(f, root)}")
        # every library by its soname, from the packages' library directories
        libs = {}
        for d in ("lib", "usr/lib"):
            for sub in ("", f"{'aarch64' if a.arch == 'arm64' else a.arch}-linux-gnu"):
                top = os.path.join(root, d, sub)
                if os.path.isdir(top):
                    for n in os.listdir(top):
                        f = os.path.join(top, n)
                        if ".so" in n and os.path.isfile(f):
                            libs.setdefault(n, os.path.realpath(f))
        if LOADER not in libs:
            sys.exit(f"epkfs-cpio.py: no {LOADER} in the packages")
        take, todo = {LOADER: libs[LOADER]}, needed(prog)
        while todo:
            so = todo.pop(0)
            if so in take:
                continue
            if so not in libs:
                sys.exit(f"epkfs-cpio.py: {so} (needed by epkfs) is in none of the packages")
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
            f"file {pre}/bin/epkfs {prog} 0755 0 0",
            f"file {pre}/AES.key {keys} 0644 0 0",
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
    write_depfile(a.depfile, a.out, debs + [__file__])
    print(f"epkfs-cpio.py: {os.path.basename(deb)} with {len(take)} libraries, {len(gz)} bytes")


if __name__ == "__main__":
    main()
