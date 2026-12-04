# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar-web as its pages see it, scripted, for the web pages' unit tests: FakeWeb answers a
page's requests (cdp.PipeBrowser's handler) with the static files of host/web/beanjar_web/static
and the API's answers from what a test sets, and SCRIPT, run in each new document, stands in for
the WebSockets and noVNC. Nothing listens anywhere.

- FakeWeb.rows: what /api/vms answers (or list_error: its error); answers[(method, path)]: a
  Response, or a function of the request, for any other route; requests: every one asked, as
  (method, path with query, body).
- In the page: window.testSockets, each socket made, with .url, .sent (what the page sent),
  serverSend(data), serverClose(code, clean); testSocket(part) the last whose URL has part.
  window.testRfbs, each RFB made (noVNC's stand-in, on its socket), with .pasted (the clipboard
  texts sent), connected(), lost(clean).
"""

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from cdp import Response

TOP = Path(__file__).resolve().parents[2]
STATIC = TOP / "host/web/beanjar_web/static"
ORIGIN = "http://beanjar.test"

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
}
ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/></svg>'

# noVNC's RFB, as viewer.js uses it: an EventTarget on the page's socket
FAKE_RFB = """
export default class RFB extends EventTarget {
  constructor(target, channel, options) {
    super();
    this.target = target; this.channel = channel; this.options = options;
    this.pasted = []; this.focused = 0; this.scaleViewport = false; this.qualityLevel = 6;
    (window.testRfbs = window.testRfbs || []).push(this);
  }
  focus() { this.focused++; }
  clipboardPasteFrom(text) { this.pasted.push(text); }
  disconnect() { this.lost(true); }
  connected() { this.dispatchEvent(new CustomEvent("connect")); }
  lost(clean) { this.dispatchEvent(new CustomEvent("disconnect", { detail: { clean } })); }
}
"""

# the WebSocket a page makes: opens at once, records what is sent, the test plays the server
SCRIPT = """
(() => {
  window.testSockets = [];
  class FakeSocket extends EventTarget {
    constructor(url, protocols) {
      super();
      this.url = String(url); this.protocols = protocols; this.sent = [];
      this.readyState = 0; this.binaryType = "blob"; this.bufferedAmount = 0;
      this.onopen = this.onmessage = this.onclose = this.onerror = null;
      window.testSockets.push(this);
      setTimeout(() => {
        if (this.readyState !== 0) return;
        this.readyState = 1;
        this._fire(new Event("open"));
      }, 0);
    }
    _fire(e) { this.dispatchEvent(e); const h = this["on" + e.type]; if (h) h.call(this, e); }
    send(data) {
      if (this.readyState !== 1) throw new DOMException("not open", "InvalidStateError");
      this.sent.push(typeof data === "string" ? data : `<${data.byteLength ?? data.size} bytes>`);
    }
    close(code = 1000, reason = "") { this.serverClose(code, true, reason); }
    serverSend(data) { this._fire(new MessageEvent("message", { data })); }
    serverClose(code = 1006, clean = false, reason = "") {
      if (this.readyState === 3) return;
      this.readyState = 3;
      this._fire(new CloseEvent("close", { code, reason, wasClean: clean }));
    }
  }
  for (const [k, v] of Object.entries({ CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 })) {
    FakeSocket[k] = v; FakeSocket.prototype[k] = v;
  }
  window.WebSocket = FakeSocket;
  window.testSocket = (part) => [...window.testSockets].reverse().find((s) => s.url.includes(part));
  window.testRfbs = [];
})();
"""


def vm(name, state="Off", host=None, **kw):
    """A row of /api/vms."""
    row = {
        "name": name,
        "state": state,
        "display": "dbus",
        "platform": "webOS 6",
        "firmware": "05.06.10.01-HE_DTV_WT1H_AFAAABAA",
        "mem": 2048,
        "smp": 2,
    }
    if host:
        row["host"] = host
    row.update(kw)
    return row


def layout_json():
    """The normal remote's layout.json, as `beanjar remote layout --json` gives it."""
    from beanjar.devices import remote_layouts

    return remote_layouts.as_json(remote_layouts.NORMAL)


class FakeWeb:
    def __init__(self):
        self.rows = []
        self.list_error = None
        self.session = {"auth": "none"}
        self.answers = {}
        self.requests = []

    def asked(self, method, path):
        """The bodies of the requests of method to path (its query included, if path has one)."""
        return [
            b
            for m, p, b in self.requests
            if m == method and (p == path or ("?" not in path and p.split("?")[0] == path))
        ]

    def __call__(self, request):
        url = urlsplit(request["url"])
        path = unquote(url.path)
        full = path + (f"?{url.query}" if url.query else "")
        method = request["method"]
        self.requests.append((method, full, request.get("postData")))
        answer = self.answers.get((method, path))
        if answer is not None:
            return answer(request) if callable(answer) else answer
        if method == "GET":
            r = self.get(path, url.query)
            if r is not None:
                return r
        if method == "POST":
            if path.endswith(("/start", "/stop")):
                return Response(202, {"accepted": True})
            if path.endswith("/vnc"):
                return Response(200, {"pid": 1})
            if path.endswith("/rotate"):
                return Response(200, {"rotation": int(request.get("postData") or 0)})
        return Response(404, {"error": f"no {method} {path}"})

    def get(self, path, query):
        if path in ("/", "/index.html"):
            return self.static("index.html")
        if path.startswith("/vm/") and path.endswith("/"):
            return self.static("viewer.html")
        if path.startswith("/icons/"):
            return Response(200, ICON, content_type=TYPES[".svg"])
        if path == "/novnc/core/rfb.js":
            return Response(200, FAKE_RFB, content_type=TYPES[".js"])
        if path == "/api/session":
            return Response(200, self.session)
        if path == "/api/vms":
            if self.list_error:
                return Response(502, {"error": self.list_error})
            return Response(200, json.loads(json.dumps(self.rows)))
        if path.endswith("/layout.json"):
            return Response(200, layout_json())
        if path.endswith("/operation"):
            return Response(404, {"error": "no operation"})
        if path.endswith("/screenshot.png"):
            return Response(204)
        if path.endswith("/inspector.json"):
            return Response(200, {"ready": False})
        name = path.lstrip("/")
        if "/" not in name and (STATIC / name).is_file():
            return self.static(name)
        return None

    @staticmethod
    def static(name):
        file = STATIC / name
        return Response(200, file.read_bytes(), content_type=TYPES.get(file.suffix, "text/plain"))
