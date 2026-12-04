# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# ndlcheck, build/tests/regress/ndl/ndlcheck: plays a clip through the firmware's direct media API
# (NDL DirectMedia v2 or v1, NDL Esplayer, LGNC), run as a developer-mode native app
# (tests/regress/ndl/pack.sh packs it with app/ and the clip). The APIs' libraries are loaded at
# run time (the SDK's NDL and LGNC headers for their types only); libwayland-client and pthread
# are linked, as smpcheck's.
guest_programs += {
  'tests/regress/ndl/ndlcheck': executable('ndlcheck',
    'ndlcheck.c', 'ndl2.c', 'ndl1.c', 'esplayer.c', 'lgnc.c', '../smp/wlwindow.c',
    link_args: ['-ldl', '-lwayland-client', '-lpthread']),
}
