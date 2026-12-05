# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG M16 (LG1312), W16M's SoC: M16P's soc layer (base: guest/layers/soc/m16p is read first) on
# the older webOS 3.4 line. W16M 05.70.45's bsppart has the same stock files the M16P shims wrap
# (libhal_lg115x, libhal_crypto, libhal_vdec_direct, libhal_audio_direct .so.2.0.1; the rootfs's
# libdile_gal.so.1.0.2) and the same Upstart jobs the M16P overrides make no-ops (gpu-libs,
# kdrivers-galcore, kdrivers-hdmi20, kdrivers-vdec_cmn, kdrivers-venc_hxenc, firmware_vdec).
# rootfs/ holds only the board (etc/emulator/board.cmdline).

soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
# W16M's LG elements are M16P's (omx_lxvideodec, omx_lxvideosink, audio_dec, audio_sink: LG's
# gst-plugins-bsp 1.0.9) over GStreamer 1.2.4 and GLib 2.40, as W16R's
gst_elements = 'lx-m16'
gst_stock = 'm16-dreadlocks'
# NDL's Esplayer (libndl-directmedia2.so.1) drives LG's OpenMAX IL core, libopenmaxil.so.2.0.0
# (SONAME libopenmaxil.so.2), as on W15M: the same seven components, roles and imports (OMX_Init,
# OMX_Deinit, OMX_GetHandle, OMX_FreeHandle, OMX_GetComponentsOfRole, OMX_SetupTunnel), NEEDing
# libkadaptor, liblogs and liblxv. The stand-in replaces the file (src/omx_core, the LG variant).
omx_core = 'usr/lib/libopenmaxil.so.2.0.0'
omx_core_vendor = 'lg'
