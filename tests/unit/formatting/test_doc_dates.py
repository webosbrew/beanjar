#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Design documents carry no dated measurements or verifications.

A dated number or a "checked on" claim goes stale without anyone noticing, and the design
documents (docs/dev/**, AGENTS.md, the skills, the READMEs under host/, guest/, tests/ and
packaging/: docfiles.DOCS without docs/user) state what is true now. A measurement or a
verification belongs, with its date, in the study of docs/research/ (indexed in its README.md)
and a design document points there.

The rule: a date (YYYY-MM-DD, or a month name with a year) fails when
- it is in a heading, or
- it is under a heading that says measurements or verification, or
- the sentence it is in, or the lead-in of the list item it is in, has a word of
  measuring or verifying: measured, verified, checked, audited, fetched, read (but not "read
  back"), seen, observed, tested, decoded, trial.

A date that is not a measurement passes: a decision's date ("removed by user decision on
2026-09-28"), when a change landed ("since 2026-10-09", "until 2026-09-29"), a version's release
date, a firmware build date, a date in an example command. The target of a Markdown link is not
text: a link to a study's anchor may end in a date. Fenced code is not read. A sentence is the
text up to a full stop followed by a capital letter; a list item is its own sentence group, with
the lines before the list as its lead-in (and the paragraph before, when that ends in a colon).
There is no allow-list: reword the sentence (drop the verb or the date) or move the claim."""

import re

import pytest
from docfiles import ROOT, docs, prose

DATE = re.compile(
    r"\b(?:20\d\d-\d\d-\d\d|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? "
    r"(?:\d{1,2}(?:st|nd|rd|th)?,? )?20\d\d)\b"
)
LINK_TARGET = re.compile(r"\]\([^)]*\)")
MEASURING = re.compile(
    r"\b(?:measured|verified|checked|audited|fetched|read(?![ -]back)|seen|observed|tested|decoded|trial)\b",
    re.I,
)
SECTION = re.compile(r"\b(?:measured|measurements?|verification|verified)\b", re.I)
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z*`(\[\"])")


def blocks(text):
    """Blank-line separated blocks of the lines outside fences, as lists of (number, line)."""
    block = []
    for number, line in prose(text):
        if line.strip():
            block.append((number, line))
        elif block:
            yield block
            block = []
    if block:
        yield block


def sentences(lines):
    """The sentences of a run of lines (links' targets dropped), as (first line number, text)."""
    if not lines:
        return
    flat = " ".join(LINK_TARGET.sub("]", line.strip()) for _n, line in lines)
    for part in SENTENCE_END.split(flat):
        yield lines[0][0], part


def dated(text):
    """The (line number, date) of every dated measurement or verification of text."""
    found = []
    previous = ""
    section = False
    for block in blocks(text):
        if block[0][1].lstrip().startswith("#"):
            for number, line in block:
                found += [(number, d) for d in DATE.findall(LINK_TARGET.sub("]", line))]
            section = bool(SECTION.search(block[0][1]))
            previous = ""
            continue
        first_item = next((i for i, (_n, line) in enumerate(block) if ITEM.match(line)), None)
        lead = block[: first_item if first_item is not None else 0]
        lead_text = " ".join(line for _n, line in lead)
        if previous.endswith(":"):
            lead_text = previous + " " + lead_text
        if first_item is None:
            groups = [(block, "")]
        else:
            items = []
            for entry in block[first_item:]:
                if ITEM.match(entry[1]) or not items:
                    items.append([entry])
                else:
                    items[-1].append(entry)
            groups = [(item, lead_text) for item in items]
        for lines, context in groups:
            for number, sentence in sentences(lines):
                for date in DATE.findall(sentence):
                    if section or MEASURING.search(sentence) or MEASURING.search(context):
                        found.append((number, date))
        previous = " ".join(line.strip() for _n, line in block)
    return found


def test_rule():
    bad = "Measured 2026-11-12 with a probe.\n\nA second.\n\n## Results (2026-11-07)\n"
    assert [d for _n, d in dated(bad)] == ["2026-11-12", "2026-11-07"]
    assert not dated("Made by one read back until 2026-10-28.\n")
    assert dated("It was read on 2026-12-04.\n")
    assert not dated("Removed by user decision on 2026-09-28. Seen on every set.\n")
    assert not dated("Since 2026-10-09, decoding is on a thread. It was measured before.\n")
    assert not dated("See [the study](../research/x.md#measurements-2026-11-21).\n")
    assert dated("It was checked on 2026-11-08 on queue.\n")
    assert dated("Measured:\n\n- on the Pi (2026-11-26) the third\n")
    assert dated("Measured:\n- on the Pi (2026-11-26) the third\n")
    assert not dated("```\nmeasured 2026-11-12\n```\n")
    assert not dated("- A change of 2026-11-12.\n- Checked on queue.\n")
    assert dated("## Verification\n\nOn queue, 2026-11-26, five cycles.\n")
    assert not dated("## Decisions\n\nOn queue, 2026-11-26, we chose.\n")
    assert dated("Test on November 2026 passed; verified in December 2026.\n")


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_design_docs_have_no_dated_measurements():
    problems = []
    for path in docs():
        if path.startswith("docs/user/"):
            continue
        for number, date in dated((ROOT / path).read_text()):
            problems.append(f"{path}:{number}: {date}")
    assert not problems, (
        "a dated measurement or verification goes into docs/research/ with its date, and the "
        "design document points there (test_doc_dates.py):\n" + "\n".join(problems)
    )
