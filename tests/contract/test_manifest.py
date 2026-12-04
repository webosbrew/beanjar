# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The manifest pins the fixtures to a protocol number: a fixture changed without a new number
(or a number changed without the fixtures) fails here."""

import manifest


def test_manifest_matches_the_fixtures_and_the_protocol():
    want, have = manifest.current(), manifest.read()
    if want == have:
        return
    if want["fixtures"] != have["fixtures"] and want["protocol"] == have["protocol"]:
        why = (
            "tests/contract/fixtures changed, and compat.PROTOCOL is still "
            f"{have['protocol']}: an interface between hosts changed. Bump compat.PROTOCOL "
            "(host/core/beanjar/guestside/compat.py) and update the manifest "
            "(python3 tests/contract/manifest.py --update) in the same commit as the fixtures"
        )
    elif want["fixtures"] == have["fixtures"]:
        why = (
            f"compat.PROTOCOL is {want['protocol']}, the manifest's {have['protocol']}, and the "
            "fixtures did not change: update the fixtures to the interface that changed, then "
            "the manifest (python3 tests/contract/manifest.py --update), in the same commit"
        )
    else:
        why = (
            "the fixtures and compat.PROTOCOL changed: update the manifest "
            "(python3 tests/contract/manifest.py --update) in the same commit"
        )
    raise AssertionError(f"{why}\n  manifest.json: {have}\n  the tree:      {want}")
