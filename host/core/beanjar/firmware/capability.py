# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Which capabilities a VM presents: the tuner, a sound bar over CEC or eARC, the microphone
(docs/dev/architecture/firmware-targets.md, "Capabilities").

A VM presents one (the host side that makes it usable: the tuner's port and antenna helper, the
microphone's port and lgemu's mic=1, `io soundbar attach` on that bus, the viewer's buttons) when
  - its board is wired for it (the SoC row: dtv_soc among the modules, lgemu's cec=1 or earc=1,
    Soc.mic_wired),
  - its retail model's hardware fact is not "no" (targets.hardware; the sound bar's CEC has none),
  - and the target's state of it is works or unknown (targets.capability; the tuner's key is
    tuner.<the board's broadcast standard>).
unsupported, unimplemented and a model's "no" hide it. A VM's try_capabilities presents an
unimplemented one anyway, wired and not "no", to try it (scripts/regress --try-gaps); it is never
allowed for unsupported or a model's "no"."""

from . import targets

PRESENTABLE = ("tuner", "soundbar.cec", "soundbar.earc", "mic")
# the model hardware fact of each (targets.MODEL_FACTS); CEC has none: every TV has HDMI-CEC
FACTS = {"tuner": "tuner", "soundbar.cec": None, "soundbar.earc": "earc", "mic": "mic"}
WORDS = {
    "tuner": "a tuner",
    "soundbar.cec": "a sound bar over CEC",
    "soundbar.earc": "a sound bar over eARC",
    "mic": "the built-in microphone",
}
# the best state first: of the tuner's standards where the board names none
_RANK = ("works", "unknown", "unimplemented", "unsupported")


def check_key(key):
    if key not in PRESENTABLE:
        raise targets.Error(f"no capability {key!r} to present (one of {', '.join(PRESENTABLE)})")


def wired(target, key):
    """Whether the target's board is wired for key (PRESENTABLE): its SoC row, nothing else."""
    from ..devices import soundbar
    from ..tuner import antenna

    check_key(key)
    if key == "tuner":
        return antenna.has_tuner(target)
    if key == "soundbar.cec":
        return soundbar.has_cec(target)
    if key == "soundbar.earc":
        return soundbar.has_earc(target)
    return bool(targets.soc(target).mic_wired)


def state_key(key, broadcast):
    """The capability key whose state decides key: tuner.<broadcast> for the tuner (None: the board
    names no standard), else key."""
    if key == "tuner":
        return f"tuner.{broadcast}" if broadcast else None
    return key


def state(target, key, broadcast=None):
    """(the state key, its CapState) deciding key on a board of standard broadcast; for a tuner on
    a board that names none, the best of its standards'."""
    k = state_key(key, broadcast)
    if k:
        return k, targets.capability(target, k)
    keys = [f"tuner.{b}" for b in targets.BROADCASTS]
    k = min(keys, key=lambda c: _RANK.index(targets.capability(target, c).state))
    return k, targets.capability(target, k)


def presents(target, key, retail_model=None, broadcast=None, tried=()):
    """(bool, why): whether a VM of target whose board is retail_model's (targets.board_retail_model)
    of standard broadcast presents key, with tried its try_capabilities; why says what decided
    it, in a person's words."""
    if not wired(target, key):
        return False, f"{targets.name(target)}'s board is not wired for {WORDS[key]}"
    fact = FACTS[key]
    if fact:
        has, source = targets.hardware(retail_model, fact)
        if has == "no":
            return False, f"the {retail_model} has no {fact}: {source}"
    k, c = state(target, key, broadcast)
    text = f"{k}: {targets.state_text(c)}"
    if c.state in ("works", "unknown"):
        return True, text
    if c.state == "unimplemented" and key in tried:
        return True, f"{text} (tried: try_capabilities)"
    return False, text


def presented(target, retail_model=None, broadcast=None, tried=()):
    """The keys of PRESENTABLE a VM presents (presents), as a frozenset."""
    return frozenset(
        k for k in PRESENTABLE if presents(target, k, retail_model, broadcast, tried)[0]
    )


def refuse_try(target, key, retail_model=None, broadcast=None):
    """None where try_capabilities may name key on this board; else why not (a person's words): not
    wired, the model's "no", or a state that is not unimplemented-or-presented (unsupported). An
    already-presented key is accepted (it changes nothing)."""
    check_key(key)
    if not wired(target, key):
        return f"{targets.name(target)}'s board is not wired for {WORDS[key]}"
    fact = FACTS[key]
    if fact:
        has, source = targets.hardware(retail_model, fact)
        if has == "no":
            return f"the {retail_model} has no {fact}: {source}"
    k, c = state(target, key, broadcast)
    if c.state == "unsupported":
        return f"{k}: {targets.state_text(c)}"
    return None


def static_presented(target, broadcast=None, model=None, tried=(), tree=None):
    """presented for a VM that is not running: its board's retail model read from the tree
    (targets.board_retail_model), the board of broadcast or the chosen model."""
    from .. import paths

    retail = targets.board_retail_model(tree or paths.TREE, target, broadcast, model)
    return presented(target, retail, broadcast, tried)


def parse_tried(value):
    """try_capabilities as a tuple of keys: a list, or a string split at commas (TRY_CAPABILITIES)."""
    if isinstance(value, str):
        value = value.split(",")
    out = []
    for k in value or ():
        k = str(k).strip()
        if k and k not in out:
            check_key(k)
            out.append(k)
    return tuple(out)


def check_tried(target, tried, retail_model=None, broadcast=None):
    """targets.Error naming the first key of tried that try_capabilities may not name (refuse_try)."""
    for k in tried:
        why = refuse_try(target, k, retail_model, broadcast)
        if why:
            raise targets.Error(f"try_capabilities {k}: {why}")


# RUN_DIR's record of what the running VM presents, written by the launcher before QEMU starts
FILE = "capabilities.json"


def write(run_dir, keys, model, broadcast):
    """RUN_DIR/capabilities.json: {"presented", "model", "broadcast"} of the VM's launch."""
    import json
    import os

    path = os.path.join(run_dir, FILE)
    tmp = path + ".new"
    with open(tmp, "w") as f:
        json.dump(
            {
                "presented": sorted(keys, key=PRESENTABLE.index),
                "model": model,
                "broadcast": broadcast,
            },
            f,
        )
    os.replace(tmp, path)


def read(run_dir):
    """The launcher's record (write), or None where there is none."""
    import json
    import os

    try:
        with open(os.path.join(run_dir, FILE)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def vm_facts(vm):
    """(target, broadcast, retail model, tried) of a library VM as its next start would boot it."""
    from ..tuner import antenna

    target = vm.target()
    broadcast = antenna.vm_broadcast(vm)
    config = getattr(vm, "config", None) or {}
    model = config.get("model")
    try:
        tried = parse_tried(config.get("try_capabilities"))
    except targets.Error:
        tried = ()
    return target, broadcast, model, tried


def vm_presents(vm, key):
    """(bool, why): whether library VM vm presents key: while it runs, as its launch recorded
    (RUN_DIR/capabilities.json); else as the rule says of its settings (presents)."""
    check_key(key)
    pid = getattr(vm, "pid", None)
    if pid and pid():
        rec = read(vm.run_dir)
        if rec is not None:
            if key in rec.get("presented", ()):
                return True, f"{vm.name} presents it"
            target = vm.target()
            return False, presents(target, key, rec.get("model"), rec.get("broadcast"))[1]
    target, broadcast, model, tried = vm_facts(vm)
    from .. import paths

    retail = targets.board_retail_model(paths.TREE, target, broadcast, model)
    return presents(target, key, retail, broadcast, tried)


def refusal(vm_name, key, why, target=None, broadcast=None):
    """The words of an io command refused for a capability the VM does not present: why (presents'),
    and for an unimplemented one how to try it."""
    text = f"VM {vm_name} does not present {WORDS[key]}: {why}"
    if target is not None:
        _k, c = state(target, key, broadcast)
        if c.state == "unimplemented":
            text += f"; to try it: beanjar config set {vm_name} try_capabilities={key}"
    return text
