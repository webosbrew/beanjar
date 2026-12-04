# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM host's source tree from git (scripts/regress; docs/dev/guides/build.md, "Regression runs").

Each VM host keeps a bare repository, BARE in its home, made on first use. A run pushes the
commit it tests there (git push: only the objects the host lacks), at REF_PREFIX<source commit>,
and checks it out into the host's checkout DEST, exactly: files the commit does not have go,
except what belongs to the host (PROTECTED: build outputs, scratch, its regress.local.toml, what Meson
unpacks and caches under subprojects/). Unchanged files keep their modification times, so the
host's incremental build stays incremental. A push never touches DEST; only a run's checkout does,
under the host-wide lock (lock_cmd) that every writer of DEST takes.

Commands here are shell text for the VM host, run from its home directory over ssh, and argv for
this machine; nothing here runs them.
"""

import json
import shlex

BARE = "beanjar-src.git"  # in the VM host's home
REF_PREFIX = "refs/hosts/"
# ssh for unattended use: no prompts, a host that is down fails in seconds
SSH_COMMAND = "ssh -o BatchMode=yes -o ConnectTimeout=10"
# What a checkout leaves alone in DEST: the patterns host/scripts/sync-pi.sh excludes from its
# --delete, as git clean exclude patterns (subprojects/packagefiles/ is the tracked part)
PROTECTED = (
    "/.git/",  # a repository a host may keep there of its own (git clean -ff would remove it)
    "/build/",
    "/scratch/",
    "/tests/regress.local.toml",  # the regress settings: a host's own (seed_config_cmd)
    "/subprojects/*/",
    "!/subprojects/packagefiles/",
    "/subprojects/packagecache/",
)


def ensure_cmd():
    """Make the bare repository where it is not there yet."""
    return f"test -d {BARE} || git init -q --bare {BARE}"


def has_cmd(sha):
    """Succeeds where the bare repository has commit sha."""
    return f"git --git-dir={BARE} cat-file -e {shlex.quote(sha)}^{{commit}} 2>/dev/null"


def push_argv(top, host, sha, ref):
    """Push commit sha from the repository top to host's BARE, as ref (REF_PREFIX...)."""
    return [
        "git",
        "-C",
        top,
        "-c",
        f"core.sshCommand={SSH_COMMAND}",
        "push",
        "-q",
        f"{host}:{BARE}",
        f"+{sha}:{ref}",
    ]


def index_name(dest):
    """The index of DEST's checkout, kept in the bare repository: one per checkout."""
    return "index-" + "".join(c if c.isalnum() or c in "-._" else "_" for c in dest)


STAMP = "source-identity.toml"  # packaging/identity.py's STAMP


def stamp_cmd(stamp):
    """From DEST's top: write the identity stamp (checkout_cmd's, for a tree sent without .git)."""
    return f"printf %s {shlex.quote(stamp)} > {STAMP}"


def checkout_cmd(dest, sha, stamp=None):
    """Make DEST (relative to home) hold exactly the tree of commit sha, PROTECTED excepted:
    checkout -f writes what differs from DEST's index and removes what that index has and sha has
    not; git clean removes the rest that sha has not (untracked and ignored files alike). stamp:
    the source commit's identity (packaging/identity.py source-version --rev), written to STAMP at
    DEST's top, where the build reads it: DEST has no repository of its own to count history in."""
    d = shlex.quote(dest)
    excludes = " ".join(f"-e {shlex.quote(p)}" for p in PROTECTED)
    return (
        f"mkdir -p {d} && cd {d} && "
        f'export GIT_DIR="$HOME/{BARE}" GIT_WORK_TREE="$PWD" '
        f'GIT_INDEX_FILE="$HOME/{BARE}/{index_name(dest)}" && '
        # refreshed first: a file whose time changed and content did not (touched, or sent again
        # by a --working-tree sync) is not rewritten
        "{ git update-index -q --refresh >/dev/null 2>&1 || true; } && "
        f"git checkout -q -f --detach {shlex.quote(sha)} && git clean -q -ffdx {excludes}"
        + (f" && {stamp_cmd(stamp)}" if stamp else "")
    )


CONFIG = "tests/regress.local.toml"


def seed_config_cmd(coordinator):
    """From the checkout's top: write CONFIG with this machine's coordinator only where the host has
    no such file (never over a host's own: noclobber makes the write fail where the file is there).
    A host's local runs need only the coordinator; hosts, sync and dest would make them reach out
    to other hosts."""
    text = f"coordinator = {json.dumps(coordinator)}\n"
    return (
        f"test -e {CONFIG} || {{ mkdir -p tests && (set -C; printf %s {shlex.quote(text)} > {CONFIG}) "
        "2>/dev/null; true; }"
    )


def lock_path(dest):
    """The host-wide lock of the checkout DEST: beside it, outside the tree a checkout cleans."""
    return f"{dest}.lock"


def lock_cmd(dest, who):
    """Hold DEST's lock while this command's stdin stays open (fail at once if it is held):
    prints LOCKED once held, else BUSY and who holds it. The holder writes who into the lock
    file's .who companion."""
    lock = shlex.quote(lock_path(dest))
    return (
        f"exec 9>>{lock}; if ! flock -n 9; then echo BUSY; cat {lock}.who 2>/dev/null; exit 1; fi; "
        f"printf '%s\\n' {shlex.quote(who)} > {lock}.who; echo LOCKED; cat >/dev/null"
    )
