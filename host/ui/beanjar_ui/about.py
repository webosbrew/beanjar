# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The About dialog of Beanjar's windows, one for the manager and the viewer: the build `beanjar
--version` prints, the project's developer and copyright (the SPDX header of its files and the
Debian packaging's maintainer), the site and issue tracker, the licence (GPL-2.0-or-later), and a
legal section for each third-party program the packages carry (packaging/debian/build.py's
copyright stanzas: QEMU, FFmpeg, neatvnc and aml, usbipdcpp)."""

WEBSITE = "https://github.com/webosbrew/beanjar"
ISSUES = WEBSITE + "/issues"
DEVELOPER = "Mariotaku"
DEVELOPER_NAME = "Mariotaku and the Beanjar contributors"
EMAIL = "git@mariotaku.me"
COPYRIGHT = f"© {DEVELOPER_NAME}"
VENDOR = "https://github.com/mariotaku/beanjar-vendor"
COMMENTS = (
    "Runs webOS TV firmware in QEMU virtual machines: creates them from firmware files, "
    "starts, stops, wipes and views them."
)

# (title, copyright, Gtk.License member, what the packaging says about it): the third-party
# programs of the beanjar, beanjar-vnc and beanjar-qemu packages
THIRD_PARTY = (
    (
        "QEMU",
        "© Fabrice Bellard and the QEMU contributors",
        "GPL_2_0_ONLY",
        f"QEMU with Beanjar's display patches, built by {VENDOR}. https://www.qemu.org/",
    ),
    (
        "FFmpeg",
        "© the FFmpeg developers",
        "LGPL_2_1",
        "FFmpeg, with the decoders of the media helper and the V4L2 Request API hwaccels (LGPL "
        f"build); the VNC server's build is GPL-2.0-or-later. Built by {VENDOR}. https://ffmpeg.org/",
    ),
    (
        "neatvnc and aml",
        "© Andri Yngvason and the neatvnc and aml contributors",
        None,
        "ISC licence. neatvnc and aml with Beanjar's V4L2 H.264 patches, built by "
        f"{VENDOR}. https://github.com/any1/neatvnc",
    ),
    (
        "usbipdcpp",
        "© yunsmall and the usbipdcpp contributors",
        "LGPL_3_0",
        "Used unmodified and linked dynamically, for the virtual camera. "
        "https://github.com/yunsmall/usbipdcpp",
    ),
)


def build_lines():
    """`beanjar --version`'s lines: "beanjar VERSION (checkout)", "beanjar-guest VERSION"."""
    from beanjar.cli import common

    return common.version_lines(common.version_info())


def version_text(lines=None):
    """The version row: the build as `beanjar --version` prints it, without the program's name."""
    return (lines or build_lines())[0].removeprefix("beanjar ")


def dialog(icon, lines=None):
    """An Adw.AboutDialog of the project; icon: the application's icon name."""
    from gi.repository import Adw, Gtk

    lines = lines or build_lines()
    about = Adw.AboutDialog(
        application_name="Beanjar",
        application_icon=icon,
        developer_name=DEVELOPER_NAME,
        developers=[f"{DEVELOPER} <{EMAIL}>"],
        version=version_text(lines),
        copyright=COPYRIGHT,
        website=WEBSITE,
        issue_url=ISSUES,
        license_type=Gtk.License.GPL_2_0,
        comments=COMMENTS,
        debug_info="\n".join(lines),
        debug_info_filename="beanjar-version.txt",
    )
    for title, copyright_, license_type, text in THIRD_PARTY:
        if license_type is None:
            about.add_legal_section(title, copyright_, Gtk.License.CUSTOM, text)
        else:
            about.add_legal_section(title, copyright_, getattr(Gtk.License, license_type), text)
    about.add_acknowledgement_section("Third-party programs", [name for name, *_ in THIRD_PARTY])
    return about
