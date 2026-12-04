# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's life from the shell: beanjar create (a .epk or extracted paks), list, show, start, stop,
status, delete, rename, prepare, wipe, clone and ares-TOOL, on the stand-in launcher and QEMU
(tests/fakes/fake-vm, qemu-system-fake), each case in a fixture world of its own (cases.py)."""

import json
import os
import subprocess

import pytest
from beanjar.firmware import targets
from beanjar.runtime import capacity
from beanjar.vm import settings as vm_settings
from cases import WorldCase, jload, slurp, tload, wait_for
from e2e import check

H13_AFRO = ("h13", "afro")
STATE_PARTS = targets.state_parts(H13_AFRO)
PAKS = [p + ".pak" for p in targets.pak_files(H13_AFRO)]


class MovedTest(WorldCase):
    """The CLI cases of tests/unit/manager/test_manager.py that drive nothing but the CLI."""

    def test_epk_cli(self):
        """The CLI's create takes a .epk as --firmware, with or without --import (it is always the
        VM's own), and keeps only the paks the VM reads: epk2extract's other paks and kernel.pak's
        intermediates go with the scratch."""
        before = sorted(os.listdir(self.src))
        out = self.cli("create", "tv1", "--firmware", self.epk)
        self.assertIn("saved PAK", out)
        self.assertIn("created tv1", out)
        d = os.path.join(self.lib_dir, "vms", "tv1", "firmware")
        self.assertEqual(sorted(os.listdir(d)), sorted(["manifest.toml"] + PAKS))
        for gone in ("kernel.pak", "tzfw.pak", "lxboot.pak"):
            self.assertNotIn(gone, PAKS)  # written by the fake, not needed by an h13-afro VM
        self.assertFalse(os.path.exists(os.path.join(self.lib_dir, "vms", "tv1", ".import")))
        self.assertEqual(tload(os.path.join(d, "manifest.toml"))["paks"], PAKS)
        self.assertNotIn("fw", self.vm_toml("tv1"))
        self.assertEqual(
            sorted(os.listdir(self.src)), before, "the source directory was written to"
        )
        self.assertEqual(self.leftovers(), [])
        # --import as well; a .epk named without a '/' is a path (here, in the working directory)
        self.cli("create", "tv2", "--import", "--firmware", "fw.epk", cwd=self.src)
        d2 = os.path.join(self.lib_dir, "vms", "tv2", "firmware")
        self.assertEqual(sorted(os.listdir(d2)), sorted(["manifest.toml"] + PAKS))
        # refusals, and nothing left of them
        missing = os.path.join(self.src, "none.epk")
        self.assertIn(
            f"no file {missing}", self.cli("create", "tv3", "--firmware", missing, ok=False)
        )
        fail = dict(self.env, FAKE_EPK_FAIL="1")
        self.assertIn(
            "epk2extract failed",
            self.cli("create", "tv3", "--firmware", self.epk, env=fail, ok=False),
        )
        self.assertFalse(os.path.exists(os.path.join(self.lib_dir, "vms", "tv3")))
        self.assertEqual(self.leftovers(), [])

    def test_tags(self):
        """Tags: create --tag, tag NAME +T -T (also while it runs), list --tag (all must match),
        list, info and --json, kept in vm.toml's metadata.tags, copied by clone; invalid refused."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src, "--tag", "Scratch",
                 "--tag", "camera", "--tag", "scratch")  # fmt: skip
        self.cli("create", "b", "--import", "--firmware", self.fw_src)
        self.assertEqual(self.vm_toml("a")["tags"], ["scratch", "camera"])
        self.assertNotIn("tags", self.vm_toml("b"))
        with open(os.path.join(self.lib_dir, "vms", "a", "vm.toml")) as f:
            self.assertIn('tags = ["scratch", "camera"]', f.read())
        rows = self.listing()
        self.assertEqual((rows["a"]["tags"], rows["b"]["tags"]), (["scratch", "camera"], []))
        self.assertEqual(self.info("a")["tags"], ["scratch", "camera"])
        self.assertIn("tags: scratch,camera", self.cli("show", "a"))
        self.assertIn("scratch,camera", self.cli("list"))
        names = lambda *w: [r["name"] for r in self.cli_json("list", *w)]
        self.assertEqual(names("--tag", "scratch"), ["a"])
        self.assertEqual(names("--tag", "SCRATCH", "--tag", "camera"), ["a"])
        self.assertEqual(names("--tag", "scratch", "--tag", "keep"), [])
        self.assertIn("tagged keep", self.cli("list", "--tag", "keep"))
        # tags are a config key: shown, set (in place of the ones it has) and unset
        self.assertIn("tags: (default)", self.cli("config", "show", "b"))
        self.assertIsNone(self.cli_json("config", "show", "b")["tags"])
        self.assertEqual(
            self.cli_json("config", "set", "b", "tags=keep,Lab-2,keep")["tags"], ["keep", "lab-2"]
        )
        self.assertIn("tags: camera,keep", self.cli("config", "set", "a", "tags=camera,keep"))
        self.assertEqual(names("--tag", "keep"), ["a", "b"])
        for bad in ("-x", "a_b", "x" * 33, "a,,b"):
            with self.subTest(bad):
                self.assertIn("tag ", self.cli("config", "set", "b", f"tags={bad}", ok=False))
        self.assertIn("unset b tags", self.cli("config", "set", "b", "tags=", ok=False))
        self.assertIn("tag 'a b'", self.cli("create", "c", "--firmware", self.fw_src,
                                             "--tag", "a b", ok=False))  # fmt: skip
        self.assertIn("tag", self.cli("list", "--tag", "-x", ok=False))
        # while it runs, and the launch does not see them
        self.cli("start", "b")
        self.assertEqual(self.cli_json("config", "set", "b", "tags=lab-2")["tags"], ["lab-2"])
        self.assertEqual(self.listing()["b"]["tags"], ["lab-2"])
        self.assertIn("not off", self.cli("config", "set", "b", "tags=x", "smp=2", ok=False))
        self.assertEqual(self.listing()["b"]["tags"], ["lab-2"], "nothing changed")
        self.cli("stop", "b")
        self.assertIsNone(self.cli_json("config", "unset", "b", "tags")["tags"])
        self.assertNotIn("tags", self.vm_toml("b"))
        # clone copies them; a hand-edited vm.toml with a bad tag is refused on reading
        self.cli("clone", "a", "d")
        self.assertEqual(self.listing()["d"]["tags"], ["camera", "keep"])
        path = os.path.join(self.lib_dir, "vms", "d", "vm.toml")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace('tags = ["camera", "keep"]', 'tags = ["Camera"]'))
        self.assertIn("lower-case", self.cli("show", "d", ok=False))

    def test_cli_conventions(self):
        """The CLI for scripts and agents (host/core/README.md): every reporting command's --json
        stdout parses, progress stays on stderr; exit status 0, 1 for a failed operation, 2 for a
        usage error, and with --json the error is a JSON object on stderr."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        self.assertEqual(
            self.cli_json("create", "b", "--import", "--firmware", self.fw_src)["name"], "b"
        )
        self.assertEqual([r["name"] for r in self.cli_json("list")], ["a", "b"])
        info = self.info("a")
        for k in ("name", "state", "pid", "vnc", "dir", "model_key", "identity", "ssh"):
            self.assertIn(k, info)
        settings = self.cli_json("config", "show", "a")
        self.assertEqual(set(settings), {*vm_settings.SETTINGS, "tags"})
        self.assertIsNone(settings["mem"], "unset: the default")
        self.assertEqual(self.cli_json("config", "set", "a", "smp=2")["smp"], 2)
        self.assertIsNone(self.cli_json("config", "unset", "a", "listen")["listen"])
        # broadcast has an unset: the firmware's own, else the chip's default board
        self.assertIsNone(self.cli_json("config", "unset", "a", "broadcast")["broadcast"])
        # model too: the board of the broadcast standard
        self.assertIsNone(self.cli_json("config", "unset", "a", "model")["model"])
        self.assertIn("mac_prefix", self.cli_json("library", "config", "show"))
        # the defaults, without isolate's firmware_dirs = []
        self.cli("host", "config", "unset", "firmware_dirs")
        self.assertEqual(
            self.cli_json("host", "config", "show"),
            {
                "max_running": None,
                "firmware_dirs": ["/srv/beanjar/firmware"],
                "memory_headroom_mib": capacity.START_HEADROOM_MIB,
                "runner": "auto",
            },
        )
        where = {"password_file": self.cli_json("show", "a")["vnc_password_file"]}
        self.assertEqual(
            self.cli_json("vnc", "password", "show", "a")["password"],
            slurp(where["password_file"]).strip(),
        )
        self.assertEqual(
            set(self.cli_json("vnc", "password", "reset", "a")), {"name", "password_file"}
        )
        self.assertFalse(self.cli_json("key", "model", "show", "a")["model_key"])
        self.assertEqual(self.cli_json("key", "list", "a")["name"], "a")
        self.assertEqual(self.cli_json("wipe", "a")["parts"], None)
        self.assertEqual(self.cli_json("identity", "reset", "b")["name"], "b")
        started = self.cli_json("start", "a")
        self.assertEqual((started["name"], started["state"]), ("a", "running"))
        self.assertTrue(started["pid"])
        self.assertEqual(self.cli_json("vnc", "stop", "a"), {"name": "a", "stopped": False})
        self.assertEqual(self.cli_json("viewer", "close", "a"), {"name": "a", "closed": False})
        # a failed operation: 1; text on stderr, nothing on stdout
        rc, out, err = self.run_cli("config", "set", "a", "mem=1")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("beanjar: VM a is not off", err)
        error = self.cli_json("config", "set", "a", "mem=1", ok=False)
        self.assertIn("not off", error["error"])
        self.assertNotIn("usage", error)
        self.assertEqual(self.cli_json("stop", "a"), {"name": "a", "state": "off"})
        self.assertIn("no VM named", self.cli_json("show", "nope", ok=False)["error"])
        # usage errors: 2, from argparse and from the commands' own checks alike
        for argv in (
            ["bogus"],
            ["config", "set", "a"],
            ["config", "set", "a", "fw="],
            ["config", "unset", "a", "mem"],
            ["config", "set", "a", "nokey=1"],
            ["vnc", "password", "show", "a", "F"],
            ["key", "model", "set", "a"],
        ):
            with self.subTest(argv):
                rc, out, err = self.run_cli(*argv, "--json")
                self.assertEqual((rc, out), (2, ""), err)
                self.assertTrue(json.loads(err)["usage"])
                rc, out, err = self.run_cli(*argv)
                self.assertEqual((rc, out), (2, ""), err)
        rc, out, err = self.run_cli("config", "set", "a", "fw=")
        self.assertIn("beanjar config unset a fw", err)
        self.cli("delete", "b", "--json")
        self.assertEqual([r["name"] for r in self.cli_json("list")], ["a"])

    def test_starting_state_and_qmp(self):
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        env = dict(self.env, FAKE_BOOT_DELAY="3", FAKE_QMP_STATUS="paused")
        self.cli("start", "a", env=env)
        row = self.listing()["a"]
        self.assertEqual((row["state"], row["detail"]), ("Starting", "paused"))
        self.assertTrue(wait_for(lambda: self.listing()["a"]["state"] == "Running"))
        self.cli("stop", "a")

    def test_failed_start_releases_lock(self):
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        open(os.path.join(self.lib_dir, "vms", "a", "fail-start"), "w").close()
        self.assertIn("did not start", self.cli("start", "a", ok=False))
        self.assertFalse(os.path.exists(os.path.join(self.lib_dir, "vms", "a", "start.lock")))

    def test_stale_pidfile_and_lock(self):
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        self.cli("create", "b", "--import", "--firmware", self.fw_src)
        dead = subprocess.Popen(["true"])
        dead.wait()
        run = os.path.join(self.lib_dir, "vms", "a", "run")
        os.makedirs(run)
        for n in ("qemu.pid", "viewer.pid"):
            with open(os.path.join(run, n), "w") as f:
                f.write(f"{dead.pid}\n")
        # A live pid that is not a QEMU (ours) is stale too: the pid was reused.
        run_b = os.path.join(self.lib_dir, "vms", "b", "run")
        os.makedirs(run_b)
        with open(os.path.join(run_b, "qemu.pid"), "w") as f:
            f.write(f"{os.getpid()}\n")
        lock = os.path.join(self.lib_dir, "vms", "a", "start.lock")
        with open(lock, "w") as f:
            json.dump({"pid": dead.pid}, f)
        rows = self.listing()
        self.assertEqual((rows["a"]["state"], rows["b"]["state"]), ("Off", "Off"))
        self.assertEqual(os.listdir(run), [])
        self.assertEqual(os.listdir(run_b), [])
        self.assertFalse(os.path.exists(lock))
        with open(lock, "w") as f:
            json.dump({"pid": dead.pid}, f)
        self.cli("start", "a")
        self.assertEqual(jload(lock)["pid"] != dead.pid, True, "a stale lock is taken over")
        self.cli("stop", "a")

    def test_wipe(self):
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        state = os.path.join(self.lib_dir, "vms", "a", "state")
        os.makedirs(state)

        def fill():
            for p in STATE_PARTS:
                open(os.path.join(state, p + ".img"), "w").close()

        fill()
        self.cli("vnc", "password", "set", "a", input="throwaway-kept\n")
        lgudid = slurp(os.path.join(self.lib_dir, "vms", "a", "identity", "lgudid.toml"))
        self.cli("wipe", "a", "--part", "db8", "--part", "appstore")
        self.assertEqual(
            sorted(os.listdir(state)),
            sorted(p + ".img" for p in STATE_PARTS if p not in ("db8", "appstore")),
        )
        self.assertIn(
            "unknown partition bogus (one of db8, cmn_data, appstore, nvram, eeprom, partinfo, authcxt, "
            "sestore, sedata)",
            self.cli("wipe", "a", "--part", "bogus", ok=False),
        )
        self.cli("wipe", "a")
        self.assertFalse(os.path.exists(state) and os.listdir(state))
        # the state goes, the identity's VNC password and LGUDID stay
        self.assertEqual(self.cli("vnc", "password", "show", "a"), "throwaway-kept\n")
        self.assertEqual(
            slurp(os.path.join(self.lib_dir, "vms", "a", "identity", "lgudid.toml")), lgudid
        )


# ---------------------------------------------------------------- one world for the module


@pytest.fixture(scope="module")
def w(make_world):
    w = make_world("vms")
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"))
    return w


def test_create_and_list(w):
    r = check(w.sh(f"beanjar create other --import --firmware {w.firmware} --tag lab --json"))
    made = r.json()
    assert (made["name"], made["tags"], made["layers"]) == ("other", ["lab"], ["normal", "gl"])
    assert "created other" in r.err, r
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"), 1, err="VM tv exists")
    check(w.sh(f"beanjar create 'bad name' --firmware {w.firmware}"), 1, err="invalid VM name")
    check(w.sh("beanjar create x --firmware /nonexistent"), 1)
    check(w.sh("beanjar create x --firmware f --link bogus"), 2)
    rows = check(w.sh("beanjar list --json")).json()
    assert [(r["name"], r["state"], r["platform"]) for r in rows] == [
        ("other", "Off", "webOS 1"),
        ("tv", "Off", "webOS 1"),
    ]
    text = check(w.sh("beanjar list")).out
    assert text.split()[:2] == ["NAME", "STATE"], text
    assert [r["name"] for r in check(w.sh("beanjar list --tag lab --json")).json()] == ["other"]
    check(w.sh("beanjar list --local --json"))
    check(w.sh("beanjar list --host pi"), 1, err="no host named pi")
    check(w.sh("beanjar delete other --json"), out='"deleted": true')
    check(w.sh("beanjar delete other"), 1, err="no VM named other")


def test_show(w):
    info = check(w.sh("beanjar show tv --json")).json()
    assert (info["name"], info["state"], info["dir"]) == ("tv", "Off", w.vm_dir("tv"))
    text = check(w.sh("beanjar show tv")).out
    assert "name: tv\nstate: Off\n" in text, text
    assert f"vnc_password_file: {w.vm_dir('tv')}/identity/vnc.password" in text


def test_start_status_stop(w):
    r = check(w.sh("beanjar start tv --json"))
    started = r.json()
    assert (started["name"], started["state"], started["reason"]) == ("tv", "running", None)
    assert "fake-vm: start" in r.err, r
    try:
        check(w.sh("beanjar start tv"), 1, err="already running")
        status = check(w.sh("beanjar status show tv --json")).json()
        assert (status["name"], status["reason"]) == ("tv", None)
        assert "shell relay" in status["audio"]["error"], status  # no guest end here
        check(w.sh("beanjar status show tv"), out="tv: no reason")
        # a reason lasts as long as the VM's unit: without one, refused
        for line in ("beanjar status set tv reason=x", "beanjar status unset tv reason"):
            check(w.sh(line), 1, err="runs without a systemd unit")
        check(w.sh("beanjar status set tv x=1"), 2, err="KEY=VALUE with KEY one of reason")
        check(w.sh("beanjar start tv --reason x"), 1)
        check(w.sh("beanjar start tv --by me"), 2, err="start tv --reason TEXT --by LABEL")
        check(w.sh("beanjar delete tv"), 1, err="not off")
        check(w.sh("beanjar rename tv tv2"), 1)
    finally:
        r = check(w.sh("beanjar stop tv --json"))
    assert r.json() == {"name": "tv", "state": "off"}
    assert "SAVE_LOGS=1" in r.err, r
    check(w.sh("beanjar start tv"))
    r = check(w.sh("beanjar stop tv --unplug"))
    assert "SAVE_LOGS=0" in r.out + r.err, r
    check(w.sh("beanjar status set tv reason=x"), 1, err="is off")
    check(w.sh("beanjar start tv --reason x"), 1, err="needs a user systemd")


def test_prepare_rename_delete(w):
    check(w.sh("beanjar prepare tv"), out="tv: board data prepared")
    # a record that is current is not made again: only --if-stale spares the work
    r = check(w.sh("beanjar prepare --if-stale tv --json"))
    assert r.json()["name"] == "tv" and "up to date" in r.err and "fake-vm: prepare" not in r.err, r
    assert "fake-vm: prepare" in check(w.sh("beanjar prepare tv")).err
    check(w.sh("beanjar config set tv debug_mode=release"))
    r = check(w.sh("beanjar prepare --if-stale tv"))
    assert "up to date" in r.err, r  # configure made it (an ensure), so it is current
    r = check(w.sh("beanjar rename tv tv2 --json")).json()
    assert (r["name"], r["renamed_from"], r["dir"]) == ("tv2", "tv", w.vm_dir("tv2"))
    check(w.sh("beanjar rename tv tv3"), 1, err="no VM named tv")
    check(w.sh("beanjar rename tv2 'bad name'"), 1, err="invalid VM name")
    check(w.sh("beanjar rename tv2 tv"), out="tv2 renamed to tv")
    check(w.sh(f"beanjar create gone --import --firmware {w.firmware}"))
    check(w.sh("beanjar delete gone"))
    assert not os.path.exists(w.vm_dir("gone"))


def test_clone(w):
    key = os.path.join(w.home, "model.key")
    with open(key, "w") as f:
        f.write("dGhyb3dhd2F5LW1vZGVsLWtleS0zMi1ieXRlcy1vayE=\n")
    check(w.sh(f"beanjar key model set tv {key}"))
    r = check(w.sh("beanjar clone tv copy --json"))
    made = r.json()
    assert (made["name"], made["host"], made["source"]) == ("copy", None, "local/tv")
    src, dst = (check(w.sh(f"beanjar show {n} --json")).json() for n in ("tv", "copy"))
    assert src["mac"] != dst["mac"] and src["serial"] != dst["serial"]
    assert (dst["layers"], dst["smp"]) == (src["layers"], src["smp"])
    assert check(w.sh("beanjar key model show copy --json")).json()["model_key"] is True
    assert "dGhyb3dhd2F5" not in r.out + r.err, "no secret in the output"
    check(w.sh("beanjar clone tv copy"), 1, err="exists")
    check(w.sh("beanjar clone nope x"), 1, err="no VM named")
    check(w.sh("beanjar clone tv tv"), 1, err="give the copy another name")
    check(w.sh("beanjar delete copy"))
    check(w.sh("beanjar key model unset tv"))


ARES = """#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
devices = json.load(open(os.path.join(home, ".webos", "tv", "novacom-devices.json")))
json.dump({"argv": sys.argv[1:], "home": home, "devices": devices}, open(sys.argv[0] + ".seen", "w"))
sys.exit(7)
"""


def test_ares(w):
    tool = os.path.join(w.bin, "ares-fake")
    with open(tool, "w") as f:
        f.write(ARES)
    os.chmod(tool, 0o755)
    check(
        w.sh("beanjar ares-fake --list"), 2, err="say which VM: beanjar ares-fake [--root] -d NAME"
    )
    check(w.sh("beanjar ares-Fake -d tv"), 2, err="invalid tool name")
    check(w.sh("beanjar ares-fake -d nope"), 1, err="no VM named nope")
    check(w.sh("beanjar ares-fake -d tv"), 1, err="VM tv has no devmode layer")
    check(w.sh(f"beanjar create dev --import --firmware {w.firmware} --layers normal,devmode"))
    check(w.sh("beanjar ares-fake -d dev"), 1, err="VM dev is not running")
    check(w.sh("beanjar start dev"))
    try:
        r = w.sh("beanjar ares-fake --list -d dev -x 'a b' --json -- -d kept")
        assert r.rc == 7, r  # the tool's status
        seen = jload(tool + ".seen")
        assert seen["argv"] == ["--list", "-x", "a b", "--json", "--", "-d", "kept"]
        assert seen["home"] == os.path.join(w.vm_dir("dev"), "run", "ares-home")
        (dev,) = seen["devices"]
        assert (dev["name"], dev["username"], dev["port"]) == ("dev", "prisoner", 9922)
        check(w.sh("beanjar ares-fake --root -d dev"), 1, err="VM dev has no root SSH")
        check(w.sh("beanjar ares-nothere -d dev"), 1, err="ares-nothere: not found on PATH")
    finally:
        check(w.sh("beanjar stop dev"))
        check(w.sh("beanjar delete dev"))
