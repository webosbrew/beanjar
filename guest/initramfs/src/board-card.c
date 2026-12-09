// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The bare-metal board's boot menu and the small things its card boot needs that the initramfs
 * busybox has no applet for (guest/initramfs/board/bin/board-boot; docs/research/boot-to-webos.md,
 * "ROCK Pi 4A: the card"). Only in the board's initramfs (rk3399_kernel), never in a VM's.
 *
 *   board-card menu [--timeout S] [--default N] [--tty DEV]... ENTRY...
 *       shows the numbered ENTRYs on every DEV (the consoles: HDMI's tty1 and the serial port) and
 *       prints the number of the one chosen (1-based) on stdout. An ENTRY starting with '!' is
 *       shown as missing and cannot be chosen. Up and Down (or k and j) move, Enter boots the
 *       entry marked, a digit boots that entry at once (entries 1 to 9; those after the ninth
 *       are reached with Up and Down only); entry N (default 1, else the first that can
 *       be chosen) boots after S seconds (default 5) unless a key was pressed. Exit 1 when no entry
 *       can be chosen.
 *   board-card state SIZE FILE [SEED]
 *       makes FILE (by FILE.tmp, renamed) a sparse file of SIZE bytes holding SEED's bytes from
 *       its start, blocks of zeros left as holes: a state disk as the launcher makes it
 *       (host/core/beanjar/runtime/qemu.py make_disks).
 *   board-card up IFNAME
 *       sets the interface IFNAME up (no address), so that webOS's macvlan on it has a link.
 *   board-card watchdog [DEVICE [SECONDS]]
 *       starts the board's hardware watchdog (default /dev/watchdog, 60 s) and feeds it every
 *       SECONDS / 6 for as long as it runs, so that a kernel that hangs resets the board. /init
 *       runs it in the background in the initial namespaces, out of webOS's reach. It never
 *       disarms the watchdog: a restart (board-reboot, webOS's own, sysrq b) resets the SoC and
 *       the watchdog with it, and a power-off cuts it; U-Boot and the next kernel then start
 *       with it stopped.
 *
 * Errors go to stderr. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include <linux/watchdog.h>

#define MAX_TTYS    4
#define MAX_ENTRIES 32 /* a digit each for the first nine */

struct tty {
    int fd;
    struct termios saved;
    int raw;
    int esc; /* 0: none, 1: ESC seen, 2: ESC [ or ESC O seen */
};

static struct tty ttys[MAX_TTYS];
static int nttys;
static const char *entries[MAX_ENTRIES];
static int nentries;

static int missing(int i)
{
    return entries[i][0] == '!';
}

static const char *title(int i)
{
    return entries[i] + missing(i);
}

static void say(int fd, const char *fmt, ...)
{
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof buf - 1)
        n = sizeof buf - 1;
    for (int off = 0; off < n;) {
        ssize_t w = write(fd, buf + off, n - off);
        if (w < 0 && errno == EINTR)
            continue;
        if (w <= 0)
            return;
        off += w;
    }
}

/* the whole menu, on one console; the last line counts down (left < 0: stopped) */
static void draw(int fd, int mark, int left)
{
    say(fd, "\033[0m\033[H\033[2J\r\n  Beanjar: choose a firmware\r\n\r\n");
    for (int i = 0; i < nentries; i++) {
        char num[4] = "  ";
        if (i < 9)
            snprintf(num, sizeof num, " %d", i + 1);
        if (missing(i))
            say(fd, "    %s  %s  (missing)\r\n", num, title(i));
        else if (i == mark)
            say(fd, "  \033[7m >%s  %s \033[0m\r\n", num, title(i));
        else
            say(fd, "    %s  %s\r\n", num, title(i));
    }
    say(fd, "\r\n  Up and Down, then Enter, or the entry's number.\r\n");
    if (left >= 0)
        say(fd, "  Booting %d in %d s.\033[K\r\n", mark + 1, left);
    else
        say(fd, "\033[K\r\n");
}

static void draw_all(int mark, int left)
{
    for (int i = 0; i < nttys; i++)
        draw(ttys[i].fd, mark, left);
}

static void restore(void)
{
    for (int i = 0; i < nttys; i++)
        if (ttys[i].raw)
            tcsetattr(ttys[i].fd, TCSANOW, &ttys[i].saved);
}

static int step(int mark, int dir)
{
    for (int i = 1; i <= nentries; i++) {
        int n = ((mark + dir * i) % nentries + nentries) % nentries;
        if (!missing(n))
            return n;
    }
    return mark;
}

enum { KEY_NONE, KEY_UP, KEY_DOWN, KEY_ENTER, KEY_OTHER };

/* one byte of a console's input: a key once a key is complete (digits: '1'..'9' themselves) */
static int key(struct tty *t, unsigned char c)
{
    if (t->esc == 1) {
        t->esc = (c == '[' || c == 'O') ? 2 : 0;
        return t->esc ? KEY_NONE : KEY_OTHER;
    }
    if (t->esc == 2) {
        if (c >= '0' && c <= '9') /* parameters of a longer sequence */
            return KEY_NONE;
        t->esc = 0;
        return c == 'A' ? KEY_UP : c == 'B' ? KEY_DOWN : KEY_OTHER;
    }
    if (c == 033) {
        t->esc = 1;
        return KEY_NONE;
    }
    if (c == '\r' || c == '\n')
        return KEY_ENTER;
    if (c == 'k')
        return KEY_UP;
    if (c == 'j')
        return KEY_DOWN;
    if (c >= '1' && c <= '9')
        return c;
    return KEY_OTHER;
}

static double now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static int menu(int argc, char **argv)
{
    int timeout = 5, def = 1;
    int i = 0;
    for (; i < argc; i++) {
        if (!strcmp(argv[i], "--timeout") && i + 1 < argc)
            timeout = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--default") && i + 1 < argc)
            def = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--tty") && i + 1 < argc) {
            const char *dev = argv[++i];
            if (nttys == MAX_TTYS)
                continue;
            int fd = open(dev, O_RDWR | O_NOCTTY | O_NONBLOCK);
            if (fd < 0) {
                fprintf(stderr, "board-card: %s: %s\n", dev, strerror(errno));
                continue;
            }
            struct tty *t = &ttys[nttys++];
            memset(t, 0, sizeof *t);
            t->fd = fd;
            if (tcgetattr(fd, &t->saved) == 0) {
                struct termios raw = t->saved;
                /* cfmakeraw without touching the speed: the serial console keeps its baud */
                raw.c_iflag &= ~(IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON);
                raw.c_lflag &= ~(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
                raw.c_cc[VMIN] = 1;
                raw.c_cc[VTIME] = 0;
                t->raw = tcsetattr(fd, TCSANOW, &raw) == 0;
            }
        } else if (!strcmp(argv[i], "--"))
            break;
        else if (argv[i][0] == '-' && argv[i][1] == '-') {
            fprintf(stderr, "board-card menu: unknown option %s\n", argv[i]);
            return 2;
        } else
            break;
    }
    if (i < argc && !strcmp(argv[i], "--"))
        i++;
    for (; i < argc && nentries < MAX_ENTRIES; i++)
        entries[nentries++] = argv[i];
    int mark = -1;
    if (def >= 1 && def <= nentries && !missing(def - 1))
        mark = def - 1;
    for (int n = 0; mark < 0 && n < nentries; n++)
        if (!missing(n))
            mark = n;
    if (mark < 0) {
        if (nentries)
            draw_all(0, -1);
        restore();
        fprintf(stderr, "board-card menu: no entry can be chosen\n");
        return 1;
    }
    double end = now() + timeout;
    int left = timeout, chosen = -1;
    draw_all(mark, left);
    while (chosen < 0) {
        struct pollfd p[MAX_TTYS];
        for (int n = 0; n < nttys; n++)
            p[n] = (struct pollfd){.fd = ttys[n].fd, .events = POLLIN};
        int wait = -1;
        if (left >= 0) {
            double rest = end - now();
            if (rest <= 0) {
                chosen = mark;
                break;
            }
            /* wake at the next whole second to redraw the count */
            double frac = rest - (int)rest;
            wait = (int)((frac > 0.001 ? frac : 1.0) * 1000) + 1;
        }
        int r = poll(p, nttys, wait);
        if (r < 0 && errno != EINTR)
            break;
        if (r <= 0) {
            if (left >= 0) {
                int l = (int)(end - now() + 0.999);
                if (l < 0)
                    l = 0;
                if (l != left) {
                    left = l;
                    draw_all(mark, left);
                }
            }
            continue;
        }
        int redraw = 0;
        for (int n = 0; n < nttys && chosen < 0; n++) {
            if (!(p[n].revents & POLLIN))
                continue;
            unsigned char buf[64];
            ssize_t got = read(ttys[n].fd, buf, sizeof buf);
            for (ssize_t b = 0; b < got && chosen < 0; b++) {
                int k = key(&ttys[n], buf[b]);
                if (k == KEY_NONE)
                    continue;
                if (left >= 0) {
                    left = -1; /* any key stops the count */
                    redraw = 1;
                }
                if (k == KEY_UP || k == KEY_DOWN) {
                    mark = step(mark, k == KEY_UP ? -1 : 1);
                    redraw = 1;
                } else if (k == KEY_ENTER)
                    chosen = mark;
                else if (k >= '1' && k <= '9' && k - '1' < nentries && !missing(k - '1'))
                    chosen = k - '1';
            }
        }
        if (redraw && chosen < 0)
            draw_all(mark, left);
    }
    if (chosen < 0) {
        restore();
        return 1;
    }
    for (int n = 0; n < nttys; n++)
        say(ttys[n].fd, "\r\n  Booting %d: %s\r\n\r\n", chosen + 1, title(chosen));
    restore();
    printf("%d\n", chosen + 1);
    return 0;
}

static int state(const char *size_s, const char *file, const char *seed)
{
    char *end;
    errno = 0;
    long long size = strtoll(size_s, &end, 0);
    if (errno || *end || size < 0) {
        fprintf(stderr, "board-card state: %s: not a size\n", size_s);
        return 2;
    }
    char tmp[4096];
    if (snprintf(tmp, sizeof tmp, "%s.tmp", file) >= (int)sizeof tmp)
        return 2;
    int out = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (out < 0) {
        fprintf(stderr, "board-card state: %s: %s\n", tmp, strerror(errno));
        return 1;
    }
    long long pos = 0;
    if (seed) {
        int in = open(seed, O_RDONLY);
        if (in < 0) {
            fprintf(stderr, "board-card state: %s: %s\n", seed, strerror(errno));
            close(out);
            unlink(tmp);
            return 1;
        }
        static char block[1 << 16];
        ssize_t got;
        while ((got = read(in, block, sizeof block)) > 0) {
            int zero = 1;
            for (ssize_t b = 0; b < got && zero; b++)
                zero = !block[b];
            if (!zero && pwrite(out, block, got, pos) != got) {
                fprintf(stderr, "board-card state: %s: %s\n", tmp, strerror(errno));
                close(in);
                close(out);
                unlink(tmp);
                return 1;
            }
            pos += got;
        }
        close(in);
        if (pos > size) {
            fprintf(stderr, "board-card state: %s: larger than %lld bytes\n", seed, size);
            close(out);
            unlink(tmp);
            return 1;
        }
    }
    if (ftruncate(out, size) || fsync(out) || close(out) || rename(tmp, file)) {
        fprintf(stderr, "board-card state: %s: %s\n", file, strerror(errno));
        unlink(tmp);
        return 1;
    }
    return 0;
}

static int up(const char *name)
{
    struct ifreq ifr;
    memset(&ifr, 0, sizeof ifr);
    if (strlen(name) >= sizeof ifr.ifr_name) {
        fprintf(stderr, "board-card up: %s: name too long\n", name);
        return 2;
    }
    strcpy(ifr.ifr_name, name);
    int s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (s < 0 || ioctl(s, SIOCGIFFLAGS, &ifr) < 0) {
        fprintf(stderr, "board-card up: %s: %s\n", name, strerror(errno));
        return 1;
    }
    ifr.ifr_flags |= IFF_UP;
    if (ioctl(s, SIOCSIFFLAGS, &ifr) < 0) {
        fprintf(stderr, "board-card up: %s: %s\n", name, strerror(errno));
        return 1;
    }
    close(s);
    return 0;
}

static int watchdog(const char *dev, int seconds)
{
    int fd = open(dev, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "board-card watchdog: %s: %s\n", dev, strerror(errno));
        return 1;
    }
    int t = seconds;
    if (ioctl(fd, WDIOC_SETTIMEOUT, &t) < 0)
        fprintf(stderr, "board-card watchdog: %s: no timeout of %d s: %s\n", dev, seconds,
                strerror(errno));
    if (ioctl(fd, WDIOC_GETTIMEOUT, &t) == 0 && t > 0)
        seconds = t;
    fprintf(stderr, "board-card watchdog: %s armed, %d s\n", dev, seconds);
    unsigned period = seconds / 6 > 0 ? seconds / 6 : 1;
    for (;;) {
        if (ioctl(fd, WDIOC_KEEPALIVE, 0) < 0 && write(fd, "k", 1) < 0)
            fprintf(stderr, "board-card watchdog: %s: %s\n", dev, strerror(errno));
        sleep(period);
    }
}

int main(int argc, char **argv)
{
    if (argc >= 2 && !strcmp(argv[1], "menu"))
        return menu(argc - 2, argv + 2);
    if ((argc == 4 || argc == 5) && !strcmp(argv[1], "state"))
        return state(argv[2], argv[3], argc == 5 ? argv[4] : NULL);
    if (argc == 3 && !strcmp(argv[1], "up"))
        return up(argv[2]);
    if (argc >= 2 && argc <= 4 && !strcmp(argv[1], "watchdog"))
        return watchdog(argc >= 3 ? argv[2] : "/dev/watchdog", argc == 4 ? atoi(argv[3]) : 60);
    fprintf(stderr, "usage: board-card menu [--timeout S] [--default N] [--tty DEV]... ENTRY...\n"
                    "       board-card state SIZE FILE [SEED]\n"
                    "       board-card up IFNAME\n"
                    "       board-card watchdog [DEVICE [SECONDS]]\n");
    return 2;
}
