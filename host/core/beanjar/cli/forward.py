# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A command for a VM of another host (HOST/NAME): the remote machine's own `beanjar ... --json`
over ssh (remote.py), its result shown here as a local command's.

Before it, the host's `beanjar --version --json` (remote.identity) is compared with this beanjar's.
A host of another cross-host protocol (compat.PROTOCOL) is refused before anything runs there
(remote.check_protocol): "HOST runs protocol N, this machine M: update HOST", with --json an error
object with a "protocol" field. Within one protocol, a host that runs another commit's code, or
whose guest payload is another commit's than its beanjar (compat.drift), is a warning on stderr,
once per command, and with --json, instead of the warning, a "drift" field in the command's object
(its result, or its error); that never stops the command."""

import json
import os
import posixpath
import shlex
import signal
import struct
import subprocess
import sys
import tempfile
import time

from ..access import remote
from ..base import RUN_DIR, Error
from ..display import framing
from .common import (
    Usage,
    emit,
    kv_lines,
    parse_size,
    progress,
    read_new_password,
    version_info,
    warn,
)
from .devices import (
    gamepad_controls,
    plug_usb,
    remote_tuner,
    soundbar_formats,
    usb_attach_usage,
    usb_detach_usage,
)
from .mitm import mitm_cleared
from .shell import remote_shell


def stream_to(host):
    """Prefixes a remote stderr line with the host's name."""
    return lambda line: print(f"{host}: {line}", file=sys.stderr, flush=True)


def host_drift(host, as_json=False):
    """compat.drift of this beanjar and host's, each item warned about on stderr (with --json,
    in the command's JSON object instead); [] when host cannot be asked."""
    from ..guestside import compat

    items = compat.drift(version_info(), remote.identity(host, remote.hosts()[host]), host)
    for item in items:
        if not as_json:
            warn(compat.drift_text(item))
    return items


def with_drift(data, drift):
    """data, a JSON object, with the drift items (unchanged when there are none)."""
    return dict(data, drift=drift) if drift and isinstance(data, dict) else data


def remote_failure(rc, err, drift=()):
    """A remote beanjar's failure (status 1, or 2 for a usage error) as our own Error, with the
    drift for --json's error object."""
    message = remote.remote_error(err) or f"beanjar exited with status {rc}"
    e = (Usage if rc == 2 else Error)(message)
    e.drift = list(drift)
    raise e


def json_with_drift(text, drift):
    """A remote beanjar's JSON text (its result on stdout, its error on stderr) with the drift
    items added to its object; anything else as it is."""
    if not drift:
        return text
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if not isinstance(data, dict):
        return text
    return json.dumps(with_drift(data, drift), indent=2 if "\n " in text else None) + "\n"


def run_remote(a, host, words, stdin=None, timeout=None):
    """Runs words on host and relays the result: stdout as it is, stderr (a prefixed line each in
    text mode, as it comes; with --json the remote's own JSON error, after it ends), its status.
    With --json the drift (a.drift, host_drift's) goes into the object it prints."""
    as_json = a.json
    drift = getattr(a, "drift", None) or []
    rc, out, err = remote.call(
        host,
        remote.hosts()[host],
        words,
        stdin=stdin,
        on_stderr=None if as_json else stream_to(host),
        timeout=timeout,
    )
    if as_json and err:
        sys.stderr.write(json_with_drift(err, drift) if rc else err)
        sys.stderr.flush()
    if as_json and rc == 0 and drift:
        out = json_with_drift(out.decode(errors="replace"), drift).encode()
    sys.stdout.flush()
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    return rc


def remote_info(a, host, name):
    from ..display import gpu

    rc, out, err = remote.call(host, remote.hosts()[host], ["show", remote.own(name), "--json"])
    if rc:
        remote_failure(rc, err, getattr(a, "drift", ()))
    data = json.loads(out)
    gpu_label = gpu.label(data["gpu"])
    data = {"host": host, **data}
    text = "\n".join(kv_lines(dict(data, gpu=gpu_label)))
    return emit(a, with_drift(data, getattr(a, "drift", None)), text)


def png_size(png):
    return struct.unpack(">II", png[16:24])


def remote_picture(a, host, name):
    """The screenshot transport, shared by screenshot and local element inference."""
    frame = getattr(a, "frame", None)
    parse_size(frame) if frame else None
    words = ["screenshot", remote.own(name), "-"] + (["--frame", frame] if frame else [])
    words += ["--last"] if getattr(a, "last", False) else []
    rc, png, err = remote.call(
        host,
        remote.hosts()[host],
        words,
        on_stderr=None if a.json else stream_to(host),
        timeout=120,
    )
    if rc:
        if not a.json:
            return rc, None  # its message was passed on
        remote_failure(rc, err, getattr(a, "drift", ()))
    return 0, png


def remote_screenshot(a, host, name):
    if a.json and a.file == "-":
        raise Usage("screenshot NAME - prints the PNG on stdout: it takes no --json")
    rc, png = remote_picture(a, host, name)
    if rc:
        return rc
    if a.file == "-":
        sys.stdout.buffer.write(png)
        sys.stdout.buffer.flush()
        return 0
    path = os.path.abspath(a.file)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise Error(f"{folder}: no such directory")
    with tempfile.TemporaryDirectory(prefix="beanjar-shot-", dir=folder) as tmp:
        part = os.path.join(tmp, "shot.png")
        with open(part, "wb") as f:
            f.write(png)
        os.replace(part, path)
    w, h = png_size(png)
    data = {"name": name, "host": host, "file": path, "width": w, "height": h, "taken_by": None}
    data |= framing.frame_geometry((w, h), framing.png_source(png))
    return emit(a, with_drift(data, getattr(a, "drift", None)), path)


def remote_password(a, host, name):
    """vnc password set NAME: the new password is read here (FILE, stdin, a prompt) and goes to the
    remote beanjar on its stdin, never in an argument."""
    password = read_new_password(a.file)
    words = ["vnc", "password", "set", remote.own(name)] + (["--json"] if a.json else [])
    return run_remote(a, host, words, stdin=(password + "\n").encode())


def remote_mic(a, host, name):
    """io mic play NAME FILE: the sound file is read here (FILE, or stdin for `-`) and goes to the
    host's `io mic play NAME -` on its stdin, over the shared ssh connection."""
    if a.file == "-":
        data = sys.stdin.buffer.read()
    else:
        path = os.path.abspath(a.file)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            raise Error(f"{a.file}: {e.strerror or e}") from None
    words = ["io", "mic", "play", remote.own(name), "-"] + (["--json"] if a.json else [])
    return run_remote(a, host, words, stdin=data)


UPLOAD_PREFIX = "usb-upload-"  # a stick's copy in the VM's run directory on the host
MAX_UPLOAD = 64 << 30  # bytes of a disk image copied to another host
UPLOAD_REPORT = 2.0  # seconds between two progress lines


class Upload:
    """A file object that tells how much of the file has been read, a line on stderr every few
    seconds."""

    def __init__(self, f, size, label, quiet, clock=time.monotonic):
        self.f, self.size, self.label, self.quiet, self.clock = f, size, label, quiet, clock
        self.sent = 0
        self.last = clock()

    def read(self, n=-1):
        piece = self.f.read(n)
        self.sent += len(piece)
        now = self.clock()
        if not self.quiet and piece and now - self.last >= UPLOAD_REPORT:
            self.last = now
            progress(f"{self.label}: {self.report()}")
        return piece

    def report(self):
        mib = 1 << 20
        return f"{self.sent // mib} of {self.size // mib} MiB sent"


def upload_name(path):
    """The copy's name in the run directory: the image's, kept to characters a shell needs no
    quoting for."""
    base = os.path.basename(path)
    return UPLOAD_PREFIX + "".join(c if c.isalnum() or c in "._-" else "_" for c in base)


def vm_run_dir(host, name):
    """The VM's run directory on host (its `show --json`'s dir, and run)."""
    info = remote.call_json(host, remote.hosts()[host], ["show", remote.own(name)])
    return posixpath.join(info["dir"], RUN_DIR)


def vm_socket_dir(host, name):
    """Where the VM's Unix sockets are on host (its `show --json`'s socket_dir)."""
    info = remote.call_json(host, remote.hosts()[host], ["show", remote.own(name)])
    return info["socket_dir"]


# the byte pipes that only copy to a beanjar-vnc socket: the verb, and what that socket is called
STREAM_SOCKETS = {
    ("vnc", "pipe"): ("rfb-local.sock", "local"),
    ("vnc", "audio-pipe"): ("audio-local.sock", "audio"),
    ("vnc", "video-pipe"): ("video-local.sock", "video"),
}


def remote_stream(host, name, socket):
    """vnc pipe, audio-pipe and video-pipe of host's VM name: this process's stdio to the
    beanjar-vnc socket over the shared ssh connection (ssh -W), with no beanjar run on the host. A
    refused open is beanjar-vnc not running there."""
    sock, what = socket
    path = posixpath.join(vm_socket_dir(host, name), sock)
    uri = remote.hosts()[host]
    p = subprocess.run(remote.stream_argv(uri, path), stderr=subprocess.PIPE, text=True)
    if remote.stream_refused(p.returncode, p.stderr):
        raise Error(
            f"beanjar-vnc is not serving {host}/{name} ({what} socket): beanjar vnc start "
            f"{host}/{name}"
        )
    if p.stderr:
        sys.stderr.write(p.stderr)
    return p.returncode


def usb_devices(host, name):
    """The VM's USB devices on host (its `io usb list --json`)."""
    data = remote.call_json(host, remote.hosts()[host], ["io", "usb", "list", remote.own(name)])
    return data.get("devices", []) if isinstance(data, dict) else []


def drop_files(host, paths):
    """Removes files on host, quietly: a copy left behind is only space."""
    if not paths:
        return
    try:
        remote.shell(
            host, remote.hosts()[host], "rm -f -- " + " ".join(map(shlex.quote, paths)), timeout=60
        )
    except Error as e:
        warn(f"{host}: could not remove {', '.join(paths)}: {e}")


def remote_usb_image(a, host, name):
    """io usb attach --image FILE HOST/NAME: FILE is a file of this machine. It is copied over the
    shared ssh connection to the VM's run directory on the host (a copy: what the guest writes
    stays there until io usb detach removes it), and that copy is attached. Copies of earlier
    sticks the VM no longer has are removed first."""
    path = os.path.abspath(a.image)
    missing = f"{path}: no such disk image (a regular file; beanjar io usb mkimage makes one)"
    if not os.path.isfile(path):
        raise Error(missing)
    try:
        f = open(path, "rb")  # noqa: SIM115
    except OSError as e:
        raise Error(f"{path}: {e.strerror or e}") from None
    with f:
        size = os.fstat(f.fileno()).st_size
        if size > MAX_UPLOAD:
            raise Error(
                f"{path}: {size / (1 << 30):.1f} GiB is too big to copy to {host} "
                f"(at most {MAX_UPLOAD >> 30} GiB)"
            )
        uri = remote.hosts()[host]
        run_dir = vm_run_dir(host, name)
        taken = {d.get("image"): d["id"] for d in usb_devices(host, name)}  # the VM runs
        dest = posixpath.join(run_dir, upload_name(path))
        if dest in taken:
            raise Error(
                f"{host}/{name}: {path} is plugged in already, as USB device {taken[dest]} "
                f"(beanjar io usb detach {host}/{name} {taken[dest]})"
            )
        listing = remote.shell(host, uri, "ls -1 -- " + shlex.quote(run_dir), timeout=60)
        stale = [
            posixpath.join(run_dir, n)
            for n in listing.decode(errors="replace").split("\n")
            if n.startswith(UPLOAD_PREFIX) and posixpath.join(run_dir, n) not in taken
        ]
        drop_files(host, stale)
        part = dest + ".part"
        quoted = shlex.quote(part), shlex.quote(dest)
        label = f"{host}/{name}"
        if not a.json:
            progress(f"{label}: copying {path} ({size // (1 << 20)} MiB) to {host}")
        source = Upload(f, size, label, a.json)
        try:
            remote.shell(
                host,
                uri,
                f"cat > {quoted[0]} && mv -f -- {quoted[0]} {quoted[1]} || "
                f"{{ rm -f -- {quoted[0]}; exit 1; }}",
                stdin=source,
            )
        except Error:
            drop_files(host, [part])
            raise
        if not a.json:
            progress(f"{label}: copied, {source.report()}")
    words = ["io", "usb", "attach", remote.own(name), "--image", dest]
    if a.readonly:
        words.append("--readonly")
    if a.id is not None:
        words += ["--id", a.id]
    if a.json:
        words.append("--json")
    rc = run_remote(a, host, words)
    if rc:
        drop_files(host, [dest])
    return rc


def uploaded_copy(host, name, id_):
    """The path on host of the copy remote_usb_image made for the VM's USB device id_, or None
    when that device is not one (or cannot be looked up: the detach goes on)."""
    try:
        for d in usb_devices(host, name):
            image = d.get("image")
            if str(d["id"]) == str(id_) and image:
                if not posixpath.basename(image).startswith(UPLOAD_PREFIX):
                    return None
                if posixpath.dirname(image) == vm_run_dir(host, name):
                    return image
    except (Error, KeyError, TypeError):
        pass
    return None


def bare_new_name(a):
    """rename's NEW: a bare name, the VM's new name on its own host (a VM never moves)."""
    if "/" in a.new:
        raise Usage(
            f"rename NAME NEW: NEW is a bare name, the VM keeps its host ({a.new!r}; to copy a VM to "
            "another host: beanjar clone)"
        )


def remote_viewer_files(host, name):
    """The pid file and log of this machine's viewer of host's VM name, in the shared connections'
    private directory (remote.control_dir's parent: $XDG_RUNTIME_DIR, else a temporary one)."""
    folder = os.path.join(os.path.dirname(remote.control_dir()), "beanjar-viewer")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    base = os.path.join(folder, f"{host}-{name}")
    return base + ".pid", base + ".log"


def remote_viewer_pid(host, name):
    """The pid of this machine's open viewer of host/name, or None."""
    from ..base import proc_alive, read_pid

    pid = read_pid(remote_viewer_files(host, name)[0])
    return pid if pid and proc_alive(pid, f"--vm {host}/{name}") else None


# the options that make beanjar-viewer run viewer-headless (host/ui/bin/beanjar-viewer), which has
# no --vm: the remote VM's pipes are set up by the GTK viewer's Python
HEADLESS_OPTIONS = (
    "--headless",
    "--replay",
    "--screenshot",
    "--screenshot-every",
    "--osd-alpha",
    "--no-osd",
    "--capture-sink",
)


def remote_viewer_open(a, host, name):
    """viewer open HOST/NAME: the viewer on this machine, for a VM that runs on host
    (docs/dev/architecture/viewer.md, "A VM on another host"): its picture, sound and input through
    that host's pipes over the shared ssh connection; it starts the host's beanjar-vnc if needed."""
    from .. import paths

    if any(w in a.args for w in HEADLESS_OPTIONS):
        raise Error(
            f"the headless viewer opens only a VM on this machine, not {host}/{name}: "
            f"run `beanjar viewer open --headless ... {name}` on {host}, "
            "or drop the headless options for the window"
        )
    pid = remote_viewer_pid(host, name)
    if pid:
        raise Error(f"a viewer is already open for {host}/{name} (pid {pid})")
    program = os.environ.get("BEANJAR_VIEWER") or paths.TREE.build("viewer", "beanjar-viewer")
    if not os.access(program, os.X_OK):
        raise Error(f"no viewer program at {program} (scripts/build.sh host)")
    pidfile, logfile = remote_viewer_files(host, name)
    with open(logfile, "ab") as log:
        p = subprocess.Popen(
            [program, "--vm", f"{host}/{name}", *a.args],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    with open(pidfile, "w") as f:
        f.write(f"{p.pid}\n")
    return emit(
        a,
        {"name": name, "host": host, "viewer": p.pid, "log": logfile},
        f"{host}/{name}: viewer pid {p.pid} (log: {logfile})",
    )


def remote_viewer_close(a, host, name, wait=8.0):
    """viewer close HOST/NAME: this machine's viewer of it ended, as a local one is (SIGTERM, which
    lets it stop the beanjar-vnc it started; SIGKILL after wait seconds)."""
    pid = remote_viewer_pid(host, name)
    if pid:
        os.kill(pid, signal.SIGTERM)
        end = time.monotonic() + wait
        while remote_viewer_pid(host, name) and time.monotonic() < end:
            time.sleep(0.1)
        if remote_viewer_pid(host, name):
            os.kill(pid, signal.SIGKILL)
    try:
        os.unlink(remote_viewer_files(host, name)[0])
    except OSError:
        pass
    return emit(
        a,
        {"name": name, "host": host, "closed": bool(pid)},
        f"{host}/{name}: " + ("viewer closed" if pid else "no viewer open"),
    )


def remote_command(a, words, host, name):
    """The command a on the VM called name on host, run there by that host's beanjar; words is
    the command line without its global options (parser.parse)."""
    kind = a.remote
    if kind == "viewer-open":
        # a configured host of this protocol, before a window is started for it
        remote.check_protocol(host, remote.hosts()[host])
        return remote_viewer_open(a, host, name)
    if kind == "viewer-close":
        return remote_viewer_close(a, host, name)
    if kind == "authkeys-add":
        raise Error(
            f"add --mine adds this machine's ~/.ssh/*.pub: run it on {host} for {name}, or add "
            f"the keys to {name}'s identity/authorized_keys there"
        )
    if kind == "keymodel-set":
        raise Error(f"key model set reads a file on this machine: run it on {host} for {name}")
    # what this machine can refuse is refused before the host is asked anything, its version included
    if kind == "usb-attach":
        usb_attach_usage(a)
    if kind == "usb-detach":
        usb_detach_usage(a)
    if kind == "gamepad":
        gamepad_controls(a)
    if kind == "soundbar-attach":
        soundbar_formats(a)
    remote.check_protocol(host, remote.hosts()[host])  # a host of another protocol: refused
    if kind == "mic-play":
        return remote_mic(a, host, name)
    if kind not in ("pipe", "mitm-connect", "mitm-clear"):
        # not for a byte stream, often a loop's step, nor the inspector, which runs here
        a.drift = host_drift(host, a.json)
    if kind == "show":
        return remote_info(a, host, name)
    if kind == "rename":
        bare_new_name(a)
    nwords = len(a.path)
    if kind == "pipe" and tuple(a.path) in STREAM_SOCKETS:
        return remote_stream(host, name, STREAM_SOCKETS[tuple(a.path)])
    if kind == "pipe":
        # a byte stream both ways (vnc pipe, remote pipe): this process's stdio, unbuffered
        return remote.attach(
            host, remote.hosts()[host], remote.rewrite(words, nwords, a.name, name)
        )
    if kind == "mitm-connect":
        from ..network import inspector

        return inspector.connect_remote(host, name)
    if kind == "mitm-clear":
        from ..network import inspector

        return mitm_cleared(a, inspector.clear_remote(host, name))
    if kind == "screenshot":
        return remote_screenshot(a, host, name)
    if kind == "usb-attach":
        if a.device or a.camera:
            a.name = name
            return plug_usb(None, a, host)
        if a.image:
            return remote_usb_image(a, host, name)
    copy = uploaded_copy(host, name, a.id) if kind == "usb-detach" else None
    if kind == "tuner":
        return remote_tuner(a, host, name)
    if kind == "shell":
        return remote_shell(a, host, name)
    if kind == "password-set":
        return remote_password(a, host, name)
    words = remote.rewrite(words, nwords, a.name, name)
    if a.json:
        # at the end, but before a `--`: what follows it is the command's own (start's kernel
        # words, beanjar-vnc's options)
        words.insert(words.index("--") if "--" in words else len(words), "--json")
    rc = run_remote(a, host, words)
    if copy and rc == 0:
        drop_files(host, [copy])
    return rc
