# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Whether the guest layers a checkout published are older than its sources.

A published layer is a directory named by the digest of its content (meson/components.py), which
says nothing about the sources it was built from, so a target nobody compiled since a guest fix
starts on the old layer without a sign. `scripts/build.sh guest` (the meson target guest-sources,
which runs after every compile) records, in build/components/sources.json, for the target it
built: the commit it was built at and a fingerprint of the sources the layers are made from. A
start compares that fingerprint with the checkout's now (stale()); a difference is a warning, never
a refusal. The fingerprint is git's: the blobs HEAD has under SOURCES (`git ls-tree -r`) and the
uncommitted changes to them (`git diff HEAD`), so that a rebuild of a dirty tree is as current as
a rebuild of a commit, and a change undone is no change.

Only a checkout is asked: an installed package has no sources and no record (the file is not
shipped), and a checkout without git or without a record for the target says nothing."""

import hashlib
import json
import os
import subprocess

FILE = "sources.json"

# What the layers are made from: the guest tree (minus the kernel and the initramfs, which are no
# layers), the build's scripts and the Mesa patches and wraps.
SOURCES = ("guest", "meson", "meson.build", "meson.options", "subprojects")
EXCLUDED = ("guest/kernel/", "guest/initramfs/")
# Pathspec magic: ls-tree has none, so the excluded paths are dropped from its lines, and diff
# and rev-list are given the same exclusions
SPEC = SOURCES + tuple(":(exclude)" + e.rstrip("/") for e in EXCLUDED)


def _git(top, *args):
    try:
        out = subprocess.run(
            ["git", "-C", top, *args], capture_output=True, check=True, timeout=60
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return out


def fingerprint(top):
    """{"commit", "fingerprint"} of the checkout at top (HEAD's commit; the digest of the blobs and
    the uncommitted changes under SOURCES), or None where there is no git checkout."""
    commit = _git(top, "rev-parse", "HEAD")
    tree = _git(top, "ls-tree", "-r", "HEAD", "--", *SOURCES)
    diff = _git(top, "diff", "HEAD", "--", *SPEC)
    if commit is None or tree is None or diff is None:
        return None
    keep = [
        line
        for line in tree.split(b"\n")
        if not any(line.split(b"\t", 1)[-1].startswith(e.encode()) for e in EXCLUDED)
    ]
    digest = hashlib.sha256(b"\n".join(keep) + b"\0" + diff).hexdigest()
    return {"commit": commit.decode().strip(), "fingerprint": digest}


def record(top, components, target):
    """Write the fingerprint of the checkout at top as what the layers of target (a name:
    h13-afro) in components (build/components) were built from. False where there is none to write."""
    now = fingerprint(top)
    if now is None:
        return False
    path = os.path.join(components, FILE)
    try:
        with open(path) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data[target] = now
    os.makedirs(components, exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(path + ".tmp", path)
    return True


def stale(tree, target):
    """When the layers of target (a tuple: chip, release) in tree's build were made from other
    sources than the checkout has now: {"commit": the commit they were built at, "commits": how
    many commits since touch SOURCES, or None}; else None (current, no record, no git, a package)."""
    if tree.installed:
        return None
    path = tree.build("components", FILE)
    try:
        with open(path) as f:
            built = json.load(f).get("-".join(target))
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(built, dict) or not isinstance(built.get("fingerprint"), str):
        return None
    now = fingerprint(tree.top)
    if now is None or now["fingerprint"] == built["fingerprint"]:
        return None
    commit = built.get("commit") if isinstance(built.get("commit"), str) else ""
    count = None
    if commit:
        count = _git(tree.top, "rev-list", "--count", f"{commit}..HEAD", "--", *SPEC)
    try:
        commits = int(count) if count is not None else None
    except ValueError:
        commits = None
    return {"commit": commit or None, "commits": commits}


def warning(name, found):
    """The start's warning for a stale() result of the target called name."""
    since = ""
    if found["commit"]:
        since = f" (built at {found['commit'][:12]}"
        n = found["commits"]
        since += f", {n} commit{'s' if n != 1 else ''} since touched the sources" if n else ""
        since += ")"
    return (
        f"warning: the guest layers of {name} are older than the sources{since}; "
        f"rebuild: FW=<fw> scripts/build.sh guest"
    )


def main(argv=None):
    """`python3 layersources.py record TOP COMPONENTS TARGET [STAMP]` (the meson target
    guest-sources runs the file by its path, so it imports nothing of the package): record(...),
    then STAMP is written."""
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) not in (4, 5) or args[0] != "record":
        print("usage: layersources record TOP COMPONENTS TARGET [STAMP]", file=sys.stderr)
        return 2
    record(*args[1:4])
    if len(args) == 5:
        with open(args[4], "w") as f:
            f.write("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
