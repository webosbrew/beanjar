# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG O20N (the kdriver family o20, with E60N beside it), W21O's SoC, on webOS 6 (kisscurl):
# LG's kdrivers again (lg115x.ko, guest/targets/soc/o20n.toml), under a full KADP as M16P's, with the
# DILE libraries and systemd jobs of the O22 generation. rootfs/ is this chip's part of the soc layer:
#   etc/emulator/board-atsc.cmdline     the bootloader's parameters, the US board
#   etc/systemd/system/*.service.d      the stock jobs that load the vendor's kernel modules
#                                       (Mali, Vivante, the HDMI 2.1 and codec drivers), nothing to
#                                       load here (lg115x.ko stands in for the built-in kdrivers)
#
# The board support is bsppart's: libhal_lg115x, libkadaptor (KADP over lg115x.ko's /proc/lg and
# /dev/lg nodes), libhalgal and the Mali driver; the rootfs has the O22 generation's DILE libraries
# (libdile_gal.so.1.0.2, libdile_crypto.so.0.1.1, libdile_vt, libaibsp, libaibspLib).
hal_stock = {
  'libdile_gal': ['libdile_gal.so.1', 'libdile_gal.so.1.0.2', []],
  'libdile_crypto': ['libdile_crypto.so.0', 'libdile_crypto.so.0.1.1', []],
  'libaibsp': ['libaibsp.so.1', 'libaibsp.so.1.0.0', []],
  'libaibspLib': ['libaibspLib.so.1', 'libaibspLib.so.1.0.0', []],
}
halgal_stock_fails = true
hal_stock += {
  'libhalgal': ['libhalgal.so.2', 'libhalgal.so.2.0.1',
               ['libhalgal.so', 'libhalgal.so.0'], 'bsppart'],
}
# The media elements under the stock names: W21O's and W21K's libgstlxvideodec, libgstlxvideosink,
# libgstlxaudiodec and libgstlxaudiosink need the VDEC, /dev/vo and the audio DSP, so no stock
# pipeline played (decode, SMP, NDL v2: media-m1). They are the modern LX elements of O22 under the
# older audio names (src/video/meson.build: lx-o20).
gst_plugin_dir = 'usr/lib/gstreamer-1.0'
gst_elements = 'lx-o20'
gst_stock = 'o20n-kisscurl'
soc_phys_base = '0xA0000000u' # emulator scratch arena, not a retail memory layout
gl_vendor_stubs = []
gl_vendor_gl = 'mali'
gl_vendor_gl_needs = ['EGL', 'GLESv2', 'GLESv1_CM']
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
# the Opus layout rules (src/video/meson.build): LG's DSP
opus_decoder = 'lg'
