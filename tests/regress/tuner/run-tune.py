#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tunes known channels directly on a running VM with our tuner, the way the set's own Manual Tuning
screen does, pass or fail with numbers. The lane's replacement for an automatic scan where the calls
exist (ATSC air, verified on W21P 03.70.25.01: docs/research/tuner-emulation.md).

  run-tune.py NAME [--lock-wait S] [--epg-wait S]

For each mapped terrestrial channel (beanjar io tuner list NAME): Live TV is launched with the channel
(applicationmanager/launch of com.webos.app.livetv with the params {"id":"channelChange","channelId":
"1_<RF>_<RF>_0_0_0_0"}, the id of an RF that is not stored, which Live TV hands to utp.broadcast/
changeChannel) and the check waits for the decoder to stream (/proc/dtv_soc: vdec streaming with a picture
size, and the tunes counter up). Live TV is then in front, so a broadcast opened as it
(utp.broadcast/open, appId com.webos.app.livetv, purpose WATCH, kept subscribed) can store: utp.channel/
scan/saveAtscManualTuning of the RF, while it plays, stores its services (the answer's channelId is
of that RF); the check ends with iepg's channel list holding
every service the lineup has on the mapped channels, and getCurrentEventList answering a program for a
stored channel.

Exit status 0 only for PASS, which is the last line. Exit status 3 and ABSENT as the last line when the
firmware has not the calls (utp.channel/scan/getAtscScanInfo or utp.broadcast/changeChannel unknown, or
the board is not an ATSC one): the lane then keeps the scan (run-scan.py)."""

import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hostshell  # noqa: E402

BEANJAR = os.environ.get("BEANJAR", "beanjar")
LIVETV = "com.webos.app.livetv"
L = "luna-send -n 1 -w 30000"
UTP = "luna://com.webos.service.utp"
SOURCE = "INPUTSOURCE_TERRESTRIAL_DIGITAL"
# ends the kept utp.broadcast/open by its recorded pid: a pkill -f of its command line would match
# the guest shell that runs this very line, and end it before the open is made
END_OPEN = "[ -f /tmp/tune-open.pid ] && kill $(cat /tmp/tune-open.pid) 2>/dev/null; rm -f /tmp/tune-open.pid"


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    return e


def shell(name, command, timeout=90):
    """The guest's stdout; a failed beanjar call is a HostCommandError (a FAIL), never an empty answer."""
    return hostshell.shell(BEANJAR, name, command, timeout, env()).stdout


def luna(name, uri, payload, wait=30000):
    """The answer of luna://... uri with payload (a dict), as a dict ({} for none), and the raw text."""
    out = shell(
        name,
        f"luna-send -n 1 -w {wait} {uri} {json.dumps(json.dumps(payload))} </dev/null | tr -d '\\n'",
    )
    try:
        return json.loads(out), out
    except ValueError:
        return {}, out


def foreground(name):
    a, _ = luna(name, "luna://com.webos.service.applicationmanager/getForegroundAppInfo", {})
    return a.get("appId") or ""


def vdec(name):
    """(pictures, 'WxH') of the streaming video decoder in /proc/dtv_soc, or None."""
    m = re.search(
        r"vdec channel \d+ streaming .*? pictures (\d+) .*? picinfo (\d+x\d+)",
        shell(name, "cat /proc/dtv_soc"),
    )
    return (int(m.group(1)), m.group(2)) if m else None


def tunes(name):
    m = re.search(r"^tunes (\d+)", shell(name, "cat /proc/dtv_soc"), re.M)
    return int(m.group(1)) if m else None


def tuner_list(name):
    r = subprocess.run(
        [BEANJAR, "io", "tuner", "list", name, "--json"],
        capture_output=True,
        text=True,
        env=env(),
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=120,
    )
    hostshell.check([BEANJAR, "io"], r)  # beanjar's own failure is the check's FAIL, with its line
    return json.loads(r.stdout) if r.returncode == 0 else None


def open_broadcast(name, wait=90, relaunch=True):
    """Live TV in front, then utp.broadcast/open as it, kept running in the guest: the broadcastId."""
    if relaunch:
        shell(
            name,
            f'{L} luna://com.webos.service.applicationmanager/launch \'{{"id":"{LIVETV}"}}\' </dev/null >/dev/null 2>&1',
        )
    t0 = time.monotonic()
    while foreground(name) != LIVETV:
        if time.monotonic() - t0 > wait:
            return None, f"Live TV is not in front after {wait} s (in front: {foreground(name)!r})"
        time.sleep(3)
    for _ in range(10):
        shell(
            name,
            f"{END_OPEN}; rm -f /tmp/tune-open.out; (setsid luna-send -i "
            "luna://com.webos.service.utp.broadcast/open "
            f'\'{{"subscribe":true,"options":{{"appId":"{LIVETV}","windowId":"","purpose":"WATCH"}}}}\' '
            "</dev/null >/tmp/tune-open.out 2>&1 & echo $! >/tmp/tune-open.pid) ; sleep 3",
        )
        m = re.search(r'"broadcastId": *"([^"]*)"', shell(name, "cat /tmp/tune-open.out"))
        if m:
            return m.group(1), ""
        time.sleep(3)
    return None, "utp.broadcast/open gave no broadcastId in 10 tries"


def rf_of(channel):
    """The RF number of a mapped channel name ("7", "14"), None for a cable one ("C78")."""
    return int(channel) if re.fullmatch(r"\d+", channel) else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name")
    ap.add_argument("--lock-wait", type=int, default=60)
    ap.add_argument("--epg-wait", type=int, default=120)
    a = ap.parse_args()
    name = a.name
    st = tuner_list(name)
    if not st or not st.get("tuner"):
        print("FAIL: io tuner list: no tuner of ours")
        return 1
    broadcast = st.get("broadcast")
    if broadcast != "atsc":
        print(
            f"ABSENT: the direct calls are known for ATSC air only; this board's standard is {broadcast}"
        )
        return 3
    mapped = [c for c in st["channels"] if c["mapped"] and not c.get("stream")]
    rfs = [(rf_of(c["channel"]), c) for c in mapped if rf_of(c["channel"])]
    if not rfs:
        print("FAIL: no terrestrial channel mapped (beanjar io tuner map NAME RF...)")
        return 1
    info, raw = luna(name, f"{UTP}.channel/scan/getAtscScanInfo", {"sourceType": SOURCE})
    if not info:  # no answer of the guest's at all: not the firmware lacking the call
        print(f"FAIL: utp.channel/scan/getAtscScanInfo: no JSON answer: {raw[:200]!r}")
        return 1
    if info.get("errorText", "").lower().startswith(("unknown method", "method not")) or (
        not info.get("returnValue") and "scanInfo" not in info
    ):
        print(f"ABSENT: utp.channel/scan/getAtscScanInfo: {json.dumps(info)[:200]}")
        return 3
    print(f"scan range: {json.dumps(info.get('scanInfo'))}")
    fails, facts = [], []
    try:
        for rf, c in rfs:
            cid = f"1_{rf}_{rf}_0_0_0_0"
            n0 = tunes(name) or 0
            t0 = time.monotonic()
            ans, raw = luna(
                name,
                "luna://com.webos.service.applicationmanager/launch",
                {"id": LIVETV, "params": {"id": "channelChange", "channelId": cid}},
                15000,
            )
            if not ans.get("returnValue"):
                fails.append(f"RF {rf}: launch {LIVETV} channelChange {cid}: {raw[:200]}")
                continue
            seen = None
            while time.monotonic() - t0 < a.lock_wait:
                time.sleep(2)
                seen = vdec(name)
                if seen and (tunes(name) or 0) > n0:
                    break
            lock_s = time.monotonic() - t0
            ok = bool(seen) and (tunes(name) or 0) > n0
            facts.append({"rf": rf, "stream_s": round(lock_s, 1), "decoder": seen})
            if not ok:
                fails.append(
                    f"RF {rf}: after {a.lock_wait} s the decoder is {seen}, tunes {n0} -> {tunes(name)}"
                )
                continue
            # Live TV is in front, tuned to the RF: a broadcast opened as it stores the RF's
            # services, as Manual Tuning's Add does while the RF plays (a save of an RF tuned
            # before stores the one tuned now)
            B, why = open_broadcast(name, relaunch=False)
            if not B:
                fails.append(f"RF {rf}: {why}")
                continue
            saved, raw = luna(
                name,
                f"{UTP}.channel/scan/saveAtscManualTuning",
                {"broadcastId": B, "tune": {"sourceType": SOURCE, "physicalNumber": rf}},
            )
            facts.append({"rf": rf, "saved": saved.get("channelId")})
            if not saved.get("returnValue"):
                if "unknown method" in raw.lower():
                    print(f"ABSENT: utp.channel/scan/saveAtscManualTuning: {raw[:200]}")
                    return 3
                fails.append(f"RF {rf}: saveAtscManualTuning: {raw[:200]}")
            elif not str(saved.get("channelId", "")).startswith(f"1_{rf}_"):
                fails.append(f"RF {rf}: saveAtscManualTuning stored {saved.get('channelId')}")
        # what the lineup has on the mapped channels, in iepg's list
        time.sleep(5)
        want = {}
        for rf, c in rfs:
            for s in c.get("services", []):
                m = re.match(r"(\d+)\.(\d+)\s", s)
                if m:
                    want[f"{m.group(1)}.{m.group(2)}"] = rf
        lst, raw = luna(
            name,
            "luna://com.webos.service.iepg/getChannelList",
            {"channelGroup": "All", "channelMode": "Tuner", "dataType": 0, "sort": 0},
        )
        have = {}
        for ch in lst.get("channelList", []):
            have[str(ch.get("channelNumber", "")).replace("-", ".")] = ch.get("channelId")
        missing = sorted(set(want) - set(have))
        extra = sorted(set(have) - set(want))
        facts.append({"channels": sorted(have), "missing": missing})
        if missing:
            fails.append(
                f"iepg's channel list lacks {', '.join(missing)} (has {', '.join(sorted(have)) or 'none'})"
            )
        if extra:
            fails.append(
                f"iepg's channel list has {', '.join(extra)}, which no mapped channel carries"
            )
        # a program for a stored channel
        first = next((have[n] for n in sorted(want) if n in have), None)
        if first:
            t0 = time.monotonic()
            title = None
            while time.monotonic() - t0 < a.epg_wait and not title:
                ev, raw = luna(
                    name,
                    "luna://com.webos.service.iepg/getCurrentEventList",
                    {"channelId": [first], "dataType": 0, "sort": 0},
                )
                m = re.search(r'"programName":"([^"]*)"', raw.replace(" ", " "))
                title = m.group(1) if m else None
                if not title:
                    if "bad parameters" in raw:
                        break
                    time.sleep(5)
            facts.append(
                {"event_channel": first, "title": title, "event_s": round(time.monotonic() - t0, 1)}
            )
            if not title:
                fails.append(
                    f"getCurrentEventList for {first} gave no program in {a.epg_wait} s: {raw[:160]}"
                )
    finally:
        shell(name, f"{END_OPEN}; true")
    print(json.dumps(facts))
    for f in fails:
        print(f"FAIL: {f}")
    if fails:
        return 1
    print(
        f"PASS: {len(rfs)} channel(s) tuned, locked and stored; {len(have)} service(s) in the list"
    )
    return 0


if __name__ == "__main__":
    sys.exit(hostshell.guarded(main))
