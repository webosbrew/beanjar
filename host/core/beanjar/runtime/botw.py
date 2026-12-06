# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot to webOS: a library VM staged for a bare-metal ROCK Pi 4A (RK3399), netbooted by U-Boot.

Nothing runs QEMU. The launcher makes everything of the VM's boot as for a start (launch.materialize:
the disks, the board data, the per-VM layer, the host share), and the QEMU command it would run says
which: each -drive is a disk (its serial, its file, read-only, snapshot or read-write), each -fsdev a
share (host, vm, out), -append the kernel command line. These are laid out as two trees:

  TFTP/                        what U-Boot fetches (tftpd's root)
    botw/<vm>/Image            the board kernel (build/rk3399/, option rk3399_kernel)
    botw/<vm>/initramfs.cpio.gz
    botw/<vm>/rk3399-rock-pi-4a.dtb
    pxelinux.cfg/01-<mac>      the entry U-Boot's `pxe get` finds by the board's MAC; an existing
                               file this did not write is kept, and the entry goes to 01-<mac>.botw
  NFS/<vm>/                    the directory the board's /init mounts (beanjar.netboot=SERVER:PATH)
    disks/<serial>             each disk, a file named by its serial (read-only ones hard-linked
                               where they can be, else copied; a state disk is copied once and
                               kept on the next staging, unless reset_state)
    disks.conf                 "<serial> rw|ro|snapshot" per disk
    host/, vm/                 the shares as the launcher made them (copies, symbolic links kept)
    out/                       the guest's output share, kept
    board/                     the board's own SSH server, which /init starts in the initial
                               namespace: dropbear (build/rk3399/, static), authorized_keys (the
                               staging user's public keys, ~/.ssh/*.pub), hostkeys/ (its host
                               keys, made on the board at the first login and kept),
                               remote-keys (the VM's remote's key names and IR codes, for the
                               board shell's board-key, guest/initramfs/src/board-input.c)

The kernel command line is the launcher's, without its console=, loglevel= (the board's boot is
read on its consoles) and webos.time_scale= (the board runs at native speed), with HDMI's console
(tty1), the board's serial console (ttyS2; the last, so /dev/console and the webOS console), loglevel=7
(network and NFS events show on both),
ip=dhcp and beanjar.netboot=. The guest's /init (guest/initramfs/rootfs/init) does the rest. The VM
is planned with the arm64 kernel and the native userland, which the board has (AArch32 EL0), and a
direct network: the board is on the LAN, with no proxy of the launcher's in front of it."""

import os
import shlex
import shutil

KERNEL_FILES = ("Image", "initramfs.cpio.gz", "rk3399-rock-pi-4a.dtb")
BOARD_SSHD = "dropbear"  # in the kernel directory, beside KERNEL_FILES
CONSOLE = "console=ttyS2,1500000"
EARLYCON = "earlycon=uart8250,mmio32,0xff1a0000"
# what the board's plan differs in from the VM's own start (qemu.py's variables)
PLAN_ENV = {"GUEST_KERNEL": "arm64", "USERLAND": "native", "ACCEL": "tcg", "NET_MODE": "direct"}
MARK = "# beanjar: botw stage"
SNAPSHOT_LIMIT = 64 << 20  # init copies a snapshot disk up to this into RAM (keep in step)


class Error(Exception):
    pass


def _opts(value):
    """QEMU's key=value,... (no escaped commas: the launcher writes none)."""
    out = {}
    for item in value.split(","):
        k, _, v = item.partition("=")
        out[k] = v
    return out


def parse_argv(argv):
    """(disks, shares, append) of the launcher's QEMU command: disks [(serial, file, mode)], mode
    ro, snapshot or rw; shares {id: path}; append, the kernel command line."""
    disks, shares, append = [], {}, None
    for k, v in zip(argv, argv[1:]):
        if k == "-drive":
            o = _opts(v)
            mode = (
                "ro"
                if o.get("readonly") == "on"
                else "snapshot"
                if o.get("snapshot") == "on"
                else "rw"
            )
            disks.append((o["id"], o.get("file", ""), mode))
        elif k == "-fsdev":
            o = _opts(v)
            shares[o["id"]] = o.get("path", "")
        elif k == "-append":
            append = v
    return disks, shares, append


def cmdline(append, server, path, words=()):
    """The board's kernel command line from the launcher's append."""
    keep = [
        w
        for w in shlex.split(append or "")
        if not w.startswith(("console=", "webos.time_scale=", "earlycon", "loglevel="))
    ]
    return " ".join(
        keep
        + [
            "console=tty1",
            CONSOLE,
            EARLYCON,
            "loglevel=7",
            "ip=dhcp",
            f"beanjar.netboot={server}:{path}",
            *words,
        ]
    )


def pxelinux(label, append):
    """The pxelinux.cfg entry (U-Boot's pxe): the kernel, initramfs and device tree of TFTP/botw/<label>/."""
    return (
        f"{MARK}\n"
        f"default {label}\nprompt 0\ntimeout 10\n"
        f"label {label}\n"
        f"\tlinux /botw/{label}/Image\n"
        f"\tinitrd /botw/{label}/initramfs.cpio.gz\n"
        f"\tfdt /botw/{label}/rk3399-rock-pi-4a.dtb\n"
        f"\tappend {append}\n"
    )


def pxe_name(mac):
    """01-<mac>, as U-Boot asks for it (lower case, dashes)."""
    parts = mac.lower().replace("-", ":").split(":")
    if len(parts) != 6 or not all(
        len(x) == 2 and all(c in "0123456789abcdef" for c in x) for x in parts
    ):
        raise Error(f"{mac}: not a MAC address")
    return "01-" + "-".join(parts)


def _same(a, b):
    try:
        sa, sb = os.stat(a), os.stat(b)
    except FileNotFoundError:
        return False
    return (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino) or (
        sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)
    )


def _place(src, dst, link=True):
    """dst as src: a hard link where they share a file system (link), else a copy (sparse), its
    mtime kept; nothing done if dst is that already."""
    if _same(src, dst):
        return "kept"
    tmp = dst + ".tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    if link:
        try:
            os.link(src, tmp)
            os.replace(tmp, dst)
            return "linked"
        except OSError:
            pass
    _copy_sparse(src, tmp)
    shutil.copystat(src, tmp)
    os.replace(tmp, dst)
    return "copied"


def _copy_sparse(src, dst):
    """A copy that keeps the holes of a sparse image (the state disks are mostly holes)."""
    block = 1 << 20
    with open(src, "rb") as f, open(dst, "wb") as g:
        while True:
            chunk = f.read(block)
            if not chunk:
                break
            if chunk.count(0) == len(chunk):
                g.seek(len(chunk), os.SEEK_CUR)
            else:
                g.write(chunk)
        g.truncate(f.tell())


def _copy_tree(src, dst):
    """dst afresh as a copy of src, symbolic links kept as they are (the guest resolves them)."""
    if os.path.lexists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=True)


def stage_nfs(disks, shares, nfs_dir, reset_state=False, say=print):
    """NFS/<vm>/ (the module's doc) from parse_argv's disks and shares."""
    for need in ("host", "vm", "out"):
        if need not in shares:
            raise Error(f"the launcher's command has no share {need}")
    ddir = os.path.join(nfs_dir, "disks")
    os.makedirs(ddir, exist_ok=True)
    conf, wanted = [], set()
    for serial, img, mode in disks:
        if not img or not os.path.isfile(img):
            say(f"disk {serial}: {img or 'no file'} is not a file; left out")
            continue
        dst = os.path.join(ddir, serial)
        wanted.add(serial)
        if mode == "rw":
            if os.path.exists(dst) and not reset_state:
                how = "kept (state)"
            else:
                _copy_sparse(img, dst + ".tmp")
                os.replace(dst + ".tmp", dst)
                how = "copied (state)"
        else:
            how = _place(img, dst)
        if mode == "snapshot" and os.path.getsize(img) > SNAPSHOT_LIMIT:
            say(
                f"disk {serial}: snapshot disk larger than {SNAPSHOT_LIMIT >> 20} MiB: read-only on the board"
            )
        conf.append(f"{serial} {mode}")
        say(f"disk {serial} ({mode}): {how}")
    for f in os.listdir(ddir):
        if f not in wanted and not f.endswith(".tmp"):
            os.unlink(os.path.join(ddir, f))
            say(f"disk {f}: removed (not a disk of the VM now)")
    _write(os.path.join(nfs_dir, "disks.conf"), "\n".join(conf) + "\n")
    _copy_tree(shares["host"], os.path.join(nfs_dir, "host"))
    _copy_tree(shares["vm"], os.path.join(nfs_dir, "vm"))
    os.makedirs(os.path.join(nfs_dir, "out"), exist_ok=True)
    os.makedirs(os.path.join(nfs_dir, "host", "out"), exist_ok=True)


def stage_board(kernel_dir, nfs_dir, pubkeys, say=print):
    """NFS/<vm>/board/ (the module's doc): the SSH server and the keys it accepts. pubkeys: the
    public key files; their lines are root's authorized_keys on the board. The host keys stay."""
    src = os.path.join(kernel_dir, BOARD_SSHD)
    if not os.path.isfile(src):
        raise Error(f"no {src}: build the board kernel (meson configure -Drk3399_kernel=enabled)")
    lines = []
    for p in pubkeys:
        with open(p) as f:
            lines += [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    if not lines:
        raise Error("no public key for the board's SSH server (~/.ssh/*.pub)")
    bdir = os.path.join(nfs_dir, "board")
    os.makedirs(os.path.join(bdir, "hostkeys"), exist_ok=True)
    tmp = os.path.join(bdir, BOARD_SSHD + ".tmp")
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o755)
    os.replace(tmp, os.path.join(bdir, BOARD_SSHD))
    _write(os.path.join(bdir, "authorized_keys"), "\n".join(lines) + "\n", 0o600)
    say(f"board shell: {len(lines)} key(s) from {', '.join(os.path.basename(p) for p in pubkeys)}")


def remote_keys(layout):
    """The board's remote-keys file for a remote layout (beanjar.devices.remote_layouts): a line
    "NAME 0xCODE" for each key name that sends a code, upper case, as `beanjar remote press` takes
    it (display.pipe.Remote.code: the last key of a name counts; a word that reads as a number is a
    code, so the digit keys are not named)."""

    def named(n):
        try:
            int(n, 0)
        except ValueError:
            return n.split() == [n]
        return False

    codes = {k.name.upper(): k.code for k in layout.keys}
    return "".join(f"{n} 0x{c:02x}\n" for n, c in codes.items() if c is not None and named(n))


def stage_remote_keys(nfs_dir, layout, say=print):
    """NFS/<vm>/board/remote-keys (the module's doc) for the VM's remote layout."""
    bdir = os.path.join(nfs_dir, "board")
    os.makedirs(bdir, exist_ok=True)
    text = remote_keys(layout)
    _write(os.path.join(bdir, "remote-keys"), text)
    say(f"board keys: the {layout.name} remote, {text.count(chr(10))} keys (board-key NAME)")


def _write(path, text, mode=0o644):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def stage_tftp(kernel_dir, tftp_dir, label, mac, append, say=print):
    """TFTP/ (the module's doc); returns the pxelinux file written."""
    kdir = os.path.join(tftp_dir, "botw", label)
    os.makedirs(kdir, exist_ok=True)
    for f in KERNEL_FILES:
        src = os.path.join(kernel_dir, f)
        if not os.path.isfile(src):
            raise Error(
                f"no {src}: build the board kernel (meson configure -Drk3399_kernel=enabled)"
            )
        dst = os.path.join(kdir, f)
        tmp = dst + ".tmp"
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)  # tftpd serves world-readable files only
        os.replace(tmp, dst)
    pdir = os.path.join(tftp_dir, "pxelinux.cfg")
    os.makedirs(pdir, exist_ok=True)
    path = os.path.join(pdir, pxe_name(mac))
    if os.path.exists(path):
        with open(path) as f:
            ours = f.readline().rstrip("\n") == MARK
        if not ours:
            say(f"{path}: not written by this stage, kept; the entry is {path}.botw")
            path += ".botw"
    _write(path, pxelinux(label, append))
    return path
