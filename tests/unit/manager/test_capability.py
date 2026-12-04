#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What a VM presents (firmware/capability.py): wired, the retail model's fact not "no", the state
works or unknown; try_capabilities for an unimplemented one only; lgemu's mic=1 only when the
microphone is presented; the launch's record read back while the VM runs."""

import itertools
import types

import pytest
from beanjar.firmware import capability, targets

Q = ("o22", "queue")  # wired for all four
C = targets.CapState
STATES = {
    "works": C("works"),
    "unknown": targets.UNKNOWN,
    "unimplemented": C("unimplemented", reason="no stand-in yet"),
    "unsupported": C("unsupported", evidence="no such part"),
}


@pytest.fixture
def with_state(monkeypatch):
    def put(target, key, c):
        caps = dict(targets.TARGETS[target].capabilities, **{key: c})
        monkeypatch.setitem(
            targets.TARGETS, target, targets.TARGETS[target]._replace(capabilities=caps)
        )

    return put


@pytest.fixture
def with_mic_fact(monkeypatch):
    def put(model, has):
        if has == "unknown":
            monkeypatch.delitem(targets.MODEL_HARDWARE, model, raising=False)
        else:
            monkeypatch.setitem(
                targets.MODEL_HARDWARE, model, targets.ModelHardware(mic=(has, "a test fact"))
            )

    return put


@pytest.mark.parametrize(
    "state, has, wired, tried",
    list(itertools.product(STATES, ("yes", "no", "unknown"), (True, False), (False, True))),
)
def test_presents(with_state, with_mic_fact, monkeypatch, state, has, wired, tried):
    with_state(Q, "mic", STATES[state])
    with_mic_fact("TESTMODEL", has)
    if not wired:
        monkeypatch.setattr(capability, "wired", lambda target, key: False)
    got, why = capability.presents(Q, "mic", "TESTMODEL", "atsc", ("mic",) if tried else ())
    want = (
        wired
        and has != "no"
        and (state in ("works", "unknown") or (state == "unimplemented" and tried))
    )
    assert got == want, why
    if not wired:
        assert "not wired" in why
    elif has == "no":
        assert "TESTMODEL has no mic: a test fact" in why
    else:
        assert targets.STATE_TEXT[state] in why


def test_tuner_follows_the_boards_standard(with_state):
    with_state(Q, "tuner.dvb", STATES["unsupported"])
    assert capability.presents(Q, "tuner", None, "atsc")[0]
    ok, why = capability.presents(Q, "tuner", None, "dvb")
    assert not ok and "tuner.dvb: not supported on this model: no such part" in why
    # a board that names no standard: the best of the standards'
    assert capability.presents(Q, "tuner", None, None)[0]


def test_try_refused(with_state, with_mic_fact, monkeypatch):
    with_state(Q, "mic", STATES["unsupported"])
    assert "not supported on this model" in capability.refuse_try(Q, "mic", "OLED55C2PUA")
    with_state(Q, "mic", STATES["unimplemented"])
    assert capability.refuse_try(Q, "mic", "OLED55C2PUA") is None
    with_mic_fact("TESTMODEL", "no")
    assert "has no mic" in capability.refuse_try(Q, "mic", "TESTMODEL")
    assert "not wired" in capability.refuse_try(("k8hp", "ombre"), "mic")
    # one presented anyway is accepted
    with_state(Q, "mic", STATES["works"])
    assert capability.refuse_try(Q, "mic", "OLED55C2PUA") is None
    with pytest.raises(targets.Error, match="try_capabilities mic: .*not wired"):
        capability.check_tried(("k8hp", "ombre"), ("mic",))
    with pytest.raises(targets.Error, match="no capability 'camera'"):
        capability.parse_tried("camera")
    assert capability.parse_tried("mic, tuner,mic") == ("mic", "tuner")


def test_mic_param_only_when_presented(with_state):
    assert "mic=1" in targets.module_params(Q, broadcast="atsc")["lgemu"]
    assert "mic=1" not in targets.module_params(Q, presented=frozenset())["lgemu"]
    assert "mic=1" in targets.module_params(Q, presented=frozenset({"mic"}))["lgemu"]
    with_state(Q, "mic", STATES["unimplemented"])
    assert "mic=1" not in targets.module_params(Q, broadcast="atsc")["lgemu"]
    # o22n's boards are not wired for it
    assert "mic=1" not in targets.module_params(("o22n", "queue")).get("lgemu", ())


def test_the_converted_targets_present_as_before():
    """After the conversion a VM is given what it was: the O22 C2 boards the microphone, sound bar
    on cec=1/earc=1 chips, the tuner on dtv_soc ones."""
    assert capability.static_presented(Q, "atsc") == set(capability.PRESENTABLE)
    assert "mic" in capability.static_presented(("o22", "ponytail"), "dvb")
    assert "mic" in capability.static_presented(("o22", "ponytail"), model="42LX3QPUA")
    assert "mic" not in capability.static_presented(("o22n2", "queue"))
    assert capability.static_presented(("k8lp", "mullet")) == {"soundbar.earc", "tuner"}


def test_record_while_running(tmp_path):
    capability.write(str(tmp_path), frozenset({"tuner", "mic"}), "OLED55C2PUA", "atsc")
    assert capability.read(str(tmp_path)) == {
        "presented": ["tuner", "mic"],
        "model": "OLED55C2PUA",
        "broadcast": "atsc",
    }
    vm = types.SimpleNamespace(
        name="tv", run_dir=str(tmp_path), pid=lambda: 1, target=lambda: Q, config={},
        firmware_dir=lambda: None,
    )  # fmt: skip
    assert capability.vm_presents(vm, "mic")[0]
    ok, why = capability.vm_presents(vm, "soundbar.cec")
    assert not ok  # not in the launch's record, whatever the rule says now
    stopped = types.SimpleNamespace(**{**vars(vm), "pid": lambda: None})
    assert capability.vm_presents(stopped, "soundbar.cec")[0]  # the rule, statically
