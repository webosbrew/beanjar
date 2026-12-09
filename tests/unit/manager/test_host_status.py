#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar host status (cli/hoststatus.py, runtime/hoststatus.py): set, unset and show of this
machine's reason with the time it was set, the running VMs' reasons in the view, a registered
host asked over ssh (the ssh runner is replaced: no network), and the view of every host with a
silent one marked unreachable."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "lib"))
import hostfake  # noqa: E402
from beanjar.access import remote  # noqa: E402
from beanjar.cli import main  # noqa: E402
from beanjar.runtime import hoststatus, vmunits  # noqa: E402

UTC = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class FakeHosts:
    """remote.transport: a host's `beanjar host status ...`, answered as that host's own beanjar
    would; "down" is a host that does not answer."""

    def __init__(self):
        self.hosts = {}  # {name: {"status": object, "down": reason}}
        self.calls = []

    def __call__(self, argv, stdin=None, on_stderr=None, timeout=None):
        host = argv[argv.index("--") + 1].removesuffix(".example")
        words = argv[argv.index("--") + 2].split()[1:]
        self.calls.append((host, words))
        h = self.hosts[host]
        if h.get("down"):
            return 255, b"", f"ssh: {h['down']}\n"
        if words == ["--version", "--json"]:
            return 0, json.dumps(hostfake.identity()).encode(), ""
        if h.get("old"):  # a beanjar without host status: argparse's usage error
            err = json.dumps({"error": "the verb comes first: beanjar host show status"})
            return 2, b"", err + "\n"
        assert words[:2] == ["host", "status"], words
        verb = words[2]
        if verb == "set":
            h["status"] = dict(
                h["status"], reason=words[4].partition("=")[2], since="2026-12-09T05:00:00Z"
            )
        elif verb == "unset":
            h["status"] = dict(h["status"], reason=None, since=None)
        return 0, json.dumps(h["status"]).encode(), ""


def status(reason=None, since=None, vms=()):
    return {"reason": reason, "since": since, "user": "u", "by": None, "vms": list(vms)}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        env = {
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "BEANJAR_LIBRARY": os.path.join(self.tmp, "lib"),
            "XDG_RUNTIME_DIR": self.tmp,
        }
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.units = {}
        patch = mock.patch.object(vmunits, "vm_units", lambda: self.units)
        patch.start()
        self.addCleanup(patch.stop)
        self.fake = FakeHosts()
        patch = mock.patch.object(remote, "transport", self.fake)
        patch.start()
        self.addCleanup(patch.stop)

    def beanjar(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        out.buffer = io.BytesIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def json(self, *argv):
        rc, out, err = self.beanjar(*argv, "--json")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def add_host(self, name, **spec):
        self.fake.hosts[name] = spec
        remote.add_host(name, f"ssh://{name}.example")

    def vm_up(self, unit, reason=None, when="2026-12-09T14:00:00+0900"):
        self.units[unit] = {"Id": f"{unit}.service"}
        d = vmunits.unit_runtime_dir(unit)
        os.makedirs(d)
        if reason:
            with open(os.path.join(d, vmunits.REASON_FILE), "w") as f:
                json.dump({"text": reason, "set": when, "user": "agent", "by": "scratch"}, f)


class Local(Base):
    def test_unset_by_default(self):
        o = self.json("host", "status", "show", "local")
        self.assertEqual(
            o,
            {"host": "local", "reason": None, "since": None, "user": None, "by": None,
             "vms": [], "unreachable": None, "unsupported": None},
        )  # fmt: skip
        rc, out, _ = self.beanjar("host", "status", "show", "local")
        self.assertEqual((rc, out.splitlines()[0]), (0, "local: no reason"))

    def test_set_records_the_utc_time_and_unset_clears_it(self):
        o = self.json("host", "status", "set", "local", "reason=regress run x", "--by", "me")
        self.assertEqual((o["reason"], o["by"]), ("regress run x", "me"))
        self.assertRegex(o["since"], UTC)
        self.assertEqual(self.json("host", "status", "show", "local")["since"], o["since"])
        rc, out, _ = self.beanjar("host", "status", "show", "local")
        self.assertRegex(out.splitlines()[0], r"^local: regress run x \(set \S+Z by \S+, me\)$")
        self.assertEqual(self.json("host", "status", "unset", "local", "reason")["reason"], None)
        self.assertEqual(self.json("host", "status", "show", "local")["since"], None)
        self.assertFalse(os.path.exists(hoststatus.status_path()))

    def test_kept_between_calls_in_one_file(self):
        self.beanjar("host", "status", "set", "local", "reason=a  b\nc")
        with open(hoststatus.status_path()) as f:
            self.assertEqual(json.load(f)["reason"], "a b c")
        self.assertEqual(os.stat(hoststatus.status_path()).st_mode & 0o777, 0o600)

    def test_usage_errors(self):
        for argv in (
            ("set", "local", "reason="), ("set", "local", "colour=red"), ("unset", "local", "x"),
            ("show",), ("show", "local", "--all"),
        ):  # fmt: skip
            with self.subTest(argv):
                rc, _out, err = self.beanjar("host", "status", *argv)
                self.assertEqual(rc, 2, err)
        rc, _out, err = self.beanjar("host", "status", "set", "nohost", "reason=x")
        self.assertEqual(rc, 1)
        self.assertIn("no host named nohost", err)

    def test_running_vms_with_their_reasons(self):
        self.vm_up("beanjar-vm-lib_ab12cd-tv1", "bisect the sound")
        self.vm_up("beanjar-vm-regress-m2-dreadlocks")
        o = self.json("host", "status", "show", "local")
        self.assertEqual(
            [(v["name"], v["reason"], v["by"]) for v in o["vms"]],
            [("m2-dreadlocks", None, None), ("tv1", "bisect the sound", "scratch")],
        )
        self.assertEqual(o["vms"][1]["since"], "2026-12-09T05:00:00Z")  # +0900 as UTC
        out = self.beanjar("host", "status", "show", "local")[1]
        self.assertRegex(out, r"tv1\s+bisect the sound\s+2026-12-09T05:00:00Z\s+agent, scratch")

    def test_a_vms_own_status_carries_the_time(self):
        self.vm_up("beanjar-vm-lib_ab12cd-tv1", "x", when="2026-12-09T14:00:00+0900")
        reason = vmunits.unit_reason("beanjar-vm-lib_ab12cd-tv1")
        self.assertEqual(reason["set"], "2026-12-09T14:00:00+0900")
        made = vmunits.set_unit_reason("beanjar-vm-lib_ab12cd-tv1", "y")
        self.assertTrue(made["set"])
        self.assertIn(f"(set {made['set']}", vmunits.reason_line(made))


class Remote(Base):
    def test_a_registered_host_does_it_itself(self):
        self.add_host("pi", status=status())
        o = self.json("host", "status", "set", "pi", "reason=deploy", "--by", "me")
        self.assertEqual(
            (o["host"], o["reason"], o["since"]), ("pi", "deploy", "2026-12-09T05:00:00Z")
        )
        asked = [w for h, w in self.fake.calls if w[:2] == ["host", "status"]]
        self.assertEqual(
            asked, [["host", "status", "set", "local", "reason=deploy", "--by", "me", "--json"]]
        )
        self.assertEqual(self.json("host", "status", "show", "pi")["reason"], "deploy")
        self.assertEqual(self.json("host", "status", "unset", "pi", "reason")["reason"], None)
        self.assertFalse(os.path.exists(hoststatus.status_path()))  # nothing set here

    def test_a_silent_host_is_an_error(self):
        self.add_host("pi", status=status(), down="Connection timed out")
        rc, _out, err = self.beanjar("host", "status", "show", "pi")
        self.assertEqual(rc, 1)
        self.assertIn("Connection timed out", err)


class AllHosts(Base):
    def test_every_host_and_an_unreachable_one(self):
        self.vm_up("beanjar-vm-lib_ab12cd-tv1", "here")
        vm = {"name": "tv9", "unit": "u", "reason": "there", "since": "2026-12-09T04:00:00Z",
              "user": "x", "by": None}  # fmt: skip
        self.add_host("pi", status=status("regress run a", "2026-12-09T03:00:00Z", [vm]))
        self.add_host("gone", status=status(), down="No route to host")
        o = self.json("host", "status", "show", "--all")
        self.assertEqual([h["host"] for h in o], ["local", "pi", "gone"])
        self.assertEqual(o[1]["reason"], "regress run a")
        self.assertEqual(o[1]["vms"][0]["reason"], "there")
        self.assertEqual(o[0]["vms"][0]["reason"], "here")
        self.assertIn("No route to host", o[2]["unreachable"])
        self.assertEqual((o[2]["reason"], o[2]["vms"]), (None, []))
        self.assertIsNone(o[0]["unreachable"])
        rc, out, _ = self.beanjar("host", "status", "show", "--all")
        self.assertEqual(rc, 0)
        self.assertIn("pi: regress run a (set 2026-12-09T03:00:00Z", out)
        self.assertIn("gone: unreachable (", out)
        self.assertRegex(out, r"tv9\s+there\s+2026-12-09T04:00:00Z")

    def test_an_older_beanjar_is_unsupported_not_unreachable(self):
        self.add_host("old", status=status(), old=True)
        self.add_host("gone", status=status(), down="No route to host")
        o = self.json("host", "status", "show", "--all")
        old, gone = o[1], o[2]
        self.assertEqual(old["unsupported"], hostfake.identity()["version"])
        self.assertIsNone(old["unreachable"])
        self.assertIsNone(gone["unsupported"])
        self.assertIsNotNone(gone["unreachable"])
        out = self.beanjar("host", "status", "show", "--all")[1]
        self.assertIn(
            f"old: no host status (beanjar {old['unsupported']}; update its packages)", out
        )
        self.assertIn("gone: unreachable (", out)
        rc, _o, err = self.beanjar("host", "status", "show", "old")
        self.assertEqual(rc, 1)
        self.assertIn("no host status", err)

    def test_a_host_that_answers_nonsense_is_unreachable_not_fatal(self):
        self.add_host("odd", status={"nonsense": 1})
        o = self.json("host", "status", "show", "--all")
        self.assertEqual(o[1]["host"], "odd")
        self.assertIn("not a status object", o[1]["unreachable"])


if __name__ == "__main__":
    unittest.main()
