# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A new EEPROM as lowlevelstorage (LLS, webOS 5 on) leaves it on a TV, from LLS's own code:
nvm.py's part for a release whose chip LLS owns
(targets.Nvm.lls).

LLS keeps seven DB regions on the 32 KiB I2C EEPROM and checks each by a 4-byte valid mark only
(LLSController::initPlugInDB's memcmp). A region whose mark does not match gets the DB's default
record, built in code (the DB classes' constructors; the factory DB's from libmodelOpt, which reads
the tvconfig JSONs hw-option-gen and nyx-option-gen make from the board's command line), but only in
factory mode for the factory DB, so a blank chip never gets one in a normal boot. A set leaves the
factory with all seven. Here they are made the same way, by the firmware's own programs run on the
board's command line (the soc layer's board.cmdline):

  1. W20L's nyx-option-gen -A and hw-option-gen -A, as tvconfig-gen.service runs them, write
     tv.nyx.json and tv.hw.json to /tmp/var/run/tvconfig (the firmware's /var/run);
  2. guest/helpers/lls/lls-probe (32-bit ARM, built with the webOS SDK) loads LLS and calls what
     initPlugInDB calls for an invalid region: LLS's table of regions (getAllDBInfo) and per DB
     getDBSize, getInitData, getValidMarkInfo, getValidMarkMagic;
  3. each record is placed as initPlugInDB writes it (0x115f2-0x11678): the record with its mark's
     bytes set to 0xFF at the region's offset, then the mark. The rest of a region and of the chip
     is never written: an erased chip's 0xFF.
  4. the system DB's debugstatus item (record +4, 36 bytes, getItemInfo) as the board's debugMode=
     says: LLSSystemDB::encryptDebugstatus of that number (the default record holds 5, RELEASE;
     convertJsonToDataDebugstatus maps DEBUG, EVENT, RELEASE to 3, 4, 5 and calls it). On a TV
     U-Boot keeps the two in agreement (its DDI_NVM_SetDebugStatus; a set with debugMode=4 exports
     debugstatus "EVENT").
  5. the factory DB's modelname and serialnumber items from the board's modelName= and
     serialNum=, and its toolOption1Value..toolOption6Value from the ToolOpt= words (decimal
     strings), the bytes of LLS's own convertJsonToBinary at getItemInfo's place: what the
     factory line's jig writes through factorymanager (controller_cmd_modelnameSerialNum; the
     tool-option commands' setData, one item a word: scratch/w20l-lls-tooloption-study.md).
     LLS's default record has "WEBOS5.0" and libmodelOpt's default tool options (toolType
     UN73), which configd and factorymanager answer until then; nothing on a normal boot copies
     the command line's into LLS. A VM's own SERIAL is not in it: the image is made per board
     line.
  6. the system DB's instop_completed true (FACTORY_DONE), as the factory's In-Stop leaves every
     set: LLS's own convertJsonToBinary of a JSON boolean, as devicereset's setInstopCompleted
     writes it.
  7. with the VM's country (vm.toml firmware.country, countries.py), the factory DB's countryName
     item, a string as devicereset's setFactoryLLSData writes it on a change of country: the
     country a set of that country leaves the factory with (a live webOS 6 set's
     factorydb.countryName.selector holds its USA); configd's Broadcast Country Code takes its
     selector as an alternative, and devicereset never reads it (a new state's settings country is
     configd's system.defaultCountry, which the initramfs makes the VM's). Without one, LLS's default record's (its group's default country).
  8. where the firmware has it, the panel DB's panelMakerCode as panelcontroller keeps it in sync:
     88 ('X'), its code when its panel-code DB (panelcontroller.db.panelCode.json in cmn_data, or
     the firmware's own) is not valid, as on every VM ("XpanelMaker saved as X when panelCode is
     not X"). A set leaves the factory with the two in agreement. The default record's 0 made
     panelcontroller write 88 at the first boot, after LLS's init; panelMakerCode is a snapshot
     ("snap") item, so LLS's doPropertyAction then asked for a new snapshot image and answered
     tvpowerd's suspend request with a nack until it restarts, and the first power-off of a new
     state went cold instead of to Quick Start+'s standby (W22O 43.21.89: 4 of 4 regress runs).

The programs run under qemu-arm in bwrap, in a root of the files they read, extracted from the
firmware's paks with unsquashfs as the VM stacks them (the release's pak lowers over the
rootfs), with the board's command line on /proc/cmdline and a fresh /tmp, in their own pid
namespace, with a PATH of beanjar's stand-ins alone: no host program but the shell runs (the
generators' popen: nyx-cmd replays the firmware's own nyx-cmd's OSInfo answers, initctl does
nothing; _helpers). In the guest (larger-page hosts, NYX LLS) they run in a chroot of the same
root with the firmware's own shell (_shell), nyx-cmd and OSInfo module on the firmware's PATH,
each under GUEST_TIMEOUT. glibc's MALLOC_PERTURB_=255 makes new heap memory read 0x00, and
GLIBC_TUNABLES=glibc.malloc.tcache_count=0 makes that hold for every allocation (glibc does not
perturb a chunk it hands out from its tcache, which keeps what was freed there; HEAP_ENV):
LLSFactoryDB's constructor leaves three padding bytes of its record unwritten (record
+0x69-0x6b), LLSConnectivityDB's the last two of its record (+22-23), which on a TV hold what
the heap had.
The debugstatus is encrypted with RAND_bytes, so two runs differ there.

The result is cached in build/lls/<firmware>/<key>/ (eeprom.img, the probe's records.txt, the two
JSONs, the command line), key the sha256 of this module's VERSION, the command line and every file
read. Installed hosts use the packaged probe. On 4 KiB hosts preparation needs qemu-arm
(qemu-user) and bwrap; larger-page hosts use the packaged 4 KiB kernel and initramfs in a
bounded, network-free qemu-system-aarch64 guest (paths.Tree.qemu's; _large_pages). Source builds
need the SDK for the probe.
"""

import hashlib
import os
import platform
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile

from .. import paths
from ..firmware import probe as fwprobe
from ..firmware import superpak, targets
from . import nvm

VERSION = 13
SIZE = 0x8000
SDK_GCC = "/opt/arm-webos-linux-gnueabi_sdk-buildroot/bin/arm-webos-linux-gnueabi-gcc"
# the programs run, in the firmware's root
GENERATORS = ("/usr/bin/nyx-option-gen", "/usr/bin/hw-option-gen")
TVCONFIG = "/tmp/var/run/tvconfig"
# the files they read besides their libraries (open() under qemu-arm -strace): the model's ids
# (libdile_boardinfo, nyx-option-gen) and libmodelOpt's country table
DATA = ("/etc/starfish/model_id.json", "/etc/configd/data/languageCountry.json")
FACTORY_DATA = tuple(
    "/etc/factorymanager/db/" + name
    for name in ("optionTable.json", "exportOptions.json", "exportLegacyOptions.json")
)
LIB_DIRS = ("/lib", "/usr/lib")
NYX_LLS = "/usr/lib/nyx/modules/nyxLlsDb.module"
# Dynamic modules opened by the stock storage service and option generators.
NYX_MODULES = tuple(
    "/usr/lib/nyx/modules/nyx" + name + ".module"
    for name in ("LlsDb", "I2c", "Crypto", "DeviceInfo", "BroadcastInfo", "OSInfo", "Ucom")
)


# the systemd mount tables of webOS 5-8 roots: their binds put /mnt/otycabi's nyx modules on
# /usr/lib/nyx/modules
BIND_FSTABS = "/etc/systemd/system/mount-readonly-volatile.d"
# The generators popen "nyx-cmd OSInfo query <key>" and put each answer in tv.nyx.json
# (firmwareVersion, platformVersion, platformCode; none where the command printed nothing). The
# OSInfo module has these built in; the firmware's own nyx-cmd answers them in the sandbox and a
# stand-in replays that to the generators (_helpers).
NYX_CMD = "/usr/bin/nyx-cmd"
NYX_CMD_OSINFO = "/usr/lib/nyx/nyxcmd/libnyxcmdModuleOSInfo.so"  # webOS 5-8's nyx-cmd plugin
OSINFO_MODULES = tuple(
    "/usr/lib/nyx/modules/" + name for name in ("nyxOSInfoMain.module", "nyxOSInfo.module")
)
OSINFO_KEYS = ("webos_manufacturing_version", "webos_release", "webos_release_platformcode")
# The guest's chroot: the firmware's shell for the generators' popen, its PATH (a TV's
# /etc/profile), and the limit of each program; a program stopped there says so on stderr
# the entries of the firmware's shell in the layouts it has (W21P's /bin/sh -> /bin/busybox.nosuid;
# 43.x's /bin -> usr/bin, /usr/bin/sh -> /usr/bin/busybox.nosuid): those that are links or files
# are extracted as they are, and the chroot's kernel resolves the links
SHELL = "/bin/sh"
SHELL_ENTRIES = ("/bin", "/bin/sh", "/usr/bin/sh", "/bin/busybox.nosuid", "/usr/bin/busybox.nosuid")
# heap memory reads 0x00 wherever the program leaves it unwritten (above)
HEAP_ENV = (("MALLOC_PERTURB_", "255"), ("GLIBC_TUNABLES", "glibc.malloc.tcache_count=0"))
GUEST_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
GUEST_TIMEOUT = 30
GUEST_STOPPED = "beanjar-prepare: "


class Error(Exception):
    pass


# ---------------------------------------------------------------------------- the firmware's root
class Root:
    """The firmware's root as the VM stacks it: the release's pak lowers (targets.PakLower: the pak's
    subdirectory) above the rootfs pak, read-only. A pak is its file, or on a super.pak firmware
    (W24 ombre on) the logical image of that name in super.pak (beanjar.firmware.superpak), which
    unsquashfs reads at the image's offset."""

    def __init__(self, fw, target, tree=paths.TREE):
        rel = targets.release(target, fw)
        try:
            logical = superpak.images(fw)
        except ValueError as e:
            raise Error(f"{fw}: {e}") from None

        def source(name):
            # (file, byte offset) of the pak's squashfs
            image = logical.get(name)
            return (image.path, image.offset) if image else (os.path.join(fw, name + ".pak"), 0)

        files = {p.serial: p.file for p in rel.paks}
        root = [p for p in rel.paks if p.mount == "/"][0]
        self.layers = []  # ((pak file, offset), prefix), highest first
        for low in reversed(rel.pak_lowers):
            self.layers.append((source(files[low.serial]), "/" + low.subdir))
        self.layers.append((source(root.file), ""))
        # the paks mounted elsewhere ({mount point: (pak file, offset)}), for the root's bind mounts
        self.mounts = {p.mount: source(p.file) for p in rel.paks if p.mount and p.mount != "/"}
        self._binds = None

    @staticmethod
    def _squashfs(pak):
        """unsquashfs's arguments for a pak, (file, offset): the offset, then the file."""
        return ["-o", str(pak[1]), pak[0]]

    @staticmethod
    def _cat(pak, path):
        r = subprocess.run(
            ["unsquashfs", "-cat", "-no-wildcards", *Root._squashfs(pak), path.lstrip("/")],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        return r.stdout if r.returncode == 0 else None

    def binds(self):
        """[(source, target)] of the root's systemd bind mounts (BIND_FSTABS), as its
        mount-readonly-volatile applies them: W21P's nyx modules from /mnt/otycabi."""
        if self._binds is None:
            self._binds = []
            for pak, prefix in self.layers:
                r = subprocess.run(
                    ["unsquashfs", "-l", "-no-wildcards", *self._squashfs(pak)]
                    + [(prefix + BIND_FSTABS).lstrip("/")],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                )
                names = sorted(
                    {ln.rsplit("/", 1)[1] for ln in r.stdout.split() if ln.endswith(".fstab")}
                )
                for name in names:
                    text = self._cat(pak, prefix + BIND_FSTABS + "/" + name) or b""
                    for line in text.decode(errors="replace").splitlines():
                        f = line.split()
                        if len(f) >= 4 and not f[0].startswith("#") and "bind" in f[3].split(","):
                            self._binds.append((f[0], f[1]))
                if names:
                    break
        return self._binds

    def entry(self, path):
        """((pak file, offset), prefix, type) of path in the first layer that has it, type its listing's first
        letter ("l" a link, "-" a file, "d" a directory); None if no layer has it. The path's
        directories are not followed (unsquashfs's listing)."""
        for pak, prefix in self.layers:
            name = (prefix + path).strip("/")
            r = subprocess.run(
                ["unsquashfs", "-lls", "-no-wildcards", "-max-depth", str(name.count("/") + 1)]
                + [*self._squashfs(pak), name],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            for line in r.stdout.splitlines():
                listed = line.split("squashfs-root/", 1)[-1] if "squashfs-root/" in line else ""
                if listed == name or listed.startswith(name + " -> "):
                    return pak, prefix, line[:1]
        return None

    def read(self, path):
        """The bytes of path from the first layer unsquashfs can read, else through the root's bind
        mounts from a pak mounted at the bind's source, or None."""
        for pak, prefix in self.layers:
            blob = self._cat(pak, prefix + path)
            if blob is not None:
                return blob
        for source, target in self.binds():
            if path.startswith(target.rstrip("/") + "/"):
                source += path[len(target.rstrip("/")) :]
                for mount, pak in self.mounts.items():
                    if source.startswith(mount + "/"):
                        blob = self._cat(pak, source[len(mount) :])
                        if blob is not None:
                            return blob
        return None


def elf_deps(data):
    """(interpreter or None, [NEEDED]) of a 32-bit little-endian ELF file."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise Error("not a 32-bit little-endian ELF file")
    e_phoff = struct.unpack_from("<I", data, 28)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 42)
    loads, dyn, interp = [], None, None
    for k in range(e_phnum):
        p_type, p_offset, p_vaddr, _, p_filesz, _ = struct.unpack_from(
            "<IIIIII", data, e_phoff + k * e_phentsize
        )
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dyn = (p_offset, p_filesz)
        elif p_type == 3:
            interp = data[p_offset : p_offset + p_filesz].split(b"\0")[0].decode()
    if not dyn:
        return interp, []
    entries = []
    for off in range(dyn[0], dyn[0] + dyn[1], 8):
        tag, val = struct.unpack_from("<iI", data, off)
        if tag == 0:
            break
        entries.append((tag, val))
    strtab = next(v for t, v in entries if t == 5)

    def file_off(addr):
        for vaddr, offset, filesz in loads:
            if vaddr <= addr < vaddr + filesz:
                return offset + addr - vaddr
        raise Error(f"address 0x{addr:x} in no segment")

    base = file_off(strtab)
    needed = [data[base + v : data.index(b"\0", base + v)].decode() for t, v in entries if t == 1]
    return interp, needed


def extract(root, programs, data_files, dest):
    """Write programs, their libraries (NEEDED, transitively, in LIB_DIRS) and data_files into
    dest, as regular files at their paths; {path: sha256} of everything written."""
    out = {}

    def put(path, blob):
        p = os.path.join(dest, path.lstrip("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(blob)
        os.chmod(p, 0o755)
        out[path] = hashlib.sha256(blob).hexdigest()

    todo, seen = list(programs), set()
    libs = {}
    while todo:
        path = todo.pop(0)
        if path in seen:
            continue
        seen.add(path)
        blob = root.read(path)
        if blob is None:
            raise Error(f"no {path} in the firmware")
        put(path, blob)
        interp, needed = elf_deps(blob)
        if interp:
            todo.append(interp)
        for name in needed:
            if name in libs:
                continue
            found = next(
                (d + "/" + name for d in LIB_DIRS if root.read(d + "/" + name) is not None), None
            )
            if not found:
                raise Error(f"{path}: no {name} in {' or '.join(LIB_DIRS)}")
            libs[name] = found
            todo.append(found)
    for path in data_files:
        blob = root.read(path)
        if blob is None:
            raise Error(f"no {path} in the firmware")
        put(path, blob)
    return out


def _shell(root, dest):
    """The firmware's shell in dest as the firmware lays it out: of SHELL_ENTRIES, each link (as a
    link) and file the firmware has, by unsquashfs, and the files' libraries (extract). The links
    are not followed here: in the guest's chroot the kernel resolves them. {path: sha256, or
    "-> target" for a link}."""
    digests, files = {}, []
    for path in SHELL_ENTRIES:
        found = root.entry(path)
        if not found or found[2] not in ("l", "-"):
            continue
        pak, prefix, kind = found
        p = os.path.join(dest, path.lstrip("/"))
        if os.path.lexists(p) and not os.path.islink(p) and kind == "l":
            raise Error(f"the firmware's {path} is a link, but it is extracted")
        with tempfile.TemporaryDirectory(prefix="shell-", dir=os.path.dirname(dest)) as tmp:
            out = os.path.join(tmp, "root")
            subprocess.run(
                ["unsquashfs", "-q", "-n", "-no-wildcards", "-d", out, *Root._squashfs(pak)]
                + [(prefix + path).lstrip("/")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            got = os.path.join(out, (prefix + path).lstrip("/"))
            if kind == "l":
                if not os.path.islink(got):
                    raise Error(f"unsquashfs did not extract the firmware's {path}")
                if os.path.islink(p):
                    os.unlink(p)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                os.symlink(os.readlink(got), p)
                digests[path] = "-> " + os.readlink(got)
            else:
                files.append(path)
    if not files or not any(p in digests for p in ("/bin/sh", "/usr/bin/sh")):
        raise Error(f"no {SHELL} in the firmware's layouts ({', '.join(SHELL_ENTRIES)})")
    digests.update(extract(root, files, (), dest))
    return digests


def _large_pages():
    """Whether qemu-arm cannot run the firmware here (pages over its 4 KiB): the guest path."""
    return os.sysconf("SC_PAGE_SIZE") > 4096


# ---------------------------------------------------------------------------- running LLS's code
def _probe_build(src, exe, preload):
    """The SDK compiler's argv that makes exe from src."""
    return [
        SDK_GCC,
        "-O2",
        "-Wall",
        *(["-shared", "-fPIC", "-DLLS_PRELOAD"] if preload else []),
        "-o",
        exe + ".new",
        src,
        "-ldl",
    ]


def _probe_stamp(src, preload):
    """What a probe is made from: the sha256 of its source (lls-probe.c includes no file of this
    tree) and of how it is compiled."""
    h = hashlib.sha256()
    with open(src, "rb") as f:
        h.update(f.read())
    h.update(b"\0" + " ".join(_probe_build("lls-probe.c", "lls-probe", preload)[1:]).encode())
    return h.hexdigest()


def probe(tree=paths.TREE, preload=False):
    """build/lls/lls-probe, built from guest/helpers/lls/lls-probe.c with the webOS SDK when missing or
    not made from that source. Its .sha256 beside it says what it was made from (_probe_stamp), so a
    probe the build machine shipped (host/scripts/sync-pi.sh) stays current on a VM host whatever
    times a checkout gave the source (scripts/regress checks a commit out from git, which writes new
    times); a probe without one (made before the stamp) is current when it is newer than its source.
    A VM host without the SDK and a probe not made from its source fails, naming the fix."""
    src = tree.src("guest", "helpers", "lls", "lls-probe.c")
    exe = tree.build("lls", "lls-probe.so" if preload else "lls-probe")
    if os.path.isfile(exe) and tree.installed:
        return exe
    if tree.installed:
        raise Error(f"packaged ARM LLS probe missing: {exe}")
    stamp = _probe_stamp(src, preload)
    if os.path.isfile(exe):
        try:
            with open(exe + ".sha256") as f:
                current = f.read().strip() == stamp
        except FileNotFoundError:
            current = os.path.getmtime(exe) >= os.path.getmtime(src)
        if current:
            return exe
    if not os.access(SDK_GCC, os.X_OK):
        raise Error(
            f"no {SDK_GCC} to build guest/helpers/lls/lls-probe.c"
            + (
                f", and {os.path.relpath(exe, tree.top)} was not made from it: build it where the SDK is "
                "(its next LLS EEPROM does) and sync it here (host/scripts/sync-pi.sh)"
                if os.path.isfile(exe)
                else ""
            )
        )
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    r = subprocess.run(
        _probe_build(src, exe, preload),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if r.returncode:
        raise Error(f"lls-probe.c: {r.stdout.strip()}")
    os.replace(exe + ".new", exe)
    with open(exe + ".sha256.new", "w") as f:
        f.write(stamp + "\n")
    os.replace(exe + ".sha256.new", exe + ".sha256")
    return exe


def _guest_preamble(extra_env=None):
    """The start of a guest command: the programs' environment (the firmware's PATH, which holds the
    initramfs's /bin and /sbin too) and bounded, which runs its arguments in the chroot under
    GUEST_TIMEOUT and, if stopped there, says so on stderr (GUEST_STOPPED) and ends the command."""
    text = (
        "export LANG=C LD_LIBRARY_PATH=/lib:/usr/lib PATH="
        + GUEST_PATH
        + "".join(f" {key}={value}" for key, value in HEAP_ENV)
        + "\n"
    )
    for key, value in (extra_env or {}).items():
        text += "export " + key + "=" + shlex.quote(value) + "\n"
    text += f"""bounded() {{
    start=$(cut -d. -f1 /proc/uptime)
    rc=0
    timeout {GUEST_TIMEOUT} chroot /root "$@" || rc=$?
    if [ "$rc" -ne 0 ] && [ $(($(cut -d. -f1 /proc/uptime) - start)) -ge {GUEST_TIMEOUT} ]; then
        echo "{GUEST_STOPPED}${{1##*/}}: no exit in {GUEST_TIMEOUT} s, stopped" >&2
        exit 124
    fi
    return "$rc"
}}
"""
    return text


def _guest_command(sysroot, argv, extra_env=None):
    """The guest command that runs argv (paths in sysroot, the guest's /root) bounded."""
    guest_argv = [a.removeprefix(sysroot) if a.startswith(sysroot + "/") else a for a in argv]
    return _guest_preamble(extra_env) + "bounded " + shlex.join(guest_argv) + "\n"


def _run_guest(sysroot, cmdline, tmp, argv, tree, extra_env=None):
    """Run unchanged ARM firmware under our 4 KiB kernel on larger-page hosts."""
    return _guest_request(sysroot, cmdline, tmp, _guest_command(sysroot, argv, extra_env), tree)


def _guest_request(sysroot, cmdline, tmp, command, tree, eeprom=None, timeout=120):
    """Execute one bounded preparation transaction; optional EEPROM uses actual guest I2C. A
    program bounded stopped, or a guest not done in timeout s, is an Error with its stderr."""
    for name in ("proc", "dev", "tmp", "var/run", "var/log"):
        os.makedirs(os.path.join(sysroot, name), exist_ok=True)
    os.makedirs(os.path.join(tmp, "var/run"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "var/log"), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="prepare-", dir=os.path.dirname(tmp)) as request:
        shutil.copyfile(cmdline, os.path.join(request, "cmdline"))
        with open(os.path.join(request, "command"), "w") as f:
            f.write(command)
        accel = (
            "kvm"
            if platform.machine() == "aarch64" and os.access("/dev/kvm", os.R_OK | os.W_OK)
            else "tcg"
        )
        qemu, qemu_args = tree.qemu()
        cmd = [
            qemu,
            *qemu_args,
            "-machine",
            "virt,accel=" + accel,
            "-cpu",
            "host" if accel == "kvm" else "cortex-a57",
            "-m",
            "256",
            "-smp",
            "1",
            "-display",
            "none",
            "-nic",
            "none",
            "-monitor",
            "none",
            "-serial",
            "stdio",
            "-kernel",
            tree.build("Image"),
            "-initrd",
            tree.build("initramfs.cpio.gz"),
            "-append",
            "console=ttyAMA0 beanjar.prepare=1",
        ]
        if eeprom:
            cmd += [
                "-drive",
                f"if=none,id=prepare-eeprom,format=raw,file={eeprom}",
                "-device",
                "virtio-blk-pci,drive=prepare-eeprom",
            ]
        for tag, directory, readonly in (
            ("prepare-root", sysroot, True),
            ("prepare-request", request, False),
            ("prepare-tmp", tmp, False),
        ):
            cmd += [
                "-virtfs",
                f"local,path={directory},mount_tag={tag},security_model=none"
                + (",readonly=on" if readonly else ""),
            ]

        def stderr():
            try:
                with open(os.path.join(request, "stderr"), errors="replace") as f:
                    return f.read()
            except OSError:
                return ""

        try:
            r = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout
            )
        except subprocess.TimeoutExpired as e:
            # run() has killed QEMU and waited for it
            console = e.output or b""
            if isinstance(console, bytes):
                console = console.decode(errors="replace")
            tail = stderr().strip()[-1000:] or "(none)"
            raise Error(
                f"firmware preparation guest: no exit in {timeout} s, stopped; its stderr: {tail}; "
                f"console: {console.strip()[-1000:]}"
            ) from None
        status = os.path.join(request, "status")
        if r.returncode or not os.path.isfile(status):
            raise Error("firmware preparation guest failed: " + r.stdout[-2000:])
        with open(status) as f:
            rc = int(f.read())
        with open(os.path.join(request, "stdout")) as f:
            out = f.read()
        err = stderr()
        lines = err.rstrip("\n").split("\n")
        if rc == 124 and lines[-1].startswith(GUEST_STOPPED):
            what = lines[-1].removeprefix(GUEST_STOPPED)
            tail = "\n".join(lines[:-1]).strip()[-1000:] or "(none)"
            raise Error(f"{what}; its stderr: {tail}")
        return rc, out, err


def _helpers(bindir, osinfo=None):
    """bindir, the generators' whole PATH: initctl, which does nothing (the TV's upstart events
    nyxconfig-data-ready and hwconfig-data-ready have no consumer here), and where osinfo
    ({key: (exit status, output)} of the firmware's own nyx-cmd, _osinfo) is given, a nyx-cmd that
    replays those answers and fails for any other query. Host shells only, no other host program:
    the firmware's root has no /bin/sh, so qemu-arm runs the host's, which with PATH set looks in
    PATH alone."""
    shutil.rmtree(bindir, ignore_errors=True)
    os.makedirs(bindir)
    scripts = {"initctl": "exit 0\n"}
    if osinfo is not None:
        text = 'case "$*" in\n'
        for key, (rc, out) in sorted(osinfo.items()):
            pattern = shlex.quote("OSInfo query " + key)
            text += f"{pattern}) printf %s {shlex.quote(out)}; exit {rc} ;;\n"
        text += 'esac\necho "nyx-cmd $*: not answered in firmware preparation" >&2\nexit 1\n'
        scripts["nyx-cmd"] = text
    for name, body in scripts.items():
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(p, 0o755)


def _osinfo_files(root):
    """Of the firmware's root, the files its nyx-cmd needs to answer OSINFO_KEYS: nyx-cmd, its
    OSInfo plugin where it has one, the OSInfo module (none if it has no nyx-cmd)."""
    if root.read(NYX_CMD) is None:
        return ()
    plugin = (NYX_CMD_OSINFO,) if root.read(NYX_CMD_OSINFO) is not None else ()
    module = next((p for p in OSINFO_MODULES if root.read(p) is not None), None)
    return (NYX_CMD, *plugin, *((module,) if module else ()))


def _osinfo(sysroot, cmdline, tmp, bindir, tree=paths.TREE):
    """{key: (exit status, output)} of the firmware's own nyx-cmd OSInfo query for each OSINFO_KEYS,
    as a TV's tvconfig-gen gets them; None where the firmware has no nyx-cmd."""
    nyx_cmd = os.path.join(sysroot, NYX_CMD.lstrip("/"))
    if not os.path.isfile(nyx_cmd):
        return None
    _helpers(bindir)
    out = {}
    for key in OSINFO_KEYS:
        rc, text, _ = _run(
            sysroot, cmdline, tmp, [nyx_cmd, "OSInfo", "query", key], tree, bindir=bindir
        )
        out[key] = (rc, text)
    return out


def _run(sysroot, cmdline, tmp, argv, tree=paths.TREE, extra_env=None, bindir=None, timeout=120):
    """argv (paths in the firmware's root) under qemu-arm in bwrap: /proc/cmdline cmdline, /tmp
    the directory tmp, PATH bindir alone (_helpers; by default bin beside sysroot, made with
    initctl if missing); (exit status, stdout, stderr). Everything it starts dies with it. On
    larger-page hosts in the guest (_run_guest; bindir and timeout unused there)."""
    if _large_pages():
        return _run_guest(sysroot, cmdline, tmp, argv, tree, extra_env)
    tools = {t: shutil.which(t) for t in ("bwrap", "qemu-arm")}
    for tool, path in tools.items():
        if not path:
            raise Error(f"{tool} not found (qemu-user, bubblewrap)")
    if bindir is None:
        bindir = os.path.join(os.path.dirname(sysroot), "bin")
        if not os.path.isdir(bindir):
            _helpers(bindir)
    # Ombre's generator writes literal /var/run as well as the -d output path.
    # QEMU path translation and the host /var/run -> /run alias both see private data.
    runtime = os.path.join(tmp, "var/run")
    os.makedirs(runtime, exist_ok=True)
    os.makedirs(os.path.join(sysroot, "var/run"), exist_ok=True)
    cmd = [
        tools["bwrap"],
        # a pid namespace: what the program leaves running dies with it (bwrap's init)
        "--unshare-pid",
        "--die-with-parent",
        "--bind",
        "/",
        "/",
        # a private /dev (null, zero, urandom, tty, empty shm): the programs syslog() to /dev/log,
        # which blocks for good on a host socket nothing drains (a chroot's), and use /dev/shm
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--bind",
        cmdline,
        "/proc/cmdline",
        "--bind",
        tmp,
        "/tmp",
        "--bind",
        runtime,
        "/run",
        "--bind",
        runtime,
        os.path.join(sysroot, "var/run"),
        tools["qemu-arm"],
        "-L",
        sysroot,
        *(a for key, value in HEAP_ENV for a in ("-E", key + "=" + value)),
        "-E",
        "LD_LIBRARY_PATH=" + sysroot + "/lib:" + sysroot + "/usr/lib",
    ]
    for key, value in (extra_env or {}).items():
        cmd += ["-E", key + "=" + value]
    cmd += argv
    # qemu-arm hands its environment to the program: none of the host's (LD_LIBRARY_PATH)
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={"PATH": os.path.abspath(bindir), "LANG": "C"},
        start_new_session=True,
    )
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        name = os.path.basename(argv[0]) if argv else "?"
        tail = err.strip()[-1000:] or "(none)"
        raise Error(f"{name}: no exit in {timeout} s, stopped; its stderr: {tail}") from None
    return p.returncode, out, err


def parse_records(text):
    """[{name, offset, region, flag, size, mark_offset, mark_size, record, magic}] of the probe's
    'db' lines."""
    out = []
    for line in text.splitlines():
        f = line.split()
        if not f or f[0] != "db":
            continue
        if len(f) != 10:
            raise Error(f"probe: {line!r}")
        out.append(
            dict(
                name=f[1],
                offset=int(f[2]),
                region=int(f[3]),
                flag=int(f[4]),
                size=int(f[5]),
                mark_offset=int(f[6]),
                mark_size=int(f[7]),
                record=bytes.fromhex(f[8]) if f[8] != "-" else b"",
                magic=bytes.fromhex(f[9]) if f[9] != "-" else b"",
            )
        )
    if not out:
        raise Error("probe: no DBs")
    return out


def place(records):
    """The 32 KiB image: an erased chip (0xFF) with each DB written as initPlugInDB writes a
    default (0x115f2-0x11678): the record, its valid mark's bytes 0xFF, at the region's offset,
    then the mark there. The checks are initPlugInDB's (a record no larger than its region, the
    mark inside the record)."""
    image = bytearray(b"\xff" * SIZE)
    spans = []
    for d in records:
        if len(d["record"]) != d["size"] or len(d["magic"]) != d["mark_size"]:
            raise Error(f"{d['name']}: the record or mark is not its size")
        if d["size"] > d["region"] or d["mark_offset"] + d["mark_size"] > d["size"]:
            raise Error(
                f"{d['name']}: record {d['size']} B, region {d['region']} B, mark at "
                f"{d['mark_offset']}+{d['mark_size']}"
            )
        if d["offset"] + d["region"] > SIZE:
            raise Error(f"{d['name']}: region 0x{d['offset']:x}+0x{d['region']:x} past the chip")
        for name, a, b in spans:
            if d["offset"] < b and a < d["offset"] + d["region"]:
                raise Error(f"{d['name']} overlaps {name}")
        spans.append((d["name"], d["offset"], d["offset"] + d["region"]))
        rec = bytearray(d["record"])
        rec[d["mark_offset"] : d["mark_offset"] + d["mark_size"]] = b"\xff" * d["mark_size"]
        image[d["offset"] : d["offset"] + d["size"]] = rec
        at = d["offset"] + d["mark_offset"]
        image[at : at + d["mark_size"]] = d["magic"]
    return bytes(image)


def parse_items(text):
    """[{db, item, offset, size, data}] of the probe's 'item' lines"""
    out = []
    for line in text.splitlines():
        f = line.split()
        if not f or f[0] != "item":
            continue
        if len(f) != 6:
            raise Error(f"probe: {line!r}")
        out.append(
            dict(db=f[1], item=f[2], offset=int(f[3]), size=int(f[4]), data=bytes.fromhex(f[5]))
        )
    return out


def place_items(image, records, items):
    """image with each item written over its DB's record at the DB's offset + the item's (as LLS's
    setData writes one item, LLSController::getItem's region base + item offset), inside the
    record the default wrote"""
    image = bytearray(image)
    dbs = {d["name"]: d for d in records}
    for it in items:
        d = dbs.get(it["db"])
        if (
            not d
            or len(it["data"]) != it["size"]
            or it["offset"] < d["mark_offset"] + d["mark_size"]
            or it["offset"] + it["size"] > d["size"]
        ):
            raise Error(
                f"{it['db']}.{it['item']}: item at {it['offset']}+{it['size']} is not in the record"
            )
        at = d["offset"] + it["offset"]
        image[at : at + it["size"]] = it["data"]
    return bytes(image)


def board_cmdline(target, tree=paths.TREE, broadcast=None, debug_mode=None, model=None):
    """The board's words as guest/initramfs/rootfs/init appends them to /proc/cmdline (comment lines
    left out, one line): the board of the broadcast standard broadcast, or of the retail model
    model (targets.board_cmdline), its
    debugMode= the number debug_mode when given (the VM's debug_mode setting, nvm.DEBUG_MODES)."""
    try:
        return " ".join(nvm.board_words(target, tree, broadcast, debug_mode, model))
    except nvm.Error as e:
        raise Error(str(e)) from None


# The factory DB's items a factory line programs from the board's own words (factorymanager's
# controller_cmd_modelnameSerialNum, the jig's command, sets both): the board line's word, the item
FACTORY_STRINGS = (("modelName", "modelname"), ("serialNum", "serialnumber"))
# Items the factory's last station leaves on every set, whatever the board: the In-Stop is
# done. devicereset's setInstopCompleted writes system instop_completed through LLS's setData as
# a JSON boolean. A blank chip's default record says false, a set whose In-Stop is still to come,
# and notificationmgr, tts and fancontroller act on it.
FACTORY_DONE = (("bool", "system", "instop_completed", "true"),)
# Items a set's own services keep in sync with the board, as they stand when it leaves the factory
# (8. above); '?': a firmware without the item has none
SYNCED = (("?number", "panel", "panelMakerCode", str(ord("X"))),)


def _country_items(country):
    """The probe's arguments for the factory DB's countryName (7. above), none without a country."""
    return ["string", "factory", "countryName", country] if country else []


def _board_items(cmdline, country=None):
    """Arguments for the firmware's item conversions, shared by both storage interfaces."""
    words = dict(w.split("=", 1) for w in cmdline.split() if "=" in w)
    mode = words.get("debugMode", "")
    if not mode.isdigit():
        raise Error("the board's command line has no debugMode=N")
    args = ["debugstatus", mode]
    for word, item in FACTORY_STRINGS:
        if words.get(word):
            args += ["string", "factory", item, words[word]]
    for n, value in enumerate(
        words.get("ToolOpt", "").split(":") if words.get("ToolOpt") else (), 1
    ):
        args += ["string", "factory", f"toolOption{n}Value", str(int(value))]
    for done in FACTORY_DONE + SYNCED:
        args += list(done)
    return args + _country_items(country)


def generate_nyx(fw, target, cmdline, work, tree=paths.TREE, say=print, country=None):
    """Stock NYX LLS initializes an erased EEPROM through the existing guest I2C driver.

    The module probe enumerates and converts board items after stock initialization.
    Its metadata validates the disk; no firmware offsets or defaults are supplied here.
    """
    sysroot, tmp = os.path.join(work, "root"), os.path.join(work, "tmp")
    for name in ("var/run/tvconfig", "var/log"):
        os.makedirs(os.path.join(tmp, name), exist_ok=True)
    os.makedirs(os.path.join(sysroot, "probe"), exist_ok=True)
    shutil.copy(probe(tree), os.path.join(sysroot, "probe", "lls-probe"))
    cmdfile = os.path.join(work, "cmdline")
    with open(cmdfile, "w") as f:
        # Stock checkFactoryMode enables factory defaults only with this token.
        f.write(cmdline + " factory=1\n")
    eeprom = os.path.join(work, "eeprom.img")
    with open(eeprom, "wb") as f:
        f.write(b"\xff" * SIZE)
    params = [p for p in targets.soc(target).lgemu if p.startswith(("i2c_buses=", "i2c_dev="))]
    if not any(p.startswith("i2c_dev=") and "nvm:" in p for p in params):
        raise Error("NYX preparation needs the board's Linux I2C EEPROM parameters")
    command = "set -e\n" + _guest_preamble()
    command += "insmod /lib/modules/lgemu.ko nvm_disk=/dev/vda " + shlex.join(params) + "\n"
    for g in GENERATORS:
        command += "bounded " + shlex.join([g, "-A", "-d", TVCONFIG]) + " >&2\n"
    command += """chroot /root /usr/sbin/lowlevelstorage >/prepare-tmp/lowlevelstorage.stdout 2>&1 &
lls_pid=$!
cleanup() { kill -TERM "$lls_pid" 2>/dev/null || true; sleep 1; kill -KILL "$lls_pid" 2>/dev/null || true; wait "$lls_pid" 2>/dev/null || true; }
trap cleanup EXIT
count=0
while ! grep -q 'initConfigdData:.*] end' /prepare-tmp/var/log/lowlevelstorage.log 2>/dev/null; do
    if ! kill -0 "$lls_pid" 2>/dev/null || [ "$count" -ge 40 ]; then
        cat /prepare-tmp/lowlevelstorage.stdout >&2
        cat /prepare-tmp/var/log/lowlevelstorage.log >&2 2>/dev/null || true
        exit 1
    fi
    sleep 1
    count=$((count + 1))
done
cleanup
trap - EXIT
"""
    command += (
        "bounded "
        + shlex.join(["/probe/lls-probe", NYX_LLS, *_board_items(cmdline, country)])
        + "\n"
    )
    rc, out, err = _guest_request(sysroot, cmdfile, tmp, command, tree, eeprom=eeprom)
    if rc:
        raise Error(f"NYX preparation: exit {rc}: {err.strip()[-1500:]}")
    records = parse_records(out)
    place(records)  # Check firmware-owned region and mark bounds before accepting the disk.
    with open(eeprom, "rb") as f:
        image = f.read()
    if len(image) != SIZE:
        raise Error("NYX preparation produced an invalid EEPROM size")
    for d in records:
        at = d["offset"] + d["mark_offset"]
        if image[at : at + d["mark_size"]] != d["magic"]:
            raise Error(f"NYX preparation did not initialize {d['name']}")
    jsons = {}
    for rel in ("nyx/tv.nyx.json", "hwoption/tv.hw.json"):
        with open(os.path.join(tmp, "var/run/tvconfig", rel)) as f:
            jsons[os.path.basename(rel)] = f.read()
    return place_items(image, records, parse_items(out)), out, jsons


def generate(fw, target, cmdline, work, tree=paths.TREE, say=print, country=None):
    """Run the generators and the probe in work (a scratch directory); (image, probe output, the
    tvconfig JSONs {name: text}). country: the factory DB's countryName (_country_items)."""
    sysroot = os.path.join(work, "root")
    tmp = os.path.join(work, "tmp")
    os.makedirs(os.path.join(tmp, TVCONFIG.removeprefix("/tmp/")), exist_ok=True)
    os.makedirs(os.path.join(sysroot, "probe"), exist_ok=True)
    shutil.copy(probe(tree), os.path.join(sysroot, "probe", "lls-probe"))
    cmdfile = os.path.join(work, "cmdline")
    with open(cmdfile, "w") as f:
        f.write(cmdline + "\n")
    lls = targets.release(target).nvm.lls
    bindir = os.path.join(work, "bin")
    if not _large_pages():  # the guest's generators ask the firmware's nyx-cmd themselves
        _helpers(bindir, _osinfo(sysroot, cmdfile, tmp, bindir, tree))
    for g in GENERATORS:
        rc, out, err = _run(
            sysroot,
            cmdfile,
            tmp,
            [os.path.join(sysroot, g.lstrip("/")), "-A", "-d", TVCONFIG],
            tree,
            bindir=bindir,
        )
        if rc:
            raise Error(f"{g}: exit {rc}: {(err or out).strip()[-400:]}")
    jsons = {}
    for rel in ("nyx/tv.nyx.json", "hwoption/tv.hw.json"):
        p = os.path.join(tmp, TVCONFIG.removeprefix("/tmp/"), rel)
        if not os.path.isfile(p):
            raise Error(f"no {TVCONFIG}/{rel} from the generators")
        with open(p) as f:
            jsons[os.path.basename(rel)] = f.read()
    mode = next((w.split("=", 1)[1] for w in cmdline.split() if w.startswith("debugMode=")), None)
    if mode is None or not mode.isdigit():
        raise Error("the board's command line has no debugMode=N")
    words = dict(w.split("=", 1) for w in cmdline.split() if "=" in w)
    strings = []
    for word, item in FACTORY_STRINGS:
        if words.get(word):
            strings += ["string", "factory", item, words[word]]
    # the jig's tool options: each ToolOpt= word, as a decimal string, in toolOption<n>Value
    for n, value in enumerate(
        words.get("ToolOpt", "").split(":") if words.get("ToolOpt") else (), 1
    ):
        strings += ["string", "factory", f"toolOption{n}Value", str(int(value))]
    for done in FACTORY_DONE + SYNCED:
        strings += list(done)
    strings += _country_items(country)
    rc, out, err = _run(
        sysroot,
        cmdfile,
        tmp,
        [os.path.join(sysroot, "probe", "lls-probe"), lls, "debugstatus", mode, *strings],
        tree,
        bindir=bindir,
    )
    if rc and "cannot dynamically load position-independent executable" in err:
        shutil.copy(probe(tree, preload=True), os.path.join(sysroot, "probe", "lls-probe.so"))
        rc, out, err = _run(
            sysroot,
            cmdfile,
            tmp,
            [os.path.join(sysroot, lls.lstrip("/")), lls, "debugstatus", mode, *strings],
            tree,
            extra_env={"LD_PRELOAD": "/probe/lls-probe.so"},
            bindir=bindir,
        )
    if rc:
        raise Error(f"lls-probe: exit {rc}: {err.strip()[-400:]}")
    records = parse_records(out)
    return place_items(place(records), records, parse_items(out)), out, jsons


def tvconfig(fw, target, cmdlines, tree=paths.TREE, jobs=8, groups=False):
    """[(tv.hw.json, tv.nyx.json, the generators' output)] of each command line in cmdlines, as
    W20L's tvconfig-gen.service makes them (nyx-option-gen -A, then hw-option-gen -A), the JSONs
    as dicts (None where a generator wrote none). The LLS-era board values are decoded
    with it. groups: each tuple also has the country group the board's
    libdile_boardinfo gives that line (lls-probe group; None if it gave none)."""
    import json
    from concurrent.futures import ThreadPoolExecutor

    os.makedirs(tree.cache("lls"), exist_ok=True)
    work = tempfile.mkdtemp(prefix="work-", dir=tree.cache("lls"))
    try:
        sysroot = os.path.join(work, "root")
        # the probe NEEDs libdl, which the generators do not
        root = Root(fw, target, tree)
        modules = (
            tuple(p for p in NYX_MODULES if root.read(p) is not None) if root.read(NYX_LLS) else ()
        )
        extract(
            root,
            (
                *GENERATORS,
                *modules,
                *_osinfo_files(root),
                *(("/lib/libdl.so.2",) if groups else ()),
            ),
            DATA,
            sysroot,
        )
        guest = _large_pages()
        if guest:
            _shell(root, sysroot)
        if groups:
            os.makedirs(os.path.join(sysroot, "probe"), exist_ok=True)
            shutil.copy(probe(tree), os.path.join(sysroot, "probe", "lls-probe"))

        def one(k):
            d = os.path.join(work, str(k))
            tmp = os.path.join(d, "tmp")
            os.makedirs(os.path.join(tmp, TVCONFIG.removeprefix("/tmp/")))
            cmdfile = os.path.join(d, "cmdline")
            with open(cmdfile, "w") as f:
                f.write(cmdlines[k] + "\n")
            text = ""
            bindir = os.path.join(d, "bin")
            if not guest:
                _helpers(bindir, _osinfo(sysroot, cmdfile, tmp, bindir, tree))
            for g in GENERATORS:
                _, out, err = _run(
                    sysroot,
                    cmdfile,
                    tmp,
                    [os.path.join(sysroot, g.lstrip("/")), "-A", "-d", TVCONFIG],
                    tree,
                    bindir=bindir,
                )
                text += out + err
            got = []
            for rel, key in (("hwoption/tv.hw.json", "tv.hw"), ("nyx/tv.nyx.json", "tv.nyx")):
                p = os.path.join(tmp, TVCONFIG.removeprefix("/tmp/"), rel)
                try:
                    with open(p) as f:
                        got.append(json.load(f).get(key))
                except (OSError, ValueError):
                    got.append(None)
            if not groups:
                return got[0], got[1], text
            _, out, err = _run(
                sysroot,
                cmdfile,
                tmp,
                [os.path.join(sysroot, "probe", "lls-probe"), "group"],
                tree,
                bindir=bindir,
            )
            f = out.split()
            grp = int(f[1]) if len(f) == 3 and f[0] == "group" and f[2] == "0" else None
            return got[0], got[1], text + out + err, grp

        with ThreadPoolExecutor(jobs) as ex:
            return list(ex.map(one, range(len(cmdlines))))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def image(
    fw,
    fw_name,
    target,
    tree=paths.TREE,
    say=print,
    serial=None,
    broadcast=None,
    debug_mode=None,
    country=None,
    model=None,
):
    """The programmed 32 KiB image (bytes) for a new chip of target's board on the firmware fw
    (fw_name its name, the cache's directory): build/lls/<fw_name>/<key>/eeprom.img, made if
    missing. broadcast: the board's broadcast standard (targets.board_broadcast); model: the retail
    model whose board it is (targets.board_model), if the VM chose one."""
    with open(
        os.path.join(
            cache_dir(
                fw,
                fw_name,
                target,
                tree,
                say,
                serial=serial,
                broadcast=broadcast,
                debug_mode=debug_mode,
                country=country,
                model=model,
            ),
            "eeprom.img",
        ),
        "rb",
    ) as f:
        return f.read()


def debug_status_item(image, text):
    """image (a programmed chip) with its system DB's debugstatus item from text, the probe's
    output for the board line with the wanted debugMode= (records.txt of cache_dir; the VM's
    prepared board data keeps it): the item LLS's own LLSSystemDB::encryptDebugstatus makes, placed
    as place_items places an item. Nothing else of the chip changes."""
    items = [it for it in parse_items(text) if (it["db"], it["item"]) == ("system", "debugstatus")]
    if len(items) != 1:
        raise Error("the probe's output has no system debugstatus item")
    return place_items(image, parse_records(text), items)


def default_records(fw, fw_name, target, tree=paths.TREE, say=print, broadcast=None, model=None):
    """LLS's own default records of target's board (parse_records of the probe's output): what
    initPlugInDB writes to a blank region, before the items the factory line writes."""
    with open(
        os.path.join(
            cache_dir(fw, fw_name, target, tree, say, broadcast=broadcast, model=model),
            "records.txt",
        )
    ) as f:
        return parse_records(f.read())


OPTION_TABLE = "/etc/factorymanager/db/optionTable.json"


def tool_option(fw, target, llsname, tree=paths.TREE, broadcast=None, model=None):
    """The board's value of the tool option item llsname (for example "localKeyType"), decoded as
    factorymanager decodes it: the firmware's own optionTable.json gives the item's word
    (toolOption<llsidx>), bit offset, width and value names (itemlist), and the board's ToolOpt=
    the words. The value's name, its number if the item has no names; None if the firmware has no
    such table or item, or the board no such word."""
    import json
    import re

    blob = Root(fw, target, tree).read(OPTION_TABLE)
    if blob is None:
        return None
    # factorymanager's JSON has a comma before each closing brace
    table = json.loads(re.sub(r",(\s*[}\]])", r"\1", blob.decode()))
    words = dict(
        w.split("=", 1)
        for w in board_cmdline(target, tree, broadcast, model=model).split()
        if "=" in w
    ).get("ToolOpt", "")
    words = [int(w) for w in words.split(":") if w]
    for word in table.get("lls", {}).get("tooloptions", ()):
        for item in word.get("subitems", ()):
            if item.get("llsname") != llsname:
                continue
            index = word["llsidx"] - 1
            if not 0 <= index < len(words):
                return None
            value = (words[index] >> item["offset"]) & ((1 << item["size"]) - 1)
            names = item.get("itemlist") or []
            return names[value] if value < len(names) else value
    return None


TOOLOPTION_LAYOUT = "/etc/factorymanager/db/factorymanager.db.tooloption.json"
FACTORYMANAGER = "/usr/sbin/factorymanager"


def elf_str_enum(data, name):
    """{name: value} of the 32-bit ELF data's dynamic symbol name, a {const char *name, u32 value}
    array ending in a NULL name (factorymanager's *_STRING_ENUM tables); None without the symbol."""
    (shoff,) = struct.unpack_from("<I", data, 32)
    shentsize, shnum = struct.unpack_from("<HH", data, 46)
    sections = [
        struct.unpack_from("<IIIIIIIIII", data, shoff + k * shentsize) for k in range(shnum)
    ]
    (e_phoff,) = struct.unpack_from("<I", data, 28)
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 42)
    loads = [struct.unpack_from("<IIIIII", data, e_phoff + k * e_phentsize) for k in range(e_phnum)]

    def at(addr):
        for p_type, p_offset, p_vaddr, _, p_filesz, _ in loads:
            if p_type == 1 and p_vaddr <= addr < p_vaddr + p_filesz:
                return p_offset + addr - p_vaddr
        raise Error(f"address 0x{addr:x} in no segment")

    def cstr(off):
        return data[off : data.index(b"\0", off)].decode()

    for sh in sections:
        if sh[1] != 11:  # SHT_DYNSYM
            continue
        strtab = sections[sh[6]][4]
        for off in range(sh[4], sh[4] + sh[5], 16):
            st_name, st_value, st_size = struct.unpack_from("<III", data, off)
            if cstr(strtab + st_name) != name:
                continue
            out, base = {}, at(st_value)
            for k in range(0, st_size - 7, 8):
                ptr, value = struct.unpack_from("<II", data, base + k)
                if not ptr:
                    break
                out[cstr(at(ptr))] = value
            return out
    return None


def local_key(fw, target, tree=paths.TREE, broadcast=None, model=None):
    """The board's model's local key (tv.model.localKeyType: "joystick", "onekey", "ninekey",
    "sevenkey"), decoded from the board's ToolOpt= as the firmware's factorymanager does: with its
    option table (optionTable.json, tool_option) where it has one, else (webOS 5 and 6) with its
    tool option layout (factorymanager.db.tooloption.json: toolOpt<N>'s localKey offset and mask)
    and the names of its LOCALKEY_TYPE_STRING_ENUM; on a tvservice release (webOS 1 to 4) as its
    tvservice does, with the release's Nvm.local_key. None where the firmware has none of these."""
    words = dict(
        w.split("=", 1)
        for w in board_cmdline(target, tree, broadcast, model=model).split()
        if "=" in w
    ).get("ToolOpt", "")
    words = [int(w) for w in words.split(":") if w]
    spec = targets.release(target).nvm.local_key
    if isinstance(spec, str):
        return spec
    if spec:
        if not 0 < spec.word <= len(words):
            return None
        value = (words[spec.word - 1] >> spec.offset) & ((1 << spec.width) - 1)
        return spec.names[value] if value < len(spec.names) else None
    value = tool_option(fw, target, "localKeyType", tree, broadcast, model)
    if value is not None:
        return value if isinstance(value, str) else None
    return _layout_option(fw, target, words, "localKey", "LOCALKEY_TYPE_STRING_ENUM", tree)


def _layout_option(fw, target, words, field, enum, tree=paths.TREE):
    """The board's value (words: its ToolOpt= words) of the tool option field as webOS 5 and 6's
    factorymanager decodes it: toolOpt<N>'s field offset and mask in its tool option layout
    (factorymanager.db.tooloption.json), named by its enum table (elf_str_enum). None where the
    firmware has neither, or the board not the word."""
    import json
    import re

    root = Root(fw, target, tree)
    blob = root.read(TOOLOPTION_LAYOUT)
    if blob is None:
        return None
    layout = json.loads(re.sub(r",(\s*[}\]])", r"\1", blob.decode()))
    found = next(
        (
            (int(word[len("toolOpt") :]), f[field])
            for word, f in layout.items()
            if word.startswith("toolOpt") and isinstance(f, dict) and field in f
        ),
        None,
    )
    elf = root.read(FACTORYMANAGER)
    names = elf_str_enum(elf, enum) if found and elf else None
    if not names:
        return None
    index, spec = found
    if not 0 < index <= len(words):
        return None
    value = (words[index - 1] >> spec["offset"]) & spec["mask"]
    return next((n for n, v in names.items() if v == value), None)


def digital_eye(fw, target, tree=paths.TREE, broadcast=None, model=None):
    """The board's model's ambient light sensor option (tv.model.digitalEye: "off",
    "eye_sensor", "rgb_sensor" or "OTP_eyeSensor"), decoded from the board's ToolOpt= as the
    firmware's factorymanager does (as local_key: its optionTable.json, else its tool option layout
    and DIGITALEYE_STRING_ENUM). None where the firmware has neither (before webOS 5)."""
    value = tool_option(fw, target, "digitalEye", tree, broadcast, model)
    if value is not None:
        return value if isinstance(value, str) else None
    words = dict(
        w.split("=", 1)
        for w in board_cmdline(target, tree, broadcast, model=model).split()
        if "=" in w
    ).get("ToolOpt", "")
    words = [int(w) for w in words.split(":") if w]
    return _layout_option(fw, target, words, "DigitalEye", "DIGITALEYE_STRING_ENUM", tree)


def motion_sensor(fw, target, tree=paths.TREE, broadcast=None, model=None):
    """The board's model's motion sensor option (tv.model.supportMotionDetectSensor: "off",
    "ToF_TBD_22Y" or "CAM_ART&R2_21Y"; a number where the firmware's item is one bit, as N21D's),
    decoded from the board's ToolOpt= by the firmware's optionTable.json (tool_option). None where
    the firmware has no such item."""
    return tool_option(fw, target, "supportMotionDetectSensor", tree, broadcast, model)


def tool_type(fw, target, tree=paths.TREE, broadcast=None, model=None):
    """The board's model's tool type (tv.model.toolType: "C2", "LX3Q", ...), decoded from the
    board's ToolOpt= by the firmware's optionTable.json (tool_option). None where the firmware has
    no such item."""
    value = tool_option(fw, target, "toolType", tree, broadcast, model)
    return value if isinstance(value, str) else None


def panel_rate(cdir):
    """The panel's refresh in Hz of the board whose run cache_dir made cdir: tv.hw.json's
    panelOutputFrameRate, as the firmware's own hw-option-gen decodes the board's hwopt= (the digit
    and its table differ between releases: d4 on webOS 5 and 6, d9 later, with 100 to 240 Hz).
    None where the JSON or the field is missing, or the value is no "<n>Hz"."""
    import json
    import re

    try:
        with open(os.path.join(cdir, "tv.hw.json")) as f:
            hw = json.load(f)
    except (OSError, ValueError):
        return None
    value = (hw.get("tv.hw") or {}).get("panelOutputFrameRate") if isinstance(hw, dict) else None
    m = re.fullmatch(r"(\d+)Hz", value) if isinstance(value, str) else None
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def cache_dir(
    fw,
    fw_name,
    target,
    tree=paths.TREE,
    say=print,
    serial=None,
    broadcast=None,
    debug_mode=None,
    country=None,
    model=None,
):
    """build/lls/<fw_name>/<key>, with eeprom.img, records.txt, the command line and the JSONs,
    made if missing; the board is the one for the broadcast standard broadcast
    (targets.board_broadcast), or the retail model model's (targets.board_model), its debugMode=
    the number debug_mode when given, its factory countryName country (the VM's, an alpha-3 code)
    when given."""
    cmdline = board_cmdline(target, tree, broadcast, debug_mode, model)
    if serial:
        cmdline = (
            " ".join(w for w in cmdline.split() if not w.startswith("serialNum="))
            + " serialNum="
            + serial
        )
    root = Root(fw, target, tree)
    lls = targets.release(target).nvm.lls
    # not under /tmp, which the runs get a fresh one of
    os.makedirs(tree.cache("lls"), exist_ok=True)
    work = tempfile.mkdtemp(prefix="work-", dir=tree.cache("lls"))
    try:
        data_files = DATA + tuple(p for p in FACTORY_DATA if root.read(p) is not None)
        # The SDK-built probe needs libdl.so.2 even when newer stock libc
        # provides dlopen directly and LLS no longer records that dependency.
        nyx = root.read(NYX_LLS) is not None
        modules = tuple(p for p in NYX_MODULES if root.read(p) is not None) if nyx else ()
        digests = extract(
            root,
            (lls, *GENERATORS, "/lib/libdl.so.2", *modules, *_osinfo_files(root)),
            data_files,
            os.path.join(work, "root"),
        )
        if nyx or _large_pages():
            # the guest's chroot: the generators' popen runs the firmware's own shell
            digests.update(_shell(root, os.path.join(work, "root")))
        if nyx:
            # These helpers execute the stock code; their changes must invalidate preparation.
            for name, path in (
                ("lls-probe", probe(tree)),
                ("Image", tree.build("Image")),
                ("initramfs", tree.build("initramfs.cpio.gz")),
                ("lgemu", tree.build("lgemu.ko")),
            ):
                with open(path, "rb") as f:
                    digests["beanjar/" + name] = hashlib.sha256(f.read()).hexdigest()
        h = hashlib.sha256(f"{VERSION}\n{cmdline}\n".encode())
        if country:
            h.update(f"countryName {country}\n".encode())
        for p in sorted(digests):
            h.update(f"{p} {digests[p]}\n".encode())
        key = h.hexdigest()[:16]
        cdir = tree.cache("lls", fw_name, key)
        if os.path.isfile(os.path.join(cdir, "eeprom.img")):
            return cdir
        # made once under its lock (<key>.lock beside it), as VMs of one firmware may start at once
        with paths.file_lock(cdir + ".lock"):
            if os.path.isfile(os.path.join(cdir, "eeprom.img")):
                return cdir
            say(
                f"EEPROM: LLS's default records from {fw_name} (firmware generators), cached in {os.path.relpath(cdir, tree.top)}"
            )
            data, out, jsons = (generate_nyx if nyx else generate)(
                fw, target, cmdline, work, tree, say, country
            )
            shutil.rmtree(cdir + ".new", ignore_errors=True)
            os.makedirs(cdir + ".new")
            for name, text in (("records.txt", out), ("cmdline", cmdline + "\n"), *jsons.items()):
                with open(os.path.join(cdir + ".new", name), "w") as f:
                    f.write(text)
            with open(os.path.join(cdir + ".new", "eeprom.img"), "wb") as f:
                f.write(data)
            shutil.rmtree(cdir, ignore_errors=True)
            os.replace(cdir + ".new", cdir)
            return cdir
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    """python3 -m beanjar.board.lls FIRMWARE_DIR: make (or find) the cached image of FIRMWARE_DIR's target
    and print its directory's records."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python3 -m beanjar.board.lls FIRMWARE_DIR", file=sys.stderr)
        return 2
    fw = os.path.abspath(argv[0])
    name = os.path.basename(fw.rstrip("/"))
    target = fwprobe.firmware_target(fw, name)
    if not targets.release(target).nvm.lls:
        print(f"{targets.name(target)}: the EEPROM is not LLS's", file=sys.stderr)
        return 1
    try:
        data = image(fw, name, target, say=lambda s: print(s, file=sys.stderr))
    except Error as e:
        print(f"lls: {e}", file=sys.stderr)
        return 1
    print(f"{len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
