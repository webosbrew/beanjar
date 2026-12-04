#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The firmware target table, guest/targets/ (targets.load): every file loads and passes its schema,
and a malformed file is refused with an error that names the file and the key. No VM, no firmware."""

import os
import pickle
import shutil
import tomllib
from pathlib import Path

import pytest
from beanjar.firmware import targets

TOP = Path(__file__).resolve().parents[3]
TARGETS = os.path.join(TOP, "guest", "targets")


def test_every_file_loads():
    """Every TOML file of the tree parses, and the whole table passes the loader's checks:
    each target file is a target, each soc and release file a row, each partmap one a release
    names."""
    files = [os.path.join(d, n) for d, _, ns in os.walk(TARGETS) for n in ns if n.endswith(".toml")]
    assert files
    for f in files:
        with open(f, "rb") as fh:
            tomllib.load(fh)
    table = targets.load(TARGETS)
    names = sorted(n[:-5] for n in os.listdir(TARGETS) if n.endswith(".toml"))
    assert sorted(targets.name(p) for p in table["TARGETS"]) == names
    assert sorted(table["SOCS"]) == sorted(n[:-5] for n in os.listdir(os.path.join(TARGETS, "soc")))
    assert sorted(table["RELEASES"]) == sorted(
        n[:-5] for n in os.listdir(os.path.join(TARGETS, "release"))
    )
    for target in table["TARGETS"]:
        soc = table["TARGET_SOCS"].get(target) or table["SOCS"][target[0]]
        rel = table["TARGET_RELEASES"].get(target) or table["RELEASES"][target[1]]
        assert isinstance(soc, targets.Soc)
        assert isinstance(rel, targets.Release)
        assert not isinstance(rel.partmap, str), targets.name(target)
    assert table["WEBOS_ORDER"][0] == "afro"
    assert table["MODELS"] == targets.MODELS


def test_base_replaces_keys_whole():
    """A row with base is base's with its keys replaced: k8lp's broadcast_params empty, the rest
    of k7lp's kept."""
    k7, k8 = targets.SOCS["k7lp"], targets.SOCS["k8lp"]
    assert k7.broadcast_params
    assert k8.broadcast_params == ()
    assert k8.light_bus == k7.light_bus
    assert targets.RELEASES["beehive"].paks == targets.RELEASES["afro"].paks


def test_firmware_params_by_model_code():
    """Soc.firmware_params apply to the firmware of their model code only: W21Z, the projector on
    W21P's K7LP, gets its DLP controller on I2C; W21P, on the same target, nothing."""
    k7 = ("k7lp", "kisscurl")
    assert targets.firmware_module_params(k7, "03.00.27.01-HE_PJT_W21Z_AAAAGLAA") == {
        "lgemu": ("i2c_dev=dlpc:3:0x1a",)
    }
    assert targets.firmware_module_params(k7, "03.70.25.01-HE_DTV_W21P_AFADATAA") == {}
    assert targets.firmware_module_params(k7, None) == {}


def test_card_only_on_arib_boards():
    """The stub card (webos_tv's acas=1) is on O22's Japanese board only, not on its US or global
    one; its ID is 12 hex digits from the serial, the same for the same serial, starting 0xBE."""
    o22 = ("o22", "queue")
    assert targets.card_module(o22, "arib") == "webos_tv"
    assert targets.card_module(o22, "atsc") is None
    assert targets.card_module(o22, "dvb") is None
    assert targets.card_module(o22) is None
    a, b = targets.card_id("292DADA78604"), targets.card_id("501RAXX00001")
    assert a == targets.card_id("292DADA78604") and a != b
    assert len(a) == 12 and a.startswith("be") and int(a, 16)


def test_tee_device_keyed_on_the_client(monkeypatch):
    """lgemu.ko's bare /dev/tee0 (tee=1) where the firmware's rootfs has OP-TEE's supplicant and no
    chip module has its TAs; none on a chip whose module has them (rtk.ko's tee=1)."""
    asked = []

    def has(fw, path):
        asked.append((fw, path))
        return fw == "with"

    monkeypatch.setattr(targets.probe, "rootfs_has", has)
    lm = ("lm21ann", "ponytail")
    assert targets.tee_module(lm) is None
    assert targets.tee_device(lm, "with") == ("tee=1",)
    assert targets.tee_device(lm, "without") == ()
    assert asked == [("with", targets.TEE_CLIENT), ("without", targets.TEE_CLIENT)]
    k24 = ("k24", "ponytail")
    assert targets.tee_module(k24) == "rtk"
    assert targets.tee_device(k24, "with") == ()

    def unreadable(fw, path):
        raise ValueError("no rootfs.pak")

    monkeypatch.setattr(targets.probe, "rootfs_has", unreadable)
    with pytest.raises(targets.Error, match="OP-TEE's client"):
        targets.tee_device(lm, "x")


class Malformed:
    def __init__(self, tmp):
        self.dir = os.path.join(tmp, "targets")
        shutil.copytree(TARGETS, self.dir)

    def edit(self, rel, old, new):
        path = os.path.join(self.dir, rel)
        with open(path) as f:
            text = f.read()
        assert old in text
        with open(path, "w") as f:
            f.write(text.replace(old, new, 1))
        return path

    def refused(self, *words):
        with pytest.raises(targets.Error) as e:
            targets.load(self.dir)
        for w in words:
            assert w in str(e.value)
        return str(e.value)


@pytest.fixture
def malformed(tmp_path):
    return Malformed(str(tmp_path))


def test_unknown_key(malformed):
    path = malformed.edit(
        "soc/k8hp.toml", 'base = "k8lp"\n', 'base = "k8lp"\nboard_cmdlin = "/x"\n'
    )
    malformed.refused(path, "unknown key 'board_cmdlin'")


def test_wrong_type(malformed):
    path = malformed.edit("release/afro.toml", "cap_last_cap = 36", 'cap_last_cap = "36"')
    malformed.refused(path, "cap_last_cap", "expected an integer")


def test_wrong_type_nested(malformed):
    path = malformed.edit("release/afro.toml", "tool_option_words = 7", "tool_option_words = true")
    malformed.refused(path, "nvm.tool_option_words", "expected an integer")


def test_missing_required_key(malformed):
    path = malformed.edit("release/afro.toml", 'init_system = "upstart"\n', "")
    malformed.refused(path, "missing key 'init_system'")


def test_value_not_allowed(malformed):
    path = malformed.edit("release/afro.toml", 'init_system = "upstart"', 'init_system = "runit"')
    malformed.refused(path, "init_system", "expected one of")


def test_syntax_error(malformed):
    path = malformed.edit("h13-afro.toml", "models = [", "models = [[")
    malformed.refused(path)


def test_unknown_base(malformed):
    path = malformed.edit("soc/k8hp.toml", 'base = "k8lp"', 'base = "k9lp"')
    malformed.refused(path, "base", "k9lp")


def test_unknown_partmap(malformed):
    path = malformed.edit("release/mullet.toml", 'partmap = "mullet"', 'partmap = "mulet"')
    malformed.refused(path, "partmap", "mulet")


def test_target_without_soc(malformed):
    os.rename(
        os.path.join(malformed.dir, "h13-afro.toml"), os.path.join(malformed.dir, "h14-afro.toml")
    )
    malformed.refused("h14-afro.toml", "soc/h14.toml")


def test_bring_up_disagrees(malformed):
    path = malformed.edit("k8hp-queue.toml", 'bring_up = ["W22H"]\n', "")
    malformed.refused(path, "W22H", "bring_up")


def test_target_soc_row(malformed):
    path = malformed.edit("m2-simplesmart.toml", "board_src = ", "board_srcs = ")
    malformed.refused(path, "soc", "unknown key 'board_srcs'")


def test_tested_by_default():
    """A target file without tested is tested: no warning for it."""
    t = targets.TARGETS[("h13", "afro")]
    assert t.tested
    assert targets.tested(("h13", "afro"))
    assert targets.untested_warning(("h13", "afro")) is None


def test_untested_target(malformed):
    """tested = false makes that target untested and no other."""
    # one with no works state (works is refused on an untested target)
    malformed.edit("h13-netcast4.toml", "models = [", "tested = false\nmodels = [")
    table = targets.load(malformed.dir)
    assert not table["TARGETS"][("h13", "netcast4")].tested
    for p, t in table["TARGETS"].items():
        if p != ("h13", "netcast4"):
            assert t.tested == targets.TARGETS[p].tested, targets.name(p)


def test_untested_warning():
    untested = targets.TARGETS[("k8hpp", "number1")]._replace(tested=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(targets.TARGETS, ("k8hpp", "number1"), untested)
        assert "k8hpp-number1" in targets.untested_targets()
        assert "h13-afro" not in targets.untested_targets()
        assert (
            targets.untested_warning(("k8hpp", "number1"))
            == "k8hpp-number1: not tested yet: may not boot"
        )


def test_tested_true_refused(malformed):
    path = malformed.edit("h13-afro.toml", "models = [", "tested = true\nmodels = [")
    malformed.refused(path, "tested", "only tested = false")


def test_tested_wrong_type(malformed):
    path = malformed.edit("h13-afro.toml", "models = [", 'tested = "no"\nmodels = [')
    malformed.refused(path, "tested", "expected true or false")


INSTALLED_TARGETS = "/usr/share/beanjar/guest/targets"


def without_definitions(tmp_path, installed):
    """A copy of the host core with no board definitions: a checkout without guest/targets, or an
    installed beanjar (installation.toml beside core/) without beanjar-guest. Its PYTHONPATH."""
    core = tmp_path / ("core" if installed else "host/core")
    shutil.copytree(
        TOP / "host/core/beanjar", core / "beanjar", ignore=shutil.ignore_patterns("__pycache__")
    )
    if installed:
        (tmp_path / "installation.toml").write_text('version = "0.0.0"\n')
    return str(core)


@pytest.mark.parametrize("installed", [False, True])
def test_missing_definitions(tmp_path, installed):
    """Without board definitions the core still imports (beanjar --help runs), and the first use of
    the table is an Error, a base.Error the CLI prints, saying what is missing: beanjar-guest for an
    installed beanjar."""
    import subprocess
    import sys

    if installed and os.path.exists(INSTALLED_TARGETS):
        pytest.skip(f"{INSTALLED_TARGETS} is installed here")
    env = dict(os.environ, PYTHONPATH=without_definitions(tmp_path, installed))
    env.pop("PYTHONDONTWRITEBYTECODE", None)

    def run(*args):
        return subprocess.run(
            [sys.executable, *args], env=env, cwd=tmp_path, capture_output=True, text=True
        )

    assert run("-m", "beanjar", "--help").returncode == 0
    r = run(
        "-c",
        "from beanjar import base; from beanjar.firmware.install import targets\n"
        "try:\n"
        "    targets.of_firmware('W22O', 'queue')\n"
        "except targets.Error as e:\n"
        "    assert isinstance(e, base.Error)\n"
        "    print(e)\n",
    )
    assert r.returncode == 0, r.stderr
    where = INSTALLED_TARGETS if installed else str(tmp_path / "guest/targets")
    what = (
        "beanjar needs beanjar-guest of its host-guest contract installed"
        if installed
        else "the checkout has no guest/targets"
    )
    assert r.stdout == f"no board definitions at {where}: {what}\n"
    r = run("-m", "beanjar.runtime.launch", "config", "TARGETS")
    assert (r.returncode, r.stdout) == (1, "")
    assert f"no board definitions at {where}: {what}" in r.stderr


def test_empty_definitions_directory(tmp_path):
    """A definitions directory with no target files in it is as missing as no directory."""
    import subprocess
    import sys

    env = dict(os.environ, PYTHONPATH=without_definitions(tmp_path, False))
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    (tmp_path / "guest/targets").mkdir(parents=True)
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            "from beanjar.firmware.install import targets\ntargets.of_firmware('W22O', 'queue')",
        ],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0
    assert (
        f"no board definitions at {tmp_path / 'guest/targets'}: the checkout has no guest/targets"
        in r.stderr
    )


def _with_capabilities(tmp_path, body, target="o22-queue"):
    """A copy of the table whose target file's [capabilities] is body (its own one left out)."""
    import re

    d = tmp_path / "targets"
    shutil.copytree(TARGETS, d)
    f = d / f"{target}.toml"
    text = re.sub(r"\[capabilities\]\n(?:[^\[\n].*\n)*", "", f.read_text())
    f.write_text(text + f"\n[capabilities]\n{body}\n")
    return d


def _caps(d, target=("o22", "queue")):
    return targets.load(str(d))["TARGETS"][target].capabilities


def test_capabilities_table_loads(tmp_path):
    d = _with_capabilities(
        tmp_path,
        'tuner.atsc = "works"\n'
        'tuner.arib = { state = "unimplemented", reason = "the BML carousel is not fed" }\n'
        'soundbar.cec = "works"\nmic = "works"\ngles = { state = "works", version = "3.2" }\n'
        'capture.histogram = { state = "unsupported", evidence = "the stub returns 7" }\n'
        'media.audio = "works"',
    )
    c = _caps(d)
    assert list(c) == list(targets.CAPABILITY_KEYS)
    assert c["tuner.atsc"] == targets.CapState("works")
    assert c["tuner.arib"] == targets.CapState(
        "unimplemented", reason="the BML carousel is not fed"
    )
    assert c["tuner.dvb"] == targets.UNKNOWN
    assert c["gles"] == targets.CapState("works", version="3.2")
    assert c["capture.histogram"] == targets.CapState("unsupported", evidence="the stub returns 7")
    assert c["media.audio"].state == "works" and c["media.web"].state == "unknown"


def test_unwritten_is_unknown():
    for key, c in targets.capability_states(("h15", "beehive")).items():
        if not key.startswith("media.") and key not in ("capture.histogram", "capture.vt"):
            assert c == targets.UNKNOWN, key
    assert targets.capability(("h13", "netcast4"), "media.audio") == targets.UNKNOWN
    with pytest.raises(targets.Error):
        targets.capability(("o22", "queue"), "tuner")


def test_converted_states():
    q = ("o22", "queue")
    assert [k for k, c in targets.capability_states(q).items() if c.state == "works"] == [
        "tuner.dvb",
        "tuner.atsc",
        "soundbar.cec",
        "soundbar.earc",
        "mic",
        "gles",
        "capture.histogram",
        "media.audio",
        "media.web",
        "media.smp",
        "media.ndl2",
    ]
    assert targets.capability(("k7lp", "kisscurl"), "tuner.atsc").state == "works"
    assert targets.capability(("lm21a", "kisscurl"), "soundbar.cec").state == "works"


OMBRE_HISTOGRAM = ("k8lpn", "o22n", "m23", "lm21ann", "k8hp", "k8hpp", "o22", "lm21u")


def test_ombre_histogram_unsupported():
    """The -54 libvtcapture's stub init: the eight ombre targets' histogram is unsupported."""
    for chip in OMBRE_HISTOGRAM:
        c = targets.capability((chip, "ombre"), "capture.histogram")
        assert c.state == "unsupported" and "initHistogram returns 7" in c.evidence, chip
    assert (
        "1.0.0-54.obr4tv.1" in targets.capability(("lm21u", "ombre"), "capture.histogram").evidence
    )


@pytest.mark.parametrize(
    "body, target, key, what",
    [
        # 1: a key of CAPABILITY_KEYS; a bare tuner names no standard
        ('tuner = "works"', "o22-queue", "capabilities.tuner", "name the standard"),
        ('tuner.isdb = "works"', "o22-queue", "capabilities.tuner.isdb", "unknown key"),
        ('camera = "works"', "o22-queue", "capabilities", "unknown key 'camera'"),
        ('soundbar = ["cec"]', "o22-queue", "capabilities.soundbar", "name the key"),
        # 2: "works" or a table with state; "unknown" is never written
        ('mic = "unknown"', "o22-queue", "capabilities.mic", "never written"),
        ("mic = true", "o22-queue", "capabilities.mic", "works"),
        ('mic = { state = "unknown" }', "o22-queue", "capabilities.mic", "never written"),
        # 3: unimplemented needs one line of reason, nothing else; no issue link
        ('mic = { state = "unimplemented" }', "o22-queue", "capabilities.mic", "needs reason"),
        (
            'mic = { state = "unimplemented", reason = "a", issue = "https://x" }',
            "o22-queue",
            "capabilities.mic",
            "issue",
        ),
        ('mic = { state = "unimplemented", reason = "" }', "o22-queue", "mic.reason", "one line"),
        (
            'mic = { state = "unimplemented", reason = "' + "x" * 241 + '" }',
            "o22-queue",
            "mic.reason",
            "240",
        ),
        # 4: unsupported needs evidence, nothing else
        ('mic = { state = "unsupported" }', "o22-queue", "capabilities.mic", "needs evidence"),
        (
            'mic = { state = "unsupported", evidence = "e", reason = "r" }',
            "o22-queue",
            "capabilities.mic",
            "reason",
        ),
        # 5: gles works names the chip's version, and only gles has one
        ('gles = "works"', "o22-queue", "capabilities.gles", "needs version"),
        ('gles = { state = "works", version = "4.0" }', "o22-queue", "gles.version", "4.0"),
        ('gles = { state = "works", version = "3.1" }', "o22-queue", "capabilities.gles", "chip"),
        ('mic = { state = "works", version = "3.2" }', "o22-queue", "capabilities.mic", "version"),
        # 7: works needs the wiring
        ('tuner.atsc = "works"', "h13-afro", "capabilities.tuner.atsc", "dtv_soc"),
        ('tuner.arib = "works"', "k7lp-kisscurl", "capabilities.tuner.arib", "no arib board"),
        ('soundbar.cec = "works"', "h13-afro", "capabilities.soundbar.cec", "cec=1"),
        ('soundbar.earc = "works"', "h13-afro", "capabilities.soundbar.earc", "earc=1"),
        ('mic = "works"', "o22n-queue", "capabilities.mic", "mic_wired"),
    ],
)
def test_capabilities_errors_name_file_and_key(tmp_path, body, target, key, what):
    d = _with_capabilities(tmp_path, body, target)
    with pytest.raises(targets.Error) as e:
        targets.load(str(d))
    assert f"{target}.toml" in str(e.value) and key in str(e.value) and what in str(e.value)


def test_works_refused_on_an_untested_target(tmp_path):
    # 6: works is a run's finding: a target that has never booted has none
    d = _with_capabilities(tmp_path, 'media.audio = "works"', "h15-beehive")
    f = d / "h15-beehive.toml"
    f.write_text("tested = false\n" + f.read_text())
    with pytest.raises(targets.Error) as e:
        targets.load(str(d))
    assert "capabilities.media.audio" in str(e.value) and "never booted" in str(e.value)
    # bring-up may hold works: k8lp-mullet is all bring-up
    assert targets.in_bring_up(("k8lp", "mullet"))
    assert targets.capability(("k8lp", "mullet"), "soundbar.earc").state == "works"


def test_model_table_loads():
    c2 = targets.MODEL_HARDWARE["OLED55C21LA"]
    assert c2.mic[0] == "yes" and "WOV_PDM" in c2.mic[1]
    # the US and Japanese C2 take the global C2's facts (base)
    for m in ("OLED55C2PUA", "OLED55C2PJA"):
        assert targets.hardware(m, "mic") == c2.mic
    assert targets.hardware("OLED55C2PUA", "tuner") == ("unknown", None)
    assert targets.hardware("42LX3QPUA", "mic") == ("unknown", None)  # no file: all unknown
    assert targets.hardware(None, "mic") == ("unknown", None)


@pytest.mark.parametrize(
    "name, body, what",
    [
        ("X", 'mic = { has = "unknown", source = "s" }', "mic.has"),
        ("X", 'mic = { has = "yes" }', "missing key 'source'"),
        ("X", 'touch = { has = "yes", source = "s" }', "unknown key 'touch'"),
        ("X", 'base = "NOPE"', "no model 'NOPE'"),
        ("X", 'base = "X"', "a loop"),
    ],
)
def test_model_table_errors(tmp_path, name, body, what):
    d = tmp_path / "targets"
    shutil.copytree(TARGETS, d)
    (d / "model" / f"{name}.toml").write_text(body + "\n")
    with pytest.raises(targets.Error) as e:
        targets.load(str(d))
    assert f"{name}.toml" in str(e.value) and what in str(e.value)


def _board_models():
    """Every retail model a board of the tree names (its board.cmdline's modelName=)."""
    from beanjar import paths

    out = set()
    for t in targets.all_targets():
        s = targets.soc(t)
        stds = [b for b, _ in s.broadcast_boards] or [None]
        for b in stds:
            out.add(targets.board_retail_model(paths.TREE, t, b))
        out |= {e.model for e in s.model_boards}
    return out - {None}


def test_every_model_file_names_a_board():
    models = _board_models()
    for m in targets.MODEL_HARDWARE:
        assert m in models, f"guest/targets/model/{m}.toml: no board's modelName= names it"


def test_w22o_mic_per_board():
    from beanjar import paths
    from beanjar.cli import targets as cli

    q = ("o22", "queue")
    assert targets.board_retail_model(paths.TREE, q, "atsc") == "OLED55C2PUA"
    assert targets.board_retail_model(paths.TREE, q, "arib") == "OLED55C2PJA"
    boards = {b["model"]: b for b in cli.describe(q)["boards"]}
    for m in ("OLED55C21LA", "OLED55C2PUA", "OLED55C2PJA"):
        assert boards[m]["hardware"]["mic"]["has"] == "yes", m
        assert "mic" in boards[m]["presents"], m
    assert boards["42LX3QPUA"]["hardware"]["mic"] == {"has": "unknown"}
    assert "mic" in boards["42LX3QPUA"]["presents"]
    assert boards["OLED55C2PUA"]["default"] and boards["OLED55C2PUA"]["broadcast"] == "atsc"


def test_standin_tas_by_module_parameter():
    """mstar-utopia.ko's svp_ta=1 on LM18A stands in for MStar's SVP TA behind lgemu.ko's bare
    /dev/tee0 (the device stays lgemu's: no chip module has tee=1); a chip without one has none."""
    lm18a = ("lm18a", "goldilocks")
    assert targets.tee_module(lm18a) is None
    assert targets.standin_tas(lm18a) == ["c305a84a-b4a5-11e8-96f8529269fb1459"]
    assert targets.standin_tas(("lm21ann", "ponytail")) == []
    assert targets.standin_tas(("k24", "ponytail")) == []


def _row(**kw):
    d = {"models": ["W22H", "W22O"], "boot": "passes", "bring_up_models": []}
    return {**d, **kw}


def test_boot_words():
    from beanjar.cli import targets as cli

    assert cli.boot_text(_row()) == "passes"
    assert cli.boot_text(_row(boot="never")) == "never booted"
    assert cli.boot_text(_row(boot="bring-up", bring_up_models=["W22H", "W22O"])) == "in bring-up"
    assert cli.boot_text(_row(boot="bring-up", bring_up_models=["W22O"])) == "in bring-up (W22O)"


def test_cell_words():
    from beanjar.cli import targets as cli

    d = cli.describe(("o22", "queue"))
    assert cli.group_cell(d, "tuner") == "dvb,atsc"
    assert cli.group_cell(d, "media") == "audio,web,smp,ndl2"
    assert cli.gles_cell(d) == "works 3.2"
    assert cli.gles_cell(cli.describe(("h15", "beehive"))) == "? (3.0)"
    assert (
        cli.group_cell(cli.describe(("k3lp", "dreadlocks2")), "media") == "audio,web,smp,ndl1,lgnc"
    )
    assert (
        cli.CELL[cli.describe(("o22", "ombre"))["capabilities"]["capture.histogram"]["state"]]
        == "-"
    )
    assert cli.group_cell(cli.describe(("o22", "queue")), "capture") == "histogram"
    assert cli.group_cell(cli.describe(("h15", "beehive")), "capture") == "?"
    # the legend says every cell in words (targets.STATE_TEXT)
    for state, text in targets.STATE_TEXT.items():
        assert f"{cli.CELL[state]}: {text}" in cli.legend()
    assert cli.state_line("mic", {"state": "unimplemented", "reason": "r"}) == (
        "mic: not implemented in beanjar yet: r"
    )


def test_describe_json():
    from beanjar.cli import targets as cli

    d = cli.describe(("o22", "queue"))
    assert set(d) == {
        "name", "chip", "release", "models", "tested", "bring_up", "boot", "bring_up_models",
        "gles_version", "capabilities", "boards",
    }  # fmt: skip
    assert list(d["capabilities"]) == list(targets.CAPABILITY_KEYS)
    assert d["capabilities"]["gles"] == {"state": "works", "version": "3.2"}
    assert d["capabilities"]["tuner.arib"] == {"state": "unknown"}
    assert d["gles_version"] == "3.2"
    b = d["boards"][0]
    assert set(b) == {"model", "broadcast", "default", "firmware", "hardware", "presents"}
    assert set(b["hardware"]) == set(targets.MODEL_FACTS)
    h = cli.describe(("o22", "ombre"))["capabilities"]["capture.histogram"]
    assert h["state"] == "unsupported" and h["evidence"]
    # NetCast, SimpleSmart and the test guest have no GL version
    for t in (
        ("h13", "netcast4"),
        ("lm14", "netcast45"),
        ("m2", "simplesmart"),
        ("virt", "testguest"),
    ):
        assert cli.describe(t)["gles_version"] is None, t


def test_soc_gles_is_checked(tmp_path):
    d = tmp_path / "targets"
    shutil.copytree(TARGETS, d)
    f = d / "soc" / "h15.toml"
    f.write_text(f.read_text().replace('gles = "3.0"', 'gles = "3.3"'))
    with pytest.raises(targets.Error) as e:
        targets.load(str(d))
    assert "h15.toml" in str(e.value) and "gles" in str(e.value)


def run_list(*args):
    """beanjar target list ARGS --json: (exit code, rows)."""
    import contextlib
    import io
    import json
    import sys

    sys.path.insert(0, str(TOP / "host/core"))
    from beanjar.cli import main

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = main.main(["target", "list", *args, "--json"])
    return rc, [r["name"] for r in json.loads(out.getvalue())], json.loads(out.getvalue())


def test_list_default_is_by_name():
    rc, names, _ = run_list()
    assert rc == 0 and names == sorted(names)
    assert run_list("--sort=name")[1] == names


def test_list_hides_non_webos_unless_asked():
    _, names, rows = run_list()
    _, all_names, all_rows = run_list("--include-non-webos")
    assert all(targets.platform(targets.by_name(n)) == "webOS" for n in names)
    assert set(names) < set(all_names)
    assert any("netcast" in n for n in all_names) and not any("netcast" in n for n in names)
    assert [r for r in all_rows if r["name"] in names] == rows


def test_list_sort_release():
    """Releases in LG's order, every afro target before every beehive one; name within one;
    families outside webOS last."""
    _, names, rows = run_list("--sort=release", "--include-non-webos")
    assert sorted(names) == run_list("--include-non-webos")[1]
    order = list(targets.WEBOS_ORDER)
    ranks = [order.index(r["release"]) if r["release"] in order else len(order) for r in rows]
    assert ranks == sorted(ranks)
    assert ranks[0] == 0 and order[0] == "afro"
    for rank in set(ranks):
        group = [r["name"] for r, k in zip(rows, ranks) if k == rank]
        assert group == sorted(group)
    first_beehive = next(i for i, r in enumerate(rows) if r["release"] == order[1])
    assert all(r["release"] == "afro" for r in rows[:first_beehive])


def test_list_reverse():
    for sort in ("name", "release"):
        forward = run_list(f"--sort={sort}")[1]
        assert run_list(f"--sort={sort}", "--reverse")[1] == forward[::-1]
    assert run_list("--reverse")[1] == run_list()[1][::-1]


def test_list_unknown_sort_is_refused(capsys):
    import sys

    sys.path.insert(0, str(TOP / "host/core"))
    from beanjar.cli import main

    with pytest.raises(SystemExit) as e:
        main.main(["target", "list", "--sort=size"])
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "name" in err and "release" in err


def test_cached_load_follows_the_files(tmp_path):
    """cached_load: the table load() makes, kept until a file of the table changes; a cache that
    cannot be read is made again."""
    table = tmp_path / "targets"
    shutil.copytree(TARGETS, table)
    cache = tmp_path / "cache"
    first = targets.cached_load(str(table), str(cache))
    assert first == targets.load(str(table))
    (kept,) = list(cache.iterdir())
    assert targets.cached_load(str(table), str(cache)) == first
    # a target file changed: the cache follows it
    f = table / "h13-afro.toml"
    f.write_text(f.read_text() + "\n# changed\n")
    os.utime(f, ns=(1, 1))
    key = targets._table_key(str(table))
    targets.cached_load(str(table), str(cache))
    assert pickle.loads(kept.read_bytes())[0] == key
    # a damaged cache: loaded again and rewritten
    kept.write_bytes(b"not a pickle")
    assert targets.cached_load(str(table), str(cache)) == first
    assert pickle.loads(kept.read_bytes())[0] == key


def test_model_boards_not_inherited():
    # a chip built on another sells its own retail models, not its base's: M16P3 (base M16PP) has
    # none of M16PP's, while a chip that sets its own (K8HP, base K8LP) keeps those
    assert targets.models(("m16pp", "goldilocks")) == ("H18M",)
    assert targets.models(("m16p3", "goldilocks2")) == ()
    assert targets.models(("k8hp", "mullet")) == ("C22H",)
