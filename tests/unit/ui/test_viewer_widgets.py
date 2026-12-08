# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's widgets without its C core (beanjar_ui/viewer): the status bar with RemoteStats
lines (its fields shown and hidden, the CPU meter, memory, the greyed state), the link field's bars
for given echo timings (link.py's limits), the USB, Sound and Tuner popovers on a stand-in CLI,
the remote's keys and the header's keys sending their IR codes to a stand-in core, and the
remote's preview render. On a private Xvfb (conftest.py), the layouts from host/ui/data."""

import threading

import headless
import pytest

# LG's IR data codes (NEC custom code 0x04) of the keys every remote has, as LG documents them:
# what the panel must send, whatever the layout table says
LG_IR = {
    "POWER": 0x08,
    "HOME": 0x7C,
    "ENTER": 0x44,
    "UP": 0x40,
    "DOWN": 0x41,
    "LEFT": 0x07,
    "RIGHT": 0x06,
    "BACK": 0x28,
    "VOLUMEUP": 0x02,
    "VOLUMEDOWN": 0x03,
    "CHANNELUP": 0x00,
    "CHANNELDOWN": 0x01,
    "MUTE": 0x09,
    "1": 0x11,
    "0": 0x10,
    "RED": 0x72,
}


@pytest.fixture
def viewer(viewer_ui):
    import beanjar_ui.viewer as package

    return package


@pytest.fixture
def window(viewer_ui):
    """window(child): a shown toplevel holding child, destroyed at the end."""
    from gi.repository import Gtk

    made = []

    def show(child, w=800, h=600):
        win = Gtk.Window(default_width=w, default_height=h)
        win.set_child(child)
        win.present()
        made.append(win)
        headless.drain()
        return win

    yield show
    for win in made:
        win.destroy()
    headless.drain()


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def labels(widget):
    from gi.repository import Gtk

    return [w.get_label() for w in descendants(widget) if isinstance(w, Gtk.Label)]


def button(widget, text=None, tooltip=None):
    """The first Gtk.Button under widget with that label or tooltip."""
    from gi.repository import Gtk

    for w in descendants(widget):
        if not isinstance(w, Gtk.Button):
            continue
        if text is not None and w.get_label() == text:
            return w
        if tooltip is not None and w.get_tooltip_text() == tooltip:
            return w
    raise AssertionError(f"no button {text or tooltip!r}")


def click(widget):
    widget.emit("clicked")


def press(widget, released=True):
    """A primary click on widget through its click gestures (pressed, then released)."""
    from gi.repository import Gtk

    gestures = [c for c in list(widget.observe_controllers()) if isinstance(c, Gtk.GestureClick)]
    assert gestures, f"{widget} has no click gesture"
    for g in gestures:
        g.emit("pressed", 1, 2.0, 2.0)
    if released:
        for g in gestures:
            g.emit("released", 1, 2.0, 2.0)


# -- the status bar --


def snapshot(cpu=58.0, cores=((0, 40.0), (1, 60.0)), network=False, standby=None):
    """A status pipe line, as RemoteStats gets it: CPU busy, GPU measured, memory, disk idle,
    network unavailable (or moving)."""
    from beanjar.runtime import vmstats

    src = [vmstats.Source() for _ in vmstats.NAMES]
    c, g, m, d, n = src
    c.ok, c.moved, c.a, c.cores = True, True, cpu, tuple(cores)
    g.ok, g.moved, g.a = True, True, 12.0
    g.gpu = {
        "enabled": True,
        "available": True,
        "driver": "v3d",
        "engines": {"render": 12.0, "bin": 2.0},
        "headline": 12.0,
        "resident_memory_kib": None,
        "total_memory_kib": None,
    }
    m.ok, m.moved, m.a, m.bars = True, True, 41.0, (41.0,)
    m.memory = {
        "guest": {"used": 812 * 1024, "total": 1990 * 1024},
        "swap": {"used": 0, "total": 0},
        "host": None,
    }
    d.ok, d.moved, d.a, d.b = True, False, 0.0, 0.0
    if network:
        n.ok, n.moved, n.a, n.b = True, True, 2.5e6, 1.2e3
    else:
        n.unavailable("no guest network counters")
    return vmstats.Snapshot(src, power_state=standby)


@pytest.fixture
def remote_bar(viewer, window):
    from beanjar_ui.viewer.stats import RemoteStats
    from beanjar_ui.viewer.statusbar import StatusBar

    changes, standbys = [], []
    stats = RemoteStats(lambda: changes.append(1), standbys.append)
    bar = StatusBar(stats, link_host="pi")
    stats.on_change = lambda: (changes.append(1), bar.update())
    window(bar, 800, 40)
    return bar, stats, changes, standbys


def classes(widget):
    return set(widget.get_css_classes())


def test_a_remote_bar_has_the_link_field_alone_until_numbers_come(remote_bar):
    bar, stats, _changes, _standbys = remote_bar
    assert not any(f.get_visible() for f in bar.fields)
    assert bar.link.get_visible()
    assert classes(bar.link) == {"field", "link", "bars-0", "off"}
    assert bar.link.get_tooltip_text() == "Connection to pi: not measured yet"


def test_the_status_pipes_lines_show_the_fields(remote_bar):
    bar, stats, changes, _standbys = remote_bar
    stats.feed(snapshot())
    assert changes and all(f.get_visible() for f in bar.fields)
    cpu, gpu, memory, disk, net = bar.fields
    assert classes(cpu) == {"field", "active", "cpu"}
    assert cpu.meter is not None and cpu.meter.values == (40.0, 60.0)  # a column per vCPU
    assert cpu.get_tooltip_text() == "CPU\n58% of one host CPU\nvCPU 0: 40%\nvCPU 1: 60%"
    assert gpu.get_tooltip_text() == "GPU (v3d): 12%\nrender: 12%\nbin: 2%"
    assert classes(memory) == {"field", "active", "memory"}
    assert memory.meter.values == (41.0,)
    assert (
        memory.get_tooltip_text() == "Memory (guest)\nRAM: 812 of 1990 MiB (41%) in use\nSwap: none"
    )
    assert classes(disk) == {"field", "idle", "disk"}
    assert disk.get_tooltip_text() == "Disk\nRead 0\nWrite 0"
    assert disk.icon.get_icon_name() == "drive-harddisk-symbolic"
    assert classes(net) == {"field", "off", "net"}  # greyed: unavailable, with the reason
    assert net.get_tooltip_text() == "Network: no guest network counters"
    assert net.icon.get_icon_name() == "network-offline-symbolic"


def test_a_moving_network_and_a_cpu_without_vcpus(remote_bar):
    bar, stats, _changes, _standbys = remote_bar
    stats.feed(snapshot(cpu=7.0, cores=(), network=True))
    cpu, _gpu, _memory, _disk, net = bar.fields
    assert cpu.meter.values == (7.0,)  # the aggregate
    assert classes(net) == {"field", "active", "net"}
    assert net.icon.get_icon_name() == "network-transmit-receive-symbolic"
    assert net.get_tooltip_text() == "Network (guest)\nDownload 2.5M/s\nUpload 1.2K/s"


def test_the_pipes_end_hides_the_fields_again(remote_bar):
    bar, stats, changes, _standbys = remote_bar
    stats.feed(snapshot())
    n = len(changes)
    stats.end()
    assert len(changes) == n + 1
    assert not any(f.get_visible() for f in bar.fields) and bar.link.get_visible()
    stats.end()  # once: a second end changes nothing
    assert len(changes) == n + 1


def test_standby_is_heard_once_per_change(remote_bar):
    _bar, stats, _changes, standbys = remote_bar
    stats.feed(snapshot(standby=True))
    stats.feed(snapshot(standby=True))
    stats.feed(snapshot(standby=False))
    assert standbys == [True, False]


def test_a_bar_without_stats_is_greyed_and_says_why(viewer, window):
    from beanjar_ui.viewer.statusbar import StatusBar

    bar = StatusBar(None)
    window(bar, 800, 40)
    assert not bar.link.get_visible()
    for f, title in zip(bar.fields, ("CPU", "GPU", "Memory", "Disk", "Network")):
        assert f.get_visible() and "off" in classes(f)
        assert f.get_tooltip_text() == f"{title}: no socket directory for this bus address"


# -- the link field's bars --


def link_reading(rtts_ms, wait_ms=0, age_ms=100, pipes=2):
    """A link.Link fed one echo a second with these round trips, then its reading."""
    from beanjar_ui.viewer import link

    lk = link.Link()
    echoes = 0
    for t, rtt in enumerate([None, *rtts_ms]):
        if rtt is not None:
            echoes += 1
        lk.feed(
            float(t),
            {
                "echoes": echoes,
                "echo_us": int((rtt or 0) * 1000),
                "echo_wait_ms": wait_ms,
                "echo_age_ms": age_ms,
                "pipes_open": pipes,
                "shown": 30 * t,
                "replaced": t,
                "late": 0,
            },
        )
    return lk.reading()


def link_cases():
    from beanjar_ui.viewer import link

    good = link.GOOD_RTT_MS / 2
    fair = (link.GOOD_RTT_MS + link.FAIR_RTT_MS) / 2
    poor = link.FAIR_RTT_MS * 1.5
    return {
        "good": (link_reading([good] * 5), 3, "good"),
        "jittery": (
            link_reading([good - 10, good + 10] * 3),  # under GOOD_RTT_MS, jitter of 20 ms
            2,
            "fair",
        ),
        "fair": (link_reading([fair] * 5), 2, "fair"),
        "poor": (link_reading([poor] * 5), 1, "poor"),
        "a long stall": (
            link_reading([good] * 4 + [link.FAIR_STALL_MS + 100]),
            1,
            "poor",
        ),
        "stalled": (
            link_reading([good] * 5, wait_ms=link.STALLED_MS + 100),
            0,
            f"stalled: no answer for {(link.STALLED_MS + 100) / 1000:.1f} s",
        ),
        "no answer": (
            link_reading([good] * 5, age_ms=link.NO_DATA_MS + 500),
            0,
            f"no answer for {(link.NO_DATA_MS + 500) / 1000:.1f} s",
        ),
        "a pipe ended": (link_reading([good] * 5, pipes=1), 0, "a pipe ended"),
        "nothing yet": (link_reading([]), 0, "measuring"),
    }


@pytest.mark.parametrize(
    "case",
    ["good", "jittery", "fair", "poor", "a long stall", "stalled", "no answer", "a pipe ended"],
)
def test_the_link_field_for_echo_timings(remote_bar, case):
    bar, _stats, _changes, _standbys = remote_bar
    reading, bars, why = link_cases()[case]
    assert (reading.bars, reading.why) == (bars, why)
    bar.update_link(reading)
    assert bar.link.icon.get_icon_name() == f"beanjar-link-{bars}-symbolic"
    want = {"field", "link", f"bars-{bars}"} | ({"off"} if bars == 0 else set())
    assert classes(bar.link) == want
    tip = bar.link.get_tooltip_text().splitlines()
    assert tip[0] == f"Connection to pi: {why}"
    if reading.rtt_ms is not None:
        assert tip[1].startswith(f"Round trip {reading.rtt_ms:.0f} ms")
    assert reading.fps == 30
    assert tip[-1] == f"30 pictures/s; {reading.dropped} dropped, 0 late"


def test_the_link_field_while_measuring(remote_bar):
    bar, *_ = remote_bar
    reading, bars, why = link_cases()["nothing yet"]
    assert (reading.bars, reading.why) == (bars, why)
    bar.update_link(reading)
    assert "off" in classes(bar.link)


# -- the device popovers --


class FakeCli:
    """devices.Cli's stand-in: answers by the command's words, logs each call (from the popovers'
    worker threads)."""

    def __init__(self, answers=None, remote=False):
        self.answers = dict(answers or {})
        self.calls = []
        self.remote = remote
        self.lock = threading.Lock()

    def run(self, words, args=(), timeout=600):
        with self.lock:
            self.calls.append((tuple(words), tuple(args)))
        answer = self.answers.get(tuple(words), {})
        if isinstance(answer, Exception):
            raise answer
        return answer(args) if callable(answer) else answer

    def spawn(self, words, args=()):
        raise AssertionError("no feeds in these tests")

    def called(self, words):
        with self.lock:
            return [a for w, a in self.calls if w == tuple(words)]


class FakePane:
    def __init__(self):
        self.said = []
        self.root = None

    def say(self, text):
        self.said.append(text)

    def get_root(self):
        return self.root


@pytest.fixture
def devices_bar(viewer, window):
    """devices_bar(caps, cli): DeviceButtons on a status bar, and its pane."""
    from beanjar_ui.viewer import devices_ui
    from beanjar_ui.viewer.statusbar import StatusBar

    def build(caps, cli):
        bar = StatusBar(None)
        window(bar, 800, 40)
        pane = FakePane()
        return devices_ui.DeviceButtons(pane, bar, caps, cli=cli), bar, pane

    return build


def caps(**kw):
    from beanjar_ui.viewer import devices

    return devices.Capabilities(**kw)


def test_the_buttons_follow_the_boards_hardware(devices_bar):
    """USB and Sound (the TV's volume) on every VM; the sound bar, mic and tuner where the board
    has them."""
    buttons, bar, _pane = devices_bar(caps(usb=True), FakeCli())
    assert bar.usb_button.get_visible() and bar.sound_button.get_visible()
    assert not bar.tuner_button.get_visible()
    assert buttons.tuner is None
    assert buttons.sound.switch is None and buttons.sound.follow is not None
    buttons, bar, _pane = devices_bar(caps(usb=False), FakeCli())
    assert bar.devices_box.get_visible() and not bar.usb_button.get_visible()
    buttons, bar, _pane = devices_bar(caps(usb=False, mic=True, tuner=True), FakeCli())
    assert bar.sound_button.get_visible() and bar.tuner_button.get_visible()


def test_usb_lists_the_attached_devices_and_detaches_one(devices_bar):
    cli = FakeCli(
        {
            ("io", "usb", "list"): {
                "devices": [
                    {"id": 2, "kind": "gamepad", "attached": True},
                    {"id": 3, "kind": "storage", "image": "/x/stick.img", "readonly": True},
                ]
            }
        }
    )
    buttons, _bar, pane = devices_bar(caps(usb=True), cli)
    usb = buttons.usb
    usb.refresh()
    assert headless.until(lambda: "Virtual gamepad (USB 2)" in labels(usb.attached))
    assert "stick.img (read-only) (USB 3)" in labels(usb.attached)
    assert "not seen by the guest yet" in labels(usb.attached)
    detach = [
        w
        for w in descendants(usb.attached)
        if getattr(w, "get_tooltip_text", None) and w.get_tooltip_text() == "Detach"
    ]
    click(detach[0])
    assert headless.until(lambda: pane.said == ["USB 2 detached"])
    assert cli.called(("io", "usb", "gamepad", "detach")) == [("--id", "2")]
    click(detach[1])
    assert headless.until(lambda: len(pane.said) == 2)
    assert cli.called(("io", "usb", "detach")) == [("3",)]


def test_usb_with_nothing_attached_and_while_restarting(devices_bar):
    cli = FakeCli({("io", "usb", "list"): {"devices": []}})
    buttons, _bar, _pane = devices_bar(caps(usb=True), cli)
    buttons.usb.refresh()
    assert headless.until(lambda: labels(buttons.usb.attached) == ["No USB devices attached"])
    cli.answers[("io", "usb", "list")] = {"restarting": True}
    buttons.usb.refresh()
    assert headless.until(
        lambda: (
            labels(buttons.usb.attached) == ["The VM is restarting: its devices come back with it"]
        )
    )


def test_usb_attaches_the_virtual_gamepad(devices_bar):
    cli = FakeCli()
    buttons, bar, pane = devices_bar(caps(usb=True), cli)
    click(button(bar.usb_popover.get_child(), text="Virtual gamepad"))
    assert headless.until(lambda: pane.said == ["Virtual gamepad plugged in"])
    assert cli.called(("io", "usb", "gamepad", "attach")) == [()]


def test_usb_lists_this_machines_devices(viewer, window):
    from beanjar_ui.viewer import devices_ui
    from gi.repository import Gtk

    popover = Gtk.Popover()
    window(Gtk.MenuButton(popover=popover), 200, 40)
    found = [{"product": "Keyboard", "vid": "046d", "pid": "c31c", "bus": 1, "dev": 4}]
    usb = devices_ui.UsbPopover(FakePane(), FakeCli(), None, popover, host_devices=lambda: found)
    usb.fill_host()
    assert labels(usb.host_list) == ["Keyboard (046d:c31c)"]
    usb.host_devices = lambda: []
    usb.fill_host()
    assert labels(usb.host_list) == ["No USB devices on this machine"]

    def broken():
        raise OSError("permission denied")

    usb.host_devices = broken
    usb.fill_host()
    assert labels(usb.host_list) == [
        "Cannot read this machine's USB devices: permission denied",
        "No USB devices on this machine",
    ]


def test_a_failing_command_is_said(devices_bar):
    from beanjar_ui.viewer import devices

    cli = FakeCli({("io", "usb", "list"): devices.CliError("the VM is not running")})
    buttons, _bar, pane = devices_bar(caps(usb=True), cli)
    buttons.usb.refresh()
    assert headless.until(lambda: pane.said == ["USB list: the VM is not running"])


def test_the_sound_bar_switch(devices_bar):
    from beanjar_ui.viewer import devices

    shown = {"attached": True, "link": "earc", "port": 2, "formats": ["LPCM 2.0"]}
    cli = FakeCli(
        {
            ("io", "soundbar", "show"): shown,
            ("io", "soundbar", "detach"): {"attached": False},
            ("io", "soundbar", "attach"): shown,
        }
    )
    buttons, _bar, _pane = devices_bar(caps(usb=False, bar=True, mic=True), cli)
    sound = buttons.sound
    assert not sound.switch.get_sensitive()  # until the state is read
    sound.refresh()
    assert headless.until(lambda: sound.switch.get_sensitive())
    assert sound.switch.get_active()
    assert (
        sound.state.get_label()
        == devices.soundbar_line(shown)
        == ("eARC sound bar on HDMI 2: LPCM 2.0")
    )
    sound.switch.set_active(False)  # the user switches it off
    assert headless.until(lambda: sound.state.get_label() == "No sound bar plugged in")
    assert cli.called(("io", "soundbar", "detach")) == [()]
    assert not sound.switch.get_active()
    sound.switch.set_active(True)
    assert headless.until(lambda: cli.called(("io", "soundbar", "attach")) == [()])
    assert headless.until(lambda: sound.state.get_label().startswith("eARC"))


class VolumeCore:
    """The core's tv_volume, logged."""

    def __init__(self):
        self.modes = []

    def tv_volume(self, mode=None):
        self.modes.append(mode)
        return mode


def test_the_tv_volume_switch(devices_bar):
    """Follow the TV's volume: read from the config when the popover opens, and switched off sets
    the player's core at once, then tv_volume=ignore in the config; a refused set puts the core
    back and reads the config again."""
    from beanjar_ui.viewer import devices

    cli = FakeCli(
        {
            ("config", "show"): {"tv_volume": None},
            ("config", "set"): lambda args: {"tv_volume": args[0].split("=")[1]},
        }
    )
    buttons, _bar, pane = devices_bar(caps(usb=True), cli)
    pane.core = VolumeCore()
    sound = buttons.sound
    assert not sound.follow.get_sensitive()  # until the config is read
    sound.refresh()
    assert headless.until(lambda: sound.follow.get_sensitive())
    assert sound.follow.get_active()  # the default, follow
    sound.follow.set_active(False)
    assert pane.core.modes == ["ignore"]  # at once, before the config is written
    assert headless.until(lambda: cli.called(("config", "set")) == [("tv_volume=ignore",)])
    assert headless.until(lambda: sound.follow.get_sensitive() and not sound.follow.get_active())
    cli.answers[("config", "set")] = devices.CliError("no VM named tv")
    sound.follow.set_active(True)
    assert headless.until(lambda: pane.said == ["TV volume: no VM named tv"])
    assert pane.core.modes == ["ignore", "follow", "ignore"]
    assert headless.until(lambda: len(cli.called(("config", "show"))) == 2)


def test_the_sound_bar_switch_that_fails_reads_the_state_again(devices_bar):
    from beanjar_ui.viewer import devices

    cli = FakeCli(
        {
            ("io", "soundbar", "show"): {"attached": False},
            ("io", "soundbar", "attach"): devices.CliError("no ARC input on this board"),
        }
    )
    buttons, _bar, pane = devices_bar(caps(usb=False, bar=True), cli)
    buttons.sound.refresh()
    assert headless.until(lambda: buttons.sound.switch.get_sensitive())
    buttons.sound.switch.set_active(True)
    assert headless.until(lambda: pane.said == ["Sound bar: no ARC input on this board"])
    assert headless.until(lambda: len(cli.called(("io", "soundbar", "show"))) == 2)
    assert headless.until(lambda: not buttons.sound.switch.get_active())


def tuner_status(mapped=("7",)):
    channels = [
        {"channel": "7", "center_hz": 177_000_000, "delsys": 11, "services": ["KABC"]},
        {"channel": "9", "center_hz": 189_000_000, "delsys": 11, "services": [], "stream": "a.ts"},
    ]
    for c in channels:
        c["mapped"] = c["channel"] in mapped
    return {
        "lineup": "own",
        "broadcast": "atsc",
        "connected": True,
        "tuned_hz": 177_000_000,
        "channels": channels,
    }


def test_the_tuner_lists_the_channels_and_maps_them(devices_bar):
    status = {"now": tuner_status()}
    cli = FakeCli({("io", "tuner", "list"): lambda _a: status["now"]})
    buttons, _bar, pane = devices_bar(caps(usb=False, tuner=True), cli)
    tuner = buttons.tuner
    tuner.refresh()
    assert headless.until(lambda: tuner.status is not None)
    assert tuner.lineup.get_label() == "the VM's own ATSC lineup"
    assert tuner.tuned.get_label() == "Tuned to RF 7, 177.000 MHz"
    assert "RF 7" in labels(tuner.channels) and "177.00 MHz 8VSB · KABC" in labels(tuner.channels)
    assert "189.00 MHz 8VSB · stream a.ts" in labels(tuner.channels)
    assert tuner.map_all.get_sensitive() and tuner.unmap_all.get_sensitive()
    assert tuner.builtin.get_sensitive()  # its own lineup: back to the built-in one
    click(tuner.map_all)
    assert headless.until(lambda: cli.called(("io", "tuner", "map")) == [("9",)])
    click(tuner.unmap_all)
    assert headless.until(lambda: cli.called(("io", "tuner", "unmap")) == [("all",)])
    from gi.repository import Gtk

    status["now"] = tuner_status(mapped=())
    headless.until(lambda: len(cli.called(("io", "tuner", "list"))) == 3)  # after each change
    tuner.refresh()
    assert headless.until(lambda: tuner.status is status["now"])
    assert not tuner.unmap_all.get_sensitive()
    switches = [w for w in descendants(tuner.channels) if isinstance(w, Gtk.Switch)]
    switches[0].set_active(True)  # RF 7 on
    assert headless.until(lambda: cli.called(("io", "tuner", "map"))[-1:] == [("7",)])
    assert pane.said == []


def test_the_tuner_lineup_and_a_recording_without_its_channel(devices_bar):
    cli = FakeCli({("io", "tuner", "list"): tuner_status()})
    buttons, _bar, pane = devices_bar(caps(usb=False, tuner=True), cli)
    tuner = buttons.tuner
    click(tuner.builtin)
    assert headless.until(lambda: pane.said == ["Back to the built-in lineup"])
    assert cli.called(("io", "tuner", "lineup", "reset")) == [()]
    tuner.pick_recording()  # no RF typed
    assert pane.said[-1] == "Type the physical channel (RF) the recording goes on first"


def test_the_tuner_while_the_vm_starts(devices_bar):
    status = dict(tuner_status(), connected=False, lineup="builtin")
    cli = FakeCli({("io", "tuner", "list"): status})
    buttons, _bar, _pane = devices_bar(caps(usb=False, tuner=True), cli)
    buttons.tuner.refresh()
    assert headless.until(lambda: buttons.tuner.status is not None)
    assert buttons.tuner.tuned.get_label() == "The tuner is not connected (the VM is starting)"
    assert not buttons.tuner.builtin.get_sensitive()


# -- the remote's keys --


class FakeCore:
    """The viewer core's stand-in: what the pane and its widgets call, logged; the IR edges in ir."""

    def __init__(self):
        self.ir_sent = []
        self.local = []
        self.calls = []
        self.counters = {}

    def ir(self, code, down):
        self.ir_sent.append((code, down))

    def local_key(self, code, down):
        self.local.append((code, down))

    def counter(self, name):
        return self.counters.get(name, 0)

    def planes(self, *args):
        return 0

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name, args))
            return None

        return call


@pytest.fixture
def pane(viewer, window):
    """pane(**kwargs): a ViewerPane on a FakeCore (no stats, no bar), not shown: its TvView is
    never realized, so the core is asked nothing for the picture."""
    from beanjar_ui.viewer.pane import ViewerPane

    made = []

    def build(**kwargs):
        core = FakeCore()
        p = ViewerPane(core, None, statusbar=False, **kwargs)
        made.append(p)
        return p, core

    yield build


@pytest.mark.parametrize("name", sorted(LG_IR))
def test_a_remote_key_sends_its_ir_code(pane, window, name):
    from gi.repository import Gtk

    p, core = pane()
    box = Gtk.Box()
    p.remote.set_size_request(188, 652)
    box.append(p.remote)
    window(box, 300, 700)
    press(p.remote.key_widget(name))
    assert core.ir_sent == [(LG_IR[name], True), (LG_IR[name], False)]
    assert p.remote.presses == 1


def test_a_held_key_is_released_before_the_next(pane, window):
    from gi.repository import Gtk

    p, core = pane()
    box = Gtk.Box()
    box.append(p.remote)
    window(box, 300, 700)
    press(p.remote.key_widget("UP"), released=False)
    press(p.remote.key_widget("DOWN"))
    assert core.ir_sent == [(0x40, True), (0x40, False), (0x41, True), (0x41, False)]


def test_a_key_without_a_known_code_sends_nothing(pane, window):
    from gi.repository import Gtk

    p, core = pane()
    box = Gtk.Box()
    box.append(p.remote)
    window(box, 300, 700)
    press(p.remote.key_widget("SEARCH"))
    assert core.ir_sent == []


def test_the_service_remote_sends_its_own_codes(pane, window):
    from gi.repository import Gtk

    p, core = pane(remote_layout="service")
    box = Gtk.Box()
    box.append(p.remote)
    window(box, 300, 800)
    press(p.remote.key_widget("P_ONLY"))
    press(p.remote.key_widget("POWER"))
    assert core.ir_sent == [(0xFE, True), (0xFE, False), (0x08, True), (0x08, False)]


def test_the_header_keys_hold_while_pressed(pane, window):
    from gi.repository import Gtk

    p, core = pane()
    home, power = Gtk.Button(), Gtk.Button()
    box = Gtk.Box()
    box.append(home)
    box.append(power)
    window(box, 200, 40)
    p.attach(keys={"HOME": home, "POWER": power})
    press(home, released=False)
    assert core.ir_sent == [(0x7C, True)] and p.key_held == 0x7C
    press(power)  # the held one is released first
    assert core.ir_sent == [(0x7C, True), (0x7C, False), (0x08, True), (0x08, False)]
    assert p.key_held is None


def test_the_local_key_goes_to_the_micom(pane, window):
    from gi.repository import Gtk

    p, core = pane(local_key="onekey")
    key = Gtk.Button()
    window(key, 60, 40)
    p.attach_local_key({3: key})
    press(key)
    assert core.local == [(3, True), (3, False)] and core.ir_sent == []


@pytest.fixture
def remote_portrait(pane):
    """A pane on a portrait VM of another host (HOST/NAME), and the core it follows."""
    from beanjar_ui.viewer import devices

    p, core = pane(link_host="pi", remote_devices=("tv", devices.Capabilities()), portrait=True)
    return p, core


def test_a_remote_portrait_vm_follows_the_guests_rotation_and_can_rotate(remote_portrait):
    p, core = remote_portrait
    turned = []
    p.on_rotation = turned.append
    assert p.can_rotate()
    core.counters["remote_rotation"] = -1  # nothing said yet: landscape
    p._rotation_poll()
    assert p.rotation == 0 and p.rotate_target() == 270 and turned == []
    core.counters["remote_rotation"] = 90
    p._rotation_poll()
    assert p.rotation == 90 and p.rotate_target() == 0 and turned == [90]
    assert ("turn", (270,)) in core.calls  # the picture turned as the panel shows it
    core.counters["remote_rotation"] = 0
    p._rotation_poll()
    assert p.rotation == 0 and turned == [90, 0]


def test_a_remote_vm_that_does_not_turn_has_no_rotate(pane):
    from beanjar_ui.viewer import devices

    p, _core = pane(link_host="pi", remote_devices=("tv", devices.Capabilities()))
    assert not p.can_rotate()


def test_rotate_runs_sensor_set_rotate_for_host_slash_name(remote_portrait, monkeypatch):
    import beanjar_ui.viewer.pane as pane_module

    spawned = []

    class Launcher:
        @staticmethod
        def new(flags):
            return Launcher()

        def setenv(self, *args):
            pass

        def spawnv(self, argv):
            spawned.append(argv)
            return type("Proc", (), {"communicate_utf8_async": lambda *a: None})()

    class FakeGio:
        SubprocessLauncher = Launcher
        SubprocessFlags = pane_module.Gio.SubprocessFlags

    monkeypatch.setattr(pane_module, "Gio", FakeGio)
    p, _core = remote_portrait
    p.rotate()
    assert spawned[0][-5:] == ["sensor", "set", "rotate", "pi/tv", "270"]
    assert "--library" not in spawned[0]


def test_a_layout_of_another_firmware_is_refused(pane):
    with pytest.raises(ValueError):
        pane(remote_layout="normal", firmware_layout="netcast")


# -- the remote's preview --


def test_the_remote_preview_renders_the_panel(viewer, window, tmp_path):
    from beanjar_ui.viewer import preview
    from beanjar_ui.viewer.remote import LAYOUTS, REMOTE_W, RemotePanel
    from gi.repository import Gtk

    w, h = REMOTE_W, LAYOUTS["normal"].height
    panel = RemotePanel(send=None)
    panel.show_held("HOME")
    panel.set_size_request(w, h)
    box = Gtk.Box()
    box.append(panel)
    window(box, w, h)
    assert headless.until(lambda: panel.get_width() >= w and panel.get_height() >= h)
    out = tmp_path / "remote.ppm"
    preview.render_widget(panel, w, h, str(out))
    data = out.read_bytes()
    head = f"P6\n{w} {h}\n255\n".encode()
    assert data.startswith(head) and len(data) == len(head) + w * h * 3
    pixels = data[len(head) :]
    assert len(set(pixels[i : i + 3] for i in range(0, len(pixels), 3 * 97))) > 3  # drawn


# -- the viewer's start-up helpers (main.py) --


def test_the_titles_of_a_vm():
    from beanjar_ui.viewer import main

    info = {
        "platform": "webOS",
        "title": "webOS 4.5",
        "release": "goldilocks2",
        "board": "W19P",
        "soc": "k5lp",
        "firmware": "04.10.20.01",
    }
    assert main.titles("tv1", info) == (
        "webOS 4.5",
        "tv1 · W19P 04.10.20.01",
        "tv1 - webOS 4.5 (goldilocks2) - W19P k5lp 04.10.20.01 - Beanjar Viewer",
    )
    assert main.titles("tv1", {}) == ("tv1", None, "tv1 - Beanjar Viewer")
    assert main.titles(None, {}) == ("Beanjar Viewer", None, "Beanjar Viewer")


def test_the_sockets_and_the_vm_of_a_bus_address(tmp_path):
    from beanjar_ui.viewer import main

    run = tmp_path / "tv" / "run"
    run.mkdir(parents=True)
    assert main.socket_dir(f"unix:path={run}/dbus%2esock,guid=1") == str(run)
    assert main.socket_dir("tcp:host=x") is None
    assert main.vm_name(str(run)) is None  # no vm.toml beside run/
    (tmp_path / "tv" / "vm.toml").write_text("")
    assert main.vm_name(str(run)) == "tv"
    assert main.vm_info(str(run)) == {}
    (run / "vm-info.toml").write_text('platform = "webOS"\ntitle = "webOS 6"\n')
    assert main.vm_info(str(run)) == {"platform": "webOS", "title": "webOS 6"}
    (run / "vm-info.toml").write_text("not = toml = at all")
    assert main.vm_info(str(run)) == {}


def test_the_capture_names_and_a_remote_layout_refused():
    from beanjar_ui.viewer import main

    assert main.shot_name("out/frame.ppm", 250) == "out/frame-000250.ppm"
    assert main.shot_name("out/frame", 250) == "out/frame-000250.ppm"
    with pytest.raises(SystemExit, match="viewer: "):
        main.remote_layout("netcast", {"platform": "webOS", "title": "webOS 6"})
