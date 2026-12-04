# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The MediaTek MT5882 (LG's mtka5lr platform), W15L's SoC: the values the soc layer
# (guest/layers/soc/meson.build) and the common layer's hal_common are built with for this chip.
# rootfs/ is this chip's part of the soc layer:
#   etc/init/kdrivers.override, gpu-libs.override, prebuiltko.override
#                                       the kdriver (kdrv_mtk5882.ko, snd-mtk.ko), Mali-450 and
#                                       prebuilt Wi-Fi/Bluetooth jobs, nothing to load here
#   etc/emulator/board.cmdline          the bootloader's parameters
#
# W15L is the beehive userland over MediaTek's vendor side, all of it in the rootfs (no bsppart):
# MediaTek's MTAL user side, libmtal.so (also libkadaptor.so.0, which libhal_mtka5lr.so.0 NEEDs),
# runs stock on the emulator's MediaTek drivers (guest/kernel/modules/mtk: /dev/mtal and its
# companions), LG's beehive HAL names with .so.0 sonames (libhal_mtka5lr.so.0, libhalgal.so.0,
# libhal_crypto.so.0), and the Mali-450 driver (libmali.so.0.1 with libUMP.so.0.1).
# docs/research/mediatek-mtka5lr.md.

# The stock libraries the shims (guest/layers/soc/src/<name>) replace: name -> [the soname the
# shim takes, the stock file it NEEDs, [other names in usr/lib made links to the shim]].
# libdile_gal, the graphics stand-in: gm, libgm, libim and tvservice NEED libdile_gal.so.1
# (1.0.2, a pass-through to libhalgal.so.0 over MTAL's MTGFX/MTOSD/MTIMAGE); the shim answers above
# it, so MediaTek's 2D engine and OSD planes are never reached from there.
# libhal_vdec_direct, libhal_audio_direct: the rootfs's direct decoder and audio output (SONAMEs
# libhal_vdec_direct.so.0 and libhal_audio_direct.so.0, files .so.0.1.0 with .so links, NEEDing
# libkadaptor.so.0, that is libmtal), under the rootfs's stock libdile_vdec_direct.so.1 and
# libdile_audio_direct.so.1, which libcgl (LGNC's DIRECTVIDEO and DIRECTAUDIO) calls; stock they
# drive MTAL's VDEC input buffers and PCM players, which the emulator does not have: the shims send
# both streams to the host (src/libhal_direct). Their exports and DILE's imports are W15U's and
# W15A's, name for name, and so is the audio HAL's numbering: HAL_AUDIO_DIRECT_Open takes ADEC0
# and ADEC1 as 0 and 1, MIXER0 to MIXER7 as 2 to 9 (MTAUDDEC_PlayPCM_open of the index less 2), and
# libdile_audio_direct refuses an index above 9.
hal_audio_direct_mixer0 = 2
hal_stock = {
  'libdile_gal': ['libdile_gal.so.1', 'libdile_gal.so.1.0.2', []],
  'libhal_vdec_direct': ['libhal_vdec_direct.so.0', 'libhal_vdec_direct.so.0.1.0', ['libhal_vdec_direct.so']],
  'libhal_audio_direct': ['libhal_audio_direct.so.0', 'libhal_audio_direct.so.0.1.0', ['libhal_audio_direct.so']],
}
# Where the media elements (guest/layers/soc/src/video) go: the stock plugins' directory, and which:
# W15L's GStreamer is 1.2.4 over GLib 2.34.3, and its media elements are MediaTek's gst-omx,
# libgstomx.so, whose gstomx.conf names the decoders (omxmtkh264dec, omxmtkaacdec, ...) and both
# default sinks (omxmtkvideosink, omxmtkaudiosink) with libmtal.so as their OpenMAX IL core.
# libmtal.so is MediaTek's whole MTAL, which tvservice and the HAL run on stock, and gst-omx is the
# only client of its IL core: the plugin is the stand-in (src/video/src/mtkomx.c).
gst_plugin_dir = 'usr/lib/gstreamer-1.0'
gst_elements = 'mtk-mtka5lr'
# The emulator's frame buffers in tvservice's physical memory (guest/layers/common/hal-common/physmem.c):
# 64 MiB from here. MT5882's DRAM starts at 0 (the kernel's uImage loads at 0x7FC0; env.o's memory
# plan splits 313 MiB for the kernel, FBM, frame buffers and TrustZone after it) and its registers
# are at 0xF0000000 (mach-mt53xx's IO base), so 0x80000000 is above any DRAM size W15L's hwopt has
# (DDR_SIZE_TYPE_T up to 3 GB is not this board's: 1.5 GB) and below the registers.
soc_phys_base = '0x80000000u'
# The GPU vendor libraries the gl layer replaces: W15L's Mali-450 driver is libmali.so.0.1 (EGL,
# GLES 1.1 and 2.0, r5p0 with UMP); libEGL.so.1.4 (147 KB, eglBindWaylandDisplayWL over libgm),
# libGLESv1_CM.so.1.1 and libGLESv2.so.2.0 NEED it, which the gl layer's Mesa libraries of those
# names replace. Only libmali NEEDs libUMP, so once libmali is Mesa, libUMP is never loaded and
# needs no stand-in (as on M2).
gl_vendor_stubs = []
gl_vendor_gl = 'mali'
gl_vendor_gl_needs = ['EGL', 'GLESv2', 'GLESv1_CM']

# this chip's part of the soc layer, after its base's (guest/layers/soc/meson.build)
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
