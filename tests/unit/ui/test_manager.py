# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The manager's window (beanjar_ui/manager/gui.py) on a scripted backend (tests/lib/fakebackend.py):
its rows and host sections, the search and filters, the Summary in each state, the actions it
offers in each state and what clicking them asks of the backend, the lines of a host that does not
answer (the protocol refusal included) and the selection kept across refreshes. On a private Xvfb
(conftest.py), the layouts compiled from host/ui/data; nothing of a library, systemd or the CLI."""

import fakebackend
import headless
import pytest
from fakebackend import FIRMWARE

FAKE_VNC = {"pid": 77, "url": "vnc://127.0.1.2:5900", "local_url": "", "password_file": "/pw"}


@pytest.fixture
def gui(app, manager_ui):
    from beanjar_ui.manager import gui as guilib

    return guilib


@pytest.fixture
def fb():
    return fakebackend.FakeBackend()


@pytest.fixture
def make(gui, app, fb):
    """make(): the window over fb, shown and its first answers in."""
    made = []

    def build(backend=None):
        m = gui.Manager(app, backend=backend or fb, open_folders=False)
        m.win.present()
        made.append(m)
        headless.drain()
        return m

    yield build
    for m in made:
        if m.dialog is not None and hasattr(m.dialog, "force_close"):
            m.dialog.force_close()
        m._closing(m.win)
        m.win.destroy()
    headless.drain()


def items(m):
    return [m.store.get_item(i) for i in range(m.store.get_n_items())]


def item(m, name):
    return m.item_named(name)


def shown_names(m):
    return [m.shown.get_item(i).name for i in range(m.shown.get_n_items())]


def offered(m):
    """The window's actions that are enabled now, but those always on."""
    always = {"new", "about", "quit", "show-output"}
    return {k for k, a in m.actions.items() if a.get_enabled() and k not in always}


def tile(m, key):
    t = m.summary_view.tiles[key]
    return t.title.get_text(), t.value.get_text(), t.caption.get_text().strip()


def header_text(m, name):
    row = m.find_row(name)
    label = row.get_header() if row is not None else None
    return label.get_text() if label is not None else None


def protocol_stderr(host, found, expected):
    """What the CLI prints for a host of another protocol (access/remote.py's ProtocolError)."""
    from beanjar.access import remote

    return "beanjar: " + str(remote.ProtocolError(host, found, expected))


# -- the rows and the host sections --


def test_rows_say_the_platform_firmware_memory_and_cpus(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, config={"smp": 4}, mem=3072)
    fb.add_vm("off")
    m = make()
    assert [i.name for i in items(m)] == ["off", "tv"]
    tv = item(m, "tv")
    assert tv.phase == "Running" and tv.state == "Running"
    assert tv.specs == "webOS 6 · WT1H 05.06.10.01 · 3 GiB · 4 CPUs"
    assert tv.fw == FIRMWARE
    assert item(m, "off").phase == "Off"
    row = m.find_row("tv")
    assert row.title.get_text() == "tv" and row.state.get_text() == "Running"
    assert "success" in row.dot.get_css_classes()
    assert "dimmed" in m.find_row("off").dot.get_css_classes()
    assert m.win.stack.get_visible_child_name() == "vms"


def test_an_empty_library_is_the_status_page(make):
    m = make()
    assert m.win.stack.get_visible_child_name() == "empty"
    assert offered(m) == set()
    assert m.vm_title.get_text() == "No VM selected"


def test_qmp_detail_and_viewer_on_the_row(make, fb):
    fb.add_vm("tv", state="Running", detail="paused", pid=4242, viewer_pid=4243)
    m = make()
    tv = item(m, "tv")
    assert tv.state == "Running (paused)" and tv.viewer
    assert m.find_row("tv").viewer.get_visible()


def test_host_sections_follow_this_machine(make, fb):
    fb.add_vm("tv")
    fb.add_host(
        "pi",
        rows=[
            {"name": "attic", "state": "Off"},
            {
                "name": "den",
                "state": "Running",
                "platform": "webOS 22",
                "firmware": FIRMWARE,
                "mem": 2048,
                "smp": 4,
                "uptime": 125,
                "display": "dbus",
                "pid": 99,
            },
        ],
    )
    fb.add_host("rock", rows=[])
    m = make()
    assert [i.name for i in items(m)] == ["tv", "pi/attic", "pi/den", "rock/"]
    den = item(m, "pi/den")
    assert den.host == "pi" and den.phase == "Running"
    assert den.specs == "webOS 22 · WT1H 05.06.10.01 · 2 GiB · 4 CPUs"
    assert den.activity == "· 2:05"
    assert m.find_row("pi/den").title.get_text() == "den"  # under its host's header: the name
    assert header_text(m, "tv") == "This machine"
    assert header_text(m, "pi/attic") == "pi"
    assert header_text(m, "pi/den") is None
    note = item(m, "rock/")
    assert note.kind == "note" and note.specs == "No VMs"
    assert not m.find_row("rock/").get_selectable()


def test_no_header_without_hosts(make, fb):
    fb.add_vm("tv")
    m = make()
    assert header_text(m, "tv") is None


def test_a_host_not_asked_yet_says_so(make, fb, gui):
    fb.add_vm("tv")
    m = make()
    m._hosts_known(["pi"])  # the hosts are known; pi has not answered yet
    assert item(m, "pi/").specs == "Asking…"


def test_an_unreachable_host_is_a_warning_line(make, fb):
    from beanjar_ui.manager import hosts

    fb.add_vm("tv")
    fb.add_host("pi", warning=hosts.warning_of(255, "beanjar: warning: host pi: no answer"))
    m = make()
    note = item(m, "pi/")
    assert note.kind == "note" and note.phase == "Error"
    assert note.specs == "host pi: no answer"
    row = m.find_row("pi/")
    assert row.title.get_text() == "host pi: no answer" and row.icon.get_visible()


def test_a_host_of_another_protocol_is_refused_on_its_line(make, fb):
    from beanjar_ui.manager import hosts

    fb.add_vm("tv")
    fb.add_host("pi", warning=hosts.warning_of(1, protocol_stderr("pi", 3, 4)))
    fb.add_host("rock", warning=hosts.warning_of(1, protocol_stderr("rock", 5, 4)))
    m = make()
    assert item(m, "pi/").specs == "pi runs protocol 3, this machine 4: update pi"
    assert item(m, "rock/").specs == "rock runs protocol 5, this machine 4: update this machine"
    assert item(m, "pi/").phase == "Error"
    assert m.find_row("pi/").title.get_tooltip_text() == item(m, "pi/").specs


def test_a_host_that_comes_back_gets_its_rows(make, fb):
    from beanjar_ui.manager import hosts

    fb.add_host("pi", warning=hosts.warning_of(255, "beanjar: warning: host pi: no answer"))
    m = make()
    assert [i.name for i in items(m)] == ["pi/"]
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m.poll_hosts()
    headless.drain()
    assert [i.name for i in items(m)] == ["pi/den"]


def test_the_registered_hosts_failing_to_read_leaves_no_sections(make, fb):
    from beanjar.base import Error

    fb.add_vm("tv")
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = make()
    assert len(items(m)) == 2
    fb.fail("hosts", Error("hosts.toml: does not read"))
    m.poll_hosts()
    headless.drain()
    assert [i.name for i in items(m)] == ["tv"] and m.hosts == []


def test_the_vms_running_elsewhere_are_listed_below(make, fb):
    other = fakebackend.FakeBackend(root="/other")
    other.add_vm("dev", state="Running", pid=1)
    fb.elsewhere = [
        {
            "key": "beanjar-vm-dev.service",
            "name": "dev",
            "state": "Running",
            "address": "127.0.1.9",
            "where": "/other",
            "tooltip": "dev of the library /other",
            "library": other,
        },
        {
            "key": "regress.service",
            "name": "k6lp",
            "state": "Running",
            "address": "",
            "where": "~/run",
            "tooltip": "unit regress.service",
            "library": None,
        },
    ]
    m = make()
    rows = []
    child = m.win.elsewhere_list.get_first_child()
    while child is not None:
        rows.append(child)
        child = child.get_next_sibling()
    assert [r.get_title() for r in rows] == ["dev", "k6lp"]
    assert rows[0].get_subtitle() == "Running · 127.0.1.9 · /other"
    assert hasattr(rows[0], "stop_button") and not hasattr(rows[1], "stop_button")
    assert m.win.elsewhere_group.get_visible()
    assert m.win.stack.get_visible_child_name() == "vms"  # no VMs of its own, but some elsewhere
    rows[0].stop_button.emit("clicked")
    headless.drain()
    m.dialog.submit()
    assert fb.op.args == ["stop", "dev", "--no-fallback", "--force"] and fb.op.library is other


# -- the search and the filters --


def filter_fixture(fb):
    fb.add_vm("kitchen", state="Running", pid=11)
    fb.add_vm("lounge", platform="webOS 23")
    fb.add_host("pi", rows=[{"name": "den", "state": "Running", "platform": "webOS 22"}])


def search(m, text):
    m.win.search_entry.set_text(text)
    assert headless.until(lambda: m.filter.query == text, 3)


def test_search_matches_name_firmware_and_platform(make, fb):
    filter_fixture(fb)
    m = make()
    search(m, "kit")
    assert shown_names(m) == ["kitchen"]
    assert m.win.filter_summary.get_visible() and m.win.filter_summary.get_text() == "1 of 3 VMs"
    search(m, "webos 23")
    assert shown_names(m) == ["lounge"]
    search(m, "wt1h")
    assert shown_names(m) == ["kitchen", "lounge"]  # den's row has no firmware
    search(m, "")
    assert shown_names(m) == ["kitchen", "lounge", "pi/den"]
    assert not m.win.filter_summary.get_visible()


def test_nothing_matches_is_its_own_page(make, fb):
    filter_fixture(fb)
    m = make()
    search(m, "garage")
    assert m.win.list_stack.get_visible_child_name() == "nomatch"
    assert m.win.nomatch.get_description() == "No VM fits search “garage”."
    m.clear_filters()
    assert m.win.list_stack.get_visible_child_name() == "list" and len(shown_names(m)) == 3


def test_state_and_machine_filters(make, fb):
    from gi.repository import GLib

    filter_fixture(fb)
    m = make()
    m.win.lookup_action("filter-state").activate(GLib.Variant.new_string("running"))
    assert shown_names(m) == ["kitchen", "pi/den"]
    assert "filtering" in m.win.filter_button.get_css_classes()
    m.win.lookup_action("filter-state").activate(GLib.Variant.new_string("off"))
    assert shown_names(m) == ["lounge"]
    m.win.lookup_action("filter-state").activate(GLib.Variant.new_string("all"))
    m.win.lookup_action("filter-machine").activate(GLib.Variant.new_string("pi"))
    assert shown_names(m) == ["pi/den"]
    m.win.lookup_action("filter-machine").activate(GLib.Variant.new_string("local"))
    assert shown_names(m) == ["kitchen", "lounge"]
    m.win.lookup_action("filter-state").activate(GLib.Variant.new_string("off"))
    assert shown_names(m) == ["lounge"]
    m.win.lookup_action("filter-machine").activate(GLib.Variant.new_string("pi"))
    assert m.win.list_stack.get_visible_child_name() == "nomatch"
    assert m.win.nomatch.get_description() == "No VM fits machine pi, state off."


def test_the_machine_menu_shows_once_a_host_is_registered(make, fb):
    fb.add_vm("tv")
    m = make()

    def sections(model):
        return [
            model.get_item_attribute_value(i, "label", None).get_string()
            for i in range(model.get_n_items())
        ]

    assert sections(m.win.filter_button.get_menu_model()) == ["State"]
    fb.add_host("pi", rows=[])
    m.poll_hosts()
    headless.drain()
    assert sections(m.win.filter_button.get_menu_model()) == ["Machine", "State"]


def test_a_filtered_out_host_resets_the_machine_choice(make, fb):
    from gi.repository import GLib

    filter_fixture(fb)
    m = make()
    m.win.lookup_action("filter-machine").activate(GLib.Variant.new_string("pi"))
    fb.remove_host("pi")
    m.poll_hosts()
    headless.drain()
    assert m.filter.machine == "all" and shown_names(m) == ["kitchen", "lounge"]


def test_a_selected_vm_hidden_by_a_filter_comes_back(make, fb):
    filter_fixture(fb)
    m = make()
    m.select("lounge")
    search(m, "kit")
    assert m.selected() is None and m.hidden_selection == "lounge"
    assert m.vm_title.get_text() == "No VM selected"
    search(m, "")
    assert m.selected() == "lounge"


def test_selecting_by_name_clears_a_filter_that_hides_it(make, fb):
    filter_fixture(fb)
    m = make()
    search(m, "kit")
    assert m.select("lounge")
    assert m.filter.query == "" and m.selected() == "lounge"


# -- the Summary --


def test_summary_of_a_vm_that_is_off(make, fb):
    fb.add_vm("tv", config={"smp": 4, "tags": ["living-room"]}, mem=3072, model_key=True)
    m = make()
    m.select("tv")
    assert tile(m, "state") == ("State", "Off", "")
    assert tile(m, "time") == ("Last run", "Never", "")
    assert tile(m, "cpu") == ("CPUs", "4", "")
    assert tile(m, "memory") == ("Memory", "3 GiB", "")
    text = m.summary_text()
    assert "State: Off" in text and "Model key: Installed (value not shown)" in text
    assert f"Firmware: {FIRMWARE} (in the VM's folder)" in text
    assert m.summary_view.problem is None
    assert m.summary_view.tag_names == ("living-room",)
    assert m.vm_title.get_text() == "tv"


def test_summary_of_a_running_vm(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, viewer_pid=4243, reason={"text": "a demo"})
    fb.uptimes[4242] = 3725
    fb.rss[4242] = 1536
    fb.gpu[4242] = 12.0
    fb.restart_counts["tv"] = 2
    m = make()
    m.select("tv")
    assert tile(m, "state") == ("State", "Running", "Viewer open")
    assert tile(m, "time") == ("Uptime", "1:02:05", "")
    assert tile(m, "memory") == ("Memory", "1.5 GiB", "on host · GPU 12%")
    text = m.summary_text()
    assert "State: Running, QEMU pid 4242, viewer pid 4243" in text
    assert "GPU: on (virtio) render 12%" in text
    assert m.summary_view.values.get("restarts") == "2"
    assert m.summary_view.reason.get_visible()
    assert m.summary_view.reason_text.get_text() == "a demo"


def test_the_cpu_tile_from_two_samples(make, fb, monkeypatch):
    from beanjar_ui.manager import gui as guilib

    clock = [100.0]
    monkeypatch.setattr(guilib.time, "monotonic", lambda: clock[0])
    fb.add_vm("tv", state="Running", pid=4242)
    fb.cpu[4242] = 10.0
    m = make()
    m.select("tv")
    clock[0] += 2.0
    fb.cpu[4242] = 11.0  # one CPU second in two: 50%
    m._activities()
    assert tile(m, "cpu") == ("CPU", "50%", "")
    assert item(m, "tv").activity == "· 50% CPU"


def test_summary_while_starting(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["start"].activate(None)
    assert item(m, "tv").phase == "Starting"
    assert tile(m, "state")[1] == "Starting"
    assert "warning" in m.summary_view.tiles["state"].dot.get_css_classes()


def test_summary_of_a_vm_that_does_not_read(make, fb):
    fb.add_vm("tv", broken="expected '=' at line 3")
    m = make()
    m.select("tv")
    tv = item(m, "tv")
    assert tv.phase == "Error" and tv.state == "Error: expected '=' at line 3"
    assert tv.specs == "vm.toml does not read"
    assert tile(m, "state") == ("State", "Error", "")
    assert m.summary_view.problem.kind == "broken"
    assert m.summary_view.problem.title == "expected '=' at line 3"
    assert offered(m) == {"logs", "folder", "delete"}


def test_summary_of_a_vm_whose_firmware_is_missing(make, fb):
    vm = fb.add_vm("tv", external=True)
    fb.missing_fw.add(vm.firmware_dir())
    m = make()
    m.select("tv")
    assert m.summary_view.problem.kind == "firmware"
    assert m.summary_view.problem.action == "settings"
    assert f"Firmware: /firmware/{FIRMWARE} (not found)" in m.summary_text()


def test_an_untested_firmware_says_so(make, fb):
    vm = fb.add_vm("tv", external=True)
    fb.untested.add(vm.firmware_dir())
    m = make()
    m.select("tv")
    assert "not tested yet" in m.summary_view.firmware.get_text()


def test_summary_of_a_vm_paused_by_qemu(make, fb):
    fb.add_vm("tv", state="Running", detail="paused", pid=4242)
    m = make()
    m.select("tv")
    assert m.summary_view.problem.title == "QEMU is paused"


def test_summary_of_a_vm_that_cannot_start(make, fb):
    fb.add_vm("tv")
    fb.blocked["tv"] = "Not enough memory: 512 MiB free, 2048 MiB needed. Stop another VM."
    m = make()
    m.select("tv")
    m._poll()
    headless.drain()
    fb.fire(100)  # the refresh the new admission queued
    assert not m.enabled("start")
    assert m.summary_view.problem.kind == "blocked"
    assert m.summary_view.problem.title == "Not enough memory: 512 MiB free, 2048 MiB needed"
    assert m.win.state_button.get_tooltip_text() == fb.blocked["tv"]


def test_summary_of_a_vm_of_another_host(make, fb):
    fb.add_host(
        "pi",
        rows=[{"name": "den", "state": "Off", "platform": "webOS 22", "firmware": FIRMWARE}],
    )
    fb.shows["pi/den"] = {"link": "nat", "mode": "mitm", "smp": 2, "layers": ["normal", "gl"]}
    m = make()
    m.select("pi/den")
    headless.drain()
    assert fb.called("fetch_show") == [("pi/den",)]
    assert not m.summary_view.tile_grid.get_visible() and not m.summary_view.picture.get_visible()
    assert m.summary_values["state"].startswith("Off")
    assert m.summary_view.layer_names == ("normal", "gl")
    assert not m.inspector.get_visible() and not m.vnc_panel.get_visible()


def test_the_vnc_card_while_vnc_serves(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, vnc=FAKE_VNC)
    m = make()
    m.select("tv")
    assert m.vnc_panel.get_visible()
    assert m.vnc_panel.address.get_text() == "vnc://127.0.1.2:5900"
    assert m.vnc_panel.password.get_text() == "secret"


def test_the_inspector_card_follows_the_mode(make, fb):
    fb.add_vm("tv", config={"mode": "mitm"})
    fb.add_vm("plain", config={"mode": "direct"})
    m = make()
    m.select("tv")
    assert m.inspector.get_visible()
    assert m.inspector.status.get_text() == "Starts with the VM (MITM)"
    m.select("plain")
    assert not m.inspector.get_visible()


def test_the_inspector_says_why_it_will_be_off(make, fb):
    fb.tool = fakebackend.FakeTool(
        usable=False, problem="no mitmweb on PATH: pipx install mitmproxy"
    )
    fb.add_vm("tv", config={"mode": "mitm"})
    m = make()
    m.select("tv")
    headless.drain()
    assert m.inspector.status.get_text() == "Off: mitmproxy not installed"
    assert m.inspector.problem.get_visible()


def test_the_console_tail(make, fb, tmp_path):
    log = tmp_path / "console.log"
    log.write_bytes(b"first line\r\nsecond line\n")
    fb.consoles["tv"] = str(log)
    fb.add_vm("tv", state="Running", pid=4242)
    m = make()
    m.select("tv")
    buf = m.console.get_buffer()

    def text():
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    assert text() == "first line\nsecond line\n"
    with open(log, "ab") as f:
        f.write(b"third\n")
    fb.changed(str(log))  # the monitor: one read 500 ms later, a timer of the backend
    fb.fire(500)
    assert text() == "first line\nsecond line\nthird\n"


def test_the_picture_of_a_vm_that_is_off(make, fb):
    from gi.repository import GdkPixbuf

    p = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 36)
    p.fill(0x336699FF)
    fb.picture = p.save_to_bufferv("png", [], [])[1]
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    assert headless.until(lambda: m.pictures.picture("tv")[0] == "last", 3)
    assert ("screenshot_run", ("beanjar", "screenshot", "tv", "-", "--last")) in fb.calls


# -- the actions in each state, and what they ask --


def test_actions_offered_per_state(make, fb):
    fb.add_vm("off")
    fb.add_vm("up", state="Running", pid=11)
    fb.add_vm("viewed", state="Running", pid=12, viewer_pid=13)
    fb.add_vm("starting", state="Starting", pid=14)
    fb.add_vm("headless", state="Running", pid=15, config={"display": "none"})
    m = make()
    off_actions = {
        "start",
        "start-connect",
        "start-reason",
        "wipe",
        "new-identity",
        "rename",
        "clone",
        "settings",
        "settings-page",
        "logs",
        "folder",
        "delete",
    }
    running = {"shutdown", "unplug", "logs", "folder", "screenshot"}
    m.select("off")
    assert offered(m) == off_actions
    assert m.win.state_button.get_action_name() == "win.start"
    m.select("up")
    assert offered(m) == running | {"connect"}
    assert m.win.state_button.get_action_name() == "win.connect"
    m.select("viewed")
    assert offered(m) == running | {"disconnect"}
    assert m.win.state_button.get_action_name() == "win.shutdown"
    m.select("starting")
    assert offered(m) == running - {"screenshot"} | {"connect"}
    m.select("headless")
    assert offered(m) == running
    assert "the viewer needs dbus" in m.win.state_button.get_tooltip_text()
    m.select("off")  # a remote VM's actions, then this machine's: Take Screenshot follows
    assert not m.enabled("screenshot")


def test_actions_offered_for_a_vm_of_another_host(make, fb):
    fb.add_host(
        "pi",
        rows=[
            {"name": "den", "state": "Off", "display": "dbus"},
            {"name": "attic", "state": "Running", "display": "dbus", "pid": 9},
        ],
    )
    fb.remote_viewers["pi/attic"] = 4000
    m = make()
    m.select("pi/den")
    assert offered(m) == {
        "start",
        "start-connect",
        "start-reason",
        "rename",
        "settings",
        "settings-page",
        "delete",
    }
    m.select("pi/attic")
    assert offered(m) == {"shutdown", "unplug", "disconnect", "screenshot"}
    assert item(m, "pi/attic").viewer


def test_start_runs_the_cli_and_its_end_refreshes(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["start"].activate(None)
    assert fb.op.args == ["start", "tv"] and fb.op.module == "beanjar"
    assert not m.enabled("start") and m.win.busy.get_visible()
    assert m.win.state_button.get_tooltip_text() == "Starting…"
    fb.set_state("tv", "Running", pid=4242)
    fb.op.finish(0, ["started tv"])
    assert m.messages[-1] == "tv: start done"
    assert item(m, "tv").phase == "Running" and m.enabled("connect")
    buf = m.output.get_buffer()
    out = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
    assert out == "$ beanjar start tv\nstarted tv\n[exit 0]\n"


def test_a_failed_start_is_the_summary_banner(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["start"].activate(None)
    fb.op.finish(1, ["beanjar: the firmware does not boot"])
    assert m.messages[-1] == "tv: start failed (exit 1)"
    assert m.summary_view.problem.kind == "failed"
    assert m.details.get_visible_child_name() == "output"
    m.actions["start"].activate(None)
    fb.set_state("tv", "Running", pid=4242)
    fb.op.finish(0)
    assert m.summary_view.problem is None


def test_start_with_a_reason(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["start-reason"].activate(None)
    form = m.dialog
    assert not form.get_response_enabled("ok")
    form.fields["reason"].set_text("a demo for the team")
    form.submit()
    assert fb.op.args == ["start", "tv", "--reason", "a demo for the team"]


def test_start_and_connect_opens_the_viewer_once_started(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["start-connect"].activate(None)
    fb.set_state("tv", "Running", pid=4242)
    fb.op.finish(0)
    assert fb.called("view") == [("tv",)]


def test_start_warns_when_the_inspector_will_be_off(make, fb):
    fb.tool = fakebackend.FakeTool(usable=False, problem="mitmweb 9 is too old")
    fb.add_vm("tv", config={"mode": "mitm"})
    m = make()
    m.select("tv")
    m.actions["start"].activate(None)
    assert "tv: the traffic inspector will be off: mitmweb 9 is too old" in m.messages


def test_shut_down_sends_the_power_off_signal(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, reason={"text": "a demo", "set": "today"})
    m = make()
    m.select("tv")
    m.actions["shutdown"].activate(None)
    form = m.dialog
    assert "It runs for: a demo (set today)." in form.get_body()
    assert form.fields["signal"].get_active() and form.fields["signal"].row.get_sensitive()
    form.submit()
    assert fb.op.args == ["stop", "tv", "--no-fallback", "--force"]
    assert m.win.state_button.get_tooltip_text() == "Shutting Down…"


def test_shut_down_where_the_signal_cannot_be_taken(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, refusal="the guest is not at its shell yet")
    m = make()
    m.select("tv")
    m.actions["shutdown"].activate(None)
    form = m.dialog
    assert not form.fields["signal"].row.get_sensitive()
    assert form.fields["signal"].row.get_subtitle().startswith("The guest is not at its shell yet")
    form.submit()
    assert fb.op.args == ["stop", "tv", "--force"]


def test_unplug(make, fb):
    fb.add_vm("tv", state="Running", pid=4242)
    m = make()
    m.select("tv")
    m.actions["unplug"].activate(None)
    form = m.dialog
    assert form.fields["unplug"].get_active()
    assert form.get_response_label("ok") == "_Unplug"
    form.submit()
    assert fb.op.args == ["stop", "tv", "--unplug", "--force"]


def test_a_power_off_that_timed_out_offers_to_wait_or_unplug(make, fb):
    fb.add_vm("tv", state="Running", pid=4242)
    fb.sent.add("tv")
    m = make()
    m.select("tv")
    m.actions["shutdown"].activate(None)
    m.dialog.submit()
    fb.op.finish(1)
    d = m.dialog
    assert d.get_heading() == "tv Has Not Powered Off"
    assert d.has_response("wait") and d.has_response("unplug") and not d.has_response("sync")
    d.emit("response", "unplug")
    assert fb.op.args == ["stop", "tv", "--unplug", "--force"]


def test_connect_and_disconnect(make, fb):
    fb.add_vm("tv", state="Running", pid=4242)
    m = make()
    m.select("tv")
    m.actions["connect"].activate(None)
    assert fb.called("view") == [("tv",)]
    pid = fb.machines["tv"].viewer_pid()
    assert m.messages[-1] == f"tv: viewer opened (pid {pid})"
    assert offered(m) >= {"disconnect"} and not m.enabled("connect")
    m.actions["disconnect"].activate(None)
    assert fb.op.args == ["viewer", "close", "tv"]


def test_an_error_of_the_backend_is_a_toast(make, fb):
    from beanjar.base import Error

    fb.add_vm("tv", state="Running", pid=4242)
    fb.fail("view", Error("tv: its display is not dbus"))
    m = make()
    m.select("tv")
    m.actions["connect"].activate(None)
    assert m.messages[-1] == "tv: its display is not dbus"


def test_the_picture_shows_the_open_viewer(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, viewer_pid=4243)
    fb.presentable.add(4243)
    m = make()
    m.select("tv")
    m.picture_clicked()
    assert fb.presented == [4243]
    fb.presentable.clear()
    m.picture_clicked()
    assert m.messages[-1] == "tv: the viewer is already open (pid 4243)"


def test_auto_reconnect_opens_the_viewer_again(make, fb):
    fb.add_vm("tv", state="Running", pid=4242, viewer_pid=4243)
    m = make()
    fb.set_state("tv", "Off")
    m.refresh()
    fb.set_state("tv", "Running", pid=5000)
    m.refresh()
    assert fb.called("view") == [("tv",)]
    assert "tv: viewer reconnected" in m.messages


def test_the_reconnect_option_is_saved(make, fb):
    from gi.repository import GLib

    fb.options["auto_reconnect"] = False
    m = make()
    assert not m.auto_reconnect()
    m.reconnect.change_state(GLib.Variant.new_boolean(True))
    assert fb.options["auto_reconnect"] is True


def test_wipe_keeps_the_settings_unless_asked(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["wipe"].activate(None)
    form = m.dialog
    assert form.fields["rw"].get_active()
    assert not form.fields["nvram"].get_active() and not form.fields["eeprom"].get_active()
    form.submit()
    assert fb.op.args == ["wipe", "tv", "--part", "rw"]


def test_wipe_everything(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["wipe"].activate(None)
    for part in ("nvram", "eeprom"):
        m.dialog.fields[part].set_active(True)
    m.dialog.submit()
    assert fb.op.args == ["wipe", "tv"]


def test_new_identity(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["new-identity"].activate(None)
    m.dialog.submit()
    assert fb.op.args == ["identity", "reset", "tv"]


def test_rename_a_vm_of_this_machine(make, fb):
    fb.add_vm("tv")
    m = make()
    m.select("tv")
    m.actions["rename"].activate(None)
    form = m.dialog
    assert not form.get_response_enabled("ok")  # the same name
    form.fields["name"].set_text("bad name")
    assert not form.get_response_enabled("ok")
    form.fields["name"].set_text("lounge")
    form.submit()
    assert fb.called("rename") == [("tv", "lounge")]
    assert m.selected() == "lounge" and m.messages[-1] == "tv renamed to lounge"


def test_rename_refused_is_a_toast(make, fb):
    fb.add_vm("tv")
    fb.add_vm("lounge")
    m = make()
    m.select("tv")
    m.actions["rename"].activate(None)
    m.dialog.fields["name"].set_text("lounge")
    m.dialog.submit()
    assert m.messages[-1] == "a VM named lounge exists"
    assert m.selected() == "tv"


def test_rename_a_vm_of_another_host_selects_it_after(make, fb):
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = make()
    m.select("pi/den")
    m.actions["rename"].activate(None)
    m.dialog.fields["name"].set_text("study")
    m.dialog.submit()
    assert fb.op.args[0] == "rename" and fb.op.args[-2:] == ["pi/den", "study"]
    fb.add_host("pi", rows=[{"name": "study", "state": "Off"}])
    fb.op.finish(0)
    headless.drain()
    assert m.selected() == "pi/study"
    assert "pi/den renamed to pi/study" in m.messages


def test_clone(make, fb):
    fb.add_vm("tv")
    fb.add_vm("tv-2")
    m = make()
    m.select("tv")
    m.actions["clone"].activate(None)
    form = m.dialog
    assert form.fields["name"].get_text() == "tv-3"
    form.submit()
    assert fb.op.args == ["clone", "tv", "tv-3"]
    fb.add_vm("tv-3")
    fb.op.finish(0)
    assert m.selected() == "tv-3" and m.messages[-1] == "tv cloned to tv-3"


def test_delete(make, fb):
    fb.add_vm("a")
    fb.add_vm("b")
    fb.add_vm("c")
    m = make()
    m.select("b")
    m.actions["delete"].activate(None)
    m.dialog.submit()
    assert fb.called("delete") == [("b",)]
    assert m.messages[-1] == "Deleted b"
    assert [i.name for i in items(m)] == ["a", "c"]
    assert m.selected() == "c"  # the one after it


def test_delete_a_vm_of_another_host(make, fb):
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = make()
    m.select("pi/den")
    m.actions["delete"].activate(None)
    m.dialog.submit()
    assert fb.op.args[0] == "delete" and fb.op.args[-1] == "pi/den"
    fb.op.finish(0)
    assert m.messages[-1] == "Deleted pi/den"


def test_start_a_vm_of_another_host_asks_the_hosts_again(make, fb):
    fb.add_host("pi", rows=[{"name": "den", "state": "Off", "display": "dbus"}])
    m = make()
    m.select("pi/den")
    asked = len(fb.called("fetch_host"))
    m.actions["start"].activate(None)
    assert fb.op.args[0] == "start" and fb.op.args[-1] == "pi/den"
    assert item(m, "pi/den").phase == "Starting"
    fb.add_host("pi", rows=[{"name": "den", "state": "Running", "display": "dbus", "pid": 5}])
    fb.op.finish(0)
    headless.drain()
    assert len(fb.called("fetch_host")) > asked
    assert item(m, "pi/den").phase == "Running" and m.selected() == "pi/den"


def test_screenshot(make, fb):
    fb.add_vm("tv", state="Running", pid=4242)
    m = make()
    m.select("tv")
    m.actions["screenshot"].activate(None)
    assert fb.op.args[:2] == ["screenshot", "tv"] and fb.op.args[2].endswith(".png")
    fb.op.finish(0)
    assert m.messages[-1].startswith("Screenshot saved to ")


def test_settings_saves_through_the_backend(make, fb):
    fb.add_vm("tv", config={"smp": 2})
    m = make()
    m.select("tv")
    m.actions["settings"].activate(None)
    form = m.dialog
    form.fields["smp"].set_value(6)
    form.submit()
    calls = fb.called("configure")
    assert len(calls) == 1 and calls[0][0] == "tv" and ("smp", 6) in calls[0]
    assert m.messages[-1] == "tv: settings saved"


def test_settings_of_a_vm_of_another_host(make, fb):
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    fb.configs["pi/den"] = {"mem": 2048, "smp": 2}
    m = make()
    m.select("pi/den")
    m.actions["settings"].activate(None)
    headless.drain()
    form = m.dialog
    form.fields["smp"].set_text("4")
    form.submit()
    assert fb.op.args[:2] == ["config", "set"] and "pi/den" in fb.op.args
    fb.op.finish(0)
    assert m.messages[-1] == "pi/den: settings saved"


def test_settings_of_a_host_that_does_not_answer(make, fb):
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = make()
    m.select("pi/den")
    m.actions["settings"].activate(None)
    headless.drain()
    assert m.messages[-1] == "pi/den: its settings could not be read (the host does not answer?)"


def test_new_vm_made_at_once(make, fb):
    fb.firmwares = [(FIRMWARE, "/collection/" + FIRMWARE)]
    m = make()
    m.actions["new"].activate(None)
    form = m.dialog
    assert form.sources[0] == ("WT1H 05.06.10.01", "place", "/collection/" + FIRMWARE)
    form.fields["name"].set_text("fresh")
    form.submit()
    assert [c[0] for c in fb.called("create")] == ["fresh"]
    assert m.selected() == "fresh" and "Created fresh" in m.messages


def test_new_vm_refused_stays_open(make, fb):
    fb.add_vm("tv")
    fb.firmwares = [(FIRMWARE, "/collection/" + FIRMWARE)]
    m = make()
    m.actions["new"].activate(None)
    form = m.dialog
    form.fields["name"].set_text("tv")
    form.submit()
    assert not form.closed and fb.called("create") == []


def test_new_vm_that_takes_time_runs_the_module(make, fb):
    fb.slow = True
    fb.firmwares = [(FIRMWARE, "/collection/" + FIRMWARE)]
    m = make()
    m.actions["new"].activate(None)
    form = m.dialog
    form.fields["name"].set_text("fresh")
    form.submit()
    assert fb.op.module == "beanjar.vm.create" and fb.op.args[:3] == [
        "fresh",
        "--firmware",
        "/collection/" + FIRMWARE,
    ]
    assert not m.enabled("new")
    fb.op.cancel()
    assert "Cancelled: nothing was created" in m.messages


# -- the selection across refreshes --


def test_the_selection_is_kept_across_refreshes(make, fb):
    fb.add_vm("m")
    fb.add_vm("z")
    m = make()
    m.select("z")
    fb.add_vm("a")
    m.refresh()
    assert [i.name for i in items(m)] == ["a", "m", "z"] and m.selected() == "z"
    fb.set_state("z", "Running", pid=4242)
    m.refresh()
    assert m.selected() == "z" and item(m, "z").phase == "Running"


def test_the_first_vm_is_selected_at_start(make, fb):
    fb.add_vm("b")
    fb.add_vm("a")
    m = make()
    assert m.selected() == "a"


def test_a_removed_selection_moves_to_the_next(make, fb):
    for n in ("a", "b", "c"):
        fb.add_vm(n)
    m = make()
    m.select("c")
    fb.remove_vm("c")
    m.refresh()
    assert m.selected() == "b"


def test_a_remote_selection_is_kept_when_the_hosts_answer_again(make, fb):
    fb.add_vm("tv")
    fb.add_host("pi", rows=[{"name": "den", "state": "Off"}])
    m = make()
    m.select("pi/den")
    fb.add_host("pi", rows=[{"name": "attic", "state": "Off"}, {"name": "den", "state": "Running"}])
    m.poll_hosts()
    headless.drain()
    assert m.selected() == "pi/den" and item(m, "pi/den").phase == "Running"
    m.refresh()  # this machine's refresh leaves the hosts' rows alone
    assert m.selected() == "pi/den"


def test_a_host_note_is_never_selected(make, fb):
    from beanjar_ui.manager import hosts

    fb.add_host("pi", warning=hosts.warning_of(255, "host pi: no answer"))
    m = make()
    assert m.selected() is None
    assert not m.select("pi/")


def test_the_tick_refreshes_and_polls(make, fb):
    fb.add_vm("tv")
    m = make()
    polls = len(fb.called("poll"))
    fb.set_state("tv", "Running", pid=4242)
    for _ in range(5):
        fb.fire(1000)  # the fifth tick refreshes with QMP's check
        headless.drain()
    assert item(m, "tv").phase == "Running"
    assert len(fb.called("poll")) == polls + 5


def test_a_refresh_that_fails_is_logged_not_fatal(make, fb, capsys):
    from beanjar.base import Error

    fb.add_vm("tv")
    m = make()
    fb.fail("existing_vm", Error("unused"))  # not on refresh's path: refresh still works
    fb.machines["tv"].broken = "gone"
    m.safe_refresh()
    assert item(m, "tv").phase == "Error"
    fb.machines["tv"].broken = None
    m.safe_refresh()
    assert item(m, "tv").phase == "Off"
