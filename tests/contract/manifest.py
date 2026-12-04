#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The contract's manifest (manifest.json): the protocol number the fixtures are of
(compat.PROTOCOL) and a SHA-256 of the fixtures (every file of fixtures/, by name and bytes).
test_manifest.py fails when either differs from what the tree has, so that a changed interface
comes with a new protocol number. `python3 tests/contract/manifest.py --update` writes it anew,
after the fixtures are changed and compat.PROTOCOL bumped; with no option it prints what it would
write."""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
MANIFEST = os.path.join(HERE, "manifest.json")


def fixtures_hash():
    h = hashlib.sha256()
    for name in sorted(os.listdir(FIXTURES)):
        with open(os.path.join(FIXTURES, name), "rb") as f:
            data = f.read()
        h.update(f"{name}\0{len(data)}\0".encode() + data)
    return h.hexdigest()


def protocol():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "host", "core"))
    from beanjar.guestside import compat

    return compat.PROTOCOL


def current():
    return {"protocol": protocol(), "fixtures": fixtures_hash()}


def read():
    with open(MANIFEST) as f:
        return json.load(f)


def main(argv):
    text = json.dumps(current(), indent=2) + "\n"
    if argv == ["--update"]:
        with open(MANIFEST, "w") as f:
            f.write(text)
        return 0
    if argv:
        print("usage: manifest.py [--update]", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
