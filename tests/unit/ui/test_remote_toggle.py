#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's remote window toggle without a display (beanjar_ui/viewer/pane.py): the window is
built at each show and destroyed at each hide (a hidden GTK 4 window keeps its wl_surface and WSLg
leaves a stale window), every reader of ViewerPane.remote_window works with None, and the place of
the closed window outlives it. The pane's methods run on a stand-in object."""

import os
import sys
import types

import pytest

for package in ("ui", "core"):
    sys.path.append(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "host", package)
    )
try:
    from beanjar_ui.viewer import pane as panelib
except (ImportError, ValueError, SystemExit) as e:  # no GTK 4 for Python, or no UI bundle built
    pytest.skip(f"the viewer's pane cannot be imported: {e}", allow_module_level=True)


class FakeWindow:
    made = []

    def __init__(self, pane):
        self.pane, self.visible, self.disposed, self.at = pane, False, False, (40, 60)
        FakeWindow.made.append(self)

    def present(self):
        self.visible = True

    def get_visible(self):
        return self.visible and not self.disposed

    def is_suspended(self):
        return False

    def position(self):
        return self.at

    def dispose_window(self):
        self.disposed = True


class Toggle:
    def __init__(self):
        self.active = False

    def get_active(self):
        return self.active

    def set_active(self, on):
        self.active = on


class Remote:
    released = 0

    def release(self):
        self.released += 1


@pytest.fixture
def pane(monkeypatch):
    monkeypatch.setattr(panelib, "RemoteWindow", FakeWindow)
    FakeWindow.made = []
    p = types.SimpleNamespace(
        _finished=None,
        remote_window=None,
        remote_position=None,
        remote_ever_shown=False,
        remote_toggle=Toggle(),
        _syncing=False,
        remote=Remote(),
    )
    for name in (
        "remote_shown",
        "toggle_remote",
        "show_remote",
        "close_remote",
        "sync_remote_toggle",
        "remote_toggled",
    ):
        setattr(p, name, types.MethodType(getattr(panelib.ViewerPane, name), p))
    return p


def test_readers_work_without_a_window(pane):
    assert pane.remote_window is None and not pane.remote_shown()
    pane.sync_remote_toggle()  # nothing to follow
    pane.close_remote()  # nothing to close
    pane.show_remote(False)
    assert pane.remote_window is None and not pane.remote_toggle.active


def test_every_show_builds_a_window_and_every_hide_destroys_it(pane):
    for _ in range(6):
        pane.toggle_remote()
        window = pane.remote_window
        assert window is FakeWindow.made[-1] and pane.remote_shown() and pane.remote_toggle.active
        pane.toggle_remote()
        assert window.disposed and pane.remote_window is None and not pane.remote_toggle.active
    assert len(FakeWindow.made) == 6 and pane.remote.released == 6 and pane.remote_ever_shown


def test_the_windows_own_close_takes_the_same_path(pane):
    pane.show_remote(True)
    window = pane.remote_window
    pane.close_remote()  # RemoteWindow.hide_remote: Escape, its close control or request
    assert window.disposed and pane.remote_window is None and not pane.remote_toggle.active
    assert pane.remote.released == 1


def test_the_place_survives_the_window(pane):
    pane.show_remote(True)
    pane.remote_window.at = (300, 120)
    pane.close_remote()
    assert pane.remote_position == (300, 120)
    pane.show_remote(True)
    pane.remote_window.at = None  # a position that cannot be read keeps the last one
    pane.close_remote()
    assert pane.remote_position == (300, 120)


def test_a_minimized_window_is_presented_not_rebuilt(pane):
    pane.show_remote(True)
    window = pane.remote_window
    window.visible = False  # minimized: not shown, still there
    assert not pane.remote_shown()
    pane.toggle_remote()
    assert pane.remote_window is window and window.visible and len(FakeWindow.made) == 1
    window.visible = False
    pane.show_remote(False)  # closing works whatever the window shows
    assert window.disposed and pane.remote_window is None


def test_nothing_is_built_once_the_pane_is_finished(pane):
    pane._finished = 0
    pane.show_remote(True)
    assert pane.remote_window is None and not FakeWindow.made
