# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Every LG-owned host name found in the firmwares falls into a class of lg_hosts.py, so mock mode
refuses or answers it and none reaches LG (data/lg-hosts-seen.txt: its source and how it is made)."""

import importlib.util
import os

import pytest

HERE = os.path.dirname(__file__)
TOP = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
spec = importlib.util.spec_from_file_location(
    "lg_hosts", os.path.join(TOP, "host", "helpers", "network", "lg_hosts.py")
)
lg_hosts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lg_hosts)


def seen():
    out = []
    with open(os.path.join(HERE, "data", "lg-hosts-seen.txt")) as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                out.append(line.split("\t")[0])
    return out


@pytest.mark.parametrize("name", seen())
def test_seen_name_is_in_a_class(name):
    assert lg_hosts.lookup(name) is not None, f"{name} is LG's but in no class of lg_hosts.py"


def test_no_seen_name_is_reached():
    # "reach" would let the name through to LG
    assert [n for n in seen() if lg_hosts.mock_action(n) == "reach"] == []


def test_data_is_not_trivially_small():
    assert len(seen()) > 150
