# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""`status pipe` and `remote pipe` of a VM of this machine are run by the CLI's front
(cli/main.py light_pipe) on display/runvm.py's view of the VM: without the library module, the
firmware targets or Gio, which a viewer session's long-lived pipes would otherwise hold in memory."""

import os
import subprocess
import sys
import textwrap

import pytest

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(TOP, "host", "core")
sys.path.insert(0, CORE)

from beanjar.cli import main as cli_main  # noqa: E402
from beanjar.display import pipe, runvm  # noqa: E402

HEAVY = ("beanjar.vm.library", "beanjar.firmware.targets", "beanjar.board.prepare", "gi")


@pytest.fixture
def library(tmp_path):
    vm = tmp_path / "vms" / "tv"
    (vm / "run").mkdir(parents=True)
    (vm / "vm.toml").write_text("")
    return tmp_path


def run(library, *words, stdin=""):
    code = textwrap.dedent(
        """
        import sys
        from beanjar.cli import main
        rc = main.main(sys.argv[1:])
        print(rc, [m for m in %r if m in sys.modules], file=sys.stderr)
        """
        % (HEAVY,)
    )
    env = dict(os.environ, PYTHONPATH=CORE, BEANJAR_LIBRARY=str(library))
    return subprocess.run(
        [sys.executable, "-c", code, *words],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


@pytest.mark.parametrize("words", [("status", "pipe", "local/tv"), ("remote", "pipe", "local/tv")])
def test_pipe_loads_no_library(library, words):
    r = run(library, *words)
    assert "beanjar: VM tv is not running" in r.stderr
    assert r.stderr.strip().endswith("1 []"), r.stderr


def test_pipe_of_no_vm(library):
    r = run(library, "status", "pipe", "local/none")
    assert "no VM named none" in r.stderr and r.stderr.strip().endswith("1 []")


@pytest.mark.parametrize(
    "argv",
    [
        ["status", "pipe", "pi/tv"],  # another host's: the manager forwards it
        ["status", "pipe", "tv"],  # bare: the hosts are asked too
        ["status", "pipe", "local/tv", "--json"],
        ["status", "pipe", "--help"],
        ["status", "show", "local/tv"],
        ["vnc", "pipe", "local/tv"],
        ["status", "pipe"],
    ],
)
def test_other_command_lines_go_to_the_manager(argv):
    assert cli_main.light_pipe(argv, 0) is None


def test_bare_name_with_a_pinned_library_is_light(library, monkeypatch):
    calls = []
    monkeypatch.setattr(pipe, "status_pipe", lambda vm: calls.append(vm.name) or 0)
    assert cli_main.light_pipe(["--library", str(library), "status", "pipe", "tv"], 2) == 0
    assert calls == ["tv"]


def test_run_vm_reads_the_launch_record(library):
    vm = runvm.open_vm(str(library), "tv")
    assert not vm.touch() and not vm.portrait() and vm.pid() is None and vm.vnc_pid() is None
    (library / "vms" / "tv" / "run" / "vm-info.toml").write_text(
        'platform = "webOS"\nrelease = "ombre"\nbroadcast = "arib"\ntouch = true\nportrait = true\n'
    )
    vm = runvm.open_vm(str(library), "tv")
    assert vm.touch() and vm.portrait()
    from beanjar.devices import remote_layouts

    assert pipe.vm_layout(vm) is remote_layouts.JAPAN
    assert pipe.rotation_reported(vm) and pipe.has_touch(vm)


def test_status_reservation_of_a_kvm_vm_loads_no_launcher():
    """vmstats' reservation (every status pipe line) needs no runtime.qemu where -accel says kvm."""
    code = (
        "import sys; from beanjar.runtime import vmstats; "
        "print(vmstats.reservation(['qemu', '-m', '2048', '-accel', 'kvm'])[0] is not None, "
        "[m for m in ('beanjar.runtime.qemu', 'beanjar.firmware.targets') if m in sys.modules])"
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=CORE),
        timeout=60,
    )
    assert r.stdout.strip() == "True []", r.stdout + r.stderr
