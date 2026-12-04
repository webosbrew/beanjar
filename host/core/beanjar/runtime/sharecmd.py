# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The launcher's console and out-share commands (`host/scripts/vm-launcher console`, put-out,
get-out, rm-out): launch.py's parser and main take them from here, and host/scripts/vm-launcher
runs them through main() below without importing launch.py, whose imports (QEMU's command line,
the board data, the network, the tuner) cost a slow VM host most of a second at every call; a
regression run makes hundreds of these calls a target."""

import argparse
import os
import sys

from .. import base, paths
from ..access import console
from ..guestside import share

COMMANDS = ("console", "put-out", "get-out", "rm-out")


def add_parsers(sub):
    """The commands' subparsers, on launch.py's subparsers (or main's own)."""
    s = sub.add_parser("console", help="type a line on the serial console")
    s.add_argument("--dir", help="a VM directory: its run/console.sock and logs/console.log")
    s.add_argument("line")
    s.add_argument("wait", nargs="?", type=float, default=3.0)
    s = sub.add_parser(
        "put-out", help="copy a host file into the VM's out share (at /host/out/DEST)"
    )
    s.add_argument("--dir", help="a VM directory: its run/share")
    s.add_argument("src")
    s.add_argument("dest", help="the path in the out share")
    s = sub.add_parser(
        "get-out", help="copy a regular file of the VM's out share (/host/out/SRC) to DEST"
    )
    s.add_argument("--dir", help="a VM directory: its run/share")
    s.add_argument("src", help="the path in the out share")
    s.add_argument("dest", nargs="?", default="-", help="a file or directory; - (default): stdout")
    s = sub.add_parser("rm-out", help="remove files of the VM's out share (/host/out/PATH)")
    s.add_argument("--dir", help="a VM directory: its run/share")
    s.add_argument("paths", nargs="+", help="paths in the out share")


def run(a, tree=paths.TREE):
    """Run command a (parsed by add_parsers' subparser), the environment already the VM's (without
    --dir: launch.instance_env's); its exit status."""
    if a.cmd == "console":
        if a.dir:
            sock, log = (
                base.sock_path(os.path.join(a.dir, "run"), "console.sock"),
                os.path.join(a.dir, "logs", "console.log"),
            )
        else:
            sock = os.environ.get("SOCK") or base.sock_path(
                os.path.join(tree.top, os.environ.get("RUN_DIR") or "build"), "console.sock"
            )
            log = os.environ.get("LOG") or os.path.join(
                tree.top, os.environ.get("LOG_DIR") or "build", "console.log"
            )
        sys.stdout.write(console.send(a.line, a.wait, sock, log))
        return 0
    if a.dir:
        run_dir = os.path.join(os.path.abspath(a.dir), "run")
    else:
        run_dir = os.path.join(tree.top, os.environ.get("RUN_DIR") or "build")
    out = share.dirs(run_dir)[3]
    if a.cmd == "put-out":
        share.place(out, a.dest, a.src)
        print(f"/host/out/{a.dest}")
    elif a.cmd == "get-out":
        share.take(out, a.src, a.dest)
    else:
        for rel in a.paths:
            share.remove(out, rel)
    return 0


def main(argv=None):
    """host/scripts/vm-launcher COMMAND ... for the COMMANDS alone, as launch.main runs them."""
    p = argparse.ArgumentParser(
        prog="host/scripts/vm-launcher",
        description="Boot, stop and drive webOS VMs (beanjar/runtime/launch.py)",
    )
    add_parsers(p.add_subparsers(dest="cmd", required=True))
    a = p.parse_args(argv)
    from . import development

    try:
        if not a.dir:
            os.environ.update(development.environment(dict(os.environ), paths.TREE))
        return run(a)
    except (development.Error, base.Error, share.Error, OSError) as e:
        print(f"vm {a.cmd}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
