#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Map every channel of the lineup in effect on a running VM with our tuner (beanjar io tuner map),
which run-scan.py needs ("no channel mapped" otherwise).

  map-channels.py NAME

A VM on the built-in lineup gets it as its own with codes = true first (beanjar io tuner lineup set),
so that its pictures carry QR codes and its sound DTMF, which run-watch.py and run-tracks.py read; a
VM's own lineup stays as it is. On a DVB board whose set has a country with a lineup of its own
beside the built-in one (builtin-lineups/dvb-aus.toml for AUS, the Asia-Pacific group's default),
the VM gets that one instead.

Prints the channels mapped and PASS, or FAIL; the exit status is 0 only for PASS."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
BUILTIN = os.path.join(TOP, "host/core/beanjar/tuner/builtin-lineups")

BEANJAR = os.environ.get("BEANJAR", "beanjar")
CODES = "codes = true\n"  # the line that makes the built-in lineup's copy carry codes


def run(*words, timeout=120, stdin=None, cwd=None):
    env = dict(os.environ)
    env["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + env.get("PATH", "")
    return subprocess.run(
        [BEANJAR, *words],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        input=stdin,
        stdin=None if stdin is not None else subprocess.DEVNULL,
        env=env,
        cwd=cwd,
    )


def set_country(name):
    """The country the set has (settings option country, alpha-3), None when it does not answer."""
    r = run(
        "shell",
        name,
        "--",
        "sh",
        "-c",
        "luna-send -n 1 -w 8000 luna://com.webos.settingsservice/getSystemSettings "
        """'{"category":"option","keys":["country"]}' </dev/null""",
        timeout=60,
    )
    try:
        c = (json.loads(r.stdout.strip().splitlines()[-1]).get("settings") or {}).get("country")
    except (ValueError, IndexError, AttributeError):
        return None
    return c if isinstance(c, str) and len(c) == 3 and c.isalpha() else None


def lineup_file(name, broadcast):
    """(the built-in lineup file the lane gives the VM, the set's country): the one of the set's
    country where one ships beside the standard's (builtin-lineups/dvb-aus.toml: a DVB board of the
    Asia-Pacific group, whose sets scan Australia's plan and no cable), else the standard's."""
    country = set_country(name) if broadcast == "dvb" else None
    own = os.path.join(BUILTIN, f"{broadcast}-{country.lower()}.toml") if country else None
    return (
        own if own and os.path.exists(own) else os.path.join(BUILTIN, f"{broadcast}.toml")
    ), country


def main():
    if len(sys.argv) != 2:
        print("usage: map-channels.py NAME", file=sys.stderr)
        return 2
    name = sys.argv[1]
    r = run("io", "tuner", "list", name, "--json")
    if r.returncode:
        print(f"FAIL: io tuner list: {r.stderr.strip()}")
        return 1
    data = json.loads(r.stdout)
    if not data.get("tuner"):
        print("FAIL: the VM has no tuner of ours")
        return 1
    shown = run("io", "tuner", "lineup", "show", name, "--json")
    try:
        lu = json.loads(shown.stdout)
    except ValueError:
        print(f"FAIL: io tuner lineup show: {shown.stderr.strip()}")
        return 1
    path, country = lineup_file(name, lu["broadcast"])
    with open(path, encoding="utf-8") as f:
        text = CODES + f.read()  # its paths relative to its own folder
    # the built-in lineup, or the copy with codes an earlier run set: set each time, even when the
    # VM has it already, since a VM on another host is fed from this machine's copy of its lineup
    # (tuner.remote_dir), which the run makes afresh after a guest restart (a firmware's first-boot
    # restart): without the copy the feed sends the built-in lineup's streams, which carry no codes
    ours = lu["lineup"] == "own" and lu["text"].startswith(CODES)
    if lu["lineup"] == "built-in" or ours:
        r = run("io", "tuner", "lineup", "set", name, "-", stdin=text, cwd=BUILTIN, timeout=600)
        if r.returncode:
            print(f"FAIL: io tuner lineup set (codes = true): {r.stderr.strip()}")
            return 1
        which = os.path.basename(path)
        print(f"lineup: {which} (the set's country {country or 'unknown'}), with codes = true")
        r = run("io", "tuner", "list", name, "--json")
        if r.returncode:
            print(f"FAIL: io tuner list: {r.stderr.strip()}")
            return 1
        data = json.loads(r.stdout)
    channels = [c["channel"] for c in data["channels"] if not c.get("stream")]
    if not channels:
        print(f"FAIL: the lineup ({data.get('broadcast')}) has no channel")
        return 1
    r = run("io", "tuner", "map", name, *channels)
    if r.returncode:
        print(f"FAIL: io tuner map {' '.join(channels)}: {r.stderr.strip()}")
        return 1
    after = json.loads(run("io", "tuner", "list", name, "--json").stdout)
    mapped = [c["channel"] for c in after["channels"] if c["mapped"] and not c.get("stream")]
    print(
        f"broadcast {after.get('broadcast')}: mapped {len(mapped)} of {len(channels)}: {' '.join(mapped)}"
    )
    if sorted(mapped) != sorted(channels):
        print(f"FAIL: not mapped: {' '.join(sorted(set(channels) - set(mapped)))}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
