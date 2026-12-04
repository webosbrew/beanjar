# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's device buttons without GTK (devices_ui.py is their widgets): which of them a VM
gets, the `beanjar` command line that does each action, the feeds the viewer owns, and the words
the popovers show. The viewer never reimplements a device: every action is one run of the CLI
(`python3 -m beanjar --library L io ... local/NAME ... --json`), with the core used in this process
only for the questions of what hardware the board has."""

import json
import os
import signal
import subprocess
import sys

STOP_WAIT_S = 5.0  # a feed gets this long to detach after SIGTERM before it is killed
FEED_READY_S = 120.0  # `io usb attach --device/--camera` prints once the guest has the device


class CliError(Exception):
    """A beanjar command failed: the message is its last line of error."""


def library_of(sockets):
    """The library a VM's run directory (<library>/vms/<vm>/run) is in, or None."""
    if not sockets or os.path.basename(sockets) != "run":
        return None
    return os.path.dirname(os.path.dirname(os.path.dirname(sockets)))


class Capabilities:
    """What a VM presents, for the three buttons (the core's capability rule,
    beanjar.firmware.capability): usb (every VM), bar (a sound bar bus), mic (the far-field
    microphone), tuner (our tuner)."""

    def __init__(self, usb=True, bar=False, mic=False, tuner=False, broadcast=None):
        self.usb, self.bar, self.mic, self.tuner = usb, bar, mic, tuner
        self.broadcast = broadcast

    @property
    def sound(self):
        return (
            True  # every VM: the TV's volume (tv_volume), and the sound bar and mic where present
        )

    def __repr__(self):
        return f"Capabilities(usb={self.usb}, bar={self.bar}, mic={self.mic}, tuner={self.tuner})"


def capabilities_of(target, broadcast=None, model=None, tried=()):
    """The Capabilities of a VM of target (chip, release) that is not running, by the capability
    rule on the board of broadcast (the tuner's lineup standard) or the retail model model, with
    tried its try_capabilities."""
    from beanjar.firmware import capability

    keys = capability.static_presented(target, broadcast, model, tried)
    return of_presented(keys, broadcast)


def of_presented(keys, broadcast=None):
    """The Capabilities of the presented keys (capability.PRESENTABLE)."""
    return Capabilities(
        bar=bool({"soundbar.cec", "soundbar.earc"} & set(keys)),
        mic="mic" in keys,
        tuner="tuner" in keys,
        broadcast=broadcast,
    )


def capabilities(library, name):
    """The Capabilities of library's VM name (capability.vm_presents: as its launch recorded while
    it runs); none (nothing but USB) where the VM cannot be read."""
    try:
        from beanjar.firmware import capability
        from beanjar.tuner import antenna
        from beanjar.vm.library import Library

        vm = Library(library).vm(name)
        keys = [k for k in capability.PRESENTABLE if capability.vm_presents(vm, k)[0]]
        return of_presented(keys, antenna.vm_broadcast(vm))
    except Exception as e:  # a library the viewer cannot read: no extra buttons, USB stays
        print(f"viewer: devices: board capabilities unknown: {e}", file=sys.stderr)
        return Capabilities()


def remote_capabilities(show):
    """The Capabilities of a VM on another host, from the `show --json` the viewer fetched for it:
    its firmware directory (`fw`, in the firmware collection, at the same path on every host)
    names the target in this machine's own tables, and the capability rule says what it presents.
    Nothing but USB where this machine cannot read it."""
    try:
        from beanjar.firmware import capability, probe, targets

        if isinstance(show.get("presents"), list):  # the host's own answer
            return of_presented(show["presents"], show.get("broadcast"))
        fw = show["fw"]
        target = probe.firmware_target(fw)
        model = show.get("model")
        broadcast = targets.board_broadcast(target, fw, show.get("broadcast"), model)
        tried = capability.parse_tried(show.get("try_capabilities"))
        return capabilities_of(target, broadcast, model, tried)
    except Exception as e:  # a firmware this machine does not have: no extra buttons, USB stays
        print(f"viewer: devices: board capabilities unknown: {e}", file=sys.stderr)
        return Capabilities()


def python_path():
    """PYTHONPATH with the core's directory first, as ViewerPane.rotate runs the CLI."""
    from .stats import CORE

    old = os.environ.get("PYTHONPATH")
    return CORE + (os.pathsep + old if old else "")


class Cli:
    """The `beanjar` commands of one VM. target: local/NAME (a VM's name can exist on other hosts
    too) in library, or HOST/NAME for a VM on another host (library None: this machine's own)."""

    def __init__(self, library, name, host="local"):
        self.library, self.name = library, name
        self.target = f"{host}/{name}"
        self.remote = host != "local"

    def argv(self, words, args=(), json_out=True):
        """[python, -m, beanjar, --library L, *words, TARGET, *args, --json]."""
        return [
            sys.executable,
            "-m",
            "beanjar",
            *(["--library", self.library] if self.library else []),
            *words,
            self.target,
            *args,
            *(["--json"] if json_out else []),
        ]

    def env(self):
        return {**os.environ, "PYTHONPATH": python_path()}

    def run(self, words, args=(), timeout=600):
        """Runs a command and returns its --json output (a dict or list; {} for none), or raises
        CliError. Blocks: call it from a worker thread."""
        try:
            p = subprocess.run(
                self.argv(words, args),
                capture_output=True,
                text=True,
                env=self.env(),
                timeout=timeout,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            raise CliError(f"{' '.join(words)}: no answer in {timeout} s") from None
        if p.returncode:
            raise CliError(error_text(p.stderr, words))
        try:
            return json.loads(p.stdout) if p.stdout.strip() else {}
        except ValueError:
            raise CliError(f"{' '.join(words)}: not JSON: {p.stdout.strip()[:200]}") from None

    def spawn(self, words, args=()):
        """A long-running command (a feed) as a Popen, stdout and stderr piped."""
        return subprocess.Popen(
            self.argv(words, args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            env=self.env(),
        )


def error_text(stderr, words=()):
    """The last line of a command's stderr: its --json error object's message, else the line."""
    lines = (stderr or "").strip().splitlines()
    if not lines:
        return f"{' '.join(words)} failed"
    last = lines[-1]
    try:
        obj = json.loads(last)
        if isinstance(obj, dict) and obj.get("error"):
            return str(obj["error"])
    except ValueError:
        pass
    return last


class Feed:
    """A `beanjar io usb attach --device|--camera` child the viewer owns: the device is plugged
    in for as long as it runs; stop() (SIGTERM, then kill) detaches it."""

    def __init__(self, proc, label):
        self.proc, self.label = proc, label
        self.id = None

    def wait_ready(self):
        """Blocks until the child printed its one JSON line (the guest has the device): the
        device's USB id. CliError when it ended first."""
        line = self.proc.stdout.readline()
        if not line:
            self.proc.wait()
            raise CliError(error_text(self.proc.stderr.read(), ("io usb attach",)))
        try:
            self.id = str(json.loads(line)["id"])
        except (ValueError, KeyError, TypeError):
            self.stop()
            raise CliError(f"io usb attach: unexpected answer {line.strip()[:200]!r}") from None
        return self.id

    def alive(self):
        return self.proc.poll() is None

    def stop(self):
        """Detaches: SIGTERM, a wait, then kill. Safe to repeat."""
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(STOP_WAIT_S)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for pipe in (self.proc.stdout, self.proc.stderr):
            if pipe:
                pipe.close()


class Feeds:
    """The feeds a viewer owns, by the USB id the guest has them under."""

    def __init__(self):
        self.by_id = {}

    def add(self, feed):
        self.by_id[feed.id] = feed

    def owned(self, usb_id):
        """The live feed of USB id usb_id; a dead one is forgotten."""
        feed = self.by_id.get(str(usb_id))
        if feed and not feed.alive():
            del self.by_id[str(usb_id)]
            return None
        return feed

    def stop(self, usb_id):
        feed = self.by_id.pop(str(usb_id), None)
        if feed:
            feed.stop()

    def close(self):
        """Every feed detached (the viewer closes)."""
        for usb_id in list(self.by_id):
            self.stop(usb_id)


# ---- the words of the popovers ----


def usb_title(device, feeds=None):
    """One attached device (an `io usb list` row) as a line: what it is and how it is served."""
    kind = device.get("kind", "redir")
    owned = feeds.owned(device["id"]) if feeds else None
    if owned:
        what = owned.label
    elif kind == "gamepad":
        what = "Virtual gamepad"
    elif kind == "storage":
        what = os.path.basename(device.get("image") or "") or "USB stick"
        what += " (read-only)" if device.get("readonly") else ""
    else:
        what = "USB device"
    return f"{what}", ("" if device.get("attached") else "not seen by the guest yet")


def host_device_label(device):
    """A device of this machine (usb.host_devices) for the menu: 'Product (vid:pid)'."""
    return f"{device['product'] or 'USB device'} ({device['vid']}:{device['pid']})"


def host_device_spec(device):
    """Its --device spec: BUS-DEVICE, which names exactly one device."""
    return f"{device['bus']}-{device['dev']}"


def soundbar_line(data):
    """A short state line of `io soundbar show --json`."""
    if not data.get("attached"):
        return "No sound bar plugged in"
    kind = "eARC" if data.get("link") == "earc" else "ARC"
    st = data.get("status") or {}
    line = f"{kind} sound bar on HDMI {data.get('port')}"
    if data.get("formats"):
        line += ": " + ", ".join(data["formats"])
    if st:
        line += f"; system audio {'on' if st.get('system_audio') else 'off'}"
        if st.get("volume") is not None:
            line += f", volume {st['volume']}{' (muted)' if st.get('mute') else ''}"
    return line


DELSYS = {1: "DVB-C", 2: "QAM", 3: "DVB-T", 8: "ISDB-T", 11: "8VSB", 16: "DVB-T2"}


def channel_title(channel):
    """A tuner status channel as (title, detail) lines: 'RF 7' and its services or stream."""
    detail = ", ".join(channel["services"])
    if channel.get("stream"):
        detail = f"stream {channel['stream']}" + (f": {detail}" if detail else "")
    mhz = channel["center_hz"] / 1e6
    return (
        f"RF {channel['channel']}",
        f"{mhz:.2f} MHz {DELSYS.get(channel['delsys'], '')}".strip()
        + (f" · {detail}" if detail else ""),
    )


def lineup_line(status):
    """Which lineup the VM's antenna carries."""
    which = "the VM's own" if status.get("lineup") == "own" else "the built-in"
    return f"{which} {str(status.get('broadcast') or '').upper()} lineup".replace("  ", " ")


def tuned_line(status):
    """What the set is tuned to, from `io tuner list --json`."""
    tuned = status.get("tuned_hz")
    if not status.get("connected"):
        return "The tuner is not connected (the VM is starting)"
    if not tuned:
        return "Tuned to nothing yet"
    on = [c for c in status["channels"] if abs(c["center_hz"] - tuned) < 1e5]
    where = f"RF {on[0]['channel']}, " if on else ""
    return f"Tuned to {where}{tuned / 1e6:.3f} MHz"


def mapped_channels(status):
    return [c["channel"] for c in status["channels"] if c["mapped"]]
