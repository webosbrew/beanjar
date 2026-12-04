# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's USB, Sound and Tuner buttons (ui/window.blp: three menu buttons beside the Remote
toggle) and their popovers. The buttons exist while the VM runs and only where the board has the
hardware (devices.Capabilities); every action runs `beanjar` as a subprocess on a worker thread
(devices.Cli), never on the GTK main loop, and errors go to pane.say(). A popover reads the VM's
state when it opens (and at its Refresh): nothing polls."""

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import devices  # noqa: E402

COPY_TIMEOUT = 6 * 3600  # seconds a stick's image may take to reach a VM's host


def run_async(fn, done):
    """fn() on a worker thread, then done(result, error) on the main loop."""

    def work():
        try:
            result, error = fn(), None
        except Exception as e:  # shown to the user, not raised in a thread
            result, error = None, e
        GLib.idle_add(lambda: (done(result, error), False)[1])

    threading.Thread(target=work, daemon=True).start()


def heading(text):
    label = Gtk.Label(label=text, halign=Gtk.Align.START, xalign=0)
    label.add_css_class("heading")
    return label


def note(text=""):
    label = Gtk.Label(label=text, halign=Gtk.Align.START, xalign=0, wrap=True, max_width_chars=44)
    label.add_css_class("dim-label")
    label.add_css_class("caption")
    return label


def flat(text, tip=None):
    button = Gtk.Button(label=text, halign=Gtk.Align.FILL, focusable=False)
    button.add_css_class("flat")
    button.get_child().set_halign(Gtk.Align.START)
    if tip:
        button.set_tooltip_text(tip)
    return button


def row(title, detail="", widget=None):
    """A line of a list: title over a dim detail line, widget (a switch or button) at the end."""
    box = Gtk.Box(spacing=12)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
    t = Gtk.Label(label=title, halign=Gtk.Align.START, xalign=0, ellipsize=3, max_width_chars=36)
    text.append(t)
    if detail:
        d = Gtk.Label(
            label=detail, halign=Gtk.Align.START, xalign=0, ellipsize=3, max_width_chars=40
        )
        d.add_css_class("dim-label")
        d.add_css_class("caption")
        text.append(d)
    box.append(text)
    if widget:
        widget.set_valign(Gtk.Align.CENTER)
        box.append(widget)
    return box


def clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def page():
    return Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=6,
        margin_top=8,
        margin_bottom=8,
        margin_start=8,
        margin_end=8,
        width_request=340,
    )


class Section:
    """What the three popovers share: the pane (say(), the root window), the Cli, the feeds."""

    def __init__(self, pane, cli, feeds):
        self.pane, self.cli, self.feeds = pane, cli, feeds
        self.busy = False

    def fail(self, error, what):
        self.pane.say(f"{what}: {error}")

    def background(self, fn, ok, what):
        """fn() off the main loop; ok(result) on success, else pane.say(what: error)."""

        def done(result, error):
            if error:
                self.fail(error, what)
            elif ok:
                ok(result)

        run_async(fn, done)

    def choose_file(self, title, picked, filters=None):
        dialog = Gtk.FileDialog(title=title)
        if filters:
            dialog.set_default_filter(filters)

        def done(d, result):
            try:
                gfile = d.open_finish(result)
            except GLib.Error:
                return  # dismissed
            if gfile and gfile.get_path():
                picked(gfile.get_path())

        dialog.open(self.pane.get_root(), None, done)


class UsbPopover(Section):
    """USB: the devices attached (each with Detach) and what can be attached."""

    def __init__(self, pane, cli, feeds, popover, host_devices=None):
        super().__init__(pane, cli, feeds)
        self.host_devices = host_devices or self._host_devices
        self.popover = popover
        self.attached = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.host_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body = page()
        body.append(heading("USB devices"))
        body.append(self.attached)
        body.append(Gtk.Separator())
        body.append(heading("Attach"))
        for text, tip, fn in (
            ("Virtual gamepad", "A wired Xbox 360 controller", self.attach_gamepad),
            ("Virtual camera", "A test-pattern camera (a webcam)", self.attach_camera),
            (
                "Disk image as a USB stick…",
                "A raw disk image the guest sees as a stick",
                self.pick_image,
            ),
        ):
            b = flat(text, tip)
            b.connect("clicked", lambda _b, fn=fn: (self.popover.popdown(), fn())[1])
            body.append(b)
        expander = Gtk.Expander(label="USB device of this machine")
        expander.set_child(self.host_list)
        body.append(expander)
        popover.set_child(body)
        popover.connect("show", lambda *_: self.refresh())

    @staticmethod
    def _host_devices():
        from beanjar.devices import usb

        return usb.host_devices()

    def refresh(self):
        clear(self.attached)
        self.attached.append(note("Reading the VM's USB devices…"))
        self.fill_host()
        self.background(lambda: self.cli.run(("io", "usb", "list")), self.show_attached, "USB list")

    def show_attached(self, data):
        clear(self.attached)
        if data.get("restarting"):
            self.attached.append(note("The VM is restarting: its devices come back with it"))
            return
        listed = data.get("devices") or []
        if not listed:
            self.attached.append(note("No USB devices attached"))
        for d in listed:
            title, detail = devices.usb_title(d, self.feeds)
            detach = Gtk.Button(icon_name="media-eject-symbolic", focusable=False)
            detach.add_css_class("flat")
            detach.set_tooltip_text("Detach")
            detach.connect("clicked", lambda _b, d=d: self.detach(d))
            self.attached.append(row(f"{title} (USB {d['id']})", detail, detach))

    def fill_host(self):
        clear(self.host_list)
        try:
            found = self.host_devices()
        except OSError as e:
            found = []
            self.host_list.append(note(f"Cannot read this machine's USB devices: {e}"))
        for d in found:
            b = flat(devices.host_device_label(d), f"USB {d['bus']}-{d['dev']}")
            b.connect("clicked", lambda _b, d=d: (self.popover.popdown(), self.attach_host(d))[1])
            self.host_list.append(b)
        if not found:
            self.host_list.append(note("No USB devices on this machine"))

    def detach(self, d):
        usb_id = str(d["id"])
        self.popover.popdown()
        if self.feeds.owned(usb_id):
            self.background(
                lambda: self.feeds.stop(usb_id),
                lambda _r: self.pane.say(f"USB {usb_id} detached"),
                "Detach",
            )
            return
        if d.get("kind") == "gamepad":
            words, args = ("io", "usb", "gamepad", "detach"), ("--id", usb_id)
        else:
            words, args = ("io", "usb", "detach"), (usb_id,)
        self.background(
            lambda: self.cli.run(words, args),
            lambda _r: self.pane.say(f"USB {usb_id} detached"),
            "Detach",
        )

    def attach_gamepad(self):
        self.background(
            lambda: self.cli.run(("io", "usb", "gamepad", "attach")),
            lambda _r: self.pane.say("Virtual gamepad plugged in"),
            "Gamepad",
        )

    def pick_image(self):
        def plug(path):
            name = os.path.basename(path)
            if self.cli.remote:
                # the image is copied to the VM's host first: minutes for a big one
                self.pane.say(f"Copying {name} to the VM's host…")
            self.background(
                lambda: self.cli.run(
                    ("io", "usb", "attach"), ("--image", path), timeout=COPY_TIMEOUT
                ),
                lambda _r: self.pane.say(f"{name} plugged in as a USB stick"),
                "USB stick",
            )

        self.choose_file("Disk image as a USB stick", plug)

    def feed(self, label, args):
        """A device the viewer feeds from a child that stays until it is detached."""

        def start():
            feed = devices.Feed(self.cli.spawn(("io", "usb", "attach"), args), label)
            feed.wait_ready()
            return feed

        def ok(feed):
            self.feeds.add(feed)
            self.pane.say(f"{label} plugged in as USB {feed.id}")

        self.pane.say(f"Plugging in {label}…")
        self.background(start, ok, label)

    def attach_camera(self):
        self.feed("Virtual camera", ("--camera",))

    def attach_host(self, d):
        self.feed(devices.host_device_label(d), ("--device", devices.host_device_spec(d)))


class SoundPopover(Section):
    """Sound: whether the TV's volume applies (the VM's tv_volume), the sound bar's switch and
    state line, and a sound file for the microphone."""

    def __init__(self, pane, cli, feeds, popover, caps):
        super().__init__(pane, cli, feeds)
        self.popover, self.caps = popover, caps
        self.syncing = False
        body = page()
        self.switch = self.state = None
        body.append(heading("TV volume"))
        self.follow = Gtk.Switch(focusable=False, sensitive=False)
        self.follow.connect("state-set", self.follow_set)
        body.append(
            row(
                "Follow the TV's volume",
                "Off: its level is ignored; its mute still mutes",
                self.follow,
            )
        )
        if caps.bar or caps.mic:
            body.append(Gtk.Separator())
        if caps.bar:
            body.append(heading("Sound bar"))
            self.switch = Gtk.Switch(focusable=False, sensitive=False)
            self.switch.connect("state-set", self.switched)
            body.append(row("Sound bar on the ARC input", "", self.switch))
            self.state = note("Reading the sound bar…")
            body.append(self.state)
        if caps.bar and caps.mic:
            body.append(Gtk.Separator())
        if caps.mic:
            body.append(heading("Microphone"))
            play = flat(
                "Play a sound to the microphone…", "Any sound file ffmpeg reads, played once"
            )
            play.connect("clicked", lambda _b: (self.popover.popdown(), self.pick_sound())[1])
            body.append(play)
        popover.set_child(body)
        popover.connect("show", lambda *_: self.refresh())

    def refresh(self):
        self.background(lambda: self.cli.run(("config", "show")), self.show_tv, "TV volume")
        if self.caps.bar:
            self.background(
                lambda: self.cli.run(("io", "soundbar", "show")), self.show_bar, "Sound bar"
            )

    def show_tv(self, data):
        self.syncing = True
        self.follow.set_active((data.get("tv_volume") or "follow") == "follow")
        self.follow.set_sensitive(True)
        self.syncing = False

    def follow_set(self, switch, on):
        """The VM's tv_volume: this player's core at once (a VM on another host: its player there
        follows the config), then the config, which the VM's other players follow."""
        if self.syncing:
            return False
        mode = "follow" if on else "ignore"
        core = getattr(self.pane, "core", None)
        if core is not None:
            core.tv_volume(mode)

        def done(result, error):
            if error:
                self.fail(error, "TV volume")
                if core is not None:
                    core.tv_volume("ignore" if on else "follow")
                self.refresh()
            else:
                self.show_tv(result)

        switch.set_sensitive(False)
        run_async(lambda: self.cli.run(("config", "set"), (f"tv_volume={mode}",)), done)
        switch.set_state(on)
        return True

    def show_bar(self, data):
        self.syncing = True
        self.switch.set_active(bool(data.get("attached")))
        self.switch.set_sensitive(True)
        self.syncing = False
        self.state.set_label(devices.soundbar_line(data))

    def switched(self, switch, on):
        if self.syncing:
            return False
        switch.set_sensitive(False)
        verb = "attach" if on else "detach"

        def done(data):
            self.show_bar(data if "attached" in data else {"attached": on})
            if "attached" not in data:
                self.refresh()

        def failed_or_done(result, error):
            if error:
                self.fail(error, "Sound bar")
                self.refresh()
            else:
                done(result)

        self.state.set_label("Switching the sound bar…")
        run_async(lambda: self.cli.run(("io", "soundbar", verb)), failed_or_done)
        switch.set_state(on)
        return True

    def pick_sound(self):
        def play(path):
            self.pane.say(f"Playing {os.path.basename(path)} to the microphone")
            self.background(
                lambda: self.cli.run(("io", "mic", "play"), (path,)), None, "Microphone"
            )

        self.choose_file("Sound for the microphone", play)


class TunerPopover(Section):
    """Tuner: the lineup, the physical channels, recordings, and what the set is tuned to."""

    def __init__(self, pane, cli, feeds, popover):
        super().__init__(pane, cli, feeds)
        self.popover = popover
        self.status = None
        self.syncing = False
        body = page()
        body.append(heading("Lineup"))
        self.lineup = note("Reading the tuner…")
        body.append(self.lineup)
        lineup_buttons = Gtk.Box(spacing=6)
        set_file = Gtk.Button(label="Set from file…", focusable=False)
        set_file.connect("clicked", lambda _b: (self.popover.popdown(), self.pick_lineup())[1])
        builtin = Gtk.Button(label="Back to built-in", focusable=False)
        builtin.connect("clicked", lambda _b: self.reset_lineup())
        self.builtin = builtin
        lineup_buttons.append(set_file)
        lineup_buttons.append(builtin)
        body.append(lineup_buttons)
        body.append(Gtk.Separator())
        header = Gtk.Box(spacing=6)
        title = heading("Channels")
        title.set_hexpand(True)
        header.append(title)
        self.map_all = Gtk.Button(label="Map all", focusable=False)
        self.map_all.connect("clicked", lambda _b: self.map_all_channels())
        self.unmap_all = Gtk.Button(label="Unmap all", focusable=False)
        self.unmap_all.connect("clicked", lambda _b: self.change("unmap", ["all"]))
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", focusable=False)
        refresh.set_tooltip_text("Refresh")
        refresh.connect("clicked", lambda _b: self.refresh())
        for b in (self.map_all, self.unmap_all, refresh):
            header.append(b)
        body.append(header)
        self.tuned = note("")
        body.append(self.tuned)
        self.channels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroll = Gtk.ScrolledWindow(
            child=self.channels,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            min_content_height=140,
            max_content_height=260,
            propagate_natural_height=True,
        )
        body.append(scroll)
        body.append(Gtk.Separator())
        body.append(heading("Add a recording"))
        add = Gtk.Box(spacing=6)
        self.rf = Gtk.Entry(placeholder_text="RF, e.g. 7 or C78", hexpand=True, width_chars=10)
        choose = Gtk.Button(label="Choose a recording…", focusable=False)
        choose.connect("clicked", lambda _b: self.pick_recording())
        add.append(self.rf)
        add.append(choose)
        body.append(add)
        body.append(note("A transport stream (.ts) that plays on that channel, looped"))
        popover.set_child(body)
        popover.connect("show", lambda *_: self.refresh())

    def refresh(self):
        self.background(lambda: self.cli.run(("io", "tuner", "list")), self.show_status, "Tuner")

    def show_status(self, status):
        self.status = status
        self.lineup.set_label(devices.lineup_line(status))
        self.builtin.set_sensitive(status.get("lineup") == "own")
        self.tuned.set_label(devices.tuned_line(status))
        clear(self.channels)
        for c in status["channels"]:
            title, detail = devices.channel_title(c)
            switch = Gtk.Switch(active=c["mapped"], focusable=False)
            switch.connect("state-set", self.channel_switched, c["channel"])
            self.channels.append(row(title, detail, switch))
        self.map_all.set_sensitive(any(not c["mapped"] for c in status["channels"]))
        self.unmap_all.set_sensitive(bool(devices.mapped_channels(status)))

    def channel_switched(self, switch, on, rf):
        self.change("map" if on else "unmap", [rf])
        return False

    def change(self, verb, rfs, args=(), what=None):
        """map or unmap RFs, off the main loop (map makes streams with TSDuck and ffmpeg: slow),
        then the popover is read again."""
        self.tuned.set_label("Working: building the channels' streams can take a while…")
        for b in (self.map_all, self.unmap_all):
            b.set_sensitive(False)

        def done(result, error):
            if error:
                self.fail(error, what or f"Tuner {verb}")
            self.refresh()

        run_async(lambda: self.cli.run(("io", "tuner", verb), (*rfs, *args)), done)

    def map_all_channels(self):
        rfs = [c["channel"] for c in self.status["channels"] if not c["mapped"]]
        if rfs:
            self.change("map", rfs)

    def pick_lineup(self):
        self.choose_file(
            "Lineup file (TOML)",
            lambda path: self.lineup_run(("io", "tuner", "lineup", "set"), (path,), "Lineup set"),
        )

    def reset_lineup(self):
        self.lineup_run(("io", "tuner", "lineup", "reset"), (), "Back to the built-in lineup")

    def lineup_run(self, words, args, said):
        self.lineup.set_label("Changing the lineup…")

        def done(result, error):
            if error:
                self.fail(error, "Lineup")
            else:
                self.pane.say(said)
            self.refresh()

        run_async(lambda: self.cli.run(words, args), done)

    def pick_recording(self):
        rf = self.rf.get_text().strip()
        if not rf:
            self.pane.say("Type the physical channel (RF) the recording goes on first")
            return
        self.popover.popdown()
        self.choose_file(
            "Recording (transport stream)",
            lambda path: self.change("map", [rf], ("--stream", path), "Recording"),
        )


class DeviceButtons:
    """The status bar's (statusbar.StatusBar) USB, Sound and Tuner menu buttons and their popovers,
    shown by what caps (devices.Capabilities) says the board has; close() detaches the viewer's
    feeds."""

    def __init__(self, pane, bar, caps, cli=None):
        self.pane = pane
        self.feeds = devices.Feeds()
        self.caps = caps
        self.cli = cli
        if cli is None:
            return
        usb_pop, sound_pop, tuner_pop = bar.usb_popover, bar.sound_popover, bar.tuner_popover
        bar.usb_button.set_visible(caps.usb)
        bar.sound_button.set_visible(caps.sound)
        bar.tuner_button.set_visible(caps.tuner)
        bar.devices_box.set_visible(caps.usb or caps.sound or caps.tuner)
        self.usb = UsbPopover(pane, cli, self.feeds, usb_pop) if caps.usb else None
        self.sound = SoundPopover(pane, cli, self.feeds, sound_pop, caps) if caps.sound else None
        self.tuner = TunerPopover(pane, cli, self.feeds, tuner_pop) if caps.tuner else None

    def close(self):
        """The viewer closes: every device it feeds is detached (SIGTERM, then kill)."""
        self.feeds.close()
