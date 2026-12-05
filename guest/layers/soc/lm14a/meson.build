# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The MStar LM14A (LG's LM14A platform), W15A's SoC: the values the soc layer
# (guest/layers/soc/meson.build) and the common layer's hal_common are built with for this chip.
# rootfs/ is this chip's part of the soc layer:
#   etc/init/kdrivers.override, gpu-libs.override
#                                       the kdriver (kdrv_lm14a.ko, MStar ALSA) and Mali jobs,
#                                       nothing to load here
#   etc/emulator/board.cmdline          the bootloader's parameters (W15A's MBoot format)
#
# W15A is the beehive userland over an MStar Utopia2K vendor side, all of it in the rootfs (no
# bsppart), laid out as W16R's bsppart is: MStar's Utopia user side linked into libkadaptor.so.0.1.0
# (no SONAME), which runs stock on the emulator's MStar drivers (guest/kernel/modules/mstar-utopia,
# LM14A's parameters in guest/targets/soc/lm14a.toml), LG's HAL names with .so.0 files
# (libhal_lm14a.so.0, libhal_crypto.so, libhalgal.so), and a Mali-400 MP driver (libmali.so.0.1).

# The stock libraries the shims (guest/layers/soc/src/<name>) replace: name -> [the soname the
# shim takes, the stock file it NEEDs, [other names in usr/lib made links to the shim]].
# libdile_gal, the graphics stand-in: gm, libgm, libim and tvservice NEED libdile_gal.so.1
# (1.0.2, as W15M's and W15U's), the pass-through to libhalgal over KADP's MApi_GFX/GOP; the shim
# answers above it, so MStar's 2D engine and display planes are never reached from there.
# libkadaptor: MStar's KADP (libkadaptor.so.0.1.0, no SONAME: libhal_lm14a, libhal_vdec_direct and
# the other HALs NEED libkadaptor.so), whose XC window calls run on a user-mode Utopia instance as
# on W16R and W15U (MApi_XC_SetWindow, GenerateBlackVideo, ..ForBothWin, EnableMainWindow and
# EnableWindow, W15B's DisableSubWindow, called through its PLT beside UtopiaOpen and
# UtopiaIoctl): the shim passes them to a kernel-mode one too, for mstar-utopia.ko's window
# decoder (src/libkadaptor/kadaptor-xc.c, the numbers from soc/lm14a.toml's xc_window). It also
# exports W16R's mbrg_outputsource_scaler_SetDSDispWindow, which W15U's KADP lacks.
# libhal_vdec_direct, libhal_audio_direct: the rootfs's direct decoder and audio output (SONAMEs
# libhal_vdec_direct.so and libhal_audio_direct.so, NEEDing libkadaptor.so), under the rootfs's
# stock libdile_vdec_direct.so.1 and libdile_audio_direct.so.1, which libcgl (LGNC's DIRECTVIDEO
# and DIRECTAUDIO) calls: the shims send both streams to the host (src/libhal_direct). Their
# exports and DILE's imports are W15U's, name for name, and so is the audio HAL's numbering:
# HAL_AUDIO_DIRECT_Open's ten-entry table takes ADEC0 and ADEC1 as 0 and 1, MIXER0 to MIXER7 as 2
# to 9, and libdile_audio_direct refuses an index above 9 (W15A's and W15B's alike).
hal_audio_direct_mixer0 = 2
hal_stock = {
  'libdile_gal': ['libdile_gal.so.1', 'libdile_gal.so.1.0.2', []],
  'libkadaptor': ['libkadaptor.so', 'libkadaptor.so.0.1.0', []],
  'libhal_vdec_direct': ['libhal_vdec_direct.so', 'libhal_vdec_direct.so.0.1.0', ['libhal_vdec_direct.so.0']],
  'libhal_audio_direct': ['libhal_audio_direct.so', 'libhal_audio_direct.so.0.1.0', ['libhal_audio_direct.so.0']],
}
kadaptor_source = ['kadaptor-xc.c']
# Where the media elements (guest/layers/soc/src/video) go: the stock plugins' directory, and which:
# W15A's GStreamer is 1.2.4 over GLib 2.34.3 and its gstomx.conf is W15U's byte for byte, over
# W15U's plugin files: MStar's gst-omx decoders and omxaudiosink (libgstomx.so) and mvsink. Its
# libgstmasink.so imports msil_audio_ErrorString, which its libmsil_lm14a does not define, as on
# W15U. So W15U's set. No OpenMAX core stand-in: W15A has no NDL Esplayer (libndl-directmedia2),
# the only other client of libOMX.MStar.
gst_plugin_dir = 'usr/lib/gstreamer-1.0'
gst_elements = 'mstar-lm15u'
gst_stock = 'lm15u-beehive'
# The emulator's frame buffers in tvservice's physical memory (guest/layers/common/hal-common/physmem.c):
# 64 MiB from here. LM14A's DRAM is two 1 GiB MIUs (tee/mmap.ini: MIU_DRAM_LEN0 and _LEN1,
# MIU_INTERVAL 0x80000000); MIU0 is at 0x20000000 on the bus (the uImage loads at 0x20208000), so
# the first address above it is 0x60000000, below MIU1's.
soc_phys_base = '0x60000000u'
# The GPU vendor libraries the gl layer replaces: W15A's Mali-400 driver is one library,
# libmali.so.0.1 (EGL, GLES 1.1 and 2.0, the Wayland EGL platform), with libEGL.so.1.4,
# libGLESv1_CM.so.1.1, libGLESv2.so.2.0 and libwayland-egl.so.0.1 as 3 KB wrappers NEEDing it, as
# on M2. Only libmali NEEDs libUMP, so once libmali is Mesa, libUMP is never loaded.
gl_vendor_stubs = []
gl_vendor_gl = 'mali'
gl_vendor_gl_needs = ['EGL', 'GLESv2', 'GLESv1_CM']

# this chip's part of the soc layer, after its base's (guest/layers/soc/meson.build)
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
