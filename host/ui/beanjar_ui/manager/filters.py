# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the manager's VM list shows under its search and filters, worked out without GTK.

A Filter is the search text plus two choices, the machine (all, this one, or a registered host)
and the state (all, running, off); they combine with AND. The functions take the list's entries
(gui.VMItem, or anything with host, kind, name, fw, platform and phase): an entry of kind "vm" is
a VM, one of kind "note" is a host's line (why it has no rows). The window applies visible() to
each row as a Gtk.ListBox filter, so a section whose VMs are all filtered out loses its header
too, and counts() says "N of M VMs" and whether anything is left."""

from dataclasses import dataclass

from .hosts import fw_label

ALL = "all"  # the machine and state choices that filter nothing
LOCAL = "local"  # the machine choice for this machine's VMs
RUNNING = "running"  # the state choice for a VM that is not off (running, starting, stopping)
OFF = "off"
STATES = ((ALL, "All"), (RUNNING, "Running"), (OFF, "Off"))
OFF_PHASE = "Off"  # core's state of a VM that is off (base.OFF)
ERROR_PHASE = "Error"  # a host that did not answer (a note), or a VM whose vm.toml does not read


def matches_search(query, name, fw, platform):
    """Whether a VM's name, firmware label ("<platform> <version>", or the directory's name) or platform
    text ("webOS 23") contains every word of query, ignoring case; an empty query matches."""
    words = query.casefold().split()
    if not words:
        return True
    name = name.rpartition("/")[2]  # HOST/NAME: the host is the Machine filter's
    text = " ".join((name, fw_label(fw), platform)).casefold()
    return all(w in text for w in words)


def state_matches(state, phase):
    """Whether a VM in core's state phase passes the State choice."""
    if state == RUNNING:
        return phase not in (OFF_PHASE, ERROR_PHASE)  # a VM whose vm.toml does not read is neither
    if state == OFF:
        return phase == OFF_PHASE
    return True


def machine_matches(machine, host):
    """Whether a VM of host ("" is this machine) passes the Machine choice."""
    if machine == ALL:
        return True
    return host == "" if machine == LOCAL else host == machine


@dataclass
class Filter:
    query: str = ""
    machine: str = ALL
    state: str = ALL

    @property
    def narrowed(self):
        """Whether a choice (not the search text) is set: what the filter button shows."""
        return self.machine != ALL or self.state != ALL

    @property
    def active(self):
        return self.narrowed or bool(self.query.strip())

    def clear(self):
        self.query, self.machine, self.state = "", ALL, ALL

    def reset_machine_if_gone(self, hosts):
        """The Machine choice goes back to All when it names a host that is not registered now."""
        if self.machine not in (ALL, LOCAL) and self.machine not in hosts:
            self.machine = ALL
            return True
        return False


def visible(f, entry):
    """Whether the list shows entry under filter f. A VM must pass all three. A host's note
    follows the Machine choice; a note that is not a warning ("Asking…", "No VMs") also needs
    the search and the State choice to be off, since it stands for rows that are not there."""
    if not machine_matches(f.machine, entry.host):
        return False
    if entry.kind == "note":
        return entry.phase == ERROR_PHASE or not (f.query.strip() or f.state != ALL)
    return state_matches(f.state, entry.phase) and matches_search(
        f.query, entry.name, entry.fw, entry.platform
    )


def counts(f, entries):
    """(shown, total) VMs, notes not counted."""
    vms = [e for e in entries if e.kind == "vm"]
    return sum(1 for e in vms if visible(f, e)), len(vms)


def shown_hosts(f, entries):
    """The sections that show something, as the hosts' names ("" is this machine), in order."""
    out = []
    for e in entries:
        if visible(f, e) and e.host not in out:
            out.append(e.host)
    return out
