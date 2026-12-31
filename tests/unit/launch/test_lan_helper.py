# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar-lan-helper (host/helpers/network/lan-helper.c), the one privileged step of link=lan:
what it refuses (a PARENT that is not a physical Ethernet interface, a MAC that is not six hex
octets or is multicast, a PID that is not the caller's or is in its own network namespace) and what
it then asks of iproute2 (the contract in its header comment and in docs/dev/architecture/network.md:
a macvlan lan0 in bridge mode on PARENT with that MAC, made straight into the namespace of PID, by
`ip` with an empty environment and CAP_NET_ADMIN as an ambient capability).

The source is compiled here with its two fixed paths pointed at a fake sysfs (interfaces of every
kind) and a stand-in `ip` that records what it was given; nothing else of it is changed. The
privileged run happens in a user namespace of its own (`unshare -r`), whose root holds the
capability, with the VM's namespace a network namespace made there."""

import os
import shutil
import subprocess
import tempfile
import unittest

from launchkit import TOP

SOURCE = os.path.join(TOP, "host", "helpers", "network", "lan-helper.c")
MAC = "02:11:22:33:44:55"
CAP_NET_ADMIN = 12

FAKE_IP = """#!/bin/sh
{
  echo "argv0=$0"
  for a in "$@"; do echo "arg=$a"; done
  env | sed 's/^/env=/'
  sed -n 's/^CapAmb:\\t/amb=/p' /proc/self/status
} > "@OUT@"
"""


def unshare_works():
    try:
        return (
            subprocess.run(
                ["unshare", "-r", "true"], capture_output=True, timeout=20, check=False
            ).returncode
            == 0
        )
    except OSError:
        return False


class LanHelperTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("gcc"):
            raise unittest.SkipTest("no C compiler")
        cls.tmp = tempfile.mkdtemp(prefix="beanjar-lanhelper-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.sysfs = os.path.join(cls.tmp, "net")
        cls.ip = os.path.join(cls.tmp, "ip")
        cls.out = os.path.join(cls.tmp, "ip.out")
        with open(cls.ip, "w") as f:
            f.write(FAKE_IP.replace("@OUT@", cls.out))
        os.chmod(cls.ip, 0o755)
        with open(SOURCE) as f:
            src = f.read()
        for was, now in (
            ('"/sys/class/net"', f'"{cls.sysfs}"'),
            ('"/usr/sbin/ip"', f'"{cls.ip}"'),
            ('"/sbin/ip"', f'"{cls.ip}"'),
        ):
            assert was in src, was
            src = src.replace(was, now)
        c = os.path.join(cls.tmp, "lan-helper.c")
        with open(c, "w") as f:
            f.write(src)
        cls.helper = os.path.join(cls.tmp, "helper")
        subprocess.run(
            ["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-o", cls.helper, c], check=True
        )
        # the interfaces: (name, type, files and directories it has)
        for name, kind, has in (
            ("eth0", "1", ("device",)),
            ("enp3s0", "1", ("device",)),
            ("wlan0", "1", ("device", "wireless")),
            ("wlan1", "1", ("device", "phy80211")),
            ("veth0", "1", ()),
            ("br0", "1", ("device", "bridge")),
            ("bond0", "1", ("device", "bonding")),
            ("lo", "772", ("device",)),
            ("tun0", "65534", ("device",)),
        ):
            d = os.path.join(cls.sysfs, name)
            os.makedirs(d)
            with open(os.path.join(d, "type"), "w") as f:
                f.write(kind + "\n")
            for h in has:
                os.makedirs(os.path.join(d, h))

    def helper_run(self, *args, **kw):
        p = subprocess.run(
            [self.helper, *args],
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
            **kw,
        )
        return p.returncode, p.stderr

    def vm_namespace(self):
        """A process in a network namespace of its own that is the caller's (the VM's)."""
        p = subprocess.Popen(
            ["unshare", "-rn", "sleep", "60"], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        end = 0
        # its namespace is its own once it has exec'd sleep
        while end < 100:
            try:
                if "sleep" in open(f"/proc/{p.pid}/comm").read():
                    break
            except OSError:
                pass
            subprocess.run(["sleep", "0.05"])
            end += 1
        return p.pid

    # -- what it refuses

    def refused(self, args, message, rc=1):
        got, err = self.helper_run(*args)
        self.assertEqual(got, rc, err)
        self.assertIn(message, err, args)
        self.assertFalse(os.path.exists(self.out), "ip must not have run")

    def test_usage(self):
        for args in (
            (),
            ("macvlan",),
            ("macvlan", "eth0", MAC),
            ("link", "eth0", MAC, "1"),
            ("macvlan", "eth0", MAC, "1", "x"),
        ):
            self.refused(args, "usage: beanjar-lan-helper macvlan PARENT MAC PID", rc=2)

    def test_parent_must_be_a_physical_ethernet_interface(self):
        pid = str(os.getpid())
        for parent, message in (
            ("missing0", "no such network interface"),
            ("lo", "not an Ethernet interface"),
            ("tun0", "not an Ethernet interface"),
            ("wlan0", "wireless"),
            ("wlan1", "wireless"),
            ("veth0", "a virtual interface"),
            ("br0", "a bridge or bond"),
            ("bond0", "a bridge or bond"),
            ("", "not an interface name"),
            (".", "not an interface name"),
            ("..", "not an interface name"),
            ("../eth0", "not an interface name"),
            ("eth0/../lo", "not an interface name"),
            ("a" * 16, "not an interface name"),
            ("eth 0", "not an interface name"),
        ):
            with self.subTest(parent=parent):
                self.refused(("macvlan", parent, MAC, pid), message)

    def test_mac_must_be_six_hex_octets_and_unicast(self):
        pid = str(os.getpid())
        for mac, message in (
            ("", "six hex octets with colons"),
            ("02:11:22:33:44", "six hex octets with colons"),
            ("02:11:22:33:44:55:66", "six hex octets with colons"),
            ("02-11-22-33-44-55", "six hex octets with colons"),
            ("02:11:22:33:44:5g", "six hex octets with colons"),
            ("0211:22:33:44:55:6", "six hex octets with colons"),
            ("01:11:22:33:44:55", "a multicast address"),
            ("ff:ff:ff:ff:ff:ff", "a multicast address"),
            ("33:33:00:00:00:01", "a multicast address"),
        ):
            with self.subTest(mac=mac):
                self.refused(("macvlan", "eth0", mac, pid), message)

    def others_pid(self):
        """A process of another user: PID 1, or where PID 1 is the caller's own (root in a
        container, as in CI) one started as nobody."""
        if os.stat("/proc/1").st_uid != os.getuid():
            return 1
        try:
            p = subprocess.Popen(
                ["sleep", "60"], user=65534, group=65534, extra_groups=[], stdin=subprocess.DEVNULL
            )
        except OSError as e:
            self.skipTest(f"PID 1 is the caller's and no process of another user can be made: {e}")
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p.pid

    def test_pid_must_be_the_callers(self):
        self.refused(
            ("macvlan", "eth0", MAC, str(self.others_pid())), "not a process of the caller"
        )

    def test_pid_must_be_a_process_in_another_namespace(self):
        for pid, message in (
            ("", "not a pid"),
            ("12a", "not a pid"),
            ("-1", "not a pid"),
            ("../self", "not a pid"),
            ("12345678901", "not a pid"),
            ("4194305", "no such process"),
            (str(os.getpid()), "in the host's network namespace"),
        ):
            with self.subTest(pid=pid):
                self.refused(("macvlan", "eth0", MAC, pid), message)

    def test_checks_run_parent_then_mac_then_pid(self):
        got, err = self.helper_run("macvlan", "veth0", "01:00:00:00:00:00", "x")
        self.assertIn("a virtual interface", err)
        got, err = self.helper_run("macvlan", "eth0", "01:00:00:00:00:00", "x")
        self.assertIn("a multicast address", err)

    def test_valid_request_without_the_capability_says_so(self):
        """Every check passed; the capability is missing (a helper without its file capability)."""
        if not unshare_works():
            self.skipTest("no user namespaces")
        pid = self.vm_namespace()
        got, err = self.helper_run("macvlan", "eth0", MAC, str(pid))
        self.assertEqual(got, 1, err)
        self.assertIn("CAP_NET_ADMIN unavailable", err)
        self.assertFalse(os.path.exists(self.out))

    # -- what it asks of ip

    def privileged(self, parent, mac):
        """The helper run as the root of a user namespace (which has the capability) with a VM
        namespace made there; the stand-in ip's record, as {key: [values]}."""
        if not unshare_works():
            self.skipTest("no user namespaces")
        script = (
            f"unshare -n sleep 60 & T=$!; sleep 0.3; "
            f'LAN_HELPER_TEST_SECRET=x {self.helper} macvlan {parent} {mac} "$T"; rc=$?; '
            f'kill "$T"; echo "pid=$T" >> {self.out}.pid; exit $rc'
        )
        p = subprocess.run(
            ["unshare", "-r", "sh", "-c", script],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            env={"PATH": os.environ["PATH"], "HOME": "/nonexistent", "LANG": "C"},
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = {}
        with open(self.out) as f:
            for line in f:
                k, _, v = line.rstrip("\n").partition("=")
                rec.setdefault(k, []).append(v)
        with open(self.out + ".pid") as f:
            rec["target"] = f.read().strip().removeprefix("pid=")
        return rec

    def test_the_destination_contract(self):
        """A macvlan "lan0" in bridge mode on PARENT with the MAC, made in PID's namespace."""
        rec = self.privileged("enp3s0", MAC)
        self.assertEqual(
            rec["arg"],
            [
                "link",
                "add",
                "link",
                "enp3s0",
                "name",
                "lan0",
                "address",
                MAC,
                "netns",
                rec["target"],
                "type",
                "macvlan",
                "mode",
                "bridge",
            ],
        )
        self.assertEqual(rec["argv0"], [self.ip])

    def test_ip_gets_an_empty_environment_and_the_one_capability(self):
        rec = self.privileged("eth0", MAC)
        # nothing of the caller's environment (the shell adds its own PWD)
        self.assertEqual([e for e in rec.get("env", []) if not e.startswith("PWD=")], [])
        self.assertEqual(int(rec["amb"][0], 16), 1 << CAP_NET_ADMIN)

    def tearDown(self):
        for f in (self.out, self.out + ".pid"):
            try:
                os.unlink(f)
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    unittest.main()
