# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The contract tests' helpers: the fixtures (fixtures/, one an interface that crosses hosts) and
the comparison of a produced JSON value with a fixture's sample by shape.

A shape is what a reader relies on: an object's keys, each value's JSON type, recursively. A
produced value matches a sample when its objects have exactly the sample's keys and every value
has the sample's type; null on either side matches any type (a field that is null while a VM is
off, an object while it runs); a list's every item matches one of the sample's items (none: any
list). Values themselves (pids, paths, numbers) are free."""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(HERE))
FIXTURES = os.path.join(HERE, "fixtures")
for path in (os.path.join(TOP, "host", "core"), os.path.join(TOP, "host", "ui"),
             os.path.join(TOP, "host", "web"), os.path.join(TOP, "tests", "lib")):  # fmt: skip
    if path not in sys.path:
        sys.path.insert(0, path)


def fixture_path(name):
    return os.path.join(FIXTURES, name)


def sample(name):
    """The sample of the JSON fixture name ({"note", "sample"})."""
    with open(fixture_path(name)) as f:
        return json.load(f)["sample"]


def lines(name):
    """The text fixture name's lines, without its comments (#) and blank lines, each split into
    its first word and the rest."""
    out = []
    with open(fixture_path(name)) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            kind, _, rest = line.partition(" ")
            out.append((kind, rest))
    return out


def _type(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int | float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    raise TypeError(f"not a JSON value: {v!r}")


def differences(expected, got, where="$"):
    """How got's shape differs from expected's: a list of lines, empty when it matches."""
    te, tg = _type(expected), _type(got)
    if "null" in (te, tg):
        return []
    if te != tg:
        return [f"{where}: {tg}, the fixture has {te}"]
    if te == "object":
        out = []
        for k in sorted(set(expected) - set(got)):
            out.append(f"{where}.{k}: missing (the fixture has it)")
        for k in sorted(set(got) - set(expected)):
            out.append(f"{where}.{k}: not in the fixture")
        for k in sorted(set(expected) & set(got)):
            out += differences(expected[k], got[k], f"{where}.{k}")
        return out
    if te == "array" and expected:
        out = []
        for i, item in enumerate(got):
            tried = [differences(e, item, f"{where}[{i}]") for e in expected]
            if all(tried):
                out += min(tried, key=len)
        return out
    return []


BUMP = (
    "an interface between hosts changed: if that is meant, update the fixture to what the code "
    "does now, bump compat.PROTOCOL (host/core/beanjar/guestside/compat.py) and run "
    "`python3 tests/contract/manifest.py --update`, all in one commit "
    '(docs/dev/architecture/manager.md, "The protocol between hosts")'
)


def assert_shape(expected, got, what):
    found = differences(expected, got)
    assert not found, f"{what} is not the fixture's shape ({BUMP}):\n  " + "\n  ".join(found)
