# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG O18 (LG1211; the firmware's machine name o18), W19O's SoC: M16P3's soc layer (base:
# guest/layers/soc/m16p3 is read first) with W19O's own board. W19O 05.50.00's bsppart has the same
# hal_stock libraries and jobs as W19H's (gpu-libs loads the G71's kds, ump and mali_kbase;
# kdrivers-galcore chip/o18/cpc/galcore.ko), so M16P's no-op overrides hold; its GStreamer and LG
# media plugin files are W19H's (GStreamer 1.14.1), and so its media elements (lx-m16p3) on goldilocks2. rootfs/ holds the boards:
# etc/emulator/board.cmdline, W19O's, and board-goldilocks.cmdline, W18O's (o18-goldilocks: O18 on
# goldilocks, whose bsppart has W18H's hal_stock libraries with the same names, SONAMEs and exports,
# and the same gpu-libs and kdrivers jobs, so the same no-op overrides; its LG GStreamer plugins are
# W18H's names on GStreamer 1.12.0 (libgstlxvideodec-1.0.so, libgstaudiodec-1.0.so,
# libgstaudiosink-1.0.so and the _new variants), so on goldilocks the media elements are M16PP's
# (lx-m16pp), as W18H's, not the lx-m16p3 set of W19H's 1.14.1 plugin files).

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']

if 'goldilocks2' not in webos_reached
  gst_elements = 'lx-m16pp'
  gst_stock = 'm16pp-goldilocks'
endif
