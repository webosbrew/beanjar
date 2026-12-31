# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The compiled unit checks: C programs against the sources they test, built and run by Meson
# (`meson test -C build/host --suite unit`); `pytest tests/unit` runs the Python ones.

# host/media (the media-helper's): its IPC, the decode engines' leases, the unavailable decoder,
# the media pool's allocator and its ivshmem server, the helper's bounded logs
check_media_ipc = executable('check-media-ipc', 'media/check-ipc.c', '../../host/media/ipc.c',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-ipc', check_media_ipc, suite: ['unit', 'media'], timeout: 10)
# Same engine list as the helper (host/media/decode/sources.txt).
lease_engine_sources = []
foreach s : fs.read('../../host/media/decode/sources.txt').split(' ')
  st = s.strip()
  if st != ''
    lease_engine_sources += '../../host/media/decode/' + st
  endif
endforeach
check_media_leases = executable('check-media-leases',
  ['media/check-leases.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',  # the helper's FFmpeg, unpacked in build/vendor
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-leases', check_media_leases, suite: ['unit', 'media'], timeout: 10)
# a hardware decoder's fallback to software keeps the stream (host/media/decode/frame.c)
check_media_fallback = executable('check-media-fallback',
  ['media/check-fallback.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-fallback', check_media_fallback, suite: ['unit', 'media'], timeout: 10,
  protocol: 'tap')
# a software-only decoder (a VM's hwdec=none): its short codec list, its lock against the viewer
check_media_software_only = executable('check-media-software-only',
  ['media/check-software-only.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-software-only', check_media_software_only, suite: ['unit', 'media'],
  timeout: 10, protocol: 'tap')
# the helper's routing of caps to FFmpeg decoders, a sample of each format through the decode
# path; against the full FFmpeg (the pinned helper build has only the decoders it was made with),
# whose libavformat reads the samples that the ffmpeg command (FFMPEG) makes
avformat_dep = declare_dependency(compile_args: ['-I' + vendor['ffmpeg'] / 'include'],
  link_args: ['-L' + vendor['ffmpeg'] / 'lib', '-lavformat'])
check_media_caps_decode = executable('check-media-caps-decode',
  ['media/check-caps-decode.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: [vendor_deps['libavcodec'], vendor_deps['libavutil'],
                 vendor_deps['libswresample'], avformat_dep, dependency('threads'),
                 meson.get_compiler('c').find_library('m')],
  build_rpath: vendor['ffmpeg'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-caps-decode', check_media_caps_decode, suite: ['unit', 'media'], timeout: 60,
  protocol: 'tap')
# a stream that grows while the guest holds a picture lays its slots out again at once
check_media_relayout = executable('check-media-relayout',
  ['media/check-relayout.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-relayout', check_media_relayout, suite: ['unit', 'media'], timeout: 20,
  protocol: 'tap')
# a paused pipeline's prerolled frame comes out of the codec and is shown (host/media/decode/frame.c)
check_media_preroll = executable('check-media-preroll',
  ['media/check-preroll.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-preroll', check_media_preroll, suite: ['unit', 'media'], timeout: 20,
  protocol: 'tap')
# a sink that asked hears of its first decoded picture after OPEN and each FLUSH (host/media/decode)
check_media_first_picture = executable('check-media-first-picture',
  ['media/check-first-picture.c', '../../host/media/ipc.c'] + lease_engine_sources,
  dependencies: ffmpeg_deps + [dependency('threads')],
  build_rpath: vendor['ffmpeg-helper'] / 'lib',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-first-picture', check_media_first_picture, suite: ['unit', 'media'],
  timeout: 20, protocol: 'tap')
# the guest sinks' lead (guest/layers/soc/src/video/src/mediaport.c, media_lead_*) on this machine's
# GStreamer: renders WEBOS_MEDIA_LEAD_NS early on top of whatever ts-offset the pipeline sets
gst_check_dep = dependency('gstreamer-check-1.0', required: false)
gst_app_dep = dependency('gstreamer-app-1.0', required: false)
if gst_check_dep.found() and gst_app_dep.found()
  check_sink_lead = executable('check-sink-lead',
    ['media/check-sink-lead.c', '../../guest/layers/soc/src/video/src/mediaport.c'],
    dependencies: [gst_check_dep, gst_app_dep, dependency('gstreamer-base-1.0')],
    override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'],
    c_args: ['-Wno-unused-parameter'])
  test('check-sink-lead', check_sink_lead, suite: ['unit', 'media'], timeout: 10, protocol: 'tap')
  # the guest's end of the first picture (mediaport.c): the opt-in, the sequence, the bounded wait
  check_port_first_picture = executable('check-port-first-picture',
    ['media/check-port-first-picture.c', '../../guest/layers/soc/src/video/src/mediaport.c'],
    dependencies: [gst_check_dep, dependency('gstreamer-base-1.0')],
    override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'],
    c_args: ['-Wno-unused-parameter'])
  test('check-port-first-picture', check_port_first_picture, suite: ['unit', 'media'],
    timeout: 10, protocol: 'tap')
endif
# vdecsink's request pads (guest/layers/soc/src/video/src/vdecsink.c): a bin dropped with its pads
# still requested touches no freed sink (AddressSanitizer reports one)
gst_video_dep = dependency('gstreamer-video-1.0', required: false)
if gst_video_dep.found()
  video_src = '../../guest/layers/soc/src/video/src/'
  check_vdecsink_release = executable('check-vdecsink-release',
    ['media/check-vdecsink-release.c', video_src / 'esdec.c', video_src / 'streaminfo.c',
     video_src / 'mediaport.c'],
    dependencies: [gst_video_dep, dependency('gstreamer-base-1.0')],
    override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'],
    include_directories: include_directories('../../guest/layers/soc/src/video/stock'),
    c_args: ['-Wno-unused-parameter', '-Wno-unused-function', '-Wno-deprecated-declarations',
             '-Wno-missing-field-initializers', '-fsanitize=address',
             '-DSTOCK_TABLE="h13-afro/gstlxvdecbin-1.0.h"'],
    link_args: ['-fsanitize=address'])
  test('check-vdecsink-release', check_vdecsink_release, suite: ['unit', 'media'], timeout: 10,
    protocol: 'tap')
  # the sinks' starvation watch (esdec.c): elements torn down as its timer fires touch no freed
  # memory (AddressSanitizer), with a timer of 2 ms
  check_starve = executable('check-starve',
    ['media/check-starve.c', video_src / 'esdec.c', video_src / 'mediaport.c'],
    dependencies: [gst_video_dep, dependency('gstreamer-base-1.0')],
    override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'],
    c_args: ['-Wno-unused-parameter', '-Wno-missing-field-initializers', '-fsanitize=address',
             '-DES_STARVE_NS=(2*GST_MSECOND)'],
    link_args: ['-fsanitize=address'])
  test('check-starve', check_starve, suite: ['unit', 'media'], timeout: 60, protocol: 'tap')
endif
check_media_unavailable = executable('check-media-unavailable', 'media/check-unavailable.c',
  '../../host/media/ipc.c',
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-unavailable', check_media_unavailable, suite: ['unit', 'media'], timeout: 10)
check_media_pool = executable('check-media-pool', 'media/check-pool.c', '../../host/media/pool.c',
  dependencies: dependency('threads'),
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-pool', check_media_pool, suite: ['unit', 'media'], timeout: 10, protocol: 'tap')
check_media_ivserver = executable('check-media-ivserver', 'media/check-ivserver.c',
  '../../host/media/ivserver.c',
  dependencies: dependency('threads'),
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-ivserver', check_media_ivserver, suite: ['unit', 'media'], timeout: 10, protocol: 'tap')
check_media_log = executable('check-media-log', 'media/check-log.c', '../../host/media/log.c',
  dependencies: dependency('threads'),
  override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-media-log', check_media_log, suite: ['unit', 'media'], timeout: 10, protocol: 'tap')

# the headless compositor stand-in's Wayland socket (guest/layers/headless/src/surface-manager.c)
check_headless_wayland = executable('check-headless-wayland', 'layers/check-headless-wayland.c',
  link_args: ['-ldl'], override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
test('check-headless-wayland', check_headless_wayland, suite: ['unit', 'layers'], timeout: 10)

# beanjar-vnc's keysym map (host/vnc/keysym.c), where beanjar-vnc is built
if have_vnc
  check_keysym = executable('check-vnc-keysym', 'vnc/check-keysym.c', '../../host/vnc/keysym.c',
    override_options: ['c_std=c11'])
  test('check-vnc-keysym', check_keysym, suite: ['unit', 'vnc'], timeout: 10)
  # its frame rate above 60 (host/vnc/rate.c): kept while a frame's work fits in its time
  check_vnc_rate = executable('check-vnc-rate', 'vnc/check-rate.c', '../../host/vnc/rate.c',
    override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
  test('check-vnc-rate', check_vnc_rate, suite: ['unit', 'vnc'], timeout: 10)
  # its remote socket's lines (host/vnc/remote.c), as remote pipe answers them
  check_vnc_remote = executable('check-vnc-remote', 'vnc/check-remote.c', '../../host/vnc/remote.c',
    '../../host/viewer/core/remote-proto.c',
    override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
  test('check-vnc-remote', check_vnc_remote, suite: ['unit', 'vnc'], timeout: 10)
  # its GBM frames and their tile comparison (host/vnc/frames.c, tilediff.c) on the real render
  # node: skipped (77) without one, so it runs on the boards (docs/dev/guides/testing.md)
  if have_vnc_gbm
    check_vnc_frames = executable('check-vnc-frames', 'vnc/check-frames.c',
      '../../host/vnc/frames.c', '../../host/vnc/tilediff.c',
      dependencies: gbm_deps + [dependency('egl'), dependency('glesv2'), dependency('glib-2.0')],
      override_options: ['c_std=gnu11', 'warning_level=2', 'werror=true'])
    test('check-vnc-frames', check_vnc_frames, suite: ['unit', 'vnc'], timeout: 60)
  endif
endif
# the output rate's pacing (host/viewer/core/pace.h): the viewer's and beanjar-vnc's pictures
check_pace = executable('check-pace', 'viewer/check-pace.c',
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-pace', check_pace, suite: ['unit', 'viewer'], timeout: 10)
# a VM on another host's byte formats (host/viewer/core/remote-proto.c): beanjar-vnc's video and
# audio streams, the keyboard's RFB handshake, remote pipe's lines
check_remote_proto = executable('check-remote-proto', 'viewer/check-remote-proto.c',
  '../../host/viewer/core/remote-proto.c',
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-remote-proto', check_remote_proto, suite: ['unit', 'viewer'], timeout: 10)
# the remote's infrared records (host/viewer/core/ir.c): data codes, a Japanese remote's extended
# codes, its one-touch 11 and 12 per broadcast type
check_ir = executable('check-ir', 'viewer/check-ir.c', '../../host/viewer/core/ir.c',
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-ir', check_ir, suite: ['unit', 'viewer'], timeout: 10)
# the viewer core's calls to QEMU's console (host/viewer/core/input.c) against a stand-in that answers
# late: one pointer position unanswered at a time, the latest sent next, a button after the position
check_input = executable('check-input', 'viewer/check-input.c', '../../host/viewer/core/input.c',
  dependencies: [dependency('gio-2.0')],
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-input', check_input, suite: ['unit', 'viewer'], timeout: 10)
# QEMU's display Disable taken as provisional (host/viewer/core/disable.h): a stray one before a
# scanout leaves the picture, a real one blanks it after the wait
check_disable = executable('check-disable', 'viewer/check-disable.c',
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-disable', check_disable, suite: ['unit', 'viewer'], timeout: 10)
# when a dmabuf scanout is copied (host/viewer/core/scanout-wait.h): a flip's waits for its update,
# the one QEMU replays at RegisterListener is copied at once
check_scanout_wait = executable('check-scanout-wait', 'viewer/check-scanout-wait.c',
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-scanout-wait', check_scanout_wait, suite: ['unit', 'viewer'], timeout: 10)
# a scaler window's placement (host/viewer/core/video-place.h): the source crop (overscan, picture
# size) fills the window, the rest of the source clipped
check_video_place = executable('check-video-place', 'viewer/check-video-place.c',
  dependencies: meson.get_compiler('c').find_library('m'),
  override_options: ['c_std=c11', 'warning_level=2', 'werror=true'])
test('check-video-place', check_video_place, suite: ['unit', 'viewer'], timeout: 10)

# host/viewer/core: the virtual AMP (master gain and mute on the final media mix, the real mixer
# driven with synthetic chunks), the capture port's availability (reaching a guest that opens after
# the viewer, never inside fragmented requests or queued frames), SDL audio from two threads on
# SDL's dummy driver, and the host cursor on a private Xvfb display (host/viewer/README.md)
check_media_mix = executable('check-viewer-mix', 'viewer/check-media-mix.c',
  '../../host/viewer/core/media-frame.c',
  '../../host/viewer/core/media-ipc.c', '../../host/viewer/core/sdl-audio.c',
  '../../host/media/ipc.c',
  dependencies: [dependency('sdl2'), dependency('egl'), dependency('glesv2'),
                 dependency('threads'), meson.get_compiler('c').find_library('m')],
  override_options: ['c_std=c11'])
test('check-media-mix', check_media_mix, suite: ['unit', 'viewer'], timeout: 20)
# a stream's software picture after hardware ones (host/viewer/core/media.c): no texture reused
# across targets; a surfaceless EGL GLES 2 context (llvmpipe), skipped without one
check_media_draw = executable('check-viewer-media-draw', 'viewer/check-media-draw.c',
  '../../host/viewer/core/media-frame.c',
  '../../host/viewer/core/media-ipc.c', '../../host/viewer/core/sdl-audio.c',
  '../../host/media/ipc.c',
  dependencies: [dependency('sdl2'), dependency('egl'), dependency('glesv2'),
                 dependency('threads'), meson.get_compiler('c').find_library('m')],
  override_options: ['c_std=c11'])
test('check-media-draw', check_media_draw, suite: ['unit', 'viewer'], timeout: 20,
  env: {'LIBGL_ALWAYS_SOFTWARE': '1'})
check_sound_status = executable('check-viewer-sound-status', 'viewer/check-sound-status.c',
  '../../host/viewer/core/sound-status.c',
  dependencies: meson.get_compiler('c').find_library('m'),
  override_options: ['c_std=c11'])
test('check-sound-status', check_sound_status, suite: ['unit', 'viewer'], timeout: 20)
check_capture = executable('check-viewer-capture',
  'viewer/check-capture.c', '../../host/viewer/core/capture.c',
  dependencies: dependency('glib-2.0'),
  override_options: ['c_std=c11'])
test('check-capture', check_capture, suite: ['unit', 'viewer'], timeout: 20)
check_sdl_audio = executable('check-viewer-sdl-audio',
  'viewer/check-sdl-audio.c', '../../host/viewer/core/sdl-audio.c',
  dependencies: [dependency('sdl2'), dependency('threads')],
  override_options: ['c_std=c11'])
test('check-sdl-audio', check_sdl_audio, suite: ['unit', 'viewer'], timeout: 60)
check_cursor = executable('check-cursor', 'viewer/check-cursor.c', '../../host/viewer/core/cursor.c',
  dependencies: [sdl2_dep, glesv2_dep],
  override_options: ['c_std=c11'],
  build_by_default: false)
if xvfb_run.found()
  test('check-cursor', xvfb_run, args: ['-a', check_cursor],
    env: {'SDL_VIDEO_X11_FORCE_EGL': '1', 'LIBGL_ALWAYS_SOFTWARE': '1'}, suite: ['unit', 'viewer'])
endif

# The virtual camera (host/helpers/virtcam) without a VM: its descriptors and probe negotiation,
# pacing, the payload header, the gst-launch child, and the usbredir front end against a fake QEMU
if have_virtcam
  check_virtcam = executable('check-virtcam', 'virtcam/check-virtcam.cpp',
    link_with: virtcam_core,
    include_directories: virtcam_inc,
    dependencies: [usbipdcpp_dep, dependency('threads')] + virtcam_deps,
    build_rpath: meson.project_build_root() / 'host/helpers/virtcam',
    override_options: ['cpp_std=c++23', 'warning_level=2', 'werror=true'])
  test('check-virtcam', check_virtcam, suite: ['unit', 'virtcam'], timeout: 60)
endif

# The virtual gamepad (host/helpers/virtpad) without a VM: the controller's descriptors and
# requests, the input report, and the usbredir front end against a fake QEMU
if have_virtpad
  check_virtpad = executable('check-virtpad', 'virtpad/check-virtpad.cpp',
    link_with: virtpad_core,
    include_directories: virtpad_inc,
    dependencies: [virtpad_dep],
    override_options: ['cpp_std=c++20', 'warning_level=2', 'werror=true'])
  test('check-virtpad', check_virtpad, suite: ['unit', 'virtpad'], timeout: 60)
endif
