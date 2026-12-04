# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The web UI's pages (host/web/beanjar_web/static) in headless Chromium, on a scripted
beanjar-web (tests/lib/fakeweb.py, through CDP's Fetch domain; the WebSockets and noVNC are the
page's stand-ins): the VM list, its Start and Stop calling the API, and the viewer's status,
reconnect and controls, down to the lines its sockets send."""

import fakeweb
from cdp import Response
from fakeweb import vm

# LG's IR codes (remote_layouts.NORMAL), as the remote socket's lines carry them
BACK, HOME, MENU, UP, ENTER, VOLUMEUP = 0x28, 0x7C, 0x43, 0x40, 0x44, 0x02


def text(page, selector):
    return page.js(f"document.querySelector({selector!r})?.innerText ?? null")


def cards(page):
    return page.js(
        "[...document.querySelectorAll('.vm-card')].map(c => c.querySelector('.name').textContent)"
    )


def click(page, selector):
    page.js(f"document.querySelector({selector!r}).click()")


def mouse(page, selector, release=True):
    """A real left click (pointerdown, then pointerup) at the middle of selector's element."""
    x, y = page.js(
        f"(() => {{ const r = document.querySelector({selector!r}).getBoundingClientRect();"
        " return [r.x + r.width / 2, r.y + r.height / 2]; })()"
    )
    page.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    page.cmd("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
    if release:
        page.cmd(
            "Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1
        )


def sent(page, part):
    return page.js(f"window.testSocket({part!r})?.sent ?? null")


# -- the VM list --


def test_the_list_groups_the_vms_by_host(open_page, web):
    web.rows = [
        vm("lounge", tags=["demo"]),
        vm("kitchen", "Running", vnc=True, uptime=3725, reason={"text": "a demo", "set": "x"}),
        vm("den", "Running", host="pi", viewer=True),
    ]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 3")
    sections = page.js("[...document.querySelectorAll('main section h3')].map(h => h.textContent)")
    assert sections == ["This Machine", "pi"]
    assert cards(page) == ["kitchen", "lounge", "den"]  # running first
    kitchen = ".vm-card[data-spec='local/kitchen']"
    assert text(page, kitchen + " .details") == "webOS 6 · 1:02:05 · VNC"
    assert text(page, kitchen + " .reason") == "a demo"
    assert page.js(f"document.querySelector(\"{kitchen} a.card-action\").getAttribute('href')") == (
        "/vm/local/kitchen/"
    )
    assert page.js(f'document.querySelector("{kitchen} .state-dot").className') == "state-dot ok"
    lounge = ".vm-card[data-spec='local/lounge']"
    assert text(page, lounge + " .card-actions") == "Start"
    assert text(page, lounge + " .tags") == "demo"
    assert text(page, ".vm-card[data-spec='pi/den'] .details") == "webOS 6 · GTK viewer open"
    assert page.js("document.getElementById('logout').hidden")


def test_running_first_can_be_turned_off(open_page, web):
    web.rows = [vm("a"), vm("b", "Running")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 2")
    assert cards(page) == ["b", "a"]
    click(page, "#running-first")
    assert cards(page) == ["a", "b"]
    assert page.js("localStorage.getItem('beanjar-web-running-first')") == "off"


def test_the_filter_matches_name_tag_and_host(open_page, web):
    web.rows = [vm("lounge", tags=["demo"]), vm("kitchen"), vm("den", host="pi")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 3")

    def search(words):
        page.js(
            f"(() => {{ const f = document.getElementById('filter'); f.value = {words!r};"
            " f.dispatchEvent(new Event('input')); })()"
        )
        return cards(page)

    assert search("kit") == ["kitchen"]
    assert search("demo") == ["lounge"]
    assert search("pi") == ["den"]
    assert search("this machine") == ["lounge", "kitchen"]
    assert search("garage") == []
    assert text(page, ".status-page h2") == "No Matching VMs"
    assert search("") == ["lounge", "kitchen", "den"]


def test_an_empty_list_and_one_that_fails(open_page, web):
    page = open_page("/", "document.querySelector('.status-page')")
    assert text(page, ".status-page h2") == "No Virtual Machines"
    web.list_error = "host pi: no answer"
    click(page, "#refresh")
    page.wait("document.querySelector('.status-page h2').textContent === 'Cannot List the VMs'")
    assert text(page, ".status-page p") == "beanjar list failed: host pi: no answer"
    web.list_error = None
    web.rows = [vm("tv")]
    click(page, "#refresh")
    page.wait("document.querySelectorAll('.vm-card').length === 1")


def test_log_out_shows_with_a_password(open_page, web):
    web.session = {"auth": "password"}
    page = open_page("/", "!document.getElementById('logout').hidden")
    assert page.js("document.querySelector('#logout').getAttribute('action')") == "/logout"


def test_start_posts_and_the_card_follows_the_operation(open_page, web):
    web.rows = [vm("tv")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")

    def started(_request):
        web.rows = [vm("tv", operation={"status": "pending", "action": "start", "message": ""})]
        return Response(202, {"accepted": True})

    web.answers[("POST", "/vm/local/tv/start")] = started
    click(page, ".vm-card .card-action")
    page.wait("document.querySelector('.vm-card .state-dot')?.className === 'state-dot warn'")
    assert web.asked("POST", "/vm/local/tv/start") == [None]
    assert page.js("document.querySelector('.vm-card').getAttribute('aria-label')") == (
        "tv: Starting"
    )
    assert page.js("!document.querySelector('.vm-card .card-action')")  # no Start while it starts


def test_a_start_the_server_refuses_stays_on_the_card(open_page, web):
    web.rows = [vm("tv", host="pi")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")
    web.answers[("POST", "/vm/pi/tv/start")] = Response(409, {"error": "another operation runs"})
    click(page, ".vm-card .card-action")
    page.wait("document.querySelector('.vm-card .operation.error')")
    assert text(page, ".vm-card .operation.error") == "Cannot start: another operation runs"
    assert not page.js("document.querySelector('.vm-card .card-action').disabled")


def test_a_failed_operation_is_the_cards_error(open_page, web):
    web.rows = [
        vm("tv", operation={"status": "failed", "action": "start", "message": "no firmware"})
    ]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")
    assert text(page, ".vm-card .operation.error") == "no firmware"
    assert page.js("document.querySelector('.vm-card .state-dot').className") == "state-dot bad"


def test_stop_asks_how_and_posts(open_page, web):
    web.rows = [vm("tv", "Running")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")
    click(page, ".vm-card button.destructive")
    page.wait("document.getElementById('stop-dialog')?.open")
    assert text(page, "#stop-title") == "Stop tv?"
    assert text(page, "#stop-body") == "How should the VM stop?"
    click(page, "#stop-dialog button[value=stop]")
    page.wait("!document.getElementById('stop-dialog').open")
    assert web.asked("POST", "/vm/local/tv/stop") == [None]


def test_unplug_a_vm_that_runs_for_a_reason(open_page, web):
    web.rows = [vm("tv", "Running", reason={"text": "a demo", "set": "2026-11-28T10:58:00+0000"})]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")
    click(page, ".vm-card button.destructive")
    page.wait("document.getElementById('stop-dialog')?.open")
    assert text(page, "#stop-body").startswith("It runs for: a demo (set ")
    click(page, "#stop-dialog input[value=unplug]")
    assert text(page, "#stop-dialog button[value=stop]") == "Unplug"
    click(page, "#stop-dialog button[value=stop]")
    page.wait("!document.getElementById('stop-dialog').open")
    assert [p for m, p, _b in web.requests if m == "POST"] == ["/vm/local/tv/stop?force=1&unplug=1"]


def test_a_stop_the_server_refuses_stays_in_the_dialog(open_page, web):
    web.rows = [vm("tv", "Running")]
    page = open_page("/", "document.querySelectorAll('.vm-card').length === 1")
    web.answers[("POST", "/vm/local/tv/stop")] = Response(409, {"error": "it is starting"})
    click(page, ".vm-card button.destructive")
    page.wait("document.getElementById('stop-dialog')?.open")
    click(page, "#stop-dialog button[value=stop]")
    page.wait("!document.querySelector('#stop-dialog .dialog-error').hidden")
    assert text(page, "#stop-dialog .dialog-error") == "Cannot stop tv: it is starting"
    assert page.js("document.getElementById('stop-dialog').open")


# -- the viewer --


def viewer(open_page, web, row=None, layout=None):
    """The viewer page of local/tv, its picture connected (the RFB's connect)."""
    web.rows = [row or vm("tv", "Running", vnc=True)]
    l_json = layout or fakeweb.layout_json()
    for key in l_json["keys"]:
        if key["name"] == "PAUSE":
            key["code"] = None  # a key without a code: disabled once the layout is read
    web.answers[("GET", "/vm/local/tv/layout.json")] = Response(200, l_json)
    page = open_page("/vm/local/tv/", "window.testRfbs.length === 1")
    page.wait("document.querySelector('#lite button[data-key=PAUSE]').disabled")
    return page


def test_the_viewer_connects_and_says_so(open_page, web):
    page = viewer(open_page, web)
    assert web.asked("POST", "/vm/local/tv/vnc") == [None]
    assert page.js("window.testSockets[0].url").startswith(
        "ws://beanjar.test/vm/local/tv/rfb?page="
    )
    assert text(page, "#status") == "Connecting…"
    page.js("window.testRfbs[0].connected()")
    page.wait("document.getElementById('status').hidden")
    assert page.js("window.testRfbs[0].pasted") == ["beanjar:planes?"]  # the planes asked
    assert text(page, "#title") == "tv"
    assert text(page, "#sub") == "webOS 6 · WT1H 05.06.10.01"
    assert page.js("document.title") == "tv - webOS 6 - WT1H 05.06.10.01 - Beanjar"
    assert not page.js("document.getElementById('stop-vm').hidden")


def test_the_header_keys_send_down_and_up(open_page, web):
    page = viewer(open_page, web)
    page.js("window.testRfbs[0].connected()")
    mouse(page, "button.ir[data-key=HOME]")
    page.wait(f"window.testSocket('/remote')?.sent.length === 2")
    assert page.js("window.testSocket('/remote').url") == "ws://beanjar.test/vm/local/tv/remote"
    assert sent(page, "/remote") == [f"down {HOME}", f"up {HOME}"]
    mouse(page, "button.ir[data-key=BACK]")
    mouse(page, "button.ir[data-key=MENU]")
    page.wait("window.testSocket('/remote').sent.length === 6")
    assert sent(page, "/remote")[2:] == [f"down {BACK}", f"up {BACK}", f"down {MENU}", f"up {MENU}"]


def test_a_held_key_is_up_only_when_released(open_page, web):
    page = viewer(open_page, web)
    mouse(page, "button.ir[data-key=HOME]", release=False)
    page.wait("window.testSocket('/remote')?.sent.length === 1")
    page.js("new Promise(r => setTimeout(r, 200))")
    assert sent(page, "/remote") == [f"down {HOME}"]
    x, y = page.js(
        "(() => { const r = document.querySelector('button.ir[data-key=HOME]')"
        ".getBoundingClientRect(); return [r.x + 2, r.y + 2]; })()"
    )
    page.cmd(
        "Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1
    )
    page.wait("window.testSocket('/remote').sent.length === 2")
    assert sent(page, "/remote") == [f"down {HOME}", f"up {HOME}"]


def test_a_key_by_keyboard(open_page, web):
    page = viewer(open_page, web)
    page.js("document.querySelector('button.ir[data-key=BACK]').focus()")
    page.cmd(
        "Input.dispatchKeyEvent",
        type="keyDown",
        key="Enter",
        code="Enter",
        windowsVirtualKeyCode=13,
    )
    page.cmd(
        "Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13
    )
    page.wait("window.testSocket('/remote')?.sent.length === 2")
    assert sent(page, "/remote") == [f"down {BACK}", f"up {BACK}"]


def test_the_lines_wait_for_the_socket_to_open(open_page, web):
    page = viewer(open_page, web)
    # two presses before the socket's open: queued, then sent in order
    page.js(
        "(() => { const keys = ['HOME', 'BACK'].map(k => "
        "document.querySelector(`button.ir[data-key=${k}]`));"
        " for (const k of keys) { k.focus();"
        " k.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
        " k.dispatchEvent(new KeyboardEvent('keyup', {key: 'Enter', bubbles: true})); } })()"
    )
    page.wait("window.testSocket('/remote')?.sent.length === 4")
    assert sent(page, "/remote") == [f"down {HOME}", f"up {HOME}", f"down {BACK}", f"up {BACK}"]
    assert page.js("window.testSockets.filter(s => s.url.endsWith('/remote')).length") == 1


def test_the_remote_keys_are_off_while_the_vm_is_off(open_page, web):
    web.rows = [vm("tv")]
    web.answers[("POST", "/vm/local/tv/vnc")] = Response(409, {"error": "tv is not running"})
    page = open_page("/vm/local/tv/", "document.querySelector('#status .status-actions')")
    assert text(page, "#status").startswith("tv is not running")
    assert page.js("[...document.querySelectorAll('button.ir')].every(b => b.disabled)")
    assert page.js("document.getElementById('sound').disabled")
    assert page.js("document.getElementById('stop-vm').hidden")
    labels = page.js(
        "[...document.querySelectorAll('#status .status-actions button')].map(b => b.textContent)"
    )
    assert labels == ["Start", "Reconnect"]


def test_start_from_the_off_page_then_connect(open_page, web):
    web.rows = [vm("tv")]
    web.answers[("POST", "/vm/local/tv/vnc")] = Response(409, {"error": "tv is not running"})
    page = open_page("/vm/local/tv/", "document.querySelector('#status .status-actions')")

    def started(_request):
        web.rows = [vm("tv", "Running", vnc=True)]
        web.answers.pop(("POST", "/vm/local/tv/vnc"))
        return Response(202, {"accepted": True})

    web.answers[("POST", "/vm/local/tv/start")] = started
    click(page, "#status .status-actions button.suggested")
    page.wait("window.testRfbs.length === 1")
    posts = [p for m, p, _b in web.requests if m == "POST"]
    assert posts == ["/vm/local/tv/vnc", "/vm/local/tv/start", "/vm/local/tv/vnc"]
    assert "/vm/local/tv/operation" in [p for m, p, _b in web.requests if m == "GET"]


def test_a_start_that_fails_says_why(open_page, web):
    web.rows = [vm("tv")]
    web.answers[("POST", "/vm/local/tv/vnc")] = Response(409, {"error": "tv is not running"})
    web.answers[("GET", "/vm/local/tv/operation")] = Response(
        200, {"status": "failed", "message": "the firmware is missing"}
    )
    page = open_page("/vm/local/tv/", "document.querySelector('#status .status-actions')")
    click(page, "#status .status-actions button.suggested")
    page.wait("document.getElementById('status').innerText.startsWith('Cannot start')")
    assert text(page, "#status").startswith("Cannot start tv: the firmware is missing")


def test_a_lost_connection_offers_reconnect(open_page, web):
    page = viewer(open_page, web)
    page.js("window.testRfbs[0].connected()")
    page.js("window.testRfbs[0].lost(false)")
    page.wait(
        "document.getElementById('status').innerText.startsWith('The connection to the VM was lost.')"
    )
    assert page.js("document.getElementById('status').className") == "error"
    page.wait("document.querySelector('#status .status-actions')", seconds=10)  # after 3.5 s
    labels = page.js(
        "[...document.querySelectorAll('#status .status-actions button')].map(b => b.textContent)"
    )
    assert labels == ["Reconnect"]  # still running: no Start
    click(page, "#status .status-actions button")
    page.wait("window.testRfbs.length === 2")
    assert len(web.asked("POST", "/vm/local/tv/vnc")) == 2
    assert page.js("window.testSockets.filter(s => s.url.includes('/rfb?')).length") == 2


def test_a_clean_disconnect_of_a_vm_that_stopped(open_page, web):
    page = viewer(open_page, web)
    page.js("window.testRfbs[0].connected()")
    web.rows = [vm("tv")]
    page.js("window.testRfbs[0].lost(true)")
    page.wait("document.getElementById('status').innerText.startsWith('VM tv is not running')")
    assert page.js("[...document.querySelectorAll('button.ir')].every(b => b.disabled)")


def test_vnc_refused_is_the_status_with_reconnect(open_page, web):
    web.rows = [vm("tv", "Running")]
    web.answers[("POST", "/vm/local/tv/vnc")] = Response(502, {"error": "beanjar vnc failed"})
    page = open_page("/vm/local/tv/", "document.querySelector('#status .status-actions')")
    assert text(page, "#status").startswith("beanjar vnc failed")
    assert page.js("window.testRfbs.length") == 0


def test_the_planes_are_sent_on_the_rfb_connection(open_page, web):
    page = viewer(open_page, web)
    rfb = "window.testRfbs[0]"
    page.js(f"{rfb}.connected()")
    assert page.js("[...document.querySelectorAll('input[data-plane]')].every(b => !b.disabled)")
    page.js("document.querySelector('input[data-plane=\"1\"]').click()")  # Video off
    assert page.js(f"{rfb}.pasted") == ["beanjar:planes?", "beanjar:planes=1"]
    page.js("document.querySelector('input[data-plane=\"4\"]').click()")  # and the Cursor
    assert page.js(f"{rfb}.pasted")[-1] == "beanjar:planes=5"
    # beanjar-vnc's answer, for every page: the boxes follow it
    page.js(
        f"{rfb}.dispatchEvent(new CustomEvent('clipboard', {{detail: {{text: 'beanjar:planes=2'}}}}))"
    )
    assert page.js(
        "[...document.querySelectorAll('input[data-plane]')].map(b => [b.dataset.plane, b.checked])"
    ) == [["2", False], ["1", True], ["4", True]]


def test_a_portrait_set_turns_with_its_reports(open_page, web):
    page = viewer(open_page, web, row=vm("tv", "Running", vnc=True, portrait=True))
    page.wait("!document.getElementById('rotate').hidden")
    page.wait("window.testSocket('/remote')?.readyState === 1")  # opened for its reports
    page.js("window.testSocket('/remote').serverSend('rotation 270')")
    page.wait("window.beanjarRotation === 270")
    assert page.js("document.getElementById('rotate').getAttribute('aria-pressed')") == "true"
    click(page, "#rotate")
    page.wait("window.beanjarRotation === 0")
    assert web.asked("POST", "/vm/local/tv/rotate") == ["0"]
    click(page, "#rotate")
    page.wait("window.beanjarRotation === 270")
    assert web.asked("POST", "/vm/local/tv/rotate") == ["0", "270"]


def test_a_landscape_set_has_no_rotate(open_page, web):
    page = viewer(open_page, web)
    assert page.js("document.getElementById('rotate').hidden")
    assert page.js("window.testSocket('/remote')") is None  # no socket until a key


def test_stop_from_the_viewer(open_page, web):
    page = viewer(open_page, web)
    page.js("window.testRfbs[0].connected()")
    click(page, "#stop-vm")
    page.wait("document.getElementById('stop-dialog')?.open")
    web.answers[("GET", "/vm/local/tv/operation")] = Response(
        200, {"status": "failed", "message": "webOS refused the power-off"}
    )
    click(page, "#stop-dialog button[value=stop]")
    page.wait("!document.getElementById('notice').hidden")
    assert text(page, "#notice") == "Cannot stop tv: webOS refused the power-off"
    assert web.asked("POST", "/vm/local/tv/stop") == [None]


def test_the_inspector_link_once_it_is_ready(open_page, web):
    web.answers[("GET", "/vm/local/tv/inspector.json")] = Response(
        200, {"ready": True, "url": "http://beanjar.test:8061/vm/local/tv/mitm/"}
    )
    page = viewer(open_page, web, row=vm("tv", "Running", vnc=True, mitm=True))
    page.wait("!document.getElementById('inspector').hidden")
    assert page.js("document.getElementById('inspector').href") == (
        "http://beanjar.test:8061/vm/local/tv/mitm/"
    )


def test_the_inspector_off_for_good_says_why(open_page, web):
    web.answers[("GET", "/vm/local/tv/inspector.json")] = Response(
        200, {"ready": False, "problem": "no mitmweb on PATH"}
    )
    page = viewer(open_page, web, row=vm("tv", "Running", vnc=True, mitm=True))
    page.wait("!document.getElementById('inspector-off').hidden")
    assert text(page, "#inspector-off-why") == "no mitmweb on PATH"
    assert page.js("document.getElementById('inspector').hidden")


def test_the_viewer_of_a_vm_on_another_host(open_page, web):
    web.rows = [vm("den", "Running", host="pi", vnc=True)]
    page = open_page("/vm/pi/den/", "window.testRfbs.length === 1")
    assert web.asked("POST", "/vm/pi/den/vnc") == [None]
    page.wait("document.getElementById('sub').textContent.includes('webOS')")
    assert text(page, "#sub") == "pi · webOS 6 · WT1H 05.06.10.01"
    assert page.js("document.title") == "den on pi - webOS 6 - WT1H 05.06.10.01 - Beanjar"
