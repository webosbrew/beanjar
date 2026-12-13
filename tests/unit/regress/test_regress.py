#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/regress without a VM (`meson test -C build/host --suite regress`, or run directly): the
targets and their firmwares, the arguments, and a dry run that must print every step of each target
in order and touch nothing."""

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import runpy
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar import base  # noqa: E402
from beanjar.access import guestshell as gs  # noqa: E402

loader = importlib.machinery.SourceFileLoader("regress", os.path.join(TOP, "scripts", "regress"))
regress = importlib.util.module_from_spec(importlib.util.spec_from_loader("regress", loader))
loader.exec_module(regress)
# no test reads or writes this checkout's store of measured peaks: an empty one of their own
_PEAKS_DIR = tempfile.TemporaryDirectory()
regress.PEAKS = os.path.join(_PEAKS_DIR.name, "peaks.json")

# A run over ssh needs a named VM host and a sync command (neither has a built-in default): the
# tests give them through the environment unless they say otherwise. A run with no host boots on
# this machine: the tests ask for it with NO_HOST (a marker, not an option of the script).
_parse = regress.parse
NO_HOST = "<no host>"
# no test reads the settings file of the checkout the tests run in (tests/regress.local.toml of
# the main checkout, which holds this machine's coordinator): config_path points at a directory of
# their own unless a test asks for the real lookup (REAL_CONFIG_PATH)
REAL_CONFIG_PATH = regress.config_path
_CONFIG_DIR = tempfile.TemporaryDirectory()
regress.config_path = lambda top=None: os.path.join(_CONFIG_DIR.name, "regress.local.toml")


def _parse_with_host(argv, found=None, env=None):
    env = dict(os.environ if env is None else env)
    if NO_HOST in argv:
        argv = [x for x in argv if x != NO_HOST]
        env["REGRESS_HOST"] = ""
    env.setdefault("REGRESS_HOST", "vmhost")
    env.setdefault("REGRESS_SYNC", "sync-checkout")
    return _parse(argv, found=found, env=env)


regress.parse = _parse_with_host

WT1H, WT1H_OLD = "05.06.10.01-HE_DTV_WT1H_AFAAABAA", "04.00.01.01-HE_DTV_WT1H_AFAAABAA"
W15M, W16R = "04.06.75.01-HE_DTV_W15M_AFAAABAA", "05.70.50.01-HE_DTV_W16R_AFAAABAA"
W17H, W18R = "06.10.65.01-HE_DTV_W17H_AFADABAA", "05.50.70.01-HE_DTV_W18R_AFAAABAA"
W19P, W20L = "05.40.97.01-HE_DTV_W19P_AFADABAA", "04.63.25.01-HE_DTV_W20L_AFAAJAAA"
W21P = "03.70.25.01-HE_DTV_W21P_AFADATAA"
W20P = "04.74.00.01-HE_DTV_W20P_AFADATAA"
W15U = "04.06.25.01-HE_DTV_W15U_AFADABAA"
W15L = "03.31.00.01-HE_DTV_W15L_AFAAABAA"
W19R = "05.40.97.01-HE_DTV_W19R_AFAAATAA"
W17R = "06.10.60.01-HE_DTV_W17R_AFAAATAA"
W17M = "06.10.55.01-HE_DTV_W17M_AFADATAA"
W18H = "05.50.70.01-HE_DTV_W18H_AFADATAA"
W18M = "05.50.60.01-HE_DTV_W18M_AFADJAAA"
W18A = "05.50.70.01-HE_DTV_W18A_AFADATAA"
W19H = "05.50.00.01-HE_DTV_W19H_AFADATAA"
W19O = "05.50.00.01-HE_DTV_W19O_AFABATAA"
W19K = "05.50.00.01-HE_DTV_W19K_AFADATAA"
W17P = "06.10.75.01-HE_DTV_W17P_AFADABAA"
W16P = "05.70.50.01-HE_DTV_W16P_AFADATAA"
WT1M = "05.05.90.01-HE_DTV_WT1M_AFAAABAA"
W15H = "04.06.30.01-HE_DTV_W15H_AFADABAA"
W15A = "04.26.35.01-HE_DTV_W15A_AFADABAA"
W15B = "03.20.65.01-HE_DTV_W15B_AFADABAA"
W16M = "05.70.45.01-HE_DTV_W16M_AFADATAA"
W16N = "05.70.45.01-HE_DTV_W16N_AFADATAA"
W16K = "05.70.55.01-HE_DTV_W16K_AFADATAA"
W18O = "05.50.70.01-HE_DTV_W18O_AFABATAA"
W20O = "04.74.00.01-HE_DTV_W20O_AFABATAA"
W21O = "03.70.05.01-HE_DTV_W21O_AFABATAA"
W21K = "03.70.25.01-HE_DTV_W21K_AFADATAA"
W23M = ("13.40.97", "23.25.55", "33.31.61", "43.22.75")
W23L = "13.50.75.01-HE_DTV_W23L_AFAAATAA"
W16Z = "03.00.29.01-HE_PJT_W16Z_AAAAAIAA"
W17X, W17Z = "03.00.09.01-HE_PJT_W17X_AAAAGLAA", "03.00.21.01-HE_PJT_W17Z_AAAAABAA"
H18M = "02.00.70.01-HE_IDD_H18M_AHAAAAAA"
N21D6, N21D = "04.44.16.01-HE_DTV_N21D_AFAAATAA", "23.22.86.01-HE_DTV_N21D_AFAAATAA"


def fws(*names, d="/nonexistent"):
    """find_firmwares()'s {firmware name: its directory} of names, in the collection d."""
    return {n: os.path.join(d, n) for n in names}


FOUND = {
    "h13-afro": fws(WT1H_OLD, WT1H),
    "m14-afro": fws(WT1M),
    "m14-beehive": fws(W15M),
    "h15-beehive": fws(W15H),
    "lm14a-beehive": fws(W15A),
    "lm14alite-beehive": fws(W15B),
    "m16-dreadlocks": fws(W16M),
    "m16lite-dreadlocks": fws(W16N),
    "lm15u-beehive": fws(W15U),
    "mtka5lr-beehive": fws(W15L),
    "m2-dreadlocks": fws(W16R, W16Z),
    "m16p-dreadlocks2": fws(W17H),
    "m16plite-dreadlocks2": fws(W17M),
    "m16pp-goldilocks": fws(W18H, H18M),
    "m16pplite-goldilocks": fws(W18M),
    "m16p3-goldilocks2": fws(W19H),
    "m23-number1": fws(W23M[0] + ".01-HE_DTV_W23M_AFADATAA"),
    "m23-ombre": fws(W23M[1] + ".01-HE_DTV_W23M_AFADATAA"),
    "m23-ponytail": fws(W23M[2] + ".01-HE_DTV_W23M_AFADATAA"),
    "m23-queue": fws(W23M[3] + ".01-HE_DTV_W23M_AFADATAA"),
    "m2r-dreadlocks2": fws(W17R, W17X, W17Z),
    "m3-goldilocks": fws(W18R),
    "m3r-goldilocks2": fws(W19R),
    "lm18a-goldilocks": fws(W18A),
    "k2l-dreadlocks": fws(W16K),
    "k2lp-dreadlocks": fws(W16P),
    "k3lp-dreadlocks2": fws(W17P),
    "k5lp-goldilocks2": fws(W19P),
    "k6lp-jhericurl": fws(W20L, W20P),
    "k7lp-kisscurl": fws(W21P),
    "o18-goldilocks": fws(W18O),
    "o18-goldilocks2": fws(W19O),
    "o18k-goldilocks2": fws(W19K),
    "o20-jhericurl": fws(W20O),
    "o20n-kisscurl": fws(W21O),
    "e60n-kisscurl": fws(W21K),
    "kf23f-number1": fws(W23L),
    "lm21u-kisscurl": fws(N21D6),
    "lm21u-ombre": fws(N21D),
    "k24-ombre": fws("23.23.30.01-HE_DTV_W24H_AFADATAA"),
    "k24-ponytail": fws("33.31.68.01-HE_DTV_W24H_AFADATAA"),
    "k24-queue": fws("43.22.72.01-HE_DTV_W24H_AFADATAA"),
    "k24n-ponytail": fws("33.31.68.01-HE_DTV_W25H_AFADATAA"),
    "k24n-queue": fws("43.22.66.01-HE_DTV_W25H_AFADJAAA"),
    "k25lp-ponytail": fws("33.31.61.01-HE_DTV_W25P_AFADATAA"),
    "k25lp-queue": fws("43.22.74.01-HE_DTV_W25P_AFADATAA"),
    "k8hpp-number1": fws("13.41.12.01-HE_DTV_W23H_AFADATAA"),
    "k8hpp-ombre": fws("23.25.55.01-HE_DTV_W23H_AFADATAA"),
    "k8hpp-ponytail": fws("33.31.61.01-HE_DTV_W23H_AFADATAA"),
    "k8hpp-queue": fws("43.22.73.01-HE_DTV_W23H_AFADATAA"),
    "k8lpn-number1": fws("13.41.13.01-HE_DTV_W23P_AFADATAA"),
    "k8lpn-ombre": fws("23.25.55.01-HE_DTV_W23P_AFADATAA"),
    "k8lpn-ponytail": fws("33.31.61.01-HE_DTV_W23P_AFADATAA"),
    "k8lpn-queue": fws("43.22.76.01-HE_DTV_W23P_AFADATAA"),
    "lm21ann-number1": fws("13.40.90.01-HE_DTV_W23A_AFADATAA"),
    "lm21ann-ombre": fws("23.25.60.01-HE_DTV_W23A_AFADATAA"),
    "lm21ann-ponytail": fws("33.31.66.01-HE_DTV_W23A_AFADATAA"),
    "lm21ann-queue": fws("43.22.80.01-HE_DTV_W23A_AFADATAA"),
    "o22-mullet": fws("04.40.93.01-HE_DTV_W22O_AFABATPU"),
    "o22-number1": fws("13.30.56.01-HE_DTV_W22O_AFABATPU"),
    "o22-ombre": fws("23.25.55.01-HE_DTV_W22O_AFABATPU"),
    "o22-ponytail": fws("33.31.68.01-HE_DTV_W22O_AFABATPU"),
    "o22-queue": fws("43.21.89.01-HE_DTV_W22O_AFABATPU"),
    "o22n-number1": fws("13.40.76.01-HE_DTV_W23O_AFABATAA"),
    "o22n-ombre": fws("23.25.55.01-HE_DTV_W23O_AFABATAA"),
    "o22n-ponytail": fws("33.31.68.01-HE_DTV_W23O_AFABATAA"),
    "o22n-queue": fws("44.00.92.01-HE_DTV_W23O_AFABATAA"),
    "o22n3-ponytail": fws("33.31.68.01-HE_DTV_W25G_AFABATAA"),
    "o22n3-queue": fws("43.21.96.01-HE_DTV_W25G_AFABJAAA"),
    "o24-ombre": fws("23.23.30.01-HE_DTV_W24O_AFABATAA"),
    "o24-ponytail": fws("33.31.68.01-HE_DTV_W24O_AFABATAA"),
    "o24-queue": fws("43.21.71.01-HE_DTV_W24O_AFABATAA"),
    "o24n-ponytail": fws("33.31.68.01-HE_DTV_W25O_AFABATAA"),
    "o24n-queue": fws("44.00.67.01-HE_DTV_W25O_AFABJAAA"),
    "o26-queue": fws("43.11.77.01-HE_DTV_W26O_AFABATAA"),
}
DEFAULT = sorted(FOUND)  # the run's targets without --target
# the targets the full graphics TV run takes for its media set only: tested targets in bring-up
# (the others are in the run), each with a firmware of its first model that is not in bring-up
for _n in regress.media_set():
    if _n not in FOUND:
        _models = regress.targets.TARGETS[regress.targets.by_name(_n)].models
        _model = next((m for m in _models if m not in regress.targets.BRING_UP), _models[0])
        FOUND[_n] = fws(f"01.00.00.01-HE_DTV_{_model}_AFAAATAA")


CAPABLE = {
    "arch": "aarch64",
    "toolchain": True,
    "render": True,
    "desktop": True,
    "missing": [],
}


def table_lines(text):
    """The summary table's lines, without the timing table and the wall time line after it."""
    return text.split("\n\ntiming (seconds):")[0].split("\n\nwall ")[0].splitlines()


class SelectTest(unittest.TestCase):
    def test_every_target_by_default(self):
        _, sel = regress.parse([], found=FOUND, env={})
        self.assertEqual([p for p, _ in sel], DEFAULT)
        # The supported model table explicitly marks the unfinished bring-up profiles: a target is in
        # bring-up when every model on it is (k7lp-kisscurl is not: W21P is supported, W21Z is not).
        self.assertEqual(
            regress.bring_up_targets(),
            [
                "h13-netcast4",
                "k6hp-jhericurl",
                "k8ap-mullet",
                "k8hp-mullet",
                "k8hp-number1",
                "k8hp-ombre",
                "k8hp-ponytail",
                "k8hp-queue",
                "k8lp-mullet",
                "k8lpn2-ombre",
                "k8lpn2-ponytail",
                "k8lpn2-queue",
                "lm14-netcast45",
                "lm21a-kisscurl",
                "lm21an-mullet",
                "m2-simplesmart",
                "o22n2-ombre",
                "o22n2-ponytail",
                "o22n2-queue",
                "o22n2-spacebuns",
                "virt-testguest",
            ],
        )
        self.assertEqual(dict(sel)["h13-afro"], WT1H)  # the default firmware among several

    def test_targets_picked(self):
        _, sel = regress.parse(["--target", "m2-dreadlocks,h13-afro"], found=FOUND, env={})
        self.assertEqual(sel, [("h13-afro", WT1H), ("m2-dreadlocks", W16R)])
        _, sel = regress.parse(
            ["--target", "m14-beehive", "--target", "m2-dreadlocks"], found=FOUND, env={}
        )
        self.assertEqual([p for p, _ in sel], ["m14-beehive", "m2-dreadlocks"])

    def test_bring_up_target_only_when_named(self):
        bring_up = regress.targets.BRING_UP | set(
            regress.targets.TARGETS[("k6lp", "jhericurl")].models
        )
        with mock.patch.object(regress.targets, "BRING_UP", bring_up):
            _, sel = regress.parse([], found=FOUND, env={})
            self.assertNotIn("k6lp-jhericurl", [p for p, _ in sel])
            _, sel = regress.parse(["--target", "k6lp-jhericurl"], found=FOUND, env={})
            self.assertEqual(sel, [("k6lp-jhericurl", W20L)])

    def test_untested_target_only_when_named(self):
        # a target file's tested = false: out of the default set, run only when named (with a warning)
        key = ("k6lp", "jhericurl")
        untested = regress.targets.TARGETS[key]._replace(tested=False)
        with mock.patch.dict(regress.targets.TARGETS, {key: untested}):
            self.assertIn("k6lp-jhericurl", regress.named_only_targets())
            _, sel = regress.parse([], found=FOUND, env={})
            self.assertNotIn("k6lp-jhericurl", [p for p, _ in sel])
            self.assertIn("h13-afro", [p for p, _ in sel])
            _, sel = regress.parse(["--target", "k6lp-jhericurl"], found=FOUND, env={})
            self.assertEqual(sel, [("k6lp-jhericurl", W20L)])

    def test_bring_up_firmware_of_a_supported_target_only_by_fw(self):
        # W21Z boots on W21P's target but is in bring-up: the target's default is W21P, W21Z only with --fw
        w21z = "03.20.25.01-HE_PJT_W21Z_AFADATAA"
        found = dict(FOUND, **{"k7lp-kisscurl": fws(w21z, W21P)})
        self.assertIn("W21Z", regress.targets.BRING_UP)
        _, sel = regress.parse([], found=found, env={})
        self.assertEqual(dict(sel)["k7lp-kisscurl"], W21P)
        _, sel = regress.parse(["--target", "k7lp-kisscurl"], found=found, env={})
        self.assertEqual(sel, [("k7lp-kisscurl", W21P)])
        _, sel = regress.parse(["--fw", w21z], found=found, env={})
        self.assertEqual(dict(sel)["k7lp-kisscurl"], w21z)
        with self.assertRaises(regress.Usage):
            regress.parse(
                ["--target", "k7lp-kisscurl"],
                found=dict(FOUND, **{"k7lp-kisscurl": fws(w21z)}),
                env={},
            )

    def test_firmware_line_of_a_target_only_by_fw(self):
        # W20P runs on W20L's target with its own board (model_boards' firmware): the target's
        # default stays W20L, whose firmware boots the chip's default board; W20P only with --fw
        _, sel = regress.parse(["--target", "k6lp-jhericurl"], found=FOUND, env={})
        self.assertEqual(sel, [("k6lp-jhericurl", W20L)])
        _, sel = regress.parse(["--fw", W20P], found=FOUND, env={})
        self.assertEqual(dict(sel)["k6lp-jhericurl"], W20P)

    def test_bring_up_firmware_runs_in_an_instance_of_its_own(self):
        # a development VM is bound to one firmware: W21Z's lane cannot use W21P's instance
        w21z = "03.20.25.01-HE_PJT_W21Z_AFADATAA"
        self.assertEqual(regress.instance_id("k7lp-kisscurl", W21P), "k7lp-kisscurl")
        # and so does another line of a target, bring-up or not: W20P's on W20L's k6lp-jhericurl
        self.assertEqual(regress.instance_id("k6lp-jhericurl", W20L), "k6lp-jhericurl")
        self.assertEqual(regress.instance_id("k6lp-jhericurl", W20P), "k6lp-jhericurl-w20p")
        self.assertEqual(regress.instance_id("k7lp-kisscurl", w21z), "k7lp-kisscurl-w21z")

    def test_viewer_graphics_only(self):
        a, _ = regress.parse(["--viewer", "--tv"], found=FOUND, env={})
        self.assertTrue(a.viewer)
        with self.assertRaises(regress.Usage):
            regress.parse(["--viewer", "--headless"], found=FOUND, env={})

    def test_unknown_target(self):
        with self.assertRaises(regress.Usage):
            regress.parse(["--target", "h13-beehive"], found=FOUND, env={})

    def test_fw_chosen(self):
        _, sel = regress.parse(["--target", "h13-afro", "--fw", WT1H_OLD], found=FOUND, env={})
        self.assertEqual(sel, [("h13-afro", WT1H_OLD)])
        with self.assertRaises(regress.Usage):
            regress.parse(["--fw", "05.00.00.01-HE_DTV_W99X_AFAAABAA"], found=FOUND, env={})

    def test_missing_or_ambiguous_firmware(self):
        with self.assertRaises(regress.Usage):
            regress.parse([], found={k: v for k, v in FOUND.items() if k != "m14-beehive"}, env={})
        with self.assertRaises(regress.Usage):
            regress.select([], [], FOUND, default_fw=W16R)  # two WT1H, neither the default
        # a target left out needs no firmware
        _, sel = regress.parse(["--target", "h13-afro"], found={"h13-afro": fws(WT1H)}, env={})
        self.assertEqual(sel, [("h13-afro", WT1H)])

    def test_several_firmwares_the_default_board(self):
        """Of several firmwares of a target, the one that boots the chip's default board: K8HP's
        US board, so its global firmware over its Japanese one (model_id.json region ARIB); two
        that both boot it stay ambiguous."""
        us, jp = "04.60.85.01-HE_DTV_W22H_AFADATAA", "04.60.85.01-HE_DTV_W22H_AFADJAAA"

        def model_id(fw):
            return {"region": "ARIB" if os.path.basename(fw) == jp else "GLOBAL"}

        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(regress.probe, "model_id", model_id),
        ):
            for n, pak in ((us, "otncabi-global.pak"), (jp, "otncabi-arib.pak")):
                os.makedirs(os.path.join(d, n))
                open(os.path.join(d, n, pak), "w").close()
            found = {"k8hp-mullet": fws(jp, us, d=d)}
            _, sel = regress.parse(["--target", "k8hp-mullet"], found=found, env={})
            self.assertEqual(sel, [("k8hp-mullet", us)])
            _, sel = regress.parse(["--target", "k8hp-mullet", "--fw", jp], found=found, env={})
            self.assertEqual(sel, [("k8hp-mullet", jp)])
            us2 = "04.60.90.01-HE_DTV_W22H_AFADATAA"
            os.makedirs(os.path.join(d, us2))
            with self.assertRaisesRegex(regress.Usage, "several firmwares for k8hp-mullet"):
                regress.parse(
                    ["--target", "k8hp-mullet"],
                    found={"k8hp-mullet": fws(jp, us, us2, d=d)},
                    env={},
                )

    def test_find_firmwares(self):
        """A firmware is listed under the target it resolves to (probe.firmware_target: the release its
        rootfs names); one that resolves to none is not listed."""
        releases = {
            WT1H: "afro",
            W16R: "dreadlocks",
            W17H: "goldilocks",
            "04.63.25.01-HE_DTV_W20L_AFAAJAAA": "jhericurl",
        }

        def release(d):
            if not os.path.isfile(os.path.join(d, "rootfs.pak")):
                return None, "no rootfs.pak"
            return releases[os.path.basename(d)], "rootfs.pak's etc/starfish-release"

        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(regress.probe, "firmware_release", release),
        ):
            for n in (WT1H, W16R, W17H, "04.63.25.01-HE_DTV_W20L_AFAAJAAA", "notes"):
                os.makedirs(os.path.join(d, "a", n))
                open(os.path.join(d, "a", n, "rootfs.pak"), "w").close()
            os.makedirs(os.path.join(d, "b", W15M))  # no rootfs.pak: not a firmware
            # W17H's rootfs names goldilocks, which MODELS has no W17H row for
            self.assertEqual(
                regress.find_firmwares(
                    [os.path.join(d, "a"), os.path.join(d, "b"), "/nonexistent"]
                ),
                {
                    "h13-afro": fws(WT1H, d=os.path.join(d, "a")),
                    "m2-dreadlocks": fws(W16R, d=os.path.join(d, "a")),
                    "k6lp-jhericurl": fws(W20L, d=os.path.join(d, "a")),
                },
            )


class ArgsTest(unittest.TestCase):
    def test_environment(self):
        a, _ = regress.parse(
            [],
            found=FOUND,
            env={"REGRESS_HOST": "host2", "NET_LINK": "off", "LAYERS": "normal,gl,rootssh"},
        )
        self.assertEqual((a.hosts, a.dest), (["host2"], "beanjar"))
        self.assertEqual(
            a.vm_env,
            {
                "LAYERS": "normal,gl,rootssh",
                "DISPLAY_BACKEND": "dbus",
                "NET_LINK": "off",
                "NET_MODE": "direct",
            },
        )

    def test_no_host_means_local(self):
        # no built-in host name: without --host and REGRESS_HOST the run boots on this machine
        with mock.patch.dict(os.environ, {}, clear=True):
            a, _ = _parse([], found=FOUND, env={})
            self.assertEqual((a.hosts, a.local), ([], True))
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                _parse(["--local"], found=FOUND, env={})
            a, _ = _parse(["--host", "tv-host"], found=FOUND, env={"REGRESS_HOST": "other"})
            self.assertEqual((a.hosts, a.local), (["tv-host"], False))
            a, _ = _parse([], found=FOUND, env={"REGRESS_HOST": "other"})
            self.assertEqual((a.hosts, a.local), (["other"], False))

    def test_host_local_means_this_machine(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            a, _ = _parse(["--host", "local"], found=FOUND, env={"REGRESS_HOST": "other"})
            self.assertEqual((a.hosts, a.local), ([], True))
            a, _ = _parse([], found=FOUND, env={"REGRESS_HOST": "local"})
            self.assertEqual((a.hosts, a.local), ([], True))
            for argv, env in (
                (["--host", "local,pi"], {}),
                (["--host", "pi", "--host", "local"], {}),
                ([], {"REGRESS_HOST": "local pi"}),
            ):
                with self.assertRaises(regress.Usage):
                    _parse(argv, found=FOUND, env=env)

    def test_host_local_overrides_hosts_in_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "regress.local.toml")
            with open(path, "w") as f:
                f.write('hosts = ["pi"]\n')
            with mock.patch.object(regress, "config_path", lambda top=None: path):
                a, _ = _parse_with_host([NO_HOST], found=FOUND, env={})
                self.assertEqual(a.hosts, ["pi"])
                a, _ = _parse_with_host(["--host", "local"], found=FOUND, env={})
                self.assertEqual((a.hosts, a.local), ([], True))

    def test_several_hosts(self):
        a, _ = _parse(
            ["--host", "pi", "--host", "rock1,rock2", "--host", "pi"], found=FOUND, env={}
        )
        self.assertEqual(a.hosts, ["pi", "rock1", "rock2"])  # in order, once each
        a, _ = _parse([], found=FOUND, env={"REGRESS_HOST": "pi, rock1 rock2"})
        self.assertEqual(a.hosts, ["pi", "rock1", "rock2"])
        a, _ = _parse(["--host", "rock1"], found=FOUND, env={"REGRESS_HOST": "pi,rock2"})
        self.assertEqual(a.hosts, ["rock1"])  # --host wins

    def test_sync_command_is_explicit(self):
        a, _ = _parse([], found=FOUND, env={"REGRESS_HOST": "h"})
        self.assertEqual(a.sync, "")
        a, _ = _parse([], found=FOUND, env={"REGRESS_HOST": "h", "REGRESS_SYNC": "my-sync"})
        self.assertEqual(a.sync, "my-sync")

    def test_headless_environment(self):
        a, _ = regress.parse(["--headless"], found=FOUND, env={})
        self.assertEqual(a.mode, "headless")
        self.assertEqual(
            a.vm_env,
            {
                "LAYERS": "normal,headless",
                "DISPLAY_BACKEND": "none",
                "NET_LINK": "nat",
                "NET_MODE": "direct",
            },
        )
        # instances: -j 2 by default; MEM the target's
        a, _ = regress.parse(
            ["--headless", "-j", "1"], found=FOUND, env={}
        )  # one VM, still an instance
        self.assertEqual(
            a.vm_env,
            {
                "LAYERS": "normal,headless",
                "DISPLAY_BACKEND": "none",
                "NET_LINK": "nat",
                "NET_MODE": "direct",
            },
        )
        a, _ = regress.parse(
            ["--headless", NO_HOST], found=FOUND, env={"ACCEL": "tcg", "NET_LINK": "off"}
        )
        self.assertEqual(
            a.vm_env,
            {
                "LAYERS": "normal,headless",
                "DISPLAY_BACKEND": "none",
                "ACCEL": "tcg",
                "NET_LINK": "off",
                "NET_MODE": "direct",
            },
        )
        self.assertEqual(regress.parse([], found=FOUND, env={})[0].mode, "graphics")

    def test_start_env_leaves_no_setting_to_the_vm(self):
        """Every launcher setting a lane does not choose is given empty (the launcher's default), so a
        target's development VM cannot bring back an earlier run's (AUDIO=dbus from a graphics run)."""
        a, _ = regress.parse(["--headless"], found=FOUND, env={})
        env = regress.start_env(a, WT1H)
        self.assertEqual(
            {k: env[k] for k in regress.LAUNCHER_DEFAULTED},
            dict.fromkeys(regress.LAUNCHER_DEFAULTED, ""),
        )
        self.assertEqual(
            (env["LAYERS"], env["DISPLAY_BACKEND"], env["NET_LINK"], env["NET_MODE"]),
            ("normal,headless", "none", "nat", "direct"),
        )
        self.assertNotIn("MAC", env)  # the VM's identity is kept
        a, _ = regress.parse(["--headless"], found=FOUND, env={"MEM": "2048", "AUDIO": "none"})
        env = regress.start_env(a, WT1H)
        self.assertEqual((env["MEM"], env["AUDIO"], env["SMP"]), ("2048", "none", ""))

    def test_time_scale(self):
        # the run's deadlines take the launcher's factor for the VM host's accelerator: a run without a host is
        # this machine's (TCG on x86), the Pi KVM, ACCEL as given
        scale = regress.qemu.TIME_SCALE
        self.assertEqual(scale, {"kvm": 1, "tcg": 4})
        # a userland under qemu-user is translated as under TCG, whatever runs the kernel
        self.assertEqual(regress.qemu.time_scale("kvm", "qemu-user"), 4)
        self.assertEqual(regress.qemu.time_scale("kvm", "native"), 1)
        for argv, env, accel, timeout in (
            ([NO_HOST], {}, regress.qemu.default_accel(), 300),
            ([NO_HOST], {"ACCEL": "tcg"}, "tcg", 300),
            ([], {}, "kvm", 300),
            (["--timeout", "100"], {"ACCEL": "tcg"}, "tcg", 100),
        ):
            a, _ = regress.parse(argv, found=FOUND, env=env)
            self.assertEqual(
                (a.accel, a.scale, a.timeout), (accel, scale[accel], timeout * scale[accel])
            )

    def test_guest_kernel(self):
        """GUEST_KERNEL passes through to the launcher, given empty when not set (a development VM
        never keeps an earlier run's), and a run on this machine's deadlines take the accelerator the
        launcher picks for it: KVM for the x86-64 kernel on an x86-64 host that can open /dev/kvm,
        with TCG's factor, as its userland runs under qemu-user."""
        a, _ = regress.parse([NO_HOST, "--headless"], found=FOUND, env={"GUEST_KERNEL": "x86-64"})
        self.assertEqual(regress.start_env(a, WT1H)["GUEST_KERNEL"], "x86-64")
        a, _ = regress.parse([NO_HOST, "--headless"], found=FOUND, env={})
        self.assertEqual(regress.start_env(a, WT1H)["GUEST_KERNEL"], "")
        with (
            mock.patch.object(regress.qemu.platform, "machine", return_value="x86_64"),
            mock.patch.object(regress.qemu.os, "access", return_value=True),
        ):
            a, _ = regress.parse([NO_HOST], found=FOUND, env={"GUEST_KERNEL": "x86-64"})
            self.assertEqual((a.accel, a.scale), ("kvm", 4))
            a, _ = regress.parse([NO_HOST], found=FOUND, env={})
            self.assertEqual((a.accel, a.scale), ("tcg", 4))
            a, _ = regress.parse(
                [NO_HOST], found=FOUND, env={"GUEST_KERNEL": "x86-64", "ACCEL": "tcg"}
            )
            self.assertEqual((a.accel, a.scale), ("tcg", 4))

    def test_bad_values(self):
        for argv in (
            ["--timeout", "0"],
            ["--settle", "-1"],
            ["--run", "../x"],
            ["--run", "a;touch /tmp/oops"],
        ):
            with self.assertRaises(regress.Usage):
                regress.parse(argv, found=FOUND, env={})


class BroadcastOptionTest(unittest.TestCase):
    """--broadcast: the board of another broadcast standard, a SKIP where the chip has none."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fw = tmp.name  # a global firmware: no model_id.json, the chip's own boards decide

    def choice(self, target, want):
        return regress.broadcast_choice(target, "fw", want, self.fw)

    def test_option_parsed(self):
        a, _ = regress.parse(["--broadcast", "dvb"], found=FOUND, env={})
        self.assertEqual(a.broadcast, "dvb")
        a, _ = regress.parse([], found=FOUND, env={})
        self.assertIsNone(a.broadcast)

    def test_bad_standard_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            regress.parse(["--broadcast", "pal"], found=FOUND, env={})

    def test_other_board_is_chosen(self):
        self.assertEqual(self.choice("k24-ponytail", "dvb"), ("dvb", ""))
        self.assertEqual(self.choice("o22-ponytail", "arib"), ("arib", ""))

    def test_the_targets_own_board_needs_no_choice(self):
        self.assertEqual(self.choice("k24-ponytail", "atsc"), ("", ""))

    def test_no_such_board_skips_naming_the_boards(self):
        chosen, why = self.choice("k24-ponytail", "arib")
        self.assertEqual(chosen, "")
        self.assertIn("no arib board for k24-ponytail", why)
        self.assertIn("its boards: atsc, dvb", why)

    def test_firmware_of_one_standard_has_no_other(self):
        with mock.patch.object(regress.targets, "firmware_broadcast", return_value="dvb"):
            chosen, why = self.choice("k24-ponytail", "atsc")
        self.assertEqual(chosen, "")
        self.assertIn("its boards: dvb", why)

    def test_launcher_gets_it_per_target(self):
        a, _ = regress.parse(["--broadcast", "dvb"], found=FOUND, env={})
        a.broadcast_of = {"k24-ponytail": "dvb"}
        self.assertEqual(regress.start_env(a, WT1H, target="k24-ponytail")["BROADCAST"], "dvb")
        self.assertEqual(regress.start_env(a, WT1H, target="o22-queue")["BROADCAST"], "")
        # without the option the launcher's own choice, never a development VM's stored one
        a, _ = regress.parse([], found=FOUND, env={})
        self.assertEqual(regress.start_env(a, WT1H)["BROADCAST"], "")

    def test_instance_command_carries_the_choice(self):
        ic = regress.tvsuite.instance_command
        self.assertEqual(
            ic("a", "dbus"), "LAYERS=a DISPLAY_BACKEND=dbus python3 tests/regress/instance.py"
        )
        self.assertIn("BROADCAST=dvb ", ic("a", "dbus", "dvb"))
        self.assertIn("BROADCAST= python3", ic("a", "dbus", ""))  # none chosen: clears a stale one
        self.assertIn("BROADCAST=dvb ", regress.tvsuite.check_command("x.py", broadcast="dvb"))

    def test_instance_setup_writes_vm_toml(self):
        from beanjar.vm import config as vm_config

        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        toml = os.path.join(d, "vm.toml")
        src = os.path.join(TOP, "tests", "regress", "instance.py")

        def run(**env):
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch("beanjar.runtime.development.locations", return_value=(d, d)),
            ):
                for k in ("BROADCAST",):
                    if k not in env:
                        os.environ.pop(k, None)
                with contextlib.redirect_stdout(io.StringIO()):
                    runpy.run_path(src)
            return vm_config.read(toml)

        vm_config.write(toml, {"smp": 4})
        self.assertEqual(run(BROADCAST="dvb")["broadcast"], "dvb")
        self.assertEqual(run(BROADCAST="dvb")["broadcast"], "dvb")
        self.assertNotIn("broadcast", run(BROADCAST=""))
        run(BROADCAST="atsc")
        self.assertEqual(run().get("broadcast"), "atsc")  # unset: left as it is

    def test_tuner_lane_plans_the_chosen_standard(self):
        st = regress.tvsuite.lane_states("k24-ponytail")
        wired = {**regress.tvsuite.lane_wiring("k24-ponytail"), "tuner": True}
        for std in ("atsc", "dvb"):
            _, _, _, keys = regress.tvsuite.lane_plan("tuner", "k24-ponytail", st, wired, True, std)
            self.assertEqual(list(keys), [f"tuner.{std}"])


def _git(top, *args):
    return subprocess.run(
        ["git", "-C", top, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


class SourceTest(unittest.TestCase):
    """What a run tests: a commit's public or whole tree, or this checkout as it is."""

    def test_tree_arguments(self):
        for argv, tree, pin in (
            ([], "public", "HEAD"),  # over ssh: HEAD's public tree by default
            (["--commit", "abc123"], "public", "abc123"),
            (["--private-tree"], "private", "HEAD"),
            (["--private-tree", "--commit", "abc123"], "private", "abc123"),
            (["--working-tree"], "working-tree", None),
            ([NO_HOST], None, None),
            (["--no-sync"], None, None),
        ):
            a, _ = regress.parse(argv, found=FOUND, env={})
            self.assertEqual((a.tree, a.pin), (tree, pin), argv)
        for argv in (
            ["--commit", "HEAD", "--working-tree"],
            ["--private-tree", "--working-tree"],
            [NO_HOST, "--commit", "HEAD"],
            [NO_HOST, "--private-tree"],
            [NO_HOST, "--working-tree"],
            ["--no-sync", "--commit", "HEAD"],
            ["--no-sync", "--working-tree"],
            ["--commit", ""],
        ):
            with self.assertRaises(regress.Usage, msg=argv):
                regress.parse(argv, found=FOUND, env={})

    def repo(self, machinery=False):
        """A repository with a private path; machinery: with the publishing machinery (this
        checkout's scripts/publish/sync.py and a paths.txt), as the private repository has."""
        top = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", top])
        _git(top, "init", "-q")
        _git(top, "config", "user.email", "t@example.invalid")
        _git(top, "config", "user.name", "t")
        _git(top, "config", "commit.gpgSign", "false")
        tree = {"pub/a.txt": "a\n", "private/notes.md": "n\n"}
        if machinery:
            if not os.path.exists(os.path.join(TOP, "scripts", "publish", "sync.py")):
                self.skipTest("the public repository: no scripts/publish/sync.py")
            with open(os.path.join(TOP, "scripts", "publish", "sync.py")) as f:
                tree["scripts/publish/sync.py"] = f.read()
            tree[".github/publish/paths.txt"] = "pub/**\n"
        for name, text in tree.items():
            os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
            with open(os.path.join(top, name), "w") as f:
                f.write(text)
        _git(top, "add", "-A")
        _git(top, "commit", "-q", "-m", "one")
        return top

    def args(self, **kw):
        a = dict(hosts=["h"], no_sync=False, pin="HEAD", tree="public", dry_run=False)
        a.update(kw)
        return argparse.Namespace(**a)

    def test_source_and_dirty(self):
        top = self.repo()
        head = _git(top, "rev-parse", "HEAD")
        with mock.patch.object(regress, "TOP", top):
            src = regress.source(self.args())
            self.assertEqual(
                src,
                {
                    "commit": head,
                    "tree": "public",
                    "pinned": True,
                    "filtered": False,
                    "host_commit": None,
                    "dirty": False,
                    "hosts": ["h"],
                    "rev": "HEAD",
                },
            )
            with open(os.path.join(top, "new.txt"), "w") as f:
                f.write("x")  # untracked: dirty
            src = regress.source(self.args(pin=None, tree="working-tree"))
            self.assertEqual(
                (src["pinned"], src["dirty"], src["tree"]), (False, True, "working-tree")
            )
            self.assertIn("uncommitted changes", regress.describe(src))
            src = regress.source(self.args(hosts=[], pin=None, tree=None))
            self.assertEqual(src["tree"], "checkout")  # no host: this checkout
            src = regress.source(self.args(no_sync=True, pin=None, tree=None))
            self.assertIsNone(src["commit"])
            self.assertIn("unknown", regress.describe(src))
            with self.assertRaises(RuntimeError):
                regress.source(self.args(pin="no-such-rev"))

    def host_commit(self, top, **kw):
        a = self.args(**kw)
        with mock.patch.object(regress, "TOP", top), contextlib.redirect_stdout(io.StringIO()):
            a.source = regress.source(a)
            regress.make_host_commit(a)
        return a.source

    def test_public_tree_is_filtered(self):
        top = self.repo(machinery=True)
        head = _git(top, "rev-parse", "HEAD")
        src = self.host_commit(top)
        f = src["host_commit"]
        self.assertTrue(src["filtered"])
        self.assertEqual(_git(top, "ls-tree", "-r", "--name-only", f), "pub/a.txt")
        self.assertEqual(_git(top, "rev-parse", f"refs/hosts/{head}"), f)
        self.assertEqual(self.host_commit(top)["host_commit"], f)  # the same each time
        self.assertIn("its public tree", regress.describe(src))

    def test_working_tree_identity_is_made_here_with_its_dirty_marker(self):
        stamp = 'version = "0.1.0+git2.gabc"\ncommit = "' + "a" * 40 + '"\ndirty = true\n'
        runs = []

        def fake_run(cmd, **kw):
            runs.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=stamp, stderr="")

        a = self.args(pin=None, tree="working-tree")
        a.source = {"tree": "working-tree", "commit": "a" * 40}
        with mock.patch.object(regress.subprocess, "run", fake_run):
            regress.make_host_commit(a)
        self.assertEqual(a.source["identity"], stamp)
        self.assertIn("source-version", runs[0])
        self.assertNotIn("--rev", runs[0])  # this checkout, not a commit: dirty is counted
        b = self.args(pin="HEAD", tree="private", dry_run=True)
        b.source = {"tree": "private", "commit": "b" * 40}
        with (
            mock.patch.object(regress.subprocess, "run", fake_run),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            regress.set_identity(b, "b" * 40)
        self.assertEqual(runs[1][runs[1].index("--rev") + 1], "b" * 40)

    def test_sync_outputs_writes_the_identity_after_a_working_tree_sync(self):
        calls = []

        def fake_local(cmd, dry, env=None):
            calls.append(("sync", cmd[0], env["SRC"]))
            return 0

        def fake_host_run(host, cmd, timeout, **kw):
            calls.append(("host", cmd))
            return 0, ""

        stamp = 'version = "0.1.0"\ndirty = true\n'
        a = self.args(tree="working-tree", sync="sync-checkout", dest="beanjar")
        a.source = {"identity": stamp}
        with (
            mock.patch.object(regress, "local", fake_local),
            mock.patch.object(regress.Host, "run", fake_host_run),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(regress.sync_outputs(a, "pi"))
            self.assertEqual([c[0] for c in calls], ["sync", "host"])  # after the sync's --delete
            self.assertEqual(calls[1][1], regress.hostsrc.stamp_cmd(stamp))
            calls.clear()
            b = self.args(tree="public", sync="sync-checkout", dest="beanjar")
            b.source = {"identity": stamp}
            self.assertTrue(regress.sync_outputs(b, "pi"))  # a commit: checkout_cmd writes it
            self.assertEqual([c[0] for c in calls], ["sync"])

    def test_public_repository_sends_the_commit(self):
        # no publishing machinery: every commit there is public
        top = self.repo()
        src = self.host_commit(top)
        self.assertEqual(
            (src["host_commit"], src["filtered"]), (_git(top, "rev-parse", "HEAD"), False)
        )

    def test_private_tree(self):
        top = self.repo(machinery=True)
        head = _git(top, "rev-parse", "HEAD")
        src = self.host_commit(top, tree="private")
        f = src["host_commit"]
        self.assertFalse(src["filtered"])
        self.assertEqual(
            _git(top, "rev-parse", f"{f}^{{tree}}"), _git(top, "rev-parse", "HEAD^{tree}")
        )
        self.assertEqual(_git(top, "log", "-1", "--format=%P", f), "")  # no history
        self.assertEqual(_git(top, "rev-parse", f"refs/hosts/private/{head}"), f)
        self.assertEqual(self.host_commit(top, tree="private")["host_commit"], f)
        self.assertIn("whole tree, private paths included", regress.describe(src))

    def test_dry_run_makes_nothing(self):
        top = self.repo(machinery=True)
        src = self.host_commit(top, dry_run=True)
        self.assertIsNone(src["host_commit"])
        self.assertEqual(_git(top, "for-each-ref", "refs/hosts/"), "")

    def run_dry(self, argv):
        out = io.StringIO()
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={})
        try:
            with (
                contextlib.redirect_stdout(out),
                mock.patch.object(regress, "machine", return_value="x86_64"),
            ):
                rc = regress.main(["-n", *argv, "--target", "h13-afro"])
        finally:
            regress.parse = real
        self.assertEqual(rc, 0)
        return out.getvalue()

    def test_dry_run_public_tree(self):
        text = self.run_dry([])
        head = _git(TOP, "rev-parse", "HEAD")
        DryRunTest.assertInOrder(
            self,
            text,
            [
                "flock -n 9",  # the host's lock first
                "build: guest h13-afro",
                "build: host-arm64",
                f"test -d beanjar-src.git || git init -q --bare beanjar-src.git",
                f"cat-file -e refs/hosts/{head}^{{commit}}",
                f"push -q vmhost:beanjar-src.git +refs/hosts/{head}:refs/hosts/{head}",
                "git checkout -q -f --detach",
                "git clean -q -ffdx -e /.git/ -e /build/ -e /scratch/ -e /tests/regress.local.toml",
                "SRC=none HOST=vmhost DEST=beanjar REGRESS_LOCKED=1 sync-checkout",
                "scripts/build.sh host >",
                "vm-launcher start",
            ],
        )

    def test_dry_run_working_tree(self):
        text = self.run_dry(["--working-tree"])
        self.assertNotIn("beanjar-src.git", text)
        self.assertIn(f"SRC={TOP} HOST=vmhost DEST=beanjar REGRESS_LOCKED=1 sync-checkout", text)
        self.assertIn("flock -n 9", text)  # held all the same
        self.assertIn("source: commit ", text)

    def test_busy_host(self):
        class P:
            def __init__(self, *args, **kw):
                self.stdout = io.StringIO("BUSY\nscripts/regress run other (pid 1 on pc)\n")
                self.stdin = io.StringIO()

            def wait(self, timeout=None):
                return 1

        with mock.patch.object(regress.subprocess, "Popen", P):
            with self.assertRaisesRegex(
                regress.HostBusy, "held by another run: scripts/regress run other"
            ):
                with regress.HostLock("pi", "beanjar", "r", False):
                    pass

    def test_sync_script(self):
        # the PC-side sync is private: the public repository has none
        if not os.path.exists(os.path.join(TOP, "host", "scripts", "sync-pi.sh")):
            self.skipTest("no host/scripts/sync-pi.sh")
        with open(os.path.join(TOP, "host", "scripts", "sync-pi.sh")) as f:
            text = f.read()
        self.assertIn("SRC=${SRC:-$TOP}", text)
        self.assertIn('"$SRC/" "$D/"', text)
        self.assertIn('if [ "$SRC" != none ]', text)
        self.assertIn("REGRESS_LOCKED", text)


class DryRunTest(unittest.TestCase):
    def setUp(self):
        # what is built and checked depends on the machine (guest builds on x86_64 only), and a
        # run on this machine's deadlines on its accelerator: an x86 PC's, TCG
        for pin in (
            mock.patch.object(regress, "machine", return_value="x86_64"),
            mock.patch.object(regress.qemu, "default_accel", return_value="tcg"),
        ):
            pin.start()
            self.addCleanup(pin.stop)

    def dry_run(self, argv):
        out = io.StringIO()
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={})
        try:
            with contextlib.redirect_stdout(out):
                rc = regress.main(argv)
        finally:
            regress.parse = real
        self.assertEqual(rc, 0)
        return out.getvalue()

    def assertInOrder(self, text, order):
        pos = [text.find(s) for s in order]
        self.assertNotIn(-1, pos, text)
        self.assertEqual(pos, sorted(pos), text)

    def test_dry_run(self):
        text = self.dry_run(["-n", "--run", "t1", "--target", "h13-afro,m2-dreadlocks"])
        self.assertFalse(os.path.exists(os.path.join(TOP, "build", "regress", "t1")))
        self.assertInOrder(
            text,
            [
                "hold build/.build.lock shared, exclusive while it builds",
                "flock -n 9",  # the host's lock after the build lock
                f"FW={WT1H} BUILD_LOCKED=1 scripts/build.sh guest",
                "git checkout -q -f --detach",
                "vm-launcher config FIRMWARE_DIRS",
                'pgrep -u "$(id -u)" -ax',
                # the host's own preparation, before its lanes
                "SRC=none HOST=vmhost DEST=beanjar REGRESS_LOCKED=1 sync-checkout",
                "build: host side on vmhost",
                f"FW={WT1H} STATE=none BUILD=0 LAYERS=normal,gl DISPLAY_BACKEND=dbus",
                "TIME_SCALE=1 sh /host/tests/regress/guest.sh boot 300",
                "guest.sh tv-ready 60",
                "guest.sh check-m1 regress-t1-h13-afro-check-m1 10",
                "guest.sh app-calls",
                "guest.sh checklist 0 ",
                "ir-key.py",
                "t1/h13-afro.png",
                "guest.sh idle-cpu 30 1",
                "guest.sh standby-prep",
                "ir-key.py 0x08",
                "standby.py wait 120",
                "standby.py cpu 5",
                "standby.py wake 60",
                "guest.sh resumed",
                "t1/h13-afro-resume.png",
                "host/scripts/vm-launcher stop",
                f"FW={W16R} STATE=none",
            ],
        )
        # one sync, and no firmware sent: the Pi boots from its own collections
        self.assertEqual(text.count("sync-checkout"), 1)
        self.assertNotIn("FW=" + WT1H + " HOST=", text)
        self.assertNotIn("scratch/firmware", text)
        self.assertNotIn("m14-beehive", text)
        self.assertNotIn("k5lp-goldilocks2", text)
        self.assertNotIn("guest.sh ready", text)
        self.assertNotIn("guest.sh tvservice", text)
        lines = table_lines(text)
        self.assertEqual(
            lines[-3].split()[:9],
            [
                "target",
                "mode",
                "boot-done",
                "tv-ready",
                "check-m1",
                "app-calls",
                "checklist",
                "ssh",
                "screenshot",
            ],
        )
        self.assertEqual(lines[-1].split()[:2], ["m2-dreadlocks", "graphics"])
        self.assertIn("t1/m2-dreadlocks.png", lines[-1])

    def test_dry_run_several_hosts(self):
        text = self.dry_run(
            [
                "-n",
                "--headless",
                "--run",
                "t9",
                "--host",
                "pi,rock",
                "--target",
                "h13-afro,m2-dreadlocks,m3-goldilocks",
            ]
        )
        # the same commit to each host, each held and checked on its own
        self.assertInOrder(
            text,
            [
                "[pi] exec 9>>beanjar.lock",
                "[rock] exec 9>>beanjar.lock",
                "push -q pi:beanjar-src.git",
                "[pi] mkdir -p beanjar && cd beanjar",
                "push -q rock:beanjar-src.git",
                "[rock] mkdir -p beanjar && cd beanjar",
                "checking that nothing runs on the VM host pi",
                "checking that nothing runs on the VM host rock",
            ],
        )
        # then each host's own preparation, the hosts side by side
        for host in ("pi", "rock"):
            self.assertInOrder(
                text,
                [
                    f"checking that nothing runs on the VM host {host}",
                    f"HOST={host} DEST=beanjar REGRESS_LOCKED=1 sync-checkout",
                    f"build: host side on {host}",
                ],
            )
        pushed = {line.split()[-1] for line in text.splitlines() if " push -q " in line}
        self.assertEqual(len(pushed), 1)  # the same commit for every host
        for host in ("pi", "rock"):
            self.assertIn(f'[{host}] echo "arch $(uname -m)"', text)  # its traits
            self.assertIn(f"firmware: from {host}'s firmware collections", text)
            self.assertIn(f"checking that nothing runs on the VM host {host}", text)
            self.assertIn(f"{host}: 2 VM(s) at once", text)
        lines = table_lines(text)
        self.assertEqual(lines[-4].split()[-2:], ["host", "result"])
        rows = {line.split()[0]: line.split()[-2] for line in lines[-3:]}
        self.assertEqual(set(rows), {"h13-afro", "m2-dreadlocks", "m3-goldilocks"})
        self.assertTrue(set(rows.values()) <= {"pi", "rock"})
        self.assertIn("4 at once (pi 2, rock 2)", text)

    def test_a_host_that_fails_its_preparation(self):
        # rock's preparation fails: pi runs every target; with pi gone too, the targets say why
        real_side = regress.host_side
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={})
        try:
            for broken, want in (({"rock"}, 0), ({"pi", "rock"}, 4)):  # said, and under "not run:"
                regress.host_side = lambda a, host, files=(), broken=broken: host not in broken
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = regress.main(
                        [
                            "-n",
                            "--headless",
                            "--host",
                            "pi,rock",
                            "--target",
                            "h13-afro,m3-goldilocks",
                        ]
                    )
                text = out.getvalue()
                self.assertEqual(rc, 1)
                self.assertIn("rock: its preparation failed; no target ran there", text)
                self.assertEqual(text.count("got ready (pi, rock failed)"), want, text[-2000:])
                if not want:
                    rows = {line.split()[0]: line.split()[-2] for line in table_lines(text)[-2:]}
                    self.assertEqual(rows, {"h13-afro": "pi", "m3-goldilocks": "pi"})
        finally:
            regress.host_side, regress.parse = real_side, real

    def test_arm64_host_side_built_with_the_guests(self):
        a, sel = regress.parse(
            ["-n", "--headless", "--host", "pi,rock", "--target", "h13-afro"], found=FOUND, env={}
        )
        a.traits = {"pi": CAPABLE, "rock": dict(CAPABLE, toolchain=False)}
        with mock.patch.object(regress, "machine", return_value="x86_64"):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                regress.prepare(a, sel)
        self.assertInOrder(
            out.getvalue(),
            [
                "build: guest h13-afro",
                "build: host-arm64",
                "BUILD_LOCKED=1 scripts/build.sh host-arm64",
            ],
        )
        a.traits = {"x": dict(CAPABLE, arch="x86_64")}
        a.hosts = ["x"]
        with mock.patch.object(regress, "machine", return_value="x86_64"):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                regress.prepare(a, sel)
        self.assertNotIn("host-arm64", out.getvalue())

    def test_host_without_toolchain(self):
        a, sel = regress.parse(
            ["-n", "--headless", "--host", "pi,rock", "--target", "h13-afro"], found=FOUND, env={}
        )
        a.source = {"commit": "0" * 40, "tree": "public", "host_commit": "f" * 40}
        a.traits = {"pi": CAPABLE, "rock": dict(CAPABLE, toolchain=False)}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(regress.prepare(a, sel))
            for host in ("pi", "rock"):
                self.assertTrue(regress.host_tree(a, host))
                self.assertTrue(regress.host_side(a, host))
        text = out.getvalue()
        self.assertIn("build: host side on pi", text)
        self.assertIn(
            "build: none on rock (no toolchain): its host side is build/publish-arm64's", text
        )
        self.assertNotIn("[rock] scripts/build.sh host", text)
        self.assertIn("HOST=rock DEST=beanjar REGRESS_LOCKED=1 sync-checkout", text)  # still synced
        # the published host side is arm64's: a host of another kind cannot use it
        a.traits["rock"] = dict(CAPABLE, toolchain=False, arch="x86_64")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertFalse(regress.prepare(a, sel))
        self.assertIn("rock has no toolchain", out.getvalue())
        self.assertNotIn("sync-checkout", out.getvalue())  # before any sync

    def test_dry_run_skips_targets_without_gl(self):
        real_gl = regress.gl_expected  # every chip has GPU stand-ins now: pretend k5lp has none
        regress.gl_expected = lambda target, top=TOP: target != "k5lp-goldilocks2"
        try:
            text = self.dry_run(["-n", "--run", "t3"])
        finally:
            regress.gl_expected = real_gl
        self.assertIn("k5lp-goldilocks2: SKIP (no gl layer", text)
        self.assertNotIn(f"FW={W19P}", text)  # neither built, synced nor booted
        self.assertIn(f"FW={W18R} STATE=none", text)
        rows = {
            line.split()[0]: line.split()
            for line in table_lines(text)[-len(regress.all_targets()) :]
        }
        self.assertEqual(rows["k5lp-goldilocks2"][-1], "SKIP")
        self.assertEqual(rows["m3-goldilocks"][-1], "PASS")
        # headless, or graphics without the gl layer, runs it
        text = self.dry_run(["-n", "--headless", "--run", "t4", "--target", "k5lp-goldilocks2"])
        self.assertIn(f"FW={W19P} STATE=none", text)
        self.assertNotIn("SKIP (no gl layer", text)
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={"LAYERS": "normal"})
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    regress.main(["-n", "--run", "t5", "--target", "k5lp-goldilocks2"]), 0
                )
        finally:
            regress.parse = real
        self.assertIn(f"FW={W19P} STATE=none BUILD=0 LAYERS=normal ", out.getvalue())

    def test_dry_run_headless(self):
        text = self.dry_run(
            [
                "-n",
                "--headless",
                NO_HOST,
                "--no-build",
                "--run",
                "t2",
                "--target",
                "m3-goldilocks",
            ]
        )
        self.assertFalse(os.path.exists(os.path.join(TOP, "build", "regress", "t2")))
        self.assertInOrder(
            text,
            [
                "[local] for p in qemu-system-aar",
                f"FW={W18R} STATE=none BUILD=0 LAYERS=normal,headless DISPLAY_BACKEND=none",
                "timeout 1200 host/scripts/vm-launcher start",
                "TIME_SCALE=4 sh /host/tests/regress/guest.sh ready 1200",
                "guest.sh check-m1 regress-t2-m3-goldilocks-check-m1 600",
                "guest.sh app-calls",
                "guest.sh tvservice",
                "guest.sh checklist 0x1bc8 ",
                "guest.sh idle-cpu 30 1",
                "guest.sh standby-prep",
                "guest.sh power-off",
                "standby.py wait 480",
                "standby.py cpu 5",
                "standby.py wake 240",
                "guest.sh resumed",
                " 120'",
                "timeout 1200 host/scripts/vm-launcher stop",
            ],
        )  # TCG here: x4
        for graphics in (
            "ir-key.py",
            "dbus-grab.py",
            "home-idle",
            ".png",
            "LAYERS=normal,gl",
            "rsync",
        ):
            self.assertNotIn(graphics, text)
        self.assertIn("[regress] m3-goldilocks: ssh", text)
        lines = table_lines(text)
        self.assertEqual(
            lines[-2].split()[:8],
            [
                "target",
                "mode",
                "core-boot-done",
                "check-m1",
                "app-calls",
                "checklist",
                "ssh",
                "tvservice",
            ],
        )
        self.assertEqual(
            lines[-1].split()[:8],
            ["m3-goldilocks", "headless", "dry", "dry", "dry", "dry", "dry", "dry"],
        )

    def test_dry_run_off_captures_are_per_target(self):
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={"NET_LINK": "off"})
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    regress.main(
                        [
                            "-n",
                            NO_HOST,
                            "--headless",
                            "--no-build",
                            "--run",
                            "capture-dry",
                            "--target",
                            "h13-afro,m3-goldilocks",
                        ]
                    ),
                    0,
                )
        finally:
            regress.parse = real
        text = out.getvalue()
        for target in ("h13-afro", "m3-goldilocks"):
            pcap = f"build/regress/capture-dry/{target}/net.pcap"
            report = f"build/regress/capture-dry/{target}/pcap-lg.txt"
            self.assertIn(f"rm -f {pcap} {report}", text)
            self.assertIn(f"NET_DUMP={pcap} timeout", text)
            self.assertIn(f"pcap-summary.py {pcap} --lg", text)
            self.assertLess(
                text.index(f"NET_DUMP={pcap} timeout"), text.index(f"pcap-summary.py {pcap} --lg")
            )
        self.assertFalse(os.path.exists(os.path.join(TOP, "build/regress/capture-dry")))

    def test_dry_run_ssh_needs_rootssh_and_network(self):
        # the ssh step reaches the guest through the host's forwarded port: only with the rootssh
        # layer and a network (NET_LINK=off forwards none)
        real = regress.parse

        def ssh_run(env):
            regress.parse = lambda argv: real(argv, found=FOUND, env=env)
            try:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(
                        regress.main(
                            [
                                "-n",
                                NO_HOST,
                                "--headless",
                                "--no-build",
                                "--run",
                                "ssh-dry",
                                "--target",
                                "m3-goldilocks",
                            ]
                        ),
                        0,
                    )
            finally:
                regress.parse = real
            return out.getvalue()

        self.assertIn(
            "check-ssh.sh", ssh_run({"NET_MODE": "direct", "LAYERS": "normal,headless,rootssh"})
        )
        self.assertNotIn(
            "check-ssh.sh", ssh_run({"NET_LINK": "off", "LAYERS": "normal,headless,rootssh"})
        )
        self.assertNotIn(
            "check-ssh.sh", ssh_run({"NET_MODE": "direct", "LAYERS": "normal,headless"})
        )

    def test_dry_run_ssh_address_per_instance(self):
        # lanes at once forward root SSH on the stock port of their own addresses (each instance's
        # slot), and each check asks its instance's VM for its address
        real = regress.parse
        regress.parse = lambda argv: real(
            argv, found=FOUND, env={"NET_MODE": "direct", "LAYERS": "normal,headless,rootssh"}
        )
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    regress.main(
                        [
                            "-n",
                            NO_HOST,
                            "--headless",
                            "--no-build",
                            "-j",
                            "2",
                            "--run",
                            "ssh-ports",
                            "--target",
                            "h13-afro,m3-goldilocks",
                        ]
                    ),
                    0,
                )
        finally:
            regress.parse = real
        text = out.getvalue()
        self.assertNotIn("SSH_PORT", text)
        self.assertFalse(hasattr(regress, "ssh_port"))
        for target in ("h13-afro", "m3-goldilocks"):
            self.assertIn(
                f"[local {target}] IDENT=$(host/scripts/vm-launcher config IDENTITY) && "
                "HOST=$(host/scripts/vm-launcher config ADDRESS) && "
                "HOST=$HOST tests/regress/rootssh/check-ssh.sh",
                text,
            )

    def test_remote_capture_checked_before_copy(self):
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={"NET_LINK": "off"})
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    regress.main(
                        [
                            "-n",
                            "--headless",
                            "-j",
                            "1",
                            "--no-build",
                            "--no-sync",
                            "--run",
                            "remote-capture",
                            "--target",
                            "h13-afro",
                        ]
                    ),
                    0,
                )
        finally:
            regress.parse = real
        text = out.getvalue()
        capture = "build/regress/remote-capture/h13-afro/net.pcap"
        self.assertIn(f"NET_DUMP={capture}", text)
        self.assertIn(f"pcap-summary.py {capture} --lg", text)
        self.assertIn("rsync -a vmhost:beanjar/build/regress/remote-capture/", text)
        self.assertInOrder(
            text,
            [
                "host/scripts/vm-launcher stop >",
                f"pcap-summary.py {capture} --lg",
                "rsync -a vmhost:beanjar/build/regress/remote-capture/",
            ],
        )
        self.assertNotIn(f"NET_DUMP={TOP}", text)

    def test_dry_run_tv(self):
        """--tv: the boot, then the TV suite's luna-info and network (the VM host's server around
        the latter), and nothing of the boot checks; NET_LINK=nat NET_MODE=direct."""
        text = self.dry_run(
            [
                "-n",
                "--tv",
                "--headless",
                NO_HOST,
                "--no-build",
                "--run",
                "t6",
                "--target",
                "m3-goldilocks",
                "--tv-steps",
                "luna-info,network,apps",
            ]
        )
        self.assertInOrder(
            text,
            [
                "NET_LINK=nat",
                "NET_MODE=direct",
                "timeout 1200 host/scripts/vm-launcher start",
                "tests/regress/tv.sh",
                "guest.sh ready 1200",
                "guest.sh luna-info",
                "host/scripts/vm-launcher guest-service python3 tests/regress/http-token.py 10.0.2.254 ",
                "getent ahostsv4 example.com",
                "guest.sh network http://10.0.2.254:",
                "kill $(cat build/regress/t6/m3-goldilocks/http-server.pid)",
                "timeout 1200 host/scripts/vm-launcher stop",
            ],
        )
        for boot in (
            "check-m1",
            "app-calls",
            "checklist",
            "guest.sh standby",
            "guest.sh tvservice",
        ):
            self.assertNotIn(boot, text)
        self.assertEqual(
            table_lines(text)[-2].split()[:5],
            ["target", "mode", "core-boot-done", "luna-info", "network"],
        )
        # headless apps: every app, Settings first (none can stay up there: launched, a look after a
        # pause, closed); no keys, screenshot or test app
        self.assertInOrder(
            text,
            [
                "guest.sh network",
                "guest.sh app-launch com.palm.app.settings",
                "headless 0'",
                "sleep 20",
                "guest.sh app-state headless",
                "guest.sh app-close com.palm.app.settings",
                "guest.sh app-launch com.webos.app.livetv",
                "guest.sh app-close com.webos.app.livetv",
                "guest.sh app-launch com.webos.app.hdmi1",
                "timeout 1200 host/scripts/vm-launcher stop",
            ],
        )
        for graphics in ("ir-key.py", "dbus-grab.py", "ares-package", "app-install"):
            self.assertNotIn(graphics, text)
        # the default suite leaves the stock apps out (apps only when --tv-steps names it); the
        # test app is still installed for the steps that need it
        text = self.dry_run(
            ["-n", "--tv", "--run", "t7", "--target", "h13-afro", "--no-build", "--no-sync"]
        )
        self.assertNotIn("guest.sh app-launch com.palm.app.settings", text)
        self.assertInOrder(text, ["guest.sh network", "guest.sh app-install", "h13-afro: draw"])
        steps = "luna-info,network,apps,tee,draw,histogram,gles,audio,web,smp,ndl"
        text = self.dry_run(
            ["-n", "--tv", "--run", "t7", "--target", "h13-afro", "--no-build", "--no-sync"]
            + ["--tv-steps", steps]
        )
        self.assertInOrder(
            text,
            [
                "make-clips.sh --web build/regress/t7/tvapp",
                "ares-package -o build/regress/t7/tvapp-pkg build/regress/t7/tvapp",
                "rsync -a build/regress/t7/tvsuite.ipk vmhost:beanjar/build/regress/t7/tvsuite.ipk",
                "LAYERS=normal,gl,devmode",
                "NET_LINK=nat",
                "NET_MODE=direct",
                "guest.sh boot 300",
                "guest.sh luna-info",
                "guest.sh network",
                "guest.sh app-install /mnt/host/out/regress/tvsuite.ipk com.example.tvsuite",
                "guest.sh app-launch com.palm.app.settings '\"'\"'{}'\"'\"' graphics 40",
                "guest.sh app-close com.palm.app.settings 20",
                # webOS 1's launcher: HOME, the screen settled after it, its facts; the keys, the
                # screen settled after them and taken
                "dbus-grab.py --settle 1.5 --then 'python3 tests/regress/ir-key.py 0x7c' - 8",
                "guest.sh app-state",
                "--then 'python3 tests/regress/ir-key.py 0x41 0x41 0x6 0x7 0x40' "
                "build/regress/t7/h13-afro/apps/",
                "h13-afro: web",
                "host/scripts/vm-launcher stop",
            ],
        )
        text = self.dry_run(
            [
                "-n",
                "--tv",
                "--run",
                "t8",
                "--target",
                "h13-afro",
                "--no-build",
                "--no-sync",
                "--tv-steps",
                "draw",
            ]
        )
        self.assertNotIn("guest.sh luna-info", text)
        self.assertIn("app-install", text)
        self.assertNotIn("app-remove", text)  # the lane's state goes with it: never removed
        with self.assertRaises(regress.Usage):
            regress.parse(["--tv", "--headless", "--tv-steps", "draw"], found=FOUND, env={})

    def test_dry_run_smp_installs_where_the_app_drives_the_api(self):
        """smp: installed and run where the expected table says the app drives the firmware's
        library, the newer ABI (m2-dreadlocks) or the older (h13-afro: webOS 1); the SKIP of a
        library with neither is in test_tvsuite (SmpTest.test_plan)."""
        for run, target in (("t9", "h13-afro"), ("t10", "m2-dreadlocks")):
            text = self.dry_run(
                [
                    "-n",
                    "--tv",
                    "--run",
                    run,
                    "--target",
                    target,
                    "--no-build",
                    "--no-sync",
                    "--tv-steps",
                    "smp",
                ]
            )
            self.assertIn(
                "guest.sh app-install /mnt/host/out/regress/smpcheck.ipk com.example.smpcheck", text
            )
            self.assertNotIn("SKIP smp smp.frameready", text)

    def test_tv_needs_direct(self):
        with self.assertRaises(regress.Usage):
            regress.parse(["--tv"], found=FOUND, env={"NET_MODE": "mitm"})
        with self.assertRaises(regress.Usage):
            regress.parse(["--tv"], found=FOUND, env={"NET_LINK": "off"})
        with self.assertRaisesRegex(regress.Usage, "NET_LINK"):
            regress.parse(["--headless"], found=FOUND, env={"NET": "direct"})
        a, _ = regress.parse(["--tv", "--headless"], found=FOUND, env={"NET_MODE": "direct"})
        self.assertEqual((a.vm_env["NET_LINK"], a.vm_env["NET_MODE"]), ("nat", "direct"))

    def test_dry_run_ndl_plays_the_newest_api_and_lgnc(self):
        """ndl: installed, then one launch for each API the expected table gives (m3-goldilocks: NDL
        v1, then LGNC), each recording the card."""
        text = self.dry_run(
            [
                "-n",
                "--tv",
                "--run",
                "t11",
                "--target",
                "m3-goldilocks",
                "--no-build",
                "--no-sync",
                "--tv-steps",
                "ndl",
            ]
        )
        self.assertInOrder(
            text,
            [
                "tests/regress/ndl/pack.sh",
                "guest.sh app-install /mnt/host/out/regress/ndlcheck.ipk com.example.ndlcheck",
                "capture.py start build/regress/t11/m3-goldilocks/ndl/ndl1/card.wav",
                '{"api":"ndl1","run":',
                "capture.py start build/regress/t11/m3-goldilocks/ndl/lgnc/card.wav",
                '{"api":"lgnc","run":',
            ],
        )

    def test_dry_run_full_tv_prints_the_media_set(self):
        """The full graphics TV run says which target covers each release; a set's target taken
        for the media steps only runs those."""
        text = self.dry_run(["-n", "--tv", "--run", "t12", "--no-build", "--no-sync"])
        self.assertIn("media steps audio/web/smp/ndl\nrelease", text)
        self.assertIn("lm18a-goldilocks", text)
        self.assertIn("for the media steps only: ", text)
        self.assertIn(
            "o22n2-spacebuns", text.split("for the media steps only: ")[1].splitlines()[0]
        )
        spacebuns = text[text.index("o22n2-spacebuns: start") :]
        self.assertIn("o22n2-spacebuns: ndl", spacebuns)
        self.assertNotIn("o22n2-spacebuns: luna-info", spacebuns)

    TIMED = [
        "-n",
        "--tv",
        "--no-build",
        "--no-sync",
        "--run",
        "t13",
        "--target",
        "m3-goldilocks",
        "--tv-steps",
        "network,apps,draw,audio,web,smp,ndl,tuner",
    ]

    def test_dry_run_apps_once(self):
        """Each test app is installed once, before the first step that needs one, and never removed
        (the lane's state goes with its end); the logs are named by app."""
        text = self.dry_run(self.TIMED)
        for app in ("tvsuite", "smpcheck", "ndlcheck"):
            self.assertEqual(text.count(f"guest.sh app-install /mnt/host/out/regress/{app}.ipk"), 1)
            self.assertIn(
                f"--save install-{app} app-install", text
            )  # m3-goldilocks/install-NAME.txt
        self.assertInOrder(
            text,
            [
                "m3-goldilocks: network",
                "guest.sh app-install /mnt/host/out/regress/tvsuite.ipk",
                "guest.sh app-install /mnt/host/out/regress/smpcheck.ipk",
                "guest.sh app-install /mnt/host/out/regress/ndlcheck.ipk",
                "m3-goldilocks: apps",
                "m3-goldilocks: web",
                "m3-goldilocks: smp",
                "m3-goldilocks: ndl",
                "m3-goldilocks: tuner",
            ],
        )

    def test_dry_run_summary_timing(self):
        """The summary has a timing table after the grid: the target's steps, a remainder and a
        total, then the run's own phases."""
        text = self.dry_run(self.TIMED)
        self.assertLess(text.index("\nm3-goldilocks "), text.index("\ntiming (seconds):"))
        summary = text[text.index("\ntiming (seconds):") :]
        self.assertLess(summary.index("\n\nwall "), len(summary))
        target, run = summary.split("\n  run\n")
        for step in (
            "start",
            "boot",
            "network",
            "install tvsuite",
            "web",
            "smp",
            "ndl",
            "stop",
            "device-census",
            "(remainder)",
            "total",
        ):
            self.assertRegex(target, rf"(?m)^ +{re.escape(step)} +[\d.]+ s$")
        for phase in ("host-commit", "build", "placement", "targets", "(remainder)", "total"):
            self.assertRegex(run, rf"(?m)^ +{re.escape(phase)} +[\d.]+ s$")


class GlTest(unittest.TestCase):
    def test_targets_with_gl(self):
        # From the chip tables: vendor stand-ins or standard EGL ABI; lm14 and the test guest's
        # virt have no soc layer
        self.assertEqual(
            {p: regress.gl_expected(p) for p in regress.all_targets()},
            {p: p not in ("lm14-netcast45", "virt-testguest") for p in regress.all_targets()},
        )

    def test_table_parsed(self):
        with tempfile.TemporaryDirectory() as d:
            for chip, text in (
                ("a", "gl_vendor_stubs = []\ngl_vendor_gl = ''\n"),
                ("b", "gl_vendor_stubs = ['IMGegl',\n  'srv_um']\ngl_vendor_gl = ''\n"),
                ("c", "gl_vendor_stubs = []\ngl_vendor_gl = 'mali'\n"),
                ("d", "soc = 1\n"),
                ("f", "gl_vendor_stubs = []\ngl_vendor_gl = ''\ngl_standard_abi = true\n"),
            ):
                os.makedirs(os.path.join(d, "guest", "layers", "soc", chip))
                with open(os.path.join(d, "guest", "layers", "soc", chip, "meson.build"), "w") as f:
                    f.write(text)
            self.assertEqual(
                [regress.gl_expected(c + "-x", d) for c in "abcf"], [False, True, True, True]
            )
            # a chip whose file does not say takes its base's value
            os.makedirs(os.path.join(d, "guest", "layers", "soc", "e"))
            with open(os.path.join(d, "guest", "layers", "soc", "e", "meson.build"), "w") as f:
                f.write("gl_vendor_gl = ''\n")
            with open(os.path.join(d, "guest", "layers", "soc", "e", "base"), "w") as f:
                f.write("b\n")
            self.assertTrue(regress.gl_expected("e-x", d))
            with self.assertRaises(ValueError):
                regress.gl_expected("d-x", d)

    def test_missing_gl_layer_fails(self):
        # a target that should have a gl layer and has none is not built: the run stops before booting
        # (the layers resolve as the manager's do: build/components/<component>/selections.json)
        with tempfile.TemporaryDirectory() as d:
            v = "0" * 64
            for f in (
                "build/Image",
                "build/initramfs.cpio.gz",
                f"build/components/gl/variants/{v}/x",
                f"build/components/soc/m2/variants/{v}/x",
            ):
                os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
                open(os.path.join(d, f), "w").close()
            for comp, target in (("gl", "h13-afro"), ("soc/m2", "m2-dreadlocks")):
                with open(
                    os.path.join(d, "build", "components", comp, "selections.json"), "w"
                ) as f:
                    json.dump({target: v}, f)
            real = regress.TOP
            regress.TOP = d
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    a, sel = regress.parse(
                        ["--no-build", "--no-sync", "--target", "h13-afro"], found=FOUND, env={}
                    )
                    self.assertTrue(regress.prepare(a, sel))
                    a, sel = regress.parse(
                        ["--no-build", "--no-sync", "--target", "h13-afro,m2-dreadlocks"],
                        found=FOUND,
                        env={},
                    )
                    self.assertFalse(regress.prepare(a, sel))
            finally:
                regress.TOP = real
            self.assertIn("not built: build/components/gl (m2-dreadlocks)", out.getvalue())


class MediaSetTest(unittest.TestCase):
    def test_every_tested_target(self):
        """The media set is every tested webOS target, in TARGETS order, bring-up ones too."""
        media = regress.media_set()
        tested = [
            regress.targets.name(p)
            for p in regress.targets.all_targets()
            if regress.targets.tested(p) and p[1] in regress.targets.WEBOS_ORDER
        ]
        self.assertEqual(media, tested)
        self.assertGreater(len(media), 50)
        self.assertNotIn("virt-testguest", media)
        self.assertIn("lm18a-goldilocks", media)
        self.assertIn("k8ap-mullet", media)

    def test_matrix_grid(self):
        """A row a release in WEBOS_ORDER, a column a SoC family, a cell the target; with verdicts
        its audio, web, smp and ndl as P, F or S, - when not run; derived from the targets alone."""
        names = regress.media_set()
        grid = regress.media_matrix(names).splitlines()
        self.assertIn("audio/web/smp/ndl", grid[0])
        header = grid[1].split()
        self.assertEqual(header[0], "release")
        chips = {regress.targets.by_name(n)[0] for n in names}
        self.assertEqual(sorted(header[1:]), sorted(chips))
        rels = [row.split()[0] for row in grid[2:]]
        self.assertEqual(rels, [r for r in regress.targets.WEBOS_ORDER if r in rels])
        self.assertEqual(set(rels), {regress.targets.by_name(n)[1] for n in names})
        body = "\n".join(grid[2:])
        for n in names:
            self.assertIn(n, body)
        # a cell sits under its chip, on its release's row
        col = grid[1].index("lm18a")
        row = next(r for r in grid[2:] if r.startswith("goldilocks "))
        self.assertTrue(row[col:].startswith("lm18a-goldilocks"))
        # verdicts
        verdicts = {
            "lm18a-goldilocks": dict(audio="FAIL", web="PASS", smp="SKIP", ndl="TIMEOUT"),
            "h13-afro": dict(audio="PASS"),
        }
        text = regress.media_matrix(names, verdicts)
        self.assertIn("lm18a-goldilocks FPSF", text)
        self.assertIn("h13-afro P---", text)
        self.assertIn("k8ap-mullet ----", text)
        gaps = regress.media_matrix(
            names,
            {"k8hp-queue": dict(audio="PASS", web="GAP", smp="SKIP", ndl="PASS")},
            {"k8hp-queue": {"ndl"}},
        )
        self.assertIn("k8hp-queue PfSp", gaps)
        self.assertIn("f a gap ran and failed", gaps)
        # a subset: only its rows and columns
        small = regress.media_matrix(["lm18a-goldilocks"]).splitlines()
        self.assertEqual(len(small), 3)
        self.assertEqual(small[1].split(), ["release", "lm18a"])

    def test_full_tv_run_adds_the_set(self):
        """The full graphics TV run prints the grid and runs the media steps alone on the set's
        targets it would not run otherwise; --media runs only the set, its media steps."""
        a, sel = regress.parse(["--tv"], found=FOUND, env={})
        names = [p for p, _ in sel]
        self.assertEqual(a.media_only, set(regress.media_set()) - set(DEFAULT))
        self.assertIn("k8ap-mullet", a.media_only)
        self.assertTrue(set(names) >= set(DEFAULT) | a.media_only)
        self.assertEqual(names, sorted(names))
        a, sel = regress.parse(["--tv", "--media"], found=FOUND, env={})
        self.assertEqual(sorted(p for p, _ in sel), sorted(regress.media_set()))
        self.assertEqual(a.tv_steps, ["audio", "web", "smp", "ndl"])
        a, sel = regress.parse(["--tv", "--target", "m3-goldilocks"], found=FOUND, env={})
        self.assertIsNone(a.media_set)
        a, _ = regress.parse(["--tv", "--headless"], found=FOUND, env={})
        self.assertIsNone(a.media_set)
        a, sel = regress.parse(["--tv", "--media", "--target", "h13-afro"], found=FOUND, env={})
        self.assertEqual([p for p, _ in sel], ["h13-afro"])
        self.assertEqual(a.tv_steps, ["audio", "web", "smp", "ndl"])
        self.assertIsNone(a.media_set)
        for argv in (
            ["--media"],
            ["--tv", "--media", "--headless"],
        ):
            with self.assertRaises(regress.Usage):
                regress.parse(argv, found=FOUND, env={})


class IdentityTest(unittest.TestCase):
    def test_vm_identity(self):
        """The started VM's MAC, serial and identity directory, as its launcher prints them."""

        class H:
            def run(self, cmd, timeout, protected=False, abort=False):
                self.cmd = cmd
                return (
                    0,
                    "MAC=02:00:00:00:00:01\nSERIAL=000TEST00001\nIDENTITY=/lib/vms/dev-1/identity\n",
                )

        h, a = H(), argparse.Namespace(dry_run=False)
        self.assertEqual(
            regress.vm_identity(h, a),
            {
                "MAC": "02:00:00:00:00:01",
                "SERIAL": "000TEST00001",
                "IDENTITY": "/lib/vms/dev-1/identity",
            },
        )
        self.assertIn("vm-launcher config $k", h.cmd)
        H.run = lambda self, cmd, timeout: (
            0,
            "MAC=\nSERIAL=\nIDENTITY=/x\n",
        )  # no VM config: the board's
        self.assertEqual(regress.vm_identity(H(), a), {"IDENTITY": "/x"})
        self.assertEqual(regress.vm_identity(H(), argparse.Namespace(dry_run=True)), {})


class HostFirmwareTest(unittest.TestCase):
    """The VM host's firmware: looked up by name in its collections, never copied there."""

    def test_lookup_on_the_host(self):
        # the lookup's own shell command, against a VM host checkout whose launcher lists two collections
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "srv"), os.path.join(d, "other")
            for x in (os.path.join(a, WT1H), os.path.join(b, WT1H), os.path.join(b, W16R)):
                os.makedirs(x)
            os.makedirs(os.path.join(d, "host", "scripts"))
            launcher = os.path.join(d, "host", "scripts", "vm-launcher")
            with open(launcher, "w") as f:
                f.write(
                    f'#!/bin/sh\n[ "$1 $2" = "config FIRMWARE_DIRS" ] && printf "{a}\\n{b}\\n"\n'
                )
            os.chmod(launcher, 0o755)

            class H:
                def run(self, cmd, timeout, protected=False, abort=False):
                    r = subprocess.run(["sh", "-c", cmd], cwd=d, capture_output=True, text=True)
                    return r.returncode, r.stdout + r.stderr

            dirs, found = regress.host_firmwares(H(), [WT1H, W16R, W18R])
            self.assertEqual(dirs, [a, b])
            self.assertEqual(found, {WT1H: os.path.join(a, WT1H), W16R: os.path.join(b, W16R)})
            os.remove(launcher)
            with self.assertRaises(RuntimeError):
                regress.host_firmwares(H(), [WT1H])

    def test_missing_firmware_fails_the_target(self):
        class H:
            def __init__(self, *args, **kw):
                pass

            def run(self, cmd, timeout, protected=False, abort=False):
                return 0, f"dir /srv/beanjar/firmware\nfw {WT1H} /srv/beanjar/firmware/{WT1H}\n"

        a, sel = regress.parse(["--target", "h13-afro,m2-dreadlocks"], found=FOUND, env={})
        a.traits = {"vmhost": CAPABLE}
        with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
            where, missing = regress.placement(a, sel)
        self.assertEqual(where, {"h13-afro": ["vmhost"], "m2-dreadlocks": []})
        self.assertEqual(list(missing), ["m2-dreadlocks"])
        r = missing["m2-dreadlocks"]
        self.assertFalse(r.ok)
        self.assertEqual(r.row()[-1], "FAIL")
        why = f"firmware {W16R} not in the host's firmware collections (/srv/beanjar/firmware)"
        self.assertEqual(r.failed, why)
        self.assertIn(f"not run:\n  m2-dreadlocks: {why}", regress.table([r]))
        # no host: the firmware was chosen from this machine's collections
        a, sel = regress.parse([NO_HOST, "--target", "m2-dreadlocks"], found=FOUND, env={})
        a.traits = {None: CAPABLE}
        self.assertEqual(regress.placement(a, sel), ({"m2-dreadlocks": [None]}, {}))

    def test_placement_across_hosts(self):
        # pi has both firmwares and a render node; rock has only WT1H's and no render node
        class H:
            def __init__(self, host, *args, **kw):
                self.host = host

            def run(self, cmd, timeout, protected=False, abort=False):
                fws = (WT1H, W16R) if self.host == "pi" else (WT1H,)
                return 0, "dir /srv/fw\n" + "".join(f"fw {n} /srv/fw/{n}\n" for n in fws)

        traits = {"pi": CAPABLE, "rock": dict(CAPABLE, render=False, desktop=False)}
        argv = ["--host", "pi,rock", "--target", "h13-afro,m2-dreadlocks"]
        for extra, want in (
            (["--headless"], {"h13-afro": ["pi", "rock"], "m2-dreadlocks": ["pi"]}),
            ([], {"h13-afro": ["pi"], "m2-dreadlocks": ["pi"]}),  # graphics: the render node
        ):
            a, sel = regress.parse(argv + extra, found=FOUND, env={})
            a.traits = traits
            with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
                where, missing = regress.placement(a, sel)
            self.assertEqual((where, missing), (want, {}), extra)
        # none can: each host's reason
        traits["pi"] = dict(CAPABLE, render=False)
        a, sel = regress.parse(argv, found=FOUND, env={})
        a.traits = traits
        with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
            where, missing = regress.placement(a, sel)
        self.assertEqual(
            missing["m2-dreadlocks"].failed,
            "pi: graphics needs the render node /dev/dri/renderD128, which the host has not; "
            f"rock: firmware {W16R} not in the host's firmware collections (/srv/fw)",
        )
        # --viewer: a desktop too
        traits["pi"] = dict(CAPABLE, desktop=False)
        a, sel = regress.parse(argv + ["--viewer"], found=FOUND, env={})
        a.traits = traits
        with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
            _, missing = regress.placement(a, sel)
        self.assertIn("--viewer needs a desktop", missing["h13-afro"].failed)
        # the media steps: the judging tools, with their packages; a run without those steps does not mind
        traits = {"pi": CAPABLE, "rock": dict(CAPABLE, missing=["zbarimg", "multimon-ng"])}
        for extra, want in (
            (["--tv-steps", "web"], {"h13-afro": ["pi"]}),
            (["--tv-steps", "luna-info"], {"h13-afro": ["pi", "rock"]}),
        ):
            a, sel = regress.parse(
                ["--host", "pi,rock", "--tv", "--headless", "--target", "h13-afro"] + extra,
                found=FOUND,
                env={},
            )
            a.traits = traits
            with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
                where, _ = regress.placement(a, sel)
            self.assertEqual(where, want, extra)
        a, sel = regress.parse(
            ["--host", "rock", "--tv", "--headless", "--target", "h13-afro"], found=FOUND, env={}
        )
        a.traits = traits
        with mock.patch.object(regress, "Host", H), contextlib.redirect_stdout(io.StringIO()):
            _, missing = regress.placement(a, sel)
        self.assertEqual(
            missing["h13-afro"].failed,
            "the media steps need zbarimg, multimon-ng, which the host has not "
            "(Debian: multimon-ng zbar-tools)",
        )

    def test_fit_ram(self):
        gb = 1 << 20  # kB
        where = {"big": ["pi", "rock"], "small": ["pi", "rock"], "huge": ["pi", "rock"]}
        ram = {"big": 2560, "small": 1536, "huge": 8192}
        capacity = {"pi": (4, 6 * gb), "rock": (6, 3 * gb)}  # rock: 3 GB less 1 GB of room
        with contextlib.redirect_stdout(io.StringIO()) as out:
            regress.fit_ram(where, ram, capacity)
        self.assertEqual(where, {"big": ["pi"], "small": ["pi", "rock"], "huge": ["pi", "rock"]})
        self.assertIn("big: on pi only", out.getvalue())

    def test_host_traits(self):
        class H:
            host, dry = "board", False

            def __init__(self, rc, out):
                self.r = (rc, out)

            def run(self, cmd, timeout, protected=False, abort=False):
                return self.r

        self.assertEqual(
            regress.host_traits(H(0, "arch aarch64\nrender\npackages \n")),
            {
                "arch": "aarch64",
                "toolchain": False,
                "render": True,
                "desktop": False,
                "missing": [],
                "packages": None,
            },
        )
        self.assertEqual(
            regress.host_traits(H(0, "arch aarch64\nmissing zbarimg\nmissing multimon-ng\n"))[
                "missing"
            ],
            ["zbarimg", "multimon-ng"],
        )
        self.assertEqual(
            regress.host_traits(H(0, "arch aarch64\ntoolchain\nrender\ndesktop\n")),
            dict(CAPABLE, packages=None),
        )
        info = {"name": "beanjar", "version": "0.7.0+git215.g" + "a" * 12}
        self.assertEqual(
            regress.host_traits(H(0, f"arch aarch64\npackages {json.dumps(info)}\n"))["packages"],
            info,
        )
        with self.assertRaises(RuntimeError):
            regress.host_traits(H(255, "ssh: no route"))

    def test_traits_probe_runs(self):
        # the probe's own shell: it says the arch, and nothing it cannot back up
        r = subprocess.run(
            ["sh", "-c", regress.TRAITS], capture_output=True, text=True, check=False
        )
        self.assertEqual(r.returncode, 0)
        lines = r.stdout.split("\n")
        self.assertEqual(lines[0], f"arch {os.uname().machine}")
        self.assertTrue(
            {w for w in lines[1:] if not w.startswith(("packages ", "missing "))}
            <= {"toolchain", "render", "desktop", ""},
            r.stdout,
        )

    def test_package_drift(self):
        """The hosts' installed packages against the run's commit: recorded for source.json, a
        warning for each difference naming both versions and the fix, never a failure."""
        a = argparse.Namespace(hosts=["pi", "rock", "nuc"])
        a.source = {
            "commit": "b" * 40,
            "identity": f'version = "0.7.0+git276.g{"b" * 12}"\ncommit = "{"b" * 40}"\n',
        }
        same = {"name": "beanjar", "version": "0.7.0+git276.g" + "b" * 12, "commit": "b" * 40,
                "source": "package", "guest": {"version": "0.7.0+git276.g" + "b" * 12, "commit": "b" * 40}}  # fmt: skip
        old = {"name": "beanjar", "version": "0.7.0+git251.g" + "a" * 12, "commit": "a" * 40,
               "source": "package", "guest": {"version": "0.7.0+git181.g" + "c" * 12, "commit": "c" * 40}}  # fmt: skip
        a.traits = {"pi": {"packages": same}, "rock": {"packages": old}, "nuc": {"packages": None}}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            regress.package_drift(a)
        text = out.getvalue()
        self.assertEqual(a.source["packages"], {"pi": same, "rock": old, "nuc": None})
        self.assertNotIn("pi:", text)
        self.assertIn("warning: rock: its installed beanjar is 0.7.0+git251", text)
        self.assertIn("the run's commit 0.7.0+git276", text)
        self.assertIn("host rock's guest payload is 0.7.0+git181", text)
        self.assertIn("nuc: no installed beanjar", text)
        # --no-sync pins nothing: nothing to compare
        a.source = {"commit": None}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            regress.package_drift(a)
        self.assertNotIn("warning", out.getvalue())


class ResultTest(unittest.TestCase):
    def test_skipped(self):
        r = regress.Result("k5lp-goldilocks2", W19P)
        r.skipped = "no gl layer"
        self.assertTrue(r.ok)
        self.assertEqual(r.row()[-1], "SKIP")

    def test_headless_steps(self):
        r = regress.Result("m3-goldilocks", W18R, "headless")
        self.assertEqual(
            tuple(r.steps),
            (
                "start",
                "ready",
                "check-m1",
                "app-calls",
                "tvservice",
                "checklist",
                "ssh",
                "idle-cpu",
                "standby",
                "stop",
                "capture",
            ),
        )
        r.steps.update(start="PASS", ready="FAIL")  # a failed ready: the rest never ran
        self.assertFalse(r.ok)
        r.steps.update({s: "PASS" for s in r.steps})
        self.assertTrue(r.ok)
        self.assertEqual(regress.Result("h13-afro", WT1H).steps["shot"], "-")

    def test_tv_share_has_what_tv_sh_runs(self):
        """Every checkout file tv.sh runs from the host share (/mnt/host/PATH) is put there for the
        lane whose steps use it; PUT_TV_GRAPHICS's only by graphics steps (gles, histogram)."""
        sys.path.insert(0, os.path.join(TOP, "host", "core"))
        from beanjar.guestside import share

        with open(os.path.join(TOP, "tests", "regress", "tv.sh")) as f:
            used = set(re.findall(r"/mnt/host/((?:build|tests)/[A-Za-z0-9_./-]+)", f.read()))
        self.assertIn("build/tests/gl/gles-version", used)
        self.assertIn("build/tests/regress/histogram/hist-probe.so", used)
        self.assertIn("build/tests/regress/capture/vt-probe.so", used)

        def covered(path, paths):
            return any(path == p or path.startswith(p.rstrip("/") + "/") for p in paths)

        graphics = regress.share_paths(argparse.Namespace(tv=True, mode="graphics"))
        headless = regress.share_paths(argparse.Namespace(tv=True, mode="headless"))
        for path in used:
            self.assertTrue(covered(path, graphics), path)
            if not covered(path, regress.PUT_TV_GRAPHICS):
                self.assertTrue(covered(path, headless), path)
        for step in ("gles", "histogram", "capture-screen", "capture-vt"):
            self.assertNotIn(step, regress.TV_STEPS["headless"])
        boot = regress.share_paths(argparse.Namespace(tv=False, mode="graphics"))
        self.assertIn("tests/regress/tvservice/app-calls.sh", boot)
        for p in set(graphics) | set(boot):
            self.assertTrue(any(p.startswith(a) for a in share.PUT_ALLOWED), p)

    def test_tv_steps(self):
        self.assertEqual(
            tuple(regress.Result("k7lp-kisscurl", W21P, tv=True).steps),
            (
                "start",
                "boot",
                "luna-info",
                "network",
                "apps",
                "tee",
                "draw",
                "histogram",
                "capture-screen",
                "capture-vt",
                "gles",
                "audio",
                "web",
                "smp",
                "ndl",
                "tuner",
                "soundbar",
                "mic",
                "soak",
                "stop",
            ),
        )
        r = regress.Result("k7lp-kisscurl", W21P, "headless", tv=True)
        self.assertEqual(
            tuple(r.steps),
            (
                "start",
                "ready",
                "luna-info",
                "network",
                "apps",
                "tee",
                "audio",
                "web",
                "smp",
                "ndl",
                "tuner",
                "soundbar",
                "mic",
                "stop",
            ),
        )
        r.steps.update({s: "PASS" for s in r.steps})
        r.items = {
            "luna-info": [("a", "PASS", ""), ("b", "SKIP", "absent")],
            "network": [("c", "PASS", "")],
        }
        self.assertTrue(r.ok)
        self.assertEqual(r.row()[3:5], ["PASS 1/0/1", "PASS 1/0/0"])
        r.items["network"].append(("d", "FAIL", "no lease"))
        r.steps["network"] = "FAIL"
        self.assertFalse(r.ok)
        text = regress.table([r], "headless", tv=True)
        self.assertIn("k7lp-kisscurl: FAIL network d: no lease", text)

    def test_checklist(self):
        # a checklist WARN keeps the target passing, a FAIL fails it; the table lists what is not PASS
        r = regress.Result("h13-afro", WT1H, "headless")
        r.steps.update({s: "PASS" for s in r.steps})
        r.checklist = [("first-app", "PASS", "ok"), ("tvservice", "WARN", "1 crash report(s): x")]
        r.steps["checklist"] = "WARN"
        self.assertTrue(r.ok)
        text = regress.table([r], "headless")
        self.assertIn("WARN(tvservice)", text.splitlines()[1])
        self.assertIn("h13-afro: WARN tvservice: 1 crash report(s): x", text)
        r.steps["checklist"] = "FAIL"
        self.assertFalse(r.ok)

    def test_idle_cpu(self):
        # a flag WARNs and keeps the target passing; the cell names the process, the notes the numbers
        r = regress.Result("k25lp-queue", W18R, "headless")
        r.steps.update({s: "PASS" for s in r.steps})
        flagged = dict(pid=400, comm="legacy-broadcas", cpu=[86.0, 85.0], why="86-85 %", threads=[])
        r.idle = dict(windows=[30.0, 30.0], processes=[flagged], flagged=[flagged])
        r.idle_item = ("WARN", "legacy-broadcas 86/85 %: 85-86 % of a core (limit 25) [30+30 s]")
        r.steps["idle-cpu"] = "WARN"
        self.assertTrue(r.ok)
        text = regress.table([r], "headless")
        self.assertIn("idle cpu", text.splitlines()[0])
        self.assertIn("WARN(legacy-broadcas)", text.splitlines()[1])
        self.assertIn("k25lp-queue: WARN legacy-broadcas 86/85 %", text)
        quiet = dict(pid=200, comm="tvservice", cpu=[3.0, 2.0], limit=25.0)
        r.idle = dict(windows=[30.0, 30.0], processes=[quiet], flagged=[])
        r.steps["idle-cpu"] = "PASS"
        self.assertIn("PASS tvservice:2%", regress.table([r], "headless").splitlines()[1])
        r.steps["idle-cpu"] = "FAIL"  # the sampler did not finish
        self.assertFalse(r.ok)

    def test_checklist_args(self):
        # the Last_Input_info DB's offset where the release's table has one; the line from the paks
        self.assertEqual(regress.checklist_args("h13-afro", "nonexistent-fw"), ("0", "dvb"))
        self.assertEqual(
            regress.checklist_args("m2-dreadlocks", "nonexistent-fw"), ("0x1b48", "dvb")
        )


class JobsTest(unittest.TestCase):
    def test_jobs_arguments(self):
        a, _ = regress.parse([NO_HOST, "--headless"], found=FOUND, env={})
        self.assertEqual((a.instances, a.jobs), (True, regress.JOBS))
        self.assertEqual(regress.JOBS, 2)
        self.assertEqual(
            (a.vm_env["NET_LINK"], a.vm_env["NET_MODE"]), ("nat", "direct")
        )  # private slirp per VM
        self.assertNotIn("MEM", a.vm_env)  # each target's model's
        a, _ = regress.parse(
            [NO_HOST, "--headless", "-j", "6"],
            found=FOUND,
            env={"MEM": "2048", "NET_LINK": "off"},
        )
        self.assertEqual((a.jobs, a.vm_env["MEM"], a.vm_env["NET_LINK"]), (6, "2048", "off"))
        a, _ = regress.parse(
            [NO_HOST, "--headless", "-j", "1"], found=FOUND, env={"NET_MODE": "mitm"}
        )
        self.assertEqual((a.jobs, a.vm_env["NET_MODE"]), (1, "mitm"))
        # NET_MODE=mitm side by side: each instance's inspector is on its own address
        a, _ = regress.parse(
            [NO_HOST, "--headless", "-j", "2"], found=FOUND, env={"NET_MODE": "mitm"}
        )
        self.assertEqual((a.jobs, a.vm_env["NET_MODE"]), (2, "mitm"))
        a, _ = regress.parse(["--headless", "-j", "2"], found=FOUND, env={"NET_MODE": "mitm"})
        self.assertEqual((a.jobs, a.vm_env["NET_MODE"]), (2, "mitm"))
        a, _ = regress.parse(["--headless"], found=FOUND, env={})  # the Pi: two at once
        self.assertEqual((a.instances, a.jobs), (True, regress.PI_JOBS))
        self.assertEqual(regress.PI_JOBS, 2)
        # graphics: one at a time, each target in its own instance (a development VM keeps its firmware)
        a, _ = regress.parse([], found=FOUND, env={})
        self.assertEqual((a.instances, a.jobs, a.vm_env["NET_MODE"]), (True, 1, "direct"))
        self.assertNotIn("MEM", a.vm_env)
        a, _ = regress.parse(["--headless", "-j", "1"], found=FOUND, env={})
        self.assertEqual((a.instances, a.jobs), (True, 1))
        a, _ = regress.parse(
            ["--headless", "-j", "2"], found=FOUND, env={"SMP": "2"}
        )  # the Pi, two at once
        self.assertEqual(
            (a.instances, a.jobs, a.vm_env["NET_MODE"], a.vm_env["SMP"]), (True, 2, "direct", "2")
        )
        for argv, env in (
            (["-j", "2"], {}),
            ([NO_HOST, "-j", "2"], {}),
            (["--headless", "-j", "0"], {}),
            ([NO_HOST, "--headless", "-j", "0"], {}),
        ):
            with self.assertRaises(regress.Usage, msg=argv):
                regress.parse(argv, found=FOUND, env=env)

    def test_cap(self):
        gb = 1024 * 1024
        self.assertEqual(regress.cap_jobs(4, 6, 24, 24 * gb, 1536), (4, ""))
        self.assertEqual(regress.cap_jobs(8, 6, 24, 24 * gb, 1536)[0], 6)  # the targets
        n, why = regress.cap_jobs(8, 8, 24, 24 * gb, 1536)
        self.assertEqual(n, 6)  # 24 CPUs / 4 vCPUs
        self.assertIn("24 CPUs", why)
        n, why = regress.cap_jobs(6, 6, 24, 4 * gb, 1536)
        self.assertEqual(n, 2)  # 4 GB / 1.5 GB
        self.assertIn("MemAvailable", why)
        self.assertEqual(regress.cap_jobs(6, 6, 24, 4 * gb, 1024)[0], 3)  # 3 GB after the headroom
        self.assertEqual(regress.cap_jobs(6, 6, 8, 24 * gb, 1536, smp=2)[0], 4)
        self.assertEqual(regress.cap_jobs(4, 6, 2, 1, 1536)[0], 1)  # never none

    def test_cap_sum_of_ram(self):
        gb = 1024 * 1024
        # the Pi's six-kvm-1: 4.5 GB free, one 1.5 GB guest among 1 GB ones: the largest running together
        mems = [1536, 1024, 1024, 1024, 1024, 1024]
        self.assertEqual(
            regress.cap_jobs(6, 6, 24, 4567 * 1024, mems)[0], 2
        )  # 1536+1024 <= 3543, +1024 is not
        n, why = regress.cap_jobs(6, 6, 24, 4567 * 1024, mems)
        self.assertIn("headroom", why)
        self.assertEqual(
            regress.cap_jobs(2, 6, 24, 3 * gb, [1536, 1536])[0], 1
        )  # 3 GB - 1 GB = 2 GB
        self.assertEqual(regress.cap_jobs(2, 6, 24, 3 * gb, [1536, 1536], headroom_mb=0)[0], 2)
        self.assertEqual(regress.cap_jobs(2, 6, 24, 0, [1536, 1536])[0], 1)  # never none
        self.assertEqual(
            regress.cap_jobs(3, 6, 24, 3584 * 1024, [512, 512, 2048])[0], 2
        )  # 2560 left: 2048+512, +512 no

    def test_remote_instance_paths(self):
        # on the Pi the instance's directories are under its own checkout, not this one's
        argv = regress.Host("pi", "dest", False, regress.Instance("h13-afro")).argv("true")[-1]
        self.assertIn('RUN_DIR="$PWD"/build/instances/h13-afro', argv)
        self.assertNotIn(regress.TOP, argv)

    def test_remote_background_job_keeps_the_directory(self):
        # a command that puts a job in the background (media_facts') runs all of it in the
        # checkout with the instance's environment, not only the job
        with tempfile.TemporaryDirectory() as dest:
            remote = regress.Host("pi", dest, False, regress.Instance("h13-afro")).argv(
                "pwd > a & p=$!; wait $p; pwd; echo $RUN_DIR"
            )[-1]
            out = subprocess.run(
                ["sh", "-c", remote], cwd="/", capture_output=True, text=True, check=True
            ).stdout.split()
            real = os.path.realpath(dest)
            self.assertEqual(out[0], real)
            self.assertEqual(out[1], f"{real}/build/instances/h13-afro")
            with open(os.path.join(dest, "a")) as f:
                self.assertEqual(f.read().strip(), real)

    def test_interleave(self):
        items = [
            (p, "fw")
            for p in (
                "h13-afro",
                "k5lp-goldilocks2",
                "m14-beehive",
                "m16p-dreadlocks2",
                "m2-dreadlocks",
                "m3-goldilocks",
            )
        ]
        self.assertEqual(
            [p for p, _ in regress.interleave(items)],
            [
                "h13-afro",
                "k5lp-goldilocks2",
                "m16p-dreadlocks2",
                "m14-beehive",
                "m3-goldilocks",
                "m2-dreadlocks",
            ],
        )
        self.assertEqual(
            regress.interleave([("m2-dreadlocks", "x"), ("m14-beehive", "x")]),
            [("m2-dreadlocks", "x"), ("m14-beehive", "x")],
        )
        self.assertEqual(regress.interleave([]), [])

    def test_host_capacity(self):
        class H:
            host = "pi"

            def __init__(self, rc, out):
                self.r = (rc, out)

            def run(self, cmd, timeout, protected=False, abort=False):
                return self.r

        self.assertEqual(
            regress.host_capacity(H(0, "4\nMemAvailable:    5000000 kB\n")), (4, 5000000)
        )
        with self.assertRaises(RuntimeError):
            regress.host_capacity(H(255, "ssh: no route"))
        n, _ = regress.cap_jobs(2, 6, 4, 5000000, 1536, smp=4)  # the Pi: 4 CPUs / SMP 4
        self.assertEqual(n, 1)
        # no overcommit: the Pi's 4 CPUs take one 4-vCPU VM, two 2-vCPU ones
        self.assertEqual(regress.cap_jobs(3, 6, 4, 9000000, 1536, smp=4)[0], 1)
        self.assertEqual(regress.cap_jobs(4, 6, 4, 9000000, 1536, smp=2)[0], 2)
        self.assertEqual(
            regress.cap_jobs(4, 6, 8, 5000000, 1536, smp=2)[0], 2
        )  # (4.8 GB - 1 GB) / 1.5 GB

    def test_meminfo(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write("MemTotal:       32645000 kB\nMemAvailable:   25000000 kB\n")
            f.flush()
            self.assertEqual(regress.meminfo_kb(path=f.name), 25000000)
            with self.assertRaises(ValueError):
                regress.meminfo_kb("Nope", f.name)


class ScheduleTest(unittest.TestCase):
    def run_items(self, items, jobs, stop=lambda r: False, delay=0.05):
        lock, live, peak, started = threading.Lock(), [0], [0], []

        def work(x):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
                started.append(x)
            time.sleep(delay(x) if callable(delay) else delay)
            with lock:
                live[0] -= 1
            return x * 10

        return regress.schedule(items, jobs, work, stop), peak[0], started

    def test_at_most_jobs_in_order(self):
        out, peak, started = self.run_items(list(range(6)), 4)
        self.assertEqual(out, [(i, i * 10) for i in range(6)])  # the items' order
        self.assertEqual(peak, 4)
        self.assertEqual(started, list(range(6)))  # started in order
        out, peak, _ = self.run_items(list(range(3)), 1)
        self.assertEqual((len(out), peak), (3, 1))
        out, peak, _ = self.run_items([1, 2], 8)
        self.assertEqual((len(out), peak), (2, 2))
        self.assertEqual(regress.schedule([], 4, lambda x: x), [])

    def test_stop_starts_no_more(self):
        out, _, started = self.run_items(list(range(6)), 1, stop=lambda r: r == 20)
        self.assertEqual(out, [(0, 0), (1, 10), (2, 20)])
        self.assertEqual(started, [0, 1, 2])
        # the ones already running finish; nothing new starts after the stop. Coordinated, not
        # timed: all three jobs start (the barrier) before item 0 ends and asks for the stop, and
        # items 1 and 2 end only once that stop has been seen (stop() runs under the scheduler's
        # lock, with which it records the halt), so the free workers find it halted.
        started, lock = [], threading.Lock()
        all_started, stop_seen = threading.Barrier(3, timeout=30), threading.Event()

        def work(x):
            with lock:
                started.append(x)
            all_started.wait()
            if x != 0:
                self.assertTrue(stop_seen.wait(30), "item 0's stop was never seen")
            return x * 10

        def stop(r):
            if r == 0:
                stop_seen.set()
                return True
            return False

        out = regress.schedule(list(range(8)), 3, work, stop)
        self.assertEqual(sorted(started), [0, 1, 2])
        self.assertEqual(out, [(0, 0), (1, 10), (2, 20)])

    def test_across_hosts(self):
        # each host at most its own slots at once, each item only on a host that can run it
        lock, live, peak, ran = threading.Lock(), {}, {}, {}

        def work(x, host):
            with lock:
                live[host] = live.get(host, 0) + 1
                peak[host] = max(peak.get(host, 0), live[host])
                ran[x] = host
            time.sleep(0.05)
            with lock:
                live[host] -= 1
            return x * 10

        def can(x, host):
            return host == "pi" if x % 3 == 0 else True  # every third: the big host only

        out = regress.schedule_hosts(
            list(range(9)), [("pi", 2), ("rock1", 1), ("rock2", 1)], work, can
        )
        self.assertEqual(out, [(i, i * 10) for i in range(9)])
        self.assertEqual({x for x, h in ran.items() if h != "pi"} & {0, 3, 6}, set())
        self.assertLessEqual(peak["pi"], 2)
        self.assertLessEqual(peak.get("rock1", 0), 1)
        self.assertGreater(len(set(ran.values())), 1)  # spread
        # an item no host can run is left out
        out = regress.schedule_hosts([1, 2], [("a", 1)], work, lambda x, h: x == 1)
        self.assertEqual(out, [(1, 10)])

    def test_hosts_start_when_each_is_ready(self):
        # "fast" is ready at once; "slow" only after fast has run its first items; "broken" never.
        # A slow host holds back only itself, and a failed one runs nothing: its items go to the
        # others where they can run them, and an item only it could run is left out.
        lock, ran, order = threading.Lock(), {}, []
        slow_ready = threading.Event()

        def work(x, host):
            with lock:
                ran[x] = host
                order.append((x, host))
                if len([1 for _x, h in order if h == "fast"]) == 2:
                    slow_ready.set()  # the slow host's sync ends while the fast one is at work
            time.sleep(0.05)
            return x

        ready = {
            "fast": lambda: True,
            "slow": lambda: slow_ready.wait(10) and True,
            "broken": lambda: False,
        }
        out = regress.schedule_hosts(
            list(range(8)),
            [("fast", 1), ("slow", 1), ("broken", 2)],
            work,
            can=lambda x, h: (h == "broken") if x == 7 else True,
            ready=ready,
        )
        self.assertEqual([x for x, _ in out], list(range(7)))  # 7: only the broken host could
        self.assertEqual(order[:2], [(0, "fast"), (1, "fast")])  # before slow was ready
        self.assertIn("slow", ran.values())  # and then side by side
        self.assertNotIn("broken", ran.values())

    def test_a_refused_item_goes_to_another_host(self):
        # "full" refuses (its swap grew): its item goes back in its place, for "spare"
        ran = []
        spare_go = threading.Event()

        def work(x, host):
            if host == "full":
                spare_go.set()
                return regress.REFUSED
            spare_go.wait(5)
            ran.append(x)
            return x

        out = regress.schedule_hosts([0, 1, 2], [("full", 1), ("spare", 1)], work)
        self.assertEqual(out, [(0, 0), (1, 1), (2, 2)])
        self.assertEqual(sorted(ran), [0, 1, 2])
        # an item only the refusing host could run is left out
        out = regress.schedule_hosts(
            [0, 1], [("full", 1), ("spare", 1)], work, lambda x, h: x == 1 or h == "full"
        )
        self.assertEqual(out, [(1, 1)])


class MemoryBookingTest(unittest.TestCase):
    """Slots planned on the lanes' bookings (lanemem.booking) instead of their RAM: the numbers of a
    ROCK Pi 4 board (3617 MB available, 6 CPUs) and the Pi (about 6400 MB, 4 CPUs)."""

    def test_board_slots(self):
        # the memory arithmetic of a ROCK Pi 4 board's MemAvailable, with CPUs to spare (16)
        board = 3617 * 1024
        ram = [3072, 3072, 2048, 1536]
        self.assertEqual(regress.cap_jobs(3, 4, 16, board, ram)[0], 1)  # 3072 > 2593
        # h13-afro 600, o18k 1000, k25lp 1300, m3 700 MB measured
        peaks = [600, 1000, 1300, 700]
        book = [
            regress.lanemem.booking(r, "headless", {"peak_mb": p, "ram_mb": r})[0]
            for r, p in zip(ram, peaks)
        ]
        self.assertEqual(book, [818, 1278, 1623, 933])
        n, why = regress.cap_jobs(3, 4, 16, board, book)
        self.assertEqual(n, 1)  # 1623 + 1278 > 2593: the two largest bookings do not fit together
        self.assertEqual(regress.cap_jobs(3, 2, 16, board, [818, 1278])[0], 2)  # 2096
        self.assertEqual(regress.cap_jobs(3, 2, 2, board, [818, 1278])[0], 1)  # its 2 big cores
        # graphics keeps the RAM
        self.assertEqual(
            regress.lanemem.booking(3072, "graphics", {"peak_mb": 600, "ram_mb": 3072}),
            (3072, "ram"),
        )

    def test_pi_slots(self):
        pi = 6400 * 1024
        book = [933, 933, 1700]
        self.assertEqual(regress.cap_jobs(2, 3, 16, pi, [3072, 3072, 2048])[0], 1)  # memory
        self.assertEqual(regress.cap_jobs(2, 3, 16, pi, book)[0], 2)
        n, why = regress.cap_jobs(2, 3, 4, pi, book)  # its 4 CPUs: one 4-vCPU VM
        self.assertEqual(n, 1)
        self.assertIn("4 CPUs / 4 vCPUs per VM", why)

    def test_big_little(self):
        # a ROCK Pi 4: four A53 at 1.4 GHz, two A72 at 1.8 GHz: its two big cores count
        self.assertEqual(regress.fast_cpus(6, [1416000] * 4 + [1800000] * 2), 2)
        self.assertEqual(regress.fast_cpus(4, [2400000] * 4), 4)  # the Pi 5: all alike
        self.assertEqual(regress.fast_cpus(8, []), 8)  # no cpufreq (a VM, WSL)
        self.assertEqual(regress.fast_cpus(1, [1, 2, 2]), 1)  # never more than nproc

        class H:
            host = "rock"

            def run(self, cmd, timeout, protected=False, abort=False):
                return 0, "6\nMemAvailable:    3700000 kB\n" + "1416000\n" * 4 + "1800000\n" * 2

        cpus, avail = regress.host_capacity(H())
        self.assertEqual((cpus, avail), (2, 3700000))
        # two big cores / 4 vCPUs: one lane, whatever the bookings
        self.assertEqual(regress.cap_jobs(3, 6, cpus, avail, [818, 1278])[0], 1)

    def test_fit_ram_on_bookings(self):
        gb = 1 << 20
        where = {"h13-afro": ["pi", "rock"], "o20n-kisscurl": ["pi", "rock"]}
        capacity = {"pi": (4, 6 * gb), "rock": (6, 3617 * 1024)}
        # h13-afro booked from its peak on both; o20n-kisscurl not measured: its RAM
        book = {
            ("h13-afro", "pi"): 818,
            ("h13-afro", "rock"): 818,
            ("o20n-kisscurl", "pi"): 3072,
            ("o20n-kisscurl", "rock"): 3072,
        }
        with contextlib.redirect_stdout(io.StringIO()) as out:
            regress.fit_ram(where, book, capacity)
        self.assertEqual(where, {"h13-afro": ["pi", "rock"], "o20n-kisscurl": ["pi"]})
        self.assertIn("o20n-kisscurl: on pi only (its 3072 MB", out.getvalue())

    def test_dry_run_books_from_the_store(self):
        store = regress.lanemem.Peaks(regress.PEAKS)
        arch = regress.machine()
        for t, p in (("h13-afro", 600), ("o18k-goldilocks2", 1000)):
            store.record(t, "headless", arch, p, 3072, "fixture", "rock")
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={})
        out = io.StringIO()
        try:
            with (
                contextlib.redirect_stdout(out),
                mock.patch.object(regress, "host_capacity", return_value=(16, 3617 * 1024)),
                mock.patch.object(regress.qemu, "default_accel", return_value="tcg"),
            ):
                rc = regress.main(
                    [
                        "-n",
                        NO_HOST,
                        "--headless",
                        "--no-build",
                        "--run",
                        "t39",
                        "-j",
                        "3",
                        "--target",
                        "h13-afro,o18k-goldilocks2",
                    ]
                )
        finally:
            regress.parse = real
            os.unlink(regress.PEAKS)
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn(
            "memory: 2 of 2 target(s) booked from measured peaks (h13-afro 818 of 3072 MB, "
            "o18k-goldilocks2 1278 of 3072 MB); 1024 MB reserve; 2 slot(s), 1 with each target's "
            "full RAM and 1024 MB",
            text,
        )
        self.assertIn("2 VM(s) at once", text)
        self.assertIn("slots: this machine 2 booked, 1 with full RAM", text)
        self.assertIn("each lane starts once its host's MemAvailable holds its booking", text)
        for target in ("h13-afro", "o18k-goldilocks2"):
            self.assertIn(f"build/regress/t39/{target}/host/qemu-status.txt", text)
            self.assertIn("/proc/vmstat", text)


class KeepPeakTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = regress.lanemem.Peaks(os.path.join(self.dir.name, "peaks.json"))
        self.a = argparse.Namespace(vm_env={}, traits={"rock": {"arch": "aarch64"}}, run="r1")

    def tearDown(self):
        self.dir.cleanup()

    def lane(self, peak=700, ok=True, oom=None):
        r = regress.Result("h13-afro", "fw", "headless")
        r.host = "rock"
        for s in r.steps:
            r.steps[s] = "PASS" if ok else "FAIL"
        r.memory = dict(ram_mb=3072, peak_mb=peak)
        r.oom = oom
        return r

    def test_keeps(self):
        with contextlib.redirect_stdout(io.StringIO()):
            regress.keep_peak(self.a, self.store, self.lane(700))
            # a failed lane: not kept
            regress.keep_peak(self.a, self.store, self.lane(900, ok=False))
            regress.keep_peak(self.a, self.store, self.lane(None))  # no QEMU at the stop: nothing
            self.a.vm_env = {"MEM": "4096"}
            regress.keep_peak(self.a, self.store, self.lane(990))  # under MEM: not kept
        e = self.store.get("h13-afro", "headless", "aarch64")
        self.assertEqual((e["peak_mb"], e["lanes"], e["host"]), (700, 1, "rock"))

    def test_oom(self):
        own = {"count": 1, "kills": [], "own": True}
        other = {
            "count": 1,
            "kills": [{"victim": "qemu-system-aar", "pid": 9, "rss_mb": 1}],
            "own": False,
        }
        lane = self.lane(600, oom=other)
        self.assertFalse(lane.ok)  # an OOM kill fails the lane
        with contextlib.redirect_stdout(io.StringIO()):
            regress.keep_peak(self.a, self.store, lane)  # another lane's QEMU: not this one's
            self.assertIsNone(self.store.get("h13-afro", "headless", "aarch64"))
            regress.keep_peak(self.a, self.store, self.lane(None, ok=False, oom=own))
        e = self.store.get("h13-afro", "headless", "aarch64")
        self.assertEqual((e["peak_mb"], e["oom"]), (3072, "r1"))


class InstanceTest(unittest.TestCase):
    def test_launcher_env(self):
        launch = regress.launch
        e = launch.instance_env({"X": "1"})
        self.assertEqual(e["X"], "1")
        self.assertEqual(e["RUN_DIR"], launch.instance_env({"INSTANCE": "default"})["RUN_DIR"])
        self.assertNotEqual(e["RUN_DIR"], os.path.join(TOP, "build"))
        other = launch.instance_env({"INSTANCE": "m3-goldilocks"})
        self.assertNotEqual(e["IDENTITY_DIR"], other["IDENTITY_DIR"])
        self.assertEqual(os.path.basename(other["RUN_DIR"]), "run")
        self.assertEqual(os.path.basename(other["LOG_DIR"]), "logs")
        e = launch.instance_env(
            {"INSTANCE": "a1", "SAVED_LOG_DIR": "/x", "UNIT": "u"}
        )  # given ones stay
        self.assertEqual((e["SAVED_LOG_DIR"], e["UNIT"]), ("/x", "u"))
        for bad in ("A", "-a", "a/b", "../x", "a" * 41, "a b"):
            with self.assertRaises(launch.Error, msg=bad):
                launch.instance_env({"INSTANCE": bad})
        # two instances share nothing
        a, b = (launch.instance_env({"INSTANCE": i}) for i in ("p1", "p2"))
        self.assertFalse({a[k] for k in ("RUN_DIR", "UNIT")} & {b[k] for k in ("RUN_DIR", "UNIT")})

    def test_instance_sockets_short_under_a_long_checkout(self):
        # an instance's sockets are in the runtime's short directory (base.sock_dir), whatever the
        # path of the checkout
        launch = regress.launch
        env = launch.instance_env({"INSTANCE": "h13-afro"})
        run = os.path.join("/x/a-long-worktree-name" * 6, env["RUN_DIR"])
        socks = base.sock_dir(run)
        self.assertLess(len(os.path.join(socks, "vhost-user-gpu.sock")), 107)
        self.assertFalse(socks.startswith(TOP))

    def test_regress_instance(self):
        i = regress.Instance("h13-afro")
        self.assertEqual(
            (i.run_dir, i.log_dir, i.unit),
            ("build/instances/h13-afro", "build/instances/h13-afro", "beanjar-vm-regress-h13-afro"),
        )
        self.assertEqual(i.guest_out, "build/instances/h13-afro/share/out/regress")
        self.assertEqual(i.env["INSTANCE"], "h13-afro")
        self.assertEqual(i.env["RUN_DIR"], os.path.join(TOP, "build", "instances", "h13-afro"))
        d = regress.Instance()
        self.assertEqual(
            (d.env, d.run_dir, d.unit, d.guest_out),
            (
                {"RUN_DIR": "build", "LOG_DIR": "build", "UNIT": "beanjar-vm-regress-default"},
                "build",
                "beanjar-vm-regress-default",
                "build/share/out/regress",
            ),
        )
        # its leftover check is the regress harness's units, not another library's VM on the host
        self.assertIn("'beanjar-vm-regress-*'", d.orphans)
        self.assertEqual(regress.vmunits.unit_slice(i.unit), "beanjar-regress.slice")

    def test_orphans_of_instance(self):
        # a process whose command line names the instance's RUN_DIR is its leftover; another's is not
        i = regress.Instance("orphan-test")
        h = regress.Host(None, "dest", False, i)
        nap = [sys.executable, "-c", "import time; time.sleep(30)"]
        mine = subprocess.Popen(nap + [os.path.join(TOP, i.run_dir) + "/qemu.pid"])
        other = subprocess.Popen(nap + [os.path.join(TOP, "build/instances/other") + "/qemu.pid"])
        try:
            _, left = h.run(i.orphans, 30)
            self.assertIn(f"{mine.pid} ", left)
            self.assertNotIn(str(other.pid), left)
        finally:
            for p in (mine, other):
                p.kill()
                p.wait()
        self.assertEqual(h.run(i.orphans, 30), (0, ""))

    def test_protected_run_is_in_its_own_session(self):
        # an interrupt (Ctrl-C reaches the foreground group) must not cut a VM's stop short
        h = regress.Host(None, "dest", False, regress.Instance("sess-test"))
        _, mine = h.run("ps -o sid= -p $$", 30)
        _, theirs = h.run("ps -o sid= -p $$", 30, protected=True)
        self.assertNotEqual(mine.strip(), theirs.strip())
        self.assertEqual(theirs.strip(), str(int(theirs)))

    def test_ssh_shares_one_connection(self):
        # a lane's commands share the run's connection to their VM host, in an owner-only
        # directory of this run's, which the run's end removes
        with mock.patch.object(regress, "SSH_MUX_DIR", os.path.join(tempfile.mkdtemp(), "mux")):
            argv = regress.Host("pi", "dest", False, regress.Instance("mux-test")).argv("true")
            self.assertIn("ControlMaster=auto", argv)
            self.assertIn(f"ControlPath={regress.SSH_MUX_DIR}/%C", argv)
            self.assertEqual(os.stat(regress.SSH_MUX_DIR).st_mode & 0o777, 0o700)
            with mock.patch.object(regress.subprocess, "run") as ran:
                regress.ssh_mux_close(["pi"])
            self.assertEqual(ran.call_args[0][0][-3:], ["-O", "exit", "pi"])
            self.assertFalse(os.path.exists(regress.SSH_MUX_DIR))

    def test_media_facts_of_several_cases_at_once(self):
        # each directory's facts, in order, from one command that runs them side by side
        h = regress.Host(None, "dest", False, regress.Instance("media-test"))
        with tempfile.TemporaryDirectory() as d:
            dirs = [os.path.join(d, n) for n in ("one", "two")]
            for x in dirs:
                os.mkdir(x)
            with open(os.path.join(dirs[1], "viewer.log"), "w"):
                pass
            facts = regress.media_facts(h, dirs)
            self.assertIn("no viewer log", facts[0]["error"])
            self.assertEqual(facts[1]["error"], "the viewer logged nothing while the case played")
            self.assertEqual(sorted(os.listdir(d)), ["one", "two"])  # no report left beside them
        self.assertEqual(regress.media_facts(h, []), [])

    def test_trace_keeps_each_command(self):
        # a lane's commands, timed, for host-commands.tsv; none kept where no trace is on
        h = regress.Host(None, "dest", False, regress.Instance("trace-test"))
        h.run("true", 30)
        self.assertIsNone(h.trace)
        h.trace = []
        self.assertEqual(h.run("exit 3", 30)[0], 3)
        self.assertEqual(len(h.trace), 1)
        wall, took, rc, cmd = h.trace[0]
        self.assertEqual((rc, cmd), (3, "exit 3"))
        self.assertGreaterEqual(took, 0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "host-commands.tsv")
            regress.write_trace(p, h.trace + [(wall, 1.5, 0, "a\n  b")])
            with open(p) as f:
                rows = [line.rstrip("\n").split("\t") for line in f]
        self.assertEqual(rows[0], ["start", "seconds", "rc", "command"])
        self.assertEqual(rows[1][2:], ["3", "exit 3"])
        self.assertEqual(rows[2][1:], ["1.500", "0", "a b"])

    def test_lane_unit_is_the_launchers(self):
        self.assertEqual(regress.regress_unit("t1"), regress.vmunits.regress_unit_name("t1"))
        self.assertEqual(regress.regress_unit(None), "beanjar-vm-regress-default")

    def test_orphans_on_the_vm_host(self):
        # the check runs on the VM host, against that host's checkout: the same-named instance of
        # another checkout (this PC's TCG lane beside the Pi's) is not this run's leftover
        i = regress.Instance("orphan-test")
        argv = regress.Host("pi", "dest", False, i).argv(i.orphans)
        self.assertEqual((argv[0], argv[-2]), ("ssh", "pi"))
        self.assertNotIn(regress.TOP, argv[-1])
        self.assertIn("beanjar-vm-regress-orphan-test.service", argv[-1])
        with tempfile.TemporaryDirectory() as there:
            i.env = dict(i.env, RUN_DIR=os.path.join(there, i.run_dir))  # the VM host's checkout
            nap = [sys.executable, "-c", "import time; time.sleep(30)"]
            here = subprocess.Popen(nap + [os.path.join(TOP, i.run_dir) + "/qemu.pid"])
            mine = subprocess.Popen(nap + [os.path.join(there, i.run_dir) + "/qemu.pid"])
            try:
                _, left = regress.Host(None, "dest", False, i).run(i.orphans, 30)
                self.assertIn(f"{mine.pid} ", left)
                self.assertNotIn(str(here.pid), left)
            finally:
                for p in (here, mine):
                    p.kill()
                    p.wait()

    def test_dry_run_parallel(self):
        out = io.StringIO()
        real = regress.parse
        regress.parse = lambda argv: real(argv, found=FOUND, env={})
        try:
            # a run on this machine's capacity and accelerator are this machine's: pinned to an x86 PC's
            # with room for both VMs
            with (
                contextlib.redirect_stdout(out),
                mock.patch.object(regress, "machine", return_value="x86_64"),
                mock.patch.object(regress, "host_capacity", return_value=(16, 32 << 20)),
                mock.patch.object(regress.qemu, "default_accel", return_value="tcg"),
            ):
                rc = regress.main(
                    [
                        "-n",
                        NO_HOST,
                        "--headless",
                        "--no-build",
                        "--run",
                        "t6",
                        "-j",
                        "2",
                        "--target",
                        "h13-afro,m3-goldilocks",
                    ]
                )
        finally:
            regress.parse = real
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("2 VM(s) at once", text)
        for target in ("h13-afro", "m3-goldilocks"):
            self.assertIn(f"[local {target}] FW=", text)
            self.assertIn(f"rm -rf build/instances/{target}/share/out/regress", text)
            self.assertIn(f"build/regress/t6/{target}/host/meminfo-start.txt", text)
            self.assertIn(f"build/regress/t6/{target}/host/meminfo-end.txt", text)
            self.assertIn(f"is-active beanjar-vm-regress-{target}.service", text)
            # MEM: each target's model's; no SSH_PORT: the instance's ports are on its own address
            self.assertIn(
                "NET_LINK=nat NET_MODE=direct AUDIO='' MEM='' SMP='' ACCEL='' PMLOG_DEBUG='' KERNEL_ARGS='' QEMU_EXTRA='' GPU_DEVICE='' GUEST_KERNEL='' MEDIA_HWDEC='' TRY_CAPABILITIES='' BROADCAST='' COUNTRY='' NET_DUMP='' timeout",
                text,
            )
        self.assertNotRegex(text, r"MEM=[0-9]")  # empty: the launcher takes the model's
        self.assertNotIn("build/share/out", text)
        self.assertIn("wall 0 s, 2 at once", text)


class ReadyLineTest(unittest.TestCase):
    def test_ready_after_a_job_notice(self):
        # a loaded TCG guest's shell may print "Terminated" (luna-send's timeout) before READY
        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def run(self, cmd, timeout, protected=False, abort=False):
                return 0, ""

        def step(h, a, r, name, arg, out, save=None):
            if name == "ready":
                r.text = "Terminated\nTerminated\nREADY 79.89 68.633748348 229"
                return 0
            r.text = ""
            return 1

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "t7"], found=FOUND, env={})
        real = regress.guest_step
        regress.guest_step = step
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                r = regress.run_target(FakeHost(), a, "k5lp-goldilocks2", W19P)
        finally:
            regress.guest_step = real
        self.assertEqual((r.steps["ready"], r.boot_done, r.tvservice), ("PASS", "79.9 s", "229"))


class ScreenWaitTest(unittest.TestCase):
    """The shot's and the TV suite's waits on the screen (dbus-grab.py --settle) instead of a
    fixed SETTLE, and home_shot's HOME presses."""

    def setUp(self):
        self.a, _ = regress.parse([NO_HOST, "--run", "t8"], found=FOUND, env={})
        self.a.scale = 1  # KVM's, whatever this machine would boot with

    def test_grab_cmd(self):
        cmd = regress.grab_cmd(self.a, "x/s.png", "python3 tests/regress/ir-key.py 0x40")
        self.assertIn(
            "dbus-grab.py --settle 1.5 --then 'python3 tests/regress/ir-key.py 0x40'", cmd
        )
        self.assertTrue(cmd.endswith(" x/s.png 11"), cmd)  # SETTLE+3 at most: the old worst case
        self.assertTrue(regress.grab_cmd(self.a).endswith(" - 8"))  # no grab: the old sleep's
        self.a.scale = 4  # TCG: a slower guest's frames come further apart
        self.assertIn("--settle 6 - 20", regress.grab_cmd(self.a, limit=20))
        self.a.settle = 0
        self.assertIn("--settle 3 p.png 3", regress.grab_cmd(self.a, "p.png"))
        self.assertIn("--settle 1 - 1", regress.grab_cmd(self.a))  # at least a look

    def shot(self, idle, lines, tries=1):
        """home_shot with home-idle answering idle and each dbus-grab.py its line of lines: the
        commands run on the VM host."""
        cmds, lines = [], list(lines)

        class FakeHost:
            def run(self, cmd, timeout, protected=False, abort=False):
                cmds.append(cmd)
                return (0, lines.pop(0) + "\n") if "dbus-grab.py" in cmd else (0, "")

        def step(h, a, r, name, arg, out, save=None):
            self.assertEqual(name, "home-idle")
            r.text = idle
            return 0

        real = regress.guest_step
        regress.guest_step = step
        try:
            rc = regress.home_shot(
                FakeHost(),
                self.a,
                regress.Result("t", "fw", "graphics"),
                "o",
                "o/s.png",
                "shot",
                tries,
            )
        finally:
            regress.guest_step = real
        return rc, [c for c in cmds if "dbus-grab.py" in c], cmds

    def test_home_once(self):
        rc, grabs, cmds = self.shot(
            "HOMEIDLE 99.3 none",
            ["screen: settled in 2.1 s (9 changes after the command, then 1.5 s without one)"],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(grabs), 1)
        self.assertIn(f"--then '{regress.HOME_CMD}' o/s.png", grabs[0])
        self.assertIn(">> o/shot.txt", grabs[0])
        self.assertEqual(cmds[-1], "test -s o/s.png")
        self.assertNotIn("sleep", " ".join(cmds))

    def test_home_shown_hidden_then_shown(self):
        # webOS 4.5: HOME hides the Home that stays, a second HOME shows it (and is the shot)
        _, grabs, _ = self.shot(
            "HOMESHOWN 99.3 home-window", ["screen: settled in 1.9 s", "screen: settled in 2.4 s"]
        )
        self.assertEqual(len(grabs), 2)
        self.assertIn(" - 8", grabs[0])  # the wait alone, SETTLE at most
        self.assertIn(" o/s.png 11", grabs[1])

    def test_unseen_home_pressed_again(self):
        unseen = "screen: no change after the command in 11 s"
        _, grabs, _ = self.shot("HOMEIDLE 1 none", [unseen, "screen: settled in 3 s"], tries=3)
        self.assertEqual(len(grabs), 2)
        # once only for the boot's shot: the picture as it is
        _, grabs, _ = self.shot("HOMEIDLE 1 none", [unseen])
        self.assertEqual(len(grabs), 1)

    def test_moving_screen_not_pressed_again(self):
        # an animation keeps the screen changing: HOME did show, a second one would hide it
        _, grabs, _ = self.shot(
            "HOMEIDLE 1 none", ["screen: still changing at 11 s (300 changes)"], tries=3
        )
        self.assertEqual(len(grabs), 1)


class IdleCpuStepTest(unittest.TestCase):
    """idle_cpu's windows: one, and a second only where the first has something over a limit."""

    SNAP = "SNAP {i} {up}\nP 400 {t} 0 R legacy-broadcas\nT 400 400 {t} 0 R tFEMain\n"

    def text(self, *snaps):
        """idle-cpu's output of one window: snaps (uptime, the process's CPU ticks), HZ 100."""
        body = "".join(self.SNAP.format(i=i, up=u, t=t) for i, (u, t) in enumerate(snaps))
        return f"IDLECPU aarch64 30 1\n{body}IDLECPU END\n"

    def steps(self, texts):
        calls = []

        def step(h, a, r, name, arg, out, save=None):
            calls.append((name, arg, save))
            r.text = texts.pop(0)
            return 0

        a, _ = regress.parse([NO_HOST, "--run", "t9"], found=FOUND, env={})
        a.accel = "kvm"  # the limits unscaled, whatever this machine would boot with
        r = regress.Result("k25lp-queue", W19P, "graphics")
        real = regress.guest_step
        regress.guest_step = step
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                regress.idle_cpu(None, a, r, "o", "k25lp-queue")
        finally:
            regress.guest_step = real
        return calls, r

    def test_quiet_one_window(self):
        calls, r = self.steps([self.text((100, 0), (130, 30))])  # 1 %
        self.assertEqual(calls, [("idle-cpu", "30 1", "idle-cpu-1")])
        self.assertEqual(r.steps["idle-cpu"], "PASS")
        self.assertEqual(r.idle["windows"], [30.0])

    def test_spin_two_windows(self):
        # 90 % of a core in both windows; the second run starts a second after the first ended
        texts = [self.text((100, 0), (130, 2700)), self.text((131, 2790), (161, 5490)), "X"]
        calls, r = self.steps(texts)
        self.assertEqual([c[:2] for c in calls[:2]], [("idle-cpu", "30 1")] * 2)
        self.assertEqual(calls[2][0], "idle-threads")
        self.assertEqual(r.idle["windows"], [30.0, 31.0])
        self.assertEqual(r.steps["idle-cpu"], regress.idlecpu.FLAG)

    def test_burst_passes_after_the_second(self):
        # 90 % in the first window, 1 % in the second
        calls, r = self.steps(
            [self.text((100, 0), (130, 2700)), self.text((131, 2700), (161, 2730))]
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(r.steps["idle-cpu"], "PASS")


class TvReadyTest(unittest.TestCase):
    """The graphics lane's tv-ready step: guest.sh tv-ready's answer to a verdict."""

    def verdict(self, text, rc=0, target="k5lp-goldilocks2"):
        def step(h, a, r, name, arg, out, save=None):
            self.assertEqual((name, arg), ("tv-ready", int(regress.TV_READY_WAIT * a.scale)))
            r.text = text
            return rc

        a, _ = regress.parse([NO_HOST, "--run", "t8"], found=FOUND, env={})
        r = regress.Result(target, W19P)
        with (
            mock.patch.object(regress, "guest_step", step),
            contextlib.redirect_stdout(io.StringIO()) as said,
        ):
            regress.tv_ready(None, a, r, "out", target)
        return r.steps["tv-ready"], said.getvalue()

    def test_signal(self):
        self.assertEqual(self.verdict("Terminated\nTVREADY 12.5")[0], "PASS")

    def test_none_sent_skips_saying_why(self):
        got, said = self.verdict("TVREADY SKIP tunerless: no tv-ready")
        self.assertEqual(got, "SKIP")
        self.assertIn("tv-ready SKIP (tunerless: no tv-ready)", said)

    def test_missing_fails(self):
        got, said = self.verdict("no tv-ready in /var/log/bootd.log within 60 s", rc=1)
        self.assertEqual(got, "FAIL")
        self.assertIn("no tv-ready", said)
        self.assertEqual(self.verdict("", rc=124)[0], "TIMEOUT")

    def test_without_bootd_skips(self):
        got, said = self.verdict("", rc=1, target="lm14-netcast45")
        self.assertEqual(got, "SKIP")
        self.assertIn("NetCast", said)

    def test_a_failed_tv_ready_fails_the_target(self):
        r = regress.Result("k5lp-goldilocks2", W19P)
        r.steps = {s: "PASS" for s in r.steps}
        r.steps["tv-ready"] = "SKIP"
        self.assertTrue(r.ok)
        r.steps["tv-ready"] = "FAIL"
        self.assertFalse(r.ok)


class FirstBootRestartTest(unittest.TestCase):
    """A guest restart during the steps: followed once for a target whose firmware restarts on its
    first boot (targets.first_boot_restart), the steps run again from the boot; any other fails."""

    W24G = "02.68.80.01-HE_DTV_W24G_AFABATAA"

    def run_steps(self, target, fw, restarts, back=0, off=False):
        """run_target with guest steps that pass, the guest restarting during check-m1 the first
        `restarts` times; back: the status of the wait for the VM's new QEMU. (Result, steps run)."""
        ran = []

        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def run(self, cmd, timeout, protected=False, abort=False):
                return (back, "") if "until n=" in cmd else (0, "")

        def step(h, a, r, name, arg, out, save=None):
            ran.append(name)
            if name == "check-m1" and ran.count("check-m1") <= restarts:
                raise regress.GuestRestarted(name, off=off)
            r.text = {
                "ready": "READY 79.89 68.6 229",
                "check-m1": "M1 PASS",
                "app-calls": "APP-CALLS PASS",
                "tvservice": "TVSERVICE PASS",
                "standby-prep": "STANDBY SKIP no Quick Start+",
            }.get(name, "")
            return 0

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "t8"], found=FOUND, env={})
        with (
            mock.patch.object(regress, "guest_step", step),
            mock.patch.object(regress.checklist, "judge", lambda text, broadcast, media=None: []),
            mock.patch.object(regress.checklist, "verdict", lambda items: "PASS"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            r = regress.run_target(FakeHost(), a, target, fw)
        return r, ran

    def test_one_first_boot_restart_is_followed(self):
        self.assertTrue(regress.targets.first_boot_restart(regress.target_of("o22n2-spacebuns")))
        r, ran = self.run_steps("o22n2-spacebuns", self.W24G, 1)
        self.assertEqual((r.restarts, r.restart), (1, ""))
        self.assertEqual(ran[:3], ["ready", "check-m1", "ready"])
        self.assertEqual(ran[3], "check-m1")
        self.assertEqual((r.steps["ready"], r.steps["check-m1"]), ("PASS", "PASS"))
        self.assertEqual(r.boot_done, "79.9 s")

    def test_second_restart_fails(self):
        r, ran = self.run_steps("o22n2-spacebuns", self.W24G, 2)
        self.assertEqual(r.restarts, 1)
        self.assertIn("after 1 followed restart", r.restart)
        self.assertFalse(r.ok)
        self.assertEqual(ran.count("ready"), 2)

    def test_vm_not_back_fails(self):
        r, _ = self.run_steps("o22n2-spacebuns", self.W24G, 1, back=124)
        self.assertIn("did not run again", r.restart)
        self.assertFalse(r.ok)

    def test_power_off_fails(self):
        # a first boot that ends in a power-off is not the firmware's restart
        r, ran = self.run_steps("o22n2-spacebuns", self.W24G, 1, off=True)
        self.assertEqual((r.restarts, r.restart), (0, "the VM powered off during check-m1"))
        self.assertEqual(ran.count("ready"), 1)
        self.assertFalse(r.ok)

    def await_(self, target, status, restarts=0):
        """await_first_boot_restart with a host whose wait ends in status; the commands it ran."""
        ran = []

        class FakeHost:
            def run(self, cmd, timeout, protected=False, abort=False):
                ran.append(cmd)
                return status, ""

        class R:
            pass

        r = R()
        r.restarts = restarts
        a, _ = regress.parse([NO_HOST, "--tv", "--run", "t8"], found=FOUND, env={})
        with contextlib.redirect_stdout(io.StringIO()):
            regress.await_first_boot_restart(FakeHost(), a, r, target)
        return ran

    def test_install_waits_for_the_first_boot_restart(self):
        # the restart shows during the wait: followed from the boot, the install not yet started
        with self.assertRaises(regress.GuestRestarted):
            self.await_("o22n2-spacebuns", regress.RESTARTED)
        # none in the time: the run goes on
        self.assertEqual(len(self.await_("o22n2-spacebuns", 124)), 1)
        # followed already, or a target without one: no wait
        self.assertEqual(self.await_("o22n2-spacebuns", 0, restarts=1), [])
        self.assertEqual(self.await_("k5lp-goldilocks2", 0), [])

    def test_other_targets_fail_on_a_restart(self):
        self.assertFalse(regress.targets.first_boot_restart(regress.target_of("k5lp-goldilocks2")))
        r, ran = self.run_steps("k5lp-goldilocks2", W19P, 1)
        self.assertEqual((r.restarts, r.restart), (0, "the guest restarted during check-m1"))
        self.assertEqual(ran.count("ready"), 1)
        self.assertFalse(r.ok)


class GuestStepTest(unittest.TestCase):
    """guest_step on a local VM host through the VM's shell channel: tests/regress/step.py, a
    client of RUN_DIR's shell.sock, here served by a stand-in for the relay and the guest's agent
    (the frames of host/core/beanjar/access/guestshell.py). The step's line runs in the initramfs
    (webos-enter --initramfs), its output streams into the results as it comes, its status is the
    session's; a guest restart or power-off ends the wait."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.run_dir = os.path.join(self.tmp, "run")
        os.makedirs(self.run_dir)
        # a running VM: QEMU's pidfile (it removes it as it exits)
        open(os.path.join(self.run_dir, "qemu.pid"), "w").close()
        open(os.path.join(self.run_dir, regress.QEMU_SEEN), "w").close()
        socks = os.path.join(self.tmp, "s")
        os.mkdir(socks)
        os.symlink(socks, os.path.join(self.run_dir, "sockets"))
        self.sock_path = os.path.join(socks, gs.SOCK)
        self.results = os.path.join(self.tmp, "results")
        os.mkdir(self.results)
        self.sessions = []  # each session's (argv, the stdin it got)

    def serve(self, guests):
        """shell.sock answered: each connection by the next of guests, a function of (send, ended)
        that plays the guest's side of one session once it is open (ended: set at the end of its
        stdin); the connection stays until the client closes the session or goes."""
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.sock_path)
        srv.listen(8)
        self.addCleanup(srv.close)

        def one(conn, guest):
            reader = gs.Reader()
            stdin = bytearray()
            opened, ended, closed = threading.Event(), threading.Event(), threading.Event()

            def send(kind, payload=b""):
                conn.sendall(gs.frame(kind, 1, payload))

            def pump():
                try:
                    while data := conn.recv(65536):
                        for kind, _, payload in reader.feed(data):
                            if kind == gs.OPEN:
                                self.sessions.append((gs.parse_open(payload)[4], stdin))
                                opened.set()
                            elif kind == gs.STDIN and payload:
                                stdin.extend(payload)
                            elif kind == gs.STDIN:
                                ended.set()
                            elif kind == gs.CLOSE:
                                closed.set()
                except OSError:
                    pass
                ended.set()
                closed.set()

            conn.sendall(gs.hello())
            threading.Thread(target=pump, daemon=True).start()
            if opened.wait(10):
                guest(send, ended)
            closed.wait(30)
            conn.close()

        def accept():
            for guest in guests:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=one, args=(conn, guest), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()

    def step(self, *guests, save=None, until=None, arg="", timeout=1):
        """guest_step("boot") against guests (serve); (its status, r.text, the results' files and
        their contents), or None if it does not return within 40 s."""
        self.serve(guests)
        inst = object.__new__(regress.Instance)
        inst.iid, inst.run_dir = None, self.run_dir
        inst.env = {"RUN_DIR": self.run_dir, "LOG_DIR": self.tmp}
        a = argparse.Namespace(scale=0.1, timeout=timeout, dry_run=False)  # waits timeout + 2 s
        r = argparse.Namespace(text=None)
        done = []

        def call():
            try:
                return regress.guest_step(
                    regress.Host(None, TOP, False, inst),
                    a,
                    r,
                    "boot",
                    arg,
                    self.results,
                    save=save,
                    until=until,
                )
            except regress.GuestRestarted as e:
                return e

        t = threading.Thread(target=lambda: done.append(call()), daemon=True)
        t.start()
        t.join(40)
        if t.is_alive():
            return None
        files = {}
        for n in sorted(os.listdir(self.results)):
            with open(os.path.join(self.results, n), "rb") as f:
                files[n] = f.read()
        return done[0], r.text, files

    @staticmethod
    def answer(out, status=0):
        def guest(send, ended):
            for chunk in out:
                send(gs.STDOUT, chunk)
            if status is not None:
                send(gs.EXIT, gs.word(status))

        return guest

    def restart(self, n=1, under_way=False):
        """The unit's record of a guest restart in RUN_DIR (unit.run's restarts and restarting)."""
        with open(os.path.join(self.run_dir, "restarts"), "w") as f:
            f.write(f"{n}\n")
        if under_way:
            open(os.path.join(self.run_dir, "restarting"), "w").close()

    def test_output_and_status(self):
        got = self.step(self.answer([b"hel", b"lo\n"], 3))
        self.assertIsNotNone(got, "guest_step hung")
        status, text, files = got
        self.assertEqual((status, text), (3, "hello"))
        self.assertEqual(files, {"boot.rc": b"3\n", "boot.txt": b"hello\n"})

    def test_line_runs_in_the_initramfs_without_stdin(self):
        self.step(self.answer([b"x\n"]), arg="300")
        argv, _ = self.sessions[0]
        self.assertEqual(argv[:3], ["--initramfs", "/bin/sh", "-c"])
        self.assertEqual(
            argv[3],
            "exec </dev/null; REGRESS_STREAM=1 TIME_SCALE=0.1 sh /host/tests/regress/guest.sh "
            "boot 300",
        )

    def test_output_saved_by_name(self):
        status, text, files = self.step(self.answer([b"hello\n"]), save="kept")
        self.assertEqual((status, text), (0, "hello"))
        self.assertEqual(files["kept.txt"], b"hello\n")

    def test_agent_not_answered_yet_is_asked_again(self):
        def early(send, ended):
            send(gs.CLOSE, b"the VM's shell agent has not answered: the VM is still starting")

        got = self.step(early, early, self.answer([b"up\n"]))
        self.assertEqual(got[:2], (0, "up"))
        self.assertEqual(len(self.sessions), 3)

    def test_until_settles_the_wait(self):
        # the guest waits on its stdin for the host's word once the settling line has come
        def guest(send, ended):
            send(gs.STDOUT, b'{"state": "installing"}\n{"state": "installed"}\n')
            if ended.wait(5):
                send(gs.STDOUT, b"install.wait=1.2\n")
            send(gs.EXIT, gs.word(0))

        status, text, _ = self.step(guest, until=regress.INSTALL_SETTLED)
        self.assertEqual(status, 0)
        self.assertIn("install.wait=1.2", text)
        argv, stdin = self.sessions[0]
        self.assertEqual(bytes(stdin), b"settled\n")
        self.assertFalse(argv[3].startswith("exec </dev/null"))

    def test_until_not_matched_ends_stdin_at_its_limit(self):
        def guest(send, ended):
            send(gs.STDOUT, b'{"state": "installing"}\n')
            if ended.wait(20):
                send(gs.STDOUT, b"install.wait=0.1\n")
            send(gs.EXIT, gs.word(0))

        # the limit, 120 s scaled (12 s), within the step's own (20 s)
        status, text, _ = self.step(guest, until=regress.INSTALL_SETTLED, timeout=18)
        self.assertEqual((status, text.splitlines()[-1]), (0, "install.wait=0.1"))
        self.assertEqual(bytes(self.sessions[0][1]), b"")

    def test_timed_out_step_keeps_what_it_wrote(self):
        status, _, files = self.step(self.answer([b"half\n"], None), save="kept")
        self.assertEqual(status, 124)
        self.assertEqual((files["boot.txt"], files["kept.txt"]), (b"half\n", b"half\n"))
        self.assertNotIn("boot.rc", files)

    def test_guest_restart_ends_the_wait(self):
        got = self.step(lambda send, ended: self.restart(1))
        self.assertIsInstance(got[0], regress.GuestRestarted)
        self.assertEqual(got[0].step, "boot")

    def test_restart_under_way_ends_the_wait(self):
        got = self.step(lambda send, ended: self.restart(0, under_way=True))
        self.assertIsInstance(got[0], regress.GuestRestarted)

    def test_power_off_ends_the_wait(self):
        got = self.step(lambda send, ended: os.unlink(os.path.join(self.run_dir, "qemu.pid")))
        self.assertIsInstance(got[0], regress.GuestRestarted)
        self.assertTrue(got[0].off)

    def test_session_lost_to_a_restart(self):
        # the agent started again: the relay closes its sessions, the restart shows after
        def guest(send, ended):
            send(gs.CLOSE, b"the VM's shell agent started again (did the VM restart?)")
            time.sleep(0.5)
            self.restart(1)

        self.assertIsInstance(self.step(guest)[0], regress.GuestRestarted)

    def test_session_lost_with_the_guest_running(self):
        got = self.step(lambda send, ended: send(gs.CLOSE, b"gone"))
        self.assertIsNotNone(got, "guest_step hung")
        self.assertNotIn(got[0], (0, 124))
        self.assertNotIsInstance(got[0], regress.GuestRestarted)

    def test_restart_after_a_killed_step(self):
        # the guest's shutdown killed the step, whose status came before the reset showed
        def guest(send, ended):
            send(gs.STDOUT, b"Killed\n")
            send(gs.EXIT, gs.word(137))
            self.restart(1)

        self.assertIsInstance(self.step(guest)[0], regress.GuestRestarted)

    def test_no_answer_from_the_relay(self):
        got = self.step()  # shell.sock bound, nobody accepts: no hello comes
        self.assertIsNotNone(got, "guest_step hung")
        self.assertNotEqual(got[0], 0)


class LbStoppedItselfTest(unittest.TestCase):
    """guest.sh's tvservice step on a legacy-broadcast that is not the process it was at ready: it
    passes only on evidence of clean exits (tests/regress/lb-exit.sh): systemd's
    legacy-broadcast.service finished with result success, status 0 and no restart, every exit the
    hub logged of one it started has EXIT_CODE 0, and no crash report names it. Gone (lb_stopped_itself)
    or started again since by a call (lb_started_again), never any new pid."""

    UNIT = "Result=success\nExecMainStatus=0\nNRestarts=0\nActiveState=inactive\n"
    HUB = (
        "ls-hubd LSHUB_SRV_EXIT "
        '{"SERVICE_NAME":"com.webos.service.legacybroadcast","EXE":"/usr/sbin/setcpushares-ls2 '
        '/etc/systemd/system/scripts/legacy-broadcast.sh","STATE":3,"EXIT_CODE":0,"RESPAWN":0,"PID":2756}\n'
    )

    def run_case(self, call, unit=UNIT, crash="", hub="", release=""):
        import re

        with open(os.path.join(TOP, "tests", "regress", "guest.sh")) as f:
            text = f.read()
        funcs = "".join(
            re.search(rf"^{name}\(\) \{{.*?\n\}}\n", text, re.M | re.S).group(0)
            for name in ("lb_exits_clean", "lb_call", "lb_stopped_itself", "lb_started_again")
        )
        stubs = (
            f". {os.path.join(TOP, 'tests', 'regress', 'lb-exit.sh')}\nscale=1\n"
            'in_webos() { case "$1" in systemctl*) printf "%s" "$UNIT";; ls*) printf "%s" "$CRASH";;'
            ' for*) printf "%s" "$HUB";; pidof*) printf "%s" "$RELEASE";; esac; }\n'
            "wt() { echo '{\"returnValue\":true}'; }\nrelease_pids() { echo 77; }\n"
        )
        return subprocess.run(
            ["sh", "-c", stubs + funcs + call],
            env=dict(os.environ, UNIT=unit, CRASH=crash, HUB=hub, RELEASE=release),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def test_clean_exit_passes(self):
        r = self.run_case("lb_stopped_itself 5")
        self.assertEqual(r.returncode, 0, r.stdout)
        # W23L: the boot instance (1131) stopped itself, a call started 8891, which runs at the step
        r = self.run_case("lb_started_again 1131 8891", hub=self.HUB)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("started again since as 8891", r.stdout)

    def test_closed_again_after_the_call_passes(self):
        # o22n2-spacebuns with no channels: servicemanager's policy closes the instance the call
        # started moments later, so a second look at the pids finds none; the first one counts
        r = self.run_case(
            "n=0; release_pids() { n=$((n + 1)); [ $n -gt 1 ] || echo 7272; }; lb_stopped_itself none"
        )
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("pids now 7272", r.stdout)

    def test_everything_else_fails(self):
        ok = {
            "Result": "success",
            "ExecMainStatus": "0",
            "NRestarts": "0",
            "ActiveState": "inactive",
        }
        for key, value in (
            ("Result", "exit-code"),
            ("Result", "signal"),
            ("ExecMainStatus", "9"),
            ("NRestarts", "1"),
            ("ActiveState", "active"),
        ):
            unit = "".join(f"{k}={value if k == key else v}\n" for k, v in ok.items())
            for call in ("lb_stopped_itself 5", "lb_started_again 5 77"):
                self.assertNotEqual(self.run_case(call, unit=unit).returncode, 0, (call, unit))
        crashed = self.HUB.replace('"EXIT_CODE":0', '"EXIT_CODE":139')
        for call in ("lb_stopped_itself 5", "lb_started_again 5 77"):
            self.assertNotEqual(self.run_case(call, crash="legacy-broadcast.crash").returncode, 0)
            self.assertNotEqual(self.run_case(call, unit="").returncode, 0)
            r = self.run_case(call, hub=self.HUB + crashed)
            self.assertNotEqual(r.returncode, 0, call)
            self.assertIn("abnormal exit", r.stdout)
        # an old pid still beside the new one, or tvservice (RELEASE) itself under new pids: no
        self.assertNotEqual(self.run_case("lb_started_again 5,6 6,77").returncode, 0)
        self.assertNotEqual(self.run_case("lb_started_again 5 77", release="77").returncode, 0)


class DeviceCensusIntegrationTest(unittest.TestCase):
    def test_two_non_dry_targets_keep_snapshot_and_report_separate(self):
        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def __init__(self, root, target):
                self.root, self.target = root, target

            def run(self, cmd, timeout, protected=False, abort=False):
                out = os.path.join(self.root, "build/regress/census-integration", self.target)
                os.makedirs(os.path.join(out, "host"), exist_ok=True)
                if "host/scripts/vm-launcher start" in cmd:
                    return 1, "fake start stops before guest actions"
                if "host/scripts/vm-launcher stop" in cmd:
                    # Model the launcher's real saved snapshot location after stop.
                    snapshot = os.path.join(out, "saved", "20261006-stop")
                    os.makedirs(snapshot, exist_ok=True)
                    open(os.path.join(snapshot, ".done"), "w").close()
                    for folder in ("var-log", "tmp-logs"):
                        os.makedirs(os.path.join(snapshot, folder))
                    path = "/dev/first" if self.target == "h13-afro" else "/dev/second"
                    with open(os.path.join(snapshot, "dmesg.txt"), "w") as f:
                        f.write(f"open {path} failed: No such file or directory\n")
                return 0, ""

        a, _ = regress.parse(
            [NO_HOST, "--headless", "--run", "census-integration"], found=FOUND, env={}
        )
        self.assertFalse(a.dry_run)
        with (
            tempfile.TemporaryDirectory() as root,
            mock.patch.object(regress, "TOP", root),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            results = [
                regress.run_target(FakeHost(root, target), a, target, fw)
                for target, fw in (("h13-afro", WT1H), ("m3-goldilocks", W18R))
            ]
            run = os.path.join(root, "build/regress/census-integration")
            self.assertFalse(os.path.exists(os.path.join(run, "device-census.json")))
            for result, path in zip(results, ("/dev/first", "/dev/second")):
                report = result.device_census["report"]
                self.assertEqual(report, f"{result.target}/device-census.json")
                with open(os.path.join(run, report)) as f:
                    evidence = json.load(f)
                self.assertEqual(evidence["snapshot"], "20261006-stop")
                self.assertEqual(evidence["target"], result.target)
                self.assertEqual([r["path"] for r in evidence["failed_device_opens"]], [path])
                self.assertEqual(result.device_census["failed_open_groups"], 1)


class FailedStartTest(unittest.TestCase):
    def test_a_start_that_fails_before_the_launcher_leaves_its_error(self):
        """tests/regress/instance.py failing (a vm.toml it may not write): its error in the target's
        start.txt, the stop's in stop.txt, and the census without a report error."""

        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def __init__(self, root):
                self.root = root

            def run(self, cmd, timeout, protected=False, abort=False):
                if "tests/regress/instance.py" in cmd:
                    cmd = cmd.replace(
                        regress.tvsuite.instance_command(self.layers, self.display, self.broadcast),
                        "{ echo 'beanjar.base.Error: audio.backend: audio=dbus needs display=dbus'"
                        " >&2; exit 1; }",
                    )
                elif "host/scripts/vm-launcher stop" in cmd:  # its redirection only
                    cmd = cmd.replace("host/scripts/vm-launcher stop", "true")
                elif "vm-launcher" in cmd or "systemctl" in cmd or "/proc/" in cmd:
                    return 0, ""
                r = subprocess.run(["sh", "-c", cmd], cwd=self.root, capture_output=True, text=True)
                return r.returncode, r.stdout + r.stderr

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "failed-start"], found=FOUND, env={})
        with (
            tempfile.TemporaryDirectory() as root,
            mock.patch.object(regress, "TOP", root),
            contextlib.redirect_stdout(io.StringIO()) as said,
        ):
            r = regress.run_target(FakeHost(root), a, "h13-afro", WT1H)
            out = os.path.join(root, "build/regress/failed-start/h13-afro")
            with open(os.path.join(out, "start.txt")) as f:
                self.assertIn("audio=dbus needs display=dbus", f.read())
            self.assertTrue(os.path.isfile(os.path.join(out, "stop.txt")))
            self.assertTrue(os.path.isfile(os.path.join(out, "device-census.json")))
        self.assertEqual((r.steps["start"], r.steps["stop"]), ("FAIL", "PASS"))
        self.assertNotEqual(r.device_census["status"], "report-error")
        self.assertIn("start FAIL: tests/regress/instance.py: beanjar.base.Error", said.getvalue())


class QemuStartTest(unittest.TestCase):
    """The start step passes once QEMU runs: vm-launcher start returns when the unit does, while the
    launcher still builds images; a VM that never started is not one that powered off."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.run_dir = os.path.join(self.tmp, "run")
        os.makedirs(self.run_dir)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)

    def systemctl(self, status):
        path = os.path.join(self.bin, "systemctl")
        with open(path, "w") as f:
            f.write(f"#!/bin/sh\nexit {status}\n")
        os.chmod(path, 0o755)

    def sh(self, cmd):
        env = dict(
            os.environ, RUN_DIR=self.run_dir, PATH=self.bin + os.pathsep + os.environ["PATH"]
        )
        return subprocess.run(["sh", "-c", cmd], env=env, capture_output=True).returncode

    def seen(self):
        return os.path.exists(os.path.join(self.run_dir, regress.QEMU_SEEN))

    def test_never_started_is_not_off(self):
        # no QEMU yet (the launcher is still preparing): neither off nor restarted
        self.assertEqual(self.sh(regress.restart_check(0) + "exit 0"), 0)

    def test_gone_after_it_ran_is_off(self):
        open(os.path.join(self.run_dir, regress.QEMU_SEEN), "w").close()
        self.assertEqual(self.sh(regress.restart_check(0) + "exit 0"), regress.OFF)
        open(os.path.join(self.run_dir, "qemu.pid"), "w").close()
        self.assertEqual(self.sh(regress.restart_check(0) + "exit 0"), 0)

    def test_wait_passes_once_qemu_runs(self):
        self.systemctl(0)
        nap = subprocess.Popen(["sleep", "30"])
        self.addCleanup(nap.kill)
        self.assertEqual(self.sh(regress.qemu_wait("u", 1)), 124)  # no pidfile yet
        self.assertFalse(self.seen())
        with open(os.path.join(self.run_dir, "qemu.pid"), "w") as f:
            f.write(str(nap.pid))
        self.assertEqual(self.sh(regress.qemu_wait("u", 5)), 0)
        self.assertTrue(self.seen())

    def test_stale_pidfile_is_not_running(self):
        self.systemctl(0)
        gone = subprocess.Popen(["true"])
        gone.wait()
        with open(os.path.join(self.run_dir, "qemu.pid"), "w") as f:
            f.write(str(gone.pid))
        self.assertEqual(self.sh(regress.qemu_wait("u", 1)), 124)
        self.assertFalse(self.seen())

    def test_wait_fails_when_the_unit_ends_first(self):
        self.systemctl(3)
        self.assertEqual(self.sh(regress.qemu_wait("u", 30)), regress.UNIT_ENDED)
        self.assertFalse(self.seen())

    def run_start(self, wait_rc):
        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def __init__(self):
                self.commands = []

            def run(self, cmd, timeout, protected=False, abort=False):
                self.commands.append(cmd)
                if "sh -c" in cmd and "qemu.pid" in cmd and "is-active" in cmd:
                    return wait_rc, ""
                return 0, ""

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "qemu-start"], found=FOUND, env={})
        host = FakeHost()
        with (
            mock.patch.object(regress, "boot_and_check", side_effect=RuntimeError("booted")),
            contextlib.redirect_stdout(io.StringIO()) as said,
        ):
            try:
                r = regress.run_target(host, a, "h13-afro", WT1H)
            except RuntimeError:
                r = None
        return r, host.commands, said.getvalue()

    def test_start_fails_when_the_unit_ends_before_qemu(self):
        r, commands, said = self.run_start(regress.UNIT_ENDED)
        self.assertEqual(r.steps["start"], "FAIL")
        self.assertIn("unit ended before QEMU was running", said)
        starts = [i for i, c in enumerate(commands) if "host/scripts/vm-launcher start" in c]
        waits = [i for i, c in enumerate(commands) if "kill -0" in c]
        self.assertEqual(len(waits), 1)
        self.assertLess(starts[0], waits[0])
        # the console logs are kept, and the stop still runs
        self.assertTrue(any("start-$f" in c and "webos.log" in c for c in commands))
        self.assertTrue(any("host/scripts/vm-launcher stop" in c for c in commands))

    def test_start_times_out_without_qemu(self):
        r, _, said = self.run_start(124)
        self.assertEqual(r.steps["start"], "TIMEOUT")
        self.assertIn("QEMU not running", said)

    def test_start_passes_when_qemu_runs(self):
        r, commands, _ = self.run_start(0)
        self.assertIsNone(r)  # went on to the boot steps
        clear = [i for i, c in enumerate(commands) if f'rm -f "$RUN_DIR/{regress.QEMU_SEEN}"' in c]
        launch = [i for i, c in enumerate(commands) if "host/scripts/vm-launcher start" in c]
        self.assertLess(clear[0], launch[0])

    def test_power_off_keeps_the_console_log(self):
        calls = []

        class FakeHost:
            inst = regress.Instance("fake")

            def run(self, cmd, timeout, protected=False, abort=False):
                calls.append(cmd)
                return 0, ""

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "poweroff"], found=FOUND, env={})
        r = regress.Result("h13-afro", WT1H)
        r.restarts = 0
        with contextlib.redirect_stdout(io.StringIO()):
            ok = regress.follow_restart(
                FakeHost(), a, r, "h13-afro", regress.GuestRestarted("boot", off=True), "out/t"
            )
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)
        self.assertIn("webos.log", calls[0])
        self.assertIn("out/t/host/poweroff-$f", calls[0])


class CaptureTest(unittest.TestCase):
    def test_capture_verdict_even_when_start_or_stop_fails(self):
        class FakeHost:
            inst = regress.Instance("fake")
            host = None

            def __init__(self, stop_rc, capture_rc):
                self.stop_rc, self.capture_rc, self.commands = stop_rc, capture_rc, []

            def run(self, cmd, timeout, protected=False, abort=False):
                self.commands.append(cmd)
                if "host/scripts/vm-launcher start" in cmd:
                    return 1, "start failed"
                if "host/scripts/vm-launcher stop" in cmd:
                    return self.stop_rc, "stop failed"
                if "pcap-summary.py" in cmd:
                    return (
                        self.capture_rc,
                        "LG contact: none" if not self.capture_rc else "capture invalid",
                    )
                return 0, ""

        a, _ = regress.parse(
            [NO_HOST, "--headless", "--run", "capture-test"], found=FOUND, env={"NET_LINK": "off"}
        )
        for stop_rc, capture_rc, expected in ((0, 0, "PASS"), (0, 1, "FAIL"), (1, 0, "FAIL")):
            host = FakeHost(stop_rc, capture_rc)
            with contextlib.redirect_stdout(io.StringIO()):
                r = regress.run_target(host, a, "h13-afro", WT1H)
            self.assertEqual(
                (r.steps["start"], r.steps["capture"], r.ok), ("FAIL", expected, False)
            )
            self.assertEqual(sum("pcap-summary.py" in c for c in host.commands), 1)
            self.assertLess(
                next(
                    i for i, c in enumerate(host.commands) if "host/scripts/vm-launcher stop" in c
                ),
                next(i for i, c in enumerate(host.commands) if "pcap-summary.py" in c),
            )
        check_cmd = next(c for c in host.commands if "pcap-summary.py" in c)
        with tempfile.TemporaryDirectory() as d:
            target_dir = os.path.join(d, "build/regress/capture-test/h13-afro")
            os.makedirs(target_dir)
            p = subprocess.run(["sh", "-c", check_cmd], cwd=d, capture_output=True)
            self.assertEqual(p.returncode, 1)
            with open(os.path.join(target_dir, "pcap-lg.txt"), "rb") as f:
                self.assertEqual(
                    f.read(), b"capture missing: build/regress/capture-test/h13-afro/net.pcap\n"
                )
        remote, _ = regress.parse(
            ["--headless", "-j", "1", "--run", "capture-remote-fail"],
            found=FOUND,
            env={"NET_LINK": "off"},
        )
        # the local copy of the remote run goes under regress.TOP: a directory of the test's own
        with (
            tempfile.TemporaryDirectory() as top,
            mock.patch.object(regress, "TOP", top),
            mock.patch.object(regress, "local", return_value=1),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            host = FakeHost(0, 0)
            host.host, host.dest = "vmhost", "beanjar"  # its results copied back from there
            r = regress.run_target(host, remote, "h13-afro", WT1H)
        self.assertEqual(r.steps["capture"], "FAIL")
        self.assertFalse(r.ok)

    def test_pcap_summary_valid_empty_truncated_and_lg(self):
        script = os.path.join(TOP, "tests/regress/netstub/pcap-summary.py")

        def header(endian="<", nanoseconds=False):
            magic = 0xA1B23C4D if nanoseconds else 0xA1B2C3D4
            return struct.pack(endian + "IHHIIII", magic, 2, 4, 0, 0, 65536, 1)

        def packet(name):
            qname = b"".join(bytes((len(x),)) + x.encode() for x in name.split(".")) + b"\0"
            dns = struct.pack(">HHHHHH", 1, 0, 1, 0, 0, 0) + qname + struct.pack(">HH", 1, 1)
            udp = struct.pack(">HHHH", 12345, 53, 8 + len(dns), 0) + dns
            ip = (
                b"\x45\0"
                + struct.pack(">H", 20 + len(udp))
                + b"\0\0\0\0\x40\x11\0\0"
                + bytes((10, 0, 2, 15, 10, 0, 2, 3))
            )
            return b"\0" * 12 + b"\x08\0" + ip + udp

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "net.pcap")

            def check(content):
                with open(path, "wb") as f:
                    f.write(content)
                return subprocess.run(
                    [sys.executable, script, path, "--lg"], capture_output=True, text=True
                )

            for e, ns in (("<", False), (">", False), ("<", True), (">", True)):
                r = check(header(e, ns))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("LG contact: none", r.stdout)
            good = packet("example.com")
            for e, ns in (("<", False), (">", False), ("<", True), (">", True)):
                record = struct.pack(e + "IIII", 0, 0, len(good), len(good)) + good
                r = check(header(e, ns) + record)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("example.com", r.stdout)
            lg = packet("service.lge.com")
            record = struct.pack("<IIII", 0, 0, len(lg), len(lg)) + lg
            r = check(header() + record)
            self.assertEqual(r.returncode, 1)
            self.assertIn("LG contact: DNS query for service.lge.com", r.stdout)
            shortened = header() + struct.pack("<IIII", 0, 0, len(good), len(good) + 1) + good
            self.assertNotEqual(check(shortened).returncode, 0)
            r = subprocess.run([sys.executable, script, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for broken in (
                b"",
                header()[:23],
                header() + b"\0" * 15,
                header() + struct.pack("<IIII", 0, 0, len(good), len(good)) + good[:-1],
                header() + struct.pack("<IIII", 0, 0, 65537, 65537),
                header()[:20] + struct.pack("<I", 101),
            ):
                r = check(broken)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)


class InterruptTest(unittest.TestCase):
    """An interrupted run (Ctrl-C, SIGTERM, SIGHUP: regress.INTERRUPT) stops each lane at its next
    command, cuts its guest step's wait short, stops its VM at once and reports the target as
    INTERRUPTED."""

    def tearDown(self):
        regress.INTERRUPT.clear()

    def lane(self, at):
        """run_target of a headless lane whose run is interrupted at: "wait" (while the boot step
        waits for the guest) or "end" (as the boot step ends); its Result, commands and output."""
        out = "build/regress/intr-test/h13-afro"

        class H(regress.Host):
            """Every command through Host.run's checks (dry: nothing runs); the guest's answers
            faked."""

            def __init__(self):
                super().__init__(None, "dest", True, regress.Instance("fake"))
                self.commands = []

            def run(self, cmd, timeout, protected=False, abort=False):
                rc, _ = super().run(cmd, timeout, protected, abort)
                self.commands.append((cmd, protected))
                if at == "wait" and "tests/regress/step.py" in cmd:
                    regress.INTERRUPT.set()
                    if abort and self.lane:
                        # the wait, abortable, cut short (Host._run_abortable's)
                        raise regress.Interrupted(cmd)
                if "tests/regress/step.py" in cmd and f" ready '" in cmd:
                    regress.INTERRUPT.set()
                    return 0, "0\nREADY 41.5 s 123,456\n"
                return rc, ""

        a, _ = regress.parse([NO_HOST, "--headless", "--run", "intr-test"], found=FOUND, env={})
        h = H()
        with (
            tempfile.TemporaryDirectory() as top,
            mock.patch.object(regress, "TOP", top),
            contextlib.redirect_stdout(io.StringIO()) as said,
        ):
            r = regress.run_target(h, a, "h13-afro", WT1H)
        cmds = [c for c, _ in h.commands]
        stop = next(i for i, c in enumerate(cmds) if "host/scripts/vm-launcher stop" in c)
        # the VM is stopped (protected: not cut short) and the lane's leftovers looked for
        self.assertTrue(h.commands[stop][1])
        self.assertIn(regress.Instance("fake").orphans, cmds[stop:])
        self.assertFalse(any("check-m1" in c for c in cmds))
        self.assertFalse(h.lane)
        self.assertFalse(r.ok)
        self.assertEqual(
            (r.verdict, r.steps["start"], r.steps["stop"]), ("INTERRUPTED", "PASS", "PASS")
        )
        self.assertIn("h13-afro: INTERRUPTED in", said.getvalue())
        self.assertIn("INTERRUPTED", r.row())
        rest = ["app-calls", "tvservice", "checklist", "ssh", "idle-cpu", "standby"]
        self.assertEqual([s for s, v in r.steps.items() if v == "-"][-len(rest) :], rest)
        return r

    def test_lane_stops_at_the_end_of_its_step(self):
        # the boot step ended (its verdict stands); the next one does not start
        r = self.lane("end")
        self.assertEqual((r.steps["ready"], r.steps["check-m1"]), ("PASS", "INTERRUPTED"))
        self.assertEqual(r.interrupted, "check-m1")

    def test_lane_stops_within_its_wait(self):
        r = self.lane("wait")
        self.assertEqual((r.steps["ready"], r.steps["check-m1"]), ("INTERRUPTED", "-"))
        self.assertEqual(r.interrupted, "ready")

    def test_commands_after_the_interrupt(self):
        h = regress.Host(None, "dest", False, regress.Instance("intr-cmd"))
        regress.INTERRUPT.set()
        # outside a lane's steps (preparation, the run's own checks) and a lane's stop: run
        self.assertEqual(h.run("echo x", 30), (0, "x\n"))
        h.lane = True
        self.assertEqual(h.run("echo y", 30, protected=True), (0, "y\n"))
        with self.assertRaises(regress.Interrupted):
            h.run("echo z", 30)
        with self.assertRaises(regress.Interrupted):
            h.run("echo z", 30, abort=True)

    def test_abort_ends_the_wait_and_its_children(self):
        h = regress.Host(None, "dest", False, regress.Instance("intr-wait"))
        h.lane = True
        with tempfile.TemporaryDirectory() as d:
            pidfile = os.path.join(d, "pid")
            threading.Timer(0.5, regress.INTERRUPT.set).start()
            began = time.monotonic()
            with self.assertRaises(regress.Interrupted):
                h.run(f"sleep 60 & echo $! > {pidfile}; wait", 90, abort=True)
            self.assertLess(time.monotonic() - began, 5)
            with open(pidfile) as f:
                pid = int(f.read())

        # the wait's own children went with it (its process group)
        # (a killed process nobody reaps, as under a container's init, stays a zombie: not running)
        def running():
            try:
                with open(f"/proc/{pid}/stat") as f:
                    return f.read().rpartition(")")[2].split()[0] not in ("Z", "X")
            except OSError:
                return False

        for _ in range(50):
            if not running():
                break
            time.sleep(0.1)
        else:
            self.fail(f"sleep {pid} still runs")

    def test_abortable_wait_without_interrupt(self):
        h = regress.Host(None, "dest", False, regress.Instance("intr-plain"))
        h.lane = True
        self.assertEqual(h.run("echo a; exit 3", 30, abort=True), (3, "a\n"))
        self.assertEqual(h.run("sleep 5", 1, abort=True)[0], 124)

    def test_schedule_sets_interrupt_and_keeps_results(self):
        import _thread

        def work(x, host):
            if x == 0:
                _thread.interrupt_main()  # as Ctrl-C (or SIGTERM, SIGHUP) would
                return "stopped" if regress.INTERRUPT.wait(10) else "ran on"
            return "started after the interrupt"

        with (
            contextlib.redirect_stdout(io.StringIO()) as said,
            self.assertRaises(regress.RunInterrupted) as e,
        ):
            regress.schedule_hosts([0, 1, 2], [("a", 1)], work)
        self.assertIsInstance(e.exception, KeyboardInterrupt)
        self.assertEqual(e.exception.results, [(0, "stopped")])
        self.assertIn("stop at their current step", said.getvalue())

    def test_summary_says_interrupted(self):
        r = regress.Result("h13-afro", WT1H, "headless")
        r.steps.update({s: "PASS" for s in r.steps})
        self.assertEqual(r.verdict, "PASS")
        r.interrupted = "standby"
        self.assertEqual((r.ok, r.verdict), (False, "INTERRUPTED"))
        self.assertTrue(regress.table([r], "headless").splitlines()[1].endswith("INTERRUPTED"))
        r.skipped = "no gl layer"
        self.assertEqual(r.verdict, "SKIP")


class FakeCoordinator:
    """What Claims asks of the labgrid coordinator, in memory (no labgrid)."""

    def __init__(self, places, busy=0, fail=None):
        self.places = {n: dict(acquired=None, changed=time.time(), comment="") for n in places}
        self.busy, self.fail = (
            busy,
            fail,
        )  # polls that say waiting; a place name that has no listing
        self.calls = []

    def __call__(self, address):
        self.calls.append(("connect", address))
        return self

    def place(self, name):
        return self.places.get(name)

    def reserve(self, name):
        self.calls.append(("reserve", name))
        return "tok-" + name

    def poll(self, token):
        self.calls.append(("poll", token))
        if self.busy:
            self.busy -= 1
            return "waiting"
        return "allocated"

    def cancel(self, token):
        self.calls.append(("cancel", token))

    def acquire(self, name):
        self.calls.append(("acquire", name))
        self.places[name]["acquired"] = "me/x"

    def release(self, name):
        self.calls.append(("release", name))
        self.places[name]["acquired"] = None

    def comment(self, name, text):
        self.calls.append(("comment", name))
        self.places[name]["comment"] = text

    def close(self):
        self.calls.append(("close",))


class SettingsFileTests(unittest.TestCase):
    """tests/regress.local.toml: keys, types, overrides, which checkout's file, the VM hosts' copy."""

    FILE = (
        'coordinator = "lab:1"\nhosts = ["pi", "rock@b1"]\nsync = "my-sync"\ndest = "elsewhere"\n'
    )

    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top)
        for name, value in (("TOP", self.top), ("config_path", REAL_CONFIG_PATH)):
            patch = mock.patch.object(regress, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def toml(self, text, top=None):
        path = os.path.join(top or self.top, "tests", "regress.local.toml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def git(self, *argv, cwd):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *argv],
            cwd=cwd,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def args(self, *argv, env=None):
        a, _ = _parse(["--target", "m2-dreadlocks", *argv], found=FOUND, env=env or {})
        return a

    def test_keys_come_from_the_file(self):
        self.toml(self.FILE)
        a = self.args()
        self.assertEqual(
            (a.hosts, a.local, a.sync, a.dest, a.coordinator),
            (["pi", "rock@b1"], False, "my-sync", "elsewhere", "lab:1"),
        )

    def test_no_file_and_empty_hosts_run_here(self):
        a = self.args()
        self.assertEqual(
            (a.hosts, a.local, a.dest, a.sync, a.coordinator), ([], True, "beanjar", "", None)
        )
        self.toml("hosts = []\n")
        a = self.args()
        self.assertEqual((a.hosts, a.local), ([], True))

    def test_environment_overrides_the_file(self):
        self.toml(self.FILE)
        env = {
            "REGRESS_HOST": "x y",
            "REGRESS_SYNC": "env-sync",
            "DEST": "envdest",
            "REGRESS_COORDINATOR": "env:2",
        }
        a = self.args(env=env)
        self.assertEqual(
            (a.hosts, a.sync, a.dest, a.coordinator), (["x", "y"], "env-sync", "envdest", "env:2")
        )

    def test_host_option_overrides_both(self):
        self.toml(self.FILE)
        a = self.args("--host", "opt", env={"REGRESS_HOST": "env"})
        self.assertEqual(a.hosts, ["opt"])

    def test_unknown_key_and_wrong_types_are_errors(self):
        path = os.path.join(self.top, "tests", "regress.local.toml")
        for text, key in (
            ('hostz = ["a"]\n', "hostz"),
            ('hosts = "pi"\n', "hosts"),
            ('hosts = ["pi", 3]\n', "hosts"),
            ("sync = 3\n", "sync"),
            ("dest = [1]\n", "dest"),
            ("coordinator = true\n", "coordinator"),
        ):
            self.toml(text)
            with self.assertRaises(regress.ConfigError) as e:
                self.args()
            self.assertIn(path, str(e.exception))
            self.assertIn(key, str(e.exception))

    def test_worktree_reads_the_main_checkouts_file(self):
        main = os.path.join(self.top, "main")
        os.mkdir(main)
        self.git("init", "-q", "-b", "main", cwd=main)
        self.git("commit", "-q", "--allow-empty", "-m", "x", cwd=main)
        wt = os.path.join(self.top, "wt")
        self.git("worktree", "add", "-q", wt, cwd=main)
        self.toml('coordinator = "main:1"\n', main)
        self.toml('coordinator = "worktree:1"\n', wt)  # never read
        self.assertEqual(regress.main_checkout(wt), os.path.realpath(main))
        self.assertEqual(regress.main_checkout(main), os.path.realpath(main))
        self.assertEqual(regress.coordinator_address({}, wt), "main:1")
        self.assertEqual(regress.coordinator_address({}, main), "main:1")

    def test_tree_that_is_not_a_repository_reads_its_own(self):
        self.toml('coordinator = "own:1"\n')
        self.assertEqual(regress.main_checkout(self.top), self.top)
        self.assertEqual(regress.coordinator_address({}), "own:1")
        # a subdirectory of a repository is not that repository's top either
        self.git("init", "-q", cwd=self.top)
        sub = os.path.join(self.top, "sub")
        self.toml('coordinator = "sub:1"\n', sub)
        self.assertEqual(regress.main_checkout(sub), sub)
        self.assertEqual(regress.coordinator_address({}, sub), "sub:1")

    def test_host_copy_has_the_coordinator_only_and_never_overwrites(self):
        self.toml(self.FILE)
        cmd = regress.hostsrc.seed_config_cmd(self.args("--host", "pi").coordinator)
        home = os.path.join(self.top, "hostdest")
        os.makedirs(home)
        subprocess.run(["sh", "-c", cmd], cwd=home, check=True)
        target = os.path.join(home, "tests", "regress.local.toml")
        with open(target, "rb") as f:
            self.assertEqual(tomllib.load(f), {"coordinator": "lab:1"})
        with open(target, "w") as f:
            f.write('coordinator = "host-own:9"\nhosts = ["other"]\n')
        subprocess.run(["sh", "-c", cmd], cwd=home, check=True)  # the host's own file stays
        with open(target) as f:
            self.assertEqual(f.read(), 'coordinator = "host-own:9"\nhosts = ["other"]\n')

    def test_tree_step_writes_the_copy_only_with_a_coordinator(self):
        calls = []

        def fake_run(host, cmd, timeout, **kw):
            calls.append((host.host, host.dest, cmd))
            return 0, ""

        with mock.patch.object(regress.Host, "run", fake_run):
            self.assertTrue(regress.seed_config(self.args("--host", "pi"), "pi"))
            self.assertEqual(calls, [])  # no coordinator: nothing written
            a = self.args("--host", "pi", env={"REGRESS_COORDINATOR": "c:1"})
            self.assertTrue(regress.seed_config(a, "pi"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ("pi", "beanjar"))  # in the host's checkout
        self.assertIn("test -e tests/regress.local.toml ||", calls[0][2])
        self.assertIn("c:1", calls[0][2])
        for key in ("hosts", "sync", "dest"):
            self.assertNotIn(key, calls[0][2])


ME = f"(pid {os.getpid()} on {os.uname().nodename})"


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        # a checkout of their own: no test reads this one's tests/regress.local.toml
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top)
        for name, value in (("TOP", self.top), ("config_path", REAL_CONFIG_PATH)):
            patch = mock.patch.object(regress, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def toml(self, text):
        os.makedirs(os.path.join(self.top, "tests"), exist_ok=True)
        with open(os.path.join(self.top, "tests", "regress.local.toml"), "w") as f:
            f.write(text)

    def args(self, *argv):
        a, _ = regress.parse(["--no-sync", "--target", "m2-dreadlocks", *argv], found=FOUND)
        a.run, a.source = "media-m2", {"commit": "9286d1de" + "0" * 32}
        return a

    def claims(self, fake, hosts=("pi", "rock@board-1.example.net"), **kw):
        a = self.args(*[x for h in hosts for x in ("--host", h)])
        c = regress.Claims(
            a,
            fake,
            env={"REGRESS_COORDINATOR": "c:1", "REGRESS_PLACE_PREFIX": "t-"},
            sleep=lambda s: None,
            **kw,
        )
        c.total = 26
        return c

    def test_place_names(self):
        self.assertEqual(regress.place_name("rock@board-1.example.net", {}), "board-1")
        self.assertEqual(
            regress.place_name("raspberrypi", {"REGRESS_PLACE_PREFIX": "x-"}), "x-raspberrypi"
        )

    def test_dry_run_claims_nothing(self):
        fake = FakeCoordinator([])
        env = {"REGRESS_COORDINATOR": "c:1"}
        for argv in (["--host", "pi", "-n"], [NO_HOST, "-n"]):
            with contextlib.redirect_stdout(io.StringIO()):
                with regress.Claims(self.args(*argv), fake, env=env):
                    pass
        self.assertEqual(fake.calls, [])

    def test_no_coordinator_claims_nothing(self):
        # nothing configured: local or on VM hosts, nothing is claimed and the run says so once;
        # LG_COORDINATOR in the environment is ignored
        for argv in ([NO_HOST], ["--host", "pi"]):
            fake = FakeCoordinator(["pi", "box"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                with regress.Claims(
                    self.args(*argv), fake, env={"LG_COORDINATOR": "lab:1"}, hostname="box"
                ):
                    pass
            self.assertEqual(fake.calls, [])
            self.assertEqual(out.getvalue().count("not claiming hosts"), 1)
            self.assertIn("tests/regress.local.toml", out.getvalue())
            self.assertIn("REGRESS_COORDINATOR", out.getvalue())

    def test_coordinator_from_file_and_environment(self):
        self.assertIsNone(regress.coordinator_address({}))
        self.toml('coordinator = "coord.example:20408"\n')
        self.assertEqual(regress.coordinator_address({}), "coord.example:20408")
        self.assertEqual(regress.coordinator_address({"REGRESS_COORDINATOR": "other:1"}), "other:1")
        self.assertEqual(
            regress.coordinator_address({"LG_COORDINATOR": "lab:1"}), "coord.example:20408"
        )
        fake = FakeCoordinator(["box"])
        with contextlib.redirect_stdout(io.StringIO()):
            with regress.Claims(self.args(NO_HOST), fake, env={}, hostname="box"):
                pass
        self.assertEqual(fake.calls[0], ("connect", "coord.example:20408"))

    def test_unknown_key_in_file_is_an_error(self):
        self.toml('coordinater = "coord.example:20408"\n')
        with self.assertRaisesRegex(regress.ConfigError, "regress.local.toml.*coordinater"):
            regress.coordinator_address({})

    def test_no_host_means_this_machine(self):
        a = self.args(NO_HOST)
        self.assertEqual(a.hosts, [])
        c = regress.Claims(
            a, FakeCoordinator([]), env={"REGRESS_PLACE_PREFIX": "t-"}, hostname="Box.example.net"
        )
        self.assertEqual(c.places, {None: "t-Box"})

    def test_local_run_claims_its_own_place(self):
        fake = FakeCoordinator(["t-box"])
        c = regress.Claims(
            self.args(NO_HOST),
            fake,
            env={"REGRESS_COORDINATOR": "c:1", "REGRESS_PLACE_PREFIX": "t-"},
            sleep=lambda s: None,
            hostname="box.example.net",
        )
        with contextlib.redirect_stdout(io.StringIO()):
            with c:
                self.assertEqual([x[1] for x in fake.calls if x[0] == "acquire"], ["t-box"])
                self.assertIn("media-m2", fake.places["t-box"]["comment"])
        self.assertIsNone(fake.places["t-box"]["acquired"])

    def test_local_run_without_a_place_goes_on(self):
        fake = FakeCoordinator(["t-pi"])
        c = regress.Claims(
            self.args(NO_HOST),
            fake,
            env={"REGRESS_COORDINATOR": "c:1", "REGRESS_PLACE_PREFIX": "t-"},
            hostname="pc",
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out), c:
            pass
        self.assertEqual(out.getvalue().count("no place t-pc"), 1)
        self.assertFalse(any(x[0] in ("reserve", "acquire") for x in fake.calls))

    def test_local_run_with_unreachable_coordinator_fails(self):
        def refuse(address):
            raise regress.ClaimError("cannot be reached")

        env = {"REGRESS_COORDINATOR": "c:1"}
        with self.assertRaisesRegex(regress.ClaimError, "cannot be reached"):
            with regress.Claims(self.args(NO_HOST), refuse, env=env, hostname="box"):
                pass

    def test_unreachable_coordinator_fails(self):
        def refuse(address):
            raise regress.ClaimError(f"the labgrid coordinator at {address} cannot be reached")

        with self.assertRaisesRegex(regress.ClaimError, "cannot be reached"):
            with regress.Claims(
                self.args("--host", "pi"), refuse, env={"REGRESS_COORDINATOR": "c:1"}
            ):
                pass

    def test_claims_in_place_order_and_releases(self):
        fake = FakeCoordinator(["t-pi", "t-board-1"])
        with contextlib.redirect_stdout(io.StringIO()):
            with self.claims(fake):
                self.assertEqual(
                    [c[1] for c in fake.calls if c[0] == "acquire"], ["t-board-1", "t-pi"]
                )
                self.assertTrue(all(p["acquired"] for p in fake.places.values()))
        self.assertFalse(any(p["acquired"] for p in fake.places.values()))
        self.assertEqual(fake.calls[-1], ("close",))
        self.assertEqual(fake.places["t-pi"]["comment"], "")

    def test_waits_and_names_the_holder(self):
        fake = FakeCoordinator(["t-pi"], busy=3)
        fake.places["t-pi"].update(acquired="box/other", comment="old-run @abc  run 1/2 done")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.claims(fake, hosts=("pi",)):
            pass
        self.assertIn("waiting for t-pi: held by box/other", out.getvalue())
        self.assertIn("old-run @abc", out.getvalue())
        self.assertEqual(sum(1 for c in fake.calls if c[0] == "poll"), 4)

    def stale_place(self, comment, alive, reservation="tok-old", **kw):
        fake = FakeCoordinator(["t-pi"])
        fake.places["t-pi"].update(acquired="box/other", comment=comment, reservation=reservation)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.claims(fake, hosts=("pi",), alive=alive, **kw):
            pass
        return fake, out.getvalue()

    def test_dead_holder_is_released(self):
        seen = []
        fake, out = self.stale_place(
            "old-run (pid 4242 on box) @abc  run 1/2 done",
            lambda node, pid: seen.append((node, pid)) or False,
        )
        self.assertEqual(seen, [("box", 4242)])
        self.assertLess(
            fake.calls.index(("cancel", "tok-old")), fake.calls.index(("release", "t-pi"))
        )
        self.assertLess(
            fake.calls.index(("release", "t-pi")), fake.calls.index(("reserve", "t-pi"))
        )
        self.assertIn("its holder, run old-run (pid 4242 on box), is gone", out)
        self.assertNotIn("waiting for t-pi", out)
        self.assertIn("holding t-pi", out)

    def test_live_unreachable_or_unknown_holder_is_kept(self):
        for comment, alive in (
            ("old-run (pid 4242 on box) @abc  run 1/2 done", lambda n, p: True),
            ("old-run (pid 4242 on far) @abc  run 1/2 done", lambda n, p: None),
            ("old-run @abc  run 1/2 done", lambda n, p: False),  # no pid recorded
            ("someone's note", lambda n, p: False),
            ("", lambda n, p: False),
        ):
            with self.subTest(comment=comment):
                fake, out = self.stale_place(comment, alive)
                self.assertNotIn(("cancel", "tok-old"), fake.calls)
                self.assertNotIn("is gone", out)
                self.assertIn("waiting for t-pi: held by box/other", out)

    def test_holder_alive(self):
        def ran(rc, out):
            return lambda cmd, **kw: types.SimpleNamespace(returncode=rc, stdout=out, cmd=cmd)

        here = "box"
        self.assertIs(
            regress.holder_alive("box", 1, here, ran(0, "python3 scripts/regress run x \n")), True
        )
        self.assertIs(regress.holder_alive("box", 1, here, ran(0, "GONE\n")), False)
        self.assertIs(
            regress.holder_alive("box", 1, here, ran(0, "bash -l \n")), False
        )  # pid reused
        self.assertIs(regress.holder_alive("far", 1, here, ran(255, "")), None)  # ssh failed
        self.assertIs(regress.holder_alive("far", 1, here, ran(0, "GONE\n")), False)
        calls = []
        regress.holder_alive(
            "far", 7, here, lambda cmd, **kw: calls.append(cmd) or ran(0, "GONE")(cmd)
        )
        self.assertEqual(calls[0][0], "ssh")
        self.assertIn("far", calls[0])
        calls.clear()
        regress.holder_alive(
            "box", 7, here, lambda cmd, **kw: calls.append(cmd) or ran(0, "GONE")(cmd)
        )
        self.assertEqual(calls[0][0], "sh")

        def boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)

        self.assertIs(regress.holder_alive("far", 1, here, boom), None)

    def test_holder_alive_on_this_machine(self):
        self.assertIs(regress.holder_alive(os.uname().nodename, 2**22 + 12345), False)

    def test_host_lock_of_a_dead_holder_is_free(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        dest = os.path.join(d, "checkout")
        with open(dest + ".lock.who", "w") as f:
            f.write("scripts/regress run gone (pid 1 on box)\n")
        cmd = regress.hostsrc.lock_cmd(dest, "run new")
        run = lambda: subprocess.Popen(
            ["bash", "-c", cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )
        first = run()
        self.assertEqual(first.stdout.readline().strip(), "LOCKED")
        second = run()
        self.assertEqual(second.stdout.readline().strip(), "BUSY")
        self.assertIn("run new", second.stdout.read())
        second.wait()
        first.stdin.close()
        first.wait()
        third = run()  # the holder is gone: the stale who file does not make it busy
        self.assertEqual(third.stdout.readline().strip(), "LOCKED")
        third.stdin.close()
        third.wait()

    def test_missing_place(self):
        with self.assertRaisesRegex(regress.ClaimError, "no place t-pi"):
            with self.claims(FakeCoordinator([]), hosts=("pi",)):
                pass

    def test_comment_shows_progress(self):
        fake = FakeCoordinator(["t-pi"])
        with contextlib.redirect_stdout(io.StringIO()), self.claims(fake, hosts=("pi",)) as c:
            self.assertEqual(
                fake.places["t-pi"]["comment"],
                f"media-m2 {ME} @9286d1de  run 0/26 done, 0 failed  |  here: idle",
            )
            r = regress.Result("k8hp-queue", W15M, "graphics")
            for s in list(r.steps)[:2]:
                r.steps[s] = "PASS"
            c.track("pi", r)
            c.done, c.failed = 14, 2
            c.push()
            n = len(r.steps)
            self.assertEqual(
                fake.places["t-pi"]["comment"],
                f"media-m2 {ME} @9286d1de  run 14/26 done, 2 failed  |  here: k8hp-queue tv-ready (3/{n})",
            )
            before = len(fake.calls)
            c.push()  # nothing changed: no call
            self.assertEqual(len(fake.calls), before)
            r.steps.update({s: "PASS" for s in r.steps})
            c.finished("pi", r)
            self.assertEqual((c.done, c.failed), (15, 2))

    def test_comment_says_what_the_run_waits_for(self):
        fake = FakeCoordinator(["t-pi"])
        with contextlib.redirect_stdout(io.StringIO()), self.claims(fake, hosts=("pi",)) as c:
            c.wait_for("the build lock (media-m1b)")
            c.push()
            self.assertEqual(
                fake.places["t-pi"]["comment"],
                f"media-m2 {ME} @9286d1de  run 0/26 done, 0 failed  |  here: waiting for the build lock (media-m1b)",
            )
            c.wait_for(None)
            c.push()
            self.assertTrue(fake.places["t-pi"]["comment"].endswith("here: idle"))

    def test_build_lock_wait_reaches_the_comment(self):
        seen = []

        class Claim:
            def wait_for(self, what):
                seen.append(what)

        a = self.args("--host", "pi")
        a.claims = Claim()
        with mock.patch.object(regress.machine.__globals__["buildlock"], "Lock") as lock:
            regress.build_lock(a)
        waiting = lock.call_args.kwargs["waiting"]
        waiting("pid 7 exclusive: scripts/regress run media-m1b")
        waiting(None)
        self.assertEqual(seen, ["the build lock (media-m1b)", None])

    def test_signals_release(self):
        # main turns SIGTERM and SIGHUP into KeyboardInterrupt: the places are released all the same
        for sig in (signal.SIGTERM, signal.SIGHUP):
            fake = FakeCoordinator(["t-pi"])
            old = signal.signal(sig, signal.default_int_handler)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(KeyboardInterrupt):
                        with self.claims(fake, hosts=("pi",)):
                            os.kill(os.getpid(), sig)
                            time.sleep(1)
            finally:
                signal.signal(sig, old)
            self.assertIsNone(fake.places["t-pi"]["acquired"], sig)

    def test_interrupt_while_waiting_cancels_reservation(self):
        fake = FakeCoordinator(["t-pi"], busy=99)
        fake.places["t-pi"]["acquired"] = "box/other"

        def stop(_s):
            raise KeyboardInterrupt

        a = self.args("--host", "pi")
        c = regress.Claims(
            a, fake, env={"REGRESS_COORDINATOR": "c:1", "REGRESS_PLACE_PREFIX": "t-"}, sleep=stop
        )
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            with c:
                pass
        self.assertIn(("cancel", "tok-t-pi"), fake.calls)
        self.assertEqual(fake.places["t-pi"]["acquired"], "box/other")


class HostReasonTests(unittest.TestCase):
    """The run's host status reason: set on each VM host after the claim, cleared at the end."""

    def reasons(self, hosts, fail=(), held=None):
        """The set/unset calls (the `show` probes left out); held maps a host to its reason."""
        calls = []
        held = held or {}
        self.said = io.StringIO()

        def run(host, cmd, timeout, protected=False, abort=False):
            if host.host in fail:
                return 1, "no such command"
            if " show " in cmd:
                r = held.get(host.host)
                # indented, as beanjar prints it
                return 0, json.dumps(
                    {"reason": r, "since": "2026-12-11T01:00:00Z" if r else None, "by": "agent"},
                    indent=2,
                )
            calls.append((host.host, cmd, protected))
            return 0, ""

        a = argparse.Namespace(hosts=hosts, dry_run=False, run="media-m2")
        with mock.patch.object(regress.Host, "run", run), contextlib.redirect_stdout(self.said):
            with regress.HostReason(a):
                pass
        return calls

    def test_set_for_the_run_and_unset_after(self):
        calls = self.reasons(["pi", "rock"])
        self.assertEqual(
            [(h, c.split(" local ")[0], c.split(" local ")[1]) for h, c, _p in calls],
            [
                ("pi", "beanjar host status set", "reason='regress run media-m2' --by regress"),
                ("rock", "beanjar host status set", "reason='regress run media-m2' --by regress"),
                ("rock", "beanjar host status unset", "reason"),
                ("pi", "beanjar host status unset", "reason"),
            ],
        )
        self.assertTrue(all(p for _h, c, p in calls if "unset" in c))  # an interrupt cannot cut it

    def test_this_machine_without_hosts(self):
        calls = self.reasons([])
        self.assertEqual([h for h, _c, _p in calls], [None, None])

    def test_unset_follows_a_failed_run(self):
        calls = []

        def run(host, cmd, timeout, protected=False, abort=False):
            if " show " not in cmd:
                calls.append(cmd)
            return 0, ""

        a = argparse.Namespace(hosts=["pi"], dry_run=False, run="r")
        with mock.patch.object(regress.Host, "run", run), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                with regress.HostReason(a):
                    raise KeyboardInterrupt
        self.assertEqual(len(calls), 2)
        self.assertIn(" set local ", calls[0])
        self.assertIn(" unset local ", calls[1])

    def test_a_host_that_cannot_is_said_and_not_cleared(self):
        calls = self.reasons(["old", "pi"], fail=("old",))
        self.assertEqual(
            [(h, "unset" in c) for h, c, _p in calls],
            [("pi", False), ("pi", True)],
        )

    def test_existing_reads_beanjar_json(self):
        held = {"host": "local", "reason": "agent claims the board", "vms": []}
        self.assertEqual(regress.HostReason.existing(json.dumps(held, indent=2)), held)
        self.assertEqual(regress.HostReason.existing("a warning\n" + json.dumps(held)), held)
        # indented after a warning line, as a forwarded command prints it
        self.assertEqual(
            regress.HostReason.existing("a warning\n" + json.dumps(held, indent=2) + "\n"), held
        )
        self.assertIsNone(
            regress.HostReason.existing(json.dumps(dict(held, reason=None), indent=2))
        )
        self.assertIsNone(regress.HostReason.existing("not json"))

    def test_an_existing_reason_is_kept_and_not_cleared(self):
        calls = self.reasons(["pi", "rock"], held={"pi": "agent claims the board"})
        self.assertEqual(
            [(h, "unset" in c) for h, c, _p in calls], [("rock", False), ("rock", True)]
        )
        out = self.said.getvalue()
        self.assertIn("pi: host status reason kept: 'agent claims the board'", out)
        self.assertIn("2026-12-11T01:00:00Z", out)


if __name__ == "__main__":
    unittest.main()


class FakeBuildLock:
    """The run's buildlock.Lock, in memory: the modes it went through."""

    def __init__(self, held=False):
        self.mode, self.held, self.calls = "shared", held, []

    def upgrade(self):
        self.mode = "exclusive"
        self.calls.append("upgrade")

    def downgrade(self):
        self.mode = "shared"
        self.calls.append("downgrade")


class SharedBuildTests(unittest.TestCase):
    """Runs at one tree share the build: exclusive only to build what its state does not list."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.state = os.path.join(d, "state.json")
        for obj, name, value in (
            (regress.buildlock, "STATE", self.state),
            (regress, "machine", lambda: "x86_64"),
        ):
            patch = mock.patch.object(obj, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.tree = "t" * 40

    def run_args(self, *argv):
        a, sel = regress.parse(
            ["--no-sync", "--target", "m2-dreadlocks", *argv], found=FOUND, env={}
        )
        return a, sel

    def share(self, a, sel, lock, tree=None):
        a.build_lock = lock
        with (
            mock.patch.object(regress, "tree_identity", lambda: tree or self.tree),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            return regress.share_builds(a, sel), out.getvalue()

    def test_first_run_builds_exclusive_then_records(self):
        a, sel = self.run_args()
        lock = FakeBuildLock()
        reuse, _ = self.share(a, sel, lock)
        self.assertFalse(reuse)
        self.assertEqual((lock.mode, lock.calls), ("exclusive", ["upgrade"]))
        # while it builds the outputs are no finished build's
        self.assertEqual(regress.buildlock.read_state(), {"tree": self.tree, "done": []})
        self.assertEqual(a.build_record[0], self.tree)
        self.assertEqual(a.build_record[1], ["guest:" + sel[0][1]])

    def test_same_tree_reuses_the_build_shared(self):
        a, sel = self.run_args()
        regress.buildlock.write_state(self.tree, ["guest:" + sel[0][1], "guest:other"])
        lock = FakeBuildLock()
        reuse, out = self.share(a, sel, lock)
        self.assertTrue(reuse)
        self.assertEqual((lock.mode, lock.calls), ("shared", []))  # never exclusive
        self.assertIn("reusing", out)
        self.assertIsNone(a.build_record)

    def test_another_tree_builds_exclusive(self):
        a, sel = self.run_args()
        regress.buildlock.write_state("o" * 40, ["guest:" + sel[0][1]])
        lock = FakeBuildLock()
        reuse, _ = self.share(a, sel, lock)
        self.assertFalse(reuse)
        self.assertEqual(lock.calls, ["upgrade"])
        self.assertEqual(regress.buildlock.read_state(), {"tree": self.tree, "done": []})

    def test_a_part_not_built_is_added_to_the_same_tree(self):
        a, sel = self.run_args()
        regress.buildlock.write_state(self.tree, ["guest:fw-other"])
        lock = FakeBuildLock()
        self.assertFalse(self.share(a, sel, lock)[0])
        self.assertEqual(lock.calls, ["upgrade"])
        self.assertEqual(a.build_record[1], sorted(["guest:fw-other", "guest:" + sel[0][1]]))
        self.assertEqual(regress.buildlock.read_state()["done"], ["guest:fw-other"])

    def test_built_while_it_waited(self):
        a, sel = self.run_args()
        regress.buildlock.write_state("o" * 40, [])
        lock = FakeBuildLock()

        def upgrade():
            lock.mode = "exclusive"
            regress.buildlock.write_state(
                self.tree, ["guest:" + sel[0][1]]
            )  # the run it waited for

        lock.upgrade = upgrade
        reuse, out = self.share(a, sel, lock)
        self.assertTrue(reuse)
        self.assertEqual((lock.mode, lock.calls), ("shared", ["downgrade"]))
        self.assertIn("meanwhile", out)

    def test_nothing_to_build_stays_shared(self):
        a, sel = self.run_args("--no-build")
        lock = FakeBuildLock()
        self.assertFalse(self.share(a, sel, lock)[0])
        self.assertEqual(lock.calls, [])

    def test_callers_lock_is_not_touched_and_the_state_dropped(self):
        a, sel = self.run_args()
        regress.buildlock.write_state(self.tree, ["guest:" + sel[0][1]])
        lock = FakeBuildLock(held=True)
        self.assertFalse(self.share(a, sel, lock)[0])  # built under the caller's lock: no record
        self.assertEqual(lock.calls, [])
        self.assertEqual(regress.buildlock.read_state(), {})

    def test_unknown_tree_builds_without_a_record(self):
        a, sel = self.run_args()
        lock = FakeBuildLock()
        a.build_lock = lock
        with (
            mock.patch.object(regress, "tree_identity", lambda: None),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertFalse(regress.share_builds(a, sel))
        self.assertEqual(lock.calls, ["upgrade"])
        self.assertIsNone(a.build_record)

    def test_prepare_skips_the_builds_it_reuses_and_records_the_ones_it_made(self):
        a, sel = self.run_args("--host", "pi")
        a.source = {"commit": "0" * 40, "tree": "public", "host_commit": "f" * 40}
        a.traits = {"pi": CAPABLE}
        built = []
        lock = FakeBuildLock()
        with (
            mock.patch.object(
                regress, "build_here", lambda cmd, a, env=None: built.append(cmd) or 0
            ),
            mock.patch.object(regress, "tree_identity", lambda: self.tree),
            mock.patch.object(regress.os.path, "exists", lambda p: True),
            mock.patch.object(regress.components, "select", lambda *x: True),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            a.build_lock = lock
            regress.prepare(a, sel)
            self.assertEqual(len(built), 2)  # the guest build, the arm64 host side
            self.assertEqual(built[1], ["scripts/build.sh", "host-arm64"])
            self.assertEqual(
                regress.buildlock.read_state(), {"tree": self.tree, "done": ["guest:" + sel[0][1]]}
            )
            self.assertEqual(lock.mode, "shared")  # lets down after it
            built.clear()
            a.build_lock = FakeBuildLock()
            regress.prepare(a, sel)  # a second run at the tree
            self.assertEqual(built, [])
            self.assertEqual(a.build_lock.calls, [])


class ViaTests(unittest.TestCase):
    """One sync for a host and the boards whose disk it serves (the via setting)."""

    def args(self, *argv, via=None):
        a, _sel = regress.parse(
            ["-n", "--target", "m2-dreadlocks", *argv],
            found=FOUND,
            env={"REGRESS_SYNC": "sync-checkout"},
        )
        a.via = via or {}
        a.staged = {h: (threading.Event(), []) for h in a.hosts}
        a.source = {"identity": None, "commit": "0" * 40}
        return a

    def test_config_via_table(self):
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top)
        os.makedirs(os.path.join(top, "tests"))
        path = os.path.join(top, "tests", "regress.local.toml")
        with mock.patch.object(regress, "config_path", lambda top=None: path):
            with open(path, "w") as f:
                f.write(
                    '[via]\n"u@board-1.example" = "pi:/srv/state/board-1/home/someone/beanjar"\n'
                )
            self.assertEqual(
                regress.load_config()["via"],
                {"u@board-1.example": "pi:/srv/state/board-1/home/someone/beanjar"},
            )
            for bad in ('[via]\n"u@b" = "no-path"\n', '[via]\n"u@b" = 3\n', "via = 1\n"):
                with open(path, "w") as f:
                    f.write(bad)
                with self.assertRaisesRegex(regress.ConfigError, "via"):
                    regress.load_config()

    def test_via_from_the_environment(self):
        a, _ = regress.parse(
            ["-n", "--target", "m2-dreadlocks", "--host", "rock,pi"],
            found=FOUND,
            env={"REGRESS_VIA": "rock=pi:/srv/state/rock/home/someone/beanjar other=x:/y"},
        )
        self.assertEqual(a.via, {"rock": ("pi", "/srv/state/rock/home/someone/beanjar")})
        with self.assertRaises(regress.Usage):
            regress.parse(
                ["-n", "--target", "m2-dreadlocks", "--host", "rock"],
                found=FOUND,
                env={"REGRESS_VIA": "rock=nopath"},
            )

    def test_boards_wait_for_the_serving_host_and_copy_on_its_disk(self):
        via = {"rock": ("pi", "/srv/state/rock/home/someone/beanjar")}
        a = self.args("--host", "rock,pi", via=via)
        self.assertEqual(regress.stage_hosts(a), ["pi", "rock"])  # the serving host first
        calls = []
        started = threading.Event()

        def fake_local(cmd, dry, env=None):
            if env is None:  # the board's copy sends sync-pi.sh to the Pi first
                calls.append(("send", cmd[-1], None))
            else:
                calls.append(("direct", env["HOST"], env.get("KEEP_PUBLISH")))
            return 0

        def fake_run(host, cmd, timeout, **kw):
            calls.append(("on", host.host, cmd))
            return 0, ""

        a.dry_run = False
        result = {}

        def board():
            started.set()
            result["rock"] = regress.sync_outputs(a, "rock")

        with (
            mock.patch.object(regress, "local", fake_local),
            mock.patch.object(regress.Host, "run", fake_run),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            t = threading.Thread(target=board)
            t.start()
            started.wait(5)
            time.sleep(0.2)
            self.assertEqual(calls, [])  # nothing until the Pi has the build
            self.assertTrue(regress.sync_outputs(a, "pi"))
            t.join(5)
        self.assertTrue(result["rock"])
        self.assertEqual(calls[0], ("direct", "pi", "1"))  # the Pi keeps the arm64 host side
        self.assertEqual(calls[1][:2], ("send", "pi:beanjar/host/scripts/sync-pi.sh"))
        self.assertEqual(calls[2][:2], ("on", "pi"))
        self.assertIn(
            "TO=/srv/state/rock/home/someone/beanjar SRC=none REGRESS_LOCKED=1", calls[2][2]
        )
        self.assertEqual(
            [c[0] for c in calls], ["direct", "send", "on"]
        )  # the board: no direct sync

    def test_a_failed_serving_sync_fails_the_board(self):
        a = self.args("--host", "rock,pi", via={"rock": ("pi", "/x")})
        a.dry_run = False
        with (
            mock.patch.object(regress, "local", lambda *x, **k: 1),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertFalse(regress.sync_outputs(a, "pi"))
            with mock.patch.object(regress.Host, "run") as run:
                self.assertFalse(regress.sync_outputs(a, "rock"))
                run.assert_not_called()

    def test_serving_host_outside_the_run_syncs_directly(self):
        a = self.args("--host", "rock", via={"rock": ("pi", "/x")})
        calls = []
        with (
            mock.patch.object(regress, "local", lambda cmd, dry, env=None: calls.append(env) or 0),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertTrue(regress.sync_outputs(a, "rock"))
        self.assertEqual(calls[0]["HOST"], "rock")
        self.assertIn("not in this run", out.getvalue())

    def test_working_tree_copy_has_no_src_override(self):
        a = self.args(
            "--host",
            "rock,pi",
            via={"rock": ("pi", "/x")},
        )
        a.tree = "working-tree"
        a.staged["pi"][1][:] = [True]
        a.staged["pi"][0].set()
        a.dry_run = False
        calls = []
        with (
            mock.patch.object(
                regress.Host, "run", lambda h, cmd, t, **k: calls.append(cmd) or (0, "")
            ),
            mock.patch.object(regress, "local", lambda *x, **k: 0),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(regress.sync_outputs(a, "rock"))
        self.assertNotIn("SRC=", calls[0])  # the Pi's checkout is the tree

    @unittest.skipUnless(shutil.which("rsync"), "no rsync")
    def test_sync_script_copies_locally_with_to(self):
        script = os.path.join(TOP, "host", "scripts", "sync-pi.sh")
        if not os.path.exists(script):
            self.skipTest("no host/scripts/sync-pi.sh")
        fake = tempfile.mkdtemp()
        to = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, fake)
        self.addCleanup(shutil.rmtree, to)
        os.makedirs(os.path.join(fake, "host", "scripts"))
        shutil.copy(script, os.path.join(fake, "host", "scripts"))
        os.symlink(os.path.join(TOP, "host", "core"), os.path.join(fake, "host", "core"))
        mods = subprocess.run(
            [
                sys.executable,
                "-c",
                "from beanjar.firmware import targets; print(*targets.payload_modules())",
            ],
            env=dict(os.environ, PYTHONPATH=os.path.join(TOP, "host", "core")),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        files = ["Image", "initramfs.cpio.gz", "guest-installation.toml", "components/gl/a"]
        files += [f"{m}.ko" for m in mods] + ["publish-arm64/viewer"]
        for f in files:
            os.makedirs(os.path.dirname(os.path.join(fake, "build", f)), exist_ok=True)
            with open(os.path.join(fake, "build", f), "w") as fh:
                fh.write(f)
        with open(os.path.join(fake, "tracked.txt"), "w") as fh:
            fh.write("tree")
        os.makedirs(os.path.join(to, "build", "components", "gl"))
        with open(os.path.join(to, "build", "components", "gl", "stale"), "w") as fh:
            fh.write("x")
        os.makedirs(os.path.join(to, "scratch"))
        env = dict(os.environ, TO=to, REGRESS_LOCKED="1", SRC="none")
        r = subprocess.run(
            ["sh", os.path.join(fake, "host", "scripts", "sync-pi.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(os.path.join(to, "build", "Image")).read(), "Image")
        self.assertTrue(os.path.exists(os.path.join(to, "build", "components", "gl", "a")))
        self.assertFalse(os.path.exists(os.path.join(to, "build", "components", "gl", "stale")))
        self.assertEqual(open(os.path.join(to, "build", "viewer")).read(), "publish-arm64/viewer")
        self.assertFalse(os.path.exists(os.path.join(to, "tracked.txt")))  # SRC=none: no tree
        # with the tree (SRC unset: this checkout), the board's own scratch and build stay
        env.pop("SRC")
        r = subprocess.run(
            ["sh", os.path.join(fake, "host", "scripts", "sync-pi.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(os.path.join(to, "tracked.txt")).read(), "tree")
        self.assertTrue(os.path.isdir(os.path.join(to, "scratch")))
        self.assertTrue(os.path.exists(os.path.join(to, "build", "Image")))
