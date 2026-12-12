# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What a VM's prepare saves and what a start reads back (board/prepare.py, its module docstring's
file list): the EEPROM image and LLS's records beside prepared.json, the panel's refresh, the
modules' derived parameters and share files, and the board devices lgemu is given (the light
sensor, the ToF motion sensor, the gaming LED micom, the TEE) from the board's own tool options.

The formats of the devices are those of the targets' own documentation (light_dev: "light<type>:
bus:addr", the type by digitalEye; tof_dev: "tof:bus:addr"; led_micom_dev: "ledmicom:bus:addr";
tee_device: "tee=1"), the file names those of the module docstring. The chip and its tool options
are faked; the tree, the record, the files and Prepared are real."""

import json
import os
from unittest import mock

import pytest
from beanjar import paths
from beanjar.board import lls, nvm, partmap, prepare
from beanjar.firmware import targets
from launchkit import fake_partmap_build, fake_tree, net

IMAGE = bytes(range(256)) * (nvm.SIZE // 256)
RECORDS = "db system 256 128 0 96 0 4 deadbeef 27021920\nitem system debugstatus 4 36 00\n"


@pytest.fixture
def board(tmp_path):
    top, fw, state = fake_tree(str(tmp_path / "t"))
    tree = paths.Tree(top)
    run = tmp_path / "vm" / "run"
    env = dict(FW=fw, STATE=state, **net("direct"), SLOT="1", RUN_DIR=str(run), SERIAL="S1")
    build = fake_partmap_build(str(tmp_path / "map.img"))
    chip = nvm.Chip(IMAGE, RECORDS, "a note", 120)
    state = {"chip": chip, "env": env, "tree": tree, "dir": tmp_path / "vm" / "prepared"}
    with (
        mock.patch.object(partmap, "build", build),
        mock.patch.object(nvm, "new_chip", lambda *a, **k: state["chip"]),
    ):
        yield state


def job(b, **env):
    return prepare.Job(dict(b["env"], **env), b["tree"])


def made(b, **env):
    return prepare.make(job(b, **env), lambda line: None)


def record(b):
    return json.loads((b["dir"] / "prepared.json").read_text())


# -- the EEPROM image, LLS's records and the panel


def test_chip_is_saved_and_read_back(board):
    prepared = made(board)
    assert (board["dir"] / "eeprom.img").read_bytes() == IMAGE
    assert (board["dir"] / "records.txt").read_text() == RECORDS
    rec = record(board)
    assert (rec["eeprom.img"], rec["records.txt"], rec["eeprom_note"], rec["panel_hz"]) == (
        True,
        True,
        "a note",
        120,
    )
    # a start's reading of it: the chip's parts and the panel's refresh as saved
    assert prepared.chip == nvm.Chip(IMAGE, RECORDS, "a note")
    assert prepared.panel_hz == 120
    assert prepare.Prepared(job(board), rec).chip.image == IMAGE


def test_chip_without_records_or_a_panel_rate(board):
    board["chip"] = nvm.Chip(IMAGE, None, None)
    prepared = made(board)
    assert sorted(os.listdir(board["dir"])) == ["eeprom.img", "partinfo.img", "prepared.json"]
    assert "records.txt" not in record(board)
    assert record(board)["panel_hz"] == 60
    assert prepared.chip == nvm.Chip(IMAGE, None, None)
    assert (
        prepared.panel_hz == prepare.DEFAULT_PANEL_HZ == 60
    )  # a 60 Hz panel where none is decoded


def test_a_vm_without_an_eeprom_image_saves_none(board):
    board["chip"] = nvm.Chip(None, None, "no chip on this board")
    prepared = made(board)
    assert not (board["dir"] / "eeprom.img").exists()
    assert prepared.chip.image is None
    assert prepared.chip.note == "no chip on this board"
    assert prepare.stale(job(board)) is None


def test_missing_saved_files_make_the_record_stale(board):
    made(board)
    (board["dir"] / "records.txt").unlink()
    assert prepare.stale(job(board)) == "missing its records.txt"
    made(board)
    (board["dir"] / "partinfo.img").unlink()
    assert prepare.stale(job(board)) == "missing its partinfo.img"


def test_saving_replaces_the_old_data_as_a_whole(board):
    made(board)
    board["chip"] = nvm.Chip(IMAGE, None, None)
    made(board)
    assert not (board["dir"] / "records.txt").exists(), "nothing of the old data stays"
    assert not (board["dir"].parent / "prepared.new").exists()


def test_local_key_is_recorded(board):
    with mock.patch.object(lls, "local_key", return_value="joystick") as key:
        made(board)
    assert record(board)["local_key"] == "joystick"
    assert key.call_args.args[1] == ("h13", "afro")  # the board's own target
    assert prepare.Prepared(job(board), record(board)).local_key == "joystick"


def test_local_key_failure_names_the_option(board):
    with (
        mock.patch.object(lls, "local_key", side_effect=lls.Error("no table")),
        pytest.raises(prepare.Error, match="the model's local key option: no table"),
    ):
        made(board)
    assert not board["dir"].exists()


# -- what the modules are given


def test_derived_parameters_and_files_round_trip(board, tmp_path):
    src = tmp_path / "mmap.bin"
    src.write_bytes(b"\x01\x02")
    with (
        mock.patch.object(
            targets, "derived_params", return_value={"lgemu": ("a=1", "b=2"), "rtk": ("c=3",)}
        ),
        mock.patch.object(targets, "derived_files", return_value={"mmap.bin": str(src)}),
    ):
        prepared = made(board)
    # lists in the JSON, tuples for a start
    assert record(board)["derived_params"]["rtk"] == ["c=3"]
    assert prepared.derived_params["lgemu"] == ("a=1", "b=2")
    assert prepared.derived_params["rtk"] == ("c=3",)
    assert prepared.derived_files == {"mmap.bin": str(src)}
    # a file the words were made from makes the record stale when it changes
    assert prepare.stale(job(board)) is None
    src.write_bytes(b"\x01\x02\x03")
    assert prepare.stale(job(board)).startswith("made from other files (mmap.bin")


def test_a_relative_derived_file_is_in_the_prepared_directory(board):
    rec = {"derived_files": {"webos-verity-certs": "webos-verity-certs"}}
    got = prepare.Prepared(job(board), rec)
    assert got.derived_files == {"webos-verity-certs": str(board["dir"] / "webos-verity-certs")}
    assert got.derived_params == {}
    assert got.partmap == str(board["dir"] / "partinfo.img")


def test_a_board_without_board_data_has_no_partition_map(board):
    got = prepare.Prepared(job(board), {"board_data": False})
    assert got.partmap is None
    assert got.chip == nvm.Chip(None, None, None)
    assert got.macadr is None


def test_derived_parameter_errors_are_prepare_errors(board):
    with (
        mock.patch.object(targets, "derived_params", side_effect=targets.Error("no table")),
        pytest.raises(prepare.Error, match="no table"),
    ):
        made(board)
    with (
        mock.patch.object(targets, "tee_device", side_effect=targets.Error("cannot list")),
        pytest.raises(prepare.Error, match="cannot list"),
    ):
        made(board)


def test_the_tee_is_lgemus(board):
    with mock.patch.object(targets, "tee_device", return_value=("tee=1",)):
        prepared = made(board)
    assert prepared.derived_params["lgemu"] == ("tee=1",)


def test_the_firmware_lines_own_parameters_are_added(board):
    with mock.patch.object(
        targets, "firmware_module_params", return_value={"lgemu": ("x=1",), "rtk": ("y=2",)}
    ):
        prepared = made(board)
    assert prepared.derived_params["lgemu"] == ("x=1",)
    assert prepared.derived_params["rtk"] == ("y=2",)


# -- the board's devices, from its tool options


def with_buses(light=None, tof=None, micom=None):
    real = targets.soc
    return mock.patch.object(
        targets,
        "soc",
        lambda t: real(t)._replace(light_bus=light, tof_bus=tof, led_micom_bus=micom),
    )


def options(eye=None, motion=None, tool=None):
    return (
        mock.patch.object(lls, "digital_eye", return_value=eye),
        mock.patch.object(lls, "motion_sensor", return_value=motion),
        mock.patch.object(lls, "tool_type", return_value=tool),
    )


def devices(b, buses, **opts):
    p1, p2, p3 = options(**opts)
    with with_buses(**buses), p1, p2, p3:
        return made(b).derived_params.get("lgemu", ())


def test_every_device_the_options_name(board):
    got = devices(
        board,
        dict(light=5, tof=6, micom=7),
        eye="rgb_sensor",
        motion="ToF_TBD_22Y",
        tool="LX3Q",
    )
    assert got == ("i2c_dev=light2:5:0x10", "i2c_dev=tof:6:0x41", "i2c_dev=ledmicom:7:0x09")


def test_light_sensor_type_follows_digital_eye(board):
    assert devices(board, dict(light=3), eye="eye_sensor") == ("i2c_dev=light1:3:0x10",)
    assert devices(board, dict(light=3), eye="OTP_eyeSensor") == ("i2c_dev=light2:3:0x10",)


@pytest.mark.parametrize(
    "opts",
    [
        dict(eye="off", motion="CAM_ART&R2_21Y", tool="C2"),
        dict(eye=None, motion=None, tool=None),
        dict(eye="off", motion=True, tool=None),
    ],
)
def test_options_naming_no_device_add_none(board, opts):
    assert devices(board, dict(light=5, tof=6, micom=7), **opts) == ()


def test_a_chip_without_the_channel_is_not_asked(board):
    p1, p2, p3 = options(eye="eye_sensor", motion="ToF_TBD_22Y", tool="LX3Q")
    with with_buses(), p1 as eye, p2 as motion, p3 as tool:
        got = made(board).derived_params.get("lgemu", ())
    assert got == ()
    assert not (eye.called or motion.called or tool.called)


@pytest.mark.parametrize(
    "fn,bus,text",
    [
        ("digital_eye", dict(light=1), "the model's light sensor option"),
        ("motion_sensor", dict(tof=1), "the model's motion sensor option"),
        ("tool_type", dict(micom=1), "the model's tool type"),
    ],
)
def test_option_failures_name_the_option(board, fn, bus, text):
    p1, p2, p3 = options()
    with (
        with_buses(**bus),
        p1,
        p2,
        p3,
        mock.patch.object(lls, fn, side_effect=lls.Error("boom")),
        pytest.raises(prepare.Error, match=f"{text}: boom"),
    ):
        made(board)
    assert not board["dir"].exists(), "a failed prepare saves nothing"


def test_devices_join_the_other_lgemu_words(board):
    """The device entries come after the words the table and the firmware gave, in one lgemu list."""
    p1, p2, p3 = options(eye="eye_sensor")
    with (
        with_buses(light=2),
        p1,
        p2,
        p3,
        mock.patch.object(targets, "derived_params", return_value={"lgemu": ("a=1",)}),
        mock.patch.object(targets, "tee_device", return_value=("tee=1",)),
    ):
        got = made(board).derived_params["lgemu"]
    assert got == ("a=1", "tee=1", "i2c_dev=light1:2:0x10")
