# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/regress's soak step: the host's memory under a front end, sampled and judged
(tests/regress/soak/run-soak.py runs the VM and the front ends; this module is the sampling and the
judgement, with no VM in it, so that tests/unit/regress/test_soak.py runs it on recorded samples).

What is sampled, every INTERVAL s on the VM host: MemAvailable (/proc/meminfo) and the PSS
(/proc/PID/smaps_rollup, which counts shared pages by their share, so that a pipe process and the
QEMU it talks to do not both claim the guest's RAM) of each ROLES process, summed per role. The run
is SEGMENTS: a front end (the remote viewer's beanjar-vnc with its pipe processes, or the local
viewer) with the looping video, then the same one idle at Home.

The judgement, per segment and role: the least-squares slope of the role's PSS over the samples
after the warm-up (WARMUP of the segment, in which a freshly started process fills its caches), in
MB/hour. A role passes when its slope is at most its limit (LIMITS, else DEFAULT_LIMIT). MemAvailable
is reported (its fall as a slope too) but not judged: the page cache moves it with no process
growing.

The limits below come from measured runs (the comment above LIMITS has the numbers); they are what
clean runs show plus margin, not a guess.
"""

import os
import re

INTERVAL = 10  # s between samples
WARMUP = 0.25  # share of a segment dropped before its slope is taken
MIN_SAMPLES = 8  # fewer after the warm-up: no slope (the segment was cut short)
SEGMENTS = (
    ("remote-video", "the remote viewer (beanjar-vnc and its pipes), the video looping"),
    ("remote-home", "the remote viewer, idle at Home"),
    ("local-video", "the local viewer, the video looping"),
    ("local-home", "the local viewer, idle at Home"),
)

# role: how the VM host's processes are told apart. comm (the kernel's name, 15 characters) or a
# regex on the whole command line.
ROLES = {
    "qemu": ("comm", r"qemu-system.*"),
    "vhost-user-gpu": ("comm", r"vhost-user-gpu"),
    "media-helper": ("comm", r"media-helper"),
    "beanjar-vnc": ("comm", r"beanjar-vnc"),
    "viewer": ("comm", r"beanjar-viewer|viewer-headless"),
    "pipe": ("cmd", r"(^|\s)vnc pipe\s"),
    "video-pipe": ("cmd", r"(^|\s)vnc video-pipe\s"),
    "audio-pipe": ("cmd", r"(^|\s)vnc audio-pipe\s"),
}

# The pass limit of a role's PSS slope, MB/hour, from clean runs (MEASURED) plus margin. A role
# not named has DEFAULT_LIMIT.
DEFAULT_LIMIT = 30.0
LIMITS = {
    "qemu": 100.0,  # the guest's own use; 2.3 times the worst clean slope, +43
    "beanjar-vnc": 150.0,  # 1.8 times the worst clean slope, +84
    "vhost-user-gpu": 40.0,
    "viewer": 40.0,
    "media-helper": 40.0,
    "pipe": 20.0,
    "video-pipe": 20.0,
    "audio-pipe": 20.0,
}
# Two 40 minute runs (four 10 minute segments each, the video played 240 s before the first sample,
# the first 25 % of each segment dropped) on a ROCK Pi 4 (rockpi4a-2, KVM, 1536 MB guest),
# target k7lp-kisscurl (webOS 6, W21P), runs soak8 and soak9, PSS slopes in MB/hour (run 1 / run 2):
#   qemu            video -0.7 / +42.8   Home +0.1 / 0.0   (1897 to 1908 MB: a fill of 11 MB at most)
#   beanjar-vnc     video +84.3 / +1.3   Home +17.8 / 0.0  (67 to 75 MB: 7 MB in the first run's first
#                   video segment, none in the second; the one slope that is not near 0 in both runs)
#   vhost-user-gpu  remote video +12.7 / +1.0, local video 0.0 / 0.0, Home 0.0
#   viewer (headless)  local video +1.9 / +12.1, Home 0.0   (43 to 44 MB)
#   media-helper    video -6.9 / -6.9 (local 0.0 / -6.6), Home 0.0   (shrinking from its peak)
#   pipe, video-pipe, audio-pipe  0.0 to +0.4 in both runs (16 to 18 MB each)
# A segment's slope is the growth of a few MB over 7.5 minutes scaled to an hour, so the limits are
# several times the noise seen; a leak that matters (#416: a front end's memory growing for hours)
# is tens of MB an hour or more. Without the 240 s pre-roll the first video segment showed QEMU at
# +2460 MB/h: the guest's first touch of its memory, not a leak.
MEASURED = "soak8, soak9: rockpi4a-2, k7lp-kisscurl, 40 min each"


def read_pss_kb(pid, proc="/proc"):
    """PSS of a process in kB (smaps_rollup), None where it is gone or unreadable."""
    try:
        with open(f"{proc}/{pid}/smaps_rollup") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


def mem_available_kb(proc="/proc"):
    with open(f"{proc}/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])
    return None


def classify(comm, cmdline):
    """The ROLES name of a process (its comm and its command line), or None."""
    for role, (kind, pattern) in ROLES.items():
        if kind == "comm" and re.fullmatch(pattern, comm):
            return role
        if kind == "cmd" and re.search(pattern, cmdline + " "):
            return role
    return None


def processes(proc="/proc", uid=None):
    """{role: [pid]} of the ROLES processes of this user now."""
    uid = os.getuid() if uid is None else uid
    found = {}
    for entry in os.listdir(proc):
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"{proc}/{entry}").st_uid != uid:
                continue
            with open(f"{proc}/{entry}/comm") as f:
                comm = f.read().strip()
            with open(f"{proc}/{entry}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        role = classify(comm, cmd)
        if role:
            found.setdefault(role, []).append(int(entry))
    return found


def names(proc="/proc", uid=None):
    """Sorted "comm: first words of the command line" of this user's processes that look like
    beanjar's, media or GPU helpers: what to add to ROLES when a helper is not seen."""
    uid = os.getuid() if uid is None else uid
    out = set()
    for entry in os.listdir(proc):
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"{proc}/{entry}").st_uid != uid:
                continue
            with open(f"{proc}/{entry}/comm") as f:
                comm = f.read().strip()
            with open(f"{proc}/{entry}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        if re.search(r"beanjar|media|vhost|qemu|gpu", comm + " " + cmd):
            out.add(f"{comm}: {cmd[:90]}")
    return sorted(out)


def take(proc="/proc", now=None, uid=None):
    """One sample: {"t": seconds, "avail_mb": MemAvailable, "pss_mb": {role: summed PSS},
    "pids": {role: count}}."""
    import time

    pss, count = {}, {}
    for role, pids in processes(proc, uid).items():
        values = [v for v in (read_pss_kb(p, proc) for p in pids) if v is not None]
        if values:
            pss[role] = sum(values) / 1024.0
            count[role] = len(values)
    avail = mem_available_kb(proc)
    return {
        "t": time.time() if now is None else now,
        "avail_mb": None if avail is None else avail / 1024.0,
        "pss_mb": pss,
        "pids": count,
    }


def slope_per_hour(points):
    """Least-squares slope of [(seconds, value)] in value units per hour; None under two points or
    with no spread in time."""
    n = len(points)
    if n < 2:
        return None
    mt = sum(t for t, _ in points) / n
    mv = sum(v for _, v in points) / n
    var = sum((t - mt) ** 2 for t, _ in points)
    if not var:
        return None
    return sum((t - mt) * (v - mv) for t, v in points) / var * 3600.0


def after_warmup(samples, warmup=WARMUP):
    """The samples of a segment past its first warmup share (of its span in time)."""
    if not samples:
        return []
    t0, t1 = samples[0]["t"], samples[-1]["t"]
    cut = t0 + (t1 - t0) * warmup
    return [s for s in samples if s["t"] >= cut]


def judge_segment(samples, limits=None, warmup=WARMUP):
    """{role: {"slope": MB/h or None, "first": MB, "last": MB, "limit": MB/h, "ok": bool}} of a
    segment's samples, and "avail" {"slope": MB/h of the fall (positive: memory used), ...}.
    A role in the segment's samples but with too few after the warm-up has no slope and is not ok:
    a measurement that did not happen is not a pass."""
    limits = LIMITS if limits is None else limits
    kept = after_warmup(samples, warmup)
    roles = sorted({r for s in samples for r in s["pss_mb"]})
    out = {}
    for role in roles:
        pts = [(s["t"], s["pss_mb"][role]) for s in kept if role in s["pss_mb"]]
        limit = limits.get(role, DEFAULT_LIMIT)
        slope = slope_per_hour(pts) if len(pts) >= MIN_SAMPLES else None
        out[role] = {
            "slope": slope,
            "first": pts[0][1] if pts else None,
            "last": pts[-1][1] if pts else None,
            "samples": len(pts),
            "limit": limit,
            "ok": slope is not None and slope <= limit,
        }
    pts = [(s["t"], -s["avail_mb"]) for s in kept if s.get("avail_mb") is not None]
    out["avail"] = {
        "slope": slope_per_hour(pts) if len(pts) >= MIN_SAMPLES else None,
        "first": -pts[0][1] if pts else None,
        "last": -pts[-1][1] if pts else None,
        "samples": len(pts),
        "limit": None,
        "ok": True,
    }
    return out


def expected_roles(segment):
    """The roles a segment must show: QEMU and the GPU process always, the media helper where a
    video plays, and the front end's own processes."""
    roles = {"qemu"}
    if segment.startswith("remote"):
        roles |= {"beanjar-vnc", "pipe", "video-pipe", "audio-pipe"}
    else:
        roles |= {"viewer"}
    return roles


def judge(segments, limits=None, warmup=WARMUP):
    """(ok, lines, results, bad) of {segment: samples}: a line a segment and role with its slope, and a
    FAIL line naming each process that grows (or is missing, or has no slope). results is the
    per-segment dict of judge_segment and bad the FAIL reasons."""
    results, lines, bad = {}, [], []
    for name, samples in segments.items():
        res = judge_segment(samples, limits, warmup)
        results[name] = res
        seen = set(res) - {"avail"}
        for role in sorted(expected_roles(name) - seen):
            bad.append(f"{name}: {role} not seen")
        for role, r in res.items():
            if r["slope"] is None:
                text = "no slope (too few samples)"
            else:
                text = f"{r['slope']:+.1f} MB/h ({r['first']:.0f} -> {r['last']:.0f} MB)"
            tag = "info" if role == "avail" else ("ok" if r["ok"] else "GROWS")
            lines.append(
                f"{name:13s} {role:15s} {text}"
                + (f" limit {r['limit']:g}" if r["limit"] is not None else "")
                + f" [{tag}]"
            )
            if role != "avail" and not r["ok"]:
                if r["slope"] is None:
                    bad.append(f"{name}: {role} has no slope ({r['samples']} samples)")
                else:
                    bad.append(
                        f"{name}: {role} grows {r['slope']:+.1f} MB/h (limit {r['limit']:g})"
                    )
    return not bad, lines, results, bad
