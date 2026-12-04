#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The library and the VM name of the checkout's development VM for INSTANCE (the environment's, as
host/scripts/vm-launcher reads it): "LIBRARY NAME" on one line (runtime/development.py locations).
scripts/regress gives the hand-run checks BEANJAR_LIBRARY=LIBRARY and NAME on their command lines.

A regress instance's RUN_DIR (build/instances/<target>, the runner's) is a link to the VM's own run/
directory, a real one as any library VM's: when RUN_DIR is in the environment and names an instance
directory (its last part INSTANCE) that is not that link yet, it is made one (a real directory left there by an earlier run
is set aside as <target>.orig, and a run/ that was a link to it, from before, is made a directory
again), so that the launcher writes the running VM's files (its pid file, its shell relay and
device sockets, its logs, the feeder's tuner-state and STATE=none's fresh state) where beanjar
reads the VM, and the runner reads them through the link. The runner runs this before each start.
The VM's vm.toml is made once, by the run that
first started it, while each start takes its layers and display from the environment's LAYERS and
DISPLAY_BACKEND: when one is given and differs, vm.toml's is set to it (with the display, its
audio: AUDIO, else the launcher's default for that display), so that beanjar knows what
the running VM has (`ares-TOOL --root` is refused for a VM whose vm.toml has no rootssh, `screenshot`
for one whose display is not dbus). A BROADCAST in the environment (scripts/regress --broadcast; empty
for none) is vm.toml's firmware.broadcast, which the tuner commands read for the board's standard."""

import os
import shutil
import sys

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))

from beanjar.runtime import development  # noqa: E402

library, directory = development.locations(dict(os.environ))
run_dir = os.environ.get("RUN_DIR")


def link_instance(target):
    """target (RUN_DIR, an instance directory) a link to the VM's own run/, a real directory."""
    run = os.path.join(directory, "run")
    if os.path.islink(run):  # the earlier layout: run/ a link to the instance directory
        os.unlink(run)
        if os.path.isdir(run + ".orig"):
            os.rename(run + ".orig", run)
    os.makedirs(run, exist_ok=True)
    if os.path.islink(target) and os.path.realpath(target) == os.path.realpath(run):
        return
    if os.path.islink(target):
        os.unlink(target)
    elif os.path.isdir(target):
        aside = target + ".orig"
        shutil.rmtree(aside, ignore_errors=True)
        os.rename(target, aside)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    os.symlink(run, target)


if run_dir:
    target = os.path.abspath(os.path.join(TOP, run_dir))
    if os.path.basename(target) == os.environ.get("INSTANCE"):  # build/instances/<INSTANCE>
        link_instance(target)
layers = [x for x in os.environ.get("LAYERS", "").split(",") if x]
display = os.environ.get("DISPLAY_BACKEND")
toml = os.path.join(directory, "vm.toml")
choice = os.environ.get("BROADCAST")  # None: leave vm.toml's; empty: the board's own, none chosen
if (layers or display or choice is not None) and os.path.exists(toml):
    from beanjar.vm import config as vm_config

    cfg = vm_config.read(toml)
    want = dict(cfg, **({"layers": layers} if layers else {}))
    if display:
        # the audio the launcher starts it with: the environment's AUDIO, else its default for the
        # display (an audio=dbus kept from a graphics start makes a display=none vm.toml invalid)
        audio = os.environ.get("AUDIO") or ("dbus" if display == "dbus" else "none")
        want.update(display=display, audio=audio)
    if choice is not None:  # the run's board standard (--broadcast), the tuner commands read it
        want.pop("broadcast", None)
        if choice:
            want["broadcast"] = choice
    if want != cfg:
        vm_config.write(toml, want)
print(library, os.path.basename(directory))
