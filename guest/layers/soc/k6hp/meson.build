# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# K6HP inherits the Realtek K6 HAL boundary; this board supplies its own command line.
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
# libhal_vdec_direct, libhal_audio_direct: W20H's bsppart's direct decoder and audio output (SONAMEs
# libhal_vdec_direct.so and libhal_audio_direct.so), under the rootfs's stock libdile_vdec_direct
# and libdile_audio_direct, which LGNC's DIRECTVIDEO/DIRECTAUDIO open; the shims send both streams
# to the host, as on K5LP (src/libhal_direct).
hal_stock += {
  'libhal_vdec_direct': ['libhal_vdec_direct.so', 'libhal_vdec_direct.so.1.0.0', ['libhal_vdec_direct.so.1'], 'bsppart'],
  'libhal_audio_direct': ['libhal_audio_direct.so', 'libhal_audio_direct.so.1.0.0', ['libhal_audio_direct.so.1'], 'bsppart'],
}
