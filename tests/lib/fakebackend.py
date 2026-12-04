# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A scripted stand-in for the manager's Backend (host/ui/beanjar_ui/manager/backend.py), for the
manager window's unit tests: no library on disk, no systemd, no CLI, no thread or timer of its own.

    fb = FakeBackend()
    fb.add_vm("tv", state="Running", pid=4242)
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = gui.Manager(app, backend=fb, open_folders=False)

- VMs (FakeVM) and hosts are scripted, and changed on demand: set_state, add_vm, remove_vm, and
  then whatever the window does next (m.refresh(), or a timer fired with fire()).
- fail(method, exc): every later call of that method raises exc (unfail(method) ends it).
- calls: every call, as (method, args); called(method) the args of each call of it.
- run() starts a FakeOp, which stays running until op.finish(rc, lines) (or finish_all); ops is
  every one, in order.
- thread(name, work) runs work at once (its results come back through GLib.idle_add, as the real
  threads' do); timeout() only records: fire(ms) runs the timers of that period once.
- watch_dir/watch_file give FakeMonitors; changed(path) triggers the monitors of path.
"""

import functools
import subprocess

from beanjar.base import OFF, RUNNING, STARTING, Error
from beanjar.network import inspector
from beanjar_ui.manager import hosts as hostslib

FIRMWARE = "05.06.10.01-HE_DTV_WT1H_AFAAABAA"


def recorded(fn):
    """A FakeBackend method that is logged in calls and raises what fail() set for it."""

    @functools.wraps(fn)
    def call(self, *args, **kwargs):
        self.calls.append((fn.__name__, args + tuple(kwargs.items())))
        exc = self.failures.get(fn.__name__)
        if exc is not None:
            raise exc
        return fn(self, *args, **kwargs)

    return call


class FakeVM:
    """A VM as the window reads it (the subset of beanjar.vm.library.VM backend.py names)."""

    def __init__(
        self,
        backend,
        name,
        state=OFF,
        detail="",
        pid=None,
        viewer_pid=None,
        config=None,
        platform="webOS 6",
        firmware=FIRMWARE,
        mem=None,
        address="127.0.1.2",
        lan_address=None,
        model_key=False,
        reason=None,
        broken=None,
        refusal=None,
        external=False,
        vnc=None,
    ):
        self.backend = backend
        self.name = name
        self.st, self.detail = state, detail
        self._pid, self._viewer_pid = pid, viewer_pid
        self._config = {"smp": 2, "layers": ["normal"], "link": "nat", "mode": "mitm"}
        self._config.update(config or {})
        self.platform, self.firmware, self._mem = platform, firmware, mem
        self._address, self._lan_address = address, lan_address
        self.model_key, self._reason, self.broken = model_key, reason, broken
        self.refusal, self.external, self.vnc = refusal, external, vnc
        self.lan_name = None

    # paths: under the fake library's root, never made
    @property
    def dir(self):
        return f"{self.backend.root}/vms/{self.name}"

    @property
    def run_dir(self):
        return f"{self.dir}/run"

    @property
    def logs_dir(self):
        return f"{self.dir}/logs"

    @property
    def console_log(self):
        return self.backend.consoles.get(self.name, f"{self.logs_dir}/console.log")

    @property
    def config_path(self):
        return f"{self.dir}/vm.toml"

    @property
    def config(self):
        if self.broken:
            raise Error(f"{self.config_path}: {self.broken}")
        return dict(self._config)

    @property
    def display(self):
        return self.config.get("display", "dbus")

    def state(self, qmp=False, units=None):
        if self.broken:
            raise Error(f"{self.config_path}: {self.broken}")
        return self.st, self.detail

    def pid(self):
        return self._pid

    def viewer_pid(self):
        return self._viewer_pid

    def firmware_name(self):
        return self.firmware

    def firmware_dir(self):
        return f"/firmware/{self.firmware}" if self.external else f"{self.dir}/firmware"

    def firmware_external(self):
        return self.external

    def platform_title(self):
        return self.platform

    def mem(self):
        return self._config.get("mem") or self._mem or 2048

    def address(self):
        return self._address

    def lan_address(self):
        return self._lan_address

    def lan_hostname(self):
        return self.lan_name

    def has_model_key(self):
        return self.model_key

    def forwards(self):
        return [(9922, 22, "ssh"), (3000, 3000, "ares")] if self._config["link"] != "off" else []

    def unit_name(self):
        return f"beanjar-vm-{self.name}.service"

    def reason(self):
        return self._reason

    def power_off_refusal(self):
        return self.refusal

    def target(self):
        return ("k6lp", "dreadlocks")

    def vnc_info(self):
        return self.vnc


class FakeOp:
    """A CLI operation that runs until finish()."""

    def __init__(self, args, on_line, on_done, module, library):
        self.args, self.module, self.library = list(args), module, library
        self.argv = ["beanjar", *args]
        self.on_line, self.on_done = on_line, on_done
        self.rc = None
        self.cancelled = False

    def finish(self, rc=0, lines=()):
        for line in lines:
            self.on_line(line)
        self.rc = rc
        self.on_done(rc)

    def cancel(self):
        if self.rc is None:
            self.cancelled = True
            self.finish(130)


class FakeMonitor:
    def __init__(self, backend, path, on_change):
        self.backend, self.path, self.on_change = backend, path, on_change
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeSampler:
    def __init__(self, backend, pid):
        self.backend, self.pid = backend, pid

    def sample(self):
        headline = self.backend.gpu.get(self.pid)
        return {
            "enabled": headline is not None,
            "available": headline is not None,
            "driver": "virtio" if headline is not None else "",
            "engines": {"render": headline} if headline is not None else {},
            "headline": headline,
            "resident_memory_kib": None,
            "total_memory_kib": None,
        }


class FakeTool:
    """mitmtool.check()'s answer."""

    def __init__(self, usable=True, problem=""):
        self.usable, self.problem = usable, problem

    def brief(self):
        return "mitmproxy not installed"

    def describe(self):
        return "mitmproxy 12.0.1" if self.usable else self.problem

    def __eq__(self, other):
        return isinstance(other, FakeTool) and (self.usable, self.problem) == (
            other.usable,
            other.problem,
        )


class FakeBackend:
    def __init__(self, root="/fake/library"):
        self.root = root
        self.vms_dir = f"{root}/vms"
        self.machines = {}  # name -> FakeVM
        self.host_answers = {}  # host -> HostRows
        self.shows = {}  # HOST/NAME -> its show --json, or None
        self.configs = {}  # HOST/NAME -> its config show --json
        self.remote_viewers = {}  # HOST/NAME -> pid of this machine's viewer of it
        self.options = {}
        self.blocked = {}  # name -> why it cannot start
        self.elsewhere = []  # elsewhere_rows
        self.units = {}
        self.calls = []
        self.failures = {}
        self.ops = []
        self.timers = {}  # id -> (ms, cb)
        self.monitors = []
        self.consoles = {}  # name -> its console log's path (a real file the test writes)
        self.uptimes, self.cpu, self.rss, self.gpu = {}, {}, {}, {}  # by pid
        self.restart_counts = {}  # name -> restarts
        self.sent = set()  # names whose QEMU was sent the power-off signal
        self.presentable = set()  # viewer pids that catch SIGUSR1
        self.presented = []
        self.missing_fw = set()  # firmware directories not found
        self.untested = set()  # firmware directories whose target never booted
        self.firmwares = []  # the collection: (name, directory)
        self.slow = False  # create_slow's answer
        self.tool = FakeTool()
        self.inspector_state = None  # inspector_snapshot's answer (None: not running)
        self.picture = None  # screenshot_run's PNG bytes (None: it fails)
        self.next_pid = 5000
        self.parts = (("rw", "nvram", "eeprom"), ("nvram", "eeprom"))
        self._timer = 0

    # -- scripting --
    def add_vm(self, name, **kwargs):
        vm = FakeVM(self, name, **kwargs)
        self.machines[name] = vm
        return vm

    def remove_vm(self, name):
        self.machines.pop(name, None)

    def set_state(self, name, state, detail="", pid=None, viewer_pid=None):
        vm = self.machines[name]
        vm.st, vm.detail = state, detail
        if pid is None and state in (RUNNING, STARTING):
            pid = vm._pid or self.new_pid()
        vm._pid = pid if state != OFF else None
        vm._viewer_pid = viewer_pid if state != OFF else None
        return vm

    def new_pid(self):
        self.next_pid += 1
        return self.next_pid

    def add_host(self, host, rows=None, warning=""):
        self.host_answers[host] = hostslib.HostRows(host, rows=list(rows or []), warning=warning)

    def remove_host(self, host):
        self.host_answers.pop(host, None)

    def fail(self, method, exc):
        self.failures[method] = exc

    def unfail(self, method):
        self.failures.pop(method, None)

    def called(self, method):
        return [args for name, args in self.calls if name == method]

    @property
    def op(self):
        """The last operation started."""
        return self.ops[-1] if self.ops else None

    def running_ops(self):
        return [op for op in self.ops if op.rc is None]

    def fire(self, ms=None):
        """Run each timer of period ms (any period: None) once; one returning false is gone."""
        for source, (period, cb) in list(self.timers.items()):
            if ms is not None and period != ms:
                continue
            if source in self.timers and not cb():
                self.timers.pop(source, None)

    def changed(self, path, gone=False):
        """The monitors of path see a change."""
        for m in list(self.monitors):
            if m.path == path and not m.cancelled:
                m.on_change(gone) if m.kind == "dir" else m.on_change()

    # -- the library --
    @recorded
    def option(self, key, default=None):
        return self.options.get(key, default)

    @recorded
    def set_option(self, key, value):
        self.options[key] = value

    def names(self):
        return sorted(self.machines)

    def vm(self, name, library=None):
        if library is not None:
            return library.vm(name)
        return self.machines.get(name) or FakeVM(self, name, broken="no such VM")

    @recorded
    def existing_vm(self, name):
        if name not in self.machines:
            raise Error(f"no VM {name!r}")
        return self.machines[name]

    def vms(self):
        return [self.machines[n] for n in self.names()]

    @recorded
    def view(self, name):
        vm = self.existing_vm(name)
        vm._viewer_pid = self.new_pid()
        return vm._viewer_pid

    @recorded
    def rename(self, name, new):
        if new in self.machines:
            raise Error(f"a VM named {new} exists")
        vm = self.machines.pop(name)
        vm.name = new
        self.machines[new] = vm
        return vm

    @recorded
    def delete(self, name):
        self.machines.pop(name)

    @recorded
    def configure(self, name, **values):
        config = self.machines[name]._config
        for k, v in values.items():  # as Library.configure: None and "" leave it unset
            if v is None or v == "":
                config.pop(k, None)
            else:
                config[k] = v

    @recorded
    def set_model_key(self, name, path):
        self.machines[name].model_key = path is not None

    @recorded
    def read_model_key(self, path):
        return b"key"

    @recorded
    def layers(self, target):
        return {
            n: {
                "description": f"the {n} layer",
                "path": f"guest/layers/{n}",
                "built": True,
                "requires": [],
                "conflicts": [],
            }
            for n in ("normal", "gl", "rootssh", "webos", "soc", "common", "vm")
        }

    @recorded
    def default_target(self):
        return ("k6lp", "dreadlocks")

    @recorded
    def create_plan(self, name, **values):
        if name in self.machines:
            raise Error(f"a VM named {name} exists", "name")
        return {"epk": None, "values": values}

    @recorded
    def create_slow(self, plan):
        return self.slow

    @recorded
    def create(self, name, out, **values):
        out(f"made {name}")
        self.add_vm(name, config={k: v for k, v in values.items() if v is not None})

    def is_own(self, library):
        return library is None

    # -- the firmware --
    @recorded
    def collection(self):
        return list(self.firmwares)

    def firmware_found(self, fw_dir):
        return fw_dir not in self.missing_fw

    def firmware_untested(self, fw_dir):
        return fw_dir in self.untested

    def firmware_target(self, fw_dir):
        return None

    def own_firmware(self, vm_dir):
        return FIRMWARE

    def board_ram(self, target):
        return None

    def largest_board_ram(self):
        return 3072

    def space(self, fw, vm_dir, place):
        return {"free": 100 << 30}

    @recorded
    def wipe_parts(self, name):
        self.existing_vm(name)
        return self.parts

    # -- a running VM --
    def uptime(self, pid):
        return self.uptimes.get(pid)

    def cpu_seconds(self, pid):
        return self.cpu.get(pid)

    def rss_mib(self, pid):
        return self.rss.get(pid)

    def gpu_sampler(self, pid, layers):
        return FakeSampler(self, pid)

    def restarts(self, vm):
        return self.restart_counts.get(vm.name, 0)

    def last_run(self, vm):
        return None

    def power_off_sent(self, vm):
        return vm.name in self.sent

    @recorded
    def present_viewer(self, vpid):
        if vpid not in self.presentable:
            return False
        self.presented.append(vpid)
        return True

    def rotation(self, name, live):
        return 0

    # -- systemd --
    @recorded
    def poll(self, name):
        result = {"units": dict(self.units), "elsewhere": list(self.elsewhere)}
        if name:
            result["blocked"] = {name: self.blocked.get(name)}
        return result

    # -- the other hosts --
    def cli_argv(self):
        return ["beanjar"]

    def cli_env(self):
        return {}

    @recorded
    def hosts(self):
        return list(self.host_answers)

    @recorded
    def fetch_host(self, host):
        return self.host_answers.get(host) or hostslib.HostRows(host, warning="not registered")

    @recorded
    def fetch_show(self, key):
        return self.shows.get(key)

    @recorded
    def fetch_config(self, key):
        return self.configs.get(key)

    def remote_viewer_pid(self, key):
        return self.remote_viewers.get(key)

    # -- the CLI --
    @recorded
    def run(self, args, on_line, on_done, module="beanjar", library=None):
        op = FakeOp(args, on_line, on_done, module, library)
        self.ops.append(op)
        return op

    def screenshot_argv(self, name, words):
        return ["beanjar", "screenshot", name, "-", *words]

    def screenshot_run(self, argv, **kwargs):
        self.calls.append(("screenshot_run", tuple(argv)))
        if self.picture is None:
            return subprocess.CompletedProcess(argv, 1, b"", b"no picture")
        return subprocess.CompletedProcess(argv, 0, self.picture, b"")

    # -- the traffic inspector --
    def mitm_tool(self):
        return self.tool

    def inspector_snapshot(self, vm):
        return self.inspector_state or inspector.State("mitm", "Not running")

    def inspector_log(self, vm):
        return ""

    def inspector_probe(self, state):
        return state

    def read_password(self, path):
        return "secret" if path else ""

    # -- the main loop's sources --
    def thread(self, name, work):
        self.calls.append(("thread", (name,)))
        work()

    def timeout(self, ms, cb):
        self._timer += 1
        self.timers[self._timer] = (ms, cb)
        return self._timer

    def cancel(self, source):
        self.timers.pop(source, None)

    def watch_dir(self, path, on_change):
        m = FakeMonitor(self, path, on_change)
        m.kind = "dir"
        self.monitors.append(m)
        return m

    def watch_file(self, path, on_change):
        m = FakeMonitor(self, path, on_change)
        m.kind = "file"
        self.monitors.append(m)
        return m
