# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the manager's window asks of the core and the CLI, in one place: Backend, over a
beanjar.vm.library.Library. gui.Manager takes one (Manager(app, backend=...)); the unit tests give
it tests/lib/fakebackend.py's instead, which scripts the VMs and hosts.

The window keeps everything it shows and decides (the rows, the Summary, which actions are offered);
the backend answers what it reads and runs what it is told:
- the library: root, option/set_option, names, vm, vms, view, rename, delete, configure,
  set_model_key, read_model_key, layers, default_target, create_plan, create_slow, create;
- the firmware: collection, firmware_found, firmware_untested, firmware_target, own_firmware,
  board_ram, largest_board_ram, space, wipe_parts;
- a running VM: uptime, cpu_seconds, rss_mib, gpu_sampler, restarts, last_run, power_off_sent,
  present_viewer, rotation;
- systemd, off the main loop: poll (the units, the admission of one VM, the VMs running
  elsewhere);
- the other hosts: hosts, fetch_host, fetch_show, fetch_config, remote_viewer_pid, cli_argv;
- the CLI: run (an Operation), screenshot_argv, screenshot_run and cli_env (the picture's),
  is_own (a library);
- the traffic inspector: mitm_tool, inspector_snapshot, inspector_log, inspector_probe,
  read_password;
- the main loop's sources: thread, timeout, cancel, watch_dir, watch_file.

A VM is a beanjar.vm.library.VM; the window reads only this of it: name, dir, run_dir, logs_dir,
console_log, config_path, config, display, state(qmp, units), pid(), viewer_pid(),
firmware_name(), firmware_dir(), firmware_external(), platform_title(), mem(), address(),
lan_address(), lan_hostname(), has_model_key(), forwards(), unit_name(), reason(),
power_off_refusal(), target(), vnc_info(). The core's pure helpers (formatting, settings' labels,
constants) the window imports itself."""

import os
import signal
import subprocess
import sys
import threading

from beanjar import base, paths
from beanjar.access import remote as host_access
from beanjar.base import Error
from beanjar.board import nvm
from beanjar.devices import rotation as rotation_status
from beanjar.display import gpu
from beanjar.firmware import install, probe, targets
from beanjar.runtime import capacity, hostprocs, lifecycle, vmunits
from beanjar.vm import create as vm_create
from beanjar.vm import library as vm_library
from gi.repository import Gio, GLib

from . import hosts, picture, summary_facts

# the directory beanjar is in (host/core in a checkout), for python3 -m beanjar
PKG_PARENT = base.CORE
BROKEN = "Error"  # the phase of a VM whose vm.toml does not read


class Operation:
    """The CLI (or module, e.g. beanjar.vm.create) as a Gio.Subprocess; on_line(line) per output line,
    on_done(exit status)."""

    def __init__(self, library, args, on_line, on_done, module="beanjar"):
        self.on_line, self.on_done = on_line, on_done
        launcher = Gio.SubprocessLauncher.new(
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE
        )
        path = os.environ.get("PYTHONPATH")
        launcher.setenv("PYTHONPATH", PKG_PARENT + (os.pathsep + path if path else ""), True)
        launcher.setenv("PYTHONUNBUFFERED", "1", True)
        self.argv = [
            sys.executable,
            "-m",
            module,
            "--library",
            library.root,
            *(["--repo", library.known_repo] if library.known_repo else []),
            *args,
        ]
        self.proc = launcher.spawnv(self.argv)
        self.stream = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        self.rc = None
        self._read()

    def _read(self):
        self.stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._got)

    def _got(self, stream, res):
        try:
            line, _n = stream.read_line_finish_utf8(res)
        except GLib.Error:
            line = None
        if line is None:
            self.proc.wait_async(None, self._exited)
            return
        self.on_line(line)
        self._read()

    def _exited(self, proc, res):
        try:
            proc.wait_finish(res)
        except GLib.Error:
            pass
        self.rc = proc.get_exit_status() if proc.get_if_exited() else 128 + proc.get_term_sig()
        self.on_done(self.rc)

    def cancel(self):
        if self.rc is None:
            self.proc.send_signal(signal.SIGTERM)


def elsewhere_rows(lib, units):
    """The VMs up in beanjar.slice that are not lib's, as `beanjar list --all` finds them (units: a
    vmunits.vm_units() snapshot): another library's (a development library's) VM, with its library, or
    a unit of another RUN_DIR (a regress target's), with that directory. Each a dict: key, name,
    state, address, where (the library or run directory, ~ shortened), tooltip, and library (the
    core.Library a Stop goes to; None for a unit of no library). Asks systemd: off the main loop."""
    from beanjar.cli.vms import unit_row

    home_path = vm_library.home_path
    shown = set()
    for vm in lib.vms():
        shown |= {vmunits.vm_unit_name(vm.dir), vm.unit_name(), f"webOS VM {vm.run_dir}"}
    rows = []
    for unit, props in sorted(units.items()):
        if unit in shown or props.get("Description") in shown:
            continue
        vm = vm_library.unit_vm(props)
        if vm is not None:
            try:
                st, detail = vm.state(units=units)
                address = vm.lan_address() or vm.address() or ""
            except Error as e:
                st, detail, address = BROKEN, str(e), ""
            rows.append(
                {
                    "key": unit,
                    "name": vm.name,
                    "state": st + (f" ({detail})" if detail else ""),
                    "address": address,
                    "where": home_path(vm.library.root),
                    "tooltip": f"{vm.name} of the library {vm.library.root} (unit {unit})",
                    "library": vm.library,
                }
            )
            continue
        r = unit_row(unit, props)
        rows.append(
            {
                "key": unit,
                "name": r["name"],
                "state": r["state"],
                "address": r["lan_address"] or r["address"] or "",
                "where": home_path(r["run_dir"]) if r["run_dir"] else unit,
                "tooltip": f"unit {unit}"
                + (f", run directory {r['run_dir']}" if r["run_dir"] else ""),
                "library": None,
            }
        )
    return rows


class Monitor:
    """A Gio.FileMonitor's handle: cancel() ends it."""

    def __init__(self, monitor):
        self.monitor = monitor

    def cancel(self):
        self.monitor.cancel()


class Backend:
    """The real backend: the library lib (a beanjar.vm.library.Library), the core's modules, the CLI
    as subprocesses, threads and GLib's sources."""

    def __init__(self, lib):
        self.lib = lib

    # -- the library --
    @property
    def root(self):
        return self.lib.root

    @property
    def vms_dir(self):
        return self.lib.vms_dir

    def option(self, key, default=None):
        return self.lib.config.get(key, default)

    def set_option(self, key, value):
        self.lib.set_option(key, value)

    def names(self):
        return self.lib.names()

    def vm(self, name, library=None):
        """VM name, whether or not its vm.toml reads (not Library.vm: it may go while it is read);
        library: another library's (an elsewhere row's), None for this one."""
        return vm_library.VM(library or self.lib, name)

    def existing_vm(self, name):
        """VM name, an Error if it is not there (Library.vm)."""
        return self.lib.vm(name)

    def vms(self):
        return self.lib.vms()

    def view(self, name):
        """Open VM name's viewer; its pid."""
        return self.lib.view(name)

    def rename(self, name, new):
        return self.lib.rename(name, new)

    def delete(self, name):
        self.lib.delete(name)

    def configure(self, name, **values):
        self.lib.configure(name, prepare=False, **values)

    def set_model_key(self, name, path):
        self.lib.set_model_key(name, path)

    def read_model_key(self, path):
        return vm_library.read_model_key(path)

    def layers(self, target):
        return self.lib.layers(target)

    def default_target(self):
        """The firmware target of the library's checkout (New VM's layers)."""
        return paths.Tree(self.lib.repo).target()

    def create_plan(self, name, **values):
        """New VM's checks (vm.create.check_name and check): the plan, an Error if refused."""
        vm_create.check_name(self.lib, name)
        return vm_create.check(self.lib, name, **values)

    def create_slow(self, plan):
        return vm_create.slow(self.lib, plan)

    def create(self, name, out, **values):
        self.lib.create(name, out=out, **values)

    def is_own(self, library):
        """Whether library (an elsewhere row's, or None) is this one."""
        return library in (None, self.lib)

    # -- the firmware --
    def collection(self):
        """(name, directory) of each firmware of the host's collections."""
        return vm_create.collection()

    def firmware_found(self, fw_dir):
        return bool(probe.root_pak(fw_dir))

    def firmware_untested(self, fw_dir):
        """Whether fw_dir's target has never booted (False if it cannot be told)."""
        try:
            return not targets.tested(probe.firmware_target(fw_dir))
        except ValueError:
            return False

    def firmware_target(self, fw_dir):
        """The target of a directory of paks, None if it has none or it cannot be told."""
        try:
            if install.has_root(fw_dir):
                return install.target_of(fw_dir)
        except Error:
            pass
        return None

    def own_firmware(self, vm_dir):
        """The name of the firmware in the VM's folder (vm_dir/firmware), None if it has none."""
        own = os.path.join(vm_dir, install.OWN_FW)
        if not probe.root_pak(own):
            return None
        return (install.manifest(own) or {}).get("name", install.OWN_FW)

    def board_ram(self, target):
        """The RAM of target's model in the library's checkout (nvm.board_ram), None if it cannot say."""
        try:
            return nvm.board_ram(target, paths.Tree(self.lib.repo))
        except (Error, targets.Error, OSError):  # no checkout known: it cannot say
            return None

    def largest_board_ram(self):
        return max(filter(None, map(self.board_ram, targets.all_targets())), default=None)

    def space(self, fw, vm_dir, place):
        """What a firmware choice costs (vm.create.space); {} if it cannot be told."""
        try:
            return vm_create.space(self.lib, fw=fw, vm_dir=vm_dir, place=place)
        except OSError:
            return {}

    def wipe_parts(self, name):
        """(state parts, settings parts) of VM name's target; an Error if it does not read."""
        target = self.lib.vm(name).target()
        return targets.state_parts(target), targets.settings_parts(target)

    # -- a running VM --
    def uptime(self, pid):
        return hostprocs.uptime_of(pid)

    def cpu_seconds(self, pid):
        """The CPU time process pid has used, in seconds; None if it is gone."""
        t = hostprocs.proc_times(pid)
        return None if t is None else t[0] / os.sysconf("SC_CLK_TCK")

    def rss_mib(self, pid):
        return capacity.rss_mib(pid)

    def gpu_sampler(self, pid, layers):
        return gpu.Sampler(pid, layers)

    def restarts(self, vm):
        return lifecycle.restarts(vm.run_dir)

    def last_run(self, vm):
        return summary_facts.last_run(vm.logs_dir)

    def power_off_sent(self, vm):
        """Whether the running QEMU of vm was sent the power-off signal."""
        return base.read_pid(vm.power_off_file) == vm.pid()

    def present_viewer(self, vpid):
        """Bring the viewer pid vpid to the front (SIGUSR1); False for one that does not catch it."""
        if not hostprocs.catches_signal(vpid, signal.SIGUSR1):
            return False
        os.kill(vpid, signal.SIGUSR1)
        return True

    def rotation(self, name, live):
        """How far VM name's picture turns (a worker thread's): a portrait model's guest's last
        rotation report while it runs (live), the angle its set was left at when it is off."""
        try:
            vm = vm_library.VM(self.lib, name)
            if not vm.portrait():
                return 0
            angle = rotation_status.status(vm).get("rotation" if live else "saved")
        except Exception:  # noqa: BLE001 - no turn is the safe answer
            return 0
        return angle if angle in (90, 180, 270) else 0

    # -- systemd --
    def poll(self, name):
        """A snapshot of what systemd knows (call it off the main loop): {"units": the VMs' units,
        "blocked": {name: why it cannot start, or None} for VM name (None: none asked), "elsewhere":
        elsewhere_rows}, or {"error": exc}."""
        lib = self.lib
        result = {}
        try:
            units = vmunits.vm_units()
            result["units"] = units
            if name:
                try:
                    vm = lib.vm(name)
                    result["blocked"] = {
                        name: vm_library.running_refusal(
                            name, vm.run_dir, vmunits.vm_unit_name(vm.dir), units=units
                        )
                        or capacity.admission(vm)
                    }
                except Exception:  # noqa: BLE001 - a VM that does not read cannot start anyway
                    result["blocked"] = {}
            result["elsewhere"] = elsewhere_rows(lib, units)
        except Exception as e:  # noqa: BLE001
            result["error"] = e
        return result

    # -- the other hosts (call these off the main loop) --
    def cli_argv(self):
        """python3 -m beanjar --library L [--repo R]: the CLI the hosts' calls run."""
        return picture.beanjar_argv(self.lib, "", [])[:-3]

    def cli_env(self):
        return picture.cli_env(PKG_PARENT)

    def hosts(self):
        return list(host_access.hosts())

    def fetch_host(self, host):
        return hosts.fetch_host(self.cli_argv(), self.cli_env(), host)

    def fetch_show(self, key):
        return hosts.fetch_show(self.cli_argv(), self.cli_env(), key)

    def fetch_config(self, key):
        return hosts.fetch_config(self.cli_argv(), self.cli_env(), key)

    def remote_viewer_pid(self, key):
        """The pid of this machine's open viewer of remote VM key, or None."""
        from beanjar.cli import forward

        pid_of = getattr(forward, "remote_viewer_pid", None)
        host, name = hosts.split_key(key)
        try:
            return pid_of(host, name) if pid_of else None
        except Exception:  # noqa: BLE001
            return None

    # -- the CLI --
    def run(self, args, on_line, on_done, module="beanjar", library=None):
        """The CLI with args (or module) as an Operation, for this library or library."""
        return Operation(library or self.lib, args, on_line, on_done, module=module)

    def screenshot_argv(self, name, words):
        return picture.beanjar_argv(self.lib, name, words)

    def screenshot_run(self, argv, **kwargs):
        """subprocess.run, for the picture's `beanjar screenshot` (argv: screenshot_argv's)."""
        return subprocess.run(argv, **kwargs, check=False)

    # -- the traffic inspector --
    def mitm_tool(self):
        from beanjar.network import mitmtool

        return mitmtool.check()

    def inspector_snapshot(self, vm):
        from beanjar.network import inspector

        return inspector.snapshot(vm)

    def inspector_log(self, vm):
        from beanjar.network import inspector

        return inspector.log_tail(vm)

    def inspector_probe(self, state):
        from beanjar.network import inspector

        return inspector.probe(state)

    def read_password(self, path):
        from beanjar.network import inspector

        return inspector.read_password(path)

    # -- the main loop's sources --
    def thread(self, name, work):
        """work() in a daemon thread; it hands its results back with GLib.idle_add."""
        threading.Thread(target=work, name=name, daemon=True).start()

    def timeout(self, ms, cb):
        return GLib.timeout_add(ms, cb)

    def cancel(self, source):
        GLib.source_remove(source)

    def watch_dir(self, path, on_change):
        """A monitor on directory path: on_change(gone) at each change, gone when the directory
        itself was removed or moved away (the monitor is spent). None if it cannot be watched."""
        try:
            m = Gio.File.new_for_path(path).monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, None
            )
        except GLib.Error:
            return None

        def changed(_monitor, file, _other, event):
            on_change(
                event
                in (
                    Gio.FileMonitorEvent.DELETED,
                    Gio.FileMonitorEvent.MOVED_OUT,
                    Gio.FileMonitorEvent.UNMOUNTED,
                )
                and file is not None
                and file.get_path() == path
            )

        m.connect("changed", changed)
        return Monitor(m)

    def watch_file(self, path, on_change):
        """A monitor on file path: on_change() at each change; None if it cannot be watched."""
        try:
            m = Gio.File.new_for_path(path).monitor(Gio.FileMonitorFlags.NONE, None)
        except GLib.Error:
            return None
        m.connect("changed", lambda *_: on_change())
        return Monitor(m)
