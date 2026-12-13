#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Writes tests/regress/tv-expect/<target>.toml, the TV feature suite's expected table (tests/regress/lib/tvsuite.py),
from each supported target's firmware (as scripts/regress picks it: the host's firmware collections, firmware_dirs,
the default firmware first), read with unsquashfs from its paks:

  tests/regress/tv-expect-gen.py [--target TARGET]... [--fw NAME]... [--table web|ndl|smp|...]... [-o DIR]

For each target: the release (etc/starfish-release), the broadcast standard of its paks, connman's online
check (etc/connman/main.conf), for every check of luna-info whether the firmware has it, with
the evidence, the stock app of each of the apps step's roles (apps_of), and for the web step
each case's codecs as the stock decoder elements, umediaserver's capability table and (MSE) the
web engine claim them (web_of; and whether the engine ends an MSE stream without audio at all,
mse_audio_eos_of), and for the smp step whether the StarfishMediaAPIs library exports what
tests/regress/smp/smpcheck.c looks up (smp_of), for the ndl step which of the direct media APIs'
libraries export what tests/regress/ndl looks up and the firmware ships the libraries LGNC's
loads by name (ndl_of, missing_loads), and for the histogram step whether libvtcapture has
working histogram calls and the vtCaptureTestSuite to run them in (histogram_of), and the stock
media plugin files with what gstcool.conf picks of them (media_files_of: the soc layer's stand-ins
are checked against them by tests/unit/regress/test_media_files.py and the checklist). A check is
expected (present) unless the firmware shows it absent:
  service  no role (usr/share/ls2/roles, luna-service2/roles.d: allowedNames) or services.d file
           (Name=) provides the name; the tv.* services are tvservice's (targets.TVSERVICE's pak) where
           the firmware has that pak; a com.palm.* name the hub maps (ls-hubd has "com.palm.") is
           its com.webos.* namesake's
  method   the method's name is not a string of the service's executable (nor of the libraries it
           NEEDs from the firmware)
  key      getSystemInfo: the key is not a string of that executable; getSystemSettings: no
           etc/palm/defaultSettings.json record of the category has it
  nyx      nyx-cmd's plugin (usr/lib/nyx/nyxcmd/libnyxcmdModule<M>.so, or usr/bin/nyx-cmd where
           the module is linked in) has no such query; for
           DeviceInfo, the module's device_info_query sends the query type to its default case
           (NYX_ERROR_NOT_IMPLEMENTED), or the module's command is not in the firmware (hcitool)
getSystemInfo's UHD, where tvservicemock answers it from configd's tv.hw.panelResolution, also
has the value it should answer: the panel the firmware's own hw-option-gen gives the board (uhd_of).
Absence is only ever claimed on such evidence; a string that is there proves nothing more than
that the check runs, so an API the firmware lacks in some other way shows as a FAIL to look at.
The source of each row is in the file; SKIP rows cite it.
"""

import argparse
import fnmatch
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "lib"))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
import tvsuite  # noqa: E402
from beanjar.firmware import superpak, targets  # noqa: E402
from beanjar.tomlfile import toml_key, toml_value  # noqa: E402

OBJDUMP = "/opt/arm-webos-linux-gnueabi_sdk-buildroot/bin/arm-webos-linux-gnueabi-objdump"


def regress_module():
    loader = importlib.machinery.SourceFileLoader(
        "regress", os.path.join(TOP, "scripts", "regress")
    )
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("regress", loader))
    loader.exec_module(mod)
    return mod


class Firmware:
    """A firmware directory's paks, read with unsquashfs (the rootfs first). A super.pak firmware
    keeps its rootfs, otncabi and the like as the logical images of super.pak (beanjar.firmware.superpak:
    dpmeta.pak's linear map); each is a pak here under its own name (rootfs.pak, otncabi.pak, ...),
    read with unsquashfs -o at the image's offset."""

    def __init__(self, d):
        self.dir = d
        logical = superpak.images(d)
        self._src = {f"{n}.pak": (i.path, i.offset) for n, i in logical.items()}
        names = {p for p in os.listdir(d) if p.endswith(".pak") and p != "super.pak"}
        names |= set(self._src)
        self.paks = ["rootfs.pak"] + sorted(names - {"rootfs.pak"})
        self._lists, self._cache = {}, {}

    def source(self, pak):
        """(file, byte offset) of a pak's squashfs: the pak file, or a super.pak image."""
        return self._src.get(pak) or (os.path.join(self.dir, pak), 0)

    def files(self, pak):
        """{path: symlink target or None} of a pak's files ({} when it is not squashfs). Names are
        decoded as the file system's (os.fsdecode: UTF-8, any other byte as a lone surrogate), so a
        name that is not UTF-8 (N21D's usr/lib/\\xb1\\xfb) is still a str that compares with the
        generator's paths and goes back to its bytes as an unsquashfs argument or list line."""
        if pak not in self._lists:
            src, offset = self.source(pak)
            r = subprocess.run(["unsquashfs", "-lls", "-o", str(offset), src], capture_output=True)
            out = {}
            for line in os.fsdecode(r.stdout).splitlines():
                m = re.match(
                    r"^([dl-])\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+squashfs-root/(\S.*?)(?: -> (.*))?$",
                    line,
                )
                if m and m.group(1) != "d":
                    out[m.group(2)] = m.group(3) if m.group(1) == "l" else None
            self._lists[pak] = out
        return self._lists[pak]

    def find(self, path, paks=None):
        """(pak, path) of a file, symlinks followed, or None."""
        path = path.lstrip("/")
        for pak in paks or self.paks:
            f = self.files(pak)
            for _ in range(8):
                if path not in f:
                    break
                if f[path] is None:
                    return pak, path
                t = f[path]
                path = (
                    os.path.normpath(os.path.join(os.path.dirname(path), t)).lstrip("/")
                    if not t.startswith("/")
                    else t.lstrip("/")
                )
        return None

    def read(self, pak, path):
        key = (pak, path)
        if key not in self._cache:
            src, offset = self.source(pak)
            r = subprocess.run(
                ["unsquashfs", "-cat", "-o", str(offset), src, path], capture_output=True
            )
            self._cache[key] = r.stdout if r.returncode == 0 else b""
        return self._cache[key]

    def glob(self, pattern, pak="rootfs.pak"):
        return sorted(p for p in self.files(pak) if fnmatch.fnmatch(p, pattern))


def providers(fw):
    """{service name pattern: [(executable, source file)]} from the role and service files."""
    out = {}
    for path in fw.glob("usr/share/ls2/roles/*/*.json") + fw.glob(
        "usr/share/luna-service2/roles.d/*.json"
    ):
        try:
            d = json.loads(fw.read("rootfs.pak", path))
        except ValueError:
            continue
        role = d.get("role", d) if isinstance(d, dict) else {}
        exe = role.get("exeName")
        for n in role.get("allowedNames") or []:
            if exe and isinstance(n, str):
                out.setdefault(n, []).append((exe, path))
    for path in fw.glob("usr/share/luna-service2/services.d/*.service"):
        text = fw.read("rootfs.pak", path).decode(errors="replace")
        name = re.search(r"^Name=(\S+)", text, re.M)
        exe = re.search(r"^Exec=\"?([^\s\"]+)", text, re.M)
        if name and exe:
            for n in name.group(1).split(";"):
                out.setdefault(n, []).append((exe.group(1), path))
    return out


def provider(fw, provs, service, tvservice_pak):
    """([(pak, path)] of the executables that may provide a service, source), or (None, why it is
    absent)."""
    if service.startswith("com.webos.service.tv.") and tvservice_pak:
        loc = fw.find(targets.TVSERVICE[1], [tvservice_pak])
        if loc:
            return [loc], f"{tvservice_pak}:{targets.TVSERVICE[1]} (tvservice)"
    # the name itself, else the most specific pattern (luna-send's and node's bare "*" provide nothing)
    pats = sorted(
        (p for p in provs if p != "*" and fnmatch.fnmatchcase(service, p)),
        key=lambda p: (p != service, -len(p.split("*")[0])),
    )
    hits = list(provs[pats[0]]) if pats else []
    if not hits and service.startswith("com.palm."):
        hub = fw.find("usr/sbin/ls-hubd")
        last = service.rsplit(".", 1)[1]
        twins = [
            (exe, f"{src} (com.palm. names mapped by usr/sbin/ls-hubd)")
            for pat, lst in provs.items()
            if pat.startswith("com.webos.") and pat.endswith("." + last)
            for exe, src in lst
        ]
        if hub and b"com.palm.\0" in fw.read(*hub):
            hits = twins
    if not hits:
        return (
            None,
            f"no role or services.d file provides {service} (usr/share/ls2/roles, "
            f"usr/share/luna-service2/roles.d, services.d)",
        )
    locs = [fw.find(exe) for exe, _ in hits]
    if not any(locs):
        return None, f"{hits[0][1]} names {hits[0][0]}, which is not in the firmware"
    srcs = {}
    for exe, src in hits:
        srcs.setdefault(exe, []).append(src)
    return list(dict.fromkeys(x for x in locs if x)), "; ".join(
        f"{', '.join(v)} -> {k}" for k, v in srcs.items()
    )


SYSTEM_LIBS = re.compile(
    r"^lib(c|m|dl|rt|pthread|stdc\+\+|gcc_s|glib-2\.0|gobject-2\.0|gio-2\.0|z|crypto|ssl)\.so"
)


def needed(data):
    try:
        from elftools.elf.elffile import ELFFile

        elf = ELFFile(io.BytesIO(data))
        dyn = elf.get_section_by_name(".dynamic")
        return [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"] if dyn else []
    except Exception:
        return []


def binaries(fw, pak, path):
    """[(label, bytes)] of an executable and the firmware's own libraries it NEEDs."""
    data = fw.read(pak, path)
    out = [(f"{pak}:/{path}", data)]
    for lib in needed(data):
        if SYSTEM_LIBS.match(lib):
            continue
        loc = fw.find(f"usr/lib/{lib}") or fw.find(f"lib/{lib}")
        if loc:
            out.append((f"{loc[0]}:/{loc[1]}", fw.read(*loc)))
    return out


def labels(bins):
    """The executables of bins by name, their libraries counted."""
    exes = list(dict.fromkeys(label for label, _ in bins if "/lib/" not in label))
    libs = len(bins) - len(exes)
    return ", ".join(exes) + (
        f" (and {libs} librar{'y' if libs == 1 else 'ies'} of the firmware they NEED)"
        if libs
        else ""
    )


def has_string(bins, s):
    b = s.encode()
    return next((label for label, data in bins if b in data), None)


REGISTER = {"LSRegister": (0, 1), "LSRegisterPubPriv": (0, 1), "LSRegisterPalmService": (0, 1)}
CATEGORY = {
    "LSRegisterCategory": (2,),
    "LSRegisterCategoryAppend": (2,),
    "LSPalmServiceRegisterCategory": (2, 3),
}
_ARM_INSN = re.compile(r"^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2,8} ?)+)\s+(\S+)\s*(.*?)\s*(?:;.*)?$")


def _elf_reader(data):
    from elftools.elf.elffile import ELFFile

    elf = ELFFile(io.BytesIO(data))
    segs = [
        (g["p_vaddr"], g["p_offset"], g["p_filesz"])
        for g in elf.iter_segments()
        if g["p_type"] == "PT_LOAD"
    ]

    def at(va, n):
        for v, o, size in segs:
            if v <= va < v + size:
                return data[o + va - v : o + va - v + n]
        return b""

    return at


class Code:
    """A 32-bit ARM ELF's code as objdump disassembles it, with the constants each call to a PLT
    function gets in its argument registers (calls())."""

    def __init__(self, data):
        self.data = data
        self.at = _elf_reader(data)

    def cstr(self, va):
        b = self.at(va, 256)
        return b.split(b"\0", 1)[0].decode(errors="replace") if b else None

    def word(self, va):
        b = self.at(va, 4)
        return int.from_bytes(b, "little") if len(b) == 4 else None

    def symbol(self, name):
        from elftools.elf.elffile import ELFFile

        sym = ELFFile(io.BytesIO(self.data)).get_section_by_name(".dynsym")
        s = next((x for x in sym.iter_symbols() if x.name == name), None) if sym else None
        return (s["st_value"] & ~1, s["st_size"]) if s else None

    def disassemble(self, start=None, stop=None):
        path = f"/tmp/tv-expect-gen-code-{os.getpid()}.elf"
        with open(path, "wb") as f:
            f.write(self.data)
        span = (
            [f"--start-address={start:#x}", f"--stop-address={stop:#x}"]
            if start is not None
            else []
        )
        dis = subprocess.run([OBJDUMP, "-d", *span, path], capture_output=True, text=True).stdout
        os.unlink(path)
        return dis

    def calls(self, start=None, stop=None):
        """[(address, PLT function, {register: value})] of each call to a PLT function, the
        registers' values the constants the function put there (movw/movt, literal pools, adr,
        pc-relative adds, a constant base plus an offset; ("mem", address) for a load from a
        constant address); a register whose value is not such a constant is left out."""
        out, regs = [], {}
        for line in self.disassemble(start, stop).splitlines():
            if line.endswith(">:"):
                regs = {}
                continue
            m = _ARM_INSN.match(line)
            if not m:
                continue
            addr, raw, op, args = int(m.group(1), 16), m.group(2).split(), m.group(3), m.group(4)
            thumb = len(raw[0]) == 4
            op = op.split(".")[0]
            bare = re.sub(r"\s*@.*$", "", args)
            a = [x.strip() for x in re.split(r",(?![^\[]*\])", bare)] if bare else []
            dst = a[0] if a else None
            try:
                if op in ("movw", "mov", "movs") and len(a) == 2 and a[1].startswith("#"):
                    regs[dst] = int(a[1][1:], 0) & 0xFFFFFFFF
                elif op == "movt" and dst in regs and isinstance(regs[dst], int):
                    regs[dst] = (regs[dst] & 0xFFFF) | (int(a[1][1:], 0) << 16)
                elif op in ("mov", "movs") and len(a) == 2 and a[1] in regs:
                    regs[dst] = regs[a[1]]
                elif op == "ldr" and "[pc" in args:
                    lit = re.search(r"@ \(?([0-9a-f]+)", line)
                    regs[dst] = self.word(int(lit.group(1), 16)) if lit else None
                elif op == "adr" or (
                    op in ("add", "addw") and len(a) == 3 and a[1] == "pc" and a[2].startswith("#")
                ):
                    lit = re.search(r"\(adr \w+, ([0-9a-f]+)\)|^\w+, ([0-9a-f]+)", args)
                    regs[dst] = int(next(g for g in lit.groups() if g), 16) if lit else None
                elif (
                    op == "add" and len(a) == 2 and a[1] == "pc" and isinstance(regs.get(dst), int)
                ):
                    regs[dst] = (regs[dst] + addr + (4 if thumb else 8)) & 0xFFFFFFFF
                elif (
                    op == "add"
                    and len(a) == 3
                    and "pc" in a[1:]
                    and isinstance(regs.get(next(x for x in a[1:] if x != "pc")), int)
                ):
                    other = next(x for x in a[1:] if x != "pc")
                    regs[dst] = (regs[other] + addr + (4 if thumb else 8)) & 0xFFFFFFFF
                elif (
                    op in ("add", "adds", "addw")
                    and len(a) == 3
                    and isinstance(regs.get(a[1]), int)
                    and a[2].startswith("#")
                ):
                    regs[dst] = (regs[a[1]] + int(a[2][1:], 0)) & 0xFFFFFFFF
                elif op == "ldr" and re.fullmatch(
                    r"\[(\w+)(?:, #(-?\w+))?\]", a[1] if len(a) > 1 else ""
                ):
                    mm = re.fullmatch(r"\[(\w+)(?:, #(-?\w+))?\]", a[1])
                    base = regs.get(mm.group(1))
                    regs[dst] = (
                        ("mem", base + int(mm.group(2) or "0", 0))
                        if isinstance(base, int)
                        else None
                    )
                elif op in ("bl", "blx"):
                    callee = re.search(r"<(\w+)@plt>", args)
                    if callee:
                        out.append((addr, callee.group(1), dict(regs)))
                    for r in ("r0", "r1", "r2", "r3", "ip", "lr"):
                        regs.pop(r, None)
                elif (
                    dst
                    and re.fullmatch(r"r\d+|ip|lr|sl|fp", dst)
                    and not op.startswith(("st", "cmp", "tst", "b", "push", "pop"))
                ):
                    regs.pop(dst, None)
            except (ValueError, TypeError, StopIteration):
                regs.pop(dst, None)
        return out


def ls_registrations(data, label="binary"):
    """{service name: {bus: {category: set of methods}}} of what an executable registers with the
    bus as its code says (Code.calls): each LSRegister/LSRegisterPubPriv/LSRegisterPalmService call
    (the name, r0; the handle's address, r1; LSRegisterPubPriv's bus, r2: "pub", "prv", else "any")
    and each LSRegisterCategory/...Append/LSPalmServiceRegisterCategory call (the handle loaded from
    that address, r0; the category, r1; the LSMethod tables, r2 (and r3)). A handle or table that is
    not such a constant is not followed: a name whose categories cannot be read is left out."""
    code = Code(data)

    def table(va):
        names = set()
        for i in range(512):
            p = code.word(va + 12 * i)
            n = code.cstr(p) if p else None
            if not n:
                break
            names.add(n)
        return names

    slots, cats = {}, []
    for _, fn, regs in code.calls():
        if fn in REGISTER:
            name, handle = regs.get("r0"), regs.get("r1")
            bus = (
                {0: "prv", 1: "pub"}.get(regs.get("r2"), "any")
                if fn == "LSRegisterPubPriv"
                else "any"
            )
            if isinstance(name, int) and isinstance(handle, int) and code.cstr(name):
                slots.setdefault(handle, set()).add((code.cstr(name), bus))
        elif fn in CATEGORY:
            h, c = regs.get("r0"), regs.get("r1")
            cat = code.cstr(c) if isinstance(c, int) and c else "/"
            for r in CATEGORY[fn]:
                t = regs.get(f"r{r}")
                if isinstance(h, tuple) and isinstance(t, int) and t:
                    cats.append((h[1], cat, table(t)))
    out = {}
    for slot, cat, methods in cats:
        for name, bus in slots.get(slot, ()):
            out.setdefault(name, {}).setdefault(bus, {}).setdefault(cat, set()).update(methods)
    return out


_REGS = {}  # (firmware directory, label): ls_registrations; a label alone names the same path in every firmware


def registered(fw, bins, service, src):
    """(names, {category: methods}, where) of what the service's executables register under its
    name (ls_registrations) on either hub, or None where their code does not show it."""
    names = [service]
    if service.startswith("com.palm.") and "ls-hubd" in src:
        names.append(re.sub(r"^.*/", "", service))  # the twin's last part, matched below
    tables, where = {}, []
    for label, data in bins:
        if "/lib/" in label:
            continue
        key = (fw.dir, label)
        if key not in _REGS:
            _REGS[key] = ls_registrations(data, label)
        for name, buses in _REGS[key].items():
            last = service.rsplit(".", 1)[1]
            if name != service and not (
                len(names) > 1 and name.startswith("com.webos.") and name.endswith("." + last)
            ):
                continue
            for bus, cats in buses.items():
                for cat, methods in cats.items():
                    tables.setdefault(cat, set()).update(methods)
                where.append(f"{label} ({name}, {bus})")
    if not where:
        return None
    return names, tables, ", ".join(dict.fromkeys(where))


def settings_keys(fw):
    """{category: set of keys} of etc/palm/defaultSettings.json's records."""
    loc = fw.find("etc/palm/defaultSettings.json")
    out = {}
    if not loc:
        return out
    text = fw.read(*loc).decode(errors="replace")
    dec, i = json.JSONDecoder(), 0
    while True:
        while i < len(text) and text[i] not in "{[":
            i += 1
        if i >= len(text):
            break
        try:
            obj, i = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        for rec in obj if isinstance(obj, list) else [obj]:
            if isinstance(rec, dict) and isinstance(rec.get("value"), dict):
                out.setdefault(rec.get("category", ""), set()).update(rec["value"])
    return out


def jump_table(data, func):
    """{case index: target} and the default target of a function's switch on its second argument
    (r1), in the forms LG's compilers made: ARM `addls pc, pc, r1, lsl #2` over a branch table,
    Thumb `tbb [pc, r1]` and `tbh [pc, r1, lsl #1]` (K8HP's), Thumb `ldr.w rX, [rY, r1, lsl #2]`
    over offsets; None if none."""
    from elftools.elf.elffile import ELFFile

    elf = ELFFile(io.BytesIO(data))
    sym = elf.get_section_by_name(".dynsym")
    s = next((x for x in sym.iter_symbols() if x.name == func), None) if sym else None
    if s is None:
        return None
    start = s["st_value"] & ~1

    def at(va, n):
        for seg in elf.iter_segments():
            if (
                seg["p_type"] == "PT_LOAD"
                and seg["p_vaddr"] <= va < seg["p_vaddr"] + seg["p_filesz"]
            ):
                off = seg["p_offset"] + va - seg["p_vaddr"]
                return data[off : off + n]
        return b""

    path = "/tmp/tv-expect-gen.elf"
    with open(path, "wb") as f:
        f.write(data)
    dis = subprocess.run(
        [
            OBJDUMP,
            "-d",
            f"--start-address={start:#x}",
            f"--stop-address={start + s['st_size']:#x}",
            path,
        ],
        capture_output=True,
        text=True,
    ).stdout
    os.unlink(path)
    lines = [
        (int(m.group(1), 16), m.group(2))
        for m in re.finditer(r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{4,8} ?)+\s+(.*)$", dis, re.M)
    ]
    n = default = None
    for i, (a, ins) in enumerate(lines):
        m = re.match(r"cmp\s+r1, #(\d+)", ins)
        if m:
            n = int(m.group(1))
            continue
        if n is None:
            continue
        m = re.match(r"bhi(?:\.[nw])?\s+([0-9a-f]+)", ins)
        if m:
            default = int(m.group(1), 16)
        if re.match(r"addls\s+pc, pc, r1, lsl #2", ins):

            def branch(va):
                w = int.from_bytes(at(va, 4), "little")
                off = ((w & 0xFFFFFF) ^ 0x800000) - 0x800000
                return va + 8 + 4 * off

            default = branch(a + 4)
            return {k: branch(a + 8 + 4 * k) for k in range(n + 1)}, default
        if re.match(r"tbb\s+\[pc, r1\]", ins):
            base = a + 4
            return {k: base + 2 * at(base + k, 1)[0] for k in range(n + 1)}, default
        if re.match(r"tbh\s+\[pc, r1, lsl #1\]", ins):
            base = a + 4
            return {
                k: base + 2 * int.from_bytes(at(base + 2 * k, 2), "little") for k in range(n + 1)
            }, default
        if re.match(r"ldr\.w\s+\w+, \[\w+, r1, lsl #2\]", ins):
            m = re.search(
                r"adr\s+\w+, ([0-9a-f]+)", " ".join(x for _, x in lines[max(0, i - 2) : i])
            )
            base = int(m.group(1), 16) if m else None
            if base is None:
                return None
            return {
                k: base + int.from_bytes(at(base + 4 * k, 4), "little", signed=True)
                for k in range(n + 1)
            }, default
    return None


def nyx_rows(fw, pak_order):
    """{check id: (present, source)} of nyx-cmd's OSInfo and DeviceInfo queries."""
    rows = {}
    for module, keys in (("OSInfo", tvsuite.NYX_OS_INFO), ("DeviceInfo", tvsuite.NYX_DEVICE_INFO)):
        # the query plugin, or (W22 and later builds with no nyxcmd directory) nyx-cmd itself,
        # which has the same module linked in
        plugin = fw.find(f"usr/lib/nyx/nyxcmd/libnyxcmdModule{module}.so") or fw.find(
            "usr/bin/nyx-cmd"
        )
        text = fw.read(*plugin) if plugin else b""
        # the module is nyx<M>Main.module (W22's builds with nyx-cmd linking it in: nyx<M>.module)
        mod = fw.find(f"usr/lib/nyx/modules/nyx{module}Main.module", pak_order) or fw.find(
            f"usr/lib/nyx/modules/nyx{module}.module", pak_order
        )
        mdata = fw.read(*mod) if mod else b""
        table = jump_table(mdata, "device_info_query") if module == "DeviceInfo" and mdata else None
        # the answer for a query type the module does not implement: the case of the battery's two
        # (nyx-cmd's DeviceInfo answers "Query not implemented" for such a type)
        nyi = table[0].get(0) if table and table[0].get(0) == table[0].get(1) else None
        for idx, key in enumerate(keys):
            cid = f"nyx.{module}.{key}"
            if key.encode() not in text:
                if module == "DeviceInfo" and key in (
                    "batt_ch",
                    "batt_rsp",
                    "last_reset_type",
                    "manufacture_date",
                    "msn",
                    "uptime",
                ):
                    continue  # never a query of nyx-cmd's
                if plugin:
                    rows[cid] = (False, f"{plugin[0]}:/{plugin[1]} has no query {key}")
                continue
            if not mod:
                rows[cid] = (True, f"{plugin[0]}:/{plugin[1]} (no nyx{module} module found)")
                continue
            src = f"{mod[0]}:/{mod[1]}"
            if nyi is not None and table[0].get(idx) == nyi:
                rows[cid] = (
                    False,
                    f"{src}: device_info_query's case NYX_DEVICE_INFO_{key.upper()} ({idx}) is "
                    f"that of BATT_CH and BATT_RSP (0, 1; a TV has no battery): not implemented",
                )
            elif (
                module == "DeviceInfo"
                and key == "bt_addr"
                and b"hcitool" in mdata
                and not any(
                    fw.find(p) for p in ("usr/bin/hcitool", "usr/sbin/hcitool", "bin/hcitool")
                )
            ):
                rows[cid] = (False, f"{src} runs hcitool, which the firmware does not have")
            else:
                rows[cid] = (True, src + (f" (case {idx})" if table else ""))
    return rows


def kadp_teardown(fw, pak_order):
    """The lines MStar KADP prints when a process ends, where its own .fini_array runs
    MsOS_MPool_Close (which closes the /dev/semutex fd) before MDrv_MMIO_Close, whose take of
    _MMIO_Mutex then fails in userspace and is printed (W16R): (lines, source), or None. Lines
    and order from the library's code: .fini_array (run last to first), the calls of each entry,
    MDrv_MMIO_Close's puts/printf and their constant arguments, MDrv_MMIO_Init's mutex name, and
    MsOS_ObtainMutex's and MsOS_ReleaseMutex's "Mutex Name: %s"."""
    from elftools.elf.elffile import ELFFile

    loc = None
    for pak in pak_order + [p for p in fw.paks if p not in pak_order]:
        cands = [
            f
            for f, t in fw.files(pak).items()
            if t is None and re.search(r"/libkadaptor\.so[.0-9]*$", f)
        ]
        if cands:
            loc = (pak, sorted(cands)[0])
            break
    if not loc:
        return None
    code = Code(fw.read(*loc))
    close, init, mpool = (
        code.symbol(n) for n in ("MDrv_MMIO_Close", "MDrv_MMIO_Init", "MsOS_MPool_Close")
    )
    if not (close and init and mpool):
        return None
    sec = ELFFile(io.BytesIO(code.data)).get_section_by_name(".fini_array")
    if sec is None:
        return None
    entries = [int.from_bytes(sec.data()[i : i + 4], "little") for i in range(0, sec.data_size, 4)]
    first, starts = {}, sorted({e & ~1 for e in entries})
    for i, e in enumerate(entries):
        end = next((x for x in starts if x > (e & ~1)), (e & ~1) + 0x20)
        for _, fn, _ in code.calls(e & ~1, min(end, (e & ~1) + 0x20))[:1]:
            first.setdefault(fn, i)
    if not (
        "MsOS_MPool_Close" in first
        and "MDrv_MMIO_Close" in first
        and first["MsOS_MPool_Close"] > first["MDrv_MMIO_Close"]
    ):
        return None
    lines = []
    for _, fn, regs in code.calls(close[0], close[0] + close[1]):
        r = {k: (code.cstr(v) if isinstance(v, int) and v > 0xFFFF else v) for k, v in regs.items()}
        if fn == "puts" and isinstance(r.get("r0"), str):
            lines.append(r["r0"])
        elif fn == "printf" and isinstance(r.get("r0"), str) and "Mutex taking timeout" in r["r0"]:
            try:
                lines.append(r["r0"] % (r["r1"], r["r2"], r["r3"]))
            except (TypeError, KeyError):
                return None
    name = next(
        (
            code.cstr(regs["r1"])
            for _, fn, regs in code.calls(init[0], init[0] + init[1])
            if fn == "MsOS_CreateMutex" and isinstance(regs.get("r1"), int)
        ),
        None,
    )
    if (
        not any("Mutex taking timeout" in x for x in lines)
        or not name
        or b"Mutex Name: %s" not in code.data
    ):
        return None
    lines = [x.strip() for x in lines] + [f"Mutex Name: {name}"]
    order = ", ".join(
        f"{i}: {fn}"
        for fn, i in sorted(first.items(), key=lambda x: -x[1])
        if fn in ("MsOS_MPool_Close", "MDrv_MMIO_Close")
    )
    return lines, (
        f"{loc[0]}:/{loc[1]}: .fini_array runs ({order}) MsOS_MPool_Close, which closes the "
        f"/dev/semutex fd, before MDrv_MMIO_Close ({close[0]:#x}), whose take of {name} then fails "
        f"in userspace and is printed: the firmware's own, at every KADP process's exit"
    )


def kadp_init(fw, pak_order):
    """([kinds of init text the firmware's libraries print (tvsuite.KADP_INIT) on their own], source)
    of the firmware, or None: a kind is there when every library it names has all its strings. Every
    process that loads them prints the lines on stdout, nyx-cmd's around its value."""
    found = {}  # kind: [(pak, file, strings)]
    for kind, (libs, _) in tvsuite.KADP_INIT.items():
        for name, strs in libs:
            for pak in pak_order + [p for p in fw.paks if p not in pak_order]:
                hit = None
                for f, t in sorted(fw.files(pak).items()):
                    if t is None and re.search(rf"/{name}$", f):
                        data = fw.read(pak, f)
                        if all(x in data for x in strs):
                            hit = (pak, f, strs)
                            break
                if hit:
                    found.setdefault(kind, []).append(hit)
                    break
    kinds = [k for k in tvsuite.KADP_INIT if len(found.get(k, ())) == len(tvsuite.KADP_INIT[k][0])]
    if not kinds:
        return None

    def said(strs):
        return " and ".join(repr(x.decode().strip()) for x in strs)

    has = "; ".join(
        f"{found[k][0][0]}:/{found[k][0][1]} has {k}: {said(found[k][0][2])}"
        if len(found[k]) == 1
        else f"{k}: " + " and ".join(f"{pak}:/{f} has {said(strs)}" for pak, f, strs in found[k])
        for k in kinds
    )
    return kinds, (
        f"{has}: its statically linked KADP init prints those lines on stdout in every process, "
        "nyx-cmd's around its value"
    )


TEE_DEV = b"/dev/tee"  # OP-TEE's client devices, /dev/tee%zu and /dev/teepriv%zu
# tee-supplicant's TAs, <uuid>.ta: Realtek's firmware keeps them in usr/lib, MStar's in lib
TA_DIRS = ("usr/lib/optee_armtz", "lib/optee_armtz")
TEE_INIT = "optee-init.sh"  # the firmware's own start of its TEE (MStar's: chmod /dev/tee0, tee-supplicant)
EXEC_DIRS = ("bin/", "sbin/", "lib/", "usr/bin/", "usr/sbin/", "usr/lib/", "usr/libexec/", "bsp/")


def tee_init_of(fw, pak_order):
    """["<pak>:/<path>"] of the firmware's own TEE start scripts (TEE_INIT) that open /dev/tee0: the
    firmware expects its kernel to make the node."""
    import tempfile

    found = []
    for pak in pak_order:
        files = [f for f in fw.files(pak) if os.path.basename(f) == TEE_INIT]
        if not files:
            continue
        with tempfile.TemporaryDirectory() as d:
            lst = os.path.join(d, "list")
            with open(lst, "wb") as f:
                f.write(b"".join(os.fsencode(x) + b"\n" for x in files))
            subprocess.run(
                [
                    "unsquashfs",
                    "-q",
                    "-n",
                    "-f",
                    "-d",
                    os.path.join(d, "x"),
                    "-o",
                    str(fw.source(pak)[1]),
                    "-ef",
                    lst,
                    fw.source(pak)[0],
                ],
                capture_output=True,
            )
            for f in files:
                try:
                    with open(os.path.join(d, "x", f), "rb") as h:
                        if b"/dev/tee0" in h.read():
                            found.append(f"{pak}:/{f}")
                except OSError:
                    continue
    return found


def tee_of(fw, pak_order, target):
    """The TEE's clients in the firmware (the tee step): every ELF file of the paks in pak_order under
    EXEC_DIRS whose bytes name /dev/tee (libteec's probe of /dev/tee%zu, tee-supplicant's
    /dev/teepriv%zu), and the TAs tee-supplicant would load (TA_DIRS' <uuid>.ta). None found is the
    evidence for the step's SKIP."""
    import tempfile

    clients, tas, scanned = [], [], 0
    for pak in pak_order:
        files = [f for f, t in fw.files(pak).items() if t is None and f.startswith(EXEC_DIRS)]
        tas += [
            os.path.basename(f)[:-3]
            for f in files
            if f.startswith(tuple(d + "/" for d in TA_DIRS)) and f.endswith(".ta")
        ]
        if not files:
            continue
        with tempfile.TemporaryDirectory() as d:
            lst = os.path.join(d, "list")
            with open(lst, "wb") as f:
                f.write(b"".join(os.fsencode(x) + b"\n" for x in files))
            subprocess.run(
                [
                    "unsquashfs",
                    "-q",
                    "-n",
                    "-f",
                    "-d",
                    os.path.join(d, "x"),
                    "-o",
                    str(fw.source(pak)[1]),
                    "-ef",
                    lst,
                    fw.source(pak)[0],
                ],
                capture_output=True,
            )
            for f in files:
                try:
                    with open(os.path.join(d, "x", f), "rb") as h:
                        data = h.read()
                except OSError:
                    continue
                if data[:4] != b"\x7fELF":
                    continue
                scanned += 1
                if TEE_DEV in data:
                    clients.append(f"{pak}:/{f}")
    where = ", ".join(pak_order)
    src = (
        f"ELF files naming {TEE_DEV.decode()}: {', '.join(clients)}"
        if clients
        else f"no TEE client: none of the {scanned} ELF files under {', '.join(EXEC_DIRS)} of {where} names "
        f"{TEE_DEV.decode()}"
    )
    # whether the VM is expected to have the node, and TAs behind it: the chip's module with tee=1
    # (rtk.ko's stand-in TAs), else lgemu.ko's tee=1 with none where the rootfs has OP-TEE's client
    # (targets.tee_device, the launcher's rule)
    module = targets.tee_module(targets.by_name(target))
    bare = not module and targets.TEE_CLIENT in fw.files("rootfs.pak")
    init = tee_init_of(fw, pak_order)
    if module:
        node = f"{module}.ko makes /dev/tee0 (tee=1 in the chip's guest/targets/soc row)"
    elif bare:
        node = (
            f"lgemu.ko makes /dev/tee0 with no TA (tee=1: the rootfs has /{targets.TEE_CLIENT} and "
            "no module of the chip's guest/targets/soc row has tee=1)"
        )
    else:
        node = "no module of the chip's guest/targets/soc row has tee=1, so the VM has no /dev/tee0"
    if init:
        node += f"; the firmware's own {', '.join(init)} opens /dev/tee0"
    # the TAs a chip module stands in for behind the bare device open there: not judged as absent
    standin = targets.standin_tas(targets.by_name(target)) if bare else []
    if standin:
        node += f"; the chip's module stands in for {', '.join(standin)}"
    row = dict(
        clients=clients,
        tas=sorted(set(tas) - set(standin)),
        source=src,
        node=bool(module or bare),
        node_source=node,
    )
    if bare:
        row["node_tas"] = False
    return row


AUDIO_METHODS = ("getVolume", "setMuted", "volumeUp", "volumeDown")
# Chromium's libcbe.so: in usr/lib, from webOS 27 (spacebuns) in the com.palm.webruntime package
CBE = ("usr/lib/libcbe.so", "usr/palm/services/com.palm.webruntime/lib/libcbe.so")
WEB_ENGINES = CBE + ("usr/lib/libQt5WebKit.so.5",)
WEBAUDIO = b"AudioContext"


def audio_of(fw, provs, tvpak):
    """The audio step's row: the Audio API (com.webos.audio's getVolume, setMuted, volumeUp and
    volumeDown, registered or named by its executables), the native player it plays through
    (usr/bin/paplay, PulseAudio's), and WebAudio in the web engine (its library names
    AudioContext). Absent ones are cited."""
    svc = tvsuite.AUDIO_SERVICE.split("//", 1)[1]
    locs, src = provider(fw, provs, svc, tvpak)
    if not locs:
        api = dict(present=False, source=src)
    else:
        bins = list(dict((b[0], b) for pak, path in locs for b in binaries(fw, pak, path)).values())
        reach = registered(fw, bins, svc, src)
        missing = [
            m
            for m in AUDIO_METHODS
            if not (reach and m in reach[1].get("/", set())) and not has_string(bins, m)
        ]
        player = fw.find("usr/bin/paplay")
        if missing:
            api = dict(present=False, source=f"{svc}: no {', '.join(missing)} in {labels(bins)}")
        elif not player:
            api = dict(
                present=False, source="no usr/bin/paplay (PulseAudio's player) in the firmware"
            )
        else:
            api = dict(
                present=True,
                source=f"{svc} by {src}; {', '.join(AUDIO_METHODS)} "
                + (f"in the / table {reach[2]} registers" if reach else f"in {labels(bins)}")
                + f"; player {player[0]}:/{player[1]}",
            )
    engine = next((fw.find(e) for e in WEB_ENGINES if fw.find(e)), None)
    if not engine:
        web = dict(present=False, source=f"no web engine ({', '.join(WEB_ENGINES)})")
    elif WEBAUDIO in fw.read(*engine):
        web = dict(present=True, source=f"{engine[0]}:/{engine[1]} names {WEBAUDIO.decode()}")
        web.update(webaudio_level(fw, engine))
    else:
        web = dict(
            present=False, source=f"{engine[0]}:/{engine[1]} does not name {WEBAUDIO.decode()}"
        )
    # the read-back: getVolume of the Audio API, or, where audiod has a master category (webOS 5
    # on: its root getVolume answers the scenario's volume, without the mute), master/getVolume
    perms = "usr/share/luna-service2/api-permissions.d/com.webos.service.audio.api.json"
    loc = fw.find(perms)
    master = bool(loc) and b"master/getVolume" in fw.read(*loc)
    readback = dict(
        uri=tvsuite.AUDIO_MASTER if master else tvsuite.AUDIO_SERVICE + "/getVolume",
        source=(
            f"rootfs.pak:/{perms} lists master/getVolume"
            if master
            else f"no master/getVolume in {'rootfs.pak:/' + perms if loc else 'the firmware (no ' + perms + ')'}"
        ),
    )
    return dict(
        service=tvsuite.AUDIO_SERVICE,
        api=api,
        webaudio=web,
        readback=readback,
        alsa_hw=alsa_of(fw),
    )


ASOUND_CONF = "etc/asound.conf"
# Chromium 68 and 79's alsa_output.cc strings: its default device (kDefaultDevice) is the string
# just before this one; W20L's is "default", W21P's LG's "feedback"
ALSA_OUTPUT_ANCHOR = b"\0Failed querying delay: "
PALM_POLICY = "usr/lib/pulse-*/modules/module-palm-policy.so"
# audiod's policy volume of a PulseAudio virtual sink (0..100, the row of palm-policy's dB table),
# sent at its start ("volume command received, sink is N, requested volume is L"): compiled into
# audiod, not located in it; read from W20L's and W21P's boot logs (pfeedback 80, pdefaultapp 100)
# and matched by a webOS 6 set's WebAudio sink-input on pfeedback (48063, -8.08 dB)
POLICY_LEVEL = {"pfeedback": 80}


def palm_policy_db(fw, level):
    """(dB, source) of palm-policy's level: its table of 101 floats (level 0, -200 = mute, to 100,
    0 dB), or None where the firmware has no such module or table."""
    import struct

    for pak in fw.paks:
        for path in fw.glob(PALM_POLICY, pak):
            data = fw.read(pak, path)
            i = data.find(struct.pack("<f", -200.0))
            while i >= 0:
                t = struct.unpack_from("<101f", data, i) if i + 404 <= len(data) else ()
                if t and t[100] == 0.0 and all(a < b for a, b in zip(t, t[1:])):
                    return round(
                        t[level], 2
                    ), f"{pak}:/{path} dB table at file offset {i:#x}, level {level}"
                i = data.find(struct.pack("<f", -200.0), i + 1)
    return None


def webaudio_level(fw, engine):
    """The WebAudio stream's level against paplay's (pcm_output, 0 dB): the ALSA device the
    engine's ALSA output opens by default (LG's asound.conf's pulse device for it), at audiod's policy
    level of that sink in palm-policy's table; 0 dB where the engine opens ALSA's default."""
    data = fw.read(*engine)
    i = data.find(ALSA_OUTPUT_ANCHOR)
    dev = None
    if i > 0:
        j = i
        while j > 0 and data[j - 1 : j] == b"\0":
            j -= 1
        k = data.rfind(b"\0", 0, j) + 1
        if data[k:j] in (b"default", b"feedback"):
            dev = data[k:j].decode()
    if dev in (None, "default"):
        why = (
            f"{engine[0]}:/{engine[1]}'s ALSA output opens default"
            if dev
            else f"{engine[0]}:/{engine[1]} names no LG device for its ALSA output"
        )
        return dict(level_db=0.0, level_source=f"{why} (pdefaultapp, at 0 dB as pcm_output)")
    loc = fw.find(ASOUND_CONF)
    text = fw.read(*loc).decode("latin-1") if loc else ""
    m = re.search(r"^\s*pcm\.%s\s*\{([^}]*)\}" % re.escape(dev), text, re.M)
    sink = m and re.search(r"^\s*device\s+(\S+)", m.group(1), re.M)
    sink = sink and sink.group(1)
    level = POLICY_LEVEL.get(sink, 100)
    db = palm_policy_db(fw, level)
    if not sink or not db:
        return dict(
            level_db=0.0,
            level_source=f"{engine[0]}:/{engine[1]}'s ALSA output opens {dev}, "
            f"but {'no pulse device for it in ' + ASOUND_CONF if not sink else 'no palm-policy table'}",
        )
    return dict(
        level_db=db[0],
        level_source=f"{engine[0]}:/{engine[1]}'s ALSA output opens {dev}; "
        f"{loc[0]}:/{ASOUND_CONF}: pcm.{dev} is pulse {sink}; audiod's policy "
        f"level of {sink} {level}: {db[0]:+.2f} dB ({db[1]})",
    )


SYSTEM_PA = "etc/pulse/system.pa"


def alsa_of(fw):
    """The audio step's ALSA row: aplay (alsa-utils') to the PCM of PulseAudio's pcm_output
    (system.pa's module-alsa-sink device=hw:C,D), an absent one cited."""
    player = fw.find("usr/bin/aplay")
    if not player:
        return dict(present=False, source="no usr/bin/aplay (alsa-utils' player) in the firmware")
    who = f"player {player[0]}:/{player[1]}"
    loc = fw.find(SYSTEM_PA)
    text = fw.read(*loc).decode("latin-1") if loc else ""
    hw = None
    for line in text.splitlines():
        if re.match(r"\s*load-module\s+module-alsa-sink\b", line) and re.search(
            r"\bsink_name=pcm_output\b", line
        ):
            d = re.search(r"\bdevice=(hw:\d+,\d+)\b", line)
            hw = d and d.group(1)
            break
    if not hw:
        alsa_hw = dict(
            present=False,
            source=(
                f"{loc[0]}:/{SYSTEM_PA} loads no module-alsa-sink pcm_output on a hw:C,D"
                if loc
                else f"no {SYSTEM_PA}"
            ),
        )
    else:
        alsa_hw = dict(
            present=True,
            device=hw,
            source=f"{loc[0]}:/{SYSTEM_PA}: pcm_output is module-alsa-sink device={hw}; {who}",
        )
    return alsa_hw


# The web step (tvsuite.WEB_CASES): what the firmware's media stack claims for each codec,
# from the elements the stock pipeline builds: gst-omx's codec sections in /etc/xdg/gstomx.conf (MStar, Realtek), else LG's decoder
# bin's sink pad caps (vdecsink on h13/m14, omx_lxvideodec on m16p, lxvideodec on o22) and its
# audio decoder's (adecsink, audio_dec, lgaudiodec on o22, lxaudiodec on o20n and e60n); where umediaserver has a codec
# capability table, it must list the codec too. From webOS 23 on (release 8), Realtek's sections carry the
# decoder instance (omxh264dec1); MediaTek's (W15L) carry the vendor after "omx" (omxmtkh264dec,
# omxmtkaacdec: VENDOR_SECTION). AV1 is keyed by the host's decoder for it, libdav1d.
GSTOMX_CONF = "etc/xdg/gstomx.conf"
CODEC_JSON = "etc/umediaserver/device_codec_capability_config.json"
LG_VIDEO_DEC = (
    "mnt/lg/res/lglib/gstreamer-1.0/libgstlxvdecbin-1.0.so",
    "usr/lib/gstreamer-1.0/libgstlxvdecbin-1.0.so",
    "usr/lib/gstreamer-1.0/libgstlxvideodec-1.0.so",
    "usr/lib/gstreamer-1.0/libgstlxvideodec.so",
    # W15H: omx_lxvideodec in LG's gst-omx plugin, beside omx_lxvideosink (no gstomx.conf)
    "usr/lib/gstreamer-1.0/libgstomx-1.0.so",
)
LG_AUDIO_DEC = (
    "mnt/lg/res/lglib/gstreamer-1.0/libgstadecsink-1.0.so",
    "usr/lib/gstreamer-1.0/libgstadecsink-1.0.so",
    "usr/lib/gstreamer-1.0/libgstaudiodec-1.0.so",
    "usr/lib/gstreamer-1.0/libgstlgaudiodec.so",
    "usr/lib/gstreamer-1.0/libgstlxaudiodec.so",
)
# The stock media plugin files ([media_files], media_files_of): the vendor's hardware decoders and
# sinks in the GStreamer plugin directories of the rootfs (LG_VIDEO_DEC's and LG_AUDIO_DEC's
# directories), by name: LG's LX elements under each generation's names (W18H's _new audio plugins
# too), the vendors' gst-omx (LG's on H15, MStar's, Realtek's, MediaTek's), MStar's and Realtek's
# sinks, Realtek's scaler, MediaTek's audio decoder bin. LG's other hardware plugins (MJPEG
# decoder, encoder, tiled2linear, Realtek's rvdec and rvsink) are not here: gstcool.conf neither
# ranks them nor makes them a default sink.
GST_PLUGIN_DIRS = ("usr/lib/gstreamer-1.0", "mnt/lg/res/lglib/gstreamer-1.0")
MEDIA_PLUGIN = re.compile(
    r"libgst(lxvdecbin|adecsink|lxvideodec|lxvideosink|audiodec|audiosink|lgaudiodec|lgaudiosink"
    r"|lxaudiodec|lxaudiosink|omx|mvsink|masink|dvo|directvo|rtkalsa|rvscale|mtkaudiodecodebin)"
    r"(_new)?(-1\.0)?\.so"
)
# LG's GStreamer reads etc/gst/gstcool.conf: [rank] overrides element ranks, [default_sink] names
# the video and audio sinks its players build
GSTCOOL_CONF = "etc/gst/gstcool.conf"
# codec: (gst-omx sections, the caps media type in LG's pad template, umediaserver's names)
WEB_CODECS = {
    "h264": (("omxh264dec",), b"video/x-h264", ("H.264",)),
    "hevc": (("omxhevcdec", "omxh265dec"), b"video/x-h265", ("HEVC", "H.265")),
    "vp9": (("omxvp9dec",), b"video/x-vp9", ("VP9",)),
    "mpeg2video": (("omxmpeg2videodec", "omxmpegvideodec"), b"video/mpeg", ("MPEG2",)),
    "aac": (("omxaacdec",), b"audio/mpeg", ("AAC",)),
    "libdav1d": (("omxav1dec",), b"video/x-av1", ("AV1",)),
    "opus": (("omxopusdec",), b"audio/x-opus", ("OPUS", "Opus")),
    "mp3float": (("omxmp3dec",), b"audio/mpeg", ("MPEG", "MP3")),
}
AUDIO_CODECS = {"aac", "opus", "mp3float"}
# a gst-omx section of WEB_CODECS's name n: "omx", MediaTek's "mtk" or nothing, the rest of n, an
# instance number or nothing
VENDOR_SECTION = r"omx(?:mtk)?{}\d*"


def omx_section(name):
    """The pattern of gstomx.conf sections for the gst-omx factory name ("omxh264dec")."""
    return VENDOR_SECTION.format(re.escape(name[3:]))


DEMUX = {
    "file.h264": "libgstisomp4.so",
    "file.hevc": "libgstisomp4.so",
    "file.vp9": "libgstmatroska.so",
    "file.mpeg2": "libgstmpegtsdemux.so",
    "file.vp9-opus": "libgstmatroska.so",
    "file.av1": "libgstmatroska.so",
    "file.mp3": "libgstaudioparsers.so",  # mpegaudioparse
}


def codec_claims(fw):
    """{codec: (claimed, source)} of WEB_CODECS from the firmware's decoder elements and
    umediaserver's capability table."""
    out = {}
    conf = fw.find(GSTOMX_CONF)
    sections = (
        set(re.findall(r"^\[(\S+)\]", fw.read(*conf).decode("latin-1"), re.M)) if conf else set()
    )
    loc = fw.find(CODEC_JSON)
    names = None
    if loc:
        try:
            d = json.loads(fw.read(*loc))
            names = {c.get("name") for k in ("videoCodecs", "audioCodecs") for c in d.get(k) or []}
        except ValueError:
            names = None
    for codec, (secs, caps, json_names) in WEB_CODECS.items():
        audio = codec in AUDIO_CODECS
        if conf:
            hit = sorted(x for x in sections if any(re.fullmatch(omx_section(n), x) for n in secs))
            ok, src = (
                bool(hit),
                (
                    f"{conf[0]}:/{GSTOMX_CONF} [{hit[0]}]"
                    if hit
                    else f"no [{'] or ['.join(secs)}] in {conf[0]}:/{GSTOMX_CONF}"
                ),
            )
        else:
            lib = next(
                (fw.find(x) for x in (LG_AUDIO_DEC if audio else LG_VIDEO_DEC) if fw.find(x)), None
            )
            if not lib:
                ok, src = (
                    False,
                    "no decoder element (gstomx.conf, "
                    + ", ".join(LG_AUDIO_DEC if audio else LG_VIDEO_DEC)
                    + ")",
                )
            else:
                data = fw.read(*lib)
                # the pad template's media types: ";"-separated, ", field" after the type
                i = data.find(caps + b";")
                i = i if i >= 0 else data.find(caps + b",")
                ok = i >= 0
                src = (
                    f"{lib[0]}:/{lib[1]} pad caps name {caps.decode()} at {i:#x}"
                    if ok
                    else f"{lib[0]}:/{lib[1]}: no {caps.decode()} in its pad caps"
                )
        if ok and names is not None:
            hit = [n for n in json_names if n in names]
            ok = bool(hit)
            src += (
                f"; {loc[0]}:/{CODEC_JSON} lists {hit[0]}"
                if hit
                else f"; but {loc[0]}:/{CODEC_JSON} lists no {' or '.join(json_names)}"
            )
        out[codec] = (ok, src)
    return out


def gstcool_of(text):
    """({element: rank} of [rank], {kind: element} of [default_sink]) of a gstcool.conf's text."""
    import configparser

    cp = configparser.ConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    cp.read_string(text)
    ranks = {}
    for k, v in cp.items("rank") if cp.has_section("rank") else ():
        try:
            ranks[k] = int(v)
        except ValueError:
            pass
    sinks = dict(cp.items("default_sink")) if cp.has_section("default_sink") else {}
    return ranks, sinks


def media_files_of(fw):
    """The [media_files] table: the stock media plugin files (MEDIA_PLUGIN) of the rootfs's plugin
    directories (stock: each with the decoders and sinks gstcool.conf ranks (ranks, as it ranks
    them) and the default sinks (sinks) whose names are strings of the file), gstcool.conf's default
    sinks, a default sink no stock media file names (unplaced), and the elements the players pick
    (picks): the default sinks, the video and audio decoder gstomx.conf has for H.264 and AAC where
    there is one (in the stock gst-omx file), else the decoder gstcool.conf ranks highest that a
    stock file names (an AAC one before a generic one). tests/unit/regress/test_media_files.py
    compares the stock files with the soc layer's (tests/regress/lib/mediafiles.py); the checklist's
    media item looks at them in the guest."""
    files = fw.files("rootfs.pak")
    stock = sorted(
        p
        for p in files
        if os.path.dirname(p) in GST_PLUGIN_DIRS and MEDIA_PLUGIN.fullmatch(os.path.basename(p))
    )
    # WT1H's, WT1M's and W15M's libgstomx-1.0.so holds the OMX elements libgstlxvdecbin-1.0.so's bin
    # builds inside it (omx_lxvideodec, omx_lxvideosink: the bin's strings); the vdecsink stand-in
    # replaces the bin, and their audio, LGNC and HTML media pass with the gst-omx file stock
    stock = [
        p
        for p in stock
        if not (
            os.path.basename(p) == "libgstomx-1.0.so"
            and os.path.join(os.path.dirname(p), "libgstlxvdecbin-1.0.so") in files
        )
    ]
    out = {"stock": []}
    conf = fw.find(GSTCOOL_CONF, ["rootfs.pak"])
    ranks, sinks = gstcool_of(fw.read(*conf).decode("latin-1")) if conf else ({}, {})
    ranks = {k: v for k, v in ranks.items() if re.search(r"(dec|sink)$", k)}
    if conf:
        out["gstcool"] = f"{conf[0]}:/{GSTCOOL_CONF}"
        out["default_sink"] = sinks or None
    held = {}
    # gst-omx registers a factory per gstomx.conf section: those it names whether or not the plugin
    # has the name as a string (W15L's omxmtkaudiosink is not one)
    omx = fw.find(GSTOMX_CONF, ["rootfs.pak"])
    sections = re.findall(r"^\[(\S+)\]", fw.read(*omx).decode("latin-1"), re.M) if omx else []
    for p in stock:
        loc = fw.find(p, ["rootfs.pak"])
        data = fw.read(*loc) if loc else b""
        gstomx = re.fullmatch(r"libgstomx(-1\.0)?\.so", os.path.basename(p))
        names = [
            e
            for e in sorted(set(ranks) | set(sinks.values()))
            if b"\0" + e.encode() + b"\0" in data or (gstomx and e in sections)
        ]
        for e in names:
            held.setdefault(e, []).append(p)
        out["stock"].append(
            dict(
                path=p,
                ranks={e: ranks[e] for e in names if e in ranks} or None,
                sinks=[e for e in names if e in sinks.values()] or None,
            )
        )
    out["unplaced"] = sorted(set(sinks.values()) - set(held)) or None
    picks = {f"{k}_sink": v for k, v in sinks.items() if k in ("video", "audio")}
    omx_file = next(
        (p for p in stock if re.fullmatch(r"libgstomx(-1\.0)?\.so", os.path.basename(p))), None
    )
    for kind, pattern, generic in (
        ("video_dec", omx_section("omxh264dec"), r"\w*videodec"),
        ("audio_dec", omx_section("omxaacdec"), r"aac_audiodec|audio_?dec"),
    ):
        hit = next((s for s in sections if re.fullmatch(pattern, s)), None) if omx_file else None
        if hit is None:
            ranked = [e for e in held if e in ranks and ranks[e] > 0 and re.fullmatch(generic, e)]
            # the highest rank; at a tie the codec's own decoder (aac_audiodec) before audio_dec
            ranked.sort(key=lambda e: (-ranks[e], not e.startswith("aac"), e))
            hit = ranked[0] if ranked else None
        if hit:
            picks[kind] = hit
    out["picks"] = picks or None
    return out


# MSE in the web engine (WEB_ENGINES): its JavaScript API (Chromium's and W15M's MediaSource,
# WT1H's prefixed WebKitMediaSource; addSourceBuffer either way), and for each source buffer
# (MSE_BUFFERS: the MIME type and codec string tests/regress/video/make-clips.sh --web gives the
# page) whether the engine takes it. Chromium (CBE) decides that in media::StreamParserFactory: its
# table of SupportedTypeInfo {type, parser factory, CodecInfo list}, each CodecInfo's first member
# the codec pattern base::MatchPattern compares the codec string with; a type it does not list
# (webOS 4.5 has no audio/webm) or a codec none of its patterns matches is refused by
# isTypeSupported and addSourceBuffer (mse_parsers); so is AV1 where the engine has it only for an
# app that opts in (av1_opt_in). QtWebKit has no such table: there the
# container's MIME type and the codec's name (MSE_STRINGS) must be strings of the engine, and the
# AAC buffers are not looked up (every engine with MSE takes audio/mp4 AAC).
MSE_API = (b"addSourceBuffer",)
MSE_BUFFERS = {
    "mse.h264": (("video/mp4", "avc1.4d401f"), ("audio/mp4", "mp4a.40.2")),
    "mse.hevc": (("video/mp4", "hvc1.1.6.L93.B0"), ("audio/mp4", "mp4a.40.2")),
    "mse.vp9": (("video/webm", "vp9"),),
    "mse.vp9-opus": (("video/webm", "vp9"), ("audio/webm", "opus")),
    "mse.av1": (("video/webm", "av01.0.04M.08"), ("audio/webm", "opus")),
}
MSE_STRINGS = {
    "avc1.4d401f": (b"avc1",),
    "hvc1.1.6.L93.B0": (b"hvc1", b"hev1"),
    "vp9": (b"vp09", b"vp9"),
    "opus": (b"opus",),
    "av01.0.04M.08": (b"av01",),
}


def mse_parsers(data):
    """{MIME type: [codec pattern (None: the type's implied codec)]} of the audio/ and video/ mp4
    and webm entries of Chromium's StreamParserFactory table in an engine binary, None where it has
    none. An entry is a pointer to the type's string, then one into code (the parser factory) and
    one to a null-terminated list of CodecInfo pointers, each CodecInfo's first word its pattern;
    from webOS 24 (Chromium 120) the type is a string view (its length after the pointer) and the
    list a span (its count after the pointer, no null)."""
    from elftools.elf.elffile import ELFFile

    try:
        segs = [
            (g["p_vaddr"], g["p_offset"], g["p_filesz"], g["p_flags"])
            for g in ELFFile(io.BytesIO(data)).iter_segments()
            if g["p_type"] == "PT_LOAD"
        ]
    except Exception:
        return None
    code = Code(data)

    def va_of(off):
        return next((v + off - o for v, o, n, _ in segs if o <= off < o + n), None)

    def in_code(va):
        return any(v <= (va & ~1) < v + n for v, _, n, f in segs if f & 1)

    def codecs(at, count=None):
        out = []
        for i in range(count or 64):
            info = code.word(at + 4 * i)
            if info is None:
                return None
            if info == 0 and count is None:
                return out or None
            pattern = code.word(info)
            name = code.cstr(pattern) if pattern else None
            if pattern is None or (pattern and not re.fullmatch(r"[\w.*?-]+", name or "")):
                return None
            out.append(name)
        return out if count else None

    table = {}
    for m in re.finditer(rb"(?<=\0)(?:audio|video)/(?:mp4|webm)(?=\0)", data):
        va = va_of(m.start())
        if va is None:
            continue
        for r in re.finditer(re.escape(va.to_bytes(4, "little")), data):
            at = va_of(r.start()) if r.start() % 4 == 0 else None
            if at is None:
                continue
            view = code.word(at + 4) == len(m.group())  # {pointer, length}
            if view:
                at += 4
                count = code.word(at + 12)
                if not count or count > 64:
                    continue
            if not in_code(code.word(at + 4) or 0):
                continue
            c = codecs(code.word(at + 8) or 0, count if view else None)
            if c is not None:
                table.setdefault(m.group().decode(), c)
    return table or None


# AV1 behind LG's MediaExtension (WebAppMgr hands the renderer appinfo.json's "mediaExtension";
# its parser takes "mse": {"enableAV1": ...}). In webOS 5 (Chromium 68) the switch it sets is a
# flag in .bss, so 0, that mime_util's av01 parsing and the stream parser's AV1 entry both test
# first: AV1 is refused (canPlayType "", isTypeSupported false) unless the app opts in. The
# parser logs it as AV1_OPT_IN. From webOS 6 the switch is MediaPlatformPrefs's
# is_av1_decoder_enabled_ (logged as AV1_PREF), which its constructor sets: on unless an app
# turns it off. tests/regress/tvapp (TVAPP_INFO) sets no mediaExtension.
AV1_OPT_IN = b"mse_enable_av1=%d"
AV1_PREF = b" : is_av1_decoder_enabled_="
TVAPP_INFO = os.path.join(HERE, "tvapp", "appinfo.json")


def av1_opt_in(data):
    """None, or why a page of the test app gets no AV1 from the engine (data): the engine has
    webOS 5's opt-in AV1 switch and the test app does not opt in."""
    if AV1_OPT_IN not in data or AV1_PREF in data:
        return None
    with open(TVAPP_INFO) as f:
        ext = json.load(f).get("mediaExtension") or {}
    if (ext.get("mse") or {}).get("enableAV1"):
        return None
    return (
        "AV1 only for an app that opts in (LG MediaExtension mse.enableAV1, logged as "
        f"{AV1_OPT_IN.decode()}; off by default), and {os.path.relpath(TVAPP_INFO, TOP)} does not"
    )


def mse_of(fw):
    """{case: (claimed, source)} of the MSE cases: the engine names the MSE API and takes each
    source buffer's type and codec (Chromium: mse_parsers; QtWebKit: names the type and codec)."""
    engine = next((fw.find(e) for e in WEB_ENGINES if fw.find(e)), None)
    if not engine:
        return {c: (False, f"no web engine ({', '.join(WEB_ENGINES)})") for c in MSE_BUFFERS}
    data = fw.read(*engine)
    who = f"{engine[0]}:/{engine[1]}"
    api = next((x for x in (b"WebKitMediaSource", b"MediaSource") if x in data), None)
    if not api or not all(x in data for x in MSE_API):
        why = f"{who} names no MSE API (MediaSource and addSourceBuffer)"
        return {c: (False, why) for c in MSE_BUFFERS}
    parsers = None
    if engine[1] in CBE:
        parsers = mse_parsers(data)
        if parsers is None:
            raise SystemExit(f"{who}: no media::StreamParserFactory table found (mse_parsers)")
    av1_off = av1_opt_in(data)
    out = {}
    for case, buffers in MSE_BUFFERS.items():
        found, why = [api.decode()], None
        for mime, codec in buffers:
            if parsers is not None:
                patterns = parsers.get(mime)
                hit = next((p for p in patterns or () if p and fnmatch.fnmatchcase(codec, p)), None)
                if patterns is None:
                    why = f"{who}: its MSE stream parsers (StreamParserFactory) take no {mime}"
                elif not hit:
                    why = (
                        f"{who}: its MSE stream parser for {mime} takes no {codec} "
                        f"(only {', '.join(p for p in patterns if p)})"
                    )
                elif codec.startswith("av01") and av1_off:
                    why = f"{who}: {av1_off}"
                else:
                    found.append(f"{mime} {codec} ({hit})")
            elif mime != "audio/mp4":
                strings = MSE_STRINGS[codec]
                hit = next((c for c in strings if c in data), None)
                if mime.encode() not in data:
                    why = f"{who} names no {mime}"
                elif not hit:
                    why = f"{who} names no {' or '.join(c.decode() for c in strings)} codec string"
                else:
                    found += [mime, hit.decode()]
            if why:
                break
        if parsers is not None:
            found[0] += " (StreamParserFactory)"
        out[case] = (False, why) if why else (True, f"{who}: {', '.join(found)}")
    return out


# MSE without an audio track in the engine's own renderer: Chromium 38's TvRenderer (W16R's
# libcbe.so) pushes the pipeline's end of stream (MediaAPIsWrapper::PushEOS), and reports the end,
# only once ReceivedEndOfStream finds the audio stream's end flag, which AudioBufferReady sets on
# the audio stream's last buffer and nothing sets without an audio stream; the EL stream's flag
# beside it is checked only if there is one. So such a stream plays to its last frame and the
# page gets "waiting", not "ended".
TV_RENDERER_EOS = "_ZN5media10TvRenderer19ReceivedEndOfStreamEv"
TV_RENDERER_AUDIO = "_ZN5media10TvRenderer16AudioBufferReadyENS_13DecoderStreamILNS_13DemuxerStream4TypeE1EE6StatusERK13scoped_refptrINS_11AudioBufferEE"


def mse_audio_eos_of(fw):
    """None, or the source when the web engine ends an MSE stream only after its audio stream's end
    of stream (TV_RENDERER_EOS: a load of the flag AudioBufferReady sets, then a cbz to the
    function's return of 0, with no test for an audio stream before it)."""
    loc = next((fw.find(e) for e in CBE if fw.find(e)), None)
    if not loc:
        return None
    code = Code(fw.read(*loc))
    eos, audio = code.symbol(TV_RENDERER_EOS), code.symbol(TV_RENDERER_AUDIO)
    if not eos or not audio:
        return None
    flags = set(
        re.findall(
            r"strb(?:\.w)?\s+r\d+, \[r\d+, #(\d+)\]",
            code.disassemble(audio[0], audio[0] + audio[1]),
        )
    )
    lines = code.disassemble(eos[0], eos[0] + eos[1]).splitlines()
    for i, line in enumerate(lines):
        m = re.search(r"ldrb(?:\.w)?\s+r\d+, \[r\d+, #(\d+)\]", line)
        if m and m.group(1) in flags and i + 1 < len(lines) and re.search(r"\scbz\s", lines[i + 1]):
            return (
                f"{loc[0]}:/{loc[1]}: media::TvRenderer::ReceivedEndOfStream @{eos[0]:#x} pushes the end of "
                f"stream only after the audio stream's ([this+{int(m.group(1)):#x}], set by AudioBufferReady "
                f"@{audio[0]:#x}), which a stream without audio never has"
            )
    return None


# Web cases the firmware has (its decoders and engine claim the codecs) that its own web engine
# cannot play, as a real set with that engine cannot: seen on the running firmware (PmLog's webkit,
# webkit.media, webkit.mse and smp.* at debug), the same clip playing on our media path by other
# means. {the engine library's sha256: {case: (the page's sign of the failure, the evidence)}}: the
# sign is a page event as tvsuite.page_facts records it ("stalled", "error(4)"). The case's row gets
# plays = { expected = false, page, source }, which the suite's judge_web takes as a SKIP when the
# page fails that way (no playing, no crash report) and a FAIL otherwise. Only for the engine build
# it was seen with: another build, even of the same release, is not known to share it.
WEB_ENGINE_FAILS = {
    # W15U (lm15u-beehive) 04.06.25.01: QtWebKit 5.2 with LG's MediaSourcePlayer
    "606950392abe7ebb32465db577f3d6b2ff2a1d7983d86f06c4cefaf722e68d57": {
        "file.vp9": (
            "stalled",
            "the engine picks its media player by the board type: once the web process has it (its "
            "first video's DeviceInfo::callBoardType, answered LM15U_DVB_EU), 'MSP::supportsType "
            "video/webm <url> LM15U' sends every <video src> WebM to the MediaSourcePlayer, which "
            "serves Media Source only: its load logs 'load media source is not ready' and nothing "
            "more, no umediaserver load comes and the page gets stalled. The clip plays to its end "
            "through umediaserver's load, and as the first video of a fresh web process",
        ),
        "mse.vp9": (
            "error(4)",
            "the engine's WebM parser (Chromium's of 2013) rejects a current FFmpeg's init segment: "
            "'webkit.mse ReportError_Locked(12)' before DemuxerInitialized, then media error 4; its "
            "Video element carries Colour (0x55B0) and FlagInterlaced (0x9A), which that parser does "
            "not know. With them left out the demuxer initializes and gets the VP9 decoder "
            "(vdecCoreType[VP9]), then a second error 12 of a cause not known",
        ),
    },
}


def engine_fails_of(fw):
    """{case: (page sign, source)} of WEB_ENGINE_FAILS for the firmware's web engine (WEB_ENGINES),
    {} where that build has none."""
    loc = next((fw.find(e) for e in WEB_ENGINES if fw.find(e)), None)
    if not loc:
        return {}
    fails = WEB_ENGINE_FAILS.get(hashlib.sha256(fw.read(*loc)).hexdigest(), {})
    return {case: (sign, f"{loc[0]}:/{loc[1]}: {why}") for case, (sign, why) in fails.items()}


def web_of(fw, mse):
    """The web step's row: {case: {present, source}} per tvsuite.WEB_CASES, absent where the
    container's demuxer, the video or audio decoder's claim, or (MSE) the engine's is missing; mse is
    mse_of's claims. A case the engine build cannot play (WEB_ENGINE_FAILS) gets plays = { expected
    = false, page, source }."""
    claims = codec_claims(fw)
    audio_eos = mse_audio_eos_of(fw)
    engine_fails = engine_fails_of(fw)
    row = {}
    for case, path, vc, ac in tvsuite.WEB_CASES:
        why, src = [], []
        if path == "file":
            demux = fw.find("usr/lib/gstreamer-1.0/" + DEMUX[case])
            (src if demux else why).append(
                f"{demux[0]}:/{demux[1]}" if demux else f"no usr/lib/gstreamer-1.0/{DEMUX[case]}"
            )
        else:
            ok, s = mse.get(case, (False, "no MSE evidence"))
            (src if ok else why).append(s)
        for c in (vc, ac):
            if c:
                ok, s = claims[c]
                (src if ok else why).append(s)
        row[case] = dict(present=not why, source="; ".join(why or src))
        if path == "mse" and not ac and audio_eos:
            # the page plays it to its end and gets no "ended" (nor does the host the stream's end)
            row[case]["ended"] = dict(expected=False, source=audio_eos)
        if not why and case in engine_fails:
            sign, why = engine_fails[case]
            row[case]["plays"] = dict(expected=False, page=sign, source=why)
    return row


def exports(data):
    """The names an ELF's .dynsym defines (not its undefined imports), None if it cannot be read."""
    try:
        from elftools.elf.elffile import ELFFile

        sym = ELFFile(io.BytesIO(data)).get_section_by_name(".dynsym")
        return (
            {s.name for s in sym.iter_symbols() if s.name and s["st_shndx"] != "SHN_UNDEF"}
            if sym
            else set()
        )
    except Exception:
        return None


def smp_of(fw):
    """The smp step's row: whether the firmware's StarfishMediaAPIs library (the one
    tests/regress/smp/smpcheck.c dlopens) exports a name of each of the app's SYM() lookups."""
    lib, needs = tvsuite.smp_needs()
    loc = fw.find(f"usr/lib/{lib}") or fw.find(f"lib/{lib}")
    if not loc:
        return dict(present=False, source=f"no usr/lib/{lib} or lib/{lib} in {', '.join(fw.paks)}")
    label = f"{loc[0]}:/{loc[1]}"
    defined = exports(fw.read(*loc))
    if defined is None:
        return dict(present=True, source=f"{label}: its dynamic symbols could not be read")
    missing = tvsuite.smp_missing(defined, needs)
    if missing and any(s.startswith("_ZN17StarfishMediaAPIs") for s in defined):
        # the class with another ABI (webOS 1 and 2): the app drives it when it has that ABI's names
        _, old_needs = tvsuite.smp_needs(abi="old")
        old_missing = tvsuite.smp_missing(defined, old_needs)
        if not old_missing:
            return dict(
                present=True,
                abi="old",
                driven=True,
                source=f"{label} exports no {', '.join(missing)}, but all {len(old_needs)} "
                "StarfishMediaAPIs symbols of the webOS 1 and 2 ABI the app looks up",
            )
        return dict(
            present=True,
            driven=False,
            missing=old_missing,
            source=f"{label} exports no {', '.join(old_missing)}: {tvsuite.SMP_OLD_ABI}",
        )
    if missing:
        return dict(
            present=False, missing=missing, source=f"{label} exports no {', '.join(missing)}"
        )
    return dict(
        present=True,
        source=f"{label} exports all {len(needs)} StarfishMediaAPIs symbols the app looks up",
    )


def ndl_of(fw):
    """The ndl step's row: for each direct media API of tests/regress/ndl (tvsuite.NDL_APIS), whether the
    firmware's library of it (the one the API's file of ndlcheck dlopens) exports a name of each of
    that file's SYM() lookups."""
    row = {}
    for api, _src in tvsuite.NDL_APIS:
        lib, needs = tvsuite.ndl_needs(api)
        loc = fw.find(f"usr/lib/{lib}") or fw.find(f"lib/{lib}")
        if not loc:
            row[api] = dict(
                present=False, source=f"no usr/lib/{lib} or lib/{lib} in {', '.join(fw.paks)}"
            )
            continue
        label = f"{loc[0]}:/{loc[1]}"
        defined = exports(fw.read(*loc))
        if defined is None:
            row[api] = dict(present=True, source=f"{label}: its dynamic symbols could not be read")
            continue
        missing = tvsuite.smp_missing(defined, needs)
        absent = missing_loads(fw, fw.read(*loc)) if not missing and api in NDL_LOADS else []
        row[api] = (
            dict(present=False, missing=missing, source=f"{label} exports no {', '.join(missing)}")
            if missing
            else dict(
                present=False,
                source=f"{label} loads {', '.join(absent)}, which the firmware does not ship",
            )
            if absent
            else dict(
                present=True,
                source=f"{label} exports all {len(needs)} {tvsuite.NDL_TITLES[api]} symbols the app looks up",
            )
        )
    return row


# The direct media APIs whose library loads its own dependencies by name when it starts: LGNC's
# LGNC_PLUGIN_Initialize dlopens each library of a table (LGNC_DL_Initialize, RTLD_NOW, each with
# the symbols it looks up there) and fails on any one missing, as on webOS 5, whose
# liblgncopenapi.so.2.4.0 still loads libjson-c.so.2 where the firmware has json-c 4 only. Its
# other table (libraries preloaded RTLD_LAZY, a plain list of names) may miss some: it goes on.
NDL_LOADS = ("lgnc",)
SONAME = re.compile(rb"lib[\w+-]+(?:\.[\w+-]+)*?\.so\.\d+(?:\.\d+)*")


def required_loads(data):
    """The versioned library names (lib*.so.N) a library dlopens with a table of the symbols it
    looks up there: a data word with the name's address followed by one with a table of string
    addresses, not by another library name (a plain list of names) nor 0."""
    try:
        from elftools.elf.elffile import ELFFile

        segs = [
            (g["p_vaddr"], g["p_offset"], g["p_filesz"])
            for g in ELFFile(io.BytesIO(data)).iter_segments()
            if g["p_type"] == "PT_LOAD"
        ]
    except Exception:
        return []
    code = Code(data)
    out = []
    for m in re.finditer(rb"(?<=\0)lib[\w+.-]+\.so\.\d+(?:\.\d+)*(?=\0)", data):
        if not SONAME.fullmatch(m.group()):
            continue
        va = next((v + m.start() - o for v, o, size in segs if o <= m.start() < o + size), None)
        if va is None:
            continue
        for ref in re.finditer(re.escape(va.to_bytes(4, "little")), data):
            if ref.start() % 4:
                continue
            nxt = int.from_bytes(data[ref.start() + 4 : ref.start() + 8], "little")
            count = int.from_bytes(data[ref.start() + 8 : ref.start() + 12], "little")
            if not 0 < count < 1024:  # {name, symbols, their count, handle}
                continue
            # the table's first entry: {the slot dlsym fills, the symbol's name} (LGNC's), or the
            # name first
            words = [code.word(nxt), code.word(nxt + 4)] if nxt else []
            names = [code.cstr(w) for w in words if w]
            if any(n and re.fullmatch(r"[A-Za-z_]\w*", n) for n in names):
                out.append(m.group().decode())
                break
    return out


def missing_loads(fw, data):
    """The shared objects a library loads that are in none of the firmware's paks (usr/lib, lib):
    its DT_NEEDED entries and the libraries it dlopens with a table of symbols (required_loads)."""
    names = set(needed(data)) | set(required_loads(data))
    return sorted(n for n in names if not (fw.find(f"usr/lib/{n}") or fw.find(f"lib/{n}")))


VTCAPTURE = "usr/lib/libvtcapture.so.1"
VTCAPTURE_SUITE = "usr/bin/vtCaptureTestSuite"  # the executable the library's luna role is bound to
VTCAPTURE_CONTROL = re.compile(r"^usr/lib/opkg/info/(?:lib32-)?screen-capture-webos\.control$")
HIST_API = "vtCapture_initHistogram"
HIST_INIT = "_ZN11VtHistogram13initHistogramEv"  # VtHistogram::initHistogram(), the C call's work
# 1.0.0-54's VtHistogram::initHistogram (Thumb): movs r0, #7; bx lr, the "not supported" it returns
# before any device call (docs/research/video/capture-histogram.md)
HIST_STUB = bytes.fromhex("07207047")


def symbol_bytes(data, name, n):
    """The first n bytes of an ELF's .dynsym function name (its Thumb bit cleared), None if it has
    none or they cannot be read."""
    try:
        from elftools.elf.elffile import ELFFile

        elf = ELFFile(io.BytesIO(data))
        sym = elf.get_section_by_name(".dynsym")
        s = next((s for s in sym.iter_symbols() if s.name == name), None) if sym else None
        if s is None or s["st_shndx"] == "SHN_UNDEF":
            return None
        addr = s["st_value"] & ~1
        for seg in elf.iter_segments():
            if (
                seg["p_type"] == "PT_LOAD"
                and seg["p_vaddr"] <= addr < seg["p_vaddr"] + seg["p_filesz"]
            ):
                off = seg["p_offset"] + addr - seg["p_vaddr"]
                return data[off : off + n]
    except Exception:
        return None
    return None


def histogram_of(fw):
    """The histogram step's row: whether the firmware's libvtcapture has working histogram calls
    (it exports vtCapture_initHistogram, and VtHistogram::initHistogram is not -54's stub), the
    executable to run them in (vtCaptureTestSuite), and the package version, as evidence."""
    ctl = next((p for p in fw.files("rootfs.pak") if VTCAPTURE_CONTROL.match(p)), None)
    m = re.search(rb"^Version: *(\S+)", fw.read("rootfs.pak", ctl), re.M) if ctl else None
    version = (
        f"screen-capture-webos {m.group(1).decode()}"
        if m
        else "no screen-capture-webos package record"
    )
    loc = fw.find(VTCAPTURE)
    if not loc:
        return dict(present=False, source=f"no {VTCAPTURE} in {', '.join(fw.paks)}")
    label = f"{loc[0]}:/{loc[1]}"
    data = fw.read(*loc)
    defined = exports(data)
    if defined is None:
        return dict(
            present=True, source=f"{label}: its dynamic symbols could not be read ({version})"
        )
    if HIST_API not in defined:
        return dict(present=False, source=f"{label} exports no {HIST_API} ({version})")
    head = symbol_bytes(data, HIST_INIT, len(HIST_STUB))
    if head == HIST_STUB:
        return dict(
            present=False,
            source=f"{label}: VtHistogram::initHistogram is a stub returning 7 ({version})",
        )
    suite = fw.find(VTCAPTURE_SUITE)
    return dict(
        present=True,
        suite="/" + VTCAPTURE_SUITE if suite else None,
        source=f"{label} exports {HIST_API}, VtHistogram::initHistogram not the stub ({version})"
        + ("" if suite else f"; no {VTCAPTURE_SUITE}"),
    )


def release_of(fw):
    loc = fw.find("etc/starfish-release")
    text = fw.read(*loc).decode() if loc else ""
    m = re.search(r"^(\S+) release (\S+) \(([^)]*)\)", text, re.M)
    return dict(name=m.group(1), version=m.group(2), codename=m.group(3)) if m else {}


def online_of(fw):
    loc = fw.find("etc/connman/main.conf")
    text = fw.read(*loc).decode(errors="replace") if loc else ""
    url = re.search(r"^Ipv4StatusUrl=(\S+)", text, re.M)
    dns = re.search(r"^TakeDnsIpResolutionAsOnline=(\S+)", text, re.M)
    return dict(
        url=url.group(1) if url else "http://ipv4.connman.net/online/status.html",
        dns_as_online=bool(dns) and dns.group(1).lower() in ("true", "1", "yes"),
        source="rootfs.pak:/etc/connman/main.conf" if loc else "connmand's default",
    )


def process_of(fw, pak, app_dir, main):
    """{"name", "source"} of the process a native app's crash reports carry where sam's main is a
    launcher script of the app's that execs one binary of its own (the browser's run_webbrowser:
    `exec ${DEPLOY_DIR}/chrome ...`), else None (main itself is the process)."""
    if not main or "/" in main or ":" in main:
        return None
    text = fw.read(pak, f"{app_dir}/{main}").decode("utf-8", "replace")
    if not text.startswith("#!"):
        return None
    names = sorted(set(re.findall(r"^\s*exec\s+\S*/([\w.+-]+)\s", text, re.M)))
    if len(names) != 1:
        return None
    return dict(name=names[0], source=f"{pak}:/{app_dir}/{main}: exec .../{names[0]}")


# The input apps' (Live TV's, HDMI's) no-signal screen of webOS 26: with the general setting
# noSignalScreenSaver "on" (defaultSettings.json), inputcommon's NoSignalPhotoModel shows photos and
# hides the "No Signal" popup (Screensaver.qml: the popup only while !isPhotoRunning), the photos
# those ScreensaverPhotoList.js names: the OLED list in the apps partition's factory gallery
# (preload/igallery/files/data) or the UHD list in com.webos.app.mediadiscovery's samples. Where the
# firmware has none of them (factory or store content), every photo fails to load (PmLog: "PHOTO
# setSource error N / 3") and the input app draws nothing over the black of no signal.
NO_SIGNAL_PHOTOS = (
    "usr/palm/applications/com.webos.app.inputcommon/qml/Interfaces/ScreensaverInterfaces/"
    "ScreensaverPhotoList.js"
)
NO_SIGNAL_LISTS = ("oledList", "uhdList")  # NoSignalPhotoModel.getImgList: oled or uhd, never bno


def settings_value(fw, category, key):
    """The value of key in category's records of etc/palm/defaultSettings.json, else None."""
    loc = fw.find("etc/palm/defaultSettings.json")
    if not loc:
        return None
    text = fw.read(*loc).decode(errors="replace")
    dec, i = json.JSONDecoder(), 0
    while True:
        while i < len(text) and text[i] not in "{[":
            i += 1
        if i >= len(text):
            return None
        try:
            obj, i = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        for rec in obj if isinstance(obj, list) else [obj]:
            if (
                isinstance(rec, dict)
                and rec.get("category", "") == category
                and isinstance(rec.get("value"), dict)
                and key in rec["value"]
            ):
                return rec["value"][key]


def no_signal_blank(fw, pak_order):
    """{source} when an input app's no-signal screen is the photo screensaver with none of its
    photos in the firmware (NO_SIGNAL_PHOTOS), so it shows nothing; else None."""
    loc = fw.find(NO_SIGNAL_PHOTOS, pak_order)
    if not loc or settings_value(fw, "general", "noSignalScreenSaver") != "on":
        return None
    text = fw.read(*loc).decode(errors="replace")
    photos = []
    for name in NO_SIGNAL_LISTS:
        m = re.search(rf"var {name}\s*=\s*\{{(.*?)\}};", text, re.S)
        if not m:
            return None
        parent = re.search(r'"parentPath"\s*:\s*"([^"]*)"', m.group(1))
        names = re.findall(r'"([^"]+)"', m.group(1).split('"list"', 1)[-1])
        if not parent or not names:
            return None
        photos += [parent.group(1).rstrip("/") + "/" + n.lstrip("/") for n in names]
    if any(fw.find(p) for p in photos):
        return None
    dirs = sorted({os.path.dirname(p) for p in photos})
    return dict(
        source=f"no signal: {loc[0]}:/{loc[1]} names {len(photos)} photos for the screensaver "
        f"(etc/palm/defaultSettings.json: general noSignalScreenSaver on), in {', '.join(dirs)}: "
        "the apps partition's factory gallery, which no pak carries (a real set's comes from the "
        "factory, a VM has none), and its fallback, the samples of an app no pak of this build "
        "has; the popup hides while it runs (Screensaver.qml), so the VM draws nothing"
    )


# Live TV's (and the input apps') own answer to a screensaver nobody asked it for: inputcommon's
# DisplayVideoModel.qml watches tvpower's state, and closeScreenSaver() ends a saver with turnOnScreen
# unless isScreenSaverRequested() (its own DVR, live-zoom or hybrid/DMOST/IBB savers). A plain
# turnOnScreenSaver at Home is therefore declined (a client's NACK) or ended again at once.
SAVER_MODEL = "usr/palm/applications/com.webos.app.inputcommon/qml/Model/DisplayVideoModel.qml"
# The OLED screen saver manager (webOS 5): whenever the state is Screen Saver and a window the
# compositor reports full screen is playing (com.webos.media's playState "playing", or
# utp.broadcast's getScreenSaverStatus windowStatus "unblocked", whatever the signal), it logs
# "full screen playing : <window>" and calls tvpower's turnOnScreen (release "Screen Saver"); it does
# not ask who started the saver. The saver closes Home (the compositor's userActivityExpired), Live
# TV under it comes back full screen and re-tunes, and its window is unblocked again.
SAVER_MANAGER = "usr/sbin/screenmanager"
# The ACB service (webOS 4): its ScreenSaverMgr ends a Screen Saver with tvpower's turnOnScreen
# (ScreenSaverMgr::turnOnScreen(bool), "/power/turnOnScreen") once Live TV plays again behind it
# (AcbService::setPlayState "playing"); tvpowerd's TURNON_SENDER is com.webos.service.acb.client.
SAVER_ACB = "usr/sbin/AcbService"
SAVER_ACB_SYMBOL = b"_ZN14ScreenSaverMgr12turnOnScreenEb"


def screensaver_of(fw, pak_order=None):
    """The screensaver step's row: gate true where the input apps' model ends a saver that is not
    its own (closeScreenSaver calls turnOnScreen unless isScreenSaverRequested; the cases that
    function accepts are in the evidence), else false with the reason; screenmanager true where
    the OLED screen saver manager ends any saver over a full-screen playing window
    (screenmanager_ends); acb true where the ACB service's ScreenSaverMgr ends one (acb_ends)."""
    row = saver_gate(fw, pak_order)
    sm = screenmanager_ends(fw, pak_order)
    row["screenmanager"] = bool(sm)
    if sm:
        row["source"] += f"; {sm}"
    acb = acb_ends(fw, pak_order)
    row["acb"] = bool(acb)
    if acb:
        row["source"] += f"; {acb}"
    return row


def acb_ends(fw, pak_order=None):
    """The evidence that the firmware's AcbService ends a Screen Saver (ScreenSaverMgr::turnOnScreen
    in its binary, which calls tvpower's turnOnScreen), or None."""
    loc = fw.find(SAVER_ACB, pak_order)
    if not loc:
        return None
    data = fw.read(*loc)
    if SAVER_ACB_SYMBOL not in data or b"/power/turnOnScreen\0" not in data:
        return None
    return (
        f"{loc[0]}:/{loc[1]} ScreenSaverMgr::turnOnScreen ends a Screen Saver with tvpower's "
        "turnOnScreen once Live TV plays again"
    )


def screenmanager_ends(fw, pak_order=None):
    """The evidence that the firmware's screenmanager ends a Screen Saver over a full-screen playing
    window (its "full screen playing" log and its turnOnScreen call), or None."""
    loc = fw.find(SAVER_MANAGER, pak_order)
    if not loc:
        return None
    data = fw.read(*loc)
    if b"full screen playing" not in data or b"/power/turnOnScreen" not in data:
        return None
    return (
        f"{loc[0]}:/{loc[1]} ends a Screen Saver with tvpower's turnOnScreen when a full-screen "
        'window plays ("full screen playing")'
    )


def saver_gate(fw, pak_order=None):
    """gate and source of the screensaver row (screensaver_of)."""
    loc = fw.find(SAVER_MODEL, pak_order)
    if not loc:
        return dict(gate=False, source=f"no {SAVER_MODEL} in {', '.join(fw.paks)}")
    label = f"{loc[0]}:/{loc[1]}"
    text = fw.read(*loc).decode(errors="replace")
    close = re.search(r"function closeScreenSaver\(\)\s*\{(.*?)\n\s*\}", text, re.S)
    req = re.search(r"function isScreenSaverRequested\(\)\s*\{(.*?)\n    \}", text, re.S)
    if not close or not req:
        return dict(
            gate=False, source=f"{label} has no closeScreenSaver and isScreenSaverRequested"
        )
    if "isScreenSaverRequested() === true) return" not in close.group(1) or (
        "turnOnScreen()" not in close.group(1)
    ):
        return dict(gate=False, source=f"{label}: closeScreenSaver does not end a saver by itself")
    cases = re.findall(r"\.(\w*[sS]creenSaver\w*)\)", req.group(1))
    return dict(
        gate=True,
        source=f"{label}: closeScreenSaver ends a saver with turnOnScreen unless "
        f"isScreenSaverRequested() ({', '.join(dict.fromkeys(cases)) or 'no case'})",
    )


# lginput2's answer to btmngr's Prepare Suspend (W21O 03.70.05 lost it): lginput2 registers with
# btmngr's Bluetooth service list, and btmngr acks tvpowerd's Prepare Suspend only after every
# registered service answered. lginput2 answers with xpa_wbs_gap_responseBtPrepareSuspendDone, which
# older builds call from the callback that xpa_power_registerPrepareSuspendSubscribe registers (and
# the disconnect-check thread that callback starts), and newer ones (W22H) from the power state
# callback's own suspend code. A build where the subscribe function is never called and nothing else
# calls the answer cannot answer.
INPUT_DAEMON = "usr/sbin/lginput2"
PREPARE_SUBSCRIBE = "xpa_power_registerPrepareSuspendSubscribe"
PREPARE_ANSWER = "xpa_wbs_gap_responseBtPrepareSuspendDone"
PREPARE_CALLBACK_FUNCS = (
    "xpa_power_registerPrepareSuspendCallback",
    "_xpa_power_checkDisconnectThread",
)
_BRANCH = r"\b(?:bl|blx|b|bl\.w|blx\.w|b\.w)\s+{:x}\b"


def _function_ranges(data):
    """[(address, size, name)] of the ELF's functions (.dynsym and .symtab), thumb bit cleared."""
    from elftools.elf.elffile import ELFFile

    elf = ELFFile(io.BytesIO(data))
    out = set()
    for name in (".dynsym", ".symtab"):
        sec = elf.get_section_by_name(name)
        for sym in sec.iter_symbols() if sec else ():
            if sym["st_info"]["type"] == "STT_FUNC" and sym["st_value"]:
                out.add((sym["st_value"] & ~1, sym["st_size"], sym.name))
    return sorted(out)


def standby_of(fw, pak_order=None):
    """The standby step's row: lginput2_prepare_suspend false where this lginput2 has the
    Prepare Suspend subscribe function and nothing calls it, and the only callers of its answer to
    btmngr are that callback's own (PREPARE_CALLBACK_FUNCS), so it never answers btmngr's wait; else
    true. source is the evidence."""
    loc = fw.find(INPUT_DAEMON, pak_order)
    if not loc:
        return dict(
            lginput2_prepare_suspend=True, source=f"no {INPUT_DAEMON} in {', '.join(fw.paks)}"
        )
    label = f"{loc[0]}:/{loc[1]}"
    data = fw.read(*loc)
    try:
        code = Code(data)
        subscribe, answer = code.symbol(PREPARE_SUBSCRIBE), code.symbol(PREPARE_ANSWER)
        funcs = _function_ranges(data)
    except Exception:  # not a 32-bit ARM ELF with symbols
        subscribe = answer = None
    if not subscribe or not answer:
        return dict(
            lginput2_prepare_suspend=True,
            source=f"{label} has no {PREPARE_SUBSCRIBE} and {PREPARE_ANSWER}",
        )
    dis = code.disassemble().splitlines()

    def callers(target):
        pat = re.compile(_BRANCH.format(target[0]))
        return [int(line.split(":")[0], 16) for line in dis if pat.search(line)]

    def owner(addr):
        return next((n for v, size, n in funcs if v <= addr < v + max(size, 1)), None)

    subscribed = callers(subscribe)
    others = [a for a in callers(answer) if owner(a) not in PREPARE_CALLBACK_FUNCS]
    if subscribed or others:
        return dict(
            lginput2_prepare_suspend=True,
            source=f"{label}: {PREPARE_SUBSCRIBE} is called from "
            f"{', '.join(f'{a:#x}' for a in subscribed) or 'nowhere'}, {PREPARE_ANSWER} is called from "
            f"{', '.join(f'{a:#x}' for a in others) or 'nowhere outside the callback'}",
        )
    return dict(
        lginput2_prepare_suspend=False,
        source=f"{label}: {PREPARE_SUBSCRIBE} ({subscribe[0]:#x}) exists and nothing calls it, and "
        f"{PREPARE_ANSWER} is called only from {' and '.join(PREPARE_CALLBACK_FUNCS)}, so lginput2 "
        "never answers tvpower's Prepare Suspend, yet registers with btmngr's Bluetooth service "
        "list: btmngr waits for it while Bluetooth is powered",
    )


# configd's profile.blockedAppList: sam hides each app of it (getAppInfo "Invalid appId"). webOS
# 23 on, the product layer (check_product.sh: a StanbyME's toolType ART10 is "stanbyme"; a
# tunerless board's "default/<device>Tunerless") lists a tunerless product's channel apps, Live TV
# among them, and the broadcast layer above it (check_broadcast.sh) overrides that list on a
# tunerless board only where pbs's country policy (getCountryPolicy, from LG's server:
# checkVersionNPolicy) offers online channels or an STB's EPG. With LG's services mocked, as on a
# set that never had the policy, both are false: "tunerless", a layer without the key.
CONFIGD = "etc/configd/"
BLOCKED_KEY = "blockedAppList"
NO_POLICY = ("ipKey=false", "stbKey=false")


def _selector_run(fw, script, root, args=()):
    """What the firmware's configd selector script prints for the board whose files root holds
    (its absolute paths moved under root), run with bash as a sourced file (LG's scripts end
    with a top-level return, and compare with ==)."""
    text = fw.read("rootfs.pak", CONFIGD + "scripts/" + script).decode(errors="replace")
    text = re.sub(r"(?<![\w.$/])/(etc|var|proc)/", lambda m: f"{root}/{m.group(1)}/", text)
    path = os.path.join(root, script)
    with open(path, "w") as f:
        f.write(text)
    r = subprocess.run(
        ["bash", "-c", '. "$0" "$@"', path, *args], capture_output=True, text=True, timeout=30
    )
    out = r.stdout.split()
    return out[-1] if out else None


def blocked_apps(fw, target, fw_dir):
    """{"apps": [app id...], "source": text} of configd's profile.blockedAppList on the target's
    board (each layer of layers.json by priority, the product and broadcast layers selected by the
    firmware's own scripts, the broadcast one with no online policy: NO_POLICY); None where the
    firmware has no such list, or a layer the board's selection cannot be had for has one."""
    try:
        layers = json.loads(fw.read("rootfs.pak", CONFIGD + "layers.json"))["layers"]
    except (ValueError, KeyError, TypeError):
        return None
    files = fw.files("rootfs.pak")
    lists = {}
    for path in files:
        if path.startswith(CONFIGD + "layers/") and path.endswith("/profile.json"):
            try:
                doc = json.loads(fw.read("rootfs.pak", path))
            except ValueError:
                continue
            if isinstance(doc, dict) and isinstance(doc.get(BLOCKED_KEY), list):
                lists[os.path.dirname(path)] = doc[BLOCKED_KEY]
    if not lists:
        return None
    import tempfile

    from beanjar.board import lls

    p = targets.by_name(target)
    model = targets.board_model(p, fw_dir)
    line = targets.board_broadcast(p, fw_dir, model=model)
    cmdline = lls.board_cmdline(p, broadcast=line, model=model)
    tool = lls.tool_type(fw_dir, p, broadcast=line, model=model) or ""
    led = lls.tool_option(fw_dir, p, "commerLEDIndex", broadcast=line, model=model)
    found = None
    with tempfile.TemporaryDirectory() as root:
        board = {
            "proc/cmdline": cmdline + "\n",
            "etc/prefs/properties/machineName": fw.read(
                "rootfs.pak", "etc/prefs/properties/machineName"
            ).decode(errors="replace"),
            "var/run/tvconfig/lls/tv.model.toolType.selector": tool + "\n",
            "var/run/tvconfig/lls/tv.model.commerLEDIndex.selector": f"{led or ''}\n",
        }
        for rel, text in board.items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w") as f:
                f.write(text)
        for path in files:  # the layers' directories, for the scripts' -d tests
            if path.startswith(CONFIGD + "layers/"):
                os.makedirs(os.path.join(root, os.path.dirname(path)), exist_ok=True)
        for layer in sorted(layers, key=lambda x: x.get("priority", 0)):
            base = layer.get("base_dir", "").lstrip("/")
            mine = {d: v for d, v in lists.items() if d == base or d.startswith(base + "/")}
            if not mine:
                continue
            sel = layer.get("selector")
            if not sel:
                pick = base
            else:
                script = os.path.basename(
                    (sel.get("command") or sel.get("matcher") or "").split()[0]
                )
                if script == "check_product.sh":
                    pick = _selector_run(fw, script, root)
                elif script == "check_broadcast.sh":
                    pick = _selector_run(fw, script, root, NO_POLICY)
                else:
                    return None  # a list in a layer whose selection is not had here
                pick = pick and f"{base}/{pick}"
            if pick in mine:
                why = f"{layer.get('name', base)} layer {pick.removeprefix(CONFIGD + 'layers/')}"
                if sel and "check_broadcast.sh" in json.dumps(sel):
                    why += f" ({', '.join(NO_POLICY)}: no online policy, LG's services mocked)"
                found = (mine[pick], why, pick)
    if not found:
        return None
    apps, why, pick = found
    return dict(
        apps=sorted(apps),
        source=f"rootfs.pak:/{pick}/profile.json {BLOCKED_KEY}, configd's {why} for the board "
        f"(toolType {tool or 'none'}{', tunerless' if 'tunerless' in cmdline.split() else ''})",
    )


SAM_CONF = "etc/palm/sam-conf-tv.json"


def terms_screen_of(fw):
    """(app id, source note) of the terms screen sam opens in an app's place: sam-conf-tv.json's
    DefaultEULAApp (webOS 6's com.webos.app.eula, webOS 22 on com.webos.app.firstuse-overlay),
    else tvsuite.TERMS_SCREEN."""
    try:
        app = json.loads(fw.read("rootfs.pak", SAM_CONF)).get("DefaultEULAApp")
    except (ValueError, AttributeError):
        app = None
    if isinstance(app, str) and app and app != tvsuite.TERMS_SCREEN:
        return app, f" (sam's DefaultEULAApp, rootfs.pak:/{SAM_CONF})"
    return tvsuite.TERMS_SCREEN, ""


# webOS 6's terms screen (com.webos.app.eula, an Enact app): it asks sdx for LG's terms
# (getEulaDownloadStatus, requestEulaDownload) and shows a spinner until sdx reports them
# downloaded; after its own timeout (the component's this.timeout, ms) it shows "Unable to Load User
# Agreements: A server error has occurred while downloading the User Agreements" with a retry
TERMS_DOWNLOAD = b"getEulaDownloadStatus"
TERMS_ERROR = b"A server error has occurred"
TERMS_TIMEOUT = re.compile(rb"this\.timeout=(\d+(?:e\d+)?),")


def terms_wait_of(fw, pak, app_dir):
    """{s, source} of a terms screen that waits for LG's terms download and shows its own server
    error after a timeout (TERMS_*), read from its main.js; else None."""
    path = f"{app_dir}/main.js"
    js = fw.read(pak, path)
    m = TERMS_TIMEOUT.search(js)
    if not m or TERMS_DOWNLOAD not in js or TERMS_ERROR not in js:
        return None
    s = int(float(m.group(1)) / 1000)
    return dict(
        s=s,
        source=f"{pak}:/{path}: the terms come from LG's server (sdx getEulaDownloadStatus, "
        f"requestEulaDownload); a spinner until sdx has them, then after this.timeout ({s} s) its "
        '"A server error has occurred while downloading the User Agreements" dialog. LG\'s '
        "services mocked (host/helpers/network/lg_answers.py) list no terms, as no LG answer with "
        'terms is recorded: sdx logs "eula is not downloaded" and the dialog is what shows',
    )


# The input apps' banner: show() sets its hideTimer to 10 s with audio guidance, else 5 s, for the
# banner an input shows at launch, and the remote's keys restart it; the no-signal screen is under it
# until it hides. (inputcommon's file, the launch banner's mode, the pattern), by release layout:
# webOS 6's InputBanner.qml (mode simple), webOS 22 on's BannerInterfaces.qml (V_STATE_LAUNCHING)
_IC = "usr/palm/applications/com.webos.app.inputcommon/qml/"
INPUT_BANNERS = (
    (
        _IC + "TvComponent/Banner/InputBanner/InputBanner.qml",
        "simple",
        re.compile(
            rb'case "simple":\s*case "moving":\s*hideTimer\.interval = '
            rb"\(globalVars\.systemValue\.audioGuidance\)\s*\?\s*(\d+) \* 1000 : (\d+) \* 1000"
        ),
    ),
    (
        _IC + "Interfaces/Banner/BannerInterfaces.qml",
        "V_STATE_LAUNCHING",
        re.compile(
            rb"case C\.V_STATE_LAUNCHING:.{0,300}?hideTimer\.interval = "
            rb"\(systemProperties\.audioGuidanceOn\)\s*\?\s*(\d+) \* 1000 : (\d+) \* 1000",
            re.S,
        ),
    ),
)


def input_banner_of(fw, pak_order):
    """{s, source} of the input apps' launch banner: how long it stays after the last key (audio
    guidance off, as the suite's sets), from inputcommon's QML (INPUT_BANNERS); else None."""
    for path, mode, pattern in INPUT_BANNERS:
        loc = fw.find(path, pak_order)
        m = loc and pattern.search(fw.read(*loc))
        if m:
            return dict(
                s=int(m.group(2)),
                source=f"{loc[0]}:/{loc[1]}: the launch banner (mode {mode}) hides after "
                f"{int(m.group(2))} s ({int(m.group(1))} s with audio guidance), its hideTimer "
                "restarted by the remote's keys; the no-signal screen is judged once it has hidden",
            )
    return None


def apps_of(fw, pak_order, blocked=None):
    """{role: row} of the apps step (tvsuite.APP_ROLES): the first of the role's app ids with a
    usr/palm/applications/<id>/appinfo.json in the target's paks (its title, type and main), webOS 1
    and 2's launcher (the compositor's StarfishLauncher QML, opened by HOME) for a Home without an
    app, or absent with the paths searched."""
    out = {}
    for role, ids, what in tvsuite.APP_ROLES:
        row = None
        for app_id in ids:
            path = f"usr/palm/applications/{app_id}/appinfo.json"
            loc = fw.find(path, pak_order)
            if not loc:
                continue
            try:
                info = json.loads(fw.read(*loc))
            except ValueError:
                info = {}
            if blocked and app_id in blocked["apps"]:
                # installed, but sam hides it on this board (configd's blockedAppList)
                row = dict(
                    present=False,
                    id=app_id,
                    what=what,
                    source=f"{loc[0]}:/{loc[1]}, hidden by sam: {blocked['source']}",
                )
                break
            row = dict(
                present=True,
                id=app_id,
                what=what,
                title=info.get("title"),
                type=info.get("type"),
                main=info.get("main"),
                source=f"{loc[0]}:/{loc[1]}",
            )
            proc = process_of(fw, loc[0], os.path.dirname(loc[1]), info.get("main"))
            if proc:
                row["process"] = proc
            row["headless"] = tvsuite.headless_of(row)
            if role in tvsuite.NO_SIGNAL_ROLES:
                blank = no_signal_blank(fw, pak_order)
                if blank:
                    row["blank"] = blank
                banner = input_banner_of(fw, pak_order)
                if banner:
                    row["banner"] = banner
            if info.get("requiredEULA"):
                # sam's prelaunch stage: an app that needs terms the set's user has not agreed
                # to opens LG's terms screen instead, which returns to the app once agreed
                terms_id, named = terms_screen_of(fw)
                screen = fw.find(f"usr/palm/applications/{terms_id}/appinfo.json", pak_order)
                row["eula"] = dict(
                    terms=info["requiredEULA"],
                    screen=terms_id if screen else None,
                    source=f"{loc[0]}:/{path}: requiredEULA {info['requiredEULA']}; "
                    + (
                        f"the terms screen {screen[0]}:/{screen[1]}{named}"
                        if screen
                        else f"no {terms_id} in the paks{named}"
                    ),
                )
                wait = screen and terms_wait_of(fw, screen[0], os.path.dirname(screen[1]))
                if wait:
                    row["eula"]["wait"] = wait
            if role == "home" and info.get("nativeLifeCycleInterfaceVersion") == 2:
                # sam's native life cycle 2: closeByAppId asks the app, and the Home app (webOS 4.5
                # on) keeps its process; judge_app then wants it still up, same pid
                row["stays"] = dict(
                    source=f"{loc[0]}:/{path}: nativeLifeCycleInterfaceVersion 2, "
                    f"the Home role: Home stays up after closeByAppId"
                )
            break
        if row is None and role == "home":
            loc = fw.find(tvsuite.LAUNCHER_QML, pak_order)
            if loc:
                row = dict(
                    present=True,
                    id=None,
                    kind="key",
                    what="the launcher (StarfishLauncher, HOME)",
                    source=f"no Home app; the compositor's launcher {loc[0]}:/{loc[1]}",
                )
        if row is None:
            row = dict(
                present=False,
                what=what,
                source="no "
                + " or ".join(f"usr/palm/applications/{i}/appinfo.json" for i in ids)
                + f" in {', '.join(pak_order)}",
            )
        out[role] = row
    return out


# getSystemInfo's UHD where tvservicemock answers it (the lowlevelstorage releases, webOS 5 on):
# requestUHD reads configd's tv.hw.panelResolution, which the firmware's hw-option-gen writes from
# the board's line at boot (tvconfig-gen), and cb_requestUHD answers "true" for "UD" (K8HP's
# PmLog: "cb_requestUHD panelresolution:UD", then "UHD:true"; 8K, E60N's, answers true as well).
# Panel values seen on our boards: UD, 8K, FHD, HD; any other one is left for a person to look at.
UHD_CONFIG = "tv.hw.panelResolution"
UHD_PANELS = {"UD": "true", "8K": "true", "FHD": "false", "HD": "false"}


def uhd_of(target, fw_dir, bins):
    """{value, value_source} of sysinfo.UHD where its provider reads tv.hw.panelResolution for it
    (value None, with the reason, where the board's panel cannot be had); None where it does not
    (tvservice's releases: tvsuite.uhd_of_model)."""
    where = has_string(bins, "requestUHD") and has_string(bins, UHD_CONFIG)
    if not where:
        return None
    from beanjar.board import lls

    p = targets.by_name(target)
    model = targets.board_model(p, fw_dir)
    line = targets.board_broadcast(p, fw_dir, model=model)
    board = f"the {model} board" if model else f"the {line} board" if line else "the board"
    reads = f"{where} answers UHD from {UHD_CONFIG} (requestUHD; UD: true)"
    try:
        hw, _, _ = lls.tvconfig(fw_dir, p, [lls.board_cmdline(p, broadcast=line, model=model)])[0]
    except lls.Error as e:
        return dict(
            value=None, value_source=f"{reads}; the firmware's hw-option-gen did not run: {e}"
        )
    panel = (hw or {}).get("panelResolution")
    if panel not in UHD_PANELS:
        return dict(
            value=None,
            value_source=f"{reads}; the firmware's hw-option-gen gives panelResolution {panel!r} "
            f"for {board}, not one of {', '.join(UHD_PANELS)}",
        )
    return dict(
        value=UHD_PANELS[panel],
        value_source=f"{reads}; the firmware's hw-option-gen gives panelResolution {panel} for "
        f"{board}'s line (beanjar.board.lls.tvconfig)",
    )


def main_board_of(fw):
    """The firmware's RELEASE.cfg eMainBoardType (BOARD_H15_DVB_EU), or None."""
    for pak in fw.paks:
        for path in fw.files(pak):
            if path.endswith("/RELEASE.cfg") or path == "RELEASE.cfg":
                m = re.search(rb"^eMainBoardType,(\w+)", fw.read(pak, path), re.M)
                if m:
                    return m.group(1).decode()
    return None


BOARD_NAME = rb"[A-Z0-9]+_(?:ATSC|DVB)_[A-Z]+"


def board_type_of(fw, bins):
    """{value, value_source} of sysinfo.boardType where the firmware's tvservice names the board
    by its own table, which the naming rule (SoC_BROADCAST_AREA) does not follow: the table is the
    run of names after LG1210 (H13_ATSC_KR, ..., H15_ATSC_KR, H15_ATSC_EU, ...) in the enum's order,
    and RELEASE.cfg's eMainBoardType is libdile_boardinfo's number for it (checklist.NYX_BOARD_GAPS
    has those numbers); None for any other board or where the table is not there."""
    import checklist

    main = main_board_of(fw)
    if main not in checklist.NYX_BOARD_GAPS:
        return None
    n = int(checklist.NYX_BOARD_GAPS[main], 16)
    for label, data in bins:
        i = data.find(b"H13_ATSC_KR\0")
        if i < 0:
            continue
        names, pos = [], i
        while (m := re.compile(rb"(" + BOARD_NAME + rb")\0+").match(data, pos)) is not None:
            names.append(m.group(1).decode())
            pos = m.end()
        if n < len(names):
            return dict(
                value=names[n],
                value_source=f"{label}'s board name table entry {n} ({checklist.NYX_BOARD_GAPS[main]}) "
                f"for RELEASE.cfg's eMainBoardType {main}",
            )
    return None


def target_row(target, fw_name, fw_dir):
    fw = Firmware(fw_dir)
    p = targets.by_name(target)
    pak_files = [f + ".pak" if not f.endswith(".pak") else f for f in targets.pak_files(p, fw_dir)]
    pak_order = ["rootfs.pak"] + [f for f in pak_files if f in fw.paks and f != "rootfs.pak"]
    rel = release_of(fw)
    major = tvsuite.webos_major(rel["version"])
    tvpak = targets.TVSERVICE[0] + ".pak"
    tvpak = tvpak if tvpak in fw.paks else None
    provs = providers(fw)
    settings = settings_keys(fw)
    checks, hosts = {}, {}
    for cid, spec in tvsuite.catalogue().items():
        svc = tvsuite.SERVICES[spec["service"]]
        if svc not in hosts:
            locs, src = provider(fw, provs, svc, tvpak)
            hosts[svc] = (
                list(
                    dict((b[0], b) for pak, path in locs for b in binaries(fw, pak, path)).values()
                )
                if locs
                else None,
                src,
            )
        bins, src = hosts[svc]
        ref = tvsuite.reference(spec["api"], major)
        note = tvsuite.REFERENCE_NOTES.get(cid)
        cite = "; ".join(x for x in (ref, f"note: {note}" if note else None) if x)
        if bins is None:
            checks[cid] = dict(present=False, source=f"{src}" + (f"; {cite}" if cite else ""))
            continue
        method = spec["method"].rsplit("/", 1)[-1]
        category = "/" + spec["method"].rsplit("/", 1)[0] if "/" in spec["method"] else "/"
        # what the executables register under the service's name (a com.palm. name the hub maps:
        # its com.webos. namesake's), on either hub where there are two (tv.sh calls both)
        reach = registered(fw, bins, svc, src)
        if reach is not None:
            names, tables, where_from = reach
            if method not in tables.get(category, set()):
                checks[cid] = dict(
                    present=False,
                    source=f"{svc}/{spec['method']}: not in the method tables "
                    f"{where_from} registers for category {category} ({', '.join(sorted(tables)) or 'none'}"
                    f": {', '.join(sorted(tables.get(category, ())))})"
                    + (f"; {cite}" if cite else ""),
                )
                continue
        reg_src = f"{method!r} in the {category} table {reach[2]} registers" if reach else None
        where = has_string(bins, method)
        if not where:
            checks[cid] = dict(
                present=False,
                source=f"{svc}/{spec['method']}: no string {method!r} in "
                f"{labels(bins)}" + (f"; {cite}" if cite else ""),
            )
            continue
        key = spec.get("key")
        if spec["method"] == "getSystemSettings":
            cat = spec["category"]
            if key not in settings.get(cat, set()):
                checks[cid] = dict(
                    present=False,
                    source=f"no {cat or '(no category)'} record of "
                    f"rootfs.pak:/etc/palm/defaultSettings.json has {key}"
                    + (f"; {cite}" if cite else ""),
                )
                continue
            checks[cid] = dict(
                present=True,
                source=f"rootfs.pak:/etc/palm/defaultSettings.json ({cat or '-'}.{key})",
            )
            continue
        if key:
            kw = has_string(bins, key)
            if not kw:
                checks[cid] = dict(
                    present=False,
                    source=f"getSystemInfo key {key}: no string {key!r} in "
                    f"{labels(bins)}" + (f"; {cite}" if cite else ""),
                )
                continue
            where = kw
        checks[cid] = dict(
            present=True,
            source=f"{svc} by {src}; "
            + (reg_src if reg_src and not key else f"{method!r} in {where}"),
        )
        if cid == "sysinfo.UHD":
            checks[cid].update(uhd_of(target, fw.dir, bins) or {})
        if cid == "sysinfo.boardType":
            checks[cid].update(board_type_of(fw, bins) or {})
    teardown = kadp_teardown(fw, pak_order)
    init = kadp_init(fw, pak_order)
    row = dict(present=True, source="nyx-cmd prints its value only")
    if teardown:
        row = dict(present=True, accept=teardown[0], source=teardown[1])
    if init:
        row.update(kadp_init=init[0], source=f"{init[1]}; {row['source']}" if teardown else init[1])
    checks["nyx.DeviceInfo.output"] = row
    checks["nyx.OSInfo.output"] = dict(present=True, source="nyx-cmd prints its value only")
    for cid, (present, src) in nyx_rows(fw, pak_order).items():
        checks[cid] = dict(present=present, source=src)
        if cid in tvsuite.DESIGN_ABSENT:
            # expected not available whatever the module does: no adapter in the emulator (the Wi-Fi
            # one only where the VM has no radio: the run decides, tvsuite.judge_luna)
            reason = (
                tvsuite.DESIGN_REASON_WIFI if cid == tvsuite.WIFI_ADDR else tvsuite.DESIGN_REASON
            )
            checks[cid] = dict(present=False, design=True, source=f"{reason} ({src})")
    # a board whose nyx has no name for it: board_type answers error 8, on the stock set too
    import checklist

    main = main_board_of(fw)
    row = checks.get("nyx.DeviceInfo.board_type")
    if main in checklist.NYX_BOARD_GAPS and row and row["present"]:
        row["stock_error"] = (
            f"the firmware's nyx has no board name for RELEASE.cfg's {main} "
            f"({checklist.NYX_BOARD_GAPS[main]}), so board_type fails with error 8 on the stock set too"
        )
    # the firmware's model_id.json; a firmware before it (jhericurl) names it only in its paks
    broadcast = targets.firmware_broadcast(fw_dir) or targets.broadcast_of_paks(list(fw.paks))
    return dict(
        firmware=fw_name,
        release=rel,
        webos=major,
        broadcast=broadcast,
        online=online_of(fw),
        checks=checks,
        apps=apps_of(fw, pak_order, blocked_apps(fw, target, fw_dir)),
        tee=tee_of(fw, pak_order, target),
        audio=audio_of(fw, provs, tvpak),
        web=web_of(fw, mse_of(fw)),
        smp=smp_of(fw),
        ndl=ndl_of(fw),
        histogram=histogram_of(fw),
        screensaver=screensaver_of(fw, pak_order),
        standby=standby_of(fw, pak_order),
        media_files=media_files_of(fw),
    )


# --- the target's file: tests/regress/tv-expect/<target>.toml ---

HEADER = """What the TV feature suite (tests/regress/lib/tvsuite.py) expects of target {target}, firmware
{firmware}. Generated by tests/regress/tv-expect-gen.py from that firmware.
present = false: the firmware does not have the check, app or case; the suite SKIPs it and cites
its source. A check's source names an entry of [sources], the evidence, once for all checks citing it.
Hand edits are fine for fixes across many targets (sed, scripts), but the generator is the source
of truth: make the same change there, or regenerate the file."""

# the tables in this order, the rest by name after them; [sources] last
TABLES = (
    "release",
    "online",
    "checks",
    "apps",
    "tee",
    "audio",
    "web",
    "smp",
    "ndl",
    "histogram",
    "screensaver",
    "standby",
    "media_files",
)
LINE = 100  # a longer list has one item a line


def source_id(text):
    """A short, stable name for an evidence string: its first words (paths as their last part)
    and a hash of all of it."""
    name = ""
    for w in re.findall(r"[A-Za-z0-9_]+", re.sub(r"\S*/(\S+)", r"\1", text))[:4]:
        if name and len(name) + 1 + len(w) > 32:
            break
        name = f"{name}-{w}" if name else w[:32]
    return f"{name or 'source'}-{hashlib.sha1(text.encode()).hexdigest()[:6]}"


def toml_inline(v):
    """A TOML value on one line: inline tables with their keys sorted, None values left out."""
    if isinstance(v, dict):
        items = [f"{toml_key(k)} = {toml_inline(v[k])}" for k in sorted(v) if v[k] is not None]
        return "{ " + ", ".join(items) + " }" if items else "{}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(toml_inline(i) for i in v) + "]"
    if isinstance(v, float):
        return repr(v)
    return toml_value(v)


def toml_pair(k, v):
    """k = v, a list too long for a line as one item a line."""
    line = f"{toml_key(k)} = {toml_inline(v)}"
    if isinstance(v, (list, tuple)) and v and len(line) > LINE:
        return f"{toml_key(k)} = [\n" + "".join(f"    {toml_inline(i)},\n" for i in v) + "]"
    return line


def toml_table(name, table):
    """[name] with a line for each key: scalars, lists, and each subtable as an inline table."""
    out = [f"\n[{name}]"]
    out += [toml_pair(k, table[k]) for k in sorted(table) if table[k] is not None]
    return out


def expect_text(target, row):
    """A target's row of the expected table as its TOML file: the facts, a table for each part
    of it (one line a check, web case or app part), and the checks' evidence in [sources]."""
    row = dict(row)
    checks, sources = {}, {}
    for cid, spec in (row.get("checks") or {}).items():
        spec = dict(spec)
        if "source" in spec:
            sid = source_id(spec["source"])
            if sources.setdefault(sid, spec["source"]) != spec["source"]:
                raise ValueError(f"{target}: source id {sid} for two strings")
            spec["source"] = sid
        checks[cid] = spec
    if "checks" in row:
        row["checks"] = checks
    out = [
        "# " + line if line else "#"
        for line in HEADER.format(target=target, firmware=row.get("firmware", "?")).splitlines()
    ]
    tables = [k for k in TABLES if isinstance(row.get(k), dict)]
    tables += sorted(k for k, v in row.items() if isinstance(v, dict) and k not in TABLES)
    for k in ("firmware", "webos", "broadcast"):
        if row.get(k) is not None:
            out.append(toml_pair(k, row[k]))
    out += [
        toml_pair(k, v)
        for k, v in sorted(row.items())
        if k not in tables and k not in ("firmware", "webos", "broadcast") and v is not None
    ]
    for k in tables:
        if k == "apps":  # an app has many parts: a table each
            for role in sorted(row[k]):
                out += toml_table(f"apps.{toml_key(role)}", row[k][role])
        else:
            out += toml_table(k, row[k])
    if sources:
        out += toml_table("sources", sources)
    return "\n".join(out) + "\n"


def write_expect(directory, target, row):
    """Writes tests/regress/tv-expect/<target>.toml (in directory), through a temporary file."""
    path = os.path.join(directory, f"{target}.toml")
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(expect_text(target, row))
    os.replace(tmp, path)
    return path


# --table: the tables that can be made on their own (their checks cite no [sources] entry)
TABLE_ROWS = {
    "web": lambda fw: web_of(fw, mse_of(fw)),
    "histogram": histogram_of,
    "screensaver": screensaver_of,
    "standby": standby_of,
    "ndl": ndl_of,
    "smp": smp_of,
    "media_files": media_files_of,
}


def replace_tables(directory, target, fw_name, fw, names):
    """Rewrites only the named tables (TABLE_ROWS) of a target's existing file in directory, made
    from the firmware the file names."""
    path = os.path.join(directory, f"{target}.toml")
    with open(path) as f:
        text = f.read()
    named = re.search(r'^firmware = "(.*)"$', text, re.M)
    if not named or named.group(1) != fw_name:
        raise SystemExit(f"{path} is of firmware {named and named.group(1)}, not {fw_name}: --fw")
    for name in names:
        block = "\n".join(toml_table(name, TABLE_ROWS[name](fw))) + "\n"
        text, n = re.subn(
            rf"\n\[{re.escape(name)}\]\n.*?(?=\n\[|\Z)", lambda m: block, text, flags=re.S
        )
        if n == 0:
            # a table new to the file: before [sources], else at the end
            text, n = re.subn(r"\n(?=\n\[sources\]\n)", lambda m: "\n" + block, text, count=1)
            if n == 0:
                text = text.rstrip("\n") + "\n" + block
                n = 1
        if n != 1:
            raise SystemExit(f"{path}: no [{name}] table to replace")
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", action="append", default=[])
    ap.add_argument("--fw", action="append", default=[])
    ap.add_argument("-o", default=tvsuite.EXPECT_DIR, help="the directory of the target files")
    ap.add_argument(
        "--table",
        action="append",
        choices=sorted(TABLE_ROWS),
        default=[],
        help="regenerate only this table of each target's existing file, the rest left as it is",
    )
    a = ap.parse_args(argv)
    regress = regress_module()
    sel = regress.select(
        [x for p in a.target for x in p.split(",")],
        a.fw,
        regress.find_firmwares(regress.firmware_dirs()),
    )
    os.makedirs(a.o, exist_ok=True)
    for target, fw_name in sel:
        fw_dir = next(
            os.path.join(d, fw_name)
            for d in regress.firmware_dirs()
            if os.path.isdir(os.path.join(d, fw_name))
        )
        print(f"{target}: {fw_name}", file=sys.stderr)
        if a.table:
            replace_tables(a.o, target, fw_name, Firmware(fw_dir), a.table)
        else:
            write_expect(a.o, target, target_row(target, fw_name, fw_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
