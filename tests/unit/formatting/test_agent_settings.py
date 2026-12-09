#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The project's agent settings (.claude/settings.json, absent from the public repository): its
permission rules are in the documented form, TOOL(SPECIFIER), and deny staging every change at
once (git add -A, --all, ., -u, --update), with or without more words, so that commits stage
explicit paths."""

import json
import re

import pytest
from docfiles import ROOT

SETTINGS = ROOT / ".claude/settings.json"
RULE = re.compile(r"^[A-Z]\w*(?:\([^()]+\))?$")
STAGE_ALL = ("-A", "--all", ".", "-u", "--update")

pytestmark = pytest.mark.skipif(not SETTINGS.exists(), reason="no .claude/settings.json here")


def test_rules_are_well_formed():
    settings = json.loads(SETTINGS.read_text())
    rules = settings.get("permissions", {})
    for kind, listed in rules.items():
        if kind in ("allow", "deny", "ask"):
            bad = [r for r in listed if not RULE.match(r)]
            assert not bad, f"{kind}: not TOOL(SPECIFIER): {bad}"


def test_staging_everything_is_denied():
    deny = set(json.loads(SETTINGS.read_text())["permissions"]["deny"])
    for option in STAGE_ALL:
        assert f"Bash(git add {option})" in deny, option
        assert f"Bash(git add {option} *)" in deny, option
