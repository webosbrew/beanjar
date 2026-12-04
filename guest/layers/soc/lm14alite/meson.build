# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The MStar LM14A lite (the firmware's machine name lm14alite; MBoot's chip=LM14A..), W15B's SoC:
# LM14A's soc layer (base: guest/layers/soc/lm14a is read first) with W15B's own board. W15B
# 03.20.65 is an older beehive build (bighorn) of W15A's vendor side: the stock files the shims wrap
# have W15A's names and SONAMEs (libdile_gal.so.1.0.2, libkadaptor.so.0.1.0, the direct HALs),
# its media elements are W15A's (GStreamer 1.2.4, GLib 2.34.3, the same gstomx.conf; no NDL
# Esplayer either), its Mali-400 libmali.so.0.1 has W15A's
# shape (one library, 3 KB wrappers NEEDing it) and the same GLES level; its kernel driver jobs are
# W15A's but for the kernel version. rootfs/ holds only the board (etc/emulator/board.cmdline).

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
