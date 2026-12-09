# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""host status: why a machine is in use right now. show, set reason=TEXT and unset reason of one
host (`local`, or a registered host, whose own beanjar does it over ssh), and show --all, every
registered host and this machine at once, a host that does not answer marked unreachable.
runtime/hoststatus.py keeps it; beanjar only stores and shows the reason and the time it was set."""

import json
from concurrent.futures import ThreadPoolExecutor

from ..access import remote
from ..base import Error
from ..runtime import hoststatus
from .common import Usage, emit, table

STATUS_KEYS = ("reason",)


def object_of(host, data):
    """The status object --json has for host: reason, since (UTC), user, by, vms, unreachable
    (None, or why the host could not be asked)."""
    if not isinstance(data, dict) or not isinstance(data.get("vms"), list):
        raise Error(f"host {host}: its beanjar host status is not a status object")
    keep = ("reason", "since", "user", "by")
    return {
        "host": host,
        **{k: data.get(k) for k in keep},
        "vms": data["vms"],
        "unreachable": None,
        "unsupported": None,
    }


def local_object():
    return object_of(remote.LOCAL, hoststatus.show())


def unreachable_object(host, why):
    return {
        "host": host,
        "reason": None,
        "since": None,
        "user": None,
        "by": None,
        "vms": [],
        "unreachable": why,
        "unsupported": None,
    }


def unsupported_object(host, version):
    """A host that answered but whose beanjar (version) has no host status."""
    return {**unreachable_object(host, None), "unsupported": version}


def resolve(host):
    """The registered host's uri for a target; None for this machine (`local`)."""
    if host == remote.LOCAL:
        return None
    hosts = remote.hosts()
    if host not in hosts:
        raise Error(f"no host named {host} (beanjar host list; {remote.LOCAL} is this machine)")
    return hosts[host]


class Unsupported(Error):
    """A host whose beanjar answered, but has no `host status` (a usage error from an older one)."""

    def __init__(self, host, version):
        super().__init__(f"{host}: no host status (beanjar {version}; update its packages)")
        self.host, self.version = host, version


def remote_object(host, uri, verb="show", items=(), by=None):
    """host's status after its own `beanjar host status VERB local ITEMS` (--by LABEL), read from
    its --json. A HostError when it cannot be asked (no answer, ssh failed); Unsupported when its
    beanjar answered with a usage error, which an older one without host status gives."""
    words = ["host", "status", verb, remote.LOCAL, *items, *(["--by", by] if by else [])]
    rc, out, err = remote.call(host, uri, [*words, "--json"], timeout=remote.LIST_TIMEOUT)
    if rc == 2:
        info = remote.identity(host, uri) or {}
        raise Unsupported(host, info.get("version") or "unknown")
    if rc != 0:
        raise remote.HostError(host, remote.remote_error(err) or f"beanjar exited with status {rc}")
    try:
        data = json.loads(out)
    except ValueError:
        raise remote.HostError(host, "its beanjar printed no JSON") from None
    return object_of(host, data)


def who(o):
    names = ", ".join(filter(None, (o.get("user"), o.get("by"))))
    return f" by {names}" if names else ""


def reason_text(o):
    return f"{o['reason']} (set {o['since'] or '?'}{who(o)})" if o["reason"] else "no reason"


def host_lines(o):
    """One host's status as lines: its reason, then a table of its running VMs."""
    if o["unsupported"]:
        return [f"{o['host']}: no host status (beanjar {o['unsupported']}; update its packages)"]
    if o["unreachable"]:
        return [f"{o['host']}: unreachable ({o['unreachable']})"]
    lines = [f"{o['host']}: {reason_text(o)}"]
    if o["vms"]:
        columns = [
            ("VM", lambda r: r["name"], False),
            ("REASON", lambda r: r["reason"] or "-", False),
            ("SINCE", lambda r: (r["since"] or "-") if r["reason"] else "-", False),
            ("BY", lambda r: ", ".join(filter(None, (r.get("user"), r.get("by")))) or "-", False),
        ]
        lines += ["  " + line for line in table(o["vms"], columns).splitlines()]
    else:
        lines.append("  no VMs running")
    return lines


def all_objects():
    """This machine's status and every registered host's, asked at once; a host that does not
    answer (Error, or the ssh's own timeout) is an unreachable_object, never a hang."""
    hosts = remote.hosts()
    with ThreadPoolExecutor(len(hosts) + 1) as pool:
        futures = {h: pool.submit(remote_object, h, u) for h, u in hosts.items()}
        found = [local_object()]
        for h, future in futures.items():
            try:
                found.append(future.result())
            except Unsupported as e:
                found.append(unsupported_object(h, e.version))
            except Error as e:
                found.append(unreachable_object(h, getattr(e, "reason", None) or str(e)))
    return found


def cmd_host_status(lib, a):
    verb = a.verb
    if verb == "show" and a.all:
        if a.host_target:
            raise Usage("show takes a HOST or --all, not both: beanjar host status show --all")
        found = all_objects()
        return emit(a, found, "\n".join(line for o in found for line in host_lines(o)))
    if not a.host_target:
        raise Usage(
            f"say which host: beanjar host status {verb} HOST"
            + (" reason=TEXT" if verb == "set" else " reason" if verb == "unset" else "")
            + f" ({remote.LOCAL} is this machine), or beanjar host status show --all"
        )
    here = f"host status {verb} {a.host_target}"
    if verb == "set":
        from .settings import key_values

        values = key_values(a.items, STATUS_KEYS, here)
        if not values["reason"].strip():
            raise Usage(f"reason= is empty: beanjar {here.replace(' set ', ' unset ')} reason")
    elif verb == "unset":
        for k in a.items:
            if k not in STATUS_KEYS:
                raise Usage(f"{k}: KEY one of {' '.join(STATUS_KEYS)} (beanjar {here} --help)")
    uri = resolve(a.host_target)
    if uri is not None:
        o = remote_object(a.host_target, uri, verb, a.items, a.by)
    else:
        if verb == "set":
            hoststatus.set_reason(values["reason"], a.by)
        elif verb == "unset":
            hoststatus.clear()
        o = local_object()
    o["host"] = a.host_target
    return emit(a, o, "\n".join(host_lines(o)))


def register(cli, host):
    """host status's show, set and unset under the `host` group."""
    from .vms import reason_options

    g = cli.group(
        "status",
        "why this machine is in use right now, kept on the host until it reboots: the reason "
        "(set reason=TEXT, unset reason) with the UTC time it was set, and each VM running on "
        "it with its own reason; HOST is local (this machine) or a registered host (beanjar "
        "host list), whose own beanjar answers over ssh. beanjar only stores and shows it",
        under=host,
        dest="verb",
    )
    s = cli.command(
        g,
        "show",
        "a host's reason and the time it was set, and each VM running there with its reason "
        "and when that was set; --all: this machine and every registered host, a host that "
        "does not answer shown as unreachable",
        cmd_host_status,
        usage="beanjar host status show (HOST | --all) [--json]",
    )
    s.add_argument("host_target", nargs="?", metavar="HOST", help="local, or a registered host")
    s.add_argument(
        "--all", action="store_true", help="this machine and every registered host, at once"
    )
    s.set_defaults(items=[], by=None, library_needed=False)
    s = cli.command(
        g,
        "set",
        "set the host's reason: reason=TEXT, stored with the UTC time it is set",
        cmd_host_status,
        usage="beanjar host status set HOST reason=TEXT [--by LABEL] [--json]",
    )
    s.add_argument("host_target", metavar="HOST", help="local, or a registered host")
    s.add_argument("items", nargs="+", metavar="KEY=VALUE", help="the status to set: reason=TEXT")
    reason_options(s)
    s.set_defaults(all=False, library_needed=False)
    s = cli.command(
        g,
        "unset",
        "clear the host's reason",
        cmd_host_status,
        usage="beanjar host status unset HOST reason [--json]",
    )
    s.add_argument("host_target", metavar="HOST", help="local, or a registered host")
    s.add_argument("items", nargs="+", metavar="KEY", help="the status keys to clear: reason")
    s.set_defaults(all=False, by=None, library_needed=False)
