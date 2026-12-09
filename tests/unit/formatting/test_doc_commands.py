#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Every `beanjar ...` command the documents show is one the CLI has.

Each command line in a fenced block, and each inline code span that starts with `beanjar `, is
parsed with the CLI's own parser (beanjar.cli.parser.parse), without running anything. A verb,
option or choice the parser does not know fails the test. A line may leave words out (`beanjar
create` names the command, a group alone names the group) and may use placeholders: NAME, FILE,
KEY=VALUE..., <appid>, [OPTIONS], `...`; a placeholder where the parser wants a typed value or a
verb is taken as given."""

import contextlib
import io
import re
import shlex

import pytest
from beanjar.base import ARES_QUERY, Error
from beanjar.cli import common
from beanjar.cli import parser as cli
from docfiles import ROOT, code, docs

# Words that end the command: the shell's
SHELL_ENDS = {"|", "||", "&&", ";", "&", ">", ">>", "2>", "2>&1", "<"}
# Commands a line may chain: each is checked
CHAIN = re.compile(r"\s*(?:;|&&|\|\|)\s*")
# Command words read before the parser, not in its tree
BEFORE_PARSER = {
    ARES_QUERY: "the internal query another machine's ares-TOOL asks (cli/main.py)",
}
# Missing words: the line names the command, not a complete call
PARTIAL = ("the following arguments are required", "expected one argument")


def placeholder(word):
    """A word that stands for a value: NAME, HOST/NAME, KEY=VALUE, CHIP-RELEASE, <appid>, N,
    a list of choices (systemd|session)."""
    return (
        "<" in word
        or "..." in word
        or "|" in word
        or bool(re.fullmatch(r"[A-Z][A-Z0-9_]*(?:[-/=:.,][A-Z][A-Z0-9_]*)*", word))
    )


def words(line):
    """The words of a command line as the parser should get them: up to a shell operator or a
    comment; optional parts ([--x], [NAME]) unbracketed, a bare `...` and an optional
    placeholder left out."""
    # <a placeholder of several words> is one word
    line = re.sub(r"<[^<>]*>", lambda m: m.group(0).replace(" ", "_"), line)
    try:
        raw = shlex.split(line, comments=True)
    except ValueError:  # an unbalanced quote in prose
        raw = line.split()
    out = []
    for w in raw:
        if w in SHELL_ENDS or w.startswith((">", "2>", "$(")):
            break
        optional = w.startswith("[") or w.endswith("]")
        w = w.strip("[]")
        if not w or w == "..." or w == "…" or (optional and placeholder(w)):
            continue
        out.append(w)
    return out


def commands(text):
    """Yield (line number, command line) of every `beanjar ...` line or span in text; a fenced
    line ending in a backslash goes on on the next."""
    pending, start = "", 0
    for number, fenced, s in code(text):
        s = s.strip()
        if fenced:
            s = re.sub(r"(^|\s)#.*", "", s).strip().removeprefix("$ ")
            if pending:
                s, number = pending + " " + s, start
                pending = ""
            if s.endswith("\\"):
                pending, start = s[:-1].strip(), number
                continue
        for part in CHAIN.split(s):
            if part.startswith("beanjar "):
                yield number, part


def problem(argv):
    """None when argv parses (or only lacks words), else what is wrong."""
    if not argv or argv[0].startswith("ares-"):
        return None  # ares-TOOL: the SDK tool's own options
    if argv[0] in BEFORE_PARSER or not re.match(r"[\w<-]", argv[0]):
        return None  # not the parser's, or not a command: `beanjar (= 1.0)` in a dependency
    argv = verbs_given(argv)
    if isinstance(argv, str):
        return argv
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            cli.parse(argv, PARSER)
    except SystemExit as e:
        if e.code == 0:
            return None  # --help
        message = err.getvalue().strip().splitlines()[-1] if err.getvalue().strip() else str(e)
    except cli.NoVerb:
        return None  # a group named alone
    except Error as e:
        message = str(e)
    else:
        return None
    finally:
        common.Parser.json_errors = False
    if any(p in message for p in PARTIAL):
        return None
    # a placeholder where the parser wants a typed value: "argument X: not a number: 'X'"
    if any(placeholder(q) and q in argv for q in re.findall(r"'([^']*)'", message)):
        return None
    return message


def verbs_given(argv):
    """argv with a verb placeholder (VERB, COMMAND) and what follows it cut off, and alternatives
    (show|set) where a verb goes checked each and the first kept; a message when one is not a
    verb."""
    node, out, value = PARSER, [], False
    for i, w in enumerate(argv):
        choices = cli.subcommands(node)
        if choices is None:
            return out + argv[i:]
        if value or w.startswith("-"):
            value = w in cli.GLOBAL_VALUES  # --library DIR: DIR is no verb
            out.append(w)
            continue
        if "|" in w:
            missing = [v for v in w.split("|") if v not in choices]
            if missing:
                return f"no command {' '.join(missing)} here (one of {', '.join(choices)})"
            w = w.split("|")[0]
        elif w not in choices and placeholder(w):
            return out
        out.append(w)
        if w in choices:
            node = choices[w]
    return out


PARSER = cli.build()


def test_lines_are_read():
    text = (
        "Run `beanjar config set NAME smp=2` and `beanjar-vnc`.\n"
        "```sh\n$ beanjar target list [--sort=release] [--reverse]  # all\n"
        "beanjar shell NAME -- ls | head\nbeanjar create NAME \\\n  --tag scratch ...\n```\n"
    )
    assert [(n, words(c)) for n, c in commands(text)] == [
        (1, ["beanjar", "config", "set", "NAME", "smp=2"]),
        (3, ["beanjar", "target", "list", "--sort=release", "--reverse"]),
        (4, ["beanjar", "shell", "NAME", "--", "ls"]),
        (5, ["beanjar", "create", "NAME", "--tag", "scratch"]),
    ]


def test_wrong_lines_are_found():
    def check(line):
        return problem(words(line)[1:])

    for good in (
        "beanjar config set NAME smp=2",
        "beanjar create",
        "beanjar io",
        "beanjar COMMAND ... --json",
        "beanjar vnc password show NAME",
        "beanjar config show|set NAME",
        "beanjar --help",
        "beanjar ares-install -d NAME app.ipk",
    ):
        assert check(good) is None, good
    for bad in (
        "beanjar config sett NAME",
        "beanjar elements NAME --image x.png",
        "beanjar target list --sort=bogus",
        "beanjar show NAME extra",
        "beanjar config show|change NAME",
    ):
        assert check(bad), bad


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_documents_show_only_commands_the_cli_has():
    found, seen = [], 0
    for name in docs():
        text = (ROOT / name).read_text()
        for number, line in commands(text):
            seen += 1
            why = problem(words(line)[1:])
            if why:
                found.append(f"{name}:{number}: {line}\n    {why}")
    assert seen > 100, f"only {seen} command lines found: is the extraction broken?"
    assert not found, "commands the CLI does not have:\n" + "\n".join(found)
