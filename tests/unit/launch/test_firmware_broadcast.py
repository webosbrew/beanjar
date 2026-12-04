#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A firmware's broadcast standard is what its own etc/starfish/model_id.json says (the region LG's
nyxDeviceInfo module and libdile_tvregion read), from rootfs.pak or a super.pak's logical rootfs,
whose pak names carry no standard."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from beanjar.firmware import probe, targets

pytestmark = pytest.mark.skipif(
    not (shutil.which("mksquashfs") and shutil.which("unsquashfs")), reason="needs squashfs-tools"
)


def rootfs_image(tmp, identity):
    """a squashfs image whose etc/starfish/model_id.json is identity (a dict; None: no file)"""
    src = Path(tmp) / "rootfs-src"
    shutil.rmtree(src, ignore_errors=True)
    (src / "etc" / "starfish").mkdir(parents=True)
    (src / "etc" / "starfish-release").write_text("Rockhopper release 11.2.0-3711 (queue-qilian)\n")
    if identity is not None:
        (src / "etc" / "starfish" / "model_id.json").write_text(json.dumps(identity))
    img = Path(tmp) / "rootfs.img"
    img.unlink(missing_ok=True)
    subprocess.run(
        ["mksquashfs", str(src), str(img), "-quiet", "-noappend", "-no-progress", "-all-root"],
        check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    return img.read_bytes()


def plain_firmware(tmp, name, identity, paks=()):
    d = Path(tmp) / name
    d.mkdir()
    (d / "rootfs.pak").write_bytes(rootfs_image(tmp, identity))
    for p in paks:
        (d / (p + ".pak")).write_bytes(b"")
    return str(d)


def super_firmware(tmp, name, identity):
    """a measured-layout super.pak firmware (dpmeta.pak's linear map, superpak.py) whose rootfs
    image states identity; its other images are padding"""
    d = Path(tmp) / name
    d.mkdir()
    root = rootfs_image(tmp, identity)
    payloads = {"rootfs": root + bytes(-len(root) % 512)}
    for n in ("fonts", "otncabi", "otycabi", "bsppart"):
        payloads[n] = bytes(512)
    table, offset, data = [], 1024, bytes(1024)
    for index, (n, payload) in enumerate(payloads.items()):
        table += [
            f"{n}-linear,,,ro, 0 {len(payload) // 512} linear /dev/mmcblk0p28 {offset // 512}",
            f"{n},,,ro, 0 1 webos-verity /dev/dm-{index * 2}",
        ]
        data += payload
        offset += len(payload)
    (d / "super.pak").write_bytes(data)
    text = ' dm-mod.waitfor="/dev/mmcblk0p28" dm-mod.create="' + ";".join(table)
    text += '" root=/dev/dm-1 ro rootfstype=squashfs '
    (d / "dpmeta.pak").write_bytes(text.encode() + b"\0")
    return str(d)


def ident(region):
    return {"otaid": "HE_DTV_W25G_AFABJAAA", "machine": "O22N3", "region": region}


@pytest.mark.parametrize(
    "region, broadcast", [("ARIB", "arib"), ("ATSC", "atsc"), ("DVB", "dvb"), ("GLOBAL", None)]
)
def test_model_id_region(tmp_path, region, broadcast):
    fw = plain_firmware(tmp_path, "fw", ident(region))
    assert targets.firmware_broadcast(fw) == broadcast
    assert probe.model_id(fw)["machine"] == "O22N3"


def test_super_pak_firmware_states_its_standard(tmp_path):
    """W25G's, W25O's and W25H's Japanese queue builds: one super.pak, no -arib pak, model_id.json
    ARIB. The board is the chip's Japanese one without vm.toml's firmware.broadcast."""
    fw = super_firmware(tmp_path, "43.21.96.01-HE_DTV_W25G_AFABJAAA", ident("ARIB"))
    assert targets.broadcast_of_paks(targets.firmware_paks(fw)) is None
    assert targets.firmware_broadcast(fw) == "arib"
    for target in (("o22n3", "queue"), ("o24n", "queue"), ("k24n", "queue")):
        assert targets.board_broadcast(target, fw) == "arib"
        assert targets.board_cmdline_src(target, "arib") == (
            f"guest/layers/soc/{target[0]}/rootfs/etc/emulator/board-arib.cmdline"
        )
        assert not targets.boots_default_board(target, fw)
        with pytest.raises(targets.Error, match="the firmware is 'arib'"):
            targets.board_broadcast(target, fw, "atsc")
    glob = super_firmware(tmp_path, "33.31.68.01-HE_DTV_W25G_AFABATAA", ident("GLOBAL"))
    assert targets.firmware_broadcast(glob) is None
    assert targets.board_broadcast(("o22n3", "ponytail"), glob) == "atsc"
    assert targets.board_broadcast(("o22n3", "ponytail"), glob, "dvb") == "dvb"


def test_paks_alone_name_no_standard(tmp_path):
    """Region pak names pick the region's paks (_broadcast_release) but do not state the
    firmware's standard: a firmware before model_id.json (afro to goldilocks2), whose chips have
    one board, has none."""
    old = plain_firmware(tmp_path, "old", None, ["tvservice-dvb", "otncabi-dvb"])
    assert targets.broadcast_of_paks(targets.firmware_paks(old)) == "dvb"
    assert targets.firmware_broadcast(old) is None
    jp = plain_firmware(
        tmp_path, "jp", ident("ARIB"), ["otncabi-arib", "otycabi-arib", "fonts-arib"]
    )
    assert targets.firmware_broadcast(jp) == "arib"
    assert targets.firmware_broadcast(None) is None
    assert targets.firmware_broadcast(str(tmp_path / "missing")) is None


def test_unknown_region_refused(tmp_path):
    fw = plain_firmware(tmp_path, "fw", ident("ISDB"))
    with pytest.raises(targets.Error, match="region 'ISDB'"):
        targets.firmware_broadcast(fw)
    assert targets.firmware_broadcast(plain_firmware(tmp_path, "none", {"otaid": "x"})) is None


@pytest.mark.parametrize(
    "model, broadcast", [("ATSC-M2", "atsc"), ("DVB-M2", "dvb"), ("DVB-LM14", "dvb"), (None, None)]
)
def test_release_cfg_model(tmp_path, model, broadcast):
    """A NetCast-line firmware (no rootfs.pak, no model_id.json) states its standard as its mode.pak
    RELEASE.cfg's modelName, the standard before the platform."""
    src = tmp_path / "mode-src"
    src.mkdir()
    cfg = "szOtaid,HE_LCD_SS1A_AFAAABAA\n" + (f"modelName,{model}\n" if model else "")
    (src / "RELEASE.cfg").write_text(cfg)
    fw = tmp_path / "fw"
    fw.mkdir()
    subprocess.run(
        ["mksquashfs", str(src), str(fw / "mode.pak"), "-quiet", "-noappend", "-no-progress"],
        check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    assert targets.firmware_broadcast(str(fw)) == broadcast
    ss = ("m2", "simplesmart")
    want = (
        "/etc/emulator/board-dvb.cmdline" if broadcast == "dvb" else "/etc/emulator/board.cmdline"
    )
    assert targets.board_cmdline(ss, targets.board_broadcast(ss, str(fw))) == want


def test_release_cfg_unknown_standard(tmp_path):
    src = tmp_path / "mode-src"
    src.mkdir()
    (src / "RELEASE.cfg").write_text("modelName,XYZ-M2\n")
    fw = tmp_path / "fw"
    fw.mkdir()
    subprocess.run(
        ["mksquashfs", str(src), str(fw / "mode.pak"), "-quiet", "-noappend", "-no-progress"],
        check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    with pytest.raises(targets.Error):
        targets.firmware_broadcast(str(fw))


def test_optional_pak(tmp_path):
    """An optional pak (Pak.optional: tpli.pak, which only the European NetCast-line builds ship)
    is attached where the firmware has it and needed nowhere else."""
    fw = tmp_path / "fw"
    fw.mkdir()
    ss = ("m2", "simplesmart")
    assert "tpli" not in targets.pak_files(ss, str(fw))
    (fw / "tpli.pak").write_bytes(b"")
    assert "tpli" in targets.pak_files(ss, str(fw))
    assert "tpli" in [p.file for p in targets.paks(ss, str(fw))]


def test_firmware_line_board(tmp_path, monkeypatch):
    """A model_boards entry with firmware boots the firmware lines it names when the VM names no
    model (C22L on W22L's K8AP: its own retail model, never the chip's US board), of the firmware's
    or the VM's standard; another line's firmware cannot take it, and the chip's own firmware keeps
    the default board."""
    k8 = ("k8ap", "mullet")
    s = targets.soc(k8)
    boards = (
        targets.ModelBoard("C22L-US", "atsc", "/etc/emulator/board-c22l-atsc.cmdline", ("C22L",)),
        targets.ModelBoard("C22L-EU", "dvb", "/etc/emulator/board-c22l-dvb.cmdline", ("C22L",)),
        targets.ModelBoard("FLEX", "atsc", "/etc/emulator/board-flex.cmdline"),
    )
    monkeypatch.setitem(targets.SOCS, "k8ap", s._replace(model_boards=boards))
    monkeypatch.delitem(targets.TARGET_SOCS, k8, raising=False)

    def fw(name, region):
        otaid = name.split("-", 1)[1]
        return plain_firmware(tmp_path, name, {"otaid": otaid, "region": region}, ["fonts"])

    c22l = fw("04.56.55.01-HE_DTV_C22L_AFAAATAA", "GLOBAL")
    w22l = fw("04.60.90.01-HE_DTV_W22L_AFAAATAA", "GLOBAL")
    assert targets.firmware_code(c22l) == "C22L"
    assert targets.board_model(k8, c22l) == "C22L-US"
    assert targets.board_model(k8, c22l, "dvb") == "C22L-EU"
    assert targets.board_broadcast(k8, c22l) == "atsc"
    assert not targets.boots_default_board(k8, c22l)
    assert targets.board_model(k8, w22l) is None
    assert targets.boots_default_board(k8, w22l)
    # the chip's other models stay a choice for any firmware; a line's board only for its own
    assert targets.board_model(k8, w22l, None, "FLEX") == "FLEX"
    assert targets.board_model(k8, c22l, None, "FLEX") == "FLEX"
    with pytest.raises(targets.Error, match="board of C22L firmware, not W22L"):
        targets.board_model(k8, w22l, None, "C22L-US")
    with pytest.raises(targets.Error, match="C22L firmware has no arib board"):
        targets.board_model(k8, c22l, "arib")
    # a firmware without model_id.json (before jhericurl) is known by its name's model code
    old = plain_firmware(tmp_path, "05.50.70.01-HE_DTV_C22L_AFAAATAA", None)
    assert targets.firmware_code(old) == "C22L"


def test_model_board_overrides(monkeypatch):
    """A model_boards entry's continent, inputs and amp_i2c are its board's (the NVM's area and
    input ports, the amplifier's SlaveCfg in mstar-utopia's i2c= word); an entry without them, and
    a VM of no model, keeps the chip's."""
    m2r = ("m2r", "dreadlocks2")
    s = targets.soc(m2r)
    boards = (
        targets.ModelBoard(
            "PJT",
            "dvb",
            "/etc/emulator/board-pjt.cmdline",
            ("W17Z",),
            (50, 24, 0),
            b"\x01\x02",
            0x0090,
        ),
        targets.ModelBoard("PLAIN", "dvb", "/etc/emulator/board-plain.cmdline", ("W17Y",)),
    )
    monkeypatch.setitem(targets.TARGET_SOCS, m2r, s._replace(model_boards=boards))
    assert targets.board_continent(m2r, "PJT") == (50, 24, 0)
    assert targets.board_inputs(m2r, "PJT") == b"\x01\x02"
    for model in ("PLAIN", None):
        assert targets.board_continent(m2r, model) == s.continent
        assert targets.board_inputs(m2r, model) == s.inputs
    words = targets.board_module_params(m2r, "mstar-utopia", None, "PJT")
    assert "i2c=micom:0x0452,nvm:0x00a0,amp:0x0090" in words
    assert "i2c=micom:0x0452,nvm:0x00a0,amp:0x0054" in targets.board_module_params(
        m2r, "mstar-utopia", None, "PLAIN"
    )
    assert (
        "i2c=micom:0x0452,nvm:0x00a0,amp:0x0090"
        in targets.module_params(m2r, None, None, None, "PJT")["mstar-utopia"]
    )
    assert (
        targets.module_params(m2r)["btmtk_usb"]
        == targets.module_params(m2r, None, None, None, "PJT")["btmtk_usb"]
    )
    with pytest.raises(targets.Error, match="no board for model"):
        targets.board_continent(m2r, "NONE")


def test_model_board_override_keys():
    """The table's model_boards take continent, inputs and amp_i2c, each optional."""
    t = targets._model_boards(
        "x",
        {
            "A": {"broadcast": "dvb", "board": "/b", "continent": [80, 25, 0], "amp_i2c": 0x90},
            "B": {"broadcast": "atsc", "board": "/c", "inputs": [1, 2]},
        },
    )
    assert t[0].continent == (80, 25, 0) and t[0].inputs is None and t[0].amp_i2c == 0x90
    assert t[1].continent is None and t[1].inputs == b"\x01\x02" and t[1].amp_i2c is None


def test_real_amp_overrides_reach_a_module():
    """Every amp_i2c in the tree's tables replaces an amp: device of one of the chip's modules."""
    for t in targets.TARGETS:
        for e in targets.soc(t).model_boards:
            if e.amp_i2c is None:
                continue
            got = [
                w
                for m in targets.soc(t).modules
                for w in targets.board_module_params(t, m.name, None, e.model)
            ]
            assert f"amp:0x{e.amp_i2c:04x}" in ",".join(got), (t, e.model)


def test_global_and_plain_pak_names(tmp_path):
    """A global build may name a pak plain where its release says -global, or the reverse: C22L's
    fonts.pak on mullet (fonts-global), C23L's fonts-global.pak on number1 (fonts)."""
    c22l = plain_firmware(tmp_path, "c22l", None, ["fonts", "otncabi-global", "bsppart"])
    paks = targets.pak_files(("k8ap", "mullet"), c22l)
    assert "fonts" in paks and "fonts-global" not in paks and "otncabi-global" in paks
    c23l = plain_firmware(tmp_path, "c23l", None, ["fonts-global", "otncabi-global"])
    paks = targets.pak_files(("kf23f", "number1"), c23l)
    assert "fonts-global" in paks and "fonts" not in paks
    jp = plain_firmware(tmp_path, "jp", None, ["otncabi-arib", "fonts-arib"])
    paks = targets.pak_files(("k8hp", "mullet"), jp)
    assert "otncabi-arib" in paks and "fonts-arib" in paks


def test_model_codes():
    """probe.model_of reads the model code of every device type's OTA id: TVs' _DTV_, SimpleSmart's
    _LCD_, projectors' _PJT_, monitors' _MNT_ and hotel sets' _IDD_."""
    for name, code in (
        ("04.56.55.01-HE_DTV_C22L_AFAAATAA", "C22L"),
        ("04.10.06.01-HE_LCD_SS1A_AFAAAIAA", "SS1A"),
        ("03.00.41.01-HE_PJT_W20Z_AAAAAAAA", "W20Z"),
        ("03.30.51.01-HE_MNT_S23Y_AAAAGLAA", "S23Y"),
        ("08.67.40.01-HE_IDD_H20H_AHAAABST", "H20H"),
    ):
        assert probe.model_of(name) == code
    assert probe.model_of("notes") is None


def _table_with(tmp_path, text):
    """guest/targets copied with text appended to k6lp-jhericurl.toml, loaded"""
    d = tmp_path / "targets"
    shutil.copytree(targets.TARGETS_DIR, d, ignore=shutil.ignore_patterns("facts", "meson.build"))
    with open(d / "k6lp-jhericurl.toml", "a") as f:
        f.write(text)
    return targets.load(str(d))


def test_line_release(tmp_path, monkeypatch):
    """A target file's [lines.<code>] replaces release keys for a firmware line of the target (its
    own partition map), over the target's release row; release(target, fw) takes it for a firmware
    of that model code and the target's row for any other."""
    k6 = ("k6lp", "jhericurl")
    t = _table_with(tmp_path, '\n[lines.W20L]\npartmap = "kisscurl"\n')
    own = t["LINE_RELEASES"][(k6, "W20L")]
    assert own.partmap == t["RELEASES"]["kisscurl"].partmap
    assert own.paks == t["TARGET_RELEASES"][k6].paks  # the rest is the target's row
    assert own.pointer_wakeup
    with pytest.raises(targets.Error, match=r"lines\.W99X: W99X is not one of its models"):
        _table_with(tmp_path / "b", '\n[lines.W99X]\npartmap = "kisscurl"\n')
    with pytest.raises(targets.Error, match="lines.W20L: base"):
        _table_with(tmp_path / "c", '\n[lines.W20L]\nbase = "kisscurl"\n')

    monkeypatch.setitem(targets.LINE_RELEASES, (k6, "W20P"), own)
    w20p = plain_firmware(
        tmp_path, "04.74.00.01-HE_DTV_W20P_AFADATAA",
        {"otaid": "HE_DTV_W20P_AFADATAA", "region": "ATSC"}, ["bsppart-atsc"],
    )  # fmt: skip
    w20l = plain_firmware(
        tmp_path, "04.63.25.01-HE_DTV_W20L_AFAAJAAA",
        {"otaid": "HE_DTV_W20L_AFAAJAAA", "region": "ARIB"}, ["bsppart-arib"],
    )  # fmt: skip
    assert targets.release(k6, w20p).partmap == own.partmap
    assert targets.release(k6, w20l).partmap == targets.release(k6).partmap
    assert targets.release(k6).partmap != own.partmap
