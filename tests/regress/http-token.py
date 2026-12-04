#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The TV suite's test server (scripts/regress --tv: the network step's token, the web step's
page beacons), run in the VM's own network namespace (`host/scripts/vm-launcher netns-exec`,
netns.enter_argv) on ADDRESS, the namespace's 10.0.2.254, where only that VM's guest reaches it: the
host's loopback stays out of the guest's reach. It answers GET /<token> with the token and 404
otherwise, logs each request to stdout with the source address it sees (the guest's own, 10.0.2.15:
nothing translates on the way), and ends after SECONDS (it never outlives the step). It also answers
GET /<token>/go/<N> with a 1x1 picture while the number in PORTFILE.go (written by the step) is N or
more, and 404 before: the web page's go between its cases, polled with an image request:

  tests/regress/http-token.py ADDRESS PORTFILE TOKEN [SECONDS]

The port is the kernel's choice (port 0), written to PORTFILE once the socket listens."""

import http.server
import os
import re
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
            print(f"REQUEST {self.client_address[0]} {fmt % args}", flush=True)

    srv = http.server.ThreadingHTTPServer((address, 0), Handler)
    tmp = portfile + ".tmp"
    with open(tmp, "w") as f:
        f.write(f"{srv.server_address[1]}\n")
    os.replace(tmp, portfile)
    threading.Timer(seconds, srv.shutdown).start()
    srv.serve_forever()
    srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
