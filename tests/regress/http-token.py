#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The TV suite's test server (scripts/regress --tv: the network step's token, the web step's
page beacons), run as a service for the VM's guest alone (`host/scripts/vm-launcher guest-service`),
which reaches it at ADDRESS, 10.0.2.254: the host's loopback stays out of the guest's reach. In
mode=mitm's namespace it listens on ADDRESS there; on the user-mode network (BEANJAR_GUEST_SERVICES
set) on a Unix socket DIR/PORT.sock, which beanjar-slirp joins the guest's connections to
10.0.2.254:PORT to, PORT a free number of its choosing. It answers GET /<token> with the token and
404 otherwise, logs each request to stdout with the source it sees, and ends after SECONDS (it never
outlives the step). The source is the guest's own address: in the namespace the peer's (10.0.2.15:
nothing translates on the way); on the user-mode network the lease's, 10.0.2.15, once the peer's
credentials (SO_PEERCRED on Linux, LOCAL_PEERPID on macOS) show it is this VM's beanjar-slirp (BEANJAR_GUEST_SLIRP_PID), which passes
on only the lease's connections to 10.0.2.254, else "unverified". It also answers
GET /<token>/go/<N> with a 1x1 picture while the number in PORTFILE.go (written by the step) is N or
more, and 404 before: the web page's go between its cases, polled with an image request:

  tests/regress/http-token.py ADDRESS PORTFILE TOKEN [SECONDS]

The port is the kernel's choice (port 0), written to PORTFILE once the socket listens."""

import http.server
import os
import random
import re
import socket
import socketserver
import struct
import sys
import threading

GIF = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
)


def main(argv):
    address, portfile, token = argv[1], argv[2], argv[3]
    seconds = float(argv[4]) if len(argv) > 4 else 600

    class Handler(http.server.BaseHTTPRequestHandler):
        def go(self):
            """Whether the request is the go of a case the step has released."""
            m = re.fullmatch(rf"/{re.escape(token)}/go/(\d+)(?:\?.*)?", self.path)
            if not m:
                return False
            try:
                with open(portfile + ".go") as f:
                    return int(f.read().strip() or 0) >= int(m.group(1))
            except (OSError, ValueError):
                return False

        def do_GET(self):  # noqa: N802
            if self.go():
                self.send_response(200)
                self.send_header("Content-Type", "image/gif")
                self.send_header("Content-Length", str(len(GIF)))
                self.end_headers()
                self.wfile.write(GIF)
                return
            ok = self.path == "/" + token
            body = (token + "\n").encode() if ok else b"not found\n"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            if "/go/" in self.path and args[1:2] == ("404",):
                return  # the page's polling before its go
            print(f"REQUEST {self.source()} {fmt % args}", flush=True)

        def source(self):
            if isinstance(self.client_address, tuple) and self.client_address:
                return self.client_address[0]
            return guest_peer(self.connection)

    services = os.environ.get("BEANJAR_GUEST_SERVICES")
    if services:
        srv, port = unix_server(services, Handler)
    else:
        srv = http.server.ThreadingHTTPServer((address, 0), Handler)
        port = srv.server_address[1]
    tmp = portfile + ".tmp"
    with open(tmp, "w") as f:
        f.write(f"{port}\n")
    os.replace(tmp, portfile)
    threading.Timer(seconds, srv.shutdown).start()
    srv.serve_forever()
    srv.server_close()
    if services:
        os.unlink(srv.server_address)
    return 0


GUEST = "10.0.2.15"  # beanjar-slirp's lease, the only source it passes to 10.0.2.254


def guest_peer(conn):
    """GUEST when conn's peer is this VM's beanjar-slirp (BEANJAR_GUEST_SLIRP_PID), else
    "unverified"."""
    try:
        if sys.platform == "darwin":  # SOL_LOCAL, LOCAL_PEERPID (sys/un.h)
            pid = struct.unpack("i", conn.getsockopt(0, 0x002, 4))[0]
        else:  # Linux
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid = struct.unpack("3i", cred)[0]
    except (OSError, AttributeError):
        return "unverified"
    want = os.environ.get("BEANJAR_GUEST_SLIRP_PID", "")
    return GUEST if want.isdigit() and pid == int(want) else f"unverified(pid {pid})"


class UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def unix_server(services, handler):
    """A server on services/PORT.sock, PORT a number no socket there has; (server, PORT)."""
    old = os.umask(0o077)
    try:
        for _ in range(100):
            port = random.randint(20000, 60000)
            path = os.path.join(services, f"{port}.sock")
            if os.path.exists(path):
                continue
            try:
                return UnixHTTPServer(path, handler), port
            except OSError:
                continue
    finally:
        os.umask(old)
    raise SystemExit(f"http-token: no free port in {services}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
