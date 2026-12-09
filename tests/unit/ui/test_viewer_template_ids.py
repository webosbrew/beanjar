#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's layouts (host/ui/data/viewer/*.blp) and their controllers (beanjar_ui/viewer,
the classes under @ui.template("NAME")) agree: every Gtk.Template.Child() is an object id of
NAME.blp, and every signal handler ($on_...) there is a @Gtk.Template.Callback() of the class.
A mismatch fails only at runtime otherwise, with no build error. Read from the sources; no GTK."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LAYOUTS = ROOT / "host/ui/data/viewer"
CONTROLLERS = ROOT / "host/ui/beanjar_ui/viewer"

# `Gtk.Button back_button {`, `popover: Gtk.Popover usb_popover {`, `[end] $TvView tv {`,
# `menu remote_menu {`
OBJECT = re.compile(
    r"^\s*(?:[\w-]+:\s*)?(?:\[[^\]]*\]\s*)?(?:\$?[A-Za-z][\w.]*)\s+([a-z_]\w*)\s*\{", re.M
)
HANDLER = re.compile(r"=>\s*\$(\w+)\s*\(")


def layout(name):
    text = (LAYOUTS / f"{name}.blp").read_text()
    text = re.sub(r"//.*", "", text)
    return set(OBJECT.findall(text)), set(HANDLER.findall(text))


def template_name(cls):
    for d in cls.decorator_list:
        if (
            isinstance(d, ast.Call)
            and isinstance(d.func, ast.Attribute)
            and d.func.attr == "template"
            and d.args
            and isinstance(d.args[0], ast.Constant)
        ):
            return d.args[0].value
    return None


def is_template_call(node, what):
    """node is Gtk.Template.WHAT() (a Call) or the decorator Gtk.Template.WHAT()."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == what
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "Template"
    )


def controllers():
    """Yield (file, class name, template name, children, callbacks)."""
    for path in sorted(CONTROLLERS.glob("*.py")):
        for cls in ast.walk(ast.parse(path.read_text())):
            if not isinstance(cls, ast.ClassDef) or not (name := template_name(cls)):
                continue
            children, callbacks = set(), set()
            for item in cls.body:
                if isinstance(item, ast.Assign) and is_template_call(item.value, "Child"):
                    children |= {t.id for t in item.targets if isinstance(t, ast.Name)}
                if isinstance(item, ast.FunctionDef) and any(
                    is_template_call(d, "Callback") for d in item.decorator_list
                ):
                    callbacks.add(item.name)
            yield path.name, cls.name, name, children, callbacks


def test_layout_reading():
    ids, handlers = layout("statusbar")
    assert {"devices_box", "usb_button", "usb_popover", "link"} <= ids
    ids, handlers = layout("remote-window")
    assert "remote_menu" in ids and "on_close_request" in handlers


def test_every_layout_has_its_controller():
    named = {name for *_x, name, _c, _b in controllers()}
    assert named == {p.stem for p in LAYOUTS.glob("*.blp")}


def test_children_and_callbacks_are_in_the_layout():
    found = []
    for file, cls, name, children, callbacks in controllers():
        ids, handlers = layout(name)
        found += [f"{file} {cls}.{c}: no id {c} in {name}.blp" for c in sorted(children - ids)]
        found += [
            f"{name}.blp: ${h}() is no @Gtk.Template.Callback() of {file} {cls}"
            for h in sorted(handlers - callbacks)
        ]
    assert not found, "\n".join(found)
