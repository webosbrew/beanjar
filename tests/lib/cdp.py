# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Headless Chromium over the DevTools protocol, for the web pages' checks and tests.

- chromium(): the browser's path, None without one; FLAGS: the headless flags the checks share.
- CDP: the protocol over an aiohttp WebSocket (tests/integration/web/check-viewer.py, against a
  served beanjar-web): cmd, js and wait, async.
- PipeBrowser: the protocol over --remote-debugging-pipe (fds 3 and 4: no port at all), with
  blocking calls and a reader thread, for the unit tests (tests/unit/webui): page() opens a tab in
  a browser context of its own (its own storage), whose requests are answered by a handler
  through the Fetch domain, never by a server.
"""

import asyncio
import base64
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time

FLAGS = [
    "--headless",
    "--mute-audio",
    "--autoplay-policy=no-user-gesture-required",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--disable-background-networking",
]


def chromium():
    return shutil.which("chromium") or shutil.which("chromium-browser")


class CDP:
    def __init__(self, ws):
        self.ws, self.id = ws, 0

    async def cmd(self, method, **params):
        self.id += 1
        ident = self.id
        await self.ws.send_json({"id": ident, "method": method, "params": params})
        while True:
            msg = await asyncio.wait_for(self.ws.receive_json(), 20)
            if msg.get("id") == ident:
                assert "error" not in msg, msg
                return msg.get("result", {})

    async def js(self, expression):
        r = await self.cmd(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        assert "exceptionDetails" not in r, r
        return r["result"].get("value")

    async def wait(self, expression):
        for _ in range(150):
            try:
                if await self.js(expression):
                    return
            except AssertionError:
                pass  # the page is not there yet
            await asyncio.sleep(0.1)
        print("browser status:", await self.js("document.body.innerText"), flush=True)
        raise AssertionError(expression)


class CDPError(AssertionError):
    pass


class Response:
    """What a handler answers a request with: status, body (bytes or str; a dict or list is JSON)
    and headers."""

    def __init__(self, status=200, body=b"", headers=None, content_type=None):
        if isinstance(body, (dict, list)):
            body, content_type = json.dumps(body), content_type or "application/json"
        self.status = status
        self.body = body.encode() if isinstance(body, str) else body
        self.headers = dict(headers or {})
        if content_type:
            self.headers["Content-Type"] = content_type


class Page:
    """One tab: cmd(method, **params) in its session, js(expression), wait(expression)."""

    def __init__(self, browser, session, target, context):
        self.browser, self.session, self.target, self.context = browser, session, target, context
        self.console = []  # the page's console messages and exceptions

    def cmd(self, method, **params):
        return self.browser.cmd(method, session=self.session, **params)

    def js(self, expression):
        r = self.cmd(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        if "exceptionDetails" in r:
            raise CDPError(f"{expression}: {r['exceptionDetails']}")
        return r["result"].get("value")

    def wait(self, expression, seconds=10):
        """expression's value once it is true (an element: True), within seconds."""
        end = time.monotonic() + seconds
        last = None
        while time.monotonic() < end:
            try:  # an element found is true (by value it is {})
                last = self.js(f"(v => v instanceof Node || v)({expression})")
                if last:
                    return last
            except CDPError as e:
                last = e
            time.sleep(0.05)
        raise AssertionError(f"{expression} (last: {last!r}; console: {self.console[-5:]})")

    def navigate(self, url):
        self.cmd("Page.navigate", url=url)

    def close(self):
        try:
            self.browser.cmd("Target.closeTarget", targetId=self.target)
            self.browser.cmd("Target.disposeBrowserContext", browserContextId=self.context)
        except (CDPError, OSError):
            pass


class PipeBrowser:
    """Headless Chromium on --remote-debugging-pipe. handler(request) -> Response answers each
    request of a page (request: the Fetch domain's request dict, url, method, postData)."""

    def __init__(self, width=1100, height=800):
        exe = chromium()
        if not exe:
            raise FileNotFoundError("chromium is not installed")
        self.size = (width, height)
        self.profile = tempfile.mkdtemp(prefix="beanjar-chromium-")
        to_chrome_r, self.to_chrome = os.pipe()
        self.from_chrome, from_chrome_w = os.pipe()

        def fds():
            # the browser reads commands on fd 3 and writes its answers on fd 4
            a, b = os.dup(to_chrome_r), os.dup(from_chrome_w)
            os.dup2(a, 3)
            os.dup2(b, 4)
            os.set_inheritable(3, True)
            os.set_inheritable(4, True)

        self.proc = subprocess.Popen(
            [
                exe,
                *FLAGS,
                "--remote-debugging-pipe",
                "--user-data-dir=" + self.profile,
                "--no-first-run",
                "--no-default-browser-check",
                # nothing a page asks reaches a network: every request is the Fetch domain's
                "--host-resolver-rules=MAP * ~NOTFOUND",
                "about:blank",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=fds,
            close_fds=False,
            start_new_session=True,
        )
        os.close(to_chrome_r)
        os.close(from_chrome_w)
        self.lock = threading.Lock()
        self.id = 0
        self.waiting = {}  # id -> queue of its answer
        self.handlers = {}  # session -> request handler
        self.pages = {}  # session -> Page
        self.alive = True
        self.reader = threading.Thread(target=self._read, daemon=True, name="cdp-pipe")
        self.reader.start()
        self.cmd("Target.setDiscoverTargets", discover=False)

    # -- the pipe --
    def _send(self, msg):
        data = json.dumps(msg).encode() + b"\0"
        with self.lock:
            os.write(self.to_chrome, data)

    def _read(self):
        buf = b""
        while True:
            try:
                chunk = os.read(self.from_chrome, 1 << 16)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                try:
                    self._dispatch(json.loads(raw))
                except Exception as e:  # noqa: BLE001 - the reader must outlive a bad handler
                    print(f"cdp: {type(e).__name__}: {e}", flush=True)
        self.alive = False
        for q in list(self.waiting.values()):
            q.put({"error": {"message": "the browser closed its pipe"}})

    def _dispatch(self, msg):
        if "id" in msg:
            q = self.waiting.pop(msg["id"], None)
            if q is not None:
                q.put(msg)
            return
        method, session = msg.get("method"), msg.get("sessionId")
        params = msg.get("params", {})
        if method == "Fetch.requestPaused":
            threading.Thread(
                target=self._answer, args=(session, params), daemon=True, name="cdp-fetch"
            ).start()
        elif method in ("Runtime.consoleAPICalled", "Runtime.exceptionThrown"):
            page = self.pages.get(session)
            if page is not None:
                if method == "Runtime.consoleAPICalled":
                    text = " ".join(
                        str(a.get("value", a.get("description", ""))) for a in params["args"]
                    )
                    page.console.append(f"{params['type']}: {text}")
                else:
                    details = params["exceptionDetails"]
                    exc = details.get("exception", {}).get("description") or details.get("text")
                    page.console.append(f"exception: {exc}")

    def _answer(self, session, params):
        handler = self.handlers.get(session)
        request = dict(params["request"])
        try:
            r = handler(request) if handler else Response(404)
        except Exception as e:  # noqa: BLE001 - a broken handler is a 500 the test sees
            r = Response(500, f"{type(e).__name__}: {e}", content_type="text/plain")
        headers = [{"name": k, "value": str(v)} for k, v in r.headers.items()]
        try:
            self.cmd(
                "Fetch.fulfillRequest",
                session=session,
                requestId=params["requestId"],
                responseCode=r.status,
                responseHeaders=headers,
                body=base64.b64encode(r.body).decode(),
            )
        except CDPError:
            pass  # the page went away meanwhile

    def cmd(self, method, session=None, timeout=20, **params):
        if not self.alive:
            raise CDPError(f"{method}: the browser is gone")
        q = queue.Queue()
        with self.lock:
            self.id += 1
            ident = self.id
            self.waiting[ident] = q
        msg = {"id": ident, "method": method, "params": params}
        if session:
            msg["sessionId"] = session
        self._send(msg)
        try:
            answer = q.get(timeout=timeout)
        except queue.Empty:
            raise CDPError(f"{method}: no answer in {timeout} s") from None
        if "error" in answer:
            raise CDPError(f"{method}: {answer['error']}")
        return answer.get("result", {})

    # -- pages --
    def page(self, handler, script=""):
        """A new tab in a fresh browser context whose every request handler answers; script runs
        in each new document before the page's own."""
        context = self.cmd("Target.createBrowserContext")["browserContextId"]
        target = self.cmd("Target.createTarget", url="about:blank", browserContextId=context)[
            "targetId"
        ]
        session = self.cmd("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        page = Page(self, session, target, context)
        self.pages[session] = page
        self.handlers[session] = handler
        page.cmd("Fetch.enable", patterns=[{"urlPattern": "*", "requestStage": "Request"}])
        page.cmd("Runtime.enable")
        page.cmd("Page.enable")
        w, h = self.size
        page.cmd(
            "Emulation.setDeviceMetricsOverride",
            width=w,
            height=h,
            deviceScaleFactor=1,
            mobile=False,
        )
        if script:
            page.cmd("Page.addScriptToEvaluateOnNewDocument", source=script)
        return page

    def close(self):
        if self.alive:
            try:
                self.cmd("Browser.close", timeout=5)
            except CDPError:
                pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, 9)
            self.proc.wait()
        # its helpers (zygote, renderers) are in its process group
        try:
            os.killpg(self.proc.pid, 9)
        except ProcessLookupError:
            pass
        for fd in (self.to_chrome, self.from_chrome):
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(self.profile, ignore_errors=True)
