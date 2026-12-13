#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A service's second sound track and its closed captions on a running US VM with our tuner, pass
or fail with numbers.

  run-tracks.py NAME [--channel BJ7] [--shots DIR]

After a scan (run-scan.py) of the built-in lineup, whose 7.1 BJ7 has an English and a Spanish AC-3
track and CEA-608 captions (host/core/beanjar/tuner/builtin-lineups/atsc.toml): turns the set's captions on (the
system setting caption/captionEnable), watches the channel in Live TV and checks

- the audio language list of Live TV's pipeline (legacybroadcast.broadcast/getAudioLanguageList)
  has the lineup's languages, in its order;
- setAudioLanguage to the second one makes it the current one and the audio decoder's filter
  moves to that track's PID (dtv_soc's last started PIDs, /proc/dtv_soc), and back;
- the video decoder sends the pictures' user data (dtv_soc's vdec userdata count grows) and the
  service says the channel has captions (legacybroadcast.subtitle/getSubtitleState);
- on a lineup with codes (codes = true, map-channels.py sets the key), through a headless viewer
  of its own (tests/regress/lib/mediawatch.py): the DTMF marks heard after each switch (the check
  waits up to 20 s for them, once the service names the new track the current one) are mostly the
  track's that should play: the first, the second after setAudioLanguage, the first again; marks
  that are not the stream's (a track it lacks, a second outside its loop) are dropped and counted
  (the channel's QR codes on screen are reported only: the WATCH pipeline the check opens leaves Live
  TV without a picture). With another viewer holding the media (one at a time), the sound is not
  heard and the check says SKIP.

With --shots, keeps screenshots there: captions on, on the second track, captions off; and the
check's viewer's captures and media audio in its watch/. Prints the
numbers as JSON and PASS, FAIL, or SKIP when it could not hear the tracks; the exit status is 0
for PASS and SKIP. NAME may be HOST/NAME."""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))

sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import hostshell  # noqa: E402
import mediawatch  # noqa: E402
from beanjar.tuner import atsc, lineup  # noqa: E402

BEANJAR = os.environ.get("BEANJAR", "beanjar")
CHANGE_S = 5.0  # after the changeChannel's answer, the channel is on screen (the guest waits 15 s)

# The guest's half: one script, so the Live TV watch it opens stays subscribed throughout. It
# prints KEY=VALUE lines; "phase=NAME" lines are where the host takes a screenshot (it answers by
# creating /tmp/tracks-go).
GUEST = r"""
L="luna-send -n 1 -w 30000"
U=luna://com.webos.service.utp.broadcast
mono() { cut -d. -f1 /proc/uptime; }
# the PIDs whose filters started in the next 5 s (the guide's section filters restart all the time,
# so the audio filter's start is looked for among them); whole seconds only: the busybox of some
# firmware (kisscurl) takes "sleep 0.5" for no time at all
started() { for i in 1 2 3 4 5; do sed -n 's/.*the last PIDs //p' /proc/dtv_soc; sleep 1; done |
	tr ' ' '\n' | sort -u | tr '\n' ' '; }
wait_go() { rm -f /tmp/tracks-go; echo "phase=$1"; t=$(mono);
	while [ ! -e /tmp/tracks-go ] && [ $(($(mono) - t)) -lt 120 ]; do sleep 1; done; }
caption() { $L luna://com.webos.settingsservice/setSystemSettings \
	"{\"category\":\"caption\",\"settings\":{\"captionEnable\":\"$1\",\"captionAnalog\":\"cc1\",\"captionDigital\":\"svc1\"}}" \
	</dev/null | tr -d '\n '; }
echo "caption_on=$(caption on)"
echo "caption_get=$($L luna://com.webos.settingsservice/getSystemSettings \
	'{"category":"caption","keys":["captionEnable","captionAnalog","captionDigital"]}' </dev/null | tr -d '\n ')"
CH=$($L luna://com.webos.service.iepg/getChannelList \
	'{"channelGroup":"All","channelMode":"Tuner","dataType":0,"sort":0}' </dev/null | tr -d '\n')
CID=$(echo "$CH" | sed 's/},{"channelNumber"/}\n{"channelNumber"/g' |
	sed -n 's/.*"channelName":"@NAME@".*"channelId":"\([^"]*\)".*/\1/p' | head -1)
echo "channel_id=$CID"
[ -n "$CID" ] || { echo "error=no channel @NAME@"; exit 1; }
AM=luna://com.webos.service.applicationmanager
$L $AM/closeByAppId '{"id":"com.webos.app.livetv"}' </dev/null >/dev/null
# Live TV gone (at most 15 s) before it is launched again
for i in $(seq 15); do
	$L $AM/running '{}' </dev/null 2>/dev/null | grep -q '"com.webos.app.livetv"' || break
	sleep 1
done
$L $AM/launch '{"id":"com.webos.app.livetv"}' </dev/null >/dev/null
# wait for the relaunched Live TV's own broadcast: the subtitle service names its pipeline
# (activePipelineId). A WATCH pipeline opened before that waits ~100 s for its resources and its
# changeChannel fails BROADCAST_ERROR_1005.
t=$(mono)
until $L luna://com.webos.service.legacybroadcast.subtitle/getSubtitleState '{"broadcastId":"-"}' \
	</dev/null | grep -q '"activePipelineId": *"[^"]'; do
	[ $(($(mono) - t)) -lt 60 ] || { echo "error=Live TV had no broadcast of its own 60 s after its relaunch"; exit 1; }
	sleep 1
done
echo "livetv_broadcast_s=$(($(mono) - t))"
luna-send -i $U/open '{"subscribe":true,"options":{"appId":"com.webos.app.livetv","windowId":"","purpose":"WATCH"}}' \
	</dev/null > /tmp/tracks-watch.out 2>&1 &
WATCH=$!
for i in 1 2 3 4 5; do
	W=$(sed -n 's/.*"broadcastId": *"\([^"]*\)".*/\1/p' /tmp/tracks-watch.out | head -1)
	[ -n "$W" ] && break
	sleep 1
done
echo "broadcast_id=$W"
echo "change=$($L $U/changeChannel "{\"broadcastId\":\"$W\",\"channelId\":\"$CID\"}" </dev/null | tr -d '\n ')"
# the channel playing: the decoder streaming and its first pictures out (at most 15 s: the old wait)
for i in $(seq 15); do
	sed -n 's/.*vdec channel .* streaming .* pictures \([0-9]*\) .*/\1/p' /proc/dtv_soc | head -1 |
		grep -q '^[1-9]' && break
	sleep 1
done
LB=luna://com.webos.service.legacybroadcast
# Live TV's own pipeline, which plays the channel, by legacy-broadcast's id (the subtitle service
# names it when asked of another); utp's audio methods are Live TV's only
P=$($L $LB.subtitle/getSubtitleState '{"broadcastId":"-"}' </dev/null |
	sed -n 's/.*"activePipelineId": *"\([^"]*\)".*/\1/p')
echo "pipeline_id=$P"
B="{\"broadcastId\":\"$P\"}"
# the service has the channel's captions (what the old 15 s were for), at most 15 s more: the check
# below judges what it then says
for i in $(seq 15); do
	$L $LB.subtitle/getSubtitleState "$B" </dev/null | tr -d '\n ' |
		grep -qE '"(isClosedCaptionExist|closedCaptionExist)":true' && break
	sleep 1
done
ud0=$(sed -n 's/.*vdec channel .* streaming .* userdata \([0-9]*\).*/\1/p' /proc/dtv_soc | head -1)
LIST=$($L $LB.broadcast/getAudioLanguageList "$B" </dev/null | tr -d '\n')
echo "audio_list=$LIST"
# the set's own ids of the tracks, in the list's order
IDS=$(echo "$LIST" | grep -o '"audioLanguageId": *[0-9]*' | sed 's/.*: *//')
FIRST=$(echo "$IDS" | sed -n 1p)
SECOND=$(echo "$IDS" | sed -n 2p)
echo "subtitle_state=$($L $LB.subtitle/getSubtitleState "$B" </dev/null | tr -d '\n ')"
echo "pids_before=$(sed -n 's/.*the last PIDs //p' /proc/dtv_soc)"
wait_go captions
ud1=$(sed -n 's/.*vdec channel .* streaming .* userdata \([0-9]*\).*/\1/p' /proc/dtv_soc | head -1)
echo "userdata=$ud0 $ud1"
echo "set_second=$($L $LB.broadcast/setAudioLanguage "{\"broadcastId\":\"$P\",\"audioLanguageId\":${SECOND:-1}}" </dev/null | tr -d '\n ')"
echo "pids_after=$(started)"
# the service names the new track the current one (at most 20 s); null in the list when it never does
cur_is() { $L $LB.broadcast/getAudioLanguageList "$B" </dev/null | tr -d '\n ' |
	grep -qE "\"currentAudioLanguageId\":$1[,}]"; }
for i in $(seq 20); do cur_is "${SECOND:-1}" && break; sleep 1; done
echo "audio_list_after=$($L $LB.broadcast/getAudioLanguageList "$B" </dev/null | tr -d '\n')"
wait_go second
echo "set_first=$($L $LB.broadcast/setAudioLanguage "{\"broadcastId\":\"$P\",\"audioLanguageId\":${FIRST:-0}}" </dev/null | tr -d '\n ')"
echo "pids_back=$(started)"
for i in $(seq 20); do cur_is "${FIRST:-0}" && break; sleep 1; done
echo "caption_off=$(caption off)"
sleep 5
wait_go off
kill $WATCH 2>/dev/null
echo "done=1"
"""


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    e.setdefault("QT_QPA_PLATFORM", "offscreen")
    return e


def shell(name, command, timeout=60):
    """The guest's stdout; a failed beanjar call is a HostCommandError (a FAIL), never an empty answer."""
    return hostshell.shell(BEANJAR, name, command, timeout, env()).stdout


def answer(text):
    """The JSON object in a luna-send answer line, or {}."""
    try:
        return json.loads(text[text.index("{") :])
    except ValueError:
        return {}


def languages(reply):
    """[(audioLanguageId, a three-letter code or the name)] of getAudioLanguageList's answer."""
    out = []
    for t in reply.get("audioLanguageList", []):
        code = t.get("audioLanguageCode") or t.get("languageCode") or t.get("audioLanguageName")
        out.append((t.get("audioLanguageId", t.get("audioLanguageIndex")), str(code).lower()))
    return out


def pids(text):
    return sorted({int(p, 16) for p in text.split()})


def wait_marks(watch, codes, tracks, k, t_from):
    """Waits (at most PHASE_WAIT_S) until the recording has the phase's track in most of the valid
    marks since t_from, MIN_PHASE_MARKS of them at least; the judge reads the whole recording."""
    if k is None or k >= len(tracks):
        return
    deadline = time.time() + mediawatch.PHASE_WAIT_S
    while time.time() < deadline:
        try:
            counts, _bad = mediawatch.phase_counts(
                watch.heard(), codes, tracks, t_from, time.time()
            )
        except mediawatch.mediacode.Error:
            counts = {}  # the recording is still being written
        if mediawatch.phase_heard(counts, tracks[k], mediawatch.MIN_PHASE_MARKS):
            return
        time.sleep(2)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", help="the VM: NAME, or HOST/NAME for another host's")
    ap.add_argument("--channel", default="BJ7", help="the service's short name (default BJ7)")
    ap.add_argument("--shots", help="keep screenshots in this folder")
    a = ap.parse_args()
    lu = lineup.default("atsc")
    found = [(rf, i, s) for rf in lu["rf"] for i, s in enumerate(rf["services"])
             if s["name"] == a.channel]  # fmt: skip
    if not found:
        print(f"FAIL: the built-in lineup has no service {a.channel}")
        return 1
    _rf, svc_i, svc = found[0]
    want = [t["language"] for t in svc["sound"]]
    want_pids = [atsc.audio_pid(svc_i, k) for k in range(len(want))]
    if len(want) < 2 or not svc.get("captions"):
        print(f"FAIL: {a.channel} has no second sound track or no captions in the lineup")
        return 1
    stream = lineup.stream_name(lu, _rf, svc)
    codes = mediawatch.lineup_codes(a.name)
    if not codes:
        print("FAIL: the VM's lineup has no codes (codes = true; map-channels.py sets the key)")
        return 1
    tracks = mediawatch.tracks_of(codes, stream)
    # with --shots, the viewer's captures and recording are kept there too (watch/)
    watch = mediawatch.Watch(a.name, os.path.join(a.shots, "watch") if a.shots else None)
    shots_dir = a.shots or watch.dir
    os.makedirs(shots_dir, exist_ok=True)
    watch.open()

    script = GUEST.replace("@NAME@", a.channel)
    p = subprocess.Popen(
        hostshell.shell_argv(BEANJAR, a.name, script),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env(),
        stdin=subprocess.DEVNULL,
    )
    got, shots, phases, other = {}, [], [], []
    t_change = time.time()  # the changeChannel's answer, when it comes
    # the phases' tracks: the first, the second after setAudioLanguage, the first again
    phase_track = {"captions": 0, "second": 1, "off": 0}
    starts = {}  # a phase's marks count from its switch (the first's from the channel change)
    for line in p.stdout:
        line = line.rstrip("\n")
        key, _, value = line.partition("=")
        if not _:
            other.append(line)
            continue
        got[key] = value
        if key == "change":
            t_change = time.time()
            starts["captions"] = t_change
        if key == "set_second":
            starts["second"] = time.time()
        if key == "set_first":
            starts["off"] = time.time()
        if key == "phase":
            t0 = time.time()
            shot = os.path.join(shots_dir, f"{len(shots) + 1:02d}-{value}.png")
            subprocess.run(
                [BEANJAR, "screenshot", a.name, shot],
                capture_output=True,
                env=env(),
                check=False,
            )
            if os.path.exists(shot):
                shots.append(((t0 + time.time()) / 2, shot))
            if not watch.refused:
                wait_marks(
                    watch, codes, tracks, phase_track.get(value), starts.get(value, t_change)
                )
            phases.append((value, starts.get(value, t_change), time.time()))
            shell(a.name, "touch /tmp/tracks-go")
    p.wait(timeout=600)
    watch.close()
    # stderr is merged into the output: beanjar's own failure is the one line it prints
    why = hostshell.beanjar_error(p.returncode, "\n".join(other))
    if why:
        raise hostshell.HostCommandError(f"beanjar shell exited {p.returncode}: {why}")
    if watch.refused:
        # the check's viewer has no media: the phases' screenshots are the pictures, no sound
        seen = mediawatch.pictures([x for x in shots if x[0] >= t_change + CHANGE_S])
        heard = []
    else:
        # the channel's pictures: from CHANGE_S after its changeChannel on
        seen = mediawatch.pictures(watch.captures(since=t_change + CHANGE_S))
        heard = watch.heard()
    # what is on screen is reported, not judged: the second WATCH pipeline this check opens leaves
    # Live TV without a picture (docs/research/tuner-emulation.md, W23P), so the channel is known
    # by its sound here; run-watch.py judges the picture
    picture, _ = mediawatch.judge_picture(seen, codes, stream)
    picture_fails = []
    # the track each phase plays is heard in most of the valid marks between its switch and the end
    # of its wait; marks that are not the stream's (a number it has, a second of its loop) are
    # dropped and counted
    heard_at, sound_fails, invalid = {}, [], 0
    for phase, t_from, t_to in phases:
        k = phase_track.get(phase)
        if k is None or watch.refused or k >= len(tracks):
            continue
        nums, fl = mediawatch.judge_phase(heard, codes, tracks, tracks[k], t_from, t_to, phase)
        heard_at[phase] = nums["marks"]
        invalid += nums["invalid marks"]
        sound_fails += fl
    av = mediawatch.av_offset(seen, heard, codes, tracks[0]) if tracks else None
    watch.cleanup()

    before = answer(got.get("audio_list", ""))
    after = answer(got.get("audio_list_after", ""))
    listed = languages(before)
    ud = [int(x) for x in got.get("userdata", "").split()] or [0, 0]
    sub = answer(got.get("subtitle_state", ""))
    numbers = {
        "channel_id": got.get("channel_id"),
        "languages": [c for _i, c in listed],
        "ids": [i for i, _c in listed],
        "current_before": before.get("currentAudioLanguageId"),
        "current_after": after.get("currentAudioLanguageId"),
        "pids_started_after": [hex(p) for p in pids(got.get("pids_after", ""))],
        "pids_started_back": [hex(p) for p in pids(got.get("pids_back", ""))],
        "userdata_events": ud[-1] - ud[0] if len(ud) == 2 else None,
        "closed_caption_exist": sub.get("isClosedCaptionExist", sub.get("closedCaptionExist")),
        "shots": [p for _t, p in shots] if a.shots else [],
        "picture": picture,
        "invalid_marks": invalid,
        "heard": heard_at if not watch.refused else {"not_recorded": watch.refused},
        "av_offset_ms": av,
    }
    print(json.dumps(numbers))
    if os.environ.get("TRACKS_RAW"):
        print(json.dumps(got, indent=1))
    fails = []
    if got.get("error"):
        fails.append(f"the guest stopped: {got['error']}")
    if len(listed) != len(want) or not all(
        w in c or c.startswith(w[:2]) for w, (_i, c) in zip(want, listed, strict=False)
    ):
        fails.append(f"the audio list is {numbers['languages']}, the lineup's {want}")
    if hex(want_pids[1]) not in numbers["pids_started_after"]:
        fails.append(f"no audio filter started on PID {want_pids[1]:#x}")
    if hex(want_pids[0]) not in numbers["pids_started_back"]:
        fails.append(f"no audio filter started again on PID {want_pids[0]:#x}")
    if numbers["current_after"] is None:
        fails.append("the service never reported a current audio language after the switch")
    elif numbers["current_after"] == numbers["current_before"]:
        fails.append("the current audio language did not change")
    if not numbers["userdata_events"]:
        fails.append("the video decoder sent no user data")
    if not numbers["closed_caption_exist"]:
        fails.append("the service sees no captions")
    if "done" not in got:
        fails.append("the guest's script did not finish")
    fails += picture_fails + sound_fails
    if fails:
        print("FAIL: " + "; ".join(fails))
        return 1
    if watch.refused:
        # the tracks heard are what this check is for: with no recording of the media audio it has
        # not heard them, whatever the guest's filters say
        print(f"SKIP: the tracks heard not checked ({watch.refused}); the rest passed")
        return 0
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(hostshell.guarded(main))
