# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# fenceprobe, build/tests/regress/fence/fenceprobe: the state of another process's virtio-gpu sync_file
# fds, for the boot step's WebAppMgr check (fence-state.sh runs it in webOS when the check fails);
# fencestress, whether a virtio-gpu fence can be left behind under concurrent submissions.
guest_programs += {
  'tests/regress/fence/fenceprobe': executable('fenceprobe', 'fenceprobe.c'),
  'tests/regress/fence/fencestress': executable('fencestress', 'fencestress.c',
                                                dependencies: dependency('threads')),
}
