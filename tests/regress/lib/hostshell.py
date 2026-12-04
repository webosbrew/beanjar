# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The hand-run checks' way into the guest: `beanjar shell NAME -- sh -c COMMAND` on the VM's host.

A failure of beanjar itself (the VM is not running, the call is refused) is not an answer of the
guest: it exits nonzero and prints "beanjar: WHY" on stderr, or exits 255 when the session ended
without a status. The checks used to throw stderr away and read the empty output as a guest that
has no such service, so a failing host showed up as "ABSENT" or "not steady". shell() raises
HostCommandError with the exit status and the stderr instead; guarded() turns that into the check's FAIL line. A guest command that
fails on its own (its status and stderr are the guest's) is returned to the caller as before."""

import os
import subprocess


class HostCommandError(RuntimeError):
    """A command on the host failed before the guest could answer it."""


def env():
    e = dict(os.environ)
    e["PATH"] = os.path.expanduser("~/.cargo/bin") + os.pathsep + e.get("PATH", "")
    return e


def beanjar_error(rc, stderr):
    """The "beanjar: ..." line of a beanjar call that failed itself (nonzero status), else ""."""
    if not rc:
        return ""
    for line in (stderr or "").splitlines():
        if line.startswith("beanjar:"):
            return line.strip()
    return ""


def check(argv, r):
    """r (a finished subprocess) when beanjar did its part, else HostCommandError with the status and stderr."""
    why = beanjar_error(r.returncode, r.stderr)
    if not why and r.returncode == 255 and argv[1:2] == ["shell"]:
        why = f"the session ended without a status: {(r.stderr or '').strip()[-200:]}"
    if why:
        raise HostCommandError(f"{' '.join(argv[:2])} exited {r.returncode}: {why}")
    return r


def run(argv, timeout, environ=None, **kw):
    """subprocess.run of a beanjar command line, captured as text, without stdin, and check()ed."""
    try:
        r = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=environ or env(),
            stdin=subprocess.DEVNULL,
            check=False,
            **kw,
        )
    except OSError as e:
        raise HostCommandError(f"{argv[0]}: cannot run: {e}") from e
    return check(argv, r)


def shell(beanjar, name, command, timeout, environ=None):
    """The finished `beanjar shell NAME -- sh -c COMMAND` (root in the guest); HostCommandError if
    beanjar failed. The command's stdin is /dev/null: luna-send exits at once when its stdin hangs up."""
    return run(shell_argv(beanjar, name, command), timeout, environ)


def shell_argv(beanjar, name, command):
    return [beanjar, "shell", name, "--", "sh", "-c", "exec </dev/null\n" + command]


def push(beanjar, name, local, dest, timeout, environ=None, mode="644"):
    """Copy the host's file LOCAL to DEST in the guest (`beanjar shell` with the file as stdin)."""
    argv = [beanjar, "shell", name, "--", "sh", "-c", f"cat > {dest} && chmod {mode} {dest}"]
    with open(local, "rb") as f:
        try:
            r = subprocess.run(
                argv, stdin=f, capture_output=True, text=True, timeout=timeout,
                env=environ or env(), check=False,
            )  # fmt: skip
        except OSError as e:
            raise HostCommandError(f"{argv[0]}: cannot run: {e}") from e
    check(argv, r)
    if r.returncode:
        raise HostCommandError(
            f"{' '.join(argv[:2])} exited {r.returncode}: {r.stderr.strip()[-300:]}"
        )


def guarded(main):
    """main()'s status; a HostCommandError ends the check with FAIL naming the command's status and stderr."""
    try:
        return main()
    except HostCommandError as e:
        print(f"FAIL: host command failed: {e}")
        return 1
