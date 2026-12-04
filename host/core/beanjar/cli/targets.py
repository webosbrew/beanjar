# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The firmware targets this tree knows (guest/targets), and the state of each capability on each:
target list, target show."""

from ..base import Error
from .common import emit, table

# the narrow list's cell for each state (LEGEND says them in words, targets.STATE_TEXT)
CELL = {"works": "works", "unimplemented": "missing", "unsupported": "-", "unknown": "?"}
# the best state first: a group's cell where none of it works
RANK = ("works", "unimplemented", "unknown", "unsupported")


def legend():
    from ..firmware import targets

    return "; ".join(f"{CELL[s]}: {targets.STATE_TEXT[s]}" for s in targets.STATES)


def state_json(c):
    """A CapState as --json has it: state, and its reason, evidence or version where it has one."""
    return {
        "state": c.state,
        **{
            k: v
            for k, v in (("reason", c.reason), ("evidence", c.evidence), ("version", c.version))
            if v
        },
    }


def boards(target):
    """[{"model", "broadcast", "default", "firmware", "hardware", "presents"}]: the boards a VM of the
    target may boot (one per broadcast standard of Soc.broadcast_boards, else its one board, then
    each retail model's of Soc.model_boards), each with its retail model's hardware facts
    (targets.hardware) and what a VM on it presents (capability.presented)."""
    from .. import paths
    from ..firmware import capability, targets

    s = targets.soc(target)
    rows = [(b, None, path == s.board_cmdline, ()) for b, path in s.broadcast_boards] or [
        (None, None, True, ())
    ]
    rows += [(e.broadcast, e.model, False, e.firmware) for e in s.model_boards]
    out = []
    for broadcast, chosen, default, firmware in rows:
        model = targets.board_retail_model(paths.TREE, target, broadcast, chosen)
        hardware = {}
        for fact in targets.MODEL_FACTS:
            has, source = targets.hardware(model, fact)
            hardware[fact] = {"has": has, **({"source": source} if source else {})}
        out.append(
            {
                "model": model,
                "broadcast": broadcast,
                "default": default,
                "firmware": list(firmware),
                "hardware": hardware,
                "presents": [
                    k
                    for k in capability.PRESENTABLE
                    if k in capability.presented(target, model, broadcast)
                ],
            }
        )
    return out


def describe(target):
    """{"name", "chip", "release", "models", "tested", "bring_up", "boot": "never", "bring-up" or
    "passes", "bring_up_models" (those of its models in bring-up), "gles_version" (the chip's,
    targets.gles), "capabilities": {key: {"state", and its "reason", "evidence" or "version"}} with
    every key of targets.CAPABILITY_KEYS, "boards" (boards)} of a target: the stable --json form."""
    from ..firmware import targets

    boot, up_models = targets.boot_state(target)
    return {
        "name": targets.name(target),
        "chip": target[0],
        "release": target[1],
        "models": list(targets.TARGETS[target].models),
        "tested": targets.tested(target),
        "bring_up": targets.in_bring_up(target),
        "boot": boot,
        "bring_up_models": list(up_models),
        "gles_version": targets.gles(target),
        "capabilities": {k: state_json(c) for k, c in targets.capability_states(target).items()},
        "boards": boards(target),
    }


def group_cell(d, group):
    """The list's cell of a group of keys (tuner, media, capture): the names of those that work,
    else the best state's cell."""
    caps = {k: c for k, c in d["capabilities"].items() if k.startswith(group + ".")}
    works = [k.split(".", 1)[1] for k, c in caps.items() if c["state"] == "works"]
    if works:
        return ",".join(works)
    return CELL[min((c["state"] for c in caps.values()), key=RANK.index)]


def gles_cell(d):
    """GLES's cell: "works 3.2", else the state's cell and the chip's version: "? (3.2)"."""
    c = d["capabilities"]["gles"]
    if c["state"] == "works":
        return f"works {c['version']}"
    v = d["gles_version"]
    return CELL[c["state"]] + (f" ({v})" if v else "")


def state_line(key, c):
    """target show's line of a capability: its state in words, then its reason, evidence or version."""
    from ..firmware import targets

    text = targets.STATE_TEXT[c["state"]]
    more = (
        c.get("reason")
        or c.get("evidence")
        or (f"OpenGL ES {c['version']}" if "version" in c else "")
    )
    return f"{key}: {text}" + (f": {more}" if more else "")


def board_line(b):
    """target show's line of a board: its model, standard, the model's facts, what a VM presents."""
    head = (
        (b["model"] or "unknown model")
        + " ("
        + ", ".join(
            [w for w in (b["broadcast"], "default" if b["default"] else None) if w]
            + ([f"firmware {' '.join(b['firmware'])}"] if b["firmware"] else [])
        )
        + ")"
    )
    facts = ", ".join(
        f"{k} {v['has']}" + (f" ({v['source']})" if v.get("source") else "")
        for k, v in b["hardware"].items()
    )
    return f"  {head.replace(' ()', '')}: {facts}; presents {', '.join(b['presents']) or 'nothing'}"


def boot_text(d):
    """The words for a target's boot state: never booted, in bring-up (naming the models when only
    some are), passes."""
    if d["boot"] == "never":
        return "never booted"
    if d["boot"] == "passes":
        return "passes"
    some = len(d["bring_up_models"]) < len(d["models"])
    return f"in bring-up ({', '.join(d['bring_up_models'])})" if some else "in bring-up"


def release_key(row):
    """webOS releases in LG's order (targets.WEBOS_ORDER), then the other families, then name."""
    from ..firmware import targets

    order = targets.WEBOS_ORDER
    rank = order.index(row["release"]) if row["release"] in order else len(order)
    return (rank, row["name"])


# --sort WORD -> (what it orders by, the sort key of a described target); add a key here and
# --sort accepts it, with its help line
SORTS = {
    "name": ("name", lambda row: row["name"]),
    "release": (
        "webOS release in release order, then name; other families (netcast, simplesmart, "
        "testguest) after the webOS releases, by name",
        release_key,
    ),
}


def cmd_target_list(lib, a):
    from ..firmware import targets

    rows = sorted(
        (
            describe(t)
            for t in targets.all_targets()
            if a.include_non_webos or targets.platform(t) == "webOS"
        ),
        key=SORTS[a.sort][1],
    )
    if a.reverse:
        rows.reverse()
    if a.json:
        return emit(a, rows)
    return emit(
        a,
        rows,
        table(
            rows,
            [
                ("NAME", lambda r: r["name"], False),
                ("BOOT", boot_text, False),
                ("TUNER", lambda r: group_cell(r, "tuner"), False),
                ("CEC", lambda r: CELL[r["capabilities"]["soundbar.cec"]["state"]], False),
                ("EARC", lambda r: CELL[r["capabilities"]["soundbar.earc"]["state"]], False),
                ("MIC", lambda r: CELL[r["capabilities"]["mic"]["state"]], False),
                ("GLES", gles_cell, False),
                ("MEDIA", lambda r: group_cell(r, "media"), False),
                ("CAPTURE", lambda r: group_cell(r, "capture"), False),
            ],
        )
        + "\n\n"
        + legend(),
    )


def cmd_target_show(lib, a):
    from ..firmware import targets

    target = targets.by_name(a.name)
    if target is None:
        raise Error(f"no target named {a.name} (beanjar target list)")
    d = describe(target)
    lines = [
        f"name: {d['name']}",
        f"models: {', '.join(d['models'])}",
        f"boot: {boot_text(d)}",
    ]
    lines += [state_line(k, c) for k, c in d["capabilities"].items()]
    lines.append("boards:")
    lines += [board_line(b) for b in d["boards"]]
    return emit(a, d, "\n".join(lines))


def register(cli):
    command, group = cli.command, cli.group
    g = group(
        "target",
        "the firmware targets (<chip>-<release>) and the state of each capability on each: works "
        "(a regress run saw it work), unimplemented (the firmware has it, beanjar's stand-in is "
        "missing), unsupported (nothing in the firmware can do it) or unknown (not checked yet)",
        dest="verb",
    )
    s = command(
        g,
        "list",
        "list the targets with whether each boots (never booted, in bring-up, passes) and its "
        "capabilities: the tuner standards, sound bar buses, microphone, OpenGL ES, histogram and "
        "media APIs (the legend under the table says the cells)",
        cmd_target_list,
    )
    s.add_argument(
        "--sort",
        metavar="WORD",
        choices=list(SORTS),
        default="name",
        help="order the targets by WORD (default name): "
        + "; ".join(f"{k}: {v[0]}" for k, v in SORTS.items()),
    )
    s.add_argument("--reverse", action="store_true", help="reverse the order")
    s.add_argument(
        "--include-non-webos",
        action="store_true",
        help="also list the targets whose firmware is not webOS (NetCast, SimpleSmart, the test "
        "guest); left out by default",
    )
    s.set_defaults(library_needed=False)
    s = command(
        g,
        "show",
        "show one target: its models, boot state, each capability's state with its reason or "
        "evidence, and its boards: each retail model's hardware and what a VM on it presents",
        cmd_target_show,
    )
    s.add_argument("name", metavar="NAME", help="the target, <chip>-<release> (target list)")
    s.set_defaults(library_needed=False)
