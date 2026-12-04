# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The part of QEMU's QMP that beanjar's USB devices use (host/core/beanjar/devices/usb.py): its
peripheral, chardev and block-node state, answered as QEMU answers. UsbQmp is the state and its
answers, used by tests/fakes/qemu-system-fake on a VM's run/qmp.sock; FakeQemu serves it on a
path of its own, for the unit tests (tests/unit/manager/test_usb.py).

A chardev-add of a Unix server socket calls listen(id, path) (default: the file made, as a
socket QEMU listens on, with nobody behind it), a usb-redir device's deletion unlisten(id, path)
(default: the file removed), and qom-get attached of a usb-redir device reads attached(id) (default:
whether connect(id) was called)."""

import json
import os
import socket
import threading
import time
from pathlib import Path


def chardev_id(id_):
    return f"usb-{id_}-chr"


def device_id(id_):
    return f"usb-{id_}"


class UsbQmp:
    def __init__(self):
        self.chardevs = {"compat_monitor0": "unix:/qmp,server=on", "standby": "null"}
        self.devices = {"balloon": ("virtio-balloon-pci", None)}  # id: (driver, chardev or drive)
        self.nodes = {}  # node-name: {"file", "ro"}
        self.attached, self.fail_device_add = set(), False
        self.commands = []

    def listen(self, chardev, path):
        Path(path).touch()

    def unlisten(self, chardev, path):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

    def is_attached(self, dev):
        return dev in self.attached

    def connect(self, id_):
        """A usbredir client connected and the guest attached the device."""
        cid = chardev_id(id_)
        self.chardevs[cid] = self.chardevs[cid].removeprefix("disconnected:")
        self.attached.add(device_id(id_))

    def handles(self, ex):
        return ex in (
            "qom-list", "query-chardev", "qom-get", "chardev-add", "blockdev-add", "blockdev-del",
            "query-named-block-nodes", "device_add", "device_del", "chardev-remove",
        )  # fmt: skip

    def answer(self, cmd):
        """The reply lines to cmd: its return or error, and the events that follow it."""
        self.commands.append(cmd)
        ex, args = cmd["execute"], cmd.get("arguments", {})
        if ex == "qom-list":
            return [{"return": [{"name": "type", "type": "string"}]
                     + [{"name": k, "type": f"child<{d}>"} for k, (d, _c) in self.devices.items()]}]  # fmt: skip
        if ex == "query-chardev":
            return [{"return": [{"label": k, "filename": v, "frontend-open": False}
                                for k, v in self.chardevs.items()]}]  # fmt: skip
        if ex == "qom-get":
            dev = args["path"].rsplit("/", 1)[1]
            prop = args["property"]
            if dev not in self.devices:
                return [{"error": {"class": "DeviceNotFound", "desc": f"no {dev}"}}]
            return [
                {"return": self.is_attached(dev) if prop == "attached" else self.devices[dev][1]}
            ]
        if ex == "chardev-add":
            path = args["backend"]["data"]["addr"]["data"]["path"]
            if args["id"] in self.chardevs:
                return [{"error": {"class": "GenericError", "desc": "duplicate"}}]
            self.chardevs[args["id"]] = f"disconnected:unix:{path},server=on"
            self.listen(args["id"], path)
            return [{"return": {}}]
        if ex == "blockdev-add":
            if args["node-name"] in self.nodes:
                return [{"error": {"class": "GenericError", "desc": "duplicate node name"}}]
            self.nodes[args["node-name"]] = {
                "file": args["file"]["filename"],
                "ro": args["read-only"],
            }
            return [{"return": {}}]
        if ex == "blockdev-del":
            node = args["node-name"]
            if node not in self.nodes or any(c == node for _d, c in self.devices.values()):
                return [{"error": {"class": "GenericError", "desc": "not found or in use"}}]
            del self.nodes[node]
            return [{"return": {}}]
        if ex == "query-named-block-nodes":
            return [{"return": [{"node-name": k, **v} for k, v in self.nodes.items()]}]
        if ex == "device_add":
            link = args.get("chardev") or args.get("drive")
            if self.fail_device_add or link not in (*self.chardevs, *self.nodes):
                return [{"error": {"class": "GenericError", "desc": "no"}}]
            self.devices[args["id"]] = (args["driver"], link)
            if args["driver"] == "usb-storage":  # a stick needs no client
                self.attached.add(args["id"])
            return [{"return": {}}]
        if ex == "device_del":
            if args["id"] not in self.devices:
                return [{"error": {"class": "DeviceNotFound", "desc": f"no {args['id']}"}}]
            gone = {"event": "DEVICE_DELETED", "data": {"device": args["id"]}}
            if self.devices[args["id"]][0] == "usb-storage":
                self.devices.pop(args["id"])
                self.attached.discard(args["id"])
                return [{"return": {}}, gone]
            _d, chardev = self.devices.pop(args["id"])
            self.attached.discard(args["id"])
            path = self.chardevs.pop(chardev).split("unix:")[1].split(",")[0]
            self.unlisten(chardev, path)  # usb-redir's unrealize destroys its chardev
            return [{"return": {}}, gone]
        if ex == "chardev-remove":
            if args["id"] not in self.chardevs:
                return [{"error": {"class": "GenericError", "desc": "not found"}}]
            del self.chardevs[args["id"]]
            return [{"return": {}}]
        return [{"return": {}}]


class FakeQemu(UsbQmp):
    """UsbQmp served on path, one client at a time as QEMU's QMP; greet_delay holds the greeting
    back (another client holding QMP)."""

    def __init__(self, path, greet_delay=0.0):
        super().__init__()
        self.path, self.greet_delay = path, greet_delay
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(path)
        self.server.listen(4)
        threading.Thread(target=self.serve, daemon=True).start()

    def close(self):
        self.server.close()

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            try:
                with conn, conn.makefile("rw") as f:  # one client at a time, as QEMU
                    time.sleep(self.greet_delay)
                    f.write('{"QMP": {"version": {}, "capabilities": []}}\n')
                    f.flush()
                    for line in f:
                        for r in self.answer(json.loads(line)):
                            f.write(json.dumps(r) + "\n")
                        f.flush()
            except OSError:
                pass  # the client left
