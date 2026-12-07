// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Ctrl+Alt+Del's clean reboot (beanjar.ctrl_alt_del=reboot; guest/initramfs/rootfs/init). With
 * /proc/sys/kernel/ctrl-alt-del at 0 the kernel sends SIGINT to cad_pid. This becomes cad_pid and
 * runs bin/ctrl-alt-del-reboot when the signal comes. It is a program of its own, not a shell
 * trap: a shell started in the background of a script has SIGINT ignored and cannot trap it, and
 * PID 1 (the shell) would run a trap only between its commands. */
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

static volatile sig_atomic_t hit;
static void on_int(int sig)
{
    (void)sig;
    hit = 1;
}

int main(void)
{
    struct sigaction sa = {.sa_handler = on_int};
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    FILE *f = fopen("/proc/sys/kernel/cad_pid", "w");
    if (!f || fprintf(f, "%d\n", getpid()) < 0 || fclose(f)) {
        perror("cad-watch: cad_pid");
        return 1;
    }
    while (!hit)
        pause();
    execl("/bin/ctrl-alt-del-reboot", "ctrl-alt-del-reboot", (char *)NULL);
    perror("cad-watch: ctrl-alt-del-reboot");
    return 1;
}
