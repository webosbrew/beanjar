// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Over localoptions.h, for the bare-metal board's own SSH server (guest/kernel/meson.build,
 * board-dropbear): a static arm64 dropbear that /init starts on a netboot, in the initial namespace
 * (guest/initramfs/rootfs/init). Key-only as the guest's; the initramfs has no sftp-server (files
 * go over `ssh ... cat`), and its busybox lives in /bin. */
#define DROPBEAR_SFTPSERVER 0
#define DEFAULT_PATH        "/bin:/sbin"
#define DEFAULT_ROOT_PATH   "/bin:/sbin"
