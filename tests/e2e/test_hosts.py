# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Other hosts from the shell: host add, list, show and remove, and the commands that forward
HOST/NAME, through the loopback host (tests/lib/world.py: the world pi reached through
tests/fakes/fake-ssh, which runs here's ssh commands in pi's world). Each forwarded command is
checked against what pi's own beanjar says of its VM, and against the ssh call it made."""

import json

import pytest
import world as worlds
from beanjar.guestside import compat
from e2e import check


@pytest.fixture(scope="module")
def pair(make_world):
    here, pi = make_world("here"), make_world("pi")
    check(pi.sh(f"beanjar create tv --import --firmware {pi.firmware}"))
    return here, pi


def test_host_add_list_show_remove(pair):
    here, pi = pair
    check(here.sh("beanjar host list"), out="")
    r = check(here.sh("beanjar host add pi ssh://pi.example --json")).json()
    assert (r["name"], r["uri"]) == ("pi", "ssh://pi.example"), r
    worlds.reach(here, pi, "pi")
    check(here.sh("beanjar host add pi ssh://other.example"), 1)  # the name is taken
    check(here.sh("beanjar host add bad/name ssh://x.example"), 1)
    check(here.sh("beanjar host add x not-a-uri"), 1)
    hosts = check(here.sh("beanjar host list --json")).json()
    assert [(h["name"], h["uri"]) for h in hosts] == [("pi", "ssh://pi.example")], hosts
    shown = check(here.sh("beanjar host show pi --json")).json()
    assert shown["protocol"] == compat.PROTOCOL, shown
    check(here.sh("beanjar host show nohost"), 1, err="no host named nohost")
    check(here.sh("beanjar host add gone ssh://gone.example"))
    check(here.sh("beanjar host show gone"), 1)  # it does not answer
    check(here.sh("beanjar host remove gone"))
    check(here.sh("beanjar host remove gone"), 1)
    assert [h["name"] for h in check(here.sh("beanjar host list --json")).json()] == ["pi"]


def forwarded(here, line):
    """here's ssh calls that line made."""
    before = len(here.ssh_calls())
    r = here.sh(line)
    return r, here.ssh_calls()[before:]


def test_forwarded_commands(pair):
    here, pi = pair
    rows = check(here.sh("beanjar list --json")).json()
    assert [(r["host"], r["name"], r["state"]) for r in rows] == [("pi", "tv", "Off")]
    assert check(here.sh("beanjar list --local --json")).json() == []
    assert [r["name"] for r in check(here.sh("beanjar list --host pi --json")).json()] == ["tv"]
    there = check(pi.sh("beanjar show tv --json")).json()
    shown = check(here.sh("beanjar show pi/tv --json")).json()
    assert (shown["host"], shown["dir"], shown["mac"]) == ("pi", there["dir"], there["mac"])
    r, calls = forwarded(here, "beanjar config set pi/tv smp=2 --json")
    assert check(r).json()["smp"] == 2 and calls, calls
    assert calls[-1][-5:] == ["beanjar", "config", "set", "local/tv", "smp=2"] or " ".join(
        calls[-1]
    ).endswith("beanjar config set local/tv smp=2 --json"), calls
    assert check(pi.sh("beanjar config show tv --json")).json()["smp"] == 2
    check(here.sh("beanjar config unset pi/tv listen"))
    assert check(here.sh("beanjar key list pi/tv --json")).json()["name"] == "tv"
    keys = check(here.sh("beanjar identity authorized-keys show pi/tv --json")).json()
    assert [k["whose"] for k in keys["keys"]] == ["vm"]
    assert check(here.sh("beanjar snapshot list pi/tv --json")).json() is not None
    assert check(here.sh("beanjar io tuner list pi/tv --json")).json()["tuner"] is False
    password = check(pi.sh("beanjar vnc password show tv")).out
    assert check(here.sh("beanjar vnc password show pi/tv")).out == password
    check(here.sh("echo throwaway-remote | beanjar vnc password set pi/tv"))
    assert check(pi.sh("beanjar vnc password show tv")).out == "throwaway-remote\n"
    # its life: start, status, log, stop, on pi
    r = check(here.sh("beanjar start pi/tv --json")).json()
    assert (r["name"], r["state"]) == ("tv", "running"), r
    try:
        assert check(pi.sh("beanjar show tv --json")).json()["state"] == "Running"
        status = check(here.sh("beanjar status show pi/tv --json")).json()
        assert status["name"] == "tv", status
        check(here.sh("beanjar log show pi/tv logs/console.log"), out="debug shell")
        check(here.sh("beanjar start pi/tv"), 1, err="already running")
    finally:
        check(here.sh("beanjar stop pi/tv"))
    assert check(pi.sh("beanjar show tv --json")).json()["state"] == "Off"
    check(here.sh("beanjar show pi/nope"), 1, err="no VM named nope")
    # the error of another host's beanjar with --json: its object alone on stderr, as here's (a
    # development checkout's guest payload drifts: that is in the object, not a warning line)
    r = here.sh("beanjar show pi/nope --json")
    assert (r.rc, r.out) == (1, ""), r
    err = json.loads(r.err)
    assert err["error"] == "no VM named nope", r
    assert err.get("drift"), r  # the stand-in host drifts


def test_clone_between_hosts(pair):
    here, pi = pair
    check(here.sh(f"beanjar create mine --import --firmware {here.firmware}"))
    # DEST's host needs SRC's firmware at the same path: pi's own VM copied here
    r = check(here.sh("beanjar clone pi/tv copy --json")).json()
    assert (r["name"], r["host"], r["source"]) == ("copy", None, "pi/tv"), r
    names = sorted(
        (r["host"] or "", r["name"]) for r in check(here.sh("beanjar list --json")).json()
    )
    assert names == [("", "copy"), ("", "mine"), ("pi", "tv")], names
    check(here.sh("beanjar delete copy"))
    check(here.sh("beanjar delete mine"))


def test_host_library(pair):
    """A host with a library of its own (host add --remote-library): every command sent to it is
    told --library PATH, so HOST/NAME reaches a VM of that library, not of the host's default."""
    here, pi = pair
    other = f"{pi.dir}/other-library"
    check(pi.sh(f"beanjar --library {other} create dev --import --firmware {pi.firmware}"))
    worlds.reach(here, pi, "pi")
    if "pi" not in [h["name"] for h in check(here.sh("beanjar host list --json")).json()]:
        check(here.sh("beanjar host add pi ssh://pi.example"))
    try:
        # without a library the host's default one answers: no such VM
        check(here.sh("beanjar show pi/dev"), 1, err="no VM named dev")
        check(here.sh("beanjar host add devlib ssh://pi.example --remote-library relative"), 1)
        r = check(
            here.sh(f"beanjar host add devlib ssh://pi.example --remote-library {other} --json")
        ).json()
        assert (r["name"], r["library"]) == ("devlib", other), r
        hosts = {h["name"]: h for h in check(here.sh("beanjar host list --json")).json()}
        assert (hosts["devlib"]["library"], hosts["pi"]["library"]) == (other, None), hosts
        assert "LIBRARY" in check(here.sh("beanjar host list")).out
        shown = check(here.sh("beanjar host show devlib --json")).json()
        assert shown["library"] == other and shown["protocol"] == compat.PROTOCOL, shown
        assert f"library: {other}" in check(here.sh("beanjar host show devlib")).out
        there = check(pi.sh(f"beanjar --library {other} show dev --json")).json()
        got = check(here.sh("beanjar show devlib/dev --json")).json()
        assert (got["host"], got["dir"]) == ("devlib", there["dir"]), got
        before = len(here.ssh_calls())
        check(here.sh("beanjar config set devlib/dev smp=2"))
        assert any(f"--library {other}" in " ".join(c) for c in here.ssh_calls()[before:])
        assert check(pi.sh(f"beanjar --library {other} config show dev --json")).json()["smp"] == 2
        # the host's default library has no such VM, and is untouched
        check(pi.sh("beanjar show dev"), 1)
        assert [r["name"] for r in check(here.sh("beanjar list --host pi --json")).json()] == ["tv"]
        assert [r["name"] for r in check(here.sh("beanjar list --host devlib --json")).json()] == [
            "dev"
        ]
    finally:
        here.sh("beanjar host remove devlib")
