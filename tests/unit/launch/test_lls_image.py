# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the LLS EEPROM writers may change (lls.py, nvm.prepare_lls): the debug-status write to an
existing chip, and the first-boot generators (lls.generate, lls.generate_nyx) with the firmware's
programs faked.

The probe's output format is its own source's (guest/helpers/lls/lls-probe.c, printf "db ..." and
"item ..."), the placement rules those of lls.place's docstring (initPlugInDB: the record, then its
mark, an erased chip's 0xFF elsewhere). The chips here are made-up: each byte of a DB is a pattern of
its position, so a write that lands one byte off shows in a whole-image comparison. The debug-status
tests compare the whole 32 KiB image before and after; only the item's bytes may differ."""

import os
from types import SimpleNamespace
from unittest import mock

import pytest
from beanjar.board import lls, nvm

SYSTEM = (0x100, 0x80, 0x60)  # offset, region, record size of the made-up system DB
FACTORY = (0x400, 0x200, 0x100)
MARK = "27021920"
FMARK = "31071920"
ITEM_AT, ITEM_SIZE = 4, 36  # the system DB's debugstatus item (lls.py docstring, 4.)


def pattern(n, salt):
    return bytes((i * 7 + salt) & 0xFE for i in range(n))  # never 0xFF: stands out from erased


def db_line(name, geom, magic, salt):
    offset, region, size = geom
    record = bytes.fromhex(magic) + pattern(size, salt)[4:]
    return f"db {name} {offset} {region} 0 {size} 0 4 {record.hex()} {magic}\n"


RECORDS = db_line("system", SYSTEM, MARK, 1) + db_line("factory", FACTORY, FMARK, 3)


def item_line(byte, db="system", item="debugstatus", at=ITEM_AT, size=ITEM_SIZE):
    return f"item {db} {item} {at} {size} {(bytes([byte]) * size).hex()}\n"


def chip():
    return lls.place(lls.parse_records(RECORDS))


def diff(a, b):
    return [i for i in range(len(a)) if a[i] != b[i]]


def test_debug_status_changes_only_its_item():
    before = chip()
    after = lls.debug_status_item(before, RECORDS + item_line(0x42))
    assert len(after) == lls.SIZE
    base = SYSTEM[0] + ITEM_AT
    assert after[base : base + ITEM_SIZE] == b"\x42" * ITEM_SIZE
    # nothing else of the 32 KiB: the DB's mark, its other items, the factory DB, the erased rest
    assert diff(before, after) == list(range(base, base + ITEM_SIZE))


def test_debug_status_twice_and_back():
    first = chip()
    base = SYSTEM[0] + ITEM_AT
    a = lls.debug_status_item(first, RECORDS + item_line(0x42))
    assert lls.debug_status_item(a, RECORDS + item_line(0x42)) == a
    back = lls.debug_status_item(a, RECORDS + item_line(0x11))
    assert back[base : base + ITEM_SIZE] == b"\x11" * ITEM_SIZE
    assert diff(first, back) == list(range(base, base + ITEM_SIZE))


def test_debug_status_picks_the_system_item_only():
    text = (
        RECORDS
        + item_line(0x20, db="factory", item="debugstatus")
        + item_line(0x21, db="system", item="other")
        + item_line(0x42)
    )
    after = lls.debug_status_item(chip(), text)
    assert diff(chip(), after) == list(range(0x104, 0x104 + ITEM_SIZE))
    assert set(after[0x104 : 0x104 + ITEM_SIZE]) == {0x42}


@pytest.mark.parametrize(
    "extra",
    [
        "",  # no item
        item_line(0x42) + item_line(0x43),  # two: ambiguous
        item_line(0x42, db="factory"),  # another DB's
    ],
)
def test_debug_status_needs_exactly_one_system_item(extra):
    with pytest.raises(lls.Error, match="no system debugstatus"):
        lls.debug_status_item(chip(), RECORDS + extra)


@pytest.mark.parametrize(
    "at,data",
    [
        (2, b"A" * ITEM_SIZE),  # into the valid mark (bytes 0-3)
        (SYSTEM[2] - ITEM_SIZE + 1, b"A" * ITEM_SIZE),  # one byte past the record
        (ITEM_AT, b"A" * (ITEM_SIZE - 1)),  # data not the item's size
    ],
)
def test_debug_status_outside_its_item_is_refused(at, data):
    text = RECORDS + f"item system debugstatus {at} {ITEM_SIZE} {data.hex()}\n"
    with pytest.raises(lls.Error, match="not in the record"):
        lls.debug_status_item(chip(), text)


def test_debug_status_last_byte_of_the_record_is_allowed():
    at = SYSTEM[2] - ITEM_SIZE
    after = lls.debug_status_item(chip(), RECORDS + item_line(0x42, at=at))
    assert diff(chip(), after) == list(range(SYSTEM[0] + at, SYSTEM[0] + SYSTEM[2]))


def test_place_items_writes_each_item_at_its_own_db():
    recs = lls.parse_records(RECORDS)
    before = lls.place(recs)
    items = lls.parse_items(
        item_line(0x42) + item_line(0x55, db="factory", item="modelname", at=8, size=4)
    )
    after = lls.place_items(before, recs, items)
    assert set(diff(before, after)) == set(range(0x104, 0x104 + ITEM_SIZE)) | set(
        range(0x408, 0x40C)
    )


def test_place_items_does_not_modify_its_input():
    recs = lls.parse_records(RECORDS)
    before = bytearray(lls.place(recs))
    saved = bytes(before)
    lls.place_items(before, recs, lls.parse_items(item_line(0x42)))
    assert bytes(before) == saved


def test_parse_items_refuses_a_short_line():
    with pytest.raises(lls.Error, match="probe"):
        lls.parse_items("item system debugstatus 4\n")


# prepare_lls: the VM's chip file


def prepared(tmp_path, image):
    img = tmp_path / "eeprom.img"
    img.write_bytes(image)
    return str(img)


def test_prepare_lls_rewrites_only_the_debug_item_of_the_file(tmp_path):
    before = chip()
    img = prepared(tmp_path, before)
    records = RECORDS + item_line(0x42)
    nvm.prepare_lls(
        img, ("h13", "afro"), nvm.Chip(None, records, None), debug_mode=4, say=lambda _: None
    )
    after = open(img, "rb").read()
    assert len(after) == nvm.SIZE
    assert diff(before, after) == list(range(0x104, 0x104 + ITEM_SIZE))
    assert open(img + ".debugmode").read() == "4\n"


def test_prepare_lls_fault_leaves_the_chip_and_sidecar(tmp_path):
    before = chip()
    img = prepared(tmp_path, before)
    with pytest.raises(nvm.Error, match="debug status"):
        nvm.prepare_lls(img, ("h13", "afro"), nvm.Chip(None, RECORDS, None), debug_mode=4)
    assert open(img, "rb").read() == before
    assert not os.path.exists(img + ".debugmode")


def test_prepare_lls_wrong_size_is_refused_untouched(tmp_path):
    img = prepared(tmp_path, b"\x01" * 100)
    with pytest.raises(nvm.Error, match="not"):
        nvm.prepare_lls(img, ("h13", "afro"), nvm.Chip(None, RECORDS, None), debug_mode=4)
    assert open(img, "rb").read() == b"\x01" * 100


def test_prepare_lls_blank_chip_takes_the_prepared_image_whole(tmp_path):
    img = prepared(tmp_path, bytes(nvm.SIZE))
    new = chip()
    nvm.prepare_lls(img, ("h13", "afro"), nvm.Chip(new, RECORDS, None), say=lambda _: None)
    assert open(img, "rb").read() == new


def test_prepare_lls_blank_chip_without_prepared_data_stays_blank(tmp_path):
    img = prepared(tmp_path, bytes(nvm.SIZE))
    with pytest.raises(nvm.Error, match="no chip"):
        nvm.prepare_lls(img, ("h13", "afro"), nvm.Chip(None, RECORDS, None))
    assert open(img, "rb").read() == bytes(nvm.SIZE)


# the generators, with the firmware's programs faked

CMDLINE = "debugMode=3 modelName=FAKEMODEL serialNum=FAKESERIAL ToolOpt=7:8"


class Fake:
    """Stand-ins for the probe and the sandbox: what each firmware program prints."""

    def __init__(self, tmp_path, probe_out):
        self.probe_out = probe_out
        self.calls = []
        self.preload_needed = False
        exe = tmp_path / "lls-probe"
        exe.write_bytes(b"probe")
        self.exe = str(exe)

    def run(self, sysroot, cmdline, tmp, argv, tree=None, extra_env=None, bindir=None, timeout=120):
        self.calls.append((argv, extra_env))
        if argv[0].endswith(("nyx-option-gen", "hw-option-gen")):
            rel = "nyx/tv.nyx.json" if "nyx" in argv[0] else "hwoption/tv.hw.json"
            p = os.path.join(tmp, "var/run/tvconfig", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write('{"made": "up"}')
            return 0, "", ""
        if self.preload_needed and extra_env is None:
            return 1, "", "cannot dynamically load position-independent executable"
        return 0, self.probe_out, ""


@pytest.fixture
def fake(tmp_path):
    f = Fake(tmp_path, RECORDS + item_line(0x42))
    rel = SimpleNamespace(nvm=SimpleNamespace(lls="/usr/lib/libfakells.so"))
    with (
        mock.patch.object(lls, "probe", lambda tree=None, preload=False: f.exe),
        mock.patch.object(lls, "_large_pages", return_value=False),
        mock.patch.object(lls, "_helpers"),
        mock.patch.object(lls, "_osinfo", return_value=None),
        mock.patch.object(lls, "_run", f.run),
        mock.patch.object(lls.targets, "release", return_value=rel),
    ):
        f.work = str(tmp_path / "work")
        os.makedirs(f.work)
        yield f


def failing(fake, program, rc):
    """A _run that fails the program whose path ends program, as fake otherwise."""

    def run(sysroot, cmdline, tmp, argv, *a, **k):
        if argv[0].endswith(program):
            return rc, "", "boom"
        return fake.run(sysroot, cmdline, tmp, argv, *a, **k)

    return run


def test_generate_image_is_erased_but_records_and_items(fake):
    image, out, jsons = lls.generate(None, ("h13", "afro"), CMDLINE, fake.work)
    expected = bytearray(chip())
    expected[0x104 : 0x104 + ITEM_SIZE] = b"\x42" * ITEM_SIZE
    assert image == bytes(expected)
    assert out == fake.probe_out
    assert set(jsons) == {"tv.nyx.json", "tv.hw.json"}
    # outside both DBs the chip stays erased
    for lo, hi in ((0, 0x100), (0x180, 0x400), (0x600, lls.SIZE)):
        assert set(image[lo:hi]) == {0xFF}


def test_generate_probe_gets_the_boards_items(fake):
    lls.generate(None, ("h13", "afro"), CMDLINE, fake.work, country="CAN")
    argv, _ = fake.calls[-1]
    assert argv[0].endswith("probe/lls-probe")
    assert argv[1:] == ["/usr/lib/libfakells.so", *lls._board_items(CMDLINE, "CAN")]
    assert argv[2:4] == ["debugstatus", "3"]
    assert [a for a in argv if a.startswith("toolOption")] == [
        "toolOption1Value",
        "toolOption2Value",
    ]


def test_generate_retries_with_preload_when_pie_is_refused(fake):
    fake.preload_needed = True
    image, _, _ = lls.generate(None, ("h13", "afro"), CMDLINE, fake.work)
    assert fake.calls[-1][1] == {"LD_PRELOAD": "/probe/lls-probe.so"}
    assert len(image) == lls.SIZE


def test_generate_refuses_a_failed_generator(fake):
    with (
        mock.patch.object(lls, "_run", failing(fake, "hw-option-gen", 3)),
        pytest.raises(lls.Error, match="exit 3"),
    ):
        lls.generate(None, ("h13", "afro"), CMDLINE, fake.work)


def test_generate_refuses_missing_json(fake):
    def silent(sysroot, cmdline, tmp, argv, *a, **k):
        if argv[0].endswith("nyx-option-gen"):
            return 0, "", ""
        return fake.run(sysroot, cmdline, tmp, argv, *a, **k)

    with (
        mock.patch.object(lls, "_run", silent),
        pytest.raises(lls.Error, match="no .*tv.nyx.json"),
    ):
        lls.generate(None, ("h13", "afro"), CMDLINE, fake.work)


def test_generate_refuses_a_command_line_without_debug_mode(fake):
    with pytest.raises(lls.Error, match="debugMode"):
        lls.generate(None, ("h13", "afro"), "modelName=X", fake.work)
    with pytest.raises(lls.Error, match="debugMode"):
        lls.generate(None, ("h13", "afro"), "debugMode=x", fake.work)


def test_generate_refuses_probe_failure(fake):
    with (
        mock.patch.object(lls, "_run", failing(fake, "lls-probe", 2)),
        pytest.raises(lls.Error, match="lls-probe: exit 2"),
    ):
        lls.generate(None, ("h13", "afro"), CMDLINE, fake.work)


class NyxFake:
    """_guest_request: the guest's lowlevelstorage wrote the chip file and the probe printed text."""

    def __init__(self, eeprom_bytes, out, rc=0):
        self.eeprom_bytes, self.out, self.rc = eeprom_bytes, out, rc
        self.command = None

    def __call__(self, sysroot, cmdline, tmp, command, tree, eeprom=None, timeout=120):
        self.command = command
        with open(eeprom, "wb") as f:
            f.write(self.eeprom_bytes)
        for rel in ("nyx/tv.nyx.json", "hwoption/tv.hw.json"):
            p = os.path.join(tmp, "var/run/tvconfig", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("{}")
        return self.rc, self.out, "stderr text"


@pytest.fixture
def nyx(tmp_path):
    exe = tmp_path / "lls-probe"
    exe.write_bytes(b"probe")
    soc = SimpleNamespace(lgemu=["i2c_buses=0", "i2c_dev=nvm:50"])
    with (
        mock.patch.object(lls, "probe", lambda tree=None, preload=False: str(exe)),
        mock.patch.object(lls.targets, "soc", return_value=soc),
    ):
        work = tmp_path / "work"
        work.mkdir()
        yield str(work)


def test_generate_nyx_adds_items_to_what_the_guest_wrote(nyx):
    guest_chip = chip()  # the chip LLS itself initialised: marks in place, defaults in records
    fake = NyxFake(guest_chip, RECORDS + item_line(0x42))
    with mock.patch.object(lls, "_guest_request", fake):
        image, _, jsons = lls.generate_nyx(None, ("h13", "afro"), CMDLINE, nyx)
    assert diff(guest_chip, image) == list(range(0x104, 0x104 + ITEM_SIZE))
    assert "factory=1" in open(os.path.join(nyx, "cmdline")).read()
    assert "nvm_disk=/dev/vda" in fake.command and "i2c_dev=nvm:50" in fake.command
    assert set(jsons) == {"tv.nyx.json", "tv.hw.json"}


def test_generate_nyx_refuses_an_uninitialised_region(nyx):
    broken = bytearray(chip())
    broken[0x400:0x404] = b"\xff" * 4  # the factory DB's mark never written
    with (
        mock.patch.object(lls, "_guest_request", NyxFake(bytes(broken), RECORDS)),
        pytest.raises(lls.Error, match="did not initialize factory"),
    ):
        lls.generate_nyx(None, ("h13", "afro"), CMDLINE, nyx)


def test_generate_nyx_refuses_a_wrong_sized_chip(nyx):
    with (
        mock.patch.object(lls, "_guest_request", NyxFake(b"\xff" * 100, RECORDS)),
        pytest.raises(lls.Error, match="invalid EEPROM size"),
    ):
        lls.generate_nyx(None, ("h13", "afro"), CMDLINE, nyx)


def test_generate_nyx_guest_failure_is_an_error(nyx):
    with (
        mock.patch.object(lls, "_guest_request", NyxFake(chip(), RECORDS, rc=1)),
        pytest.raises(lls.Error, match="exit 1: stderr text"),
    ):
        lls.generate_nyx(None, ("h13", "afro"), CMDLINE, nyx)


def test_generate_nyx_needs_the_boards_i2c_eeprom(nyx):
    with (
        mock.patch.object(lls.targets, "soc", return_value=SimpleNamespace(lgemu=["i2c_buses=0"])),
        pytest.raises(lls.Error, match="I2C EEPROM"),
    ):
        lls.generate_nyx(None, ("h13", "afro"), CMDLINE, nyx)
