#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media caps check: every target's media stand-ins against its firmware's own stock elements
(tests/regress/lib/mediacaps.py; docs/dev/guides/testing.md, "The media caps check"). No VM:

  tests/regress/media-caps-check.py [--target PATTERN]... [--no-build] [-j N] [--suggest]

For each target of tests/regress/tv-expect (or those PATTERN names, fnmatch), with the firmware
that table was made from: builds the target's media plugin files in build/guest-<target> (ninja,
under the build lock; --no-build takes them as they are), reads the stock and our plugin files with
the firmware's GStreamer under qemu-arm, and compares them. Every difference that
tests/regress/media-caps.toml does not record, and every entry there that no longer matches, is a
failure. --suggest prints [[drift]] entries for the unrecorded differences, to be given a reason.

The expected formats come only from the firmware, never from a list kept here: a target whose
firmware is not in the host's firmware collections is skipped, saying so. Exit status 0 when every
checked target passed, 1 when one failed, 2 when the run itself failed (a build, our own plugin not
loading), 77 when nothing could be checked (no firmware, or a tool missing).
"""

import argparse
import concurrent.futures
import fnmatch
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "lib"))
import mediacaps  # noqa: E402
import tvsuite  # noqa: E402

SKIP = 77
EVIDENCE = (
    "the expected formats are read only from the firmware's own stock elements, so a target "
    "without its firmware is not checked"
)


def build(targets, jobs):
    """Builds the targets' media plugin files; {target: error} for those that failed."""
    if not os.environ.get("BUILD_LOCKED"):
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(TOP, "scripts", "buildlock.py"),
                "exclusive",
                "--",
                sys.executable,
                os.path.abspath(__file__),
                "--build-only",
                "-j",
                str(jobs),
            ]
            + [a for t in targets for a in ("--target", t)],
            stdout=subprocess.PIPE,
            text=True,
        )
        failed = {}
        for line in r.stdout.splitlines():
            t, _, why = line.partition("\t")
            failed[t] = why.replace("\\n", "\n")
        if r.returncode and not failed:
            failed = {t: f"the build exited {r.returncode}" for t in targets}
        return failed

    def one(t):
        d = os.path.join(TOP, "build", f"guest-{t}")
        if not os.path.isfile(os.path.join(d, "build.ninja")):
            return t, f"no guest build: FW=<firmware> scripts/build.sh guest makes build/guest-{t}"
        r = subprocess.run(
            ["ninja", "-C", d] + mediacaps.build_outputs(t),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return t, "" if r.returncode == 0 else f"ninja failed:\n{r.stdout[-2000:]}"

    failed = {}
    with concurrent.futures.ThreadPoolExecutor(max(1, jobs // 4)) as pool:
        for t, why in pool.map(one, targets):
            if why:
                failed[t] = why
    return failed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--target", action="append", default=[], metavar="PATTERN")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("-j", "--jobs", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--suggest", action="store_true")
    ap.add_argument("--build-only", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    all_targets = tvsuite.expect_targets()
    targets = [
        t for t in all_targets if not a.target or any(fnmatch.fnmatchcase(t, p) for p in a.target)
    ]
    if not targets:
        print(f"no target matches {' '.join(a.target)}", file=sys.stderr)
        return 2
    if a.build_only:
        for t, why in build(targets, a.jobs).items():
            print(f"{t}\t{why}".replace("\n", "\\n"))
        return 0

    why = mediacaps.tools_missing()
    if why:
        print(f"SKIP: {why}")
        return SKIP
    try:
        known = mediacaps.load_known(known_targets=all_targets)
    except mediacaps.KnownError as e:
        print(f"ERROR: {e}")
        return 2
    t0 = time.monotonic()
    firmware = {}
    skipped = {}
    for t in targets:
        name = tvsuite.load_expect(t).get("firmware")
        fw = mediacaps.firmware_dir(name) if name else None
        if not name:
            skipped[t] = "no firmware named in tests/regress/tv-expect"
        elif not fw:
            skipped[t] = f"firmware {name} not in the host's firmware collections"
        else:
            firmware[t] = fw
    errors = {}
    if firmware and not a.no_build:
        errors.update(build(list(firmware), a.jobs))
    t_build = time.monotonic() - t0
    probe = mediacaps.build_probe(os.path.join(TOP, "build", "media-caps"))

    def one(t):
        try:
            return (
                t,
                mediacaps.check_target(
                    t, firmware[t], os.path.join(TOP, "build", f"guest-{t}"), probe
                ),
                "",
            )
        except (RuntimeError, OSError) as e:
            return t, None, str(e)

    results = {}
    run = [t for t in firmware if t not in errors]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for t, res, err in pool.map(one, run):
            if err:
                errors[t] = err
            else:
                results[t] = res
    differences = [d for t in results for d in results[t][0]]
    unrecorded, recorded, stale = mediacaps.judge(differences, known, set(results))

    for t in targets:
        if t in skipped:
            print(f"SKIP {t}: {skipped[t]}")
        elif t in errors:
            print(f"ERROR {t}: {errors[t]}")
        else:
            diffs, notes, nfiles, nfac = results[t]
            bad = [d for d in unrecorded if d.target == t]
            old = [s for s in stale if s.startswith(f"{t}: ")]
            rec = [e for d, e in recorded if d.target == t]
            word = "FAIL" if bad or old else "PASS"
            counts = (
                f"{nfiles} files, {nfac} stock factories; "
                f"{sum(e.kind == 'intended' for e in rec)} intended, "
                f"{sum(e.kind == 'drift' for e in rec)} known drift"
            )
            print(f"{word} {t} ({counts})" + "".join(f"; {n}" for n in notes))
            for d in bad:
                print(f"  {d.element} {d.what}: {d.detail}")
            for s in old:
                print(f"  stale: {s.split(': ', 1)[1]}")
    failed = sorted({d.target for d in unrecorded} | {s.split(":")[0] for s in stale})
    print(
        f"\n{len(results)} targets checked, {len(failed)} failed, {len(errors)} errors, "
        f"{len(skipped)} skipped; {len(recorded)} recorded differences "
        f"({sum(e.kind == 'drift' for _, e in recorded)} known drift), "
        f"{len(unrecorded)} unrecorded, {len(stale)} stale; "
        f"build {t_build:.0f} s, total {time.monotonic() - t0:.0f} s"
    )
    if a.suggest and unrecorded:
        print("\n# unrecorded differences as tests/regress/media-caps.toml entries\n")
        print(mediacaps.suggest(unrecorded))
    if skipped and not results and not errors:
        print(f"SKIP: no target's firmware in the host's firmware collections: {EVIDENCE}")
        return SKIP
    if errors:
        return 2
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
