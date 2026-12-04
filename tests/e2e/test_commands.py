# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The command tree and the conventions every command keeps (host/core/README.md, AGENTS.md's
command-line guideline), from the shell: the tree `beanjar --help` shows is commands.COMMANDS,
each command's module there tests it, and for every command a group without its verb prints its
help and exits 2, a missing VM or host is exit 1 naming it, the verb after the VM is exit 2 naming
the right form, and with --json each of those is one JSON object on stderr and nothing on
stdout."""

import concurrent.futures
import os
import re

import pytest
from commands import COMMANDS
from e2e import check

HERE = os.path.dirname(os.path.abspath(__file__))
NO_JSON = {"shell", "ares-TOOL"}  # the two commands without --json


@pytest.fixture(scope="module")
def w(make_world):
    w = make_world("commands")
    check(w.sh("beanjar create tv --import --firmware " + w.firmware))
    return w


def parallel(fn, items):
    with concurrent.futures.ThreadPoolExecutor(12) as ex:
        return list(ex.map(fn, items))


def verbs(help_text):
    """The verbs a group's --help lists: the words under its heading (VERB, COMMAND, DEVICE,
    SENSOR: the metavar its usage line ends with, `usage: beanjar io [-h] DEVICE ...`)."""
    first = help_text.splitlines()[0] if help_text else ""
    heading = re.search(r" ([A-Z]+) \.\.\.$", first)
    if not heading:
        return []
    out, under = [], False
    for line in help_text.splitlines():
        if line == "  " + heading.group(1):
            under = True
        elif under and (verb := re.match(r"    (\S+)", line)):
            out.append(verb.group(1))
        elif under and line and not line.startswith("     "):
            break
    return out


@pytest.fixture(scope="module")
def tree(w):
    """{command: whether it is a group} of `beanjar --help`, down to the leaf verbs."""
    found = {}
    todo = [""]
    while todo:
        runs = parallel(lambda c: (c, w.sh(f"beanjar {c} --help".replace("  ", " "))), todo)
        todo = []
        for c, r in runs:
            check(r)
            assert r.out.startswith(f"usage: beanjar {c}".rstrip()), r
            for v in verbs(r.out):
                path = f"{c} {v}".strip()
                if v == "ares-TOOL":  # its help is the tool's: beanjar ares-TOOL -d NAME --help
                    found[path] = False
                    continue
                todo.append(path)
            if c:
                found[c] = bool(verbs(r.out))
    return found


def test_every_command_has_its_e2e_test(tree):
    leaves = {c for c, group in tree.items() if not group}
    assert sorted(leaves - set(COMMANDS)) == [], "commands of the help without an e2e test"
    assert sorted(set(COMMANDS) - leaves) == [], "commands tested that the help does not have"
    for command, (module, _words) in COMMANDS.items():
        with open(os.path.join(HERE, module)) as f:
            text = f.read()
        said = "beanjar ares-" if command == "ares-TOOL" else f"beanjar {command} "
        # a line typed as it is, or WorldCase.cli's words (cases.py: cli("wipe", "a"))
        words = ", ".join(f'"{w}"' for w in command.split())
        assert said in text or f"cli({words}," in text or f"cli_json({words}," in text, (
            f"{module} runs no `{said}...`"
        )


def test_group_without_verb(w, tree):
    groups = sorted(c for c, group in tree.items() if group) + [""]
    for c, plain, as_json in parallel(
        lambda c: (c, w.sh(f"beanjar {c}"), w.sh(f"beanjar {c} --json")), groups
    ):
        check(plain, 2)
        assert plain.out == "", plain
        assert plain.err.startswith(f"usage: beanjar {c}".rstrip()), plain
        assert verbs(plain.err), plain
        check(as_json, 2)
        assert as_json.out == "", as_json
        error = as_json.error()
        assert error["usage"] is True, as_json
        assert error["error"].startswith(f"beanjar {c} needs ".replace("  ", " ")), as_json


def named():
    return [(c, words) for c, (_m, words) in COMMANDS.items() if words is not None]


def test_missing_vm(w):
    def run(item):
        c, words = item
        tail = " ".join(words)
        runs = [w.sh(f"beanjar {c} nope {tail}"), w.sh(f"beanjar {c} nohost/nope {tail}")]
        if c not in NO_JSON:
            runs.append(w.sh(f"beanjar {c} nope {tail} --json"))
        return runs

    for runs in parallel(run, named()):
        check(runs[0], 1, err="beanjar: no VM named nope")
        assert runs[0].out == "", runs[0]
        check(runs[1], 1, err="beanjar: no host named nohost (beanjar host list)")
        if len(runs) > 2:
            check(runs[2], 1)
            assert runs[2].out == "", runs[2]
            assert runs[2].error() == {"error": "no VM named nope"}, runs[2]


def test_the_verb_comes_first(w):
    def run(item):
        c, words = item
        *group, verb = c.split()
        tail = " ".join(words)
        wrong = " ".join(["beanjar", *group, "tv", verb, *words])
        return c, tail, w.sh(wrong), w.sh(wrong + " --json") if c not in NO_JSON else None

    for c, tail, plain, as_json in parallel(run, named()):
        right = f"beanjar {c} tv {tail}".rstrip()
        check(plain, 2, err=f"beanjar: the verb comes first: {right}")
        assert plain.out == "", plain
        if as_json:
            check(as_json, 2)
            assert as_json.error()["usage"] is True, as_json
            assert as_json.error()["error"] == f"the verb comes first: {right}", as_json


def test_a_vm_called_like_a_verb(w):
    check(
        w.sh("beanjar config show show"),
        2,
        err="'show' is a verb of beanjar config, which comes before the VM: beanjar config show "
        "NAME (a VM called show: local/show)",
    )
    check(
        w.sh("beanjar config set smp=2 tv"),
        2,
        err="the VM comes before KEY=VALUE: beanjar config set tv smp=2",
    )


def test_global_options_anywhere(w):
    for line in (
        "beanjar --json list",
        "beanjar list --json",
        f"beanjar --library {w.lib} list --json",
        f"beanjar list --json --library={w.lib}",
        f"beanjar show tv --library {w.lib} --json",
    ):
        r = check(w.sh(line))
        rows = r.json()
        names = [row["name"] for row in rows] if isinstance(rows, list) else [rows["name"]]
        assert names == ["tv"], r
    # another library: none of its VMs
    check(w.sh(f"beanjar list --library {w.dir}/elsewhere --json"), out="[]")
    check(w.sh("beanjar show tv --library /nonexistent --json"), 1)


def test_version(w):
    r = check(w.sh("beanjar --version"))
    assert r.out.startswith("beanjar "), r
    info = check(w.sh("beanjar --version --json")).json()
    assert {"version", "protocol"} <= set(info), info


def test_usage_errors_are_2(w):
    for line in (
        "beanjar bogus",
        "beanjar show",
        "beanjar show tv extra",
        "beanjar remote press tv",
        "beanjar remote click tv 1",
        "beanjar stop tv --unplug --no-fallback",
        "beanjar remote press tv HOME --hold 5",
    ):
        r = w.sh(line)
        check(r, 2)
        assert r.out == "", r
        r = w.sh(line + " --json")
        check(r, 2)
        assert r.error()["usage"] is True, r
