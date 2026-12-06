# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media stand-ins' declared formats against each firmware's own stock elements
(tests/regress/media-caps-check.py; docs/dev/guides/testing.md, "The media caps check").

Both sides are read the same way, by the firmware's own GStreamer: capsprobe
(tests/regress/mediacaps/capsprobe.c, an ARM program of the webOS SDK) loads one plugin file under
qemu-arm on the firmware's rootfs, mounted read-only with squashfuse (bsppart beside it, where the
firmware's libraries are), and prints every element factory the file registers, with its rank, long
name, klass and pad templates. The stock file is the rootfs's; ours is the guest build's
(build/guest-<target>) plugin file that the soc layer installs at the same path (mediafiles.py's
layer_plugins). The expected formats are never written by hand: they are what the stock file
registers in that firmware.

compare() lists each difference of one file pair: a factory stock registers and ours does not
(missing), one ours registers and stock does not (extra), and, for a factory both register, its rank,
long name, klass, and each pad template (its presence, and its caps compared with GStreamer's own
Gst.Caps.is_equal: the template's direction, sink or src, is the difference's kind).

A difference is accepted only where tests/regress/media-caps.toml records it (Known): intended ones,
with the reason, and known drift, with the reason and the issue that removes it. An entry that
matches nothing on a target it names that was checked is stale, which fails as well, so the file
follows the code.
"""

import contextlib
import dataclasses
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))

PROBE_SRC = os.path.join(TOP, "tests", "regress", "mediacaps", "capsprobe.c")
KNOWN_FILE = os.path.join(TOP, "tests", "regress", "media-caps.toml")
SDK_GCC = "/opt/arm-webos-linux-gnueabi_sdk-buildroot/bin/arm-webos-linux-gnueabi-gcc"
VIDEO_BUILD = os.path.join("guest", "layers", "soc", "src", "video")
# What a difference is about: the factory sets, a factory's details, a pad template's direction
# (its presence and caps), and a plugin file the firmware's GStreamer cannot load.
WHATS = ("missing", "extra", "rank", "long-name", "klass", "sink", "src", "unreadable")
PROBE_TIMEOUT = 180


@dataclasses.dataclass
class Factory:
    name: str
    rank: int
    long_name: str
    klass: str
    # {(direction, name template): (presence, caps string)}, in the stock order
    templates: dict = dataclasses.field(default_factory=dict)
    # its GType's name, description and author (not compared: for the stock tables of
    # scripts/media-stock-tables)
    gtype: str = ""
    description: str = ""
    author: str = ""


@dataclasses.dataclass
class Probe:
    """What capsprobe read of one plugin file: its factories by name, or the error."""

    plugin: str = ""
    factories: dict = dataclasses.field(default_factory=dict)
    error: str = ""


@dataclasses.dataclass(frozen=True)
class Difference:
    target: str
    element: str  # the factory; the plugin file's name for unreadable
    what: str  # one of WHATS
    detail: str

    def __str__(self):
        return f"{self.target}: {self.element} {self.what}: {self.detail}"


def parse_probe(text):
    """The Probe of capsprobe's output: its P, F, G, T and E lines; other lines (what the
    firmware's libraries print as they load) are left out."""
    p = Probe()
    for line in text.splitlines():
        w = line.split("\t")
        if w[0] == "P" and len(w) >= 2:
            p.plugin = w[1]
        elif w[0] == "F" and len(w) == 5:
            p.factories[w[1]] = Factory(w[1], int(w[2]), w[3], w[4])
        elif w[0] == "G" and len(w) == 5 and w[1] in p.factories:
            f = p.factories[w[1]]
            f.gtype, f.description, f.author = w[2], w[3], w[4]
        elif w[0] == "T" and len(w) == 6 and w[1] in p.factories:
            p.factories[w[1]].templates[(w[2], w[4])] = (w[3], w[5])
        elif w[0] == "E" and len(w) >= 2:
            p.error = "\t".join(w[1:])
    if not p.plugin and not p.error:
        p.error = "no output"
    return p


# --- the caps, with the host's GStreamer ---

_GST = None


def gst():
    """GStreamer of the host (PyGObject), initialised once; None where it is not installed."""
    global _GST
    if _GST is None:
        try:
            import gi

            gi.require_version("Gst", "1.0")
            from gi.repository import Gst

            Gst.init(None)
            _GST = Gst
        except (ImportError, ValueError):
            _GST = False
    return _GST or None


def caps_relation(stock, ours):
    """'' when the two caps strings are equal caps, else what ours is to stock: narrower (stock
    takes everything ours takes, and more), wider, or different; with what one takes that the
    other does not."""
    Gst = gst()
    a, b = Gst.Caps.from_string(stock), Gst.Caps.from_string(ours)
    if a is None or b is None:
        bad = "stock" if a is None else "ours"
        return f"{bad} caps do not parse: stock {stock!r}, ours {ours!r}"
    if a.is_equal(b):
        return ""
    only_stock = a.subtract(b)
    only_ours = b.subtract(a)
    if b.is_subset(a):
        return f"ours narrower: stock also takes {_short(only_stock)}"
    if a.is_subset(b):
        return f"ours wider: ours also takes {_short(only_ours)}"
    return f"different: stock only {_short(only_stock)}; ours only {_short(only_ours)}"


def _short(caps, limit=400):
    return _clip(caps.to_string(), limit)


def _clip(s, limit=400):
    return s if len(s) <= limit else s[:limit] + " ..."


# --- one plugin file pair ---


def compare(target, stock, ours):
    """[Difference] between the stock file's Probe and ours (see the module's text)."""
    out = []

    def diff(element, what, detail):
        out.append(Difference(target, element, what, detail))

    for name in sorted(set(stock.factories) - set(ours.factories)):
        diff(name, "missing", "stock registers it, ours does not")
    for name in sorted(set(ours.factories) - set(stock.factories)):
        diff(name, "extra", "ours registers it, stock does not")
    for name in sorted(set(stock.factories) & set(ours.factories)):
        s, o = stock.factories[name], ours.factories[name]
        if s.rank != o.rank:
            diff(name, "rank", f"stock {s.rank}, ours {o.rank}")
        if s.long_name != o.long_name:
            diff(name, "long-name", f"stock {s.long_name!r}, ours {o.long_name!r}")
        if s.klass != o.klass:
            diff(name, "klass", f"stock {s.klass!r}, ours {o.klass!r}")
        for direction in ("sink", "src"):
            st = {k[1]: v for k, v in s.templates.items() if k[0] == direction}
            ot = {k[1]: v for k, v in o.templates.items() if k[0] == direction}
            words = []
            for t in sorted(set(st) - set(ot)):
                words.append(f"no {direction} template {t!r} (stock {st[t][0]}: {st[t][1]})")
            for t in sorted(set(ot) - set(st)):
                words.append(f"extra {direction} template {t!r} (ours {ot[t][0]}: {ot[t][1]})")
            for t in sorted(set(st) & set(ot)):
                if st[t][0] != ot[t][0]:
                    words.append(f"template {t!r} is {ot[t][0]}, stock's {st[t][0]}")
                rel = caps_relation(st[t][1], ot[t][1])
                if rel:
                    words.append(
                        f"template {t!r} {rel} (stock {_clip(st[t][1])}; ours {_clip(ot[t][1])})"
                    )
            if words:
                diff(name, direction, "; ".join(words))
    return out


# --- the recorded differences (tests/regress/media-caps.toml) ---


@dataclasses.dataclass
class Entry:
    kind: str  # intended | drift
    targets: list
    elements: list
    what: str
    reason: str
    issue: int = 0
    index: int = 0  # its place among the file's entries of its kind, from 1

    def where(self):
        return f"[[{self.kind}]] entry {self.index} ({self.what} of {', '.join(self.elements)})"

    def matches(self, d):
        return (
            d.what == self.what
            and any(fnmatch.fnmatchcase(d.target, t) for t in self.targets)
            and any(fnmatch.fnmatchcase(d.element, e) for e in self.elements)
        )


class KnownError(ValueError):
    pass


def load_known(path=KNOWN_FILE, known_targets=None):
    """[Entry] of the file; KnownError for an entry that is not well formed: an unknown key or
    kind of difference, no reason, a drift entry without its issue, a target pattern that names no
    target of known_targets (when given)."""
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise KnownError(f"{path}: {e}") from None
    out = []
    for kind in data:
        if kind not in ("intended", "drift"):
            raise KnownError(f"{path}: unknown table {kind!r} (intended or drift)")
    for kind in ("intended", "drift"):
        for i, e in enumerate(data.get(kind, []), 1):
            where = f"{path}: [[{kind}]] entry {i}"
            keys = {"targets", "elements", "what", "reason"} | (
                {"issue"} if kind == "drift" else set()
            )
            if set(e) != keys:
                raise KnownError(
                    f"{where}: needs exactly {', '.join(sorted(keys))}; has {', '.join(sorted(e))}"
                )
            if e["what"] not in WHATS:
                raise KnownError(f"{where}: what {e['what']!r} is not one of {', '.join(WHATS)}")
            if not isinstance(e["reason"], str) or not e["reason"].strip():
                raise KnownError(f"{where}: no reason")
            for k in ("targets", "elements"):
                if not e[k] or not all(isinstance(x, str) and x for x in e[k]):
                    raise KnownError(f"{where}: {k} is not a list of names")
            if kind == "drift" and not (isinstance(e["issue"], int) and e["issue"] > 0):
                raise KnownError(f"{where}: issue is not an issue number")
            if known_targets is not None:
                for t in e["targets"]:
                    if not any(fnmatch.fnmatchcase(k, t) for k in known_targets):
                        raise KnownError(f"{where}: target {t!r} names no target")
            out.append(
                Entry(
                    kind,
                    list(e["targets"]),
                    list(e["elements"]),
                    e["what"],
                    e["reason"].strip(),
                    e.get("issue", 0),
                    i,
                )
            )
    return out


def judge(differences, entries, checked):
    """(unrecorded differences, [(difference, entry)] recorded, stale lines) for the targets
    checked: an entry is stale for each target it names that was checked and element of it with
    no difference of its kind there (an element pattern counts once it matched anything)."""
    unrecorded, recorded = [], []
    for d in differences:
        e = next((e for e in entries if e.matches(d)), None)
        if e:
            recorded.append((d, e))
        else:
            unrecorded.append(d)
    stale = []
    for e in entries:
        for t in sorted(checked):
            if not any(fnmatch.fnmatchcase(t, p) for p in e.targets):
                continue
            for el in e.elements:
                if not any(
                    d.target == t and d.what == e.what and fnmatch.fnmatchcase(d.element, el)
                    for d, _ in recorded
                ):
                    stale.append(f"{t}: {el} {e.what}: recorded in {e.where()}, not seen")
    return unrecorded, recorded, stale


def suggest(differences, issue=519):
    """TOML [[drift]] entries for the differences: one per kind and set of targets, its elements
    listed, for a person to give each a reason (or move it to [[intended]])."""
    groups = {}
    by = {}
    for d in differences:
        by.setdefault((d.what, d.element), set()).add(d.target)
    for (what, element), ts in sorted(by.items()):
        groups.setdefault((what, tuple(sorted(ts))), []).append(element)
    out = []
    for (what, ts), elements in sorted(groups.items()):
        sample = next(d for d in differences if d.what == what and d.element == elements[0])
        out.append(
            "[[drift]]\n"
            f"targets = {_toml_list(ts)}\n"
            f"elements = {_toml_list(elements)}\n"
            f'what = "{what}"\n'
            f"issue = {issue}\n"
            f"reason = {json.dumps('TODO: ' + str(sample)[:300])}\n"
        )
    return "\n".join(out)


def _toml_list(xs):
    return "[" + ", ".join(f'"{x}"' for x in xs) + "]"


# --- the firmware and the probe ---


def build_probe(out_dir):
    """capsprobe compiled with the webOS SDK into out_dir (again when the source is newer); its
    path. RuntimeError without the SDK or when it does not compile."""
    out = os.path.join(out_dir, "capsprobe")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(PROBE_SRC):
        return out
    if not os.path.exists(SDK_GCC):
        raise RuntimeError(f"no webOS SDK compiler ({SDK_GCC}) for capsprobe")
    os.makedirs(out_dir, exist_ok=True)
    r = subprocess.run(
        [SDK_GCC, "-O2", "-Wall", "-Wextra", "-o", out + ".tmp", PROBE_SRC, "-ldl"],
        capture_output=True,
        text=True,
    )
    if r.returncode:
        raise RuntimeError(f"capsprobe does not compile:\n{r.stderr}")
    os.replace(out + ".tmp", out)
    return out


def firmware_dir(name):
    """The directory of the firmware called name in the host's firmware collections, or None."""
    from beanjar.runtime import hostconfig

    try:
        dirs = hostconfig.firmware_dirs()
    except ValueError:
        return None
    return next((os.path.join(d, name) for d in dirs if os.path.isdir(os.path.join(d, name))), None)


# The firmware's images beside the rootfs that hold the libraries its media plugins load, and where
# the guest has them: bsppart at /mnt/bsppart (its bsp/ tree mirrors the root's paths), the
# tvservice pak's files at the root's own paths (mnt/lg/tvservice/...)
IMAGES = (("bsppart", "/mnt/bsppart"), ("tvservice", "/"))


def _image(fw_dir, image):
    """(path, offset) of the firmware's image: <image>.pak, super.pak's logical image, or the
    region's <image>-<region>.pak (bsppart-dvb.pak); None without one."""
    import glob

    from beanjar.firmware import facts

    try:
        return facts._image(fw_dir, image)
    except facts.Error:
        pass
    paks = sorted(glob.glob(os.path.join(glob.escape(fw_dir), f"{image}-*.pak")))
    return (paks[0], 0) if paks else None


@contextlib.contextmanager
def mounted(fw_dir):
    """(rootfs directory, {image: directory}) of the firmware for the with block: the rootfs and
    the IMAGES it has, mounted read-only with squashfuse (an epkfs 0.3+ mount's own directories as
    they are), unmounted after."""
    from beanjar.firmware import facts, probe

    with contextlib.ExitStack() as stack:
        root = probe.expanded_image(fw_dir)
        if not root:
            src, offset = facts._image(fw_dir, "rootfs")
            root = stack.enter_context(_squashfuse(src, offset))
        images = {}
        for image, _ in IMAGES:
            d = probe.expanded_image(fw_dir, image)
            if not d:
                found = _image(fw_dir, image)
                if not found:
                    continue
                d = stack.enter_context(_squashfuse(*found))
            images[image] = d
        yield root, images


@contextlib.contextmanager
def _squashfuse(src, offset):
    mnt = tempfile.mkdtemp(prefix="beanjar-mediacaps-")
    try:
        r = subprocess.run(
            ["squashfuse", "-o", f"ro,offset={offset}", src, mnt], capture_output=True, text=True
        )
        if r.returncode:
            raise RuntimeError(f"{src}: squashfuse cannot mount it: {r.stderr.strip()}")
        try:
            yield mnt
        finally:
            subprocess.run(["fusermount3", "-u", mnt], check=False)
    finally:
        with contextlib.suppress(OSError):
            os.rmdir(mnt)


def library_path(root, images):
    """LD_LIBRARY_PATH for the firmware's libraries: each directory of the rootfs's ld.so.conf (and
    its includes), as the guest path, which qemu-arm's -L finds in the rootfs, and where an image of
    IMAGES has it: bsppart's own (under /mnt/bsppart) and its bsp/ tree's copy of a root path, the
    tvservice pak's files at their root paths."""
    import glob

    dirs = []

    def read(path, depth=0):
        try:
            with open(path, errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return
        for line in lines:
            line = line.split("#", 1)[0].strip()
            if line.startswith("include ") and depth < 4:
                pattern = line.split(None, 1)[1]
                if not pattern.startswith("/"):
                    pattern = "/etc/" + pattern
                for inc in sorted(glob.glob(os.path.join(root, pattern.lstrip("/")))):
                    read(inc, depth + 1)
            elif line.startswith("/"):
                dirs.append(line.rstrip("/"))

    read(os.path.join(root, "etc", "ld.so.conf"))
    out = []
    bsp, tvservice = images.get("bsppart"), images.get("tvservice")
    for d in dirs + ["/lib", "/usr/lib"]:
        rel = d.lstrip("/")
        if d == "/mnt/bsppart" or d.startswith("/mnt/bsppart/"):
            if bsp:
                out.append(os.path.join(bsp, d[len("/mnt/bsppart") :].lstrip("/")))
            continue
        out.append(d)
        for host in (
            os.path.join(bsp, "bsp", rel) if bsp else None,
            os.path.join(tvservice, rel) if tvservice else None,
        ):
            if host and os.path.isdir(host):
                out.append(host)
    return ":".join(dict.fromkeys(out))


def omx_conf(root, home):
    """A directory with the firmware's gstomx.conf for GST_OMX_CONFIG_DIR, its core-name pointed at
    the firmware's GStreamer library, which loads with no side effect (the stock gst-omx of MStar's
    LM21 releases registers nothing when a section's core is not there); None without one."""
    src = os.path.join(root, "etc", "xdg", "gstomx.conf")
    if not os.path.isfile(src):
        return None
    with open(src, errors="surrogateescape") as f:
        text = f.read()
    import re

    # a host path: gst-omx checks that the core exists with a call qemu-arm's -L does not redirect
    core = os.path.join(root, "usr", "lib", "libgstreamer-1.0.so.0")
    text = re.sub(r"(?m)^core-name=.*$", lambda _: f"core-name={core}", text)
    d = os.path.join(home, "xdg")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "gstomx.conf"), "w", errors="surrogateescape") as f:
        f.write(text)
    return d


def run_probe(probe_bin, root, libs, plugin, timeout=PROBE_TIMEOUT):
    """The Probe of plugin (a host path) read by the firmware's GStreamer of root under qemu-arm,
    with nothing else on its plugin paths and a registry of its own."""
    with tempfile.TemporaryDirectory(prefix="beanjar-mediacaps-") as home:
        env = {
            "HOME": home,
            "GST_OMX_CONFIG_DIR": omx_conf(root, home) or os.path.join(home, "none"),
            "PATH": "/usr/bin:/bin",
            "LD_LIBRARY_PATH": libs,
            "GST_REGISTRY_1_0": os.path.join(home, "registry.bin"),
            "GST_REGISTRY_FORK": "no",
            "GST_PLUGIN_PATH_1_0": "",
            "GST_PLUGIN_SYSTEM_PATH_1_0": "",
            "GST_PLUGIN_SCANNER_1_0": "/nonexistent",
        }
        try:
            r = subprocess.run(
                ["qemu-arm", "-L", root, probe_bin, plugin],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return Probe(error=f"capsprobe timed out after {timeout} s")
    p = parse_probe(r.stdout.decode("utf-8", "replace"))
    if r.returncode and not p.error:
        p.error = f"capsprobe exited {r.returncode}: " + _tail(r.stderr)
    elif p.error == "no output":
        p.error = f"capsprobe exited {r.returncode} with no output: " + _tail(r.stderr)
    return p


def _tail(b, n=300):
    s = b.decode("utf-8", "replace").strip()
    return s[-n:]


# --- a target ---


@dataclasses.dataclass
class Pair:
    stock: str  # the path in the rootfs
    ours: str  # the guest build's file


def pairs(target, build_dir):
    """[Pair] of the target: every stock media plugin file of its firmware (tv-expect's
    [media_files]) that its soc layer replaces, with the guest build's file for it. Stock files
    left in place on purpose (mediafiles.KEPT_STOCK) or with no stand-in (tests/unit/regress/
    test_media_files.py's concern) are not pairs."""
    import mediafiles

    _, ours, _ = mediafiles.layer_plugins(target)
    out = []
    for f in mediafiles.without_kept(target, mediafiles.expect_of(target)).get("stock") or ():
        if f["path"] in ours:
            base = os.path.basename(f["path"])
            out.append(Pair(f["path"], os.path.join(build_dir, VIDEO_BUILD, base)))
    return out


def check_target(target, fw_dir, build_dir, probe_bin):
    """([Difference], [note], files compared, factories read) of one target."""
    out, notes = [], []
    ps = pairs(target, build_dir)
    nfactories = 0
    with mounted(fw_dir) as (root, images):
        libs = library_path(root, images)
        for p in ps:
            if not os.path.isfile(p.ours):
                raise RuntimeError(f"{target}: no {p.ours} (the guest build's {p.stock})")
            stock_file = os.path.join(root, p.stock)
            s = run_probe(probe_bin, root, libs, stock_file)
            o = run_probe(probe_bin, root, libs, os.path.realpath(p.ours))
            base = os.path.basename(p.stock)
            if o.error:
                raise RuntimeError(f"{target}: ours {p.ours} not read: {o.error}")
            if s.error:
                out.append(Difference(target, base, "unreadable", f"stock {p.stock}: {s.error}"))
                continue
            nfactories += len(s.factories)
            out += compare(target, s, o)
    if not ps:
        notes.append("no stock media plugin file with a stand-in")
    return out, notes, len(ps), nfactories


def build_outputs(target):
    """The guest build's outputs of the target's media stand-ins, relative to its build directory."""
    import mediafiles

    _, ours, _ = mediafiles.layer_plugins(target)
    return [os.path.join(VIDEO_BUILD, os.path.basename(f)) for f in ours]


def tools_missing():
    """Why this host cannot run the check at all ('' if it can)."""
    for tool in ("qemu-arm", "squashfuse", "fusermount3"):
        if not shutil.which(tool):
            return f"no {tool}"
    if not os.path.exists(SDK_GCC):
        return f"no webOS SDK compiler ({SDK_GCC})"
    if not gst():
        return "no GStreamer for Python (python3-gst-1.0) to compare caps"
    return ""
