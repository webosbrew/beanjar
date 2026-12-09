#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The warning that a target's published guest layers are older than the sources
(beanjar/guestside/layersources.py): the fingerprint a build records, what a start compares, a
checkout only, a warning never a refusal."""

import json
import os
import subprocess
from types import SimpleNamespace

import pytest
from beanjar.guestside import layersources

TARGET = ("h13", "afro")


def run(top, *args):
    subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True)


def write(top, path, text):
    full = top / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)


def commit(top, message="c"):
    run(top, "add", "-A")
    run(top, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message)


@pytest.fixture
def checkout(tmp_path):
    top = tmp_path / "src"
    top.mkdir()
    run(top, "init", "-q")
    write(top, ".gitignore", "build/\n")
    write(top, "guest/layers/common/a.sh", "one\n")
    write(top, "guest/kernel/config", "k1\n")
    write(top, "README.md", "r\n")
    commit(top, "first")
    return top


def tree_of(top, installed=False):
    return SimpleNamespace(
        top=str(top),
        installed=installed,
        build=lambda *p: os.path.join(str(top), "build", *p),
    )


def build(top, target="h13-afro"):
    """What the guest-sources step of scripts/build.sh guest does after a compile."""
    assert layersources.record(str(top), str(top / "build" / "components"), target)


def test_current_layers_do_not_warn(checkout):
    build(checkout)
    assert layersources.stale(tree_of(checkout), TARGET) is None


def test_a_guest_fix_since_the_build_is_stale_and_named(checkout):
    build(checkout)
    built = layersources.fingerprint(str(checkout))["commit"]
    write(checkout, "guest/layers/common/a.sh", "two\n")
    commit(checkout, "fix")
    found = layersources.stale(tree_of(checkout), TARGET)
    assert found == {"commit": built, "commits": 1}
    text = layersources.warning("h13-afro", found)
    assert text.startswith("warning: the guest layers of h13-afro are older than the sources")
    assert built[:12] in text and "1 commit since" in text
    assert "rebuild: FW=<fw> scripts/build.sh guest" in text
    build(checkout)
    assert layersources.stale(tree_of(checkout), TARGET) is None, "rebuilding clears it"


def test_uncommitted_changes_count_and_a_rebuild_of_them_is_current(checkout):
    build(checkout)
    write(checkout, "guest/layers/common/a.sh", "wip\n")
    assert layersources.stale(tree_of(checkout), TARGET)["commits"] == 0
    build(checkout)
    assert layersources.stale(tree_of(checkout), TARGET) is None, "a dirty tree, built as it is"
    write(checkout, "guest/layers/common/a.sh", "one\n")
    assert layersources.stale(tree_of(checkout), TARGET), "the change undone is another state"


def test_what_the_layers_are_not_made_from_is_no_staleness(checkout):
    build(checkout)
    write(checkout, "guest/kernel/config", "k2\n")
    write(checkout, "README.md", "r2\n")
    commit(checkout, "kernel and docs")
    assert layersources.stale(tree_of(checkout), TARGET) is None
    write(checkout, "guest/kernel/config", "k3\n")
    assert layersources.stale(tree_of(checkout), TARGET) is None, "uncommitted too"


def test_each_target_has_its_own_record(checkout):
    build(checkout)
    write(checkout, "guest/layers/common/a.sh", "two\n")
    commit(checkout, "fix")
    assert layersources.stale(tree_of(checkout), TARGET)
    assert layersources.stale(tree_of(checkout), ("m16", "beehive")) is None, "never built here"
    build(checkout, "m16-beehive")
    data = json.loads((checkout / "build" / "components" / "sources.json").read_text())
    assert set(data) == {"h13-afro", "m16-beehive"}


def test_nothing_to_compare_is_no_warning_and_no_error(checkout, tmp_path):
    assert layersources.stale(tree_of(checkout), TARGET) is None, "no record"
    build(checkout)
    assert layersources.stale(tree_of(checkout, installed=True), TARGET) is None, "a package"
    (checkout / "build" / "components" / "sources.json").write_text("not json")
    assert layersources.stale(tree_of(checkout), TARGET) is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert layersources.fingerprint(str(plain)) is None
    assert not layersources.record(str(plain), str(plain / "c"), "h13-afro")
    write(plain, "build/components/sources.json", json.dumps({"h13-afro": {"fingerprint": "x"}}))
    assert layersources.stale(tree_of(plain), TARGET) is None, "no git"


def test_the_meson_step_runs_the_file_by_its_path(checkout, tmp_path):
    stamp = tmp_path / "stamp"
    args = ["record", str(checkout), str(tmp_path / "comp"), "h13-afro", str(stamp)]
    assert layersources.main(args) == 0 and stamp.exists()
    assert "h13-afro" in json.loads((tmp_path / "comp" / "sources.json").read_text())
    assert layersources.main(["nonsense"]) == 2
