#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The command tree keeps the command-line guideline (AGENTS.md; tests/e2e/test_commands.py
checks its behaviour from the shell): one verb vocabulary, one meaning per option name, secrets
from a FILE or `-` only, durations with a unit. Read from the parser itself
(beanjar.cli.parser.build), nothing run.

A command that breaks a rule today is an explicit exception below, with why; a new one fails."""

import argparse

import pytest
from beanjar.cli import parser as cli

# The verb vocabulary, and the VM actions that are top-level verbs
VERBS = {
    "list", "show", "create", "delete", "add", "remove", "set", "unset", "reset", "start",
    "stop", "attach", "detach",
}  # fmt: skip
VM_VERBS = {
    "list", "create", "show", "start", "stop", "delete", "rename", "clone", "wipe", "prepare",
    "screenshot", "shell",
}  # fmt: skip

# Verbs outside the vocabulary the tree has today, each with why (a group's path, then the verb)
VERB_EXCEPTIONS = {
    "elements": "a top-level VM action beside screenshot, reading the same picture",
    "ares-TOOL": "the webOS SDK's tool names, kept as the SDK has them",
    "status pipe": "a stream: the running VM's numbers as JSON lines on stdout",
    "vnc pipe": "a stream: stdio relayed to beanjar-vnc's RFB socket",
    "vnc audio-pipe": "a stream: stdio relayed to beanjar-vnc's audio socket",
    "vnc video-pipe": "a stream: stdio relayed to beanjar-vnc's video socket",
    "remote pipe": "a stream: remote button edges from stdin",
    "viewer open": "a window, which is opened and closed, not started",
    "viewer close": "the counterpart of open",
    "remote press": "the remote's own actions: a button press",
    "remote click": "the remote's own actions: a pointer click",
    "remote move": "the remote's own actions: a pointer move",
    "remote tap": "the remote's own actions: a touch",
    "remote swipe": "the remote's own actions: a swipe",
    "remote layout": "the remote's button layout, a noun shown as it is",
    "host prune-layer-images": "a cleanup with no create/delete pair of its own",
    "io usb mkimage": "makes a disk image file, not a device of the VM",
    "io usb gamepad press": "the gamepad's own action: a button press",
    "io mic play": "the microphone's own action: plays a file into it",
    "io tuner map": "maps an RF channel to a stream; unmap undoes it",
    "io tuner unmap": "the counterpart of map",
    "mitm connect": "keeps the traffic inspector reachable until stdin ends",
    "mitm clear": "empties the inspector's flow list, as its page's Clear does",
}

SECRET_WORDS = ("secret", "password", "passwd", "key", "token")
DURATION_WORDS = ("time", "timeout", "hold", "settle", "delay", "wait", "interval", "duration")


def subparsers(p):
    for action in p._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def commands(p=None, path=()):
    """Yield (path, parser, metavar of the subparsers it is a choice of) of every command and
    group below p."""
    p = p or cli.build()
    sub = subparsers(p)
    if sub is None:
        return
    for word, child in sub.choices.items():
        yield (*path, word), child, sub.metavar
        yield from commands(child, (*path, word))


def leaves():
    return [(path, p) for path, p, _m in commands() if subparsers(p) is None]


def options(p):
    return [a for a in p._actions if a.option_strings and a.dest != "help"]


def test_verbs_are_the_vocabulary():
    found = []
    for path, p, metavar in commands():
        word, name = path[-1], " ".join(path)
        if metavar not in ("VERB", "COMMAND") or subparsers(p) is not None:
            continue  # a group (vnc password), or a noun: io's DEVICE, sensor's SENSOR
        allowed = VM_VERBS if len(path) == 1 else VERBS
        if word not in allowed and name not in VERB_EXCEPTIONS:
            found.append(name)
    assert not found, f"verbs outside the vocabulary: {found}"
    stale = [n for n in VERB_EXCEPTIONS if n not in {" ".join(p) for p, _q, _m in commands()}]
    assert not stale, f"exceptions for commands that are gone: {stale}"


def signature(action):
    kind = "flag" if action.nargs == 0 else "value"
    return (kind, action.metavar, getattr(action.type, "__name__", action.type))


def test_an_option_means_one_thing():
    seen = {}
    for path, p in leaves():
        for a in options(p):
            for name in a.option_strings:
                seen.setdefault(name, {}).setdefault(signature(a), []).append(" ".join(path))
    found = {n: s for n, s in seen.items() if len(s) > 1}
    assert not found, f"one option name, several meanings: {found}"


def test_secrets_come_from_a_file():
    found = []
    for path, p in leaves():
        name = " ".join(path)
        for a in options(p):
            if a.nargs != 0 and any(w in a.dest.lower() for w in SECRET_WORDS):
                if a.metavar != "FILE":
                    found.append(f"{name} {a.option_strings[0]} {a.metavar}")
        if any(w in name for w in SECRET_WORDS) and path[-1] in ("set", "add"):
            for a in p._actions:
                if not a.option_strings and a.dest != "name" and a.metavar != "FILE":
                    found.append(f"{name} {a.metavar}")
    assert not found, f"secrets taken other than from a FILE or -: {found}"


def test_durations_take_a_unit():
    found, checked = [], 0
    for path, p in leaves():
        for a in options(p):
            if a.nargs == 0:
                continue
            words = a.dest.lower().split("_")
            if a.metavar != "DURATION" and not any(w in DURATION_WORDS for w in words):
                continue
            checked += 1
            try:
                a.type("5")
            except (argparse.ArgumentTypeError, ValueError, TypeError):
                pass
            else:
                found.append(f"{' '.join(path)} {a.option_strings[0]}")
                continue
            if a.metavar != "DURATION":
                found.append(f"{' '.join(path)} {a.option_strings[0]}: metavar {a.metavar}")
    assert checked, "no duration option found"
    assert not found, f"durations taken without a unit: {found}"


@pytest.mark.parametrize("value", ["200ms", "1.5s", "2m"])
def test_duration_units(value):
    for path, p in leaves():
        for a in options(p):
            if a.metavar == "DURATION" and a.dest == "hold":
                assert a.type(value) > 0
                return
    pytest.fail("no --hold DURATION")


def test_every_option_has_help_text():
    found = []
    for path, p in leaves():
        for a in p._actions:
            if a.dest == "help" or a.help is argparse.SUPPRESS:
                continue  # suppressed on purpose
            if not (a.help or "").strip():
                found.append(
                    f"{' '.join(path)} {a.option_strings[0] if a.option_strings else a.dest}"
                )
    assert not found, f"options and arguments without help text: {found}"
