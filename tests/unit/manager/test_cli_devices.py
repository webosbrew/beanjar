# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The device commands' command line (beanjar io tuner, usb, usb gamepad, soundbar, mic;
cli/devices.py): what they refuse before they touch a VM, how they say so, and the JSON they print.

The e2e tier (tests/e2e/test_tuner.py, test_usb.py, test_guest.py) runs every leaf command's main
path against stand-ins; it is not part of this tier and does not run without a build. What it
leaves open is read off cli/devices.py and checked here, from the rules in AGENTS.md and
host/core/README.md: an option's value out of range or a combination that makes no sense is a
usage error (status 2, "usage": true with --json) that names the option and the command, it is
caught before a VM or another host is asked, a failure is status 1, and with --json an error is
one JSON object on stderr and stdout stays empty.

Commands run in process through beanjar.cli.main.main. The library is a stand-in that counts the
VMs it is asked for, and the device modules' operations are replaced where a test needs to see
what the command passed on: pytest tests/unit/manager/test_cli_devices.py"""

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "host", "core"))

from beanjar import base
from beanjar.access import remote
from beanjar.cli import devices, main
from beanjar.cli.common import Usage
from beanjar.devices import gamepad, mic, soundbar, usb


class StandInLibrary:
    """The library dispatch builds: one VM, tv, and a count of the VMs asked for."""

    asked = []

    def __init__(self, *_a):
        pass

    def names(self):
        return ["tv"]

    def vm(self, name):
        self.asked.append(name)
        return mock.sentinel.vm


class CliCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = {
            "XDG_CONFIG_HOME": os.path.join(tmp.name, "config"),
            "BEANJAR_LIBRARY": os.path.join(tmp.name, "lib"),
            "XDG_RUNTIME_DIR": tmp.name,
        }
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        StandInLibrary.asked = []
        p = mock.patch("beanjar.cli.dispatch.Library", StandInLibrary)
        p.start()
        self.addCleanup(p.stop)
        self.wire = []

        def transport(argv, stdin=None, on_stderr=None, timeout=None):
            self.wire.append(argv)
            raise AssertionError(f"the host was asked: {argv}")

        p = mock.patch.object(remote, "transport", transport)
        p.start()
        self.addCleanup(p.stop)

    def beanjar(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        out.buffer = io.BytesIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue() + out.buffer.getvalue().decode(), err.getvalue()

    def usage_error(self, *argv, says, vm_read=False):
        """The command refused with status 2, naming says, nothing on stdout, no VM asked for;
        and with --json the same as one object."""
        rc, out, err = self.beanjar(*argv)
        self.assertEqual((rc, out), (2, ""), err)
        self.assertIn(says, err)
        self.assertEqual(set(StandInLibrary.asked), {"tv"} if vm_read else set())
        rc, out, err = self.beanjar(*argv, "--json")
        self.assertEqual((rc, out), (2, ""), err)
        error = json.loads(err)
        self.assertIs(error["usage"], True)
        self.assertIn(says, error["error"])
        self.assertEqual(self.wire, [])
        return err


class UsbAttachUsageTest(CliCase):
    def test_one_source_only(self):
        for pair in (("--image", "a.img", "--device", "1-4"),
                     ("--image", "a.img", "--camera"),
                     ("--device", "1-4", "--camera")):  # fmt: skip
            with self.subTest(pair):
                self.usage_error("io", "usb", "attach", "tv", *pair,
                                 says="one of --image, --device or --camera")  # fmt: skip

    def test_options_that_belong_to_one_source(self):
        for argv, says in (
            (("--readonly",), "--readonly goes with --image"),
            (("--readonly", "--camera"), "--readonly goes with --image"),
            (("--sudo",), "--sudo goes with --device"),
            (("--sudo", "--image", "a.img"), "--sudo goes with --device"),
            (("--pattern", "ball"), "--pattern goes with --camera"),
            (("--pattern", "ball", "--device", "1-4"), "--pattern goes with --camera"),
        ):
            with self.subTest(argv):
                self.usage_error("io", "usb", "attach", "tv", *argv, says=says)

    def test_a_pattern_not_in_the_list_names_the_ones_that_are(self):
        err = self.usage_error(
            "io", "usb", "attach", "tv", "--camera", "--pattern", "plaid", says="invalid --pattern 'plaid'"
        )  # fmt: skip
        self.assertTrue(all(p in err for p in ("smpte", "ball", "snow")), err)

    def test_the_same_checks_before_another_host_is_asked(self):
        remote.add_host("pi", "ssh://pi.example")
        with mock.patch.object(remote, "locate", return_value=("pi", "tv")):
            self.usage_error(
                "io", "usb", "attach", "pi/tv", "--sudo", says="--sudo goes with --device"
            )
        self.assertEqual(self.wire, [])

    def test_a_valid_combination_gets_past_the_checks(self):
        for kw in (
            {"image": "a.img", "readonly": True},
            {"device": "1-4", "sudo": True},
            {"camera": True, "pattern": "ball"},
            {},
        ):
            ns = dict(
                image=None,
                device=None,
                camera=False,
                readonly=False,
                sudo=False,
                pattern=None,
                id=None,
            )
            devices.usb_attach_usage(argparse.Namespace(**{**ns, **kw}))


class GamepadUsageTest(CliCase):
    def test_a_control_that_does_not_exist(self):
        err = self.usage_error(
            "io", "usb", "gamepad", "press", "tv", "a", "turbo", says="no such control: turbo"
        )
        self.assertIn("io usb gamepad press:", err)
        self.assertTrue(all(c in err for c in gamepad.CONTROLS[:3]), err)  # one of ...

    def test_hold_is_a_duration_with_a_unit_in_range(self):
        # a number alone is not a duration (argparse's own usage error); out of range is ours
        for hold, says in (
            ("5", "invalid duration"),
            ("0ms", "from 1ms to 60s"),
            ("0.5ms", "from 1ms to 60s"),
            ("61s", "from 1ms to 60s"),
            ("2m", "from 1ms to 60s"),
        ):
            with self.subTest(hold):
                self.usage_error(
                    "io", "usb", "gamepad", "press", "tv", "a", "--hold", hold, says=says
                )

    def test_the_limits_are_in_range(self):
        for hold in (0.001, gamepad.HOLD_MAX, None):
            ns = argparse.Namespace(
                gamepad_verb="press", id=None, hold=hold, controls=["A", "Start"]
            )
            self.assertEqual(devices.gamepad_controls(ns), ["a", "start"])

    def test_the_press_reaches_the_pad_with_what_was_asked(self):
        data = {"id": "1", "controls": ["a", "b"], "reports": 8, "polled": True}
        with mock.patch.object(gamepad, "press", return_value=data) as press:
            rc, out, err = self.beanjar("io", "usb", "gamepad", "press", "tv", "A", "b",
                                        "--hold", "250ms", "--id", "1", "--json")  # fmt: skip
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(json.loads(out), data)
        self.assertEqual(press.call_args.args[1:], (["a", "b"], 0.25, "1"))

    def test_no_poller_is_a_warning_not_a_failure(self):
        data = {"id": "1", "controls": ["a"], "reports": 4, "polled": False}
        with mock.patch.object(gamepad, "press", return_value=data):
            rc, out, err = self.beanjar("io", "usb", "gamepad", "press", "tv", "a")
        self.assertEqual(rc, 0)
        self.assertIn("pressed a", out)
        self.assertIn("does not poll the pad", err)


class TunerWordsTest(CliCase):
    def words(self, verb, *channels, stream=None):
        return devices.tuner_words(
            argparse.Namespace(verb=verb, channels=list(channels), stream=stream)
        )

    def test_channels_are_written_one_way(self):
        self.assertEqual(self.words("map", "07", "C078", "36"), ("map", ["7", "C78", "36"]))
        self.assertEqual(self.words("unmap", "7"), ("unmap", ["7"]))

    def test_all_means_every_channel_only_alone_and_only_for_unmap(self):
        self.assertEqual(self.words("unmap", "all"), ("unmap", None))
        for argv in (("unmap", "all", "7"), ("unmap", "7", "all"), ("map", "all")):
            with self.subTest(argv), self.assertRaisesRegex(Usage, f"io tuner {argv[0]}: 'all'"):
                self.words(*argv)

    def test_list_takes_no_channels(self):
        self.assertEqual(devices.tuner_words(argparse.Namespace(verb="list")), ("list", []))

    def test_a_stream_belongs_to_one_channel(self):
        self.assertEqual(self.words("map", "7", stream="rec.ts"), ("map", ["7"]))
        with self.assertRaisesRegex(Usage, "io tuner map --stream FILE: one physical channel"):
            self.words("map", "7", "8", stream="rec.ts")

    def test_a_bad_channel_is_a_usage_error_that_says_what_an_rf_is(self):
        for bad in ("0", "1000", "7.1", "c", "-3", "x", ""):
            with self.subTest(bad):
                self.usage_error("io", "tuner", "map", "tv", bad or "''",
                                 says="an RF is a channel number (7)")  # fmt: skip

    def test_a_bad_channel_is_refused_before_the_vm_is_looked_up(self):
        # the VM does not exist: the arguments are what is reported
        class NoSuchVm(StandInLibrary):
            def vm(self, name):
                raise base.Error(f"no VM called {name}")

        with mock.patch("beanjar.cli.dispatch.Library", NoSuchVm):
            for verb in ("map", "unmap"):
                self.usage_error(
                    "io", "tuner", verb, "ghost", "0", says="an RF is a channel number"
                )


class SoundbarFormatsTest(CliCase):
    def test_bad_formats_are_usage_errors_naming_the_option(self):
        for formats, says in (
            ("flac", "--formats: flac: formats are lpcm"),
            ("ac3,ac3", "--formats: a format given twice"),
            ("eac3,eac3-atmos", "--formats: one of eac3 or eac3-atmos"),
            (",", "--formats: no formats"),
        ):
            with self.subTest(formats), mock.patch.object(soundbar, "attach") as attach:
                rc, out, err = self.beanjar("io", "soundbar", "attach", "tv", "--formats", formats)
                self.assertEqual((rc, out), (2, ""), err)
                self.assertIn("io soundbar attach: " + says, err)
                attach.assert_not_called()

    def test_json_error(self):
        rc, out, err = self.beanjar("io", "soundbar", "attach", "tv", "--formats", "flac", "--json")
        self.assertEqual((rc, out), (2, ""))
        self.assertTrue(json.loads(err)["usage"])

    def test_formats_reach_the_bar_in_the_order_given_and_default_otherwise(self):
        data = {"cec": True, "earc": False, "attached": False}
        with mock.patch.object(soundbar, "attach", return_value=data) as attach:
            self.assertEqual(self.beanjar("io", "soundbar", "attach", "tv", "--formats", "DTS, ac3",
                                          "--arc-only")[0], 0)  # fmt: skip
            self.assertEqual(attach.call_args.args[1:], (["dts", "ac3"], True))
            self.assertEqual(self.beanjar("io", "soundbar", "attach", "tv")[0], 0)
            self.assertEqual(attach.call_args.args[1:], (list(soundbar.DEFAULT_FORMATS), False))

    def test_json_is_the_data_as_it_is(self):
        data = {"cec": True, "earc": True, "attached": True, "link": "earc", "port": 2,
                "formats": ["lpcm"], "status": None}  # fmt: skip
        with mock.patch.object(soundbar, "show", return_value=data):
            rc, out, _e = self.beanjar("io", "soundbar", "show", "tv", "--json")
        self.assertEqual((rc, json.loads(out)), (0, data))

    def test_text_for_a_board_without_either_connection(self):
        data = {"cec": False, "earc": False, "attached": False}
        self.assertEqual(
            devices.soundbar_text("tv", data),
            "tv: no sound bar connection of ours on its board (no CEC bus, no eARC)",
        )
        data = {"cec": True, "earc": False, "attached": False}
        self.assertEqual(devices.soundbar_text("tv", data), "tv: no sound bar")


class MkimageTest(CliCase):
    def test_fs_is_one_of_three(self):
        rc, out, err = self.beanjar("io", "usb", "mkimage", "x.img", "--fs", "ext4")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("fat32", err)
        self.assertIn("exfat", err)
        rc, out, err = self.beanjar("io", "usb", "mkimage", "x.img")  # --fs is required
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("--fs", err)

    def test_a_size_that_is_not_whole_mib_makes_nothing(self):
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        image = os.path.join(d, "x.img")
        for size in ("63K", "1M", "0", "12.5M", "big", "-1M"):
            with self.subTest(size):
                rc, out, err = self.beanjar("io", "usb", "mkimage", image, "--fs", "fat32",
                                            f"--size={size}", "--json")  # fmt: skip
                self.assertEqual((rc, out), (2, ""))
                error = json.loads(err)
                self.assertIs(error["usage"], True)
                self.assertIn("io usb mkimage: --size: invalid size", error["error"])
                self.assertEqual(os.listdir(d), [])

    def test_the_image_and_what_was_asked_are_reported(self):
        made = {"image": "/x.img", "fs": "exfat", "label": "L"}
        with mock.patch.object(usb, "make_image", return_value=made) as make:
            rc, out, _e = self.beanjar("io", "usb", "mkimage", "/x.img", "--fs", "exfat", "--size", "2G",
                                       "--label", "L", "--overwrite", "--json")  # fmt: skip
        self.assertEqual((rc, json.loads(out)), (0, made))
        self.assertEqual(make.call_args.args, ("/x.img", "exfat", 2 << 30, "L", True))
        with mock.patch.object(usb, "make_image", return_value=made) as make:
            self.beanjar("io", "usb", "mkimage", "/x.img", "--fs", "exfat")
        self.assertEqual(make.call_args.args, ("/x.img", "exfat", 64 << 20, "BEANJAR", False))


class OptionValueUsageTest(CliCase):
    """A bad value of an option is a usage error, naming the command and the option, before any VM
    is looked up or another host asked."""

    def test_a_bad_usb_id_or_device(self):
        for argv, says in (
            (("usb", "attach", "tv", "--id=-x"), "io usb attach: --id: invalid USB id '-x'"),
            (("usb", "attach", "tv", "--id", "a b"), "io usb attach: --id: invalid USB id"),
            (("usb", "attach", "tv", "--device", "nonsense"), "io usb attach: --device: invalid --device 'nonsense'"),
            (("usb", "detach", "tv", "a/b"), "io usb detach: ID: invalid USB id 'a/b'"),
            (("usb", "gamepad", "attach", "tv", "--id", "x y"), "io usb gamepad attach: --id: invalid USB id"),
            (("usb", "gamepad", "press", "tv", "a", "--id", "x y"), "io usb gamepad press: --id: invalid USB id"),
            (("usb", "gamepad", "detach", "tv", "--id", "x y"), "io usb gamepad detach: --id: invalid USB id"),
        ):  # fmt: skip
            with self.subTest(argv):
                self.usage_error("io", *argv, says=says)

    def test_the_same_before_another_host_is_asked(self):
        remote.add_host("pi", "ssh://pi.example")
        with mock.patch.object(remote, "locate", return_value=("pi", "tv")):
            for argv, says in (
                (("usb", "detach", "pi/tv", "a/b"), "io usb detach: ID: invalid USB id"),
                (("usb", "gamepad", "attach", "pi/tv", "--id", "x y"), "--id: invalid USB id"),
                (("usb", "gamepad", "detach", "pi/tv", "--id", "x y"), "--id: invalid USB id"),
                (("soundbar", "attach", "pi/tv", "--formats", "flac"), "--formats: flac"),
            ):
                with self.subTest(argv):
                    self.usage_error("io", *argv, says=says)
        self.assertEqual(self.wire, [])

    def test_soundbar_formats_are_refused_before_the_vm_is_looked_up(self):
        class NoSuchVm(StandInLibrary):
            def vm(self, name):
                raise base.Error(f"no VM called {name}")

        with mock.patch("beanjar.cli.dispatch.Library", NoSuchVm):
            self.usage_error(
                "io", "soundbar", "attach", "ghost", "--formats", "flac", says="--formats: flac"
            )

    def test_a_good_id_gets_through(self):
        with mock.patch.object(usb, "detach", return_value={"id": "k_1-a"}):
            rc, _o, err = self.beanjar("io", "usb", "detach", "tv", "k_1-a")
        self.assertEqual((rc, err), (0, ""))


class UsbListTest(CliCase):
    def test_json_has_the_name_and_the_state(self):
        st = {"devices": [{"id": "1", "kind": "redir", "attached": True}], "restarting": False}
        with mock.patch.object(usb, "state", return_value=st):
            rc, out, _e = self.beanjar("io", "usb", "list", "tv", "--json")
        self.assertEqual((rc, json.loads(out)), (0, {"name": "tv", **st}))

    def test_text_for_nothing_attached_and_for_a_restart(self):
        for st, says in (
            ({"devices": [], "restarting": False}, "tv: no USB devices attached"),
            ({"devices": [], "restarting": True}, "restarting"),
        ):
            with self.subTest(says), mock.patch.object(usb, "state", return_value=st):
                rc, out, _e = self.beanjar("io", "usb", "list", "tv")
                self.assertEqual(rc, 0)
                self.assertIn(says, out)

    def test_the_source_column(self):
        self.assertEqual(devices.usb_source({"kind": "storage", "image": "/s.img"}), "/s.img")
        self.assertEqual(
            devices.usb_source({"kind": "storage", "image": "/s.img", "readonly": True}),
            "/s.img (read-only)",
        )
        self.assertEqual(devices.usb_source({"kind": "storage"}), "-")
        self.assertEqual(devices.usb_source({"socket": "/r/usb-1.sock"}), "/r/usb-1.sock")
        self.assertEqual(devices.usb_source({}), "-")


class DetachAndMicTest(CliCase):
    def test_detach_json(self):
        with mock.patch.object(usb, "detach", return_value={"id": "k"}) as detach:
            rc, out, _e = self.beanjar("io", "usb", "detach", "tv", "k", "--json")
        self.assertEqual((rc, json.loads(out)), (0, {"name": "tv", "id": "k"}))
        self.assertEqual(detach.call_args.args[1:], ("k",))

    def test_a_failure_is_status_1_and_names_the_cause(self):
        with mock.patch.object(usb, "detach", side_effect=base.Error("tv has no USB device k")):
            rc, out, err = self.beanjar("io", "usb", "detach", "tv", "k")
        self.assertEqual((rc, out, err), (1, "", "beanjar: tv has no USB device k\n"))
        with mock.patch.object(usb, "detach", side_effect=base.Error("tv has no USB device k")):
            rc, out, err = self.beanjar("io", "usb", "detach", "tv", "k", "--json")
        self.assertEqual((rc, out, json.loads(err)), (1, "", {"error": "tv has no USB device k"}))

    def test_mic_play(self):
        with mock.patch.object(mic, "play", return_value={"seconds": 1.5}) as play:
            rc, out, _e = self.beanjar("io", "mic", "play", "tv", "-", "--json")
        self.assertEqual((rc, json.loads(out)), (0, {"seconds": 1.5}))
        self.assertEqual(play.call_args.args[1], "-")
        with mock.patch.object(mic, "play", return_value={"seconds": 1.5}):
            self.assertIn(
                "sent 1.5 s of tone.wav", self.beanjar("io", "mic", "play", "tv", "tone.wav")[1]
            )


class GroupsTest(CliCase):
    def test_a_group_without_its_verb_prints_help_and_is_a_usage_error(self):
        for group in (("io",), ("io", "tuner"), ("io", "tuner", "lineup"), ("io", "usb"),
                      ("io", "usb", "gamepad"), ("io", "soundbar"), ("io", "mic")):  # fmt: skip
            with self.subTest(group):
                rc, out, err = self.beanjar(*group)
                self.assertEqual(rc, 2)
                self.assertIn("usage: beanjar " + " ".join(group), out + err)

    def test_the_verb_after_the_vm_names_the_right_form(self):
        for argv, form in (
            (("io", "tuner", "tv", "map", "7"), "beanjar io tuner map"),
            (("io", "usb", "tv", "list"), "beanjar io usb"),
            (("io", "soundbar", "tv", "show"), "beanjar io soundbar"),
        ):
            with self.subTest(argv):
                rc, out, err = self.beanjar(*argv)
                self.assertEqual((rc, out), (2, ""), err)
                self.assertIn(form, err)
