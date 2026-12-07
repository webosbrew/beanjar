# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Boot to webOS on a bare-metal board (beanjar/runtime/botw.py, scripts/botw/stage): the launcher's
QEMU command read as disks, shares and a kernel command line; the staged NFS and TFTP trees; the
board kernel's config fragment; init's disk lookup by a loop device's file; the card tree
(scripts/botw/card)."""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from beanjar.runtime import botw

TOP = Path(__file__).resolve().parents[3]

ARGV = [
    "qemu-system-aarch64",
    "-drive", "if=none,id=rootfs,format=raw,readonly=on,file=/fw/rootfs.pak",
    "-device", "virtio-blk-pci,drive=rootfs,serial=rootfs",
    "-drive", "if=none,id=macadr,format=raw,snapshot=on,file=/p/macadr.img",
    "-drive", "if=none,id=db8,format=raw,file=/s/db8.img,discard=unmap,detect-zeroes=unmap",
    "-fsdev", "local,id=host,path=/r/share/host,security_model=none,readonly=on",
    "-fsdev", "local,id=vm,path=/r/share/vm,security_model=none,readonly=on",
    "-fsdev", "local,id=out,path=/r/share/out,security_model=none",
    "-device", "virtio-gpu-gl-pci,xres=1920,yres=1080,edid=off",
    "-append", "console=ttyAMA0 rdinit=/init loglevel=3 webos.time_scale=4 webos.serial=X1 virtio_gpu.modifiers=1",
]  # fmt: skip


class ParseTest(unittest.TestCase):
    def test_display_size(self):
        self.assertEqual(botw.display_size(ARGV), "1920x1080")
        self.assertIsNone(botw.display_size(["qemu", "-append", "x"]))
        line = botw.cmdline("", "192.0.2.1", "/p", size="1366x768").split()
        self.assertIn("video=HDMI-A-1:1366x768@60", line)

    def test_tv_connector(self):
        line = botw.cmdline(
            "virtio_gpu.tv_connector=1", "192.0.2.1", "/p", size="1920x1080"
        ).split()
        self.assertIn("dw_hdmi.tv_connector=1", line)
        self.assertIn("video=TV-1:1920x1080@60", line)
        self.assertNotIn("dw_hdmi.tv_connector=1", botw.cmdline("", "192.0.2.1", "/p").split())
        card = botw.board_line("card:mmcblk1", size="1920x1080", tv=True).split()
        self.assertIn("dw_hdmi.tv_connector=1", card)
        self.assertIn("video=TV-1:1920x1080@60", card)
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(botw.card_tv(d))
            for name, words in (("a", "quiet"), ("b", "virtio_gpu.tv_connector=1 quiet")):
                os.makedirs(os.path.join(d, "beanjar", "fw", name))
                with open(os.path.join(d, "beanjar", "fw", name, "cmdline"), "w") as f:
                    f.write(words + "\n")
            self.assertTrue(botw.card_tv(d))

    def test_card_display(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(botw.card_display(d))
            for name, size in (("a", "1280x720"), ("b", "1920x1080"), ("c", "1280x720")):
                os.makedirs(os.path.join(d, "beanjar", "fw", name))
                with open(os.path.join(d, "beanjar", "fw", name, "display"), "w") as f:
                    f.write(size + "\n")
            self.assertEqual(botw.card_display(d), "1280x720")
            os.makedirs(os.path.join(d, "beanjar", "fw", "e"))
            with open(os.path.join(d, "beanjar", "fw", "e", "display"), "w") as f:
                f.write("1920x1080\n")
            # a tie: the larger
            self.assertEqual(botw.card_display(d), "1920x1080")

    def test_disks_shares_append(self):
        disks, shares, append = botw.parse_argv(ARGV)
        self.assertEqual(
            disks,
            [("rootfs", "/fw/rootfs.pak", "ro"), ("macadr", "/p/macadr.img", "snapshot"),
             ("db8", "/s/db8.img", "rw")],
        )  # fmt: skip
        self.assertEqual(
            shares, {"host": "/r/share/host", "vm": "/r/share/vm", "out": "/r/share/out"}
        )
        self.assertTrue(append.startswith("console=ttyAMA0"))

    def test_cmdline(self):
        line = botw.cmdline(botw.parse_argv(ARGV)[2], "192.0.2.1", "/srv/x/vm", ["extra=1"]).split()
        for w in ("console=ttyAMA0", "loglevel=3", "webos.time_scale=4"):
            self.assertNotIn(w, line)
        for w in (
            "rdinit=/init",
            "loglevel=7",
            "webos.serial=X1",
            "virtio_gpu.modifiers=1",
            "ip=dhcp",
        ):
            self.assertIn(w, line)
        # the serial console last: /dev/console, and init's webOS console
        self.assertEqual([w for w in line if w.startswith("console=")][-1], botw.CONSOLE)
        self.assertEqual(
            line[-3:],
            ["beanjar.netboot=192.0.2.1:/srv/x/vm", "beanjar.ctrl_alt_del=reboot", "extra=1"],
        )

    def test_pxe_name(self):
        self.assertEqual(botw.pxe_name("22:DA:F7:AF:C4:EF"), "01-22-da-f7-af-c4-ef")
        with self.assertRaises(botw.Error):
            botw.pxe_name("22:da:f7")


class StageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        src = self.d / "src"
        src.mkdir()
        (src / "rootfs.pak").write_bytes(b"squash")
        (src / "macadr.img").write_bytes(b"m" * 10)
        with open(src / "db8.img", "wb") as f:  # sparse: a hole, then data
            f.seek(4 << 20)
            f.write(b"state")
        for share in ("host", "vm", "out"):
            (src / share).mkdir()
        (src / "host" / "boot.conf").write_text("TARGET=x\n")
        (src / "host" / "link").symlink_to("/usr/lib/thing")
        self.disks = [
            ("rootfs", str(src / "rootfs.pak"), "ro"),
            ("macadr", str(src / "macadr.img"), "snapshot"),
            ("db8", str(src / "db8.img"), "rw"),
            ("gone", str(src / "missing.img"), "ro"),
        ]
        self.shares = {s: str(src / s) for s in ("host", "vm", "out")}
        self.nfs = self.d / "nfs" / "vm"
        self.nfs.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def stage(self, reset=False):
        notes = []
        botw.stage_nfs(self.disks, self.shares, str(self.nfs), reset, say=notes.append)
        return notes

    def test_nfs_tree(self):
        notes = self.stage()
        self.assertEqual(sorted(os.listdir(self.nfs / "disks")), ["db8", "macadr", "rootfs"])
        self.assertEqual(
            (self.nfs / "disks.conf").read_text(), "rootfs ro\nmacadr snapshot\ndb8 rw\n"
        )
        # a read-only disk is the same file (a hard link on one file system)
        self.assertEqual(
            os.stat(self.nfs / "disks" / "rootfs").st_ino, os.stat(self.disks[0][1]).st_ino
        )
        db8 = self.nfs / "disks" / "db8"
        self.assertEqual(db8.stat().st_size, (4 << 20) + 5)
        self.assertLess(db8.stat().st_blocks * 512, 4 << 20)  # the hole stays a hole
        self.assertEqual((self.nfs / "host" / "boot.conf").read_text(), "TARGET=x\n")
        self.assertEqual(os.readlink(self.nfs / "host" / "link"), "/usr/lib/thing")
        self.assertTrue((self.nfs / "host" / "out").is_dir())
        self.assertTrue((self.nfs / "out").is_dir())
        self.assertTrue(any("gone" in n and "left out" in n for n in notes))

    def test_state_kept_on_restage(self):
        self.stage()
        db8 = self.nfs / "disks" / "db8"
        db8.write_bytes(b"the board wrote this")
        (self.nfs / "disks" / "old").write_bytes(b"")
        self.stage()
        self.assertEqual(db8.read_bytes(), b"the board wrote this")
        self.assertFalse((self.nfs / "disks" / "old").exists())
        self.stage(reset=True)
        self.assertEqual(db8.stat().st_size, (4 << 20) + 5)

    def test_tftp_keeps_a_foreign_entry(self):
        kdir = self.d / "k"
        kdir.mkdir()
        for f in botw.KERNEL_FILES:
            (kdir / f).write_bytes(f.encode())
        tftp = self.d / "tftp"
        (tftp / "pxelinux.cfg").mkdir(parents=True)
        theirs = tftp / "pxelinux.cfg" / "01-22-da-f7-af-c4-ef"
        theirs.write_text("default debian\n")
        notes = []
        path = botw.stage_tftp(str(kdir), str(tftp), "vm", "22:da:f7:af:c4:ef", "a=1", notes.append)
        self.assertEqual(path, str(theirs) + ".botw")
        self.assertEqual(theirs.read_text(), "default debian\n")
        text = Path(path).read_text()
        self.assertIn("\tlinux /botw/vm/Image.gz\n", text)
        self.assertIn("\tinitrd /botw/vm/initramfs.cpio.xz\n", text)
        self.assertIn("\tfdt /botw/vm/rk3399-rock-pi-4a.dtb\n", text)
        self.assertIn("\tappend a=1\n", text)
        for f in botw.KERNEL_FILES:
            self.assertEqual((tftp / "botw" / "vm" / f).stat().st_mode & 0o777, 0o644)
        # its own entry is rewritten in place
        theirs.unlink()
        Path(path).rename(theirs)
        self.assertEqual(
            botw.stage_tftp(str(kdir), str(tftp), "vm", "22:da:f7:af:c4:ef", "a=2"), str(theirs)
        )

    def test_board_shell(self):
        kdir = self.d / "k"
        kdir.mkdir()
        (kdir / botw.BOARD_SSHD).write_bytes(b"\x7fELF")
        keys = []
        for n, text in (
            ("a.pub", "ssh-ed25519 AAAA a@x\n"),
            ("b.pub", "# note\n\nssh-rsa BBBB b@x\n"),
        ):
            (self.d / n).write_text(text)
            keys.append(str(self.d / n))
        board = self.nfs / "board"
        (board / "hostkeys").mkdir(parents=True)
        (board / "hostkeys" / "dropbear_ed25519_host_key").write_bytes(b"k")
        botw.stage_board(str(kdir), str(self.nfs), keys, say=lambda _: None)
        self.assertEqual(
            (board / "authorized_keys").read_text(), "ssh-ed25519 AAAA a@x\nssh-rsa BBBB b@x\n"
        )
        self.assertEqual((board / "authorized_keys").stat().st_mode & 0o777, 0o600)
        self.assertEqual((board / botw.BOARD_SSHD).stat().st_mode & 0o777, 0o755)
        # the board's host key is kept
        self.assertEqual((board / "hostkeys" / "dropbear_ed25519_host_key").read_bytes(), b"k")
        with self.assertRaises(botw.Error):
            botw.stage_board(str(kdir), str(self.nfs), [], say=lambda _: None)
        with self.assertRaises(botw.Error):
            botw.stage_board(str(self.d / "none"), str(self.nfs), keys, say=lambda _: None)

    def test_remote_keys(self):
        """board-key's names: the VM's remote's, as `beanjar remote press` resolves them."""
        from beanjar.devices import remote_layouts
        from beanjar.display import pipe

        for layout in remote_layouts.LAYOUTS.values():
            botw.stage_remote_keys(str(self.nfs), layout, say=lambda _: None)
            table = {}
            for line in (self.nfs / "board" / "remote-keys").read_text().splitlines():
                name, code = line.split(" ")
                table[name] = int(code, 16)
            remote = pipe.Remote.__new__(pipe.Remote)
            remote.layout = layout
            names = {k.name.upper() for k in layout.keys}
            for name in names:
                if name.isdigit():  # a number is a code, for board-key as for remote press
                    self.assertNotIn(name, table)
                elif name in table:
                    self.assertEqual(table[name], remote.code(name), (layout.name, name))
                else:  # only a key that sends nothing is left out
                    with self.assertRaises(pipe.Error):
                        remote.code(name)
        self.assertIn("HOME 0x7c\n", botw.remote_keys(remote_layouts.NORMAL))
        self.assertIn("BS 0xdb00\n", botw.remote_keys(remote_layouts.JAPAN))


class IdentityTest(unittest.TestCase):
    """identity/ of a staged VM and a card entry: the VM's sestore.toml as it is, which the board
    reads itself; the per-VM layer copy without the launcher's snapshot, with the gateway's
    certificate of that file's SSG item. The keys are fake (made here)."""

    def setUp(self):
        from beanjar.runtime import qemu
        from beanjar.vm import sestore

        self.sestore, self.qemu = sestore, qemu
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.vm_identity = self.d / "vm" / "identity"
        self.vm_identity.mkdir(parents=True, mode=0o700)
        sestore.ensure_ssg(self.vm_identity)
        sestore.ensure_dvr_key(self.vm_identity)
        self.layer = self.d / "layer"
        (self.layer / "etc/emulator").mkdir(parents=True)
        (self.layer / botw.SESTORE_BIN).write_bytes(b"snapshot")
        (self.layer / "etc/emulator/country").write_text("USA\n")
        self.cert = Path(qemu.SSG_CERT_DIR) / "ssg.server.cert.pem"
        (self.layer / self.cert).parent.mkdir(parents=True)
        (self.layer / self.cert).write_text("a certificate of another key")
        self.toml = (self.vm_identity / sestore.CONFIG).read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def check_identity(self, top, with_store):
        from beanjar.vm import keys

        idir = top / "identity"
        self.assertEqual(idir.stat().st_mode & 0o777, 0o700)
        self.assertFalse((top / "vm" / botw.SESTORE_BIN).exists())
        self.assertEqual((top / "vm/etc/emulator/country").read_text(), "USA\n")
        if with_store:
            f = idir / self.sestore.CONFIG
            self.assertEqual(f.read_bytes(), self.toml)
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            ssg = self.sestore.load(self.vm_identity)[1][self.sestore.SSG]
            self.assertEqual((top / "vm" / self.cert).read_bytes(), keys.ssg_cert_data(ssg))
        else:
            self.assertEqual(os.listdir(idir), [])
            self.assertFalse((top / "vm" / self.cert).exists())

    def stage(self, identity):
        src = self.d / "share"
        for share in ("host", "out"):
            (src / share).mkdir(parents=True, exist_ok=True)
        nfs = self.d / "nfs"
        botw.stage_nfs([], {"host": str(src / "host"), "vm": str(self.layer), "out": str(src / "out")},
                       str(nfs), say=lambda *a: None, identity=identity)  # fmt: skip
        return nfs

    def test_staged_vm(self):
        self.check_identity(self.stage(str(self.vm_identity)), True)
        (self.vm_identity / self.sestore.CONFIG).unlink()
        self.check_identity(self.stage(str(self.vm_identity)), False)

    def test_card_entry(self):
        e = self.d / "entry"
        e.mkdir()
        (e / "vm").mkdir()
        idir = e / "identity"
        say = lambda *a: None  # noqa: E731

        def write(sestore_from=None):
            botw._copy_tree(str(self.layer), str(e / "vm"))
            idir.mkdir(mode=0o700, exist_ok=True)
            if sestore_from:
                botw.copy_sestore(sestore_from, str(idir), say=say)
            botw.board_identity(str(e / "vm"), str(idir), say=say)

        write()  # no store asked for: the fallback, and no certificate
        self.check_identity(e, False)
        write(str(self.vm_identity))
        self.check_identity(e, True)
        write()  # written again without --sestore: the entry's store is kept
        self.check_identity(e, True)

    def test_fresh_store(self):
        """An entry without a store gets one as a fresh VM of its target: the gateway's key where
        the release reads one, the DVR key; kept when the entry is written again."""
        names = lambda d: sorted(self.sestore.load(d)[1])  # noqa: E731
        for target, want in (
            (("o22", "ponytail"), [self.sestore.SSG, self.sestore.DVR_KEY]),
            (("h13", "afro"), [self.sestore.DVR_KEY]),
            (("lm14", "netcast45"), []),
        ):
            d = self.d / ("fresh-" + target[1])
            d.mkdir(mode=0o700)
            botw.fresh_sestore(str(d), target, say=lambda *a: None)
            self.assertEqual(names(d), sorted(want))
        d = self.d / "fresh-ponytail"
        before = (d / self.sestore.CONFIG).read_bytes()
        botw.fresh_sestore(str(d), ("o22", "ponytail"), say=lambda *a: None)
        self.assertEqual((d / self.sestore.CONFIG).read_bytes(), before)

    def test_item_files(self):
        sestore = self.sestore
        (self.vm_identity / "blob").write_bytes(b"\0\1")
        (self.vm_identity / "blob").chmod(0o600)
        data = sestore.document(self.vm_identity)
        data["items"]["blob"] = {"file": "blob"}
        sestore._write(self.vm_identity, data)
        out = self.d / "copy"
        self.assertTrue(botw.copy_sestore(str(self.vm_identity), str(out), say=lambda *a: None))
        self.assertEqual(sestore.load(out), sestore.load(self.vm_identity))
        data["items"]["blob"] = {"file": str(self.vm_identity / "blob")}
        sestore._write(self.vm_identity, data)
        with self.assertRaisesRegex(botw.Error, "only a file beside it"):
            botw.copy_sestore(str(self.vm_identity), str(out), say=lambda *a: None)
        self.assertFalse(botw.copy_sestore(str(self.d), str(out), say=lambda *a: None))


class KernelConfigTest(unittest.TestCase):
    def config(self):
        out = {}
        for line in (TOP / "guest/kernel/configs/rk3399.config").read_text().splitlines():
            m = re.match(r"(CONFIG_\w+)=(.*)", line) or re.match(r"# (CONFIG_\w+) is not set", line)
            if m:
                out[m.group(1)] = m.group(2) if m.lastindex == 2 else "n"
        return out

    def test_boot_path_built_in(self):
        c = self.config()
        for opt in ("CLK_RK3399", "PINCTRL_ROCKCHIP", "GPIO_ROCKCHIP", "I2C_RK3X", "MFD_RK8XX_I2C",
                    "REGULATOR_RK808", "SERIAL_8250_DW", "STMMAC_ETH", "DWMAC_ROCKCHIP",
                    "REALTEK_PHY", "IP_PNP_DHCP", "NFS_FS", "NFS_V3", "DRM_ROCKCHIP",
                    "FRAMEBUFFER_CONSOLE"):  # fmt: skip
            self.assertEqual(c.get("CONFIG_" + opt), "y", opt)

    def test_sd_host_only(self):
        # lgemu.ko's eMMC stand-in is mmcblk0 (179:0): the eMMC socket's host (SDHCI, mmc0) stays
        # off; the SD card's (mmc1) is a module that /init loads for a card boot only
        c = self.config()
        self.assertEqual(c.get("CONFIG_MMC_SDHCI"), "n")
        self.assertEqual(c.get("CONFIG_MMC_DW_ROCKCHIP"), "m")
        self.assertEqual(c.get("CONFIG_MMC_BLOCK"), "y")
        self.assertEqual(c.get("CONFIG_FUSE_FS"), "y")
        self.assertEqual(c.get("CONFIG_DW_WATCHDOG"), "y")
        patch = (TOP / "guest/kernel/patches/0031-mmc-block-minors-from-host-index.patch").name
        self.assertIn("linux/" + patch, (TOP / "subprojects/linux.wrap").read_text())


DISKS = [
    ("rootfs", "/fw/rootfs.pak", "ro"),
    ("tvservice", "/fw/tvservice-dvb.pak", "ro"),
    ("layer-gl", "/r/layer-gl.img", "ro"),
    ("macadr", "/p/macadr.img", "snapshot"),
    ("db8", "/s/db8.img", "rw"),
]


class CardTest(unittest.TestCase):
    """The card tree (botw.py's card functions, scripts/botw/card): which disks come from the EPK,
    the entry's files, the board's lines."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        fw, cache = self.d / "fw", self.d / "cache"
        fw.mkdir()
        cache.mkdir()
        (fw / "rootfs.pak").write_bytes(b"r" * 100)
        (fw / "tvservice-dvb.pak").write_bytes(b"t" * 10)
        (cache / "lgap-0123.sqfs").write_bytes(b"s")
        self.fw, self.cache = str(fw), str(cache)
        self.paks = {"rootfs.pak": 100, "tvservice-dvb.pak": 10, "kernel.pak": 5}

    def tearDown(self):
        self.tmp.cleanup()

    def disks(self, extra=()):
        return (
            [(s, f.replace("/fw", self.fw), m) for s, f, m in DISKS[:2]]
            + list(DISKS[2:])
            + list(extra)
        )

    def test_split(self):
        from_epk, own, state = botw.split_disks(self.disks(), self.paks, self.fw, self.cache)
        self.assertEqual(
            from_epk, [("rootfs", "rootfs.pak", 100), ("tvservice", "tvservice-dvb.pak", 10)]
        )
        self.assertEqual([s for s, _, _ in own], ["layer-gl", "macadr"])
        self.assertEqual(state, [("db8", "/s/db8.img")])

    def test_pak_not_in_epk(self):
        # a firmware whose import made its paks (super.pak), or another EPK
        with self.assertRaisesRegex(botw.Error, "not a pak of the EPK"):
            botw.split_disks(self.disks(), {"rootfs.pak": 100}, self.fw, self.cache)
        with self.assertRaisesRegex(botw.Error, "not a pak of the EPK"):
            botw.split_disks(
                self.disks(), dict(self.paks, **{"rootfs.pak": 99}), self.fw, self.cache
            )

    def test_converted_refused(self):
        lgap = [("lgapp", os.path.join(self.cache, "lgap-0123.sqfs"), "ro")]
        with self.assertRaisesRegex(botw.Error, "made from the firmware"):
            botw.split_disks(self.disks(lgap), self.paks, self.fw, self.cache)

    def test_entry_words_and_lines(self):
        append = "console=ttyAMA0 rdinit=/init mem_sleep_default=s2idle loglevel=3 webos.time_scale=4 webos.serial=X1 virtio_snd.pcm_device_base=6"
        self.assertEqual(
            botw.entry_words(append), ["webos.serial=X1", "virtio_snd.pcm_device_base=6"]
        )
        card = botw.board_line("card:mmcblk1").split()
        self.assertNotIn("ip=dhcp", card)
        self.assertIn("panic=10", card)
        self.assertEqual(card[-2:], ["beanjar.netboot=card:mmcblk1", "beanjar.ctrl_alt_del=reboot"])
        self.assertEqual([w for w in card if w.startswith("console=")][-1], botw.CONSOLE)
        net = botw.board_line("192.0.2.1:/srv/card", loglevel=7).split()
        self.assertIn("ip=dhcp", net)
        self.assertIn("loglevel=7", net)
        self.assertIn(botw.CTRL_ALT_DEL, net)
        self.assertFalse([w for w in card if w.startswith("video=")])
        sized = botw.board_line("card:mmcblk1", size="1280x720").split()
        self.assertIn("video=HDMI-A-1:1280x720@60", sized)
        conf = botw.extlinux(" ".join(card))
        self.assertIn("\tlinux /beanjar/Image.gz\n", conf)
        self.assertIn("default beanjar\n", conf)
        self.assertNotIn("menu", conf)  # U-Boot's menu would wait for a key

    def test_entry(self):
        src = self.d / "src"
        for share in ("host", "vm", "out"):
            (src / share).mkdir(parents=True)
        (src / "host" / "boot.conf").write_text("TARGET=x\n")
        (src / "layer-gl.img").write_bytes(b"L" * 7)
        (src / "macadr.img").write_bytes(b"m")
        with open(src / "eeprom.img", "wb") as f:  # a programmed EEPROM: data, then zeros
            f.write(b"\0" * 100 + b"E" + b"\0" * 50)
        with open(src / "db8.img", "wb") as f:  # a blank state disk: all hole
            f.truncate(8 << 20)
        disks = [(s, f.replace("/fw", self.fw), m) for s, f, m in DISKS[:2]] + [
            ("layer-gl", str(src / "layer-gl.img"), "ro"),
            ("macadr", str(src / "macadr.img"), "snapshot"),
            ("eeprom", str(src / "eeprom.img"), "rw"),
            ("db8", str(src / "db8.img"), "rw"),
        ]
        shares = {k: str(src / k) for k in ("host", "vm", "out")}
        e = self.d / "card" / "beanjar" / "fw" / "x"
        say = lambda *a: None  # noqa: E731
        botw.card_entry(str(e), "x.epk", "X (vm)", disks, shares, "webos.serial=S rdinit=/init",
                        self.paks, self.fw, self.cache, say=say)  # fmt: skip
        self.assertEqual(
            (e / "paks.conf").read_text(), "rootfs rootfs.pak 100\ntvservice tvservice-dvb.pak 10\n"
        )
        self.assertEqual((e / "state.conf").read_text(), f"eeprom 151\ndb8 {8 << 20}\n")
        self.assertEqual((e / "seed" / "eeprom").read_bytes(), b"\0" * 100 + b"E")
        self.assertFalse((e / "seed" / "db8").exists())
        self.assertEqual(sorted(os.listdir(e / "disks")), ["layer-gl", "macadr"])
        self.assertEqual(
            (e / "disks.conf").read_text().split("\n"),
            [
                "rootfs ro",
                "tvservice ro",
                "layer-gl ro",
                "macadr snapshot",
                "eeprom rw",
                "db8 rw",
                "",
            ],
        )
        self.assertEqual((e / "epk").read_text(), "x.epk\n")
        self.assertEqual((e / "cmdline").read_text(), "webos.serial=S\n")
        self.assertTrue((e / "host" / "boot.conf").is_file() and (e / "out").is_dir())
        # the board's state is kept when the entry is written again
        (e / "state" / "db8").write_bytes(b"kept")
        botw.card_entry(str(e), "x.epk", "X (vm)", disks, shares, "", self.paks, self.fw,
                        self.cache, say=say)  # fmt: skip
        self.assertEqual((e / "state" / "db8").read_bytes(), b"kept")
        self.assertEqual(os.listdir(e / "identity"), [])  # no store: the board's fallback

    def test_epk_paks(self):
        fake = self.d / "epkfs"
        fake.write_text(
            "#!/bin/sh\nprintf 'format\\tEPK3-RSA1024\\npak\\ttzfw.pak\\t254160\\t1\\n"
            "extent\\t0\\t254160\\t36680\\t36680\\t290840\\npak\\trootfs.pak\\t415482128\\t67\\n"
            "expand\\trootfs\\tsquashfs 4.0 lzo\\n'\n"
        )
        fake.chmod(0o755)
        self.assertEqual(
            botw.epk_paks("x.epk", str(fake)), {"tzfw.pak": 254160, "rootfs.pak": 415482128}
        )

    def test_initramfs_has(self):
        import lzma

        def xz(b):
            return lzma.compress(b, check=lzma.CHECK_CRC32)

        p = self.d / "i.cpio.xz"
        p.write_bytes(xz(b"070701...bin/sh\0" + b"070701...opt/epkfs/bin/epkfs\0"))
        self.assertTrue(botw.initramfs_has(str(p), botw.INITRAMFS_EPKFS))
        p.write_bytes(xz(b"070701...bin/sh\0"))
        self.assertFalse(botw.initramfs_has(str(p), botw.INITRAMFS_EPKFS))


class InitCtrlAltDelTest(unittest.TestCase):
    """init's ctrl_alt_del(): the watcher starts only for beanjar.ctrl_alt_del=reboot."""

    def run_init_fn(self, words):
        """True if init's ctrl_alt_del() started cad-watch (a stand-in that leaves a file)."""
        init = (TOP / "guest/initramfs/rootfs/init").read_text()
        arg = re.search(r"^arg\(\) \{.*?^\}\n", init, re.S | re.M).group(0)
        fn = re.search(r"^ctrl_alt_del\(\) \{\n.*?^\}\n", init, re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as d:
            Path(f"{d}/cmdline").write_text(words + "\n")
            Path(f"{d}/cad-watch").write_text(f"#!/bin/sh\ntouch {d}/started\n")
            os.chmod(f"{d}/cad-watch", 0o755)
            script = f"PATH={d}:$PATH\nCMDLINE={d}/cmdline\n{arg}{fn}ctrl_alt_del\nsleep 0.5\n"
            subprocess.run(["sh", "-c", script], check=True, timeout=10)
            return os.path.exists(f"{d}/started")

    def test_opt_in_only(self):
        self.assertTrue(self.run_init_fn("a=1 beanjar.ctrl_alt_del=reboot b=2"))
        self.assertFalse(self.run_init_fn("a=1 b=2"))
        self.assertFalse(self.run_init_fn("beanjar.ctrl_alt_del=ignore"))

    def test_default_turns_the_hard_reset_off(self):
        init = (TOP / "guest/initramfs/rootfs/init").read_text()
        self.assertIn("echo 0 > /proc/sys/kernel/ctrl-alt-del", init)


class InitDiskTest(unittest.TestCase):
    """init's disk(): a virtio disk by its serial, else a loop device by its file's name."""

    def test_loop_fallback(self):
        init = (TOP / "guest/initramfs/rootfs/init").read_text()
        body = re.search(r"^disk\(\) \{\n.*?^\}\n", init, re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as sys_:
            for name, serial in (("vda", "rootfs"),):
                os.makedirs(f"{sys_}/block/{name}")
                Path(f"{sys_}/block/{name}/serial").write_text(serial + "\n")
            os.makedirs(f"{sys_}/block/loop3/loop")
            Path(f"{sys_}/block/loop3/loop/backing_file").write_text("/run/netboot/disks/db8\n")
            script = body.replace("/sys/", f"{sys_}/") + 'disk "$1"\n'
            run = lambda s: subprocess.run(  # noqa: E731
                ["sh", "-c", script, "sh", s], capture_output=True, text=True
            ).stdout.strip()
            self.assertEqual(run("rootfs"), "/dev/vda")
            self.assertEqual(run("db8"), "/dev/loop3")
            self.assertEqual(run("none"), "")


if __name__ == "__main__":
    unittest.main()
