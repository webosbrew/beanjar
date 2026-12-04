# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The chip's omx_core (W15U: usr/lib/openmax/libOMX.MStar.so.1.0.0; W16P: usr/lib/libomx_core.so;
# W15M, W15H: usr/lib/libopenmaxil.so.2.0.0), the vendor's OpenMAX IL core (omx_core_vendor:
# 'mstar', the default, 'realtek' or 'lg') in place of the
# stock file, for NDL's Esplayer (libndl-directmedia2.so.1), its one client here (omx-core.c). It
# replaces the file and needs nothing of it: the stock core's other user, gst-omx, is the soc
# layer's own libgstomx.so, which loads no core. The streams go to the host over the media ports
# (../video/src/mediaport.c without GStreamer). Built after src/video, whose GLib version it shares.
fw_questions += 'path ' + omx_core
if fw_path.get(omx_core, false)
  omx_vendor = get_variable('omx_core_vendor', 'mstar')
  omx_args = ['-DMEDIAPORT_CORE', '-DSTREAMINFO_CORE', '-Wno-unused-parameter', '-Wno-missing-field-initializers',
    '-DGLIB_VERSION_MIN_REQUIRED=GLIB_VERSION_' + gst_set['glib'],
    '-DGLIB_VERSION_MAX_ALLOWED=GLIB_VERSION_' + gst_set['glib'],
    '-DOMX_REALTEK=' + (omx_vendor == 'realtek' ? '1' : '0'),
    '-DOMX_LG=' + (omx_vendor == 'lg' ? '1' : '0')]
  omx_link = ['-Wl,-z,defs', '-Wl,--allow-shlib-undefined', '-Wl,--as-needed', '-pthread']
  omx_link_depends = []
  fw_questions += 'lib usr/lib/libglib-2.0.so.0'
  if 'usr/lib/libglib-2.0.so.0' in fw_stubs
    omx_link += fw_stubs['usr/lib/libglib-2.0.so.0'].full_path()
    omx_link_depends += fw_stubs['usr/lib/libglib-2.0.so.0']
  endif
  # The stock file's names: libOMX.MStar.so.1.0.0 with SONAME libOMX.MStar.so.1; libomx_core.so,
  # unversioned, with SONAME libomx_core.so; libopenmaxil.so.2.0.0 with SONAME libopenmaxil.so.2
  omx_file = omx_core.split('/')[-1]
  omx_versioned = omx_file.split('.so.')
  omx_kwargs = {}
  if omx_versioned.length() > 1
    omx_kwargs = {'version': omx_versioned[1], 'soversion': omx_versioned[1].split('.')[0]}
  endif
  omx_lib = shared_library(omx_file.split('.so')[0].substring(3), 'omx-core.c',
    '../video/src/mediaport.c', '../video/src/streaminfo.c',
    c_args: omx_args,
    dependencies: glib_headers,
    kwargs: omx_kwargs,
    gnu_symbol_visibility: 'hidden',
    link_args: omx_link,
    link_depends: omx_link_depends)
  video_layer_args += ['--file', omx_lib, omx_core, '755']
  # What libndl-directmedia2.so.1 imports of the core: every one must be defined here.
  omx_imports = {
    'mstar': ['MS_OMX_Init', 'MS_OMX_DeInit', 'MS_OMX_GetHandle', 'MS_OMX_FreeHandle',
              'MS_OMX_SetupTunnel', 'MS_OMX_GetComponentsOfRole'],
    'realtek': ['OMX_Init', 'OMX_Deinit', 'OMX_GetHandle', 'OMX_FreeHandle', 'OMX_SetupTunnel',
                'OMX_GetComponentsOfRole'],
    'lg': ['OMX_Init', 'OMX_Deinit', 'OMX_GetHandle', 'OMX_FreeHandle', 'OMX_SetupTunnel',
           'OMX_GetComponentsOfRole'],
  }[omx_vendor]
  test('soc-omx-core-exports', find_program('sh', native: true),
    args: ['-c', 'syms=$("$1" --dyn-syms -W "$2" | awk \'$7 != "UND" { print $8 }\'); shift 2; '
      + 'for s; do echo "$syms" | grep -qx "$s" || { echo "missing $s"; exit 1; }; done',
      'sh', readelf, omx_lib] + omx_imports,
    suite: 'layers')
endif
