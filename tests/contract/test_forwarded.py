# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The argv of the forwarded commands (fixtures/forwarded.json): what this machine asks the host
for each command typed here for HOST/NAME (the producer: cli/forward.py and access/remote.py, with
the network replaced, forwarding.py), and that the host's beanjar takes each of those command lines
(the consumer: its parser), with the stdin each gets."""

import os
import posixpath

import contract
import forwarding
import pytest
from beanjar.cli import parser

CASES = contract.sample("forwarded.json")


@pytest.fixture
def files(tmp_path):
    """The placeholders' files: a disk image, a sound file, a password file."""
    paths = {"image": tmp_path / "photos.img", "sound": tmp_path / "sound.wav",
             "password_file": tmp_path / "pw"}  # fmt: skip
    paths["image"].write_bytes(b"X" * 4096)
    paths["sound"].write_bytes(b"RIFF\0\0\0\0WAVEfmt ")
    paths["password_file"].write_text("secret\n")
    return {k: str(v) for k, v in paths.items()}


def fill(words, files):
    return [w.format(**files) for w in words]


@pytest.mark.parametrize("case", CASES, ids=[" ".join(c["local"]) for c in CASES])
def test_the_host_is_asked_the_fixture_argv(case, files):
    with forwarding.world():
        rc, host = forwarding.run(fill(case["local"], files))
    assert rc == 0, host.err
    want = [c["argv"] for c in case["host"]]
    assert host.calls == want, f"{contract.BUMP}\n  asked: {host.calls}\n  fixture: {want}"
    stdin = {
        "password": b"secret\n",
        "sound": open(files["sound"], "rb").read(),
        "image": open(files["image"], "rb").read(),
        "stdio": "stdio",
    }
    for call, got in zip(case["host"], host.stdin, strict=True):
        assert got == stdin.get(call.get("stdin")), (call, got)


@pytest.mark.parametrize("case", CASES, ids=[" ".join(c["local"]) for c in CASES])
def test_the_host_takes_the_fixture_argv(case):
    """Each beanjar command line the host is asked is one its beanjar takes; each byte pipe opens
    a socket of the fixture's names under show's socket_dir; each shell command is the upload's."""
    sockets = contract.sample("sockets.json")
    show = contract.sample("show.json")
    upload = contract.sample("upload.json")
    for call in case["host"]:
        argv = call["argv"]
        if argv[0] == "-W":
            run, name = posixpath.split(argv[1])
            assert run == show["socket_dir"]
            assert name in (sockets["rfb"], sockets["audio"], sockets["video"])
        elif argv[0] == "sh":
            command = argv[1]
            dest = posixpath.join(upload["run_dir"], "usb-upload-photos.img")
            assert command in (
                upload["copy"].format(part=dest + ".part", dest=dest),
                f"ls -1 -- {upload['run_dir']}",
            ) or command.startswith("rm -f -- " + upload["run_dir"] + "/usb-upload-"), command
        elif argv[0] == "--version":
            raise AssertionError("the version probe is left out of the fixture")
        else:
            a = parser.parse(argv)
            assert getattr(a, "func", None), argv
            assert "local/tv" in argv or argv[:2] == ["list", "--local"], argv


def test_every_upload_attaches_the_copy():
    upload = contract.sample("upload.json")
    (case,) = [c for c in CASES if c["local"][:3] == ["io", "usb", "attach"]]
    dest = posixpath.join(upload["run_dir"], "usb-upload-photos.img")
    attach = [w.format(dest=dest) for w in upload["attach"]]
    assert case["host"][-1]["argv"][: len(attach)] == attach
    assert os.path.basename(dest).startswith("usb-upload-")
