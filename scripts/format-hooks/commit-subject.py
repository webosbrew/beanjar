#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check a commit's subject line before the commit is made (the commit-msg hook of
.pre-commit-config.yaml): the subject is all of a commit the public repository gets, so it must
read well on its own there. Refused:

- a subject over 100 characters;
- an issue reference (a hash and a number): the numbers are the source repository's tracker's;
- a private identifier: the patterns the export scans for (.github/publish/leaks.txt, through
  scripts/publish/sync.py);
- agent tooling or a model provider by name.

Only the subject is checked: the body and the trailers stay in the source repository. Usage:
commit-subject.py MESSAGE-FILE; exit status 1 names what is wrong."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The project's subjects (the last 500 on main, measured 2026-12-09): median 62 characters, p90 79,
# p95 84, p99 98, max 110. 100 catches the outliers without changing normal practice.
MAX = 100
ISSUE = re.compile(r"(?<![\w&/#])#\d+\b")
# Tools and providers; a model family only with its version (Opus the codec, a GPT partition
# table are no model)
AGENT_WORDS = re.compile(
    r"\b(?:claude|anthropic|codex|paseo|openai)\b|\b(?:opus|sonnet|haiku|gpt)[\s-]*\d",
    re.IGNORECASE,
)


def subject(message):
    """The subject line of a commit message as git will keep it: the first line that is not
    blank or a comment."""
    for line in message.splitlines():
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def leak_patterns(root=ROOT):
    """The export's private-identifier patterns; none where the publishing machinery is absent
    (the public repository)."""
    sync = root / "scripts/publish/sync.py"
    if not sync.exists():
        return []
    sys.path.insert(0, str(sync.parent))
    import sync as publish  # noqa: PLC0415 (only where it exists)

    leaks = root / publish.DEFAULT_LEAKS
    if not leaks.exists():
        return []
    return publish.leak_patterns(publish.parse_lines(leaks.read_text()))


def problems(line, patterns=()):
    out = []
    if len(line) > MAX:
        out.append(f"over {MAX} characters ({len(line)}); the body may carry the rest")
    if m := ISSUE.search(line):
        out.append(f"an issue reference ({m.group(0)}): put it in the body")
    if m := AGENT_WORDS.search(line):
        out.append(f"names agent tooling or a model provider ({m.group(0)!r})")
    for pattern in patterns:
        if m := pattern.search(line):
            out.append(f"a private identifier ({m.group(0)!r} matches {pattern.pattern!r})")
    return out


def main(argv):
    if len(argv) != 1:
        print("usage: commit-subject.py MESSAGE-FILE", file=sys.stderr)
        return 2
    line = subject(Path(argv[0]).read_text(errors="replace"))
    found = problems(line, leak_patterns())
    if found:
        print(f"commit subject: {line}", file=sys.stderr)
        for why in found:
            print(f"  {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
