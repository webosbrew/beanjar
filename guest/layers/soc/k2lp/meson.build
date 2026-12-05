# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The Realtek RTD2999L "K2LP" (U-Boot's chip=K2LP), W16P's SoC: the generation before K3LP, whose
# soc layer (base: guest/layers/soc/k3lp is read first) it shares: the same stock libdile_gal and
# libdile_crypto, Realtek's KADP in bsppart, and a PowerVR DDK 1.6 whose users link the standard
# EGL/GLES ABI. rootfs/ holds W16P's board (etc/emulator/board.cmdline) and its gpu-libs job
# (Realtek's 3.10.19 kernel's modules).

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
# K3LP's Realtek media elements over W16P's GStreamer 1.2.4 (GLib 2.40, as W17P's)
gst_elements = 'rtk-k2lp'
gst_stock = 'k2lp-dreadlocks'
# NDL's Esplayer (libndl-directmedia2.so.1, which W17P does not have) drives Realtek's OpenMAX IL
# core directly (NEEDED libomx_core.so, no tunnels: decoders and renderers, the client keeping
# time): the core stand-in replaces this file (src/omx_core), its only user besides the stock
# components, which nothing else loads.
omx_core = 'usr/lib/libomx_core.so'
omx_core_vendor = 'realtek'
