#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The board's secure-store reader (guest/initramfs/src/board-sestore.c) against the host's
(host/core/beanjar/vm/sestore.py): the same sestore.toml gives the same snapshot bytes, or the same
error, and no file is the same fallback. Where the board stops at a TOML construct no valid sestore.toml has (a number, date, array or array of
tables), it says "unsupported TOML" and the host gives its own error (tomllib's "invalid TOML",
or the schema's): both refuse. All keys here are fake."""

import base64
import os
import random
import struct
import subprocess
import sys
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TOP / "host/core"))
from beanjar.vm import sestore  # noqa: E402

SOURCE = TOP / "guest/initramfs/src/board-sestore.c"
CFLAGS = ["-std=gnu11", "-Wall", "-Wextra", "-Werror"]
UNSUPPORTED = "sestore.toml: unsupported TOML"
MODEL = base64.b64encode(bytes(range(32))).decode()  # fake
MODEL2 = base64.b64encode(bytes(range(32, 64))).decode()  # fake


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    binary = tmp_path_factory.mktemp("board-sestore") / "board-sestore"
    subprocess.run(["cc", *CFLAGS, "-o", binary, SOURCE], check=True)
    return binary


def host(identity):
    """("ok", snapshot, policy, items) or ("error", message) from sestore.py, as a VM's launch
    reads the file (without its keys made at launch)."""
    try:
        missing, items = sestore.effective(identity)
        return "ok", sestore.bundle(missing, items), missing, items
    except sestore.Error as e:
        return "error", str(e)


def items_of(snapshot):
    missing, count = struct.unpack_from("<II", snapshot)
    pos, out = 8, {}
    for _ in range(count):
        name, size = struct.unpack_from("<65s3xI", snapshot, pos)
        pos += 72
        out[name.rstrip(b"\0").decode()] = snapshot[pos : pos + size]
        pos += size
    assert pos == len(snapshot)
    return missing, out


def compare(board, identity):
    """Both readers on identity; returns what they agreed on ("ok"/"error", detail)."""
    want = host(identity)
    r = subprocess.run([board, "bundle", identity], capture_output=True)
    if want[0] == "ok":
        assert r.returncode == 0, (want, r.stderr)
        _, snapshot, missing, items = want
        assert r.stdout == snapshot
        return "ok", items_of(r.stdout)
    assert r.returncode == 1 and not r.stdout, (want, r.returncode)
    message = r.stderr.decode().strip()
    assert message.startswith("board-sestore: ")
    message = message[len("board-sestore: ") :]
    assert message == want[1] or message == UNSUPPORTED, (message, want[1])
    return "error", message


@pytest.fixture
def identity(tmp_path):
    d = tmp_path / "identity"
    d.mkdir(mode=0o700)
    return d


def write(identity, text, mode=0o600):
    p = identity / sestore.CONFIG
    if isinstance(text, str):
        text = text.encode()
    p.write_bytes(text)
    p.chmod(mode)


def private(identity, name, data, mode=0o600):
    p = identity / name
    p.write_bytes(data)
    p.chmod(mode)


def test_no_file_is_the_fallback(board, identity):
    kind, (missing, items) = compare(board, identity)
    assert kind == "ok" and missing == 1
    assert items[sestore.MODEL] == sestore.DEFAULT_MODEL
    assert sorted(items) == [sestore.MODEL]


def test_error_policy_adds_nothing(board, identity):
    write(identity, 'missing = "error"\n')
    assert compare(board, identity) == ("ok", (0, {}))


def test_files_beanjar_writes(board, identity):
    """The VM's own file as beanjar writes it: a model key, the SSG and DVR keys made at launch."""
    sestore.set_model(identity, MODEL.encode(), sestore.MODEL_REGIONAL["dvb"])
    sestore.ensure_ssg(identity)
    sestore.ensure_dvr_key(identity)
    kind, (missing, items) = compare(board, identity)
    assert kind == "ok" and missing == 1
    assert sorted(items) == sorted([sestore.MODEL + "_d", sestore.SSG, sestore.DVR_KEY])
    # and an export (sestore.export): hex values, missing = "error"
    out = identity / "export.toml"
    sestore.export(out, sestore.load(identity)[1])
    os.replace(out, identity / sestore.CONFIG)
    assert compare(board, identity)[0] == "ok"


def test_file_sources(board, identity, tmp_path):
    private(identity, "input", b"\0\xff\r\n")
    private(tmp_path / "..", "abs-input", b"abs")
    absolute = (tmp_path / ".." / "abs-input").resolve()
    write(
        identity,
        f"""missing = "error"
[items]
"87654321" = {{ file = "input" }}
dotted = {{ file = "./input" }}
slashes = {{ file = "sub/../input" }}
absolute = {{ file = "{absolute}" }}
""",
    )
    (identity / "sub").mkdir()
    kind, (_, items) = compare(board, identity)
    assert items["87654321"] == b"\0\xff\r\n" and items["absolute"] == b"abs"


def test_file_longer_than_its_size(board, identity):
    """The reader takes a file's size as a first guess only: /proc says 0 and has more."""
    write(identity, 'missing = "error"\n[items]\nx = { file = "/proc/self/environ" }\n')
    r = subprocess.run(
        [board, "bundle", identity], capture_output=True, env={"K": "v" * 5000}, check=True
    )
    assert items_of(r.stdout) == (0, {"x": b"K=" + b"v" * 5000 + b"\0"})


# (TOML, the error the host gives: None when both accept it; "unsupported" where only the board
# says so)
DOCUMENTS = [
    # the forms a sestore.toml takes
    ('missing = "fallback"\n[items]\n"1D492999" = { text = "%s" }\n' % MODEL, None),
    ("[items]\nempty = { text = '' }\nlit = { text = 'C:\\\\x' }\n", None),
    ('[items.a]\ntext = "x"\n[items."b-c"]\nhex = "00 ff\\t80"\nnul_terminated = true\n', None),
    ('items.a.text = "x"\nitems.b = { hex = "AbCd" }\n', None),
    ('[items]\na.text = "x"\na.nul_terminated = false\n', None),
    ('[items]\nx = { text = """\nline\\\n   joined\r\n""" }\n', None),
    ("[items]\nx = { text = '''\nraw \\n ''''' }\n", None),
    ('[items]\nx = { text = """a""""" }\n', None),
    ('[items]\nx = { text = "\\u00e9\\U0001F600\\b\\t\\n\\f\\r\\"\\\\" }\n', None),
    ('[items]\nx = { text = "é ✓" } # comment é\n', None),
    ("# only a comment\r\n\r\n", None),
    ("[items]\n", None),
    ("items = {}\n", None),
    ('items = { a = { text = "x" }, b.text = "y" }\n', None),
    ('[ items ]  \n [ items . "q" ] # c\n text = "1"\n', None),
    ('[items]\n"C1FFB834" = { text = "id;secret", nul_terminated = true }\n', None),
    ('[items]\n"C1FFB834" = { hex = "613b620a" }\n', None),
    ('[items]\ndvr_key = { hex = "%s" }\n' % ("11" * 16), None),
    # the schema's errors
    ("extra = 1\n", "unsupported"),
    ('extra = "x"\n', "sestore.toml: unknown root property"),
    ("[other]\n", "sestore.toml: unknown root property"),
    ('missing = "maybe"\n', 'sestore.toml: missing must be "fallback" or "error"'),
    ("missing = true\n", 'sestore.toml: missing must be "fallback" or "error"'),
    ('items = "x"\n', "sestore.toml: items must be a table"),
    ("[[items]]\n", "unsupported"),
    ("items = []\n", "unsupported"),
    ('[items]\n"bad name" = { text = "x" }\n', "sestore.toml: invalid item name"),
    ('[items]\n"_x" = { text = "x" }\n', "sestore.toml: invalid item name"),
    ('[items]\n"%s" = { text = "x" }\n' % ("a" * 65), "sestore.toml: invalid item name"),
    ('[items]\n"%s" = { text = "x" }\n' % ("a" * 64), None),
    ('[items]\n"é" = { text = "x" }\n', "sestore.toml: invalid item name"),
    ('[items]\nx = "text"\n', "sestore.toml item x: unknown item property or non-table value"),
    (
        '[items]\nx = { text = "a", other = "b" }\n',
        "sestore.toml item x: unknown item property or non-table value",
    ),
    ("[items]\nx = {}\n", "sestore.toml item x: expected exactly one of text, hex or file"),
    (
        '[items]\nx = { text = "a", hex = "00" }\n',
        "sestore.toml item x: expected exactly one of text, hex or file",
    ),
    ("[items]\nx = { text = true }\n", "sestore.toml item x: source must be a string"),
    ("[items]\nx = { text = 1 }\n", "unsupported"),
    (
        '[items]\nx = { text = "a", nul_terminated = "yes" }\n',
        "sestore.toml item x: nul_terminated must be a boolean",
    ),
    ('[items]\nx = { hex = "0" }\n', "sestore.toml item x: invalid source encoding"),
    ('[items]\nx = { hex = "0 0" }\n', "sestore.toml item x: invalid source encoding"),
    ('[items]\nx = { hex = "0g" }\n', "sestore.toml item x: invalid source encoding"),
    ('[items]\nx = { hex = "00\\u00a011" }\n', "sestore.toml item x: invalid source encoding"),
    ('[items]\nx = { hex = "00\\u000b11" }\n', None),
    ('[items]\nx = { file = "" }\n', "sestore.toml item x: file path is empty"),
    ('[items]\nx = { file = "a\\u0000b" }\n', "sestore.toml item x: invalid source encoding"),
    ('[items]\nx = { file = "nothing" }\n', "sestore.toml item x: No such file or directory"),
    ('[items]\nx = { file = "." }\n', "sestore.toml item x: Is a directory"),
    (
        '[items]\n"1D492999" = { text = "short" }\n',
        "sestore.toml item 1D492999: expected 44 canonical base64 characters for a 32-byte model key",
    ),
    (
        '[items]\n"1D492999_a" = { text = "%s" }\n' % (MODEL[:42] + "B="),
        "sestore.toml item 1D492999_a: expected 44 canonical base64 characters for a 32-byte model key",
    ),
    (
        '[items]\nSDP_MODEL = { text = "%s", nul_terminated = true }\n' % MODEL,
        "sestore.toml item SDP_MODEL: expected 44 canonical base64 characters for a 32-byte model key",
    ),
    (
        '[items]\n"1D492999_r" = { text = "%s" }\n"1D492999" = { text = "%s" }\n' % (MODEL, MODEL2),
        None,
    ),
    (
        '[items]\n"77D1DD90" = { text = "" }\n',
        "sestore.toml item 77D1DD90: expected nonempty PEM text, at most 1999 bytes, without NUL",
    ),
    (
        '[items]\n"77D1DD90" = { text = "a", nul_terminated = true }\n',
        "sestore.toml item 77D1DD90: expected nonempty PEM text, at most 1999 bytes, without NUL",
    ),
    ('[items]\ndvr_key = { hex = "00" }\n', "sestore.toml item dvr_key: expected 16 bytes"),
    (
        '[items]\n"C1FFB834" = { text = "id;secret" }\n',
        "sestore.toml item C1FFB834: expected nonempty printable <part1>;<part2> followed by one NUL or LF, at most 100 bytes",
    ),
    (
        '[items]\n"C1FFB834" = { text = ";secret\\n" }\n',
        "sestore.toml item C1FFB834: expected nonempty printable <part1>;<part2> followed by one NUL or LF, at most 100 bytes",
    ),
    (
        '[items]\n"C1FFB834" = { text = "id;\\n" }\n',
        "sestore.toml item C1FFB834: expected nonempty printable <part1>;<part2> followed by one NUL or LF, at most 100 bytes",
    ),
    ('[items]\n"C1FFB834" = { text = "id;a;b\\n" }\n', None),
    (
        '[items]\n"C1FFB834" = { text = "i d;x\\n" }\n',
        "sestore.toml item C1FFB834: expected nonempty printable <part1>;<part2> followed by one NUL or LF, at most 100 bytes",
    ),
    (
        '[items]\n"C1FFB834" = { text = "%s;x\\n" }\n' % ("a" * 98),
        "sestore.toml item C1FFB834: expected nonempty printable <part1>;<part2> followed by one NUL or LF, at most 100 bytes",
    ),
    ('[items]\n"C1FFB834" = { text = "%s;x\\n" }\n' % ("a" * 96), None),
    ('[items]\nbig = { hex = "%s" }\n' % ("00" * 65536), None),
    (
        '[items]\nbig = { hex = "%s", nul_terminated = true }\n' % ("00" * 65536),
        "sestore.toml item big: item exceeds 65536 bytes",
    ),
    (
        '[items]\nbig = { hex = "%s" }\n' % ("00" * 65537),
        "sestore.toml item big: item exceeds 65536 bytes",
    ),
    (
        '[items]\nbig = { text = "%s" }\n' % ("a" * 65537),
        "sestore.toml item big: item exceeds 65536 bytes",
    ),
    # the first faulty item is the one named
    ('[items]\nb = { text = 1 }\na = { hex = "z" }\n', "unsupported"),
    (
        '[items.b]\nhex = "z"\n[items.a]\nhex = "y"\n',
        "sestore.toml item b: invalid source encoding",
    ),
    # TOML the host refuses
    ("missing = 'fallback'\nmissing = 'error'\n", "sestore.toml: invalid TOML"),
    ("[items]\n[items]\n", "sestore.toml: invalid TOML"),
    ('[items]\na.text = "x"\n[items.a]\n', "sestore.toml: invalid TOML"),
    ('[items.a]\n[items]\na.text = "x"\n', "sestore.toml: invalid TOML"),
    ('[items]\na = { text = "x" }\n[items.a]\n', "sestore.toml: invalid TOML"),
    ('items = { a = { text = "x" } }\nitems.b = { text = "y" }\n', "sestore.toml: invalid TOML"),
    ('items = { a = { text = "x" }, a.hex = "00" }\n', "sestore.toml: invalid TOML"),
    ("items = { a = {}, a = {} }\n", "sestore.toml: invalid TOML"),
    # tomllib lets a later header extend a table of dotted keys (TOML 1.0 does not): both do
    (
        '[items]\na.text = "x"\n[items.b]\n[items.a.c]\n',
        "sestore.toml item a: unknown item property or non-table value",
    ),
    ('[items.a]\ntext = "x"\n[items]\nb.text = "y"\n', None),
    ('missing = "fallback"\nmissing.x = "y"\n', "sestore.toml: invalid TOML"),
    ('missing = "fallback" items = {}\n', "sestore.toml: invalid TOML"),
    ('missing = "fallback\n', "sestore.toml: invalid TOML"),
    ('missing = "fall\tback"\n', 'sestore.toml: missing must be "fallback" or "error"'),
    ('missing = "fall\x01back"\n', "sestore.toml: invalid TOML"),
    ('missing = "\\q"\n', "sestore.toml: invalid TOML"),
    ('missing = "\\uD800"\n', "sestore.toml: invalid TOML"),
    ('missing = "\\u12"\n', "sestore.toml: invalid TOML"),
    ('missing = "\\U00110000"\n', "sestore.toml: invalid TOML"),
    ("missing = '''x\x7f'''\n", "sestore.toml: invalid TOML"),
    ('missing = """x\\  y"""\n', "sestore.toml: invalid TOML"),
    ('missing = """x\\  \n  fallback"""\n', 'sestore.toml: missing must be "fallback" or "error"'),
    ('missing = """\nfallback"""\n', None),
    ('missing = """fallback""""""\n', "sestore.toml: invalid TOML"),
    ("missing = 'fallback\n", "sestore.toml: invalid TOML"),
    ('missing = "fallback" # x\x00\n', "sestore.toml: invalid TOML"),
    ("missing = \n", "sestore.toml: invalid TOML"),
    ("missing = tru\n", "sestore.toml: invalid TOML"),
    ("missing = truex\n", "sestore.toml: invalid TOML"),
    ("missing\n", "sestore.toml: invalid TOML"),
    ("= 1\n", "sestore.toml: invalid TOML"),
    ("[items\n", "sestore.toml: invalid TOML"),
    ("[items] x\n", "sestore.toml: invalid TOML"),
    ("[]\n", "sestore.toml: invalid TOML"),
    ('items = { a = { text = "x" }\n }\n', "sestore.toml: invalid TOML"),
    ('items = { a = { text = "x" }, }\n', "sestore.toml: invalid TOML"),
    ("\ufeffmissing = 'error'\n", "sestore.toml: invalid TOML"),
    ("missing = 'error'\r", "sestore.toml: invalid TOML"),
    (b"missing = 'err\xffor'\n", "sestore.toml: invalid TOML"),
    (b"missing = '\xed\xa0\x80'\n", "sestore.toml: invalid TOML"),
    (b"missing = '\xc0\x80'\n", "sestore.toml: invalid TOML"),
    (b"missing = '\xf4\x90\x80\x80'\n", "sestore.toml: invalid TOML"),
    (b"missing = '\xe2\x9c'\n", "sestore.toml: invalid TOML"),
    # outside the board's subset: the host refuses them too
    ("missing = 1979-05-27\n", "unsupported"),
    ("missing = 07:32:00\n", "unsupported"),
    ("missing = inf\n", "unsupported"),
    ("missing = -1\n", "unsupported"),
    ('missing = ["error"]\n', "unsupported"),
    ("[[x]]\n", "unsupported"),
    ('[items]\nx = { text = ["a"] }\n', "unsupported"),
    ("[items]\nx = { text = 1979-05-27T07:32:00Z }\n", "unsupported"),
]


@pytest.mark.parametrize("number", range(len(DOCUMENTS)))
def test_documents(board, identity, number):
    text, error = DOCUMENTS[number]
    write(identity, text)
    kind, detail = compare(board, identity)
    if error is None:
        assert kind == "ok", detail
    elif error == "unsupported":
        assert (kind, detail) == ("error", UNSUPPORTED)
        assert host(identity)[0] == "error"
    else:
        assert (kind, detail) == ("error", error)


def test_item_limit(board, identity):
    lines = "".join(f'i{n} = {{ text = "" }}\n' for n in range(256))
    write(identity, 'missing = "error"\n[items]\n' + lines)
    assert compare(board, identity)[0] == "ok"
    write(identity, 'missing = "error"\n[items]\n' + lines + 'x = { text = "" }\n')
    assert compare(board, identity) == ("error", "sestore.toml: more than 256 items")
    # fallback: the synthetic model key would be the 257th
    write(
        identity,
        "[items]\n" + lines,
    )
    assert compare(board, identity) == ("error", "invalid policy or more than 256 items")


def test_file_checks(board, identity):
    write(identity, 'missing = "error"\n', mode=0o644)
    assert compare(board, identity) == (
        "error",
        "sestore.toml: expected a regular file with owner-only permissions",
    )
    write(identity, 'missing = "error"\n[items]\nx = { file = "f" }\n')
    private(identity, "f", b"x", mode=0o640)
    assert compare(board, identity)[1].endswith(
        "expected a regular file with owner-only permissions"
    )
    private(identity, "f", b"x" * 65537)
    assert compare(board, identity) == ("error", "sestore.toml item x: file is too large")
    private(identity, "f", b"x" * 65536)
    assert compare(board, identity)[0] == "ok"
    (identity / sestore.CONFIG).unlink()
    (identity / sestore.CONFIG).symlink_to("nowhere")
    assert compare(board, identity) == ("error", "sestore.toml: No such file or directory")


def test_mutations(board, identity):
    """Small edits of valid files: wherever one is accepted, both read it the same; wherever one
    is refused, both refuse it."""
    seeds = [text for text, error in DOCUMENTS[:18] if isinstance(text, str)]
    alphabet = [
        '"',
        "'",
        "=",
        "[",
        "]",
        "{",
        "}",
        ",",
        ".",
        "\n",
        " ",
        "\\",
        "#",
        "a",
        "1",
        "\t",
        "u",
        "\r",
    ]
    rng = random.Random(1)
    outcomes = set()
    for _ in range(1500):
        text = list(rng.choice(seeds))
        for _ in range(rng.randint(1, 3)):
            i = rng.randrange(len(text) + 1)
            op = rng.randrange(3)
            if op == 0 and text:
                del text[min(i, len(text) - 1)]
            elif op == 1:
                text.insert(i, rng.choice(alphabet))
            elif text:
                text[min(i, len(text) - 1)] = rng.choice(alphabet)
        write(identity, "".join(text))
        outcomes.add(compare(board, identity)[0])
    assert outcomes == {"ok", "error"}


def test_load_needs_the_device(board, identity):
    r = subprocess.run([board, "load", identity], capture_output=True, text=True)
    if os.path.exists("/dev/lg/beanjar-sestore"):
        pytest.skip("a store device on this machine")
    assert r.returncode == 1
    assert r.stderr == "board-sestore: provisioning failed: No such file or directory\n"
