# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The EEPROM of a release whose chip beanjar does not program with records (NetCast 4, 4.5,
SimpleSmart; nvm._prepare_unrecorded, nvm.factory_chip, nvm.new_chip's branches), with the made-up
RELEASE of test_nvmfactory.py standing in for the firmware's (unsquashfs faked).

The chip is 32 KiB. A release that keeps a debug status byte (Nvm.debug_status_offset) has it, and
only it, brought to the VM's mode on a programmed chip: whole-file comparisons below."""

import importlib.util
import os
import subprocess
from types import SimpleNamespace
from unittest import mock

import pytest
from beanjar.board import nvm, nvmfactory
from beanjar.firmware import targets

# the made-up RELEASE and its writers' code, shared with test_nvmfactory.py
_spec = importlib.util.spec_from_file_location(
    "nvmfactory_fixture", os.path.join(os.path.dirname(__file__), "test_nvmfactory.py")
)
t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t)
debug, release = t.debug, t.release

NC45 = ("lm14", "netcast45")  # debug status 0x18A: 0 DEBUG, 1 EVENT, 2 RELEASE
NC4 = ("h13", "netcast4")  # the same byte: 3, 4, 5
SIMPLE = ("h13", "simplesmart")  # no debug status byte, no factory fields
NOOP = lambda _: None  # noqa: E731


def chip_file(tmp_path, data):
    p = tmp_path / "eeprom.img"
    p.write_bytes(data)
    return str(p)


def diff(a, b):
    return [i for i in range(len(a)) if a[i] != b[i]]


def test_the_releases_are_unrecorded():
    for t in (NC45, NC4, SIMPLE):
        n = targets.release(t).nvm
        assert n.records is None and not n.lls
    assert targets.release(SIMPLE).nvm.debug_status_offset is None


def test_blank_chip_takes_the_prepared_image_whole(tmp_path):
    img = chip_file(tmp_path, bytes(nvm.SIZE))
    new = bytes(range(256)) * (nvm.SIZE // 256)
    said = []
    nvm.prepare(img, NC45, nvm.Chip(new, None, None), say=said.append)
    assert open(img, "rb").read() == new
    assert "factory leaves" in said[-1]


def test_blank_chip_without_prepared_image_becomes_erased(tmp_path):
    img = chip_file(tmp_path, bytes(nvm.SIZE))
    said = []
    nvm.prepare(img, SIMPLE, nvm.Chip(None, None, None), say=said.append)
    assert open(img, "rb").read() == b"\xff" * nvm.SIZE
    assert "not programmed" in said[-1]


@pytest.mark.parametrize("target", [NC45, NC4, SIMPLE])
def test_wrong_size_is_refused_and_left_alone(tmp_path, target):
    for data in (b"", b"\x00" * 100, b"\x01" * (nvm.SIZE - 1)):
        img = chip_file(tmp_path, data)
        with pytest.raises(nvm.Error, match="not"):
            nvm.prepare(img, target, nvm.Chip(None, None, None), say=NOOP)
        assert open(img, "rb").read() == data


@pytest.mark.parametrize(
    "target,values", [(NC45, (0, 1, 2)), (NC4, (3, 4, 5))], ids=["netcast45", "netcast4"]
)
def test_programmed_chip_changes_only_its_debug_byte(tmp_path, target, values):
    before = bytes((i * 5 + 1) & 0xFE for i in range(nvm.SIZE))  # never 0xFF, never blank
    for mode, value in zip((3, 4, 5), values):
        img = chip_file(tmp_path, before)
        nvm.prepare(img, target, nvm.Chip(None, None, None), debug_mode=mode, say=NOOP)
        after = open(img, "rb").read()
        assert len(after) == nvm.SIZE
        assert after[0x18A] == value
        assert diff(before, after) in ([], [0x18A])


def test_programmed_chip_with_the_right_mode_is_not_rewritten(tmp_path):
    img = chip_file(tmp_path, b"\x01" * nvm.SIZE)
    n = targets.release(NC45).nvm
    data = bytearray(b"\x01" * nvm.SIZE)
    data[0x18A] = n.debug_status_values[1]
    open(img, "wb").write(data)
    os.utime(img, (1, 1))
    said = []
    nvm.prepare(img, NC45, nvm.Chip(None, None, None), debug_mode=4, say=said.append)
    assert said == []
    assert os.stat(img).st_mtime == 1, "not written at all"


def test_programmed_chip_without_a_mode_follows_the_board(tmp_path):
    board = int(nvm.board_params(NC45)["debugMode"])
    img = chip_file(tmp_path, b"\x01" * nvm.SIZE)
    nvm.prepare(img, NC45, nvm.Chip(None, None, None), say=NOOP)
    assert open(img, "rb").read()[0x18A] == targets.release(NC45).nvm.debug_status_values[board - 3]


def test_release_without_a_debug_byte_keeps_a_programmed_chip(tmp_path):
    data = b"\x07" * nvm.SIZE
    img = chip_file(tmp_path, data)
    nvm.prepare(img, SIMPLE, nvm.Chip(None, None, None), debug_mode=4, say=NOOP)
    assert open(img, "rb").read() == data


def test_erased_chip_made_without_records_is_then_a_programmed_one(tmp_path):
    """The 0xFF chip a no-records start leaves is not blank: the next start syncs only its debug
    byte, the firmware's own defaults stay."""
    img = chip_file(tmp_path, bytes(nvm.SIZE))
    nvm.prepare(img, NC45, nvm.Chip(None, None, None), say=NOOP)
    erased = open(img, "rb").read()
    nvm.prepare(img, NC45, nvm.Chip(None, None, None), debug_mode=5, say=NOOP)
    assert diff(erased, open(img, "rb").read()) == [0x18A]


# factory_chip: the new chip from the firmware's own RELEASE


def unsquashfs(data=None, rc=0, err=b""):
    def run(argv, **kw):
        assert argv[0] == "unsquashfs" and argv[-1] == "RELEASE"
        return SimpleNamespace(returncode=rc, stdout=data or b"", stderr=err)

    return run


def factory(data, mode, tmp_path, rc=0, err=b""):
    n = targets.release(NC45).nvm
    fw = tmp_path / "fw"
    fw.mkdir(exist_ok=True)
    (fw / "lgap.pak").write_bytes(b"not lz4p")
    with mock.patch.object(subprocess, "run", unsquashfs(data, rc, err)):
        return nvm.factory_chip(str(fw), n, mode)


@pytest.mark.parametrize("mode,value", [(3, 0), (4, 1), (5, 2)])
def test_factory_chip_is_erased_but_the_firmwares_fields(tmp_path, mode, value):
    image = factory(release(), mode, tmp_path)
    expected = bytearray(b"\xff" * nvm.SIZE)
    expected[0x10:0x14] = bytes.fromhex("18011020")  # the first-boot marker (test_nvmfactory)
    expected[0x734:0x73A] = bytes.fromhex("070000000000")
    expected[0x73C:0x741] = bytes.fromhex("0700000000")
    expected[0x18A] = value
    assert image == bytes(expected)


def test_factory_chip_refuses_a_release_whose_debug_status_differs(tmp_path):
    funcs = {
        "DDI_NVM_Read": (t.READ, [0xE12FFF1E]),
        "DDI_NVM_Write": (t.WRITE, [0xE12FFF1E]),
        "DDI_NVM_FinishFirstBootUp": (t.FINISH, t.finish()),
        "DDI_NVM_InitPreserveDB": (t.PRESERVE, t.preserve()),
        "OSA_MD_GetDebugStatus": (t.DEBUG, debug(3)),  # up to 3, the release's says 2
    }
    with pytest.raises(nvm.Error, match="not the release's"):
        factory(release(funcs), 3, tmp_path)


def test_factory_chip_refuses_what_is_not_a_release(tmp_path):
    with pytest.raises(nvm.Error, match="EEPROM factory fields"):
        factory(b"not an elf file at all", 3, tmp_path)
    with pytest.raises(nvm.Error, match="EEPROM factory fields"):
        factory(b"", 3, tmp_path)


def test_factory_chip_reports_a_failed_read(tmp_path):
    with pytest.raises(nvm.Error, match=r"lgap\.pak:/RELEASE: no such file"):
        factory(None, 3, tmp_path, rc=1, err=b"no such file\n")
    with pytest.raises(nvm.Error, match="not read"):
        factory(None, 3, tmp_path, rc=1)


# new_chip's branches for these releases


def test_new_chip_with_factory_fields_uses_the_vms_mode_else_the_boards(tmp_path):
    with mock.patch.object(nvm, "factory_chip", return_value=b"chip") as fc:
        assert nvm.new_chip("fw", NC45, debug_mode=4) == nvm.Chip(b"chip", None, None)
        assert fc.call_args[0][2] == 4
        nvm.new_chip("fw", NC45)
        assert fc.call_args[0][2] == int(nvm.board_params(NC45)["debugMode"])


def test_new_chip_without_records_or_factory_is_blank():
    assert nvm.new_chip("fw", SIMPLE) == nvm.Chip(None, None, None)


def test_new_chip_surfaces_a_firmware_whose_factory_fields_are_refused(tmp_path):
    with (
        mock.patch.object(nvm, "factory_chip", side_effect=nvm.Error("EEPROM factory fields: x")),
        pytest.raises(nvm.Error, match="EEPROM factory fields"),
    ):
        nvm.new_chip("fw", NC45)


# the factory fields' own bounds (nvmfactory.image)


def test_nvmfactory_image_refuses_a_field_past_the_chip():
    """RELEASE's constants put fields at 0x10, 0x18A and 0x734-0x740: a chip smaller than that is
    refused, not grown or cut."""
    for size in (0x100, 0x18B, 0x740, 0x300):
        with pytest.raises(nvmfactory.Error, match="past the chip"):
            nvmfactory.image(release(), size, 0)
    assert len(nvmfactory.image(release(), 0x741, 0)) == 0x741


def test_nvmfactory_image_never_changes_the_chip_size():
    for size in (0x741, 0x1000, nvm.SIZE):
        assert len(nvmfactory.image(release(), size, 2)) == size


# replace_serial (a clone's EEPROM): the serial field is 17 bytes, NUL padded


def test_replace_serial_only_whole_padded_fields():
    old, new = "MADEUPOLD01", "MADEUPNEW99"
    field = lambda s: s.encode().ljust(17, b"\0")  # noqa: E731
    image = b"\xaa" * 5 + field(old) + b"\xbb" * 5 + field(old) + b"\xcc" * 3 + old.encode() + b"Z"
    out, count = nvm.replace_serial(image, old, new)
    assert count == 2
    assert out == (
        b"\xaa" * 5 + field(new) + b"\xbb" * 5 + field(new) + b"\xcc" * 3 + old.encode() + b"Z"
    )
    assert len(out) == len(image)


@pytest.mark.parametrize("old,new", [("", "X"), ("X", ""), ("A" * 17, "B"), ("A", "B" * 17)])
def test_replace_serial_refuses_what_cannot_be_a_field(old, new):
    image = b"\x00" * 64
    assert nvm.replace_serial(image, old, new) == (image, 0)
