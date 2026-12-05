# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media plugin files of a target: the stock LG ones its firmware ships (tests/regress/tv-expect's
[media_files], written by tests/regress/tv-expect-gen.py) against the stand-ins its soc layer
installs (guest/layers/soc/<chip>/meson.build's gst_plugin_dir and gst_elements, the sets of
guest/layers/soc/src/video/meson.build).

A stock media plugin file with no stand-in of ours at the same path runs LG's hardware element on
the emulator, where it fails (W18H's libgstaudiodec_new-1.0.so before our elements took it), and so
does a gstcool.conf rank that puts a stock element above ours. gaps() lists both, statically, for
the unit tests; judge() reads the guest's facts (tests/regress/guest.sh checklist: the file at each
stock path against the soc layer's, gst-inspect-1.0 of the elements gstcool.conf picks) for the
checklist's media item.

The soc layer's plugin files come from its meson files without running Meson: the chip's table and
its bases' (scripts/regress soc_tables' chain) are read as the Python their few statements are
(assignments, if/elif/else), with the firmware's answers (guest/targets/facts/<target>.txt: fw_path),
the release order (webos_reached) and the chip's name (soc), as the guest build has them. A branch
that sets gst_plugin_dir or gst_elements under a condition this cannot decide is an error, never a
guess.
"""

import ast
import os
import sys

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar.firmware import facts as fwfacts  # noqa: E402
from beanjar.firmware import targets  # noqa: E402

SOC_DIR = os.path.join(TOP, "guest", "layers", "soc")
VIDEO_MESON = os.path.join(SOC_DIR, "src", "video", "meson.build")
WATCHED = ("gst_plugin_dir", "gst_elements", "gst_stock")
# Stock media plugin files an element set leaves in place on purpose, and why GStreamer cannot pick
# them (guest/layers/soc/src/video/meson.build says the same at the set): {set: {file name: why}}
KEPT_STOCK = {
    "mstar-lm15u": {
        "libgstmasink.so": "W15U's stock libgstmasink.so fails to load: it imports "
        "msil_audio_ErrorString, which no W15U library defines",
    },
    "mtk-mtka5lr": {
        "libgstmtkaudiodecodebin.so": "W15L's mtkaudiodecodebin has no hardware of its own: it "
        "autoplugs the omxmtk* audio decoders by name, which are ours, and gstcool.conf ranks "
        "nothing of it",
    },
}


class Unknown:
    """A value this reading cannot know (a Meson object, a function it does not model)."""

    def __repr__(self):
        return "Unknown"


UNKNOWN = Unknown()


class MesonError(ValueError):
    pass


def meson_to_python(text):
    """Meson statements as Python source: if/elif/else/endif blocks indented, foreach as for; the
    expressions (strings, lists, dicts, +, /, subscripts, calls, in, and, or, not) are Python's."""
    out, depth, indent, empty = [], 0, 0, []
    for line in text.splitlines():
        code = _strip_comment(line)
        stripped = code.strip()
        if depth == 0 and stripped:
            word = stripped.split()[0]
            if word in ("endif", "endforeach"):
                if empty and empty[-1]:
                    out.append("    " * indent + "pass")
                indent -= 1
                empty.pop()
                continue
            if word in ("elif", "else"):
                if empty[-1]:
                    out.append("    " * indent + "pass")
                empty[-1] = True
                out.append("    " * (indent - 1) + stripped + ":")
                continue
            if word == "if":
                if empty:
                    empty[-1] = False
                out.append("    " * indent + stripped + ":")
                indent += 1
                empty.append(True)
                continue
            if word == "foreach":
                if empty:
                    empty[-1] = False
                head, _, seq = stripped[len("foreach") :].rpartition(":")
                out.append("    " * indent + f"for {head.strip()} in {seq.strip()}:")
                indent += 1
                empty.append(True)
                continue
            if empty:
                empty[-1] = False
            out.append("    " * indent + stripped)
        elif stripped:
            out.append(stripped)
        depth += _bracket_delta(code)
    return "\n".join(out) + "\n"


def _strip_comment(line):
    """The line without a # comment outside a string."""
    quote = False
    for i, c in enumerate(line):
        if c == "'":
            quote = not quote
        elif c == "#" and not quote:
            return line[:i]
    return line


def _bracket_delta(code):
    d, quote = 0, False
    for c in code:
        if c == "'":
            quote = not quote
        elif not quote:
            d += (c in "([{") - (c in ")]}")
    return d


class Reader:
    """Evaluates the Python of meson_to_python into env: the values it can know, UNKNOWN for the
    rest."""

    def __init__(self, env, where):
        self.env, self.where = env, where

    def run(self, source):
        for stmt in ast.parse(source).body:
            self.stmt(stmt)

    def stmt(self, s):
        if isinstance(s, ast.Assign):
            for t in s.targets:
                if isinstance(t, ast.Name):
                    self.env[t.id] = self.expr(s.value)
        elif isinstance(s, ast.AugAssign) and isinstance(s.target, ast.Name):
            self.env[s.target.id] = self.add(self.env.get(s.target.id, UNKNOWN), self.expr(s.value))
        elif isinstance(s, ast.If):
            cond = self.expr(s.test)
            if cond is UNKNOWN:
                if self.sets_watched(s):
                    raise MesonError(
                        f"{self.where}: cannot decide `{ast.unparse(s.test)}`, which chooses "
                        + "/".join(WATCHED)
                    )
                return
            for b in s.body if cond else s.orelse:
                self.stmt(b)
        elif isinstance(s, (ast.For, ast.While)):
            if self.sets_watched(s):
                raise MesonError(f"{self.where}: a loop sets " + "/".join(WATCHED))
        # an expression statement (a call: message(), subdir()) changes nothing read here

    @staticmethod
    def sets_watched(node):
        return any(
            isinstance(n, ast.Name) and n.id in WATCHED and isinstance(n.ctx, ast.Store)
            for n in ast.walk(node)
        )

    def add(self, a, b):
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        if isinstance(a, dict) and isinstance(b, dict):
            return {**a, **b}
        if isinstance(a, list):
            return a + (b if isinstance(b, list) else [b])
        if isinstance(a, str) and isinstance(b, str):
            return a + b
        if isinstance(a, int) and isinstance(b, int):
            return a + b
        return UNKNOWN

    def expr(self, e):
        if isinstance(e, ast.Constant):
            return e.value
        if isinstance(e, ast.Name):
            return {"true": True, "false": False}.get(e.id, self.env.get(e.id, UNKNOWN))
        if isinstance(e, ast.List):
            return [self.expr(x) for x in e.elts]
        if isinstance(e, ast.Dict):
            return {self.expr(k): self.expr(v) for k, v in zip(e.keys, e.values)}
        if isinstance(e, ast.BinOp):
            a, b = self.expr(e.left), self.expr(e.right)
            if isinstance(e.op, ast.Add):
                return self.add(a, b)
            if isinstance(e.op, ast.Div) and isinstance(a, str) and isinstance(b, str):
                return a.rstrip("/") + "/" + b.lstrip("/") if a else b
            return UNKNOWN
        if isinstance(e, ast.Subscript):
            v, k = self.expr(e.value), self.expr(e.slice)
            try:
                return v[k] if v is not UNKNOWN and k is not UNKNOWN else UNKNOWN
            except (KeyError, IndexError, TypeError):
                return UNKNOWN
        if isinstance(e, ast.BoolOp):
            vals = [self.expr(x) for x in e.values]
            if isinstance(e.op, ast.And):
                if any(v is not UNKNOWN and not v for v in vals):
                    return False
                return UNKNOWN if UNKNOWN in vals else True
            if any(v is not UNKNOWN and v for v in vals):
                return True
            return UNKNOWN if UNKNOWN in vals else False
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            v = self.expr(e.operand)
            return UNKNOWN if v is UNKNOWN else not v
        if isinstance(e, ast.Compare) and len(e.ops) == 1:
            a, b = self.expr(e.left), self.expr(e.comparators[0])
            if a is UNKNOWN or b is UNKNOWN:
                return UNKNOWN
            op = e.ops[0]
            try:
                if isinstance(op, ast.In):
                    return a in b
                if isinstance(op, ast.NotIn):
                    return a not in b
            except TypeError:
                return UNKNOWN
            if isinstance(op, ast.Eq):
                return a == b
            if isinstance(op, ast.NotEq):
                return a != b
            return UNKNOWN
        if isinstance(e, ast.Call):
            args = [self.expr(a) for a in e.args]
            if isinstance(e.func, ast.Name) and e.func.id == "get_variable":
                name = args[0]
                if name in self.env:
                    return self.env[name]
                return args[1] if len(args) > 1 else UNKNOWN
            if isinstance(e.func, ast.Attribute) and e.func.attr == "get":
                d = self.expr(e.func.value)
                if isinstance(d, dict) and args and args[0] is not UNKNOWN:
                    if args[0] in d:
                        return d[args[0]]
                    if isinstance(d, Answers):
                        return UNKNOWN  # a question the facts do not answer
                    return args[1] if len(args) > 1 else UNKNOWN
            return UNKNOWN
        if isinstance(e, ast.IfExp):
            c = self.expr(e.test)
            return UNKNOWN if c is UNKNOWN else self.expr(e.body if c else e.orelse)
        return UNKNOWN


class Answers(dict):
    """The firmware's answers to path questions (fw_path); a question not among them is UNKNOWN."""


def chip_chain(chip):
    """The chip's soc directories, its base's first (a 'base' file names the base)."""
    chain = []
    while chip:
        d = os.path.join(SOC_DIR, chip)
        if not os.path.isfile(os.path.join(d, "meson.build")):
            return []
        chain.insert(0, chip)
        try:
            with open(os.path.join(d, "base")) as f:
                chip = f.read().strip()
        except FileNotFoundError:
            chip = None
    return chain


def element_sets():
    """{set name: {plugin name: sources}} and the reader's env of guest/layers/soc/src/video/
    meson.build, up to the line that picks the chip's set."""
    with open(VIDEO_MESON) as f:
        text = f.read()
    head = text.split("\ngst_set = gst_set[get_variable(", 1)[0]
    env = {}
    Reader(env, VIDEO_MESON).run(meson_to_python(head))
    return env


def _chip_env(target):
    """(the env of the target's chip meson files as read here, the firmware's answers); None for a
    target with no soc layer."""
    chip, release = targets.by_name(target)[:2]
    chain = chip_chain(chip)
    if not chain:
        return None
    path = fwfacts.facts_path(TOP, target)
    answers = Answers()
    if os.path.isfile(path):
        with open(path) as f:
            answers.update(fwfacts.parse(f.read(), path)["path"])
    order = list(targets.WEBOS_ORDER)
    reached = order[: order.index(release) + 1] if release in order else [release]
    env = {"fw_path": answers, "webos_reached": reached, "soc": chip, "webos": release}
    for c in chain:
        where = os.path.join("guest", "layers", "soc", c, "meson.build")
        with open(os.path.join(TOP, where)) as f:
            Reader(env, where).run(meson_to_python(f.read()))
    return env, answers


def layer_plugins(target):
    """(gst_plugin_dir, [plugin file path], gst_elements) the target's soc layer installs: '' and
    [] for a chip with no media elements (or no soc layer)."""
    chip = targets.by_name(target)[0]
    got = _chip_env(target)
    if not got:
        return "", [], None
    env, answers = got
    chain = chip_chain(chip)
    pdir = env.get("gst_plugin_dir", UNKNOWN)
    if pdir is UNKNOWN:
        raise MesonError(f"{target}: no gst_plugin_dir in guest/layers/soc/{'|'.join(chain)}")
    if pdir == "":
        return "", [], None
    sets = element_sets()
    name = env.get("gst_elements", "vdecsink")
    gst_set = sets["gst_set"].get(name)
    if not isinstance(gst_set, dict):
        raise MesonError(f"{target}: gst_elements {name!r} is not a set of {VIDEO_MESON}")
    files = [f"{pdir}/lib{p}.so" for p in gst_set["plugins"]]
    # K8's rvscale (video/meson.build): Realtek's set, where the firmware has the stock plugin
    rv = f"{pdir}/libgstrvscale.so"
    if gst_set["plugins"] == sets.get("rtk_plugins") and answers.get(rv, False):
        files.append(rv)
    return pdir, sorted(files), name


def stock_tables(target):
    """(gst_stock, [(plugin name, stock plugin file path)]) of the target: the stock tables its
    media stand-ins are built from (guest/layers/soc/src/video/stock/<gst_stock>/<plugin>.h, the
    set's "stock" plugins); ('', []) where its set takes none."""
    pdir, _, name = layer_plugins(target)
    if not pdir:
        return "", []
    plugins = element_sets()["gst_set"][name].get("stock", [])
    if not plugins:
        return "", []
    variant = _chip_env(target)[0].get("gst_stock", UNKNOWN)
    if not isinstance(variant, str) or not variant:
        raise MesonError(f"{target}: element set {name} takes stock tables but no gst_stock is set")
    return variant, [(p, f"{pdir}/lib{p}.so") for p in plugins]


# --- the comparison ---


def expect_of(target):
    """The target's [media_files] (tests/regress/tv-expect), {} where it has none."""
    import tvsuite

    return tvsuite.load_expect(target).get("media_files") or {}


def without_kept(target, table):
    """The table with the stock files the target's element set leaves in place on purpose
    (KEPT_STOCK) taken out, for the guest check, which then judges only the files that must be ours."""
    kept = KEPT_STOCK.get(layer_plugins(target)[2], {})
    if not kept:
        return table
    stock = [f for f in table.get("stock") or () if f["path"].rsplit("/", 1)[-1] not in kept]
    return {**table, "stock": stock}


def gaps(target, table=None):
    """[(kind, path, message)]: every stock media plugin file of the target with no stand-in of ours
    at the same path (kind "file"), and every element gstcool.conf ranks above 0 or makes the default
    sink from such a file, which then runs instead of ours (kind "rank"). Each message names the
    target and the file."""
    table = expect_of(target) if table is None else table
    pdir, ours, name = layer_plugins(target)
    where = (
        f"guest/layers/soc/{targets.by_name(target)[0]}: gst_elements {name!r} in {pdir}"
        if pdir
        else f"guest/layers/soc/{targets.by_name(target)[0]}: gst_plugin_dir '' (no media elements)"
    )
    out = []
    for f in table.get("stock") or ():
        path = f["path"]
        if path in ours or path.rsplit("/", 1)[-1] in KEPT_STOCK.get(name, {}):
            continue
        out.append(("file", path, f"{target}: stock {path} has no stand-in ({where})"))
        for e, rank in sorted((f.get("ranks") or {}).items()):
            if rank > 0:
                out.append(
                    (
                        "rank",
                        path,
                        f"{target}: gstcool.conf ranks {e} {rank}, an element of stock {path}",
                    )
                )
        for e in f.get("sinks") or ():
            out.append(
                (
                    "rank",
                    path,
                    f"{target}: gstcool.conf's default sink {e} is an element of stock {path}",
                )
            )
    return out


# --- the guest's facts (tests/regress/guest.sh checklist) ---


def guest_args(table):
    """(FILES, PICKS) of guest.sh checklist: the stock paths and the picks, comma-joined, - for none."""
    files = ",".join(f["path"] for f in table.get("stock") or ()) or "-"
    picks = ",".join(f"{k}={v}" for k, v in sorted((table.get("picks") or {}).items())) or "-"
    return files, picks


def judge(facts, table, claimed):
    """(status, reason) of the checklist's media item from the guest's facts ({name: [values]}:
    media_file=PATH ours|stock|absent, media_pick=KIND ELEMENT FILE RANK..., media_inspect=none):
    every stock media plugin path is the soc layer's file, and every picked element resolves to one
    of those. A miss is a FAIL where the target claims a media API (claimed), else a WARN; a pick that
    resolves to a file outside the list, or to none, is a WARN."""
    stock = [f["path"] for f in table.get("stock") or ()]
    picks = table.get("picks") or {}
    if not stock and not picks:
        return "PASS", "no stock media plugin files"
    seen = {}
    for v in facts.get("media_file", []):
        path, _, st = v.rpartition(" ")
        seen[path] = st
    bad, warn, good = [], [], []
    for p in stock:
        st = seen.get(p)
        if st == "ours":
            good.append(p.rsplit("/", 1)[-1])
        elif st == "stock":
            bad.append(f"{p} is stock")
        elif st == "absent":
            warn.append(f"no {p} in the guest")
        else:
            bad.append(f"no word on {p}")
    if picks:
        if facts.get("media_inspect"):
            warn.append("no gst-inspect-1.0 in the firmware: picks not resolved")
        resolved = {}
        for v in facts.get("media_pick", []):
            w = v.split(" ", 3)
            if len(w) >= 3:
                resolved[w[0]] = (w[1], w[2].lstrip("/"), w[3] if len(w) > 3 else "")
        for kind, element in sorted(picks.items()):
            if facts.get("media_inspect"):
                break
            got = resolved.get(kind)
            if not got or got[1] == "none":
                warn.append(f"{kind} {element} resolves to no plugin")
            elif got[1] in stock and seen.get(got[1]) == "ours":
                good.append(f"{kind} {element}")
            elif got[1] in stock:
                bad.append(f"{kind} {element} is stock {got[1]}")
            else:
                warn.append(
                    f"{kind} {element} resolves to {got[1]}, not a media file we stand in for"
                )
    miss = "FAIL" if claimed else "WARN"
    if bad:
        return miss, "; ".join(bad + warn) + ("" if claimed else " (no media API claimed)")
    if warn:
        return "WARN", "; ".join(warn)
    return "PASS", "ours: " + ", ".join(good)
