# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG H15 (LG1210), W15H's SoC: M14's soc layer (base: guest/layers/soc/m14 is read first, and
# its base H13's) with W15H's board and GPU. rootfs/ is this chip's part of the soc layer:
#   etc/init/gpu-libs.override, kdrivers-galcore.override, kdrivers-hdmi20.override,
#   firmware_vdec.override              the Mali, Vivante and HDMI 2.0 kernel-module jobs and the
#                                       video firmware loader, nothing to load here (H13's
#                                       overrides cover kdrivers-vdec_cmn and kdrivers-venc_hxenc)
#   etc/emulator/board.cmdline          the bootloader's parameters (W15H lxboot's format)
#
# W15H 04.06.30's HAL is W15M's generation (m14/meson.build's .so.2 table, chosen there by what the
# rootfs holds): the same files, SONAMEs and NEEDED lists, and the same exports but two
# (libhal_lg115x adds HAL_VPQ_SetHDRMode and g_hal_vpq_hdr_mode). Its job set is M16P's: gpu-libs
# loads kds, ump and mali_kbase, kdrivers-galcore the Vivante 2D core (galcore.ko: libkadaptor's
# own gco* paths use it), kdrivers-hdmi20 the ESM host driver, firmware_vdec writes vdec.bin to
# /dev/fwload.

# The media elements (guest/layers/soc/src/video), in M14's usr/lib/gstreamer-1.0: W15H has neither
# of W15M's vdecsink and adecsink plugins but M16P's LG elements over GStreamer 1.2.4 and GLib
# 2.34: omx_lxvideodec and omx_lxvideosink in one libgstomx-1.0.so (plugin "omx"), audio_dec and
# audio_sink in libgstaudiodec-1.0.so and libgstaudiosink-1.0.so; gstcool.conf makes
# omx_lxvideosink and audio_sink the default sinks, as on W17H.
gst_elements = 'lx-h15'
gst_stock = 'h15-beehive'

# The GPU vendor libraries the gl layer replaces: W15H has no PowerVR file (H13's stand-ins are not
# needed). Its Mali Midgard driver is one library, libmali.so.0.1 (no SONAME: its users record
# libmali.so), NEEDing libgm and Wayland; libEGL.so.1.4, libGLESv2.so.2.0 and libGLESv1_CM.so.1.1
# are empty wrappers NEEDing it. No UMP or OpenCL library; nothing imports ump_*, mali_* or cl*.
gl_vendor_stubs = []
gl_vendor_gl = 'mali'
gl_vendor_gl_needs = ['EGL', 'GLESv2', 'GLESv1_CM']
# Mali's window configs (guest/layers/gl/src/egl-window-formats.c): W15H's libmali.so.0.1 wl_mali
# server advertises RGBA8888, RGB565 and RGBA5551 (handle_bind_mali's table); its 8-8-8-0 and
# 4-4-4-4 configs are pbuffer and pixmap only, as M16P's.
gl_vendor_window_rgba = [[8, 8, 8, 8], [5, 6, 5, 0], [5, 5, 5, 1]]

# this chip's part of the soc layer, after its base's (guest/layers/soc/meson.build)
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
