# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# vt-probe.so, build/tests/regress/capture/vt-probe.so: one frame through libvtcapture's own calls,
# preloaded into the firmware's vtCaptureTestSuite (its luna role); tests/regress/tv.sh capture-vt
# runs it (scripts/regress --tv). Built as hist-probe.so is: the calls are looked up with dlsym in
# the suite, nothing is left undefined (libdl: the firmwares' glibc before 2.34).
guest_programs += {
  'tests/regress/capture/vt-probe.so': shared_module('vt-probe', 'vt-probe.c', name_prefix: '',
    link_args: ['-Wl,--no-as-needed', '-ldl', '-Wl,-z,defs']),
}
