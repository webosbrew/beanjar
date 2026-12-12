#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tunes known channels directly on a running VM with our tuner and stores them, the way the set's own
Manual Tuning screen does, pass or fail with numbers: the lane's replacement for the full automatic
scan (docs/research/tuner-emulation.md, "Tuning a known channel directly").

  run-tune.py NAME [--lock-wait S] [--epg-wait S]

The form follows the board's standard (beanjar io tuner list NAME), for each mapped channel of the
lineup in effect (beanjar io tuner lineup show NAME):

- ATSC (air and cable): Live TV is launched with the channel (applicationmanager/launch of
  com.webos.app.livetv with the params {"id":"channelChange","channelId":"<1|3>_<RF>_<RF>_0_0_0_0"},
  the id of an RF that is not stored, which Live TV hands to utp.broadcast/changeChannel) and the
  check waits for the decoder to stream (/proc/dtv_soc: vdec streaming with a picture size, and the
  tunes counter up). Live TV is then in front, so a broadcast opened as it (utp.broadcast/open, appId
  com.webos.app.livetv, purpose WATCH, kept subscribed) can store: utp.channel/scan/
  saveAtscManualTuning of the RF while it plays stores its services.
- DVB-T and DVB-C: on a broadcast opened as Live TV in front and subscribed to its tuning status
  (scan/getDvbTerrestrialTuningStatus, getDvbCableTuningStatus), scan/setDvb...ManualTuning with the
  RF's tune (DVB-T band, bandwidth, frequency and number; DVB-C frequency, symbol rate and
  modulation, from the lineup), a wait for TUNE_LOCK in the status, then scan/saveDvb...ManualTuning
  with the same tune. An unstored DVB id does not tune from a launch, so Live TV is then launched
  with the stored full id.
- ISDB-T: a Japanese set has no manual store; the automatic scan is short (UHF 13 to 62, about 6 s):
  Live TV closed, utp.broadcast/open as com.webos.app.channelsetting with purpose SCAN, scan/
  startAutoScan, ended by the getAutoScanStatus push with tuneCompleted true (or autoScanning
  false); then Live TV is launched with the stored id.

Each ends with iepg's channel list holding every service the lineup has on the mapped channels, named
as the set numbers it (tests/regress/lib/tunerwant.py), and no other; on DVB and ISDB-T a launch of Live
TV with each RF's first stored id streaming from a new tune to that RF (each launch to another RF
than the one Live TV comes back on: a channel of the RF it is tuned to plays with no tune); and
getCurrentEventList answering a program for a stored channel (on DVB and ISDB-T the one the lineup
has on air now, for each launched channel).

Exit status 0 only for PASS, which is the last line. Exit status 3 and ABSENT as the last line when the
firmware has not the calls (an "Unknown method" answer to the first call of the form, or a board of
another standard): the lane then keeps the scan (run-scan.py)."""

import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import hostshell  # noqa: E402
import tunerwant  # noqa: E402
from beanjar.tuner import band  # noqa: E402  (tunerwant put host/core on the path)

BEANJAR = os.environ.get("BEANJAR", "beanjar")
LIVETV = "com.webos.app.livetv"
SETTING = "com.webos.app.channelsetting"
L = "luna-send -n 1 -w 30000"
UTP = "luna://com.webos.service.utp"
AM = "luna://com.webos.service.applicationmanager"
# dtv_soc's LOCK_TOLERANCE_HZ: a tune within it of a mapped RF's centre is that RF; the set rounds
# (an ISDB-T set asks 557143000 Hz for UHF 27's 557142857)
RF_TOLERANCE_HZ = 1000000
SOURCE = {False: "INPUTSOURCE_TERRESTRIAL_DIGITAL", True: "INPUTSOURCE_CABLE_DIGITAL"}
# DVB's calls per medium: the tuning status subscribed, the set and the save
DVB_CALLS = {
    "t": ("getDvbTerrestrialTuningStatus", "setDvbTerrestrialManualTuning", "saveDvbTerrestrialManualTuning"),
    "c": ("getDvbCableTuningStatus", "setDvbCableManualTuning", "saveDvbCableManualTuning"),
}  # fmt: skip
MODULATION = {"qam16": 16, "qam32": 32, "qam64": 64, "qam128": 128, "qam256": 256}


def kept(tag):
    """The guest commands that end the kept luna-send TAG by its recorded pid (a pkill -f of its
    command line would match the guest shell that runs this very line, and end it at once)."""
    return f"[ -f /tmp/{tag}.pid ] && kill $(cat /tmp/{tag}.pid) 2>/dev/null; rm -f /tmp/{tag}.pid"


def keep(name, tag, uri, payload):
    """luna-send -i uri payload kept running in the guest, its output in /tmp/TAG.out."""
    shell(
        name,
        f"{kept(tag)}; rm -f /tmp/{tag}.out; (setsid luna-send -i {uri} "
        f"{json.dumps(json.dumps(payload))} </dev/null >/tmp/{tag}.out 2>&1 & "
        f"echo $! >/tmp/{tag}.pid)",
    )


def kept_out(name, tag):
    return shell(name, f"cat /tmp/{tag}.out 2>/dev/null; true").replace("\n", " ")


def wait_kept(name, tag, pattern, limit):
    """The kept subscription's output once it matches pattern, within limit s (else what it has)."""
    t0 = time.monotonic()
    while True:
        out = kept_out(name, tag)
        if re.search(pattern, out) or time.monotonic() - t0 >= limit:
            return out
        time.sleep(0.5)


END_ALL = "; ".join(kept(t) for t in ("tune-open", "tune-status", "tune-scan")) + "; true"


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


def unknown(raw):
    return "unknown method" in raw.lower() or "method not" in raw.lower()


def foreground(name):
    a, _ = luna(name, f"{AM}/getForegroundAppInfo", {})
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


def fed_hz(name):
    """The frequency (Hz) of the RF dtv_soc feeds now (its latest tune with a signal), or None."""
    m = re.search(r"^tuned (\d+)", shell(name, "cat /proc/dtv_soc"), re.M)
    return int(m.group(1)) if m else None


def beanjar_json(*words):
    r = subprocess.run(
        [BEANJAR, *words, "--json"],
        capture_output=True,
        text=True,
        env=env(),
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=120,
    )
    hostshell.check(
        [BEANJAR, words[0]], r
    )  # beanjar's own failure is the check's FAIL, with its line
    return json.loads(r.stdout) if r.returncode == 0 else None


def tuner_list(name):
    return beanjar_json("io", "tuner", "list", name)


def lineup_of(name):
    """The values of the lineup in effect on the VM (beanjar io tuner lineup show NAME)."""
    got = beanjar_json("io", "tuner", "lineup", "show", name)
    return got["values"] if got else None


def close_livetv(name):
    """Live TV closed and gone, and 3 s more for its broadcast's release (scan.sh's close_livetv):
    a launch while it is in front may not retune, and a Japanese set's scan with it in front tunes
    nothing."""
    luna(name, f"{AM}/closeByAppId", {"id": LIVETV})
    for _ in range(15):
        running, _raw = luna(name, f"{AM}/running", {})
        if not any(x.get("id") == LIVETV for x in running.get("running", [])):
            break
        time.sleep(1)
    time.sleep(3)


def open_broadcast(name, app=LIVETV, purpose="WATCH", wait=90, relaunch=True):
    """utp.broadcast/open as app (Live TV launched and in front first, for WATCH), kept running in
    the guest: the broadcastId."""
    if app == LIVETV:
        if relaunch:
            shell(name, f'{L} {AM}/launch \'{{"id":"{LIVETV}"}}\' </dev/null >/dev/null 2>&1')
        t0 = time.monotonic()
        while foreground(name) != LIVETV:
            if time.monotonic() - t0 > wait:
                return (
                    None,
                    f"Live TV is not in front after {wait} s (in front: {foreground(name)!r})",
                )
            time.sleep(3)
    for _ in range(10):
        keep(
            name,
            "tune-open",
            f"{UTP}.broadcast/open",
            {"subscribe": True, "options": {"appId": app, "windowId": "", "purpose": purpose}},
        )
        m = re.search(
            r'"broadcastId": *"([^"]*)"',
            wait_kept(name, "tune-open", r'"broadcastId": *"[^"]', 3),
        )
        if m:
            return m.group(1), ""
        time.sleep(3)
    return None, "utp.broadcast/open gave no broadcastId in 10 tries"


def rf_of(channel):
    """The RF number of a mapped channel name ("7", "14"), None for a cable one ("C78")."""
    return int(channel) if re.fullmatch(r"\d+", channel) else None


def same_rf(a, b):
    """Whether the frequencies a and b (Hz, or None) are one RF, as dtv_soc locks."""
    return a is not None and b is not None and abs(a - b) < RF_TOLERANCE_HZ


def wait_stream(name, n0, limit, hz=None):
    """(decoder, seconds): the decoder streaming with the tunes counter above n0 (and, given hz, the
    RF of hz fed), or (None, ...)."""
    t0 = time.monotonic()
    seen = None
    while time.monotonic() - t0 < limit:
        time.sleep(2)
        seen = vdec(name)
        if seen and (tunes(name) or 0) > n0 and (hz is None or same_rf(fed_hz(name), hz)):
            return seen, round(time.monotonic() - t0, 1)
    return None, round(time.monotonic() - t0, 1)


def launch_order(chans, centers, now_hz):
    """chans in the order Live TV is launched with them: rotated so that the first is not on the RF
    fed now. Closed, Live TV comes back on the channel it watched last, and a launch with a channel
    of the RF it is tuned to plays it with no new tune (the tuner is there already), so the tunes
    counter proves nothing: each launch must move to another RF. Consecutive channels are on
    different RFs, as each mapped channel is an RF of its own."""
    for i, ch in enumerate(chans):
        if not same_rf(centers.get(ch), now_hz):
            return chans[i:] + chans[:i]
    return list(chans)


def launch_channel(name, cid, limit, hz=None):
    """Live TV launched with channelId cid ({"id":"channelChange"}): (decoder, seconds, error); with
    hz, the RF of hz must be fed then."""
    n0 = tunes(name) or 0
    ans, raw = luna(
        name,
        f"{AM}/launch",
        {"id": LIVETV, "params": {"id": "channelChange", "channelId": cid}},
        15000,
    )
    if not ans.get("returnValue"):
        return None, 0, f"launch {LIVETV} channelChange {cid}: {raw[:200]}"
    seen, s = wait_stream(name, n0, limit, hz)
    if not seen:
        return (
            None,
            s,
            f"after {limit} s of a launch with {cid} the decoder is {vdec(name)}, tunes {n0} -> {tunes(name)}, "
            f"fed {fed_hz(name)} Hz{f' (want {hz})' if hz else ''}",
        )
    return seen, s, ""


def channel_list(name):
    lst, _raw = luna(
        name,
        "luna://com.webos.service.iepg/getChannelList",
        {"channelGroup": "All", "channelMode": "Tuner", "dataType": 0, "sort": 0},
    )
    return lst.get("channelList", [])


def current_title(name, cid, limit):
    """The programme getCurrentEventList answers for cid within limit seconds, or None, and seconds."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        _ev, raw = luna(
            name,
            "luna://com.webos.service.iepg/getCurrentEventList",
            {"channelId": [cid], "dataType": 0, "sort": 0},
        )
        m = re.search(r'"programName":"([^"]*)"', raw)
        if m:
            return m.group(1), round(time.monotonic() - t0, 1)
        if "bad parameters" in raw:
            break
        time.sleep(5)
    return None, round(time.monotonic() - t0, 1)


# ---- the forms ----


def tune_atsc(name, a, chans, fails, facts):
    """ATSC: each RF launched unstored, then stored while it plays. True, or 3 for ABSENT."""
    cable = any(c.startswith("C") for c in chans)
    info, raw = luna(name, f"{UTP}.channel/scan/getAtscScanInfo", {"sourceType": SOURCE[False]})
    if not info:  # no answer of the guest's at all: not the firmware lacking the call
        fails.append(f"utp.channel/scan/getAtscScanInfo: no JSON answer: {raw[:200]!r}")
        return True
    if unknown(info.get("errorText", "")) or (
        not info.get("returnValue") and "scanInfo" not in info
    ):
        print(f"ABSENT: utp.channel/scan/getAtscScanInfo: {json.dumps(info)[:200]}")
        return 3
    print(f"scan range: {json.dumps(info.get('scanInfo'))}{' (and cable)' if cable else ''}")
    for ch in chans:
        is_cable, rf = band.parse(ch)
        src = "3" if is_cable else "1"
        seen, s, err = launch_channel(name, f"{src}_{rf}_{rf}_0_0_0_0", a.lock_wait)
        facts.append({"rf": ch, "stream_s": s, "decoder": seen})
        if err:
            fails.append(f"RF {ch}: {err}")
            continue
        # Live TV is in front, tuned to the RF: a broadcast opened as it stores the RF's services,
        # as Manual Tuning's Add does while the RF plays (a save of an RF tuned before stores the one
        # tuned now)
        B, why = open_broadcast(name, relaunch=False)
        if not B:
            fails.append(f"RF {ch}: {why}")
            continue
        saved, raw = luna(
            name,
            f"{UTP}.channel/scan/saveAtscManualTuning",
            {"broadcastId": B, "tune": {"sourceType": SOURCE[is_cable], "physicalNumber": rf}},
        )
        facts.append({"rf": ch, "saved": saved.get("channelId")})
        if not saved.get("returnValue"):
            if unknown(raw):
                print(f"ABSENT: utp.channel/scan/saveAtscManualTuning: {raw[:200]}")
                return 3
            fails.append(f"RF {ch}: saveAtscManualTuning: {raw[:200]}")
        elif not str(saved.get("channelId", "")).startswith(f"{src}_{rf}_"):
            fails.append(f"RF {ch}: saveAtscManualTuning stored {saved.get('channelId')}")
    return True


def dvb_tune(rf, center_hz, country=None):
    """The tune object of a DVB lineup's RF (the shapes the Manual Tuning screen sends); a DVB-T
    RF's bandwidth is its lineup country's plan's (tuner.band.DVBT_PLANS: AUS 7 MHz, else 8)."""
    khz = center_hz // 1000
    if rf["system"] == "c":
        return {
            "frequency": khz,
            "symbolRate": rf["symbol_rate"] // 1000,
            "modulation": f"MODULATION_{MODULATION[rf['modulation']]}QAM",
        }
    n = rf["channel"]
    return {
        "band": "FREQUENCYBAND_UHF" if n >= 21 else "FREQUENCYBAND_VHF",
        "bandwidth": band.dvbt_bandwidth_mhz(country),  # the plan's raster, VHF too
        "frequency": khz,
        "physicalNumber": n,
        "physicalNumberString": str(n),
    }


def tune_dvb(name, a, chans, lineup, centers, fails, facts):
    """DVB-T and DVB-C: set, lock and save on a broadcast subscribed to its tuning status."""
    by_rf = {rf["rf"]: rf for rf in lineup["rf"]}
    for ch in chans:
        rf = by_rf[ch]
        status, setter, saver = DVB_CALLS[rf["system"]]
        tune = dvb_tune(rf, centers[ch], lineup.get("country"))
        B, why = open_broadcast(name)
        if not B:
            fails.append(f"RF {ch}: {why}")
            continue
        keep(
            name,
            "tune-status",
            f"{UTP}.channel/scan/{status}",
            {"broadcastId": B, "subscribe": True},
        )
        wait_kept(name, "tune-status", r"returnValue", 2)  # the subscription answered
        t0 = time.monotonic()
        ans, raw = luna(name, f"{UTP}.channel/scan/{setter}", {"broadcastId": B, "tune": tune})
        if not ans.get("returnValue"):
            if unknown(raw):
                print(f"ABSENT: utp.channel/scan/{setter}: {raw[:200]}")
                return 3
            fails.append(f"RF {ch}: {setter} {json.dumps(tune)}: {raw[:200]}")
            continue
        state = ""
        while time.monotonic() - t0 < a.lock_wait:
            got = re.findall(r'"tuneState": *"([A-Z_]+)"', kept_out(name, "tune-status"))
            state = got[-1] if got else ""
            if state == "TUNE_LOCK":
                break
            time.sleep(2)
        lock_s = round(time.monotonic() - t0, 1)
        if state != "TUNE_LOCK":
            fails.append(
                f"RF {ch}: no TUNE_LOCK in {a.lock_wait} s after {setter} (last state {state or 'none'}): "
                f"{kept_out(name, 'tune-status')[-300:]}"
            )
            continue
        saved, raw = luna(name, f"{UTP}.channel/scan/{saver}", {"broadcastId": B, "tune": tune})
        facts.append({"rf": ch, "lock_s": lock_s, "saved": saved.get("channelId")})
        if not saved.get("returnValue"):
            fails.append(f"RF {ch}: {saver}: {raw[:200]}")
        shell(name, f"{kept('tune-status')}; true")
    shell(name, f"{kept('tune-open')}; true")
    return True


def tune_arib(name, a, fails, facts):
    """ISDB-T: the short automatic scan, as the set has no manual store."""
    close_livetv(name)
    B, why = open_broadcast(name, app=SETTING, purpose="SCAN")
    if not B:
        fails.append(why)
        return True
    keep(name, "tune-status", f"{UTP}.channel/scan/getAutoScanStatus", {"subscribe": True})
    wait_kept(name, "tune-status", r"returnValue", 2)  # the subscription answered
    t0 = time.monotonic()
    ans, raw = luna(name, f"{UTP}.channel/scan/startAutoScan", {"broadcastId": B})
    if not ans.get("returnValue"):
        if unknown(raw):
            print(f"ABSENT: utp.channel/scan/startAutoScan: {raw[:200]}")
            return 3
        fails.append(f"startAutoScan: {raw[:200]}")
        return True
    done, pushes = False, ""
    while time.monotonic() - t0 < a.scan_wait:
        time.sleep(1)
        pushes = kept_out(name, "tune-status")
        started = re.search(r'"autoScanning": *true', pushes)
        if re.search(r'"tuneCompleted": *true', pushes) or (
            started
            and re.search(r'"autoScanning": *false', pushes.split('"autoScanning": true', 1)[-1])
        ):
            done = True
            break
    facts.append({"scan_s": round(time.monotonic() - t0, 1), "scan_ended": done})
    shell(name, f"{kept('tune-status')}; {kept('tune-open')}; true")
    if not done:
        fails.append(f"the scan did not end in {a.scan_wait} s: {pushes[-300:]}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name")
    ap.add_argument("--lock-wait", type=int, default=60)
    ap.add_argument("--epg-wait", type=int, default=120)
    ap.add_argument("--scan-wait", type=int, default=120, help="ISDB-T: seconds the scan may take")
    a = ap.parse_args()
    name = a.name
    st = tuner_list(name)
    if not st or not st.get("tuner"):
        print("FAIL: io tuner list: no tuner of ours")
        return 1
    broadcast = st.get("broadcast")
    if broadcast not in ("atsc", "dvb", "arib"):
        print(f"ABSENT: no direct form is known for this board's standard {broadcast}")
        return 3
    mapped = [c for c in st["channels"] if c["mapped"] and not c.get("stream")]
    chans = [c["channel"] for c in mapped]
    if broadcast == "atsc":
        # the ATSC form tunes RFs by number; a cable RF has the cable source type
        chans = [c for c in chans if rf_of(c) or band.parse(c)[0]]
    if not chans:
        print("FAIL: no channel of the lineup mapped (beanjar io tuner map NAME RF...)")
        return 1
    lineup = lineup_of(name)
    centers = {c["channel"]: c.get("center_hz") for c in mapped}
    fails, facts = [], []
    try:
        if broadcast == "atsc":
            rc = tune_atsc(name, a, chans, fails, facts)
        elif broadcast == "dvb":
            rc = tune_dvb(name, a, chans, lineup, centers, fails, facts)
        else:
            rc = tune_arib(name, a, fails, facts)
        if rc == 3:
            return 3
        # what the lineup has on the mapped channels, in iepg's list
        # (iepg lists the stored channels a moment after the last save: at most 5 s for all of them)
        t0 = time.monotonic()
        while True:
            want = tunerwant.expected(chans, time.time(), lineup)
            have = tunerwant.stored(channel_list(name))
            if set(want) <= set(have) or time.monotonic() - t0 >= 5:
                break
            time.sleep(0.5)
        missing = sorted(set(want) - set(have))
        extra = sorted(set(have) - set(want))
        facts.append({"channels": sorted(have), "missing": missing, "extra": extra})
        if missing:
            fails.append(
                f"iepg's channel list lacks {', '.join(missing)} (has {', '.join(sorted(have)) or 'none'})"
            )
        if extra:
            fails.append(
                f"iepg's channel list has {', '.join(extra)}, which no mapped channel carries"
            )
        if broadcast == "atsc":
            # a program for a stored channel
            first = next((have[n] for n in sorted(want) if n in have), None)
            if first:
                title, s = current_title(name, first, a.epg_wait)
                facts.append({"event_channel": first, "title": title, "event_s": s})
                if not title:
                    fails.append(
                        f"getCurrentEventList for {first} gave no program in {a.epg_wait} s"
                    )
        else:
            # Live TV launched with each RF's first stored id (an unstored DVB id does not tune), each
            # launch to another RF than the one fed (launch_order), and that channel's programme on
            # air now (a set reads the guide of the RF it is tuned to)
            close_livetv(name)
            for ch in launch_order(chans, centers, fed_hz(name)):
                names = sorted(tunerwant.expected([ch], time.time(), lineup))
                n = next((x for x in names if x in have), None)
                if n is None:
                    continue
                close_livetv(name)
                seen, s, err = launch_channel(name, have[n], a.lock_wait, centers.get(ch))
                facts.append({"launched": have[n], "stream_s": s, "decoder": seen})
                if err:
                    fails.append(f"{n}: {err}")
                    continue
                title, s = current_title(name, have[n], a.epg_wait)
                on_air = tunerwant.expected([ch], time.time(), lineup).get(n)
                facts.append({"event_channel": n, "title": title, "event_s": s, "on_air": on_air})
                if title is None:
                    fails.append(
                        f"getCurrentEventList for {have[n]} gave no program in {a.epg_wait} s"
                    )
                elif on_air and title != on_air:
                    fails.append(
                        f"{n}: the current program is {title!r}, the lineup has {on_air!r}"
                    )
    finally:
        shell(name, END_ALL)
    print(json.dumps(facts))
    for f in fails:
        print(f"FAIL: {f}")
    if fails:
        return 1
    print(
        f"PASS: {len(chans)} channel(s) tuned and stored ({broadcast}); {len(have)} service(s) in the list"
    )
    return 0


if __name__ == "__main__":
    sys.exit(hostshell.guarded(main))
