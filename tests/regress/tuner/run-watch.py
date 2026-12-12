#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Live TV's picture and sound on a running VM with our tuner, pass or fail with numbers.

  run-watch.py NAME [--seconds S] [--channel STREAM] [--shot FILE]

After a scan (run-scan.py), with a channel mapped, on a lineup with codes (codes = true:
map-channels.py gives the VM the built-in one so): closes and launches Live TV, which tunes the
channel it watched last, waits until the video decoder (dtv_soc's /dev/video20) streams, and
watches S seconds (default 20) through a headless viewer of its own (tests/regress/lib/mediawatch.py):

- the picture: the QR code in each capture (one a second) names the channel shown, a channel of
  the lineup (with --channel, that one: 7.1, c78.1, 1, 011 as mediacode names them), and its frame
  numbers must advance, at least MIN_FPS a second;
- the sound: the DTMF marks in the media audio recorded name the track heard, every second of it:
  the channel's first in the set's audio language (settings' localeInfo AUD), else its first;
- the guest's decoder must read the pictures' headers (/proc/dtv_soc), which no code shows.

The host media decoder's counts of the tuner's sessions (run/media/media-sessions.log names
them, run/media/media-helper.log counts them) and the sound's offset from the picture (ms, the
sound later when positive) are reported. With another viewer holding the media (one at a time),
the pictures are beanjar screenshots and the sound is judged by the host's decoded audio frames.
Prints the numbers as JSON and PASS (on the screen alone, "PASS (screen only: why)") or FAIL;
the exit status is 0 only for PASS.

NAME may be HOST/NAME, a VM on another host: everything goes through beanjar (shell, log
show, viewer, screenshot), so that host needs only its beanjar; zbarimg and multimon-ng run here."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import hostshell  # noqa: E402
import mediawatch  # noqa: E402

BEANJAR = os.environ.get("BEANJAR", "beanjar")
LIVETV = "com.webos.app.livetv"
AM = "luna-send -n 1 -w 30000 luna://com.webos.service.applicationmanager/"
MIN_FPS = mediawatch.MIN_FPS  # the test channels are 25 or 29.97 frames a second


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    e.setdefault("QT_QPA_PLATFORM", "offscreen")
    return e


def shell(name, command, timeout=60):
    """The guest's stdout; a failed beanjar call is a HostCommandError (a FAIL), never an empty answer."""
    return hostshell.shell(BEANJAR, name, command, timeout, env()).stdout


def audio_locale(name):
    """The set's audio language as a locale ("en-GB": settings' localeInfo locales.AUD), or None."""
    out = shell(
        name,
        "luna-send -n 1 -w 10000 luna://com.webos.settingsservice/getSystemSettings "
        '\'{"keys":["localeInfo"]}\' </dev/null',
    )
    m = re.search(r'"AUD": *"([^"]*)"', out)
    return m.group(1) if m else None


def foreground(name):
    """The app in front, "" for none."""
    m = re.search(
        r'"appId":"([^"]*)"',
        shell(
            name,
            "luna-send -n 1 -w 10000 "
            "luna://com.webos.service.applicationmanager/getForegroundAppInfo '{}' | tr -d ' '",
        ),
    )
    return m.group(1) if m else ""


def vdec(name):
    """The streaming video decoder of /proc/dtv_soc: (pictures, 'WxH'), or None."""
    m = re.search(
        r"vdec channel \d+ streaming .*? pictures (\d+) .*? picinfo (\d+x\d+)",
        shell(name, "cat /proc/dtv_soc"),
    )
    return (int(m.group(1)), m.group(2)) if m else None


def log(name, file):
    """The text of the VM's host-side log file (run/...), on whichever host it runs; "" for none."""
    r = subprocess.run(
        [BEANJAR, "log", "show", name, file, "--json"],
        capture_output=True,
        text=True,
        timeout=120,
        env=env(),
        stdin=subprocess.DEVNULL,
        check=False,
    )
    if r.returncode:
        return ""
    try:
        return json.loads(r.stdout)["text"]
    except (ValueError, KeyError, TypeError):
        return ""


def sessions(text):
    """{kind: media port} of the tuner's last sessions, from media-sessions.log's text."""
    out = {}
    for m in re.finditer(r"media (\d+): open (video|audio) tuner-", text):
        out[m.group(2)] = int(m.group(1))
    return out


def decoded(text, kind, port):
    """The last count of port's decoder of kind in media-helper.log's text."""
    n = 0
    for m in re.finditer(rf"decode {port} {kind} session=\d+[^\n]*? decoded=(\d+)", text):
        n = int(m.group(1))
    return n


def helper_counts(name, s):
    """(video, audio) decoded so far by the media helper of the sessions s."""
    text = log(name, "run/media/media-helper.log")
    return decoded(text, "video", s.get("video")), decoded(text, "audio", s.get("audio"))


def wait_pictures(name, limit):
    """Until the decoder's picture count rises (its first pictures are out), at most limit s."""
    t0 = time.monotonic()
    first = vdec(name)
    while time.monotonic() - t0 < limit:
        now = vdec(name)
        if first and now and now[0] > first[0]:
            return
        first = first or now
        time.sleep(0.5)


def relaunch(name):
    """Live TV to the front again (Home may come over it once after a boot)."""
    if foreground(name) != LIVETV:
        shell(name, AM + f'launch \'{{"id":"{LIVETV}"}}\'')
        return True
    return False


def measure(name, watch, seconds):
    """Watches seconds: (numbers of the decoders, pictures seen, marks heard, span, the captures,
    where each one's code is: mediawatch.pictures' places)."""
    s = sessions(log(name, "run/media/media-sessions.log"))
    v0, a0 = helper_counts(name, s)
    p0, t1, w1 = vdec(name), time.monotonic(), time.time()
    if watch.refused:
        shots = mediawatch.screenshots(name, watch.dir, seconds)
    else:
        time.sleep(seconds)
        shots = watch.captures(since=w1)
    p1, t2, w2 = vdec(name), time.monotonic(), time.time()
    v1, a1 = helper_counts(name, s)
    span = t2 - t1
    numbers = {
        "picinfo": p1[1] if p1 else None,
        "guest_pictures_per_s": round(((p1 or (0,))[0] - (p0 or (0,))[0]) / span, 1),
        "sessions": s,
        "host_video_decoded_per_s": round((v1 - v0) / span, 1),
        "host_audio_decoded_per_s": round((a1 - a0) / span, 1),
    }
    heard = [] if watch.refused else [m for m in watch.heard() if w1 <= m[0] <= w2]
    places = []
    seen = mediawatch.pictures(shots, places)
    return numbers, seen, heard, span, shots, places


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", help="the VM: NAME, or HOST/NAME for another host's")
    ap.add_argument("--seconds", type=int, default=20)
    ap.add_argument("--channel", help="the channel expected on screen, as its codes name it (7.1)")
    ap.add_argument("--shot", help="keep the last picture here (PNG)")
    a = ap.parse_args()
    codes = mediawatch.lineup_codes(a.name)
    if not codes:
        print("FAIL: the VM's lineup has no codes (codes = true; map-channels.py sets the key)")
        return 1
    # a just-booted set brings Home to the front once it is up, over a Live TV launched before
    for _ in range(60):
        if foreground(a.name):
            break
        time.sleep(5)
    # a fresh Live TV: one left in front by run-scan.py's scan.sh, whose own watch it ended, does
    # not tune again when launched
    shell(
        a.name,
        AM
        + f'closeByAppId \'{{"id":"{LIVETV}"}}\'; '
        # Live TV gone (at most 15 s) before it is launched again
        + "for i in $(seq 15); do "
        + AM
        + "running '{}' | grep -q '\"com.webos.app.livetv\"' || break; sleep 1; done; "
        + AM
        + f'launch \'{{"id":"{LIVETV}"}}\'',
        120,
    )
    t0 = time.monotonic()
    while not vdec(a.name):
        if time.monotonic() - t0 > 180:
            print(json.dumps({"start_s": None}))
            print("FAIL: the video decoder did not start in 180 s")
            return 1
        time.sleep(3)
    start_s = round(time.monotonic() - t0)
    watch = mediawatch.Watch(a.name)
    try:
        watch.open()
        wait_pictures(a.name, 5)  # past the first sequence header and the host's first pictures
        numbers, seen, heard, span, shots, places = measure(a.name, watch, a.seconds)
        watch.check()
        relaunched = False
        # Home may come over Live TV once after a boot, even after the watch started: bring Live
        # TV back to the front and watch again, once
        if not any(c for _t, c in seen) and relaunch(a.name):
            relaunched = True
            wait_pictures(a.name, 10)  # Live TV tuned again, its pictures out
            numbers, seen, heard, span, shots, places = measure(a.name, watch, a.seconds)
            watch.check()
        if a.shot and shots:
            last = shots[-1][1]
            if last.endswith(".ppm"):
                mediawatch.ppm_to_png(last, a.shot)
            else:
                shutil.copyfile(last, a.shot)
    except mediawatch.ViewerExited as e:
        print(f"FAIL: {e}")
        return 1
    finally:
        watch.close()
    picture, fails = mediawatch.judge_picture(seen, codes, a.channel, places)
    shown = [c[0][0] for _t, c in seen if c]
    stream = max(set(shown), key=shown.count) if shown else None
    locale = audio_locale(a.name)
    track = mediawatch.heard_track(codes, stream, locale) if stream else None
    numbers = {"start_s": start_s, **numbers, "relaunched": relaunched, "picture": picture}
    numbers["audio_locale"] = locale
    if watch.refused:
        numbers["sound"] = {"not_recorded": watch.refused}
        # no recording of the media audio (another viewer holds it): the host's decoded frames
        # are all there is to judge the sound by
        if numbers["host_audio_decoded_per_s"] <= 0:
            fails.append("the host decoded no sound")
    elif track is not None:
        sound, sound_fails = mediawatch.judge_sound(heard, codes, track, span)
        numbers["sound"] = sound
        numbers["av_offset_ms"] = mediawatch.av_offset(seen, heard, codes, track)
        fails += sound_fails
    else:
        fails.append("no channel read in the picture, so no track to listen for")
    watch.cleanup()
    print(json.dumps(numbers))
    # what the guest's own decoder read (the pictures' headers): no code shows it
    if numbers["guest_pictures_per_s"] < MIN_FPS:
        fails.append("the guest's decoder read too few pictures")
    if fails:
        print("FAIL: " + "; ".join(fails))
        return 1
    # say what the verdict rests on: without the check's own viewer, the screen and the counts
    print(f"PASS (screen only: {watch.refused})" if watch.refused else "PASS")
    return 0


if __name__ == "__main__":
    sys.exit(hostshell.guarded(main))
