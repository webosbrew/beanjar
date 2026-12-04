# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG M16 lite (the firmware's machine name m16lite; lxboot's chip=M16B0), W16N's SoC: M16's soc
# layer (base: guest/layers/soc/m16, itself on m16p) with W16N's own board. W16N 05.70.45 is a
# separate "lite" build of the same release (WEBOS_TARGET_DISTRO_VARIANT=lite, no camera packages):
# its rootfs and bsppart are rebuilt, but the stock files the shims wrap have W16M's names, SONAMEs
# and NEEDs, its Mali files (libmali.so.0.1 r9p0 and the wrappers) are W16M's, and its LG media
# elements are the same over the same GStreamer 1.2.4. rootfs/ holds only the board
# (etc/emulator/board.cmdline).

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
