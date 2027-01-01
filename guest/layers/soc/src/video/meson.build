# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The media elements of the soc layer (guest/layers/soc): GStreamer elements in place of LG's hardware
# video and audio elements, which send the compressed streams to the host viewer through the
# webos.media.<n> ports (src/mediaport.c, include/webos-media.h). The chip's
# gst_elements (guest/layers/soc/<chip>/meson.build) names the set, after the stock plugins:
#   vdecsink (H13, M14: GStreamer 1.2.4, GLib 2.34; video milestones 1 and 2)
#     <gst_plugin_dir>/libgstlxvdecbin-1.0.so     "vdecsink"                       src/vdecsink.c
#     <gst_plugin_dir>/libgstadecsink-1.0.so      "adecsink"                       src/adecsink.c
#   lx (M16P: GStreamer 1.8.0, GLib 2.40; "Implemented: W17H's media elements"), lx-m16pp (M16PP:
#   the same over W18H's GStreamer 1.12.0, GLib 2.48), lx-m16 (M16: over W16M's GStreamer 1.2.4,
#   GLib 2.40), lx-m16p3 (M16P3, O18, O18K: over W19H's GStreamer 1.14.1, GLib 2.48, the plugin files
#   named without -1.0 and the audio as below), lx-h15 (H15: over W15H's GStreamer 1.2.4, GLib 2.34, the video decoder and sink
#   together in <gst_plugin_dir>/libgstomx-1.0.so, plugin "omx", as W15H's own)
#     <gst_plugin_dir>/libgstlxvideodec-1.0.so   "omx_lxvideodec", "lxvideodec"   src/lxvideodec.c
#     <gst_plugin_dir>/libgstlxvideosink-1.0.so   "omx_lxvideosink", "lxvideosink" src/lxvideosink.c
#     <gst_plugin_dir>/libgstaudiodec-1.0.so      "audio_dec"                      src/audiodec.c
#     <gst_plugin_dir>/libgstaudiosink-1.0.so     "audio_sink"                     src/audiosink.c
#   mstar-m2, mstar-m3 (M2: GStreamer 1.2.4, GLib 2.40; M3: GStreamer 1.12.0, GLib 2.48;
#   "Implemented: MStar's media elements")
#     <gst_plugin_dir>/libgstomx.so               gstomx.conf's: "omxh264dec", ...,
#                                                 "omxaacdec", ..., "omxaudiosink" src/omx.c
#     <gst_plugin_dir>/libgstmvsink.so            "mvsink"                         src/mvsink.c
#     <gst_plugin_dir>/libgstmasink.so            "masink"                         src/masink.c
#   mstar-lm21a, mstar-lm21an, mstar-lm21ann (W21A: GStreamer 1.16.2, W22A, W23A: 1.18, all held to
#   GLib 2.58; MediaTek's builds of the same three: MSTAR_REL 21, 22, 23)
#     as mstar-m3, and gstomx.conf's "omxaudiopassthroughsink", which LM21's audio decoders feed;
#     W22A and W23A have no masink (none staged there). Their registry is frozen as O22's.
#   rtk-k5lp, rtk-k6lp, rtk-k7lp (W19P: GStreamer 1.14.1, GLib 2.48; W20L: 1.14.4, GLib 2.58;
#   W21P: 1.16.2, GLib 2.58; "Implemented: Realtek's media elements"); rtk-k2lp, rtk-k3lp (W16P:
#   1.2.4, W17P: 1.8.0, both GLib 2.40), whose video sink's plugin file is libgstdirectvo.so
#     <gst_plugin_dir>/libgstomx.so               gstomx.conf's: "omxh264dec", ..., "omxaacdec", ...
#                                                                                  src/rtkomx.c
#     <gst_plugin_dir>/libgstdvo.so               "dvovideosink"                   src/dvosink.c
#       (K2LP, K3LP: libgstdirectvo.so)
#     <gst_plugin_dir>/libgstrtkalsa.so           "rtkalsasink"                    src/rtkalsa.c
#     <gst_plugin_dir>/libgstrvscale.so           "rvscale" (where the firmware has it: K8)
#                                                                                  src/rvscale.c
#   mtk-mtka5lr (W15L: GStreamer 1.2.4, GLib 2.34; MediaTek's gst-omx, its sinks in the same plugin)
#     <gst_plugin_dir>/libgstomx.so               gstomx.conf's: "omxmtkh264dec", ...,
#                                                 "omxmtkaacdec", ..., "omxmtkvideosink",
#                                                 "omxmtkaudiosink"                src/mtkomx.c
#     libgstmtkaudiodecodebin.so stays stock: a bin that autoplugs the omxmtk* audio decoders by
#     name (ours), with no hardware of its own, unranked by gstcool.conf (mediafiles.KEPT_STOCK)
# The sinks of lx and mstar share essink.c, each plugin with its own copy of its abstract type.
# gst_plugin_dir is the chip's: mnt/lg/res/lglib/gstreamer-1.0 on H13, usr/lib/gstreamer-1.0 on
# the others. The files keep the stock names and directory (on the rootfs, not in the
# tvservice pak), so the overlay replaces them as a firmware update would; GStreamer notices the
# changed size and mtime against its registry cache and rescans just these files.
#
# The firmware's GStreamer headers come from the pinned upstream tarball (subprojects/gstreamer.wrap,
# gstreamer18.wrap, gstreamer112.wrap, gstreamer1141.wrap, ...), for compiling only; GLib headers from the SDK's sysroot (its pkg-config), held
# to the firmware's GLib API. The plugins link the firmware's libraries, with -z defs: a GLib or
# GStreamer symbol newer than the firmware's fails here, not at dlopen.
gst_set = {
  'vdecsink': {'wrap': 'gstreamer', 'glib': '2_34', 'args': [], 'plugins': {
    'gstlxvdecbin-1.0': ['vdecsink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
    'gstadecsink-1.0': ['adecsink.c', 'esdec.c', 'mediaport.c']},
    'stock': ['gstlxvdecbin-1.0']},
  'lx': {'wrap': 'gstreamer18', 'glib': '2_40', 'args': [], 'plugins': {
    'gstlxvideodec-1.0': ['lxvideodec.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
    'gstlxvideosink-1.0': ['lxvideosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
    'gstaudiodec-1.0': ['audiodec.c', 'esdec.c', 'mediaport.c'],
    'gstaudiosink-1.0': ['audiosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c']},
    'stock': ['gstlxvideodec-1.0', 'gstlxvideosink-1.0', 'gstaudiodec-1.0', 'gstaudiosink-1.0']},
}
# M16 (W16M, W16N): M16P's elements over W16M's GStreamer 1.2.4, GLib 2.40
gst_set += {'lx-m16': {'wrap': 'gstreamer', 'glib': '2_40', 'args': [], 'plugins': gst_set['lx']['plugins'],
  'stock': gst_set['lx']['stock']}}
# H15 (W15H): M16P's elements over W15H's GStreamer 1.2.4, GLib 2.34, the video decoder and sink
# in one plugin file as the stock libgstomx-1.0.so (src/lxomx.c)
gst_set += {'lx-h15': {'wrap': 'gstreamer', 'glib': '2_34', 'args': ['-DLX_OMX_BUNDLE'], 'plugins': {
  'gstomx-1.0': ['lxomx.c', 'lxvideodec.c', 'lxvideosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstaudiodec-1.0': gst_set['lx']['plugins']['gstaudiodec-1.0'],
  'gstaudiosink-1.0': gst_set['lx']['plugins']['gstaudiosink-1.0']},
  'stock': ['gstomx-1.0', 'gstaudiodec-1.0', 'gstaudiosink-1.0']}}
# M16PP (W18H, W18M): M16P's elements over W18H's GStreamer 1.12.0, GLib 2.48, and the audio
# elements of the plugins W18H adds beside M16P's (LX_AUDIO_NEW, src/audiodec.c, audiosink.c):
#     <gst_plugin_dir>/libgstaudiodec_new-1.0.so  "aac_audiodec", ...              src/audiodec.c
#     <gst_plugin_dir>/libgstaudiosink_new-1.0.so "audiosink"                      src/audiosink.c
# W18H's gstcool.conf ranks audio_dec and audio_sink 0, the per-codec decoders 290, and makes
# audiosink the default audio sink: its pipelines use only the new ones.
gst_set += {'lx-m16pp': {'wrap': 'gstreamer112', 'glib': '2_48', 'args': [],
  'plugins': gst_set['lx']['plugins'] + {
    'gstaudiodec_new-1.0': gst_set['lx']['plugins']['gstaudiodec-1.0'],
    'gstaudiosink_new-1.0': gst_set['lx']['plugins']['gstaudiosink-1.0']},
  'stock': gst_set['lx']['stock'] + ['gstaudiodec_new-1.0', 'gstaudiosink_new-1.0'],
  'plugin_args': {'gstaudiodec_new-1.0': ['-DLX_AUDIO_NEW'], 'gstaudiosink_new-1.0': ['-DLX_AUDIO_NEW']}}}
# M16P3 (W19H; W19O, W19K): M16P's video elements over W19H's GStreamer 1.14.1, GLib 2.48, under
# the stock plugin files without the -1.0 suffix, with W19H's properties (LX_M16P3), and W18H's
# new audio elements under the LX names (LX_AUDIO_LX, src/audiodec.c, audiosink.c):
#     <gst_plugin_dir>/libgstlxvideodec.so       "omx_lxvideodec", "lxvideodec"   src/lxvideodec.c
#     <gst_plugin_dir>/libgstlxvideosink.so      "omx_lxvideosink", "lxvideosink" src/lxvideosink.c
#     <gst_plugin_dir>/libgstlxaudiodec.so       "aac_audiodec", ...              src/audiodec.c
#     <gst_plugin_dir>/libgstlxaudiosink.so      "audiosink"                      src/audiosink.c
# W19H's gstcool.conf is W18H's: the per-codec decoders 290, audiosink the default audio sink.
# The stock lxvideodec also has dvbin (Dolby Vision), which is left out: no stream here has it.
gst_set += {'lx-m16p3': {'wrap': 'gstreamer1141', 'glib': '2_48', 'args': ['-DLX_M16P3'],
  'plugins': {
    'gstlxvideodec': gst_set['lx']['plugins']['gstlxvideodec-1.0'],
    'gstlxvideosink': gst_set['lx']['plugins']['gstlxvideosink-1.0'],
    'gstlxaudiodec': gst_set['lx']['plugins']['gstaudiodec-1.0'],
    'gstlxaudiosink': gst_set['lx']['plugins']['gstaudiosink-1.0']},
  'stock': ['gstlxvideodec', 'gstlxvideosink', 'gstlxaudiodec', 'gstlxaudiosink'],
  'plugin_args': {'gstlxaudiodec': ['-DLX_AUDIO_NEW', '-DLX_AUDIO_LX'],
                  'gstlxaudiosink': ['-DLX_AUDIO_NEW', '-DLX_AUDIO_LX']}}}
mstar_stock = ['gstomx']
mstar_plugins = {
  'gstomx': ['omx.c', 'omxconf.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstmvsink': ['mvsink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstmasink': ['masink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c']}
gst_set += {
  'mstar-m2': {'wrap': 'gstreamer', 'glib': '2_40', 'args': ['-DMSTAR_REL=16'], 'plugins': mstar_plugins, 'stock': mstar_stock},
  'mstar-m3': {'wrap': 'gstreamer112', 'glib': '2_48', 'args': ['-DMSTAR_REL=18'], 'plugins': mstar_plugins, 'stock': mstar_stock},
  # M2R (W17R): MStar's elements over W17R's GStreamer 1.8.0, GLib 2.40
  'mstar-m2r': {'wrap': 'gstreamer18', 'glib': '2_40', 'args': ['-DMSTAR_REL=16'], 'plugins': mstar_plugins, 'stock': mstar_stock},
  # M3R (W19R): M3's elements over W19R's GStreamer 1.14.1, the same GLib 2.48
  'mstar-m3r': {'wrap': 'gstreamer1141', 'glib': '2_48', 'args': ['-DMSTAR_REL=18'], 'plugins': mstar_plugins, 'stock': mstar_stock},
  # LM15U (W15U): W16R's elements over W15U's GLib 2.34; no masink, as the stock libgstmasink.so
  # fails to load there (it imports msil_audio_ErrorString, which no W15U library defines). LM14A
  # (W15A, W15B) takes this set too: the same GStreamer, GLib, gstomx.conf and plugin files.
  'mstar-lm15u': {'wrap': 'gstreamer', 'glib': '2_34', 'args': ['-DMSTAR_REL=15'],
                  'plugins': {'gstomx': mstar_plugins['gstomx'], 'gstmvsink': mstar_plugins['gstmvsink']},
                  'stock': mstar_stock},
}
rtk_plugins = {
  'gstomx': ['rtkomx.c', 'omxconf.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstdvo': ['dvosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstrtkalsa': ['rtkalsa.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c']}
rtk_directvo_plugins = {
  'gstomx': rtk_plugins['gstomx'],
  'gstdirectvo': rtk_plugins['gstdvo'],
  'gstrtkalsa': rtk_plugins['gstrtkalsa']}
gst_set += {
  'rtk-k2lp': {'wrap': 'gstreamer', 'glib': '2_40', 'args': ['-DRTK_REL=16'], 'plugins': rtk_directvo_plugins,
               'stock': ['gstomx', 'gstdirectvo', 'gstrtkalsa']},
  'rtk-k3lp': {'wrap': 'gstreamer18', 'glib': '2_40', 'args': ['-DRTK_REL=17'], 'plugins': rtk_directvo_plugins,
               'stock': ['gstomx', 'gstdirectvo', 'gstrtkalsa']},
  'rtk-k5lp': {'wrap': 'gstreamer1141', 'glib': '2_48', 'args': ['-DRTK_REL=19'], 'plugins': rtk_plugins,
               'stock': ['gstomx', 'gstdvo', 'gstrtkalsa']},
  'rtk-k6lp': {'wrap': 'gstreamer1144', 'glib': '2_58', 'args': ['-DRTK_REL=20'], 'plugins': rtk_plugins,
               'stock': ['gstomx', 'gstdvo', 'gstrtkalsa']},
  'rtk-k7lp': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DRTK_REL=21'], 'plugins': rtk_plugins,
               'stock': ['gstomx', 'gstdvo', 'gstrtkalsa']},
}
gst_set += {
  'mtk-mtka5lr': {'wrap': 'gstreamer', 'glib': '2_34', 'args': [], 'plugins': {
    'gstomx': ['mtkomx.c', 'omxconf.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c']}},
}
#   lx-o22, lx-o22n, lx-o22n2, lx-o22-ponytail, lx-o22-queue (W22O mullet and number1, W23O, W24G,
#   W22O ponytail and queue: GStreamer 1.18 to 1.24, held to GLib 2.58; clear H.264, HEVC, MPEG-2,
#   VP9 and AAC); lx-o22-ponytail-dts, lx-o22-queue-dts (the other chips' ponytail and queue)
#     <gst_plugin_dir>/libgstlxvideodec.so       "omx_lxvideodec", "lxvideodec"   src/lxvideodec.c
#     <gst_plugin_dir>/libgstlxvideosink.so      "omx_lxvideosink", "lxvideosink" src/lxvideosink.c
#     <gst_plugin_dir>/libgstlgaudiodec.so       "aac_audiodec"                   src/audiodec.c
#     <gst_plugin_dir>/libgstlgaudiosink.so      "audiosink"                      src/audiosink.c
# The modern LX names are the same on all; LX_REL (WEBOS_MULLET to WEBOS_QUEUE, props.h) carries what each
# firmware's own elements add (gst-inspect of each). Compiled
# against the 1.16 baseline, linked to the firmware's 1.18. Their media stack reads a frozen
# registry (81-ums.conf: GST_REGISTRY_UPDATE=no), so the layer lets GStreamer rescan it.
modern_lx = {
  'gstlxvideodec': ['lxvideodec.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstlxvideosink': ['lxvideosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c'],
  'gstlgaudiodec': ['audiodec.c', 'esdec.c', 'mediaport.c'],
  'gstlgaudiosink': ['audiosink.c', 'essink.c', 'esdec.c', 'streaminfo.c', 'mediaport.c']}
modern_lx_stock = ['gstlxvideodec', 'gstlxvideosink', 'gstlgaudiodec', 'gstlgaudiosink']
modern_lx_files = [['90-emulator-media.conf', 'etc/systemd/system.conf.d/90-emulator-media.conf']]
gst_set += {
  'lx-o22': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_MULLET'],
             'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  'lx-o22n': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_NUMBER1'],
              'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  'lx-o22n2': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_OMBRE'],
               'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  'lx-o22-ponytail': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_PONYTAIL'],
                      'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  'lx-o22-queue': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_QUEUE'],
                   'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  # W22O's ponytail and queue audio builds with DTS kept (LX_DTS: dts-seamless, dts_audiodec), as
  # W23O's, W24G's and W24O's of those releases are (gst-inspect of W24G 33.31 and 43.21, W23O 44.00)
  'lx-o22-ponytail-dts': {'wrap': 'gstreamer1162', 'glib': '2_58',
                          'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_PONYTAIL', '-DLX_DTS'],
                          'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
  'lx-o22-queue-dts': {'wrap': 'gstreamer1162', 'glib': '2_58',
                       'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_QUEUE', '-DLX_DTS'],
                       'plugins': modern_lx, 'stock': modern_lx_stock, 'files': modern_lx_files},
}
#   lx-o20 (W21O and W21K kisscurl, O20N and E60N: GStreamer 1.16.2, GLib 2.58): the modern LX
#   elements under the older LX names, LX_REL kisscurl (gst-inspect of W21K 03.70.25 under qemu-arm)
#     <gst_plugin_dir>/libgstlxaudiodec.so       "aac_audiodec", ...              src/audiodec.c
#     <gst_plugin_dir>/libgstlxaudiosink.so      "audiosink"                      src/audiosink.c
gst_set += {
  'lx-o20': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DO22N2_MEDIA', '-DLX_REL=WEBOS_KISSCURL'],
             'plugins': {'gstlxvideodec': modern_lx['gstlxvideodec'],
                         'gstlxvideosink': modern_lx['gstlxvideosink'],
                         'gstlxaudiodec': modern_lx['gstlgaudiodec'],
                         'gstlxaudiosink': modern_lx['gstlgaudiosink']},
             'stock': ['gstlxvideodec', 'gstlxvideosink', 'gstlxaudiodec', 'gstlxaudiosink'],
             'files': modern_lx_files},
}
#   lx-o20-jhericurl (W20O jhericurl: GStreamer 1.14.4, GLib 2.58): lx-o20's elements against 1.14,
#   which refuses a plugin built for 1.16 ("incompatible version (plugin: 1.16, gst: 1,14)")
gst_set += {
  'lx-o20-jhericurl': gst_set['lx-o20'] + {'wrap': 'gstreamer1144'},
}
mstar_lm21n_plugins = {'gstomx': mstar_plugins['gstomx'], 'gstmvsink': mstar_plugins['gstmvsink']}
gst_set += {
  'mstar-lm21a': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DMSTAR_REL=21'],
                  'plugins': mstar_plugins, 'stock': mstar_stock, 'files': modern_lx_files},
  # N21D (lm21u): W21A's elements, with its analog omxaudiosink also taking the passthrough caps
  # (omx.c, MSTAR_N21D)
  'mstar-lm21u': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DMSTAR_REL=21', '-DMSTAR_N21D'],
                  'plugins': mstar_plugins, 'stock': mstar_stock, 'files': modern_lx_files},
  'mstar-lm21an': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DMSTAR_REL=22'],
                   'plugins': mstar_lm21n_plugins, 'stock': mstar_stock, 'files': modern_lx_files},
  'mstar-lm21ann': {'wrap': 'gstreamer1162', 'glib': '2_58', 'args': ['-DMSTAR_REL=23'],
                    'plugins': mstar_lm21n_plugins, 'stock': mstar_stock, 'files': modern_lx_files},
}
gst_set = gst_set[get_variable('gst_elements', 'vdecsink')]
gst_headers = custom_target('gst-headers',
  output: 'gst-headers.h',                 # a stamp; a header, so compiles wait for it
  depends: sources[gst_set['wrap']]['stamp'],
  depend_files: files('gst-headers.sh'),
  env: {'GLIB_MKENUMS': find_program('glib-mkenums', native: true).full_path()},
  command: [files('gst-headers.sh'), sources[gst_set['wrap']]['dir'],
            meson.current_build_dir() / 'gst-include', '@OUTPUT@'])
glib_headers = dependency('gobject-2.0').partial_dependency(compile_args: true)
video_args = ['-Wno-unused-parameter', '-Wno-deprecated-declarations', '-Wno-missing-field-initializers',
  '-I' + meson.current_build_dir() / 'gst-include/gstreamer-1.0',
  '-DGLIB_VERSION_MIN_REQUIRED=GLIB_VERSION_' + gst_set['glib'],
  '-DGLIB_VERSION_MAX_ALLOWED=GLIB_VERSION_' + gst_set['glib'],
  '-DGST_DISABLE_DEPRECATED']
video_args += gst_set['args']
# How the target's decoder picks an Opus stream's layout (host/media/decode/caps.c,
# docs/research/opus-layouts.md), by the chip's opus_decoder and the release: named in the caps the
# elements send to the host (mediaport.c). None: the host's default.
opus_decoder = get_variable('opus_decoder', '')
opus_layout = ''
if 'jhericurl' in webos_reached and 'spacebuns' not in webos_reached and opus_decoder.startswith('rtk')
  opus_layout = 'header-channels'
elif 'kisscurl' in webos_reached and 'spacebuns' not in webos_reached and opus_decoder == 'mtk-lm21'
  opus_layout = 'sink-channels'
elif 'jhericurl' in webos_reached and 'ombre' not in webos_reached and opus_decoder.startswith('lg')
  opus_layout = 'table'
elif 'ombre' in webos_reached and opus_decoder == 'lg-o22'
  # O24, O24N and O26 take O22's rule as a guess: their DSP images are encrypted
  opus_layout = 'header'
endif
if opus_layout != ''
  video_args += '-DOPUS_LAYOUT="' + opus_layout + '"'
  if opus_decoder in ['rtk-k8', 'mtk-lm21']
    video_args += '-DOPUS_MAX_CHANNELS=6'
  endif
endif
# The firmware's GStreamer and GLib: their stubs (fw_stubs, guest/targets/meson.build).
video_link = ['-Wl,-z,defs', '-Wl,--allow-shlib-undefined', '-Wl,--as-needed']
video_link_depends = []
foreach lib : ['libgstaudio-1.0.so.0', 'libgstvideo-1.0.so.0', 'libgstbase-1.0.so.0', 'libgstreamer-1.0.so.0',
               'libgobject-2.0.so.0', 'libglib-2.0.so.0']
  fw_questions += 'lib usr/lib/' + lib
  if 'usr/lib/' + lib in fw_stubs
    video_link += fw_stubs['usr/lib/' + lib].full_path()
    video_link_depends += fw_stubs['usr/lib/' + lib]
  endif
endforeach
# Plugins are loaded with dlopen: modules, no SONAME (as GStreamer's own). In the soc layer
# (../meson.build stages them).
video_layer_args = []
# The stock tables (src/stock.h): what each stock plugin file of the set's "stock" list registers in
# the firmware the chip's gst_stock names (guest/layers/soc/<chip>/meson.build, beside gst_elements),
# stock/<gst_stock>/<plugin>.h, written by scripts/media-stock-tables from that firmware's own file.
gst_stock = get_variable('gst_stock', '')
if gst_set.get('stock', []).length() > 0 and gst_stock == ''
  error('soc ' + soc + ': element set ' + get_variable('gst_elements', 'vdecsink') + ' takes stock tables: no gst_stock')
endif
foreach name, srcs : gst_set['plugins']
  paths = []
  foreach f : srcs
    paths += 'src' / f
  endforeach
  stock_args = []
  if gst_set.get('stock', []).contains(name)
    stock_args = ['-DSTOCK_TABLE="' + gst_stock + '/' + name + '.h"']
  endif
  plugin = shared_module(name, files(paths), gst_headers,
    c_args: video_args + ['-DESSINK_TYPE_NAME="EsSink-' + name.replace('.', '_') + '"']
      + stock_args + gst_set.get('plugin_args', {}).get(name, []), link_args: video_link,
    include_directories: include_directories('stock'),
    link_depends: video_link_depends, dependencies: glib_headers)
  video_layer_args += ['--file', plugin, gst_plugin_dir / 'lib' + name + '.so', '755']
  # Realtek's gst-omx: the factories and ranks of the stock registration, read by the firmware's
  # GStreamer under qemu-arm (tests/integration/layers/test_omx_registration.py; skipped without it)
  if srcs.contains('rtkomx.c')
    guest_test_artefacts += {'omx_plugin': plugin.full_path()}
    guest_test_depends += plugin
  endif
endforeach
# The stockaudio layer's video half of our gst-omx (gst_omx_split, the chip's meson.build;
# guest/layers/stockaudio): src/rtkomx.c as its own plugin, libgstemuomx.so (RTK_OMX_SPLIT), beside
# the stock libgstomx.so that layer takes back for the audio decoders. Its conf is the one that
# layer writes at boot, under /usr/share, which native apps' jails mount too (/run they do not).
if get_variable('gst_omx_split', false)
  if gst_set['plugins'] != rtk_plugins
    error('gst_omx_split: only for Realtek\'s gst-omx (rtk-*), not ' + get_variable('gst_elements', ''))
  endif
  paths = []
  foreach f : rtk_plugins['gstomx']
    paths += 'src' / f
  endforeach
  emuomx_plugin = shared_module('gstemuomx', files(paths), gst_headers,
    c_args: video_args + ['-DSTOCK_TABLE="' + gst_stock + '/gstomx.h"', '-DRTK_OMX_SPLIT',
                          '-DRTK_OMX_SPLIT_CONF_DIR="/usr/share/emulator/gstomx/emu"'],
    link_args: video_link, include_directories: include_directories('stock'),
    link_depends: video_link_depends, dependencies: glib_headers)
  guest_test_artefacts += {'emuomx_plugin': emuomx_plugin.full_path()}
  guest_test_depends += emuomx_plugin
endif
# K8's Realtek rvscale (W22H: the camera player's PTZ pipeline; src/rvscale.c), where the
# firmware has the stock plugin: its instance init asserts in se_open without the SoC's scaler.
if gst_set['plugins'] == rtk_plugins
  fw_questions += 'path ' + gst_plugin_dir / 'libgstrvscale.so'
endif
if gst_set['plugins'] == rtk_plugins and fw_path.get(gst_plugin_dir / 'libgstrvscale.so', false)
  plugin = shared_module('gstrvscale', files('src/rvscale.c'), gst_headers,
    c_args: video_args, link_args: video_link, link_depends: video_link_depends, dependencies: glib_headers)
  video_layer_args += ['--file', plugin, gst_plugin_dir / 'libgstrvscale.so', '755']
endif
foreach f : gst_set.get('files', [])
  video_layer_args += ['--file', files(f[0]), f[1], '644']
endforeach
