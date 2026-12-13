# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The boot step's capture of bootd's child-watch stall (docs/research/w22h-child-watch-stall.md).

On webOS 7 and later bootd forks resourcemon and waits for it on a GLib child watch. Rarely the child
ends as a zombie under bootd, the watch never fires, and boot-done never comes while Home is up. When
the boot step ends with "no boot-done within N s" and the guest's process list shows that zombie, the
live check of the study runs before the VM is stopped (tests/regress/bootd-stall.sh): bootd's threads'
signal masks, then SIGCHLD to bootd, and whether boot-done then comes. The step still FAILs: the boot
did stall. A zombie resourcemon is told from a live one (o22-ponytail, 2026-11-26: resourcemon alive,
waiting for the CPU to fall under 50 %) by its state.

scripts/regress calls these with its own guest_step; the functions here take it as a callable, so
tests/unit/regress/test_bootdstall.py runs them with none."""

import re

NO_BOOT_DONE = "no boot-done within"
FILE = "bootd-stall"  # out/FILE.txt
REASON = "bootd child watch stalled: zombie resourcemon"


def stalled_boot(text):
    """Whether the boot step's output says boot-done did not come."""
    return NO_BOOT_DONE in text


def processes(ps_text):
    """[(pid, ppid, stat, args)] of `ps -eo pid,ppid,user,group,stat,rss,etime,args` output (the
    saved ps.txt's columns); lines that do not fit are left out."""
    rows = []
    for line in ps_text.splitlines():
        f = line.split(None, 7)
        if len(f) == 8 and f[0].isdigit() and f[1].isdigit():
            rows.append((int(f[0]), int(f[1]), f[4], f[7]))
    return rows


def find_zombie(ps_text):
    """(bootd_pid, zombie_pid) of a defunct resourcemon whose parent is bootd, or None."""
    rows = processes(ps_text)
    bootd = {pid for pid, _, _, args in rows if args.split()[0].rsplit("/", 1)[-1] == "bootd"}
    for pid, ppid, stat, args in rows:
        name = args.split()[0] if args.split() else ""
        if ppid in bootd and stat.startswith("Z") and re.match(r"\[?(?:.*/)?resourcemon\]?$", name):
            return ppid, pid
    return None


def parse(text):
    """The capture's facts from bootd-stall.sh's output: {"zombie": {pid, ppid, state}, "threads":
    [{tid, comm, wchan, SigBlk, ...}], "before": {signal: bool}, "after": {signal: bool},
    "waited": seconds}; what the output lacks is left out."""
    out = {"threads": []}
    sect = None
    for line in text.splitlines():
        if line.startswith("== "):
            head = line[3:]
            m = re.match(r"signals after (\d+) s", head)
            if m:
                sect, out["waited"] = "after", int(m.group(1))
            else:
                sect = {"zombie": "zombie", "signals before": "before"}.get(
                    head, "threads" if head.startswith("bootd ") else None
                )
            continue
        if sect == "zombie":
            out["zombie"] = dict(kv.split("=", 1) for kv in line.split() if "=" in kv)
        elif sect == "threads":
            if line.startswith("-- tid "):
                t = {"tid": line.split()[2]}
                for kv in line.split()[3:]:
                    k, _, v = kv.partition("=")
                    t[k] = v
                out["threads"].append(t)
            elif out["threads"] and ":" in line:
                k, _, v = line.partition(":")
                out["threads"][-1][k.strip()] = v.strip()
        elif sect in ("before", "after") and "=" in line:
            k, _, v = line.strip().partition("=")
            out.setdefault(sect, {})[k] = v == "true"
    return out


def arrived(facts):
    """Whether boot-done or rest-boot-done was true after the SIGCHLD."""
    return any(facts.get("after", {}).values())


def summary(facts):
    """The one line the run prints."""
    if "after" not in facts:
        return "bootd stall: zombie resourcemon; capture incomplete (no result after SIGCHLD)"
    return (
        f"bootd stall: zombie resourcemon; SIGCHLD → boot-done {'yes' if arrived(facts) else 'no'}"
    )


def capture(guest, ps_text, run_vm_put=None):
    """Run the live check where ps_text has the zombie: guest(step, arg) runs a guest.sh step, keeps
    its output as out/bootd-stall.txt and returns (status, text). run_vm_put() puts the script into the
    guest's share. Returns the summary line, or None when there is no zombie (nothing is run)."""
    found = find_zombie(ps_text)
    if not found:
        return None
    if run_vm_put:
        run_vm_put()
    bootd, zombie = found
    rc, text = guest("bootd-stall", f"{bootd} {zombie}")
    facts = parse(text)
    return summary(facts) if rc != 124 else summary({})
