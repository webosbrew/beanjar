# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's settings and identity, and the library's and the machine's, from the shell: config,
identity, key, snapshot, library config and host config (with prune-layer-images)."""

import json
import os

import pytest
from beanjar.vm import keys
from cases import WorldCase, slurp
from e2e import check


class MovedTest(WorldCase):
    """The CLI cases of tests/unit/manager/test_manager.py that drive nothing but the CLI."""

    def test_authorized_keys(self):
        """beanjar identity authorized-keys show|reset|add NAME: what the guest gets, each key with
        whose it is. A new VM has only its own client key; add --mine adds the user's ~/.ssh/*.pub (certificates and
        private keys left out) without their comments; reset takes them out again, as for a VM
        made when their keys went in by default."""
        self.cli("create", "tv1", "--import", "--firmware", self.fw_src)
        ident = os.path.join(self.lib_dir, "vms", "tv1", "identity")
        path = os.path.join(ident, "authorized_keys")

        def show(verb="show", *more):
            return json.loads(self.cli("identity", "authorized-keys", verb, "tv1", *more, "--json"))

        def whose(r):
            return [(k["type"], k["whose"]) for k in r["keys"]]

        self.assertEqual(whose(show()), [("ssh-ed25519", "vm")])
        self.assertEqual(show()["path"], path)
        self.assertEqual(whose(show("add", "--mine")), [
            ("ssh-ed25519", "mine"), ("ssh-rsa", "mine"), ("ssh-ed25519", "vm")
        ])  # fmt: skip
        self.assertEqual(whose(show("add", "--mine")), whose(show()), "each key once")
        with open(path) as f:
            text = f.read()
        self.assertNotIn("me@pc", text)
        self.assertIn("ssh-rsa AAAArsa\n", text)
        self.assertNotIn("AAAAcert", text)
        self.assertNotIn("PRIVATE", text)
        self.assertEqual(whose(show("reset")), [("ssh-ed25519", "vm")])
        with open(path) as f:
            self.assertEqual(f.read(), keys.AUTHORIZED_HEADER)
        # a VM made when the user's keys went in by default, comments and all
        with open(path, "a") as f:
            f.write("ssh-rsa AAAArsa me@pc\nssh-ed25519 AAAAother someone@else\n")
        self.assertEqual(
            whose(show()), [("ssh-rsa", "mine"), ("ssh-ed25519", "other"), ("ssh-ed25519", "vm")]
        )
        self.assertIn("beanjar tv1", slurp(os.path.join(ident, "id_ed25519.pub")))
        self.assertIn(
            "reset: 2 key(s) removed", self.cli("identity", "authorized-keys", "reset", "tv1")
        )
        self.assertEqual(whose(show()), [("ssh-ed25519", "vm")])
        # a line that is not a key is refused rather than handed over as it is
        with open(path, "a") as f:
            f.write("me@pc\n")
        self.assertIn(
            "not a public key line",
            self.cli("identity", "authorized-keys", "show", "tv1", ok=False),
        )

    def test_lg_services(self):
        """lg_services (network.lg_services, NET_LG_SERVICES): real written out, mock the default
        and not written, a bad value refused."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        path = os.path.join(self.lib_dir, "vms", "a", "vm.toml")
        self.assertNotIn("lg_services", slurp(path))
        self.cli("config", "set", "a", "lg_services=real")
        self.assertIn('lg_services = "real"', slurp(path))
        self.assertIn("lg_services", self.cli("config", "set", "a", "lg_services=on", ok=False))
        self.cli("config", "set", "a", "lg_services=mock")
        self.assertNotIn("lg_services", slurp(path))
        self.cli("config", "set", "a", "lg_services=real")
        self.cli("config", "unset", "a", "lg_services")
        self.assertNotIn("lg_services", slurp(path))

    def test_lan_access(self):
        """lan_access (network.lan_access, NET_LAN_ACCESS): on written out, off the default and
        not; `unset` brings off back; a link=lan VM refuses it."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        path = os.path.join(self.lib_dir, "vms", "a", "vm.toml")
        self.assertNotIn("lan_access", slurp(path))
        self.cli("config", "set", "a", "lan_access=on")
        self.assertIn('lan_access = "on"', slurp(path))
        self.assertIn("lan_access", self.cli("config", "set", "a", "lan_access=yes", ok=False))
        self.cli("config", "set", "a", "lan_access=off")
        self.assertNotIn("lan_access", slurp(path))
        self.cli("config", "set", "a", "lan_access=on")
        self.cli("config", "unset", "a", "lan_access")
        self.assertNotIn("lan_access", slurp(path))
        self.cli("config", "set", "a", "lan_access=on")
        self.assertIn(
            "lan_access is for link=nat",
            self.cli("config", "set", "a", "link=lan", ok=False),
        )

    def test_debug_mode_setting(self):
        """debug_mode: debug is the default and is not written out; event and release are, as
        DEBUG_MODE; unset (or debug) brings the default back; anything else is refused."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        path = os.path.join(self.lib_dir, "vms", "a", "vm.toml")
        self.assertIsNone(self.cli_json("config", "show", "a")["debug_mode"])
        self.assertEqual(
            self.cli_json("config", "set", "a", "debug_mode=release")["debug_mode"], "release"
        )
        self.assertIn('debug_mode = "release"', slurp(path))
        self.assertEqual(self.info("a")["debug_mode"], "release")
        self.assertIn("debug_mode", self.cli("config", "set", "a", "debug_mode=quiet", ok=False))
        self.assertIn("unset", self.cli("config", "set", "a", "debug_mode=", ok=False))
        self.assertEqual(
            self.cli_json("config", "set", "a", "debug_mode=event")["debug_mode"], "event"
        )
        self.assertIsNone(self.cli_json("config", "unset", "a", "debug_mode")["debug_mode"])
        self.assertNotIn("debug_mode", slurp(path))
        self.cli("config", "set", "a", "debug_mode=release")
        self.cli("config", "set", "a", "debug_mode=debug")
        self.assertNotIn("debug_mode", slurp(path))


@pytest.fixture(scope="module")
def w(make_world):
    w = make_world("settings")
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"))
    return w


def test_config(w):
    shown = check(w.sh("beanjar config show tv --json")).json()
    assert (shown["smp"], shown["mem"], shown["tags"]) == (4, None, None), shown
    assert check(w.sh("beanjar config set tv smp=2 mem=1024 --json")).json()["smp"] == 2
    check(w.sh("beanjar config show tv"), out="smp: 2")
    check(w.sh("beanjar config set tv listen=127.0.1.201"), out="listen: 127.0.1.201")
    assert check(w.sh("beanjar config unset tv listen --json")).json()["listen"] is None
    check(w.sh("beanjar config unset tv mem"), 2, err="mem has no unset")
    check(w.sh("beanjar config set tv nokey=1"), 2)
    check(w.sh("beanjar config set tv smp=many"), 1)
    check(w.sh("beanjar config unset tv smp"), 2, err="smp has no unset")
    check(w.sh("beanjar config set tv"), 2)
    check(w.sh("beanjar config set --help"), out="KEY=VALUE")
    check(w.sh("beanjar config set tv smp=4"))


def test_identity(w):
    before = check(w.sh("beanjar show tv --json")).json()
    r = check(w.sh("beanjar identity reset tv --json")).json()
    assert r["name"] == "tv"
    after = check(w.sh("beanjar show tv --json")).json()
    assert (after["mac"], after["serial"]) != (before["mac"], before["serial"])
    keys_ = check(w.sh("beanjar identity authorized-keys show tv --json")).json()
    assert [k["whose"] for k in keys_["keys"]] == ["vm"]
    os.makedirs(os.path.join(w.home, ".ssh"), exist_ok=True)
    with open(os.path.join(w.home, ".ssh", "id_ed25519.pub"), "w") as f:
        f.write("ssh-ed25519 AAAAmine me@pc\n")
    added = check(w.sh("beanjar identity authorized-keys add tv --mine --json")).json()
    assert sorted(k["whose"] for k in added["keys"]) == ["mine", "vm"]
    check(w.sh("beanjar identity authorized-keys add tv"), 2)  # --mine is the only source
    check(w.sh("beanjar identity authorized-keys reset tv"), out="reset: 1 key(s) removed")
    with open(keys_["path"]) as f:
        assert f.read() == keys.AUTHORIZED_HEADER


MODEL_KEY = "dGhyb3dhd2F5LW1vZGVsLWtleS0zMi1ieXRlcy1vayE="  # a made-up test key, not a secret  gitleaks:allow


def test_keys(w):
    assert check(w.sh("beanjar key model show tv --json")).json()["model_key"] is False
    key = os.path.join(w.home, "model.key")
    with open(key, "w") as f:
        f.write(MODEL_KEY + "\n")
    r = check(w.sh(f"beanjar key model set tv {key} --json"))
    assert MODEL_KEY not in r.out + r.err, "the key is never printed"
    assert check(w.sh("beanjar key model show tv --json")).json()["model_key"] is True
    listed = check(w.sh("beanjar key list tv --json"))
    assert listed.json()["name"] == "tv" and MODEL_KEY not in listed.out
    # a secret only from a file: a key given as the word is a file that is not there
    check(w.sh(f"beanjar key model set tv {MODEL_KEY}"), 1)
    check(w.sh("beanjar key model set tv"), 2)
    with open(key, "w") as f:
        f.write("short\n")
    check(w.sh(f"beanjar key model set tv {key}"), 1, err="44 base64 characters")
    check(w.sh("beanjar key model unset tv"))
    assert check(w.sh("beanjar key model show tv --json")).json()["model_key"] is False


def test_snapshots(w):
    state = os.path.join(w.vm_dir("tv"), "state")
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, "db8.img"), "wb") as f:
        f.write(b"before")
    made = check(w.sh("beanjar snapshot create tv s1 --json")).json()
    assert (made["name"], made["dir"]) == ("s1", os.path.join(w.vm_dir("tv"), "snapshots", "s1"))
    listed = check(w.sh("beanjar snapshot list tv --json")).json()
    assert "s1" in str(listed), listed
    check(w.sh("beanjar snapshot show tv s1"), out="s1")
    check(w.sh("beanjar snapshot create tv s1"), 1)  # exists
    with open(os.path.join(state, "db8.img"), "wb") as f:
        f.write(b"after")
    check(w.sh("beanjar snapshot reset tv s1"))
    assert slurp(os.path.join(state, "db8.img"), "rb") == b"before"
    check(w.sh("beanjar snapshot show tv nope"), 1)
    check(w.sh("beanjar snapshot delete tv s1"))
    check(w.sh("beanjar snapshot delete tv s1"), 1)
    check(w.sh("beanjar start tv"))
    try:
        check(w.sh("beanjar snapshot create tv s2"), 1, err="a snapshot needs it off")
    finally:
        check(w.sh("beanjar stop tv"))


def test_library_config(w):
    shown = check(w.sh("beanjar library config show --json")).json()
    assert "mac_prefix" in shown and "addresses" in shown, shown
    check(w.sh("beanjar library config set addresses=127.0.3"), out="addresses: 127.0.3")
    assert check(w.sh("beanjar show tv --json")).json()["address"].startswith("127.0.3.")
    check(w.sh("beanjar library config unset addresses"), 2, err="addresses has no unset")
    check(w.sh("beanjar library config set addresses=127.0.1"))
    check(w.sh("beanjar library config unset lan_parent"))
    check(w.sh("beanjar library config set max_running=2"), 2, err="KEY one of")
    check(w.sh("beanjar library config set"), 2)


def test_host_config(w):
    path = os.path.join(w.env["XDG_CONFIG_HOME"], "beanjar", "config.toml")
    check(w.sh("beanjar host config set max_running=2"), out="max_running: 2")
    assert "max_running = 2" in slurp(path)
    assert check(w.sh("beanjar host config show --json")).json()["max_running"] == 2
    check(w.sh("beanjar host config set max_running=0"), 1, err="a whole number from 1")
    check(w.sh("beanjar host config set repo=/x"), 2, err="KEY one of max_running")
    check(w.sh("beanjar host config unset max_running"), out="max_running: (not set: no limit)")
    check(w.sh("beanjar host config set firmware_dirs=rel"), 1, err="not an absolute directory")


def test_prune_layer_images(w):
    images = os.path.join(w.lib, "layer-images")
    r = check(w.sh("beanjar host prune-layer-images --dry-run --json")).json()
    assert isinstance(r, dict), r
    check(w.sh("beanjar host prune-layer-images"))
    assert not os.path.exists(images) or os.listdir(images) == []
