# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The VMs of the other registered hosts, in the manager's list: what the CLI says about them,
worked out without GTK.

A remote VM is keyed `HOST/NAME` everywhere in the window (a VM name never has a slash). Its rows
come from `beanjar list --host HOST --json`, one call per host in turn, run in a thread: the
CLI's ssh host layer does the asking, so a host that does not answer is a non-zero exit with a
warning on stderr (HostRows.warning), never an exception here. Its actions are the CLI with
`HOST/NAME` (action_args). Nothing here reads a file of this machine's library: a remote VM's
state is only what the CLI gives."""

import json
import subprocess
from dataclasses import dataclass, field

from beanjar.vm.library import fmt_duration

REFRESH_S = 10  # between two asks of the hosts
TIMEOUT_S = 45  # a list call may take: longer than the host layer's own limit (30 s)
WARNING_MAX = 120  # characters of a host's warning line in the list


def fw_label(fw):
    """A firmware as the list shows it: an imported one's name (<version>-<...>_DTV_<platform>_<...>,
    as epk2extract names it) as "<platform> <version>", anything else (a directory) as its name."""
    version, _sep, rest = fw.partition("-")
    parts = rest.split("_")
    if "DTV" in parts[:-1] and version.replace(".", "").isdigit():
        return f"{parts[parts.index('DTV') + 1]} {version}"
    return fw


def fmt_mem(mib):
    """Memory as the manager shows it, to two decimals: "2.5 GiB", "1.75 GiB", "3 GiB", "512 MiB"."""
    if mib >= 1024:
        return f"{mib / 1024:.2f}".rstrip("0").rstrip(".") + " GiB"
    return f"{mib} MiB"


def key_of(host, name):
    return f"{host}/{name}"


def split_key(key):
    """(host, name) of a list key: ("", name) for a VM of this machine."""
    host, sep, name = (key or "").partition("/")
    return (host, name) if sep else ("", key)


@dataclass
class HostRows:
    """What one host answered: its VMs' rows (list --json's), or why it did not answer."""

    host: str
    rows: list = field(default_factory=list)
    warning: str = ""


def warning_of(returncode, stderr):
    """The one line that says why a host's list failed: its last stderr line without the CLI's
    "beanjar: warning: " and "error: " prefixes, shortened; a short text for no output."""
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    text = lines[-1] if lines else f"no answer (exit {returncode})"
    for prefix in ("beanjar: warning: ", "beanjar: error: ", "beanjar: ", "warning: ", "error: "):
        text = text.removeprefix(prefix)
    return text if len(text) <= WARNING_MAX else text[: WARNING_MAX - 1] + "…"


def parse_rows(stdout):
    """list --json's rows: a list of objects, or ValueError."""
    rows = json.loads(stdout)
    if not isinstance(rows, list) or not all(isinstance(r, dict) and "name" in r for r in rows):
        raise ValueError("not a list of VMs")
    return rows


def fetch_host(argv, env, host, run=subprocess.run):
    """Ask host for its VMs (`argv` is the CLI's argv up to its command; run: subprocess.run,
    replaced in the tests). Never raises: a failure is HostRows.warning."""
    try:
        p = run(
            [*argv, "list", "--host", host, "--json"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return HostRows(host, warning=f"no answer within {TIMEOUT_S} s")
    except OSError as e:
        return HostRows(host, warning=str(e))
    if p.returncode != 0:
        return HostRows(host, warning=warning_of(p.returncode, p.stderr))
    try:
        rows = parse_rows(p.stdout)
    except ValueError as e:
        return HostRows(host, warning=f"unreadable answer ({e})")
    return HostRows(host, rows=sorted(rows, key=lambda r: r["name"]))


def fetch_all(argv, env, hosts, run=subprocess.run):
    """Each of hosts (names, in order) asked in turn: [HostRows]."""
    return [fetch_host(argv, env, h, run) for h in hosts]


def fetch_show(argv, env, key, run=subprocess.run):
    """What the Summary reads of a remote VM: `beanjar show HOST/NAME --json` over `config show`
    (the MAC address, serial number, link and mode are the config's), or None if show cannot be
    had."""
    shown = _json_of(argv, env, ["show", key, "--json"], run)
    if shown is None:
        return None
    return {**(_json_of(argv, env, ["config", "show", key, "--json"], run) or {}), **shown}


def _json_of(argv, env, words, run):
    try:
        p = run(
            [*argv, *words],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env=env,
            check=False,
        )
        data = json.loads(p.stdout) if p.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def fetch_config(argv, env, key, run=subprocess.run):
    """`beanjar config show HOST/NAME --json` as a dict, or None."""
    return _json_of(argv, env, ["config", "show", key, "--json"], run)


# -- the list --
def entries(results, known):
    """The list's tail, in order: for each host of `known` (names in registration order) its
    section, from results ([HostRows], newest): an entry per VM (kind "vm"), or one entry of kind
    "note" that says why there are none (the warning, or that the host has no VMs). A host not
    asked yet has a note too. Each entry is a dict: key, host, kind, row (kind vm) or text
    (kind note), and warning for a host that did not answer."""
    by_host = {r.host: r for r in results}
    out = []
    for host in known:
        got = by_host.get(host)
        if got is None:
            out.append({"key": key_of(host, ""), "host": host, "kind": "note", "text": "Asking…"})
        elif got.warning:
            out.append(
                {
                    "key": key_of(host, ""),
                    "host": host,
                    "kind": "note",
                    "text": got.warning,
                    "warning": True,
                }
            )
        elif not got.rows:
            out.append({"key": key_of(host, ""), "host": host, "kind": "note", "text": "No VMs"})
        else:
            out += [
                {"key": key_of(host, r["name"]), "host": host, "kind": "vm", "row": r}
                for r in got.rows
            ]
    return out


def row_props(row):
    """A list row (list --json's) as the VMItem's properties: phase, state, fw, specs, activity,
    viewer; the same texts the local rows have."""
    phase = row.get("state") or "Off"
    detail = row.get("detail") or ""
    smp = int(row.get("smp") or 0)
    specs = " · ".join(
        filter(
            None,
            (
                row.get("platform") or "",
                fw_label(row.get("firmware") or ""),
                fmt_mem(int(row["mem"])) if row.get("mem") else "",
                f"{smp} CPU{'s' if smp != 1 else ''}" if smp else "",
            ),
        )
    )
    uptime = fmt_duration(row["uptime"]) if row.get("uptime") is not None else ""
    return {
        "phase": phase,
        "state": phase + (f" ({detail})" if detail else ""),
        "fw": row.get("firmware") or "",
        "platform": row.get("platform") or "",
        "specs": specs,
        "activity": f"· {uptime}" if uptime else "",
        "viewer": bool(row.get("viewer")),
    }


# -- the Summary --
DISPLAY_NAMES = {"dbus": "D-Bus", "egl-headless": "EGL headless", "none": "Off"}
AUDIO_NAMES = {"dbus": "D-Bus", "none": "Off", "off": "Off"}


def summary(host, row, show):
    """What the Summary shows of a remote VM, from its list row and `show --json` (None: not read
    yet): a dict of the arguments of summary_ui.Summary.update (values, tv, source, layers,
    reason, tags, shown), plus "state" (the State line)."""
    show = show or {}
    link = show.get("link") or ""
    mode = {"mitm": "MITM", "direct": "Direct"}.get(show.get("mode") or "", "")
    smp = row.get("smp") or show.get("smp") or ""
    gpu = show.get("gpu") or row.get("gpu") or {}
    address = row.get("address") or show.get("address") or ""
    lan = row.get("lan_address") or ""
    display = row.get("display") or show.get("display") or ""
    audio = show.get("audio") or ""
    detail = row.get("detail") or ""
    values = {
        "smp": str(smp),
        "mem": fmt_mem(int(row["mem"])) if row.get("mem") else "",
        "gpu": "On" if isinstance(gpu, dict) and gpu.get("enabled") else "Off",
        "display": DISPLAY_NAMES.get(display, display),
        "audio": AUDIO_NAMES.get(audio, audio),
        "free_page_reporting": "On" if show.get("free_page_reporting") == "on" else "Off",
        "mac": show.get("mac") or "",
        "serial": show.get("serial") or "",
        "address": address,
        "lan_address": lan,
        "network": "Off" if link == "off" else " · ".join(filter(None, (link.upper(), mode))),
        "fw": row.get("firmware") or "",
    }
    shown = {
        "address": bool(address) and link != "lan",
        "lan_address": bool(lan),
        "listen": False,
        "audio": bool(audio),
        "free_page_reporting": False,
        "mitm_flows": False,
        "mitm_flow_bytes": False,
        "restarts": False,
        "model_key": False,
    }
    state = (row.get("state") or "Off") + (f" ({detail})" if detail else "")
    return {
        "values": values,
        "tv": " · ".join(
            filter(None, (row.get("platform") or "", fw_label(row.get("firmware") or "")))
        ),
        "source": f"{state} on {host}",
        "layers": row.get("layers") or show.get("layers") or [],
        "reason": row.get("reason") or None,
        "tags": row.get("tags") or show.get("tags") or [],
        "shown": shown,
        "state": state,
    }


# -- actions --
def action_args(verb, key, *extra):
    """The CLI's arguments for an action of a remote VM (key: HOST/NAME): the verb first, then
    the VM, then what it takes (the CLI's own order: the verb before the VM)."""
    return [*verb.split(), key, *extra]


SETTINGS_KEYS = (
    ("smp", "CPUs"),
    ("mem", "Memory (MiB)"),
    ("display", "Display (dbus, egl-headless, none)"),
    ("audio", "Audio (dbus, none)"),
    ("link", "Network link (nat, lan, off)"),
    ("mode", "Network mode (mitm, direct)"),
    ("tags", "Tags (comma-separated)"),
)


def settings_text(config):
    """{key: text} of SETTINGS_KEYS in `config show --json` (null: empty; a list: comma-separated)."""
    out = {}
    for key, _title in SETTINGS_KEYS:
        value = (config or {}).get(key)
        out[key] = (
            ", ".join(map(str, value))
            if isinstance(value, list)
            else ""
            if value is None
            else str(value)
        )
    return out


def settings_commands(key, before, after):
    """The CLI argument lists that take a remote VM's settings from `before` to `after` (both
    {key: text}): one `config set` for what changed to a value, one `config unset` for what was
    emptied; none if nothing changed."""
    sets, unsets = [], []
    for k, _title in SETTINGS_KEYS:
        new = after.get(k, "").strip()
        if new == before.get(k, "").strip():
            continue
        if k == "tags":
            new = ",".join(t.strip() for t in new.split(",") if t.strip())
        (sets.append(f"{k}={new}") if new else unsets.append(k))
    cmds = []
    if sets:
        cmds.append(["config", "set", key, *sets])
    if unsets:
        cmds.append(["config", "unset", key, *unsets])
    return cmds
