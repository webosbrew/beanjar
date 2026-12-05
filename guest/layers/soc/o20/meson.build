# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG O20 (lxboot's chip=O20), W20O's SoC on webOS 5 (jhericurl): O20N's soc layer (base:
# guest/layers/soc/o20n is read first) with W20O's own board. W20O 04.74.00 has O20N's DILE and
# HAL libraries but libaibspLib (that shim is left out: no stock file) and the same vendor module
# jobs, whose no-ops hold. rootfs/ holds the board (etc/emulator/board-atsc.cmdline) and the
# gpu-libs drop-in again: W20O's Mali driver is a module its job loads, not built into the kernel.
# Its media elements are O20N's built against W20O's GStreamer 1.14.4 (src/video/meson.build:
# lx-o20-jhericurl): GStreamer 1.14 refuses O20N's, made for 1.16, so no pipeline played.

gst_elements = 'lx-o20-jhericurl'
gst_stock = 'o20-jhericurl'

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
