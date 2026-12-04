#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The manager's VMs of other hosts (beanjar_ui/manager/hosts.py): the list's parsing, its sections,
a host that does not answer and the argv of the actions, with no GTK, display or network."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

TOP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
for package in ("ui", "core"):
    sys.path.append(os.path.join(TOP, "host", package))
from beanjar_ui.manager import hosts  # noqa: E402

ROW = {
    "name": "tv1",
    "state": "Running",
    "detail": "",
    "platform": "webOS 26",
    "firmware": "43.21.89.01-HE_DTV_W22O_AFABATPU",
    "mem": 2560,
    "smp": 4,
    "uptime": 125.0,
    "viewer": None,
    "pid": 7,
    "address": "127.0.1.4",
    "lan_address": None,
    "display": "dbus",
    "layers": ["normal", "gl"],
    "tags": ["scratch"],
    "reason": {"text": "testing", "set": "2026-11-28T11:30:02+0900", "user": "u", "by": None},
}


def fake_run(answers):
    """A subprocess.run that answers by the host named after --host (or the VM after show)."""
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        key = argv[argv.index("--host") + 1] if "--host" in argv else argv[-2]
        what = answers[key]
        if isinstance(what, BaseException):
            raise what
        rc, out, err = what
        return SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    run.calls = calls
    return run


def test_keys():
    assert hosts.key_of("pi", "tv1") == "pi/tv1"
    assert hosts.split_key("pi/tv1") == ("pi", "tv1")
    assert hosts.split_key("tv1") == ("", "tv1")
    assert hosts.split_key(None) == ("", None)


def test_fetch_host_parses_and_sorts():
    rows = [dict(ROW, name="b"), dict(ROW, name="a")]
    run = fake_run({"pi": (0, json.dumps(rows), "beanjar: warning: drift")})
    got = hosts.fetch_host(["beanjar"], {}, "pi", run)
    assert got.warning == "" and [r["name"] for r in got.rows] == ["a", "b"]
    assert run.calls == [["beanjar", "list", "--host", "pi", "--json"]]


def test_fetch_host_failures_are_warnings():
    run = fake_run(
        {
            "down": (1, "", "beanjar: warning: host down: ssh: connection refused\n"),
            "slow": subprocess.TimeoutExpired("x", 1),
            "gone": FileNotFoundError("no beanjar"),
            "junk": (0, "{}", ""),
            "mute": (1, "", ""),
        }
    )
    assert hosts.fetch_host([], {}, "down", run).warning == "host down: ssh: connection refused"
    assert "no answer within" in hosts.fetch_host([], {}, "slow", run).warning
    assert hosts.fetch_host([], {}, "gone", run).warning == "no beanjar"
    assert hosts.fetch_host([], {}, "junk", run).warning.startswith("unreadable answer")
    assert hosts.fetch_host([], {}, "mute", run).warning == "no answer (exit 1)"
    long = hosts.warning_of(1, "x" * 500)
    assert len(long) == hosts.WARNING_MAX and long.endswith("…")


def test_sections_in_host_order_with_notes():
    results = [
        hosts.HostRows("b", rows=[dict(ROW, name="x"), dict(ROW, name="y")]),
        hosts.HostRows("a", warning="host a: unreachable"),
        hosts.HostRows("d"),
    ]
    got = hosts.entries(results, ["a", "b", "c", "d"])
    assert [(e["host"], e["key"], e["kind"]) for e in got] == [
        ("a", "a/", "note"),
        ("b", "b/x", "vm"),
        ("b", "b/y", "vm"),
        ("c", "c/", "note"),  # not asked yet
        ("d", "d/", "note"),
    ]
    assert got[0]["warning"] and got[0]["text"] == "host a: unreachable"
    assert got[3]["text"] == "Asking…" and got[4]["text"] == "No VMs"
    assert hosts.entries(results, []) == []


def test_row_props():
    p = hosts.row_props(ROW)
    assert p["phase"] == "Running" and p["state"] == "Running"
    assert p["specs"] == "webOS 26 · W22O 43.21.89.01 · 2.5 GiB · 4 CPUs"
    assert p["activity"] == "· 2:05" and p["viewer"] is False
    off = hosts.row_props(dict(ROW, state="Off", detail="x", uptime=None, mem=2048, viewer=3))
    assert off["state"] == "Off (x)" and off["activity"] == "" and off["viewer"]
    assert "2 GiB" in off["specs"]


def test_summary_from_list_and_show():
    show = {"link": "nat", "mode": "mitm", "audio": "dbus", "mac": "aa:bb", "serial": "S1"}
    s = hosts.summary("pi", ROW, show)
    assert s["state"] == "Running"
    assert s["source"] == "Running on pi" and s["tv"] == "webOS 26 · W22O 43.21.89.01"
    v = s["values"]
    assert (v["mem"], v["smp"], v["address"], v["network"]) == (
        "2.5 GiB",
        "4",
        "127.0.1.4",
        "NAT · MITM",
    )
    assert v["mac"] == "aa:bb" and v["display"] == "D-Bus"
    assert s["layers"] == ["normal", "gl"] and s["tags"] == ["scratch"]
    assert s["reason"]["text"] == "testing" and s["shown"]["address"]
    bare = hosts.summary("pi", dict(ROW, address=None, reason=None), None)
    assert bare["values"]["mac"] == "" and not bare["shown"]["address"]


def test_action_argv_puts_the_verb_first():
    assert hosts.action_args("start", "pi/tv1") == ["start", "pi/tv1"]
    assert hosts.action_args("start", "pi/tv1", "--reason", "why") == [
        "start",
        "pi/tv1",
        "--reason",
        "why",
    ]
    assert hosts.action_args("viewer open", "pi/tv1") == ["viewer", "open", "pi/tv1"]
    assert hosts.action_args("stop", "pi/tv1", "--unplug", "--force") == [
        "stop",
        "pi/tv1",
        "--unplug",
        "--force",
    ]
    assert hosts.action_args("rename", "pi/tv1", "tv2") == ["rename", "pi/tv1", "tv2"]


def test_settings_commands():
    config = {"smp": 4, "mem": None, "display": "dbus", "tags": ["a", "b"], "link": "nat"}
    before = hosts.settings_text(config)
    assert before["tags"] == "a, b" and before["mem"] == "" and before["smp"] == "4"
    assert hosts.settings_commands("pi/t", before, dict(before)) == []
    after = dict(before, smp="2", mem="1536", display="", tags="a,  c ,")
    assert hosts.settings_commands("pi/t", before, after) == [
        ["config", "set", "pi/t", "smp=2", "mem=1536", "tags=a,c"],
        ["config", "unset", "pi/t", "display"],
    ]


def test_fetch_show_and_config_failures_are_none():
    ok = fake_run({"pi/t": (0, json.dumps({"a": 1}), "")})
    assert hosts.fetch_show([], {}, "pi/t", ok) == {"a": 1}
    assert hosts.fetch_config([], {}, "pi/t", ok) == {"a": 1}
    bad = fake_run({"pi/t": (1, "", "x")})
    assert hosts.fetch_show([], {}, "pi/t", bad) is None
    assert hosts.fetch_config([], {}, "pi/t", bad) is None


def test_fmt_mem():
    assert hosts.fmt_mem(512) == "512 MiB"
    assert hosts.fmt_mem(1024) == "1 GiB"
    assert hosts.fmt_mem(1946) == "1.9 GiB"
    assert hosts.fmt_mem(1792) == "1.75 GiB"
    assert hosts.fmt_mem(2560) == "2.5 GiB"
    assert hosts.fmt_mem(3072) == "3 GiB"
