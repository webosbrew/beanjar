# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The micom's infrared receiver on the host: ir.sock, where the front ends and tests write
the remote's and the set's own key edges (include/webos-ir.h), relayed to QEMU's webos.ir port.

    python3 -m beanjar.devices.ir_relay PID LISTEN_FD QEMU_SOCK QMP_SOCK MICOM_STATUS

The micom model is in the guest (lgemu's i2c.c) and sleeps with it while the SoC is suspended
(Quick Start+, docs/dev/architecture/suspend.md): the IR pump that feeds it is frozen. A TV's micom
stays on and wakes the SoC on the remote's POWER key and on the set's own key. This is that
always-on part, for every client of ir.sock alike. With the guest in standby (poweroff.qmp_status: the
standby chardev's frontend open), a key-down of POWER (LG's custom code, 0x08) or of a local key
pulses the micom's wake line, QMP system_powerdown, instead of reaching the port; any other key-down
is dropped, as the micom ignores it; the key-up of a dropped key-down is dropped too. Records left
in the port would reach the set after the next wake: on W22O queue a POWER and a local key sent
during a suspend were handed to tvservice after the wake. Awake, every record passes unchanged.

It also powers the SoC down, as a TV's micom does in standby (PowerDown): once the guest's kernel
reports its suspend has reached s2idle (lgemu.ko holds webos.suspended open, poweroff.qmp_state),
the VM is stopped with QMP stop, and its clocks with it, so CLOCK_MONOTONIC leaves the standby out
as on a TV; the wake is system_powerdown, then cont. It looks at QMP every POLL s only while the
micom is in standby (MICOM_STATUS, the run's micom-status file, says standby=1), and stops the VM
once per time the SoC is down: not again after a wake, which the guest may take a moment to show.

The launcher listens on ir.sock (LISTEN_FD) before QEMU starts; QEMU's chardev for the port is
QEMU_SOCK (qemu_path), which takes one connection. The relay takes any number of clients at once (a
front end, the viewer or beanjar-vnc, keeps its connection while it runs, and a test's ir-key.py
comes and goes beside it) and merges their whole records onto one connection to QEMU, made with the
first client and closed when the last leaves, which the guest sees as the port's hang-up (a held key
comes up). A client that leaves with keys down gets their key-ups sent for it, as a remote's button
comes up when it is let go. It ends when PID (the launcher's, QEMU's after its exec) does.
"""

import json
import os
import select
import socket
import sys
import time

QEMU_NAME = "ir-qemu.sock"
IR_MAGIC, EXT_MAGIC, LOCAL_MAGIC = 0x49, 0x45, 0x4B  # WEBOS_IR_MAGIC, _IR_EXT_, _LOCAL_
CUSTOM_LG, POWER = 0x04, 0x08  # WEBOS_IR_CUSTOM_LG, LG's KEY_POWER
CHUNK = 4096
POLL = 0.5  # s between QMP looks while the micom is in standby


def qemu_path(ir_sock):
    """QEMU's socket for the webos.ir port, beside ir.sock."""
    return os.path.join(os.path.dirname(ir_sock), QEMU_NAME)


def say(line):
    print(f"ir_relay: {line}", flush=True)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wakes(rec):
    """Whether the micom wakes the SoC on this key: the remote's POWER, the set's own key."""
    return rec[0] == LOCAL_MAGIC or (rec[0] == IR_MAGIC and rec[2] == CUSTOM_LG and rec[3] == POWER)


class Filter:
    """One client's stream: feed() returns what passes to QEMU. standby() tells whether the guest is
    suspended, wake() pulses the wake line."""

    def __init__(self, standby, wake):
        self.standby, self.wake = standby, wake
        self.buf = b""
        self.dropped = set()  # (magic, custom, code) of key-downs dropped in standby
        self.held = set()  # (magic, custom, code) of key-downs passed, their key-ups not yet

    def feed(self, data):
        self.buf += data
        out = bytearray()
        while self.buf:
            if self.buf[0] not in (IR_MAGIC, EXT_MAGIC, LOCAL_MAGIC):
                out += self.buf[:1]  # out of step: the guest skips to the next record too
                self.buf = self.buf[1:]
                continue
            if len(self.buf) < 4:
                break
            rec, self.buf = self.buf[:4], self.buf[4:]
            out += self.record(rec)
        return bytes(out)

    def record(self, rec):
        key = (rec[0], rec[2], rec[3])
        if rec[1]:
            if not self.standby():
                self.held.add(key)
                return rec
            if wakes(rec):
                say(f"standby: key 0x{rec[3]:02x} wakes the SoC")
                self.wake()
            else:
                say(f"standby: key 0x{rec[3]:02x} dropped, as the micom ignores it")
            self.dropped.add(key)
            return b""
        if key in self.dropped:
            self.dropped.discard(key)
            return b""
        self.held.discard(key)
        return rec

    def release(self):
        """The key-ups of the keys this client left down, which pass: the client has gone."""
        out = b"".join(bytes((m, 0, c, k)) for m, c, k in sorted(self.held))
        self.held.clear()
        return out


class PowerDown:
    """The SoC powered down in standby: the VM stopped while the guest's SoC is down, continued at
    the wake (docs/dev/architecture/suspend.md). state() is poweroff.qmp_state's (run state,
    standby, suspended) or None, command(name) runs a QMP command and says whether it did,
    standby() whether the micom is in standby (micom-status), which gates the QMP looks; tick() is
    called often, and looks every POLL s."""

    def __init__(self, state, command, standby=lambda: True, clock=time.monotonic):
        self.state, self.command, self.standby, self.clock = state, command, standby, clock
        self.stopped = False  # this relay stopped the VM and has not continued it
        self.handled = False  # this time the SoC is down is done with: stopped once, or woken
        self.last = None

    def tick(self):
        now = self.clock()
        if self.last is not None and now - self.last < POLL:
            return
        self.last = now
        if not self.stopped and not self.standby():
            self.handled = False
            return
        st = self.state()
        if st is None:
            return  # QMP busy: the next look
        status, _, suspended = st
        if self.stopped:
            if status == "running":
                self.stopped = False  # continued by someone else
            return
        if not suspended:
            self.handled = False
            return
        if status == "running" and not self.handled:
            self.handled = True
            if self.command("stop"):
                self.stopped = True
                say("the SoC is down: VM stopped")

    def wake(self):
        """The micom's wake line: system_powerdown, then cont if this relay stopped the VM; the SoC
        is not stopped again until it has been up."""
        self.handled = True
        self.command("system_powerdown")
        if self.stopped and self.command("cont"):
            self.stopped = False
            say("the SoC wakes: VM continued")


def qmp_command(qmp_sock, name):
    from ..runtime import launch

    try:
        reply = launch.qmp(qmp_sock, json.dumps({"execute": name}))
    except launch.Error as e:
        say(f"QMP {name}: {e}")
        return False
    if "error" in reply:
        say(f"QMP {name}: {reply['error'].get('desc', reply['error'])}")
        return False
    return True


def power_down(qmp_sock, micom_status):
    from ..runtime import poweroff

    return PowerDown(
        lambda: poweroff.qmp_state(qmp_sock),
        lambda name: qmp_command(qmp_sock, name),
        lambda: poweroff.micom_standby(micom_status),
    )


def qmp_standby(qmp_sock):
    from ..runtime import poweroff

    return poweroff.qmp_status(qmp_sock) == "standby"


def connect(path, running):
    """A connection to QEMU's socket, waiting for QEMU to listen; None if PID ends first."""
    while running():
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(path)
            return s
        except OSError:
            s.close()
            time.sleep(0.2)
    return None


def relay(listener, qemu_sock, make_filter, running, tick=lambda: None):
    """Takes clients on listener and relays each one's records (make_filter() each: its Filter) to
    one connection to QEMU's socket, open while there are clients; until running() is false. What
    QEMU sends goes to every client. QEMU gone closes the clients, as its chardev's hang-up did."""
    clients = {}  # socket: its Filter
    q = None

    def drop(conn):
        f = clients.pop(conn)
        conn.close()
        out = f.release()
        if out and q is not None:
            try:
                q.sendall(out)
            except OSError:
                pass

    try:
        while running():
            ready = select.select([listener, *clients, *([q] if q else [])], [], [], POLL)[0]
            tick()
            if listener in ready:
                conn, _ = listener.accept()
                if q is None:
                    q = connect(qemu_sock, running)
                    if q is None:
                        conn.close()
                        return
                clients[conn] = make_filter()
            for conn in [c for c in ready if c in clients]:
                try:
                    data = conn.recv(CHUNK)
                except OSError:
                    data = b""
                if not data:
                    drop(conn)
                    continue
                out = clients[conn].feed(data)
                if out:
                    try:
                        q.sendall(out)
                    except OSError:
                        ready.append(q)  # QEMU gone: handled below
            if q is not None and q in ready:
                try:
                    data = q.recv(CHUNK)
                except OSError:
                    data = b""
                if data:
                    for conn in list(clients):
                        try:
                            conn.sendall(data)
                        except OSError:
                            drop(conn)
                else:
                    q.close()
                    q = None
                    for conn in list(clients):
                        drop(conn)
            if q is not None and not clients:
                q.close()
                q = None
    finally:
        for conn in clients:
            conn.close()
        if q is not None:
            q.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 5:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    pid, fd, qemu_sock, qmp_sock, micom_status = int(argv[0]), int(argv[1]), *argv[2:]
    listener = socket.socket(fileno=fd)
    running = lambda: alive(pid)
    down = power_down(qmp_sock, micom_status)
    relay(
        listener,
        qemu_sock,
        lambda: Filter(lambda: qmp_standby(qmp_sock), down.wake),
        running,
        down.tick,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
