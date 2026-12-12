# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Snapshot restore (host/core/beanjar/vm/snapshot.py) where test_snapshot.py stops: the secure-store
merge of a reset (merged_sestore, all its outcomes), finish_reset's removal path and resumption, and
faults injected before and after the commit. The contract is the module's docstring: a reset killed
or failed before the commit leaves the VM as it was; one after it is finished by the next command.

Every secure-store value here is made up (a repeated byte as a base64 key, a marker string)."""

import base64
import errno
import os
from unittest import mock

import pytest
from beanjar import base
from beanjar.vm import config, library, sestore, snapshot

FW = "05.06.10.01-HE_DTV_WT1H_AFAAABAA"
SERIAL = "MADEUPSERIAL1"
MAC = "02:00:00:00:00:01"
KEY_A = base64.b64encode(b"\x41" * 32)  # made-up model keys
KEY_B = base64.b64encode(b"\x42" * 32)
PEM = b"-----BEGIN MADE UP-----\nnot a key\n-----END MADE UP-----\n"
NOOP = lambda _: None  # noqa: E731


def slurp(path):
    with open(path, "rb") as f:
        return f.read()


def tree(d):
    return {
        os.path.relpath(os.path.join(p, n), d): slurp(os.path.join(p, n))
        for p, _, ns in os.walk(d)
        for n in ns
    }


def put_items(identity, items, missing="fallback"):
    """identity/sestore.toml from {name: bytes} (text items), as the VM keeps it."""
    os.makedirs(identity, 0o700, exist_ok=True)
    sestore._write(
        identity,
        {"missing": missing, "items": {n: {"text": v.decode()} for n, v in items.items()}},
    )


def items_of(identity):
    return sestore.load(identity)[1]


class Env:
    def __init__(self, tmp_path):
        self.lib_dir = str(tmp_path / "lib")
        self.vm_dir = os.path.join(self.lib_dir, "vms", "tv1")
        fw = os.path.join(self.vm_dir, "firmware")
        os.makedirs(fw)
        with open(os.path.join(fw, "manifest.toml"), "w") as f:
            f.write(f'name = "{FW}"\nchip = "h13"\nrelease = "afro"\n')
        config.write(
            os.path.join(self.vm_dir, "vm.toml"), {"mac": MAC, "serial": SERIAL, "slot": 1}
        )
        self.state = os.path.join(self.vm_dir, "state")
        os.makedirs(self.state)
        self.identity = os.path.join(self.vm_dir, "identity")
        os.makedirs(self.identity, 0o700)
        self.lib = library.Library(self.lib_dir)
        self.snaps = os.path.join(self.vm_dir, "snapshots")

    def disks(self, tag):
        for n in ("a", "b"):
            with open(os.path.join(self.state, n + ".img"), "wb") as f:
                f.write(f"{tag} {n}".encode())

    def snapshot(self):
        snapshot.create(self.lib, "tv1", "base", out=NOOP)

    def reset(self):
        return snapshot.reset(self.lib, "tv1", "base", out=NOOP)

    def vm_files(self):
        """What a reset may touch: the state and the secure-store file."""
        sfile = os.path.join(self.identity, "sestore.toml")
        return tree(self.state), slurp(sfile) if os.path.exists(sfile) else None

    def stages(self):
        return sorted(n for n in os.listdir(self.snaps) if n != "base")


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    e.disks("first")
    put_items(e.identity, {sestore.MODEL: KEY_A, sestore.SSG: PEM})
    return e


# merged_sestore: what identity/sestore.toml becomes


def snap_with(tmp_path, items=None, missing="fallback"):
    d = tmp_path / "snap"
    d.mkdir(exist_ok=True)
    if items is not None:
        put_items(str(d), items, missing)
    return str(d)


def cur_with(tmp_path, items=None):
    d = tmp_path / "cur"
    d.mkdir(exist_ok=True)
    if items is not None:
        put_items(str(d), items)
    return str(d)


def test_merge_neither_has_a_store_keeps(tmp_path):
    assert snapshot.merged_sestore(snap_with(tmp_path), cur_with(tmp_path)) == ("keep", None)


def test_merge_snapshot_without_store_removes_a_store_without_model_key(tmp_path):
    cur = cur_with(tmp_path, {sestore.SSG: PEM})
    assert snapshot.merged_sestore(snap_with(tmp_path), cur) == ("remove", None)


def test_merge_snapshot_without_store_keeps_only_the_current_model_key(tmp_path):
    cur = cur_with(tmp_path, {sestore.MODEL + "_a": KEY_B, sestore.SSG: PEM})
    how, doc = snapshot.merged_sestore(snap_with(tmp_path), cur)
    assert how == "write"
    assert doc == {"missing": "fallback", "items": {sestore.MODEL + "_a": {"text": KEY_B.decode()}}}


def test_merge_same_model_key_copies_the_snapshots_file(tmp_path):
    snap = snap_with(tmp_path, {sestore.MODEL: KEY_A, sestore.SSG: PEM})
    cur = cur_with(tmp_path, {sestore.MODEL: KEY_A})
    assert snapshot.merged_sestore(snap, cur) == ("copy", os.path.join(snap, "sestore.toml"))


def test_merge_current_model_key_replaces_the_snapshots_whatever_its_item(tmp_path):
    snap = snap_with(tmp_path, {sestore.MODEL: KEY_A, sestore.SSG: PEM}, missing="error")
    cur = cur_with(tmp_path, {sestore.MODEL + "_d": KEY_B})
    how, doc = snapshot.merged_sestore(snap, cur)
    assert how == "write"
    assert doc["missing"] == "error"  # the snapshot's policy
    assert set(doc["items"]) == {sestore.SSG, sestore.MODEL + "_d"}
    assert doc["items"][sestore.MODEL + "_d"] == {"text": KEY_B.decode()}
    assert doc["items"][sestore.SSG]["text"] == PEM.decode()


def test_merge_snapshot_has_a_model_key_the_vm_no_longer_has(tmp_path):
    snap = snap_with(tmp_path, {sestore.MODEL: KEY_A, sestore.SSG: PEM})
    cur = cur_with(tmp_path, {sestore.SSG: PEM})
    how, doc = snapshot.merged_sestore(snap, cur)
    assert how == "write"
    assert set(doc["items"]) == {sestore.SSG}


def test_merge_with_a_broken_current_store_is_an_error(tmp_path):
    cur = tmp_path / "cur"
    cur.mkdir()
    (cur / "sestore.toml").write_text("this is [not toml")
    os.chmod(cur / "sestore.toml", 0o600)
    with pytest.raises(sestore.Error, match="invalid TOML"):
        snapshot.merged_sestore(snap_with(tmp_path, {sestore.SSG: PEM}), str(cur))


# reset: faults before the commit leave the VM as it was


def test_reset_roundtrip_restores_state_and_items(env):
    env.snapshot()
    saved = env.vm_files()
    env.disks("later")
    put_items(env.identity, {sestore.MODEL + "_a": KEY_B, sestore.SSG: b"later"})
    env.reset()
    state, _ = env.vm_files()
    assert state == saved[0]
    assert items_of(env.identity) == {sestore.MODEL + "_a": KEY_B, sestore.SSG: PEM}
    assert env.stages() == []


@pytest.mark.parametrize("failing", ["copy_file", "copy_dir"])
def test_reset_disk_full_while_copying_leaves_the_vm_unchanged(env, failing):
    env.snapshot()
    env.disks("later")
    put_items(env.identity, {sestore.MODEL: KEY_B})
    before = env.vm_files()
    with (
        mock.patch.object(snapshot, failing, side_effect=OSError(errno.ENOSPC, "No space left")),
        pytest.raises(base.Error, match="unchanged"),
    ):
        env.reset()
    assert env.vm_files() == before
    assert env.stages() == []
    assert not os.path.exists(env.lib.vm("tv1").lock_path)


def test_reset_fails_writing_the_merged_store_leaves_the_vm_unchanged(env):
    env.snapshot()
    env.disks("later")
    put_items(env.identity, {sestore.MODEL: KEY_B})  # differs: the merge is a write
    before = env.vm_files()
    with (
        mock.patch.object(sestore, "_write", side_effect=OSError(errno.EIO, "I/O error")),
        pytest.raises(base.Error, match="unchanged"),
    ):
        env.reset()
    assert env.vm_files() == before
    assert env.stages() == []


def test_reset_with_a_broken_current_store_leaves_the_vm_unchanged(env):
    env.snapshot()
    env.disks("later")
    with open(os.path.join(env.identity, "sestore.toml"), "w") as f:
        f.write("this is [not toml")
    before = env.vm_files()
    with pytest.raises(base.Error, match="cannot reset tv1 to snapshot base"):
        env.reset()
    assert env.vm_files() == before
    assert env.stages() == []


def test_reset_fails_at_the_commit_leaves_the_vm_unchanged(env):
    env.snapshot()
    env.disks("later")
    before = env.vm_files()
    real = os.rename

    def rename(a, b):
        if os.path.basename(b) == snapshot.PENDING:
            raise OSError(errno.EIO, "I/O error")
        return real(a, b)

    with (
        mock.patch.object(snapshot.os, "rename", rename),
        pytest.raises(base.Error, match="unchanged"),
    ):
        env.reset()
    assert env.vm_files() == before
    assert env.stages() == []


def test_reset_refused_while_a_qemu_uses_the_state(env):
    env.snapshot()
    env.disks("later")
    before = env.vm_files()
    with (
        mock.patch("beanjar.runtime.qemu.qemu_users", return_value=[1234]),
        pytest.raises(base.Error, match="running QEMU"),
    ):
        env.reset()
    assert env.vm_files() == before
    assert env.stages() == []


def test_reset_clears_stages_a_killed_command_left(env):
    env.snapshot()
    for n in (".new-x-1", ".reset-2", ".drop-base-3", ".done-4"):
        os.makedirs(os.path.join(env.snaps, n, "state"))
    env.reset()
    assert env.stages() == []
    assert os.path.isfile(os.path.join(env.snaps, "base", "snapshot.toml"))


# after the commit: finish_reset


def pending(env, state=None, sestore_text=None, remove=False, old=False):
    """A committed reset in snapshots/.reset, as reset leaves it before the swap."""
    p = os.path.join(env.snaps, snapshot.PENDING)
    os.makedirs(p)
    if state is not None:
        os.makedirs(os.path.join(p, "state"))
        for n, data in state.items():
            with open(os.path.join(p, "state", n), "wb") as f:
                f.write(data)
    if sestore_text is not None:
        with open(os.path.join(p, "sestore.toml"), "w") as f:
            f.write(sestore_text)
    if remove:
        open(os.path.join(p, snapshot.REMOVE_SESTORE), "w").close()
    if old:
        os.makedirs(os.path.join(p, snapshot.OLD_STATE))
        with open(os.path.join(p, snapshot.OLD_STATE, "junk"), "w") as f:
            f.write("a previous try's")
    return p


def test_finish_reset_without_pending_does_nothing(env):
    before = env.vm_files()
    assert snapshot.finish_reset(env.vm_dir) is False
    assert env.vm_files() == before


def test_finish_reset_removes_the_store_when_the_snapshot_had_none(env):
    pending(env, state={"a.img": b"restored"}, remove=True)
    lines = []
    assert snapshot.finish_reset(env.vm_dir, lines.append)
    assert not os.path.exists(os.path.join(env.identity, "sestore.toml"))
    assert tree(env.state) == {"a.img": b"restored"}
    assert not os.path.exists(os.path.join(env.snaps, snapshot.PENDING))
    assert lines == ["tv1: snapshot reset finished"]


def test_finish_reset_removal_when_the_store_is_already_gone(env):
    os.unlink(os.path.join(env.identity, "sestore.toml"))
    pending(env, state={"a.img": b"restored"}, remove=True)
    assert snapshot.finish_reset(env.vm_dir)
    assert tree(env.state) == {"a.img": b"restored"}


def test_finish_reset_discards_an_old_state_of_an_earlier_try(env):
    pending(env, state={"a.img": b"restored"}, old=True)
    assert snapshot.finish_reset(env.vm_dir)
    assert tree(env.state) == {"a.img": b"restored"}
    assert os.listdir(env.snaps) == []  # the pending folder, old state and all, removed


def test_finish_reset_resumes_after_the_state_was_already_swapped(env):
    """Killed between the state swap and the store swap: no state/ in .reset any more, the store
    still there: finishing puts the store in and leaves the state alone."""
    swapped = {"a.img": b"already restored"}
    os.unlink(os.path.join(env.state, "b.img"))
    with open(os.path.join(env.state, "a.img"), "wb") as f:
        f.write(swapped["a.img"])
    new = 'missing = "fallback"\n\n[items]\n'
    pending(env, sestore_text=new)
    assert snapshot.finish_reset(env.vm_dir)
    assert tree(env.state) == swapped
    assert slurp(os.path.join(env.identity, "sestore.toml")).decode() == new


def test_finish_reset_failing_the_first_move_leaves_the_state_and_can_be_resumed(env):
    env.snapshot()
    saved = tree(os.path.join(env.snaps, "base", "state"))
    env.disks("later")
    later = env.vm_files()
    real = os.rename

    def rename(a, b):
        if os.path.basename(b) == snapshot.OLD_STATE:
            raise OSError(errno.EIO, "I/O error")
        return real(a, b)

    with mock.patch.object(snapshot.os, "rename", rename), pytest.raises(OSError):
        env.reset()
    assert env.vm_files() == later, "the state is still the VM's own"
    assert os.path.isdir(os.path.join(env.snaps, snapshot.PENDING)), "the commit stands"
    assert snapshot.finish_reset(env.vm_dir)
    assert tree(env.state) == saved
    assert env.stages() == []


# the other operations' faults


def test_create_fault_leaves_no_snapshot_and_no_stage(env):
    with (
        mock.patch.object(snapshot, "copy_dir", side_effect=OSError(errno.ENOSPC, "No space")),
        pytest.raises(base.Error, match="cannot make snapshot"),
    ):
        snapshot.create(env.lib, "tv1", "base", out=NOOP)
    assert os.listdir(env.snaps) == []
    assert snapshot.names(env.vm_dir and env.lib.vm("tv1")) == []


def test_delete_fault_leaves_the_snapshot_whole(env):
    env.snapshot()
    before = tree(os.path.join(env.snaps, "base"))
    with (
        mock.patch.object(snapshot.os, "rename", side_effect=OSError(errno.EIO, "I/O error")),
        pytest.raises(base.Error, match="cannot delete snapshot"),
    ):
        snapshot.delete(env.lib, "tv1", "base")
    assert tree(os.path.join(env.snaps, "base")) == before
    assert snapshot.names(env.lib.vm("tv1")) == ["base"]
