# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot to webOS: a library VM staged for a bare-metal ROCK Pi 4A (RK3399), netbooted by U-Boot.

Nothing runs QEMU. The launcher makes everything of the VM's boot as for a start (launch.materialize:
the disks, the board data, the per-VM layer, the host share), and the QEMU command it would run says
which: each -drive is a disk (its serial, its file, read-only, snapshot or read-write), each -fsdev a
share (host, vm, out), -append the kernel command line. These are laid out as two trees:

  TFTP/                        what U-Boot fetches (tftpd's root)
    botw/<vm>/Image.gz         the board kernel (build/rk3399/, option rk3399_kernel), gzip'd: U-Boot
                               unpacks it itself (booti), so less goes over TFTP
    botw/<vm>/initramfs.cpio.xz   the initramfs, one xz stream (the kernel's RD_XZ)
    botw/<vm>/rk3399-rock-pi-4a.dtb
    pxelinux.cfg/01-<mac>      the entry U-Boot's `pxe get` finds by the board's MAC; an existing
                               file this did not write is kept, and the entry goes to 01-<mac>.botw
  NFS/<vm>/                    the directory the board's /init mounts (beanjar.netboot=SERVER:PATH)
    disks/<serial>             each disk, a file named by its serial (read-only ones hard-linked
                               where they can be, else copied; a state disk is copied once and
                               kept on the next staging, unless reset_state)
    disks.conf                 "<serial> rw|ro|snapshot" per disk
    host/, vm/                 the shares as the launcher made them (copies, symbolic links kept),
                               vm/ without the secure-store snapshot (board_identity)
    identity/sestore.toml      the VM's identity/sestore.toml as it is, which the board's /init
                               reads at each boot (guest/initramfs/src/board-sestore.c)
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

import glob
import os
import shlex
import shutil

KERNEL_FILES = ("Image.gz", "initramfs.cpio.xz", "rk3399-rock-pi-4a.dtb")
BOARD_SSHD = "dropbear"  # in the kernel directory, beside KERNEL_FILES
CONSOLE = "console=ttyS2,1500000"
EARLYCON = "earlycon=uart8250,mmio32,0xff1a0000"
# HDMI's mode from the start (video=HDMI-A-1:WxH@60, video_word): the kernel's framebuffer (fb0,
# rockchipdrmfb) takes it, and webOS 5 and later size their compositor's screen from fb0
# (QT_QPA_EGLFS_FB); the sink's preferred mode (a capture card's 1280x720) drew their 1920x1080 OSD
# into a corner. The size is the VM's display's, which the launcher sizes from the model
# (targets.screen_resolution: the graphic plane, hwopt=), as egl-kms picks its mode later.
HDMI = "HDMI-A-1"
# A VM whose Weston needs the set's TV connector (queue, spacebuns: virtio_gpu.tv_connector=1,
# kernel patch 0020) gets the same on the board: dw-hdmi's connector becomes TV-1 (patch 0033),
# and video= names it so.
VM_TV_CONNECTOR = "virtio_gpu.tv_connector=1"
BOARD_TV_CONNECTOR = "dw_hdmi.tv_connector=1"
TV = "TV-1"
# Ctrl+Alt+Del on the board's keyboard: a clean reboot (guest/initramfs/rootfs/init; a guest does
# nothing for the key combination without this word)
CTRL_ALT_DEL = "beanjar.ctrl_alt_del=reboot"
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


def display_size(argv):
    """ "WxH" of the launcher's virtio-gpu display (its xres and yres: the model's screen,
    targets.screen_resolution), or None without one."""
    for k, v in zip(argv, argv[1:]):
        if k == "-device" and v.startswith("virtio-gpu"):
            o = _opts(v)
            if o.get("xres") and o.get("yres"):
                return f"{o['xres']}x{o['yres']}"
    return None


def video_word(size, tv=False):
    """The kernel's video= for HDMI at size ("WxH", 60 Hz), by the connector's name (TV-1 with
    the TV connector); () without a size."""
    return (f"video={TV if tv else HDMI}:{size}@60",) if size else ()


def tv_words(tv):
    """The board's word for the TV connector, when the VM has one."""
    return (BOARD_TV_CONNECTOR,) if tv else ()


def wants_tv(append):
    """Whether the launcher's command line gives the VM's display a TV connector."""
    return VM_TV_CONNECTOR in shlex.split(append or "")


def cmdline(append, server, path, words=(), size=None):
    """The board's kernel command line from the launcher's append."""
    tv = wants_tv(append)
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
            *tv_words(tv),
            *video_word(size, tv),
            "loglevel=7",
            "ip=dhcp",
            f"beanjar.netboot={server}:{path}",
            CTRL_ALT_DEL,
            *words,
        ]
    )


def pxelinux(label, append):
    """The pxelinux.cfg entry (U-Boot's pxe): the kernel, initramfs and device tree of TFTP/botw/<label>/."""
    return (
        f"{MARK}\n"
        f"default {label}\nprompt 0\ntimeout 10\n"
        f"label {label}\n"
        f"\tlinux /botw/{label}/Image.gz\n"
        f"\tinitrd /botw/{label}/initramfs.cpio.xz\n"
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


SESTORE_BIN = "etc/emulator/sestore.bin"  # the per-VM layer's snapshot (qemu.guest_layer)


def copy_sestore(src_identity, identity_dir, say=print):
    """identity_dir/sestore.toml (0700 directory, 0600 files) as src_identity's, unchanged, with
    the files its items name beside it (a relative `file` source); False if src_identity has none.
    An item file outside src_identity (an absolute path, ..) is refused."""
    from ..vm import sestore

    src = os.path.join(src_identity, sestore.CONFIG)
    if not os.path.lexists(src):
        return False
    try:
        data = sestore.document(src_identity)
        sestore.load(src_identity)
    except sestore.Error as e:
        raise Error(f"{src}: {e}") from None
    files = []
    for name, entry in data.get("items", {}).items():
        f = entry.get("file")
        if f is None:
            continue
        if os.path.isabs(f) or ".." in f.split("/"):
            raise Error(
                f"{src}: item {name}: only a file beside it (no absolute path, no ..) is copied"
            )
        files.append(f)
    os.makedirs(identity_dir, exist_ok=True)
    os.chmod(identity_dir, 0o700)
    for rel in [sestore.CONFIG] + files:
        dst = os.path.join(identity_dir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        fd = os.open(dst + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(os.path.join(src_identity, rel), "rb") as f, os.fdopen(fd, "wb") as g:
            shutil.copyfileobj(f, g)
        os.chmod(dst + ".tmp", 0o600)
        os.replace(dst + ".tmp", dst)
    say(
        f"secure store: {sestore.CONFIG} from {src_identity}"
        + (f" with {len(files)} item file(s)" if files else "")
    )
    return True


def fresh_sestore(identity_dir, target, say=print):
    """identity_dir/sestore.toml as a fresh VM of target gets it at its first launch
    (qemu.guest_layer): the second screen gateway's key where the release reads one, and the DVR
    key, newly made; nothing for a firmware that is not webOS. The board cannot make an RSA key,
    so the card's writer makes the file, and the board keeps it."""
    from ..firmware import targets
    from ..vm import keys, sestore

    if not target or targets.platform(target) != "webOS":
        return
    try:
        if targets.release(target).ssg_key:
            sestore.ensure_ssg(identity_dir)
        sestore.ensure_dvr_key(identity_dir)
    except (sestore.Error, keys.Error) as e:
        raise Error(f"{os.path.join(identity_dir, sestore.CONFIG)}: {e}") from None
    say(f"secure store: a new {sestore.CONFIG}, as a fresh VM's (its own keys)")


def board_identity(layer_dir, identity_dir, say=print):
    """The board reads identity_dir/sestore.toml itself at each boot (guest/initramfs/src/
    board-sestore.c; none is the fallback a fresh VM gets), so the per-VM layer copy layer_dir
    loses the launcher's snapshot (SESTORE_BIN). The second screen gateway's certificate in it
    (qemu.SSG_CERT_DIR), which only the host can make, is made again from identity_dir's SSG
    item, or removed without one: a sestore.toml changed later by hand keeps the certificate of
    this one until the entry is written again."""
    from ..vm import keys, sestore
    from . import qemu

    snapshot = os.path.join(layer_dir, SESTORE_BIN)
    if os.path.lexists(snapshot):
        os.unlink(snapshot)
    cert = os.path.join(layer_dir, qemu.SSG_CERT_DIR, "ssg.server.cert.pem")
    if os.path.lexists(cert):
        os.unlink(cert)
    try:
        _missing, items = sestore.load(identity_dir)
    except sestore.Error as e:
        raise Error(f"{os.path.join(identity_dir, sestore.CONFIG)}: {e}") from None
    if sestore.SSG in items:
        try:
            data = keys.ssg_cert_data(items[sestore.SSG])
        except keys.Error as e:
            raise Error(f"the second screen gateway's certificate: {e}") from None
        os.makedirs(os.path.dirname(cert), exist_ok=True)
        with open(cert, "wb") as f:
            f.write(data)
        os.chmod(cert, 0o644)
    if not os.path.lexists(os.path.join(identity_dir, sestore.CONFIG)):
        say(
            f"secure store: no {sestore.CONFIG}, the board's fallback (the synthetic model key only)"
        )


def stage_nfs(disks, shares, nfs_dir, reset_state=False, say=print, identity=None):
    """NFS/<vm>/ (the module's doc) from parse_argv's disks and shares; identity, the VM's
    identity directory, whose sestore.toml the board reads."""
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
    idir = os.path.join(nfs_dir, "identity")
    if os.path.lexists(idir):
        shutil.rmtree(idir)
    os.makedirs(idir, mode=0o700)
    if identity:
        copy_sestore(identity, idir, say=say)
    board_identity(os.path.join(nfs_dir, "vm"), idir, say=say)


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


# --- the card: a tree that boots raw EPKs from a menu (scripts/botw/card) ---
#
#   CARD/extlinux/extlinux.conf    U-Boot's standard boot finds it on the card's first partition
#   CARD/beanjar/Image.gz, initramfs.cpio.xz, rk3399-rock-pi-4a.dtb    the board kernel (KERNEL_FILES)
#   CARD/beanjar/board/            dropbear, authorized_keys, hostkeys/ (the board's SSH server)
#   CARD/beanjar/last              the entry the board booted last (written by the board)
#   CARD/beanjar/fw/<stem>/        an entry, for the EPK CARD/epk/<stem>.epk: what stage_nfs writes,
#                                  but the firmware's paks (read from the EPK on the board) and
#                                  the state disks (made on its first boot); the files are read by
#                                  guest/initramfs/board/bin/board-boot
#   CARD/beanjar/fw/<stem>/state/     the state disks, as a VM's state/ (kept)
#   CARD/beanjar/fw/<stem>/identity/  as a VM's identity/: sestore.toml, the secure store's items,
#                                  a VM's copied (card --sestore), else the entry's own, made as
#                                  a fresh VM's when the entry has none, and kept; the board reads
#                                  it at each boot, and without it uses the fallback store
#   CARD/epk/<stem>.epk            LG's EPK, as it is (the user's copy, or card --copy-epk)
#
# The same tree boots over NFS: beanjar.netboot=SERVER:PATH naming the tree.

CARD_LABEL = "beanjar"
CARD_DISK = "mmcblk1"  # the SD card: the device tree's mmc1 (guest/kernel/configs/rk3399.config)
# the kernel's own words, on the card's line (extlinux.conf) rather than an entry's
KERNEL_WORDS = ("rdinit=", "mem_sleep_default=", "panic=")


def entry_words(append):
    """An entry's words: the launcher's command line without what the board's line has."""
    return [
        w
        for w in shlex.split(append or "")
        if not w.startswith(
            (
                "console=",
                "webos.time_scale=",
                "earlycon",
                "loglevel=",
                "ip=",
                "beanjar.netboot=",
                "video=",
            )
            + KERNEL_WORDS
        )
    ]


def board_line(netboot, words=(), loglevel=4, size=None, tv=False):
    """The board's kernel command line for a card tree: beanjar.netboot= names where it is
    (card:DISK, or SERVER:PATH with ip=dhcp); the entries' words come later (board-boot). A
    kernel panic (/init ending among them) restarts the board after 10 s: nobody may be there
    to."""
    net = [] if netboot.startswith("card:") else ["ip=dhcp"]
    return " ".join(
        ["rdinit=/init", "mem_sleep_default=s2idle", "panic=10", "console=tty1", CONSOLE, EARLYCON,
         *tv_words(tv), *video_word(size, tv), f"loglevel={loglevel}", *net, f"beanjar.netboot={netboot}",
         CTRL_ALT_DEL, *words]
    )  # fmt: skip


def extlinux(append):
    """CARD/extlinux/extlinux.conf: one entry, booted at once (no menu: U-Boot's own would wait)."""
    return (
        f"# beanjar: botw card (scripts/botw/card)\n"
        f"default {CARD_LABEL}\nprompt 0\ntimeout 10\n"
        f"label {CARD_LABEL}\n"
        f"\tlinux /beanjar/Image.gz\n"
        f"\tinitrd /beanjar/initramfs.cpio.xz\n"
        f"\tfdt /beanjar/rk3399-rock-pi-4a.dtb\n"
        f"\tappend {append}\n"
    )


def epk_paks(epk, epkfs="epkfs"):
    """{pak file name: size} of an EPK, as epkfs lists its pak table (nothing is mounted)."""
    import subprocess

    try:
        r = subprocess.run([epkfs, "--list", epk], capture_output=True, text=True)
    except FileNotFoundError:
        raise Error(
            "no epkfs (webosbrew/epkfs) on the PATH: it reads the EPK's pak table"
        ) from None
    if r.returncode:
        raise Error(f"{epk}: epkfs --list: {r.stderr.strip() or r.returncode}")
    paks = {}
    for line in r.stdout.splitlines():
        f = line.split("\t")
        if len(f) >= 3 and f[0] == "pak":
            paks[f[1]] = int(f[2])
    if not paks:
        raise Error(f"{epk}: no paks in its table")
    return paks


def _inside(path, top):
    if not top:
        return False
    top = os.path.realpath(top)
    return os.path.realpath(path).startswith(top.rstrip("/") + "/")


def split_disks(disks, paks, fw_dir, fw_cache):
    """The disks of parse_argv as (from_epk [(serial, pak, size)], own [(serial, file, mode)],
    state [(serial, file)]): a read-only disk of the firmware directory must be a pak of the EPK
    as it is (same name and size); one the launcher made from the firmware (its firmware cache:
    LZ4P's SquashFS image, an uncompressed copy) is not in the EPK, and refused."""
    from_epk, own, state = [], [], []
    for serial, img, mode in disks:
        if mode == "rw":
            state.append((serial, img))
            continue
        if _inside(img, fw_dir):
            pak = os.path.basename(img)
            size = os.path.getsize(img)
            if paks.get(pak) != size:
                found = f"{paks[pak]} bytes" if pak in paks else "no such pak"
                raise Error(
                    f"disk {serial}: {img} ({size} bytes) is not a pak of the EPK as it is "
                    f"({found}); a firmware whose paks import changed (super.pak) cannot boot from its EPK"
                )
            from_epk.append((serial, pak, size))
        elif _inside(img, fw_cache):
            raise Error(
                f"disk {serial}: {img} is made from the firmware (the firmware cache), not in the EPK as it is"
            )
        else:
            own.append((serial, img, mode))
    return from_epk, own, state


def _seed(img):
    """(size, the bytes up to the end of the last block that is not a hole or zeros)."""
    size = os.path.getsize(img)
    end = 0
    with open(img, "rb") as f:
        fd = f.fileno()
        pos = 0
        while pos < size:
            try:
                pos = os.lseek(fd, pos, os.SEEK_DATA)
            except OSError:  # ENXIO: holes to the end
                break
            hole = os.lseek(fd, pos, os.SEEK_HOLE)
            f.seek(pos)
            while pos < hole:
                block = f.read(min(1 << 20, hole - pos))
                if not block:
                    break
                if block.count(0) != len(block):
                    end = pos + len(block.rstrip(b"\0"))
                pos += len(block)
        f.seek(0)
        return size, f.read(end)


def card_entry(
    entry_dir,
    epk_name,
    title,
    disks,
    shares,
    append,
    paks,
    fw_dir,
    fw_cache,
    layout=None,
    say=print,
    display=None,
    sestore_from=None,
    target=None,
):
    """CARD/beanjar/fw/<stem>/ (the card's doc above): disks and shares of a launch whose state is
    fresh (the state disks' sizes and first bytes are taken from it), append its command line.
    An existing entry's state/ and identity/ are kept; sestore_from, a VM's identity directory,
    replaces identity/sestore.toml with its own; an entry without one gets a new one, as a fresh
    VM of target (fresh_sestore)."""
    for need in ("host", "vm", "out"):
        if need not in shares:
            raise Error(f"the launcher's command has no share {need}")
    from_epk, own, state = split_disks(disks, paks, fw_dir, fw_cache)
    os.makedirs(entry_dir, exist_ok=True)
    ddir, sdir = os.path.join(entry_dir, "disks"), os.path.join(entry_dir, "seed")
    for d in (ddir, sdir):
        if os.path.lexists(d):
            shutil.rmtree(d)
        os.makedirs(d)
    conf = []
    for serial, pak, size in from_epk:
        conf.append(f"{serial} ro")
        say(f"disk {serial} (ro): {pak} of the EPK")
    for serial, img, mode in own:
        if not img or not os.path.isfile(img):
            say(f"disk {serial}: {img or 'no file'} is not a file; left out")
            continue
        _copy_sparse(img, os.path.join(ddir, serial))
        conf.append(f"{serial} {mode}")
        say(f"disk {serial} ({mode}): copied")
    sizes = []
    for serial, img in state:
        size, seed = _seed(img)
        sizes.append(f"{serial} {size}")
        if seed:
            with open(os.path.join(sdir, serial), "wb") as f:
                f.write(seed)
        conf.append(f"{serial} rw")
        say(f"disk {serial} (rw): state, {size} bytes" + (f", {len(seed)} seeded" if seed else ""))
    _write(os.path.join(entry_dir, "paks.conf"), "".join(f"{s} {p} {n}\n" for s, p, n in from_epk))
    _write(os.path.join(entry_dir, "state.conf"), "".join(x + "\n" for x in sizes))
    _write(os.path.join(entry_dir, "disks.conf"), "\n".join(conf) + "\n")
    _write(os.path.join(entry_dir, "epk"), epk_name + "\n")
    _write(os.path.join(entry_dir, "title"), title + "\n")
    if display:
        _write(os.path.join(entry_dir, "display"), display + "\n")
    _write(os.path.join(entry_dir, "cmdline"), " ".join(entry_words(append)) + "\n")
    _copy_tree(shares["host"], os.path.join(entry_dir, "host"))
    _copy_tree(shares["vm"], os.path.join(entry_dir, "vm"))
    os.makedirs(os.path.join(entry_dir, "host", "out"), exist_ok=True)
    for d in ("out", "state", "board"):
        os.makedirs(os.path.join(entry_dir, d), exist_ok=True)
    idir = os.path.join(entry_dir, "identity")
    os.makedirs(idir, mode=0o700, exist_ok=True)
    if sestore_from and not copy_sestore(sestore_from, idir, say=say):
        raise Error(f"{sestore_from} has no sestore.toml to copy")
    if not os.path.lexists(os.path.join(idir, "sestore.toml")):
        fresh_sestore(idir, target, say=say)
    board_identity(os.path.join(entry_dir, "vm"), idir, say=say)
    if layout is not None:
        _write(os.path.join(entry_dir, "board", "remote-keys"), remote_keys(layout))


INITRAMFS_EPKFS = "opt/epkfs/bin/epkfs"  # meson/epkfs-cpio.py


def card_display(card_dir):
    """ "WxH" for a card tree's one kernel line (video_word): its entries' display sizes (each
    entry's display file), the one most of them have, the larger of a tie; None without any. The
    framebuffer is made before the menu, so an entry of another size keeps the sink's mode for fb0
    until egl-kms sets its own (only webOS 5 and later size their screen from fb0)."""
    count = {}
    for e in sorted(glob.glob(os.path.join(card_dir, "beanjar", "fw", "*", "display"))):
        with open(e) as f:
            size = f.read().strip()
        if size:
            count[size] = count.get(size, 0) + 1

    def area(size):
        w, _, h = size.partition("x")
        return int(w) * int(h)

    return max(count, key=lambda k: (count[k], area(k))) if count else None


def card_tv(card_dir):
    """Whether a card tree's one kernel line gives HDMI the TV connector: when any entry's VM has
    one (its cmdline file), as the connector is made before the menu. The other releases do not
    look at the connector's type (egl-kms takes the first connected one)."""
    for e in sorted(glob.glob(os.path.join(card_dir, "beanjar", "fw", "*", "cmdline"))):
        with open(e) as f:
            if wants_tv(f.read()):
                return True
    return False


def initramfs_has(path, name):
    """Whether the (xz-compressed) cpio at path has the file name."""
    import lzma

    with lzma.open(path, "rb") as f:
        data = f.read()
    # a newc header is followed by the name and a NUL
    return (name + "\0").encode() in data


def card_board(kernel_dir, card_dir, pubkeys, append, say=print):
    """CARD/beanjar/ (kernel, board shell) and CARD/extlinux/extlinux.conf."""
    bdir = os.path.join(card_dir, "beanjar")
    os.makedirs(bdir, exist_ok=True)
    for f in KERNEL_FILES:
        src = os.path.join(kernel_dir, f)
        if not os.path.isfile(src):
            raise Error(
                f"no {src}: build the board kernel (meson configure -Drk3399_kernel=enabled)"
            )
        tmp = os.path.join(bdir, f + ".tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, os.path.join(bdir, f))
    if not initramfs_has(os.path.join(kernel_dir, "initramfs.cpio.xz"), INITRAMFS_EPKFS):
        raise Error(
            "the board's initramfs has no epkfs: configure the guest build with "
            "-Drk3399_epkfs=<epkfs arm64 .deb> and build it again"
        )
    stage_board(kernel_dir, bdir, pubkeys, say=say)
    os.makedirs(os.path.join(card_dir, "epk"), exist_ok=True)
    os.makedirs(os.path.join(card_dir, "extlinux"), exist_ok=True)
    _write(os.path.join(card_dir, "extlinux", "extlinux.conf"), extlinux(append))
