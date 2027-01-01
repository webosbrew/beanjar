# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# W22P K8LP: initial K7LP Realtek HAL and media boundary; runtime validation pending.
# PowerVR users link the standard EGL/GLES ABI, so Mesa supplies those libraries
# directly. Do not inherit K7LP's libmali vendor stand-in.
gl_vendor_stubs = []
gl_vendor_gl = ''
gl_vendor_gl_soname = ''
gl_standard_abi = true
# libgm-wayland (the broadcast services' caption window and hybridtv-manager's data broadcast) makes
# an EGLImage of a Mali native pixmap on each update, as on o22: libEGL.so.1 takes them
# (guest/layers/gl/meson.build, gl_egl_mali_pixmap). Every K8 and K25LP firmware in the collection
# ships it (mole to qilian); K3LP's and K2LP's have none and leave this unset.
gl_vendor_mali_pixmap = true
soc_layer_trees += ['--tree', meson.current_source_dir() / 'rootfs', '.']
# the Opus layout rules (src/video/meson.build): Realtek's decoder, 6 channels at most from K8 on
opus_decoder = 'rtk-k8'
