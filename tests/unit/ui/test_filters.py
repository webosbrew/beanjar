#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The manager's VM list search and filters (beanjar_ui/manager/filters.py). No GTK or display."""

import os
import sys
from types import SimpleNamespace

TOP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
for package in ("ui", "core"):
    sys.path.append(os.path.join(TOP, "host", package))
from beanjar_ui.manager import filters as f  # noqa: E402

FW22 = "22.10.00-12345_DTV_W22O_DVB_0"
FW23 = "23.20.00-67890_DTV_O23_ATSC_0"


def vm(name, host="", fw=FW22, platform="webOS 22", phase="Off"):
    key = f"{host}/{name}" if host else name
    return SimpleNamespace(name=key, host=host, kind="vm", fw=fw, platform=platform, phase=phase)


def note(host, warning=False):
    return SimpleNamespace(
        name=f"{host}/",
        host=host,
        kind="note",
        fw="",
        platform="",
        phase="Error" if warning else "Off",
    )


ENTRIES = [
    vm("lg-a", fw=FW22, platform="webOS 22"),
    vm("lg-b", fw=FW23, platform="webOS 23", phase="Running"),
    vm("alpha", host="pi", fw=FW23, platform="webOS 23", phase="Starting"),
    vm("beta", host="pi", fw=FW22, platform="webOS 22"),
    note("rock1", warning=True),
    note("rock2"),
]


def shown(flt):
    return [e.name for e in ENTRIES if f.visible(flt, e)]


def test_search_name_firmware_platform():
    assert f.matches_search("LG-A", "lg-a", FW22, "webOS 22")  # case-insensitive name
    assert f.matches_search("w22o", "x", FW22, "webOS 22")  # firmware name
    assert f.matches_search("o23 23.20", "x", FW23, "")  # firmware label ("O23 23.20.00")
    assert f.matches_search("webos 23", "x", FW23, "webOS 23")  # platform text
    assert not f.matches_search("webos 23", "x", FW22, "webOS 22")
    assert f.matches_search("  ", "x", "", "")  # nothing typed
    assert not f.matches_search("lg-a zzz", "lg-a", FW22, "webOS 22")  # every word


def test_search_ignores_the_host_in_the_key():
    assert not f.matches_search("pi", "pi/alpha", FW23, "webOS 23")
    assert f.matches_search("alp", "pi/alpha", FW23, "webOS 23")


def test_state_groups():
    assert all(f.state_matches(f.ALL, p) for p in ("Off", "Running", "Starting"))
    assert [f.state_matches(f.RUNNING, p) for p in ("Off", "Running", "Starting", "Stopping")] == [
        False,
        True,
        True,
        True,
    ]
    assert [f.state_matches(f.OFF, p) for p in ("Off", "Running", "Stopping")] == [
        True,
        False,
        False,
    ]
    # a VM whose vm.toml does not read (phase Error) is only in All
    assert f.state_matches(f.ALL, "Error")
    assert not f.state_matches(f.RUNNING, "Error") and not f.state_matches(f.OFF, "Error")


def test_machine_groups():
    assert f.machine_matches(f.ALL, "") and f.machine_matches(f.ALL, "pi")
    assert f.machine_matches(f.LOCAL, "") and not f.machine_matches(f.LOCAL, "pi")
    assert f.machine_matches("pi", "pi") and not f.machine_matches("pi", "")
    assert not f.machine_matches("pi", "rock1")


def test_and_combination():
    assert shown(f.Filter()) == ["lg-a", "lg-b", "pi/alpha", "pi/beta", "rock1/", "rock2/"]
    assert shown(f.Filter(query="webos 23")) == ["lg-b", "pi/alpha", "rock1/"]
    assert shown(f.Filter(state=f.RUNNING)) == ["lg-b", "pi/alpha", "rock1/"]
    both = f.Filter(query="webos 23", state=f.RUNNING, machine="pi")
    assert shown(both) == ["pi/alpha"]
    assert shown(f.Filter(query="w22o", machine=f.LOCAL, state=f.RUNNING)) == []


def test_notes():
    # a warning stays under Machine All or its host, whatever else is set
    assert "rock1/" in shown(f.Filter(query="zzz"))
    assert "rock1/" in shown(f.Filter(machine="rock1", state=f.RUNNING))
    assert "rock1/" not in shown(f.Filter(machine="pi"))
    assert "rock1/" not in shown(f.Filter(machine=f.LOCAL))
    # "No VMs" stands for rows: gone once rows are filtered by search or state, kept by Machine
    assert "rock2/" in shown(f.Filter(machine="rock2"))
    assert "rock2/" not in shown(f.Filter(state=f.OFF))
    assert "rock2/" not in shown(f.Filter(query="a"))


def test_section_hiding_and_counts():
    assert f.shown_hosts(f.Filter(), ENTRIES) == ["", "pi", "rock1", "rock2"]
    running = f.Filter(state=f.RUNNING)
    assert f.shown_hosts(running, ENTRIES) == ["", "pi", "rock1"]
    assert f.counts(running, ENTRIES) == (2, 4)
    assert f.shown_hosts(f.Filter(machine="pi", state=f.OFF), ENTRIES) == ["pi"]
    nothing = f.Filter(query="w22o", state=f.RUNNING, machine="pi")
    assert f.counts(nothing, ENTRIES) == (0, 4)
    assert f.shown_hosts(nothing, ENTRIES) == []


def test_filter_state():
    flt = f.Filter(query=" ")
    assert not flt.active and not flt.narrowed
    flt.query = "x"
    assert flt.active and not flt.narrowed
    flt.machine = "gone"
    assert flt.narrowed
    assert flt.reset_machine_if_gone(["pi"]) and flt.machine == f.ALL
    flt.machine = f.LOCAL
    assert not flt.reset_machine_if_gone(["pi"])
    flt.clear()
    assert not flt.active
