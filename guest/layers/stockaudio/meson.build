# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The stockaudio layer, build/layers/<chip>-<release>/stockaudio (LAYERS=...,stockaudio), where the
# chip sets gst_omx_split (W20H's k6hp): Realtek's stock audio path, for studying what it asks of the
# audio CPU. Nothing is heard: rtk.ko answers for the audio CPU (guest/kernel/modules/rtk) and logs
# the fw@ commands written to /dev/rtkaudio (/proc/rtk/writes).
#   rootfs/etc/emulator/stock-files  the stock libgstomx.so and libgstrtkalsa.so, which the
#                                    initramfs copies back over the soc layer's stand-ins
#   rootfs/usr/sbin/emulator-stockaudio  at boot, before the media server: the stock gstomx.conf
#                                    split, the audio sections for the stock plugin (bound over
#                                    /etc/xdg/gstomx.conf, which apps' jails copy), the video ones
#                                    for ours (/usr/share/emulator/gstomx); rtk.ko's write log on
#   usr/lib/gstreamer-1.0/libgstemuomx.so  our video decoders as their own plugin (emuomx_plugin,
#                                    guest/layers/soc/src/video/meson.build); dvovideosink stays the
#                                    soc layer's
if get_variable('gst_omx_split', false)
  layers += {'stockaudio': custom_target('stockaudio-layer',
    output: 'stockaudio-layer.stamp',
    depfile: 'stockaudio-layer.d',
    command: arm_stage + ['--out', layers_dir / 'stockaudio', '--stamp', '@OUTPUT@', '--depfile', '@DEPFILE@',
      '--tree', meson.current_source_dir() / 'rootfs', '.',
      '--file', emuomx_plugin, gst_plugin_dir / 'libgstemuomx.so', '755'],
    build_by_default: true)}
endif
