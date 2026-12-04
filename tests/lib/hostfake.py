# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Another host's beanjar for the tests that replace remote.transport: its `beanjar --version
--json`, this checkout's own (the same build and protocol: no drift, nothing refused), or one with
another protocol. host/core must be importable (sys.path) before this module is."""

import json


def identity(**change):
    """A host's `beanjar --version --json` object: this beanjar's (cli.common.version_info), with
    its guest payload of its own build, change's keys changed (protocol=None: a beanjar that predates the number, without the key)."""
    from beanjar.cli.common import version_info

    info = version_info()
    info = {**info, "guest": {"version": info["version"], "commit": info["commit"]}, **change}
    if info.get("protocol", 0) is None:
        del info["protocol"]
    return info


def version_reply(argv, **change):
    """The transport's (status, stdout, stderr) for the ssh argv when it runs `beanjar --version
    --json`, identity(**change)'s; else None."""
    if argv and argv[-1] == "beanjar --version --json":
        return 0, json.dumps(identity(**change)).encode(), ""
    return None
