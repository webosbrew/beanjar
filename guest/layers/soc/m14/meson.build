# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The LG M14 (LG1156), WT1M's and W15M's SoC: the values the soc layer (guest/layers/soc/meson.build) and the
# common layer's hal_common are built with for this chip. Its base is H13 (base: guest/layers/soc/h13 is read first): H13's jobs, with M14's board.cmdline
# (rootfs/), stock libraries and media directory; the frame buffers' place and the PowerVR
# stand-ins are H13's.

# The stock libraries the shims (guest/layers/soc/src/<name>) replace: name -> [the soname the shim
# takes, the stock file it NEEDs, [other names in usr/lib made links to the shim]], and where the
# media elements (guest/layers/soc/src/video) go. M14's firmwares carry two generations of LG's
# HAL, told apart by what the rootfs holds (fw_path), not by the release's name.
#
# WT1M (afro) has H13's generation: libhal_lg115x.so.0.0.0, libdile_vt.so.0.1.0, libdile_gal.so.1.0.2
# and libhal_crypto.so.0.1.0, with the media elements among the stock plugins in
# mnt/lg/res/lglib/gstreamer-1.0: the base's table and directory, unchanged.
#
# W15M (beehive) ships each HAL library once, as <name>.so.2.0.0 (SONAME <name>.so.2), with the old
# generation's names .so.0 and .so.0.1.0 as links to it. tvservice and securitymanager NEED
# libhal_lg115x.so.2 and libhal_crypto.so.2; remotediag alone NEEDs libhal_crypto.so.0, which
# becomes a link to the shim so that it cannot load LG's file without it. gm, libgm, libim and
# tvservice NEED libdile_gal.so.1 (unchanged from H13). All the functions the three shims define are
# exported by these files. Not built there: libdile_vt. W15M's libdile_vt.so.0.1.0 is DILE_VT's
# newer interface (it adds DILE_VT_Init, _Start, _Stop, _Finalize, _GetInputVideoInfo, _WaitVsync,
# ... over H13's and takes libhal_vt.so.2 below it); the shim implements the older one. tv.capture's
# video plane is LG's library until then. W15M keeps libgstlxvdecbin-1.0.so and
# libgstadecsink-1.0.so with GStreamer's own plugins (GStreamer 1.2.4 and GLib 2.34.3, as WT1H).
# the stock tables of its media stand-ins (src/video/stock.h): W15M's libgstlxvdecbin-1.0.so
gst_stock = 'm14-afro'
m14_hal2 = 'usr/lib/libhal_lg115x.so.2.0.0'
fw_questions += 'path ' + m14_hal2
if fw_path.get(m14_hal2, false)
  hal_stock = {
    'libhal_lg115x': ['libhal_lg115x.so.2', 'libhal_lg115x.so.2.0.0', []],
    'libdile_gal': ['libdile_gal.so.1', 'libdile_gal.so.1.0.2', []],
    'libhal_crypto': ['libhal_crypto.so.2', 'libhal_crypto.so.2.0.0', ['libhal_crypto.so.0']],
    'libhal_vdec_direct': ['libhal_vdec_direct.so.2', 'libhal_vdec_direct.so.2.0.0', ['libhal_vdec_direct.so.0']],
    'libhal_audio_direct': ['libhal_audio_direct.so.2', 'libhal_audio_direct.so.2.0.0', ['libhal_audio_direct.so.0']],
  }
  # libhal_vdec_direct, libhal_audio_direct: the same pair under the same .so.1 DILE libraries
  # (libdile_vdec_direct and libdile_audio_direct NEED the .so.2 files, with the same imports as
  # H13's: Open(fourcc, width, height, 3D type), SetDEId, Play, Stop, Close, GetVideoInfo; Open,
  # Start(codec, rate, channels, bits), Write, ... SetNoDelayParam). The audio HAL's Open takes
  # indices 0 to 9 (ADEC0, ADEC1, MIXER0 to MIXER7): the first mixer is 2, as H13's. The stock
  # HAL's links .so and .so.0.1.0 stay as they are; .so.0 becomes a link to the shim.
  hal_audio_direct_mixer0 = 2
  gst_plugin_dir = 'usr/lib/gstreamer-1.0'
  # NDL's Esplayer (libndl-directmedia2.so.1) drives LG's OpenMAX IL core, NEEDing it alone; the
  # core's other libraries (libkadaptor, liblxv) stay. The stand-in replaces the file
  # (src/omx_core): the clock, decoders and renderers with their tunnels, to the host.
  omx_core = 'usr/lib/libopenmaxil.so.2.0.0'
  omx_core_vendor = 'lg'
endif
# The emulator's frame buffers (soc_phys_base) at H13's place: on M14 B0 the DDR ends at
# 0xA0000000 (LG's kdriver platform_init.c for M14: DDR1's display area 0x90000000-0x9FFFFFFF) and
# the registers start at 0xC0000000 (lg1156.dts; the GFX block at 0xC000B000), so the hole is the
# same. The PowerVR (SGX) libraries the gl layer replaces are H13's (gl_vendor_stubs): W15M's
# usr/lib has libIMGegl.so.0.1, libsrv_um.so.0.1 and libglslcompiler.so.0.1 with their links; no
# vendor GL library by another name.

# this chip's part of the soc layer, after its base's (guest/layers/soc/meson.build)
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
