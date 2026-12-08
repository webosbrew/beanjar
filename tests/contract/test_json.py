# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The JSON that crosses hosts, against the fixtures: what the host's beanjar prints (the
producer: the real CLI in a fixture world with a running VM, tests/lib/world.py, or the function
that makes it) has each fixture's shape, and what this machine reads of it (the consumers: the
forwarding, the manager, the viewer, beanjar-web) takes the fixture's sample as it is."""

import asyncio
import json
import os
from unittest import mock

import contract
import forwarding
import hostfake
import pytest
import world as worlds
from beanjar.access import ares, remote
from beanjar.cli import common, forward
from beanjar.cli import main as cli_main
from beanjar.guestside import compat
from beanjar.network import inspector
from beanjar.runtime import vmstats


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    """A fixture world with VM tv running and its beanjar-vnc started: the host's side."""
    w = worlds.World(str(tmp_path_factory.mktemp("contract")), "pi")
    try:
        w.create("tv")
        w.cli("config", "set", "tv", "tags=contract")
        w.cli("start", "tv")
        w.cli("vnc", "start", "tv", "--port", "0")
        yield w
    finally:
        w.end()


def produced(w, *words):
    return w.json(*words)


# ---------------------------------------------------------------- producers: the host's beanjar
@pytest.mark.parametrize(
    "fixture, words",
    [
        ("list.json", ("list", "--local")),
        ("show.json", ("show", "local/tv")),
        ("config-show.json", ("config", "show", "local/tv")),
        ("ares.json", ("_ares", "local/tv")),
        ("mitm-show.json", ("mitm", "show", "local/tv", "--password")),
        ("tuner.json", ("io", "tuner", "list", "local/tv")),
        ("rotate.json", ("sensor", "show", "rotate", "local/tv")),
        ("version.json", ("--version",)),
    ],
)
def test_host_prints_the_fixture_shape(host, fixture, words):
    contract.assert_shape(contract.sample(fixture), produced(host, *words), " ".join(words))


def test_errors_are_the_fixture_shape(host):
    """json_error's objects: a VM's error, a usage error (the host's), drift and protocol (this
    machine's refusals)."""
    plain, usage, drifted, refused = contract.sample("errors.json")
    p = host.cli("show", "local/nope", "--json", check=False)
    contract.assert_shape(plain, json.loads(p.stderr), "an error")
    p = host.cli("show", "--json", check=False)
    contract.assert_shape(usage, json.loads(p.stderr), "a usage error")
    e = remote.ProtocolError("pi", 1, 2)
    e.drift = drifted["drift"]
    for err, sample in ((e, refused), (e, drifted)):
        with mock.patch("sys.stderr") as stderr:
            cli_main.json_error(err, 1)
        got = json.loads(stderr.write.call_args_list[0].args[0])
        keys = {"error", "protocol"} if sample is refused else {"error", "drift"}
        contract.assert_shape(sample, {k: v for k, v in got.items() if k in keys}, "an error")
    assert str(e) == refused["error"]


def test_status_line_is_the_fixture_shape(host):
    import subprocess
    import sys

    p = subprocess.Popen(
        [sys.executable, "-m", "beanjar", "--repo", host.repo, "status", "pipe", "local/tv"],
        env=host.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        line = p.stdout.readline()
    finally:
        p.stdin.close()
        p.wait(10)
    contract.assert_shape(contract.sample("status-line.json"), json.loads(line), "status pipe")
    snapshot = vmstats.Snapshot([vmstats.Source() for _ in vmstats.NAMES], "standby=0", True)
    contract.assert_shape(
        contract.sample("status-line.json"), json.loads(snapshot.line()), "Snapshot.line"
    )


def test_usb_list_and_attach_are_the_fixture_shape():
    """devices/usb.py: query (with a QEMU stand-in's QMP answers) under state's and the CLI's
    keys, and attach's answer."""
    from beanjar.devices import usb

    answers = {
        "qom-list": [{"name": "usb-1", "type": f"child<{usb.STORAGE}>"},
                     {"name": "usb-2", "type": f"child<{usb.DRIVER}>"}],
        "query-named-block-nodes": [{"node-name": usb.node_name("1"), "file": "/x.img", "ro": False}],
        "query-chardev": [{"label": "c2", "filename": "unix:/run/usb-2.sock,server=on"}],
    }  # fmt: skip

    class Q:
        def run(self, cmd):
            if cmd["execute"] == "qom-get":
                return "c2" if cmd["arguments"]["property"] == "chardev" else True
            return answers.get(cmd["execute"], {})

    devices = usb.query(Q())
    got = {"name": "tv", "restarts": 0, "restarting": False, "devices": devices}
    contract.assert_shape(contract.sample("usb-list.json"), got, "io usb list")

    class Qmp(Q):
        def __init__(self, path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    vm = mock.Mock(qmp_sock="/q", run_dir="/run", dir="/vm")
    vm.name = "tv"
    with (
        mock.patch.object(usb, "_running"),
        mock.patch.object(usb, "Qmp", Qmp),
        mock.patch.object(usb, "_record"),
        mock.patch.object(usb, "socket_path", return_value="/run/usb-3.sock"),
    ):
        got = {"name": "tv"} | usb.attach(vm)
    contract.assert_shape(contract.sample("usb-attach.json"), got, "io usb attach")


# ---------------------------------------------------------------- consumers: this machine
def answering(mapping):
    """A transport that answers `beanjar WORDS` by the first key that starts it."""

    def transport(argv, stdin=None, on_stderr=None, timeout=None):
        command = argv[-1]
        if command == "beanjar --version --json" and command not in mapping:
            return hostfake.version_reply(argv)
        for start, sample in mapping.items():
            if command.startswith(start):
                return 0, json.dumps(sample).encode(), ""
        return 1, b"", json.dumps({"error": f"unexpected {command}"}) + "\n"

    return transport


def test_version_is_read(monkeypatch):
    """remote.identity and check_protocol take the fixture's object (of this protocol), drift
    compares it, host show shows it."""
    sample = dict(contract.sample("version.json"), protocol=compat.PROTOCOL)
    with forwarding.world():
        monkeypatch.setattr(remote, "transport", answering({"beanjar --version --json": sample}))
        assert remote.identity("pi", "ssh://pi.example") == sample
        remote.check_protocol("pi", "ssh://pi.example")
        assert compat.drift(sample, sample, "pi") == []
        rc, host = forwarding.run(["host", "show", "pi", "--json"])
        assert rc == 0


def test_list_is_read(monkeypatch):
    from beanjar_ui.manager import hosts
    from beanjar_ui.viewer import remote_vm

    rows = contract.sample("list.json")
    with forwarding.world():
        monkeypatch.setattr(remote, "transport", answering({"beanjar list": rows}))
        (row,) = remote.list_rows("pi", "ssh://pi.example")
    assert row["host"] == "pi"
    (parsed,) = hosts.parse_rows(json.dumps([row]))
    props = hosts.row_props(parsed)
    assert props and hosts.summary("pi", parsed, None)
    show = contract.sample("show.json")
    info = remote_vm.vm_info(show, row)
    assert info["platform"] == "webOS" and info["title"] == "webOS 1"


def test_list_is_read_by_beanjar_web():
    pytest.importorskip("aiohttp", reason="python3-aiohttp is not installed")
    from beanjar_web import access, server

    rows = [dict(r, host="pi") for r in contract.sample("list.json")]
    s = server.Server(["beanjar"], access.Access("none"), "/", "/")

    async def run(words, timeout=120):
        if words[:3] == ["sensor", "show", "rotate"]:
            return 0, json.dumps(contract.sample("rotate.json")).encode(), ""
        return 0, json.dumps(rows).encode(), ""

    s.run = run

    async def ask():
        response = await s.vms(None)
        return json.loads(response.body), await s.guest_rotation("pi/tv")

    (vm,), angle = asyncio.run(ask())
    assert (vm["name"], vm["host"], vm["state"], vm["reason"]) == (
        "tv", "pi", "Running", rows[0]["reason"]
    )  # fmt: skip
    assert angle == 90


def test_show_and_config_are_read(monkeypatch):
    from beanjar_ui.manager import hosts

    show, config = contract.sample("show.json"), contract.sample("config-show.json")
    with forwarding.world():
        rc, _host = forwarding.run(["show", "pi/tv", "--json"])  # its gpu read for the text
        assert rc == 0
        monkeypatch.setattr(
            remote, "transport", answering({"beanjar show": show, "beanjar config show": config})
        )
        assert forward.vm_run_dir("pi", "tv") == show["dir"] + "/run"
        assert remote.has_vm("pi", "ssh://pi.example", "tv")
    assert hosts.settings_text(config)
    assert hosts.summary("pi", contract.sample("list.json")[0], {**config, **show})


def test_ares_is_read(monkeypatch):
    sample = contract.sample("ares.json")
    with forwarding.world():
        monkeypatch.setattr(remote, "transport", answering({"beanjar _ares": sample}))
        got = ares.remote_vm("pi", "ssh://pi.example", "tv")
    assert got == (sample["layers"], True, sample["address"], b"KEY\n", 9922, None)


def test_mitm_show_is_read(monkeypatch):
    sample = contract.sample("mitm-show.json")
    with forwarding.world():
        monkeypatch.setattr(remote, "transport", answering({"beanjar mitm show": sample}))
        assert inspector.remote_show("pi", "ssh://pi.example", "tv") == sample


def test_usb_attach_is_read(monkeypatch):
    from beanjar.devices import usb

    sample = contract.sample("usb-attach.json")
    with forwarding.world():
        monkeypatch.setattr(remote, "transport", answering({"beanjar io usb attach": sample}))
        got = usb.Remote("pi", "ssh://pi.example", "tv").attach(None)
    assert got["socket"] == sample["socket"]


def test_errors_are_read():
    from beanjar_ui.manager import hosts

    for sample in contract.sample("errors.json"):
        line = json.dumps(sample)
        assert remote.remote_error(line + "\n") == sample["error"]
        assert line.startswith(hosts.warning_of(1, line).rstrip("…"))  # the manager's line
        try:
            from beanjar_web import server
        except ImportError:
            continue
        assert server.error_text(line + "\n") == sample["error"]


def test_status_line_is_read():
    from beanjar_ui.viewer import remote_vm

    line = json.dumps(contract.sample("status-line.json"), separators=(",", ":"))
    snap = vmstats.Snapshot.parse(line)
    assert snap.micom == contract.sample("status-line.json")["micom"]
    seen = []

    class Pipe:
        stdout, stderr = iter([line + "\n"]), mock.Mock(read=lambda: "")
        stdin = mock.Mock()

        def wait(self, timeout=None):
            return 0

    feed = remote_vm.StatusFeed("pi/tv", seen.append, popen=lambda *a, **k: Pipe()).start()
    feed.thread.join(5)
    assert len(seen) == 1


def test_sockets_are_the_fixture_names():
    """The run/ sockets another machine opens: the host's names for them (vm/library.py, the shell,
    the tuner) and this machine's (cli/forward.py, the viewer)."""
    from beanjar import base
    from beanjar.access import guestshell
    from beanjar.base import RUN_DIR
    from beanjar.tuner import antenna
    from beanjar.vm import library
    from beanjar_ui.viewer import remote_vm

    names = contract.sample("sockets.json")
    vm = library.VM(mock.Mock(vms_dir="/srv/beanjar/vms"), "tv")
    for key, attr in (("rfb", "vnc_local_sock"), ("audio", "audio_local_sock"),
                      ("video", "video_local_sock"), ("remote", "remote_local_sock")):  # fmt: skip
        assert getattr(vm, attr) == os.path.join(base.sock_dir(vm.run_dir), names[key]), attr
    assert vm.run_dir == os.path.join(vm.dir, names["run_dir"])
    assert RUN_DIR == names["run_dir"]
    assert guestshell.SOCK == names["shell"] and antenna.FEED_SOCK == names["tuner"]
    assert {v[0] for v in forward.STREAM_SOCKETS.values()} == {
        names["rfb"], names["audio"], names["video"]
    }  # fmt: skip
    assert [s for _o, s in remote_vm.PIPES] == [
        names["video"], names["audio"], names["rfb"], names["remote"]
    ]  # fmt: skip


def test_upload_path():
    sample = contract.sample("upload.json")
    for case in sample["cases"]:
        assert forward.upload_name(case["image"]) == case["name"]
    assert os.path.basename(sample["run_dir"]) == contract.sample("sockets.json")["run_dir"]


def test_version_info_reports_the_protocol():
    assert common.version_info()["protocol"] == compat.PROTOCOL
