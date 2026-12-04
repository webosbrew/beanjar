# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The GTK unit tests of the manager and the viewer's widgets: a private Xvfb (tests/lib/headless.py)
started before anything imports Gtk, the layouts compiled from host/ui/data (blueprint-compiler, as
--ui-dir does: nothing from build/), and the fixtures:

- manager_ui and viewer_ui: the ui modules, their layouts in use; skip without a display, GTK 4
  and libadwaita for Python, or blueprint-compiler (SKIP says which).
- app: a registered Adw.Application (libadwaita started), not run: the tests run its main loop with
  headless.drain and headless.until.
"""

import os
import sys

import headless
import pytest

TOP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
for package in ("ui", "core"):
    path = os.path.join(TOP, "host", package)
    if path not in sys.path:
        sys.path.append(path)


def _setup():
    """Why the GTK tests cannot run, or None, with the layouts compiled from host/ui/data: before
    any test module imports a module whose classes are templates."""
    error = headless.start()
    if error:
        return error
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk  # noqa: F401
    except (ImportError, ValueError) as e:
        return f"no GTK 4 and libadwaita for Python: {e}"
    import shutil

    if not shutil.which("blueprint-compiler"):
        return "no blueprint-compiler (the layouts are compiled from host/ui/data)"
    from beanjar_ui.manager import ui as manager_ui
    from beanjar_ui.viewer import ui as viewer_ui

    manager_ui.use_dir(os.path.join(TOP, "host", "ui", "data", "manager"))
    viewer_ui.use_dir(os.path.join(TOP, "host", "ui", "data", "viewer"))
    return None


SKIP = _setup()


@pytest.fixture(scope="session")
def manager_ui():
    if SKIP:
        pytest.skip(SKIP)
    from beanjar_ui.manager import ui

    return ui


@pytest.fixture(scope="session")
def viewer_ui():
    if SKIP:
        pytest.skip(SKIP)
    from beanjar_ui.viewer import ui

    return ui


@pytest.fixture(scope="session")
def app():
    if SKIP:
        pytest.skip(SKIP)
    from gi.repository import Adw

    application = Adw.Application(application_id=None)
    application.register(None)
    return application
