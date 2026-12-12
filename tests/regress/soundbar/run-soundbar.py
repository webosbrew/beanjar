#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A sound bar on a running VM, pass or fail with numbers: the TV connects to it and lets go of it.

  run-soundbar.py NAME --bus cec|earc [--timeout S]

The bus is one whose state the regress run runs (its file's [capabilities] soundbar.<bus>). The check is the user's:

1. the firmware's ARC input is known (io soundbar show: arc_port); the settings it reads are put
   as a user would, remembering what they were: HDMI-CEC (SIMPLINK, other/simplinkEnable) on, the
   sound output on the HDMI(ARC) device (sound/soundOutput external_arc), and eARC Support
   (sound/eArcSupport) on for the eARC bus and off for the CEC one, where the firmware has the setting;
2. io soundbar attach (for the CEC bus on a board that also has eARC, an ARC-only bar, so that the
   eARC side does not take the link);
3. io soundbar show is polled until the TV says the link is up: arccontroller's arcActivation is
   "eARC" for the eARC bus and "ARC" for the CEC one, or, on firmware without arccontroller, eim's
   arcActivation true (CEC only); the seconds are activation_s; it then has to stay so until
   HOLD_S after the settings were put (held_s), past the window in which arccontroller holds back
   a "None" after a settings change;
4. io soundbar detach, then show is polled until the activation drops (arccontroller "None", eim
   false; arcSADs stays, so it is not looked at); the seconds are drop_s;
5. the settings are put back.

Prints the numbers and PASS or FAIL; the exit status is 0 only for PASS. Firmware before W20L and
W20H has neither service and cannot pass."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time

BEANJAR = os.environ.get("BEANJAR", "beanjar")
SETTINGS = "luna://com.webos.settingsservice/"
# (category, key, the value the check sets for the bus)
SIMPLINK = ("other", "simplinkEnable")
OUTPUT = ("sound", "soundOutput")
EARC = ("sound", "eArcSupport")
# arccontroller holds back an activation of "None" for 140 ticks of its 50 ms loop (about 7 s)
# after the eARC Support or sound output setting changes, then publishes what it computes: the
# link has to be up past that window
HOLD_S = 10


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    return e


def beanjar(*words, timeout=120):
    return subprocess.run(
        [BEANJAR, *words],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env=env(),
    )


def shell(name, command, timeout=60):
    return beanjar("shell", name, "--", "sh", "-c", command, timeout=timeout)


def luna(name, method, params):
    """The answer (a dict, {} for none) of SETTINGS/method."""
    r = shell(
        name,
        f"luna-send -n 1 -w 8000 {SETTINGS}{method} {shlex.quote(json.dumps(params))} </dev/null",
    )
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}


def get_setting(name, cat, key):
    """The setting's value as the settings service has it, None when it has none."""
    a = luna(name, "getSystemSettings", {"category": cat, "keys": [key]})
    return (a.get("settings") or {}).get(key)


def put_setting(name, cat, key, value):
    a = luna(name, "setSystemSettings", {"category": cat, "settings": {key: value}})
    return bool(a.get("returnValue"))


def same_form(old, wanted):
    """wanted ("on", "off", or a name) in the form the setting has: a boolean, "true"/"false", or on/off."""
    if wanted in ("on", "off"):
        if isinstance(old, bool):
            return wanted == "on"
        if old in ("true", "false"):
            return "true" if wanted == "on" else "false"
    return wanted


def show(name):
    r = beanjar("io", "soundbar", "show", name, "--json")
    if r.returncode:
        raise RuntimeError(f"io soundbar show: {r.stderr.strip()}")
    return json.loads(r.stdout)


def activation(data):
    """What the TV says of the link: arccontroller's arcActivation ("ARC", "eARC", "None"), else
    eim's ("ARC" for true, "None" for false), None when neither answers."""
    tv = data.get("tv") or {}
    ac = (tv.get("arccontroller") or {}).get("arcActivation")
    if ac is not None:
        return ac
    if tv.get("arcActivation") is not None:
        return "ARC" if tv["arcActivation"] else "None"
    return None


def poll(name, want, timeout, interval=1.0):
    """(seconds, last activation) until activation() is in want (a set), or None for the seconds."""
    start = time.monotonic()
    seen = None
    while True:
        seen = activation(show(name))
        if seen in want:
            return time.monotonic() - start, seen
        if time.monotonic() - start >= timeout:
            return None, seen
        time.sleep(interval)


def stays(name, want, since, until, interval=1.0):
    """None when activation() stays in want (polled) until until seconds after the monotonic time
    since, else (the seconds after since it was seen out of want, what it was)."""
    while True:
        seen = activation(show(name))
        if seen not in want:
            return time.monotonic() - since, seen
        if time.monotonic() - since >= until:
            return None
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name")
    ap.add_argument("--bus", required=True, choices=("cec", "earc"))
    ap.add_argument("--timeout", type=float, default=30, help="seconds each wait may take")
    a = ap.parse_args()
    name, bus = a.name, a.bus
    result = {"bus": bus}
    saved = {}
    attached = False
    fails = []
    try:
        data = show(name)
        result["board"] = {"cec": data["cec"], "earc": data["earc"], "arc_port": data["arc_port"]}
        if not data[bus]:
            fails.append(f"the board has no {bus} side (io soundbar show)")
        if data["arc_port"] is None:
            fails.append("the firmware names no ARC input (system.arcPort, arc.port)")
        if data["attached"]:
            fails.append("a sound bar is attached already")
        if data.get("tv") is None:
            fails.append("neither eim nor arccontroller answers about the TV's side")
        if fails:
            raise RuntimeError("; ".join(fails))
        want_earc = "on" if bus == "earc" else "off"
        wanted = {SIMPLINK: "on", OUTPUT: "external_arc", EARC: want_earc}
        for (cat, key), value in wanted.items():
            old = get_setting(name, cat, key)
            saved[(cat, key)] = old
            if old is None:
                if (cat, key) == EARC:
                    continue  # firmware without the eARC Support setting
                raise RuntimeError(f"the settings service has no {cat}/{key}")
            if not put_setting(name, cat, key, same_form(old, value)):
                raise RuntimeError(f"setSystemSettings {cat}/{key} {value} was refused")
        result["settings_before"] = {f"{c}/{k}": v for (c, k), v in saved.items()}
        settled = time.monotonic()
        words = ["io", "soundbar", "attach", name, "--json"]
        if bus == "cec" and data["earc"]:
            words.append("--arc-only")
        r = beanjar(*words)
        if r.returncode:
            raise RuntimeError(f"io soundbar attach: {r.stderr.strip()}")
        attached = True
        want = {"eARC"} if bus == "earc" else {"ARC"}
        up_s, seen = poll(name, want, a.timeout)
        result["activation_s"] = None if up_s is None else round(up_s, 1)
        result["activation"] = seen
        if up_s is None:
            fails.append(
                f"the TV's arcActivation is {seen!r} {a.timeout:.0f} s after attach, not {'/'.join(sorted(want))}"
            )
        else:
            # it stays up past arccontroller's settling window after the settings (HOLD_S)
            lost = stays(name, want, settled, HOLD_S)
            result["held_s"] = round(time.monotonic() - settled, 1)
            if lost is not None:
                result["activation_lost"] = lost
                fails.append(
                    f"the TV's arcActivation went from {seen!r} to {lost[1]!r} "
                    f"{lost[0]:.1f} s after the settings, with the bar still attached"
                )
        r = beanjar("io", "soundbar", "detach", name, "--json")
        if r.returncode:
            fails.append(f"io soundbar detach: {r.stderr.strip()}")
        else:
            attached = False
            drop_s, seen = poll(name, {"None"}, a.timeout)
            result["drop_s"] = None if drop_s is None else round(drop_s, 1)
            result["activation_after"] = seen
            if drop_s is None:
                fails.append(
                    f"the TV's arcActivation is still {seen!r} {a.timeout:.0f} s after detach"
                )
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        fails.append(str(e))
    finally:
        if attached:
            beanjar("io", "soundbar", "detach", name, "--json")
        back = []
        for (cat, key), old in saved.items():
            if old is not None and not put_setting(name, cat, key, old):
                back.append(f"{cat}/{key}")
        if back:
            fails.append(f"not put back: {', '.join(back)}")
    print(json.dumps(result))
    for f in fails:
        print(f"FAIL: {f}")
    if fails:
        return 1
    print(
        f"PASS: {bus}: up in {result['activation_s']} s ({result['activation']}), "
        f"held to {result['held_s']} s after the settings, down in {result['drop_s']} s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
