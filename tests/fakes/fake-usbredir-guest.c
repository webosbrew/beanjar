// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
// QEMU's usb-redir end of a chardev for the e2e tests (tests/fakes/qemu-system-fake, which runs
// it for a chardev-add of a Unix server socket): it listens on PATH as QEMU's chardev does
// (server=on), takes one client at a time and speaks usbredir as the guest's side
// (libusbredirparser in the guest role), and plays the guest's USB stack for the device that
// connects:
//
//   fake-usbredir-guest PATH LOG [FRAMES-FILE [FRAMES]]
//
// - every device: the device and configuration descriptors read, configuration 1 set;
// - a gamepad (045e:028e, beanjar-virtpad): its interrupt endpoint 0x81 polled, as xpad does;
//   each input report it sends is logged as "in HEX";
// - a camera (046d:082d, beanjar-virtcam): MJPEG 160x90 at 30 fps probed and committed
//   (format 3, frame 2), alternate setting 13, the isochronous stream started; FRAMES (default
//   10) whole frames, their UVC payload headers taken off, are appended to FRAMES-FILE, then the
//   stream is stopped.
//
// LOG has a line for each step ("connect VID:PID class C", "configured", "polling",
// "streaming", "frame N BYTES", "frames done", "disconnect", "closed"), and PATH.state "attached"
// from the device's configuration to its disconnect, "detached" otherwise, which the stand-in
// QEMU's qom-get attached reads. SIGTERM ends it and removes PATH.
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <usbredirparser.h>

#define MAX_REPLIES 64

static const char *path, *frames_path;
static FILE *logf;
static volatile sig_atomic_t stop;
static int frames_wanted = 10;

struct reply {
    uint64_t id;
    int status;
    uint8_t data[4096];
    int len;
};

static struct guest {
    struct usbredirparser *p;
    int fd;
    int connected, disconnected, ep_infos;
    struct usb_redir_device_connect_header dev;
    struct reply replies[MAX_REPLIES];
    int nreplies;
    uint64_t next_id;
    FILE *frames;
    uint8_t frame[1 << 20];
    size_t frame_len;
    int frames_done;
} g;

static void say(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vfprintf(logf, fmt, ap);
    va_end(ap);
    fputc('\n', logf);
    fflush(logf);
}

static void state(const char *what)
{
    char name[4200], tmp[4210];
    snprintf(name, sizeof name, "%s.state", path);
    snprintf(tmp, sizeof tmp, "%s.tmp", name);
    FILE *f = fopen(tmp, "w");
    if (!f)
        return;
    fprintf(f, "%s\n", what);
    fclose(f);
    rename(tmp, name);
}

static void put_reply(uint64_t id, int status, const uint8_t *d, int n)
{
    if (g.nreplies == MAX_REPLIES)
        g.nreplies = 0;
    struct reply *r = &g.replies[g.nreplies++];
    r->id = id, r->status = status, r->len = 0;
    if (d && n > 0) {
        r->len = n > (int)sizeof r->data ? (int)sizeof r->data : n;
        memcpy(r->data, d, (size_t)r->len);
    }
}

static struct reply *find_reply(uint64_t id)
{
    for (int i = 0; i < MAX_REPLIES; i++)
        if (g.replies[i].id == id)
            return &g.replies[i];
    return NULL;
}

static int on_read(void *priv, uint8_t *d, int n)
{
    (void)priv;
    ssize_t r = recv(g.fd, d, (size_t)n, MSG_DONTWAIT);
    return r > 0 ? (int)r : (r < 0 && errno == EAGAIN) ? 0 : -1;
}

static int on_write(void *priv, uint8_t *d, int n)
{
    (void)priv;
    ssize_t r = send(g.fd, d, (size_t)n, MSG_DONTWAIT | MSG_NOSIGNAL);
    return r >= 0 ? (int)r : errno == EAGAIN ? 0 : -1;
}

static void on_log(void *priv, int level, const char *msg)
{
    (void)priv;
    if (level <= usbredirparser_warning)
        say("usbredir: %s", msg);
}

static void on_hello(void *priv, struct usb_redir_hello_header *h)
{
    (void)priv;
    (void)h;
}

static void on_connect(void *priv, struct usb_redir_device_connect_header *h)
{
    (void)priv;
    g.connected = 1;
    g.dev = *h;
    say("connect %04x:%04x class %02x speed %d", h->vendor_id, h->product_id, h->device_class,
        h->speed);
}

static void on_disconnect(void *priv)
{
    (void)priv;
    g.disconnected = 1;
    say("disconnect");
    state("detached");
}

static void on_interface_info(void *priv, struct usb_redir_interface_info_header *h)
{
    (void)priv;
    (void)h;
}

static void on_ep_info(void *priv, struct usb_redir_ep_info_header *h)
{
    (void)priv;
    (void)h;
    g.ep_infos++;
}

static void on_configuration_status(void *priv, uint64_t id,
                                    struct usb_redir_configuration_status_header *h)
{
    (void)priv;
    put_reply(id, h->status, NULL, 0);
}

static void on_alt_setting_status(void *priv, uint64_t id,
                                  struct usb_redir_alt_setting_status_header *h)
{
    (void)priv;
    put_reply(id, h->status, NULL, 0);
}

static void on_iso_stream_status(void *priv, uint64_t id,
                                 struct usb_redir_iso_stream_status_header *h)
{
    (void)priv;
    put_reply(id, h->status, NULL, 0);
}

static void on_interrupt_receiving_status(void *priv, uint64_t id,
                                          struct usb_redir_interrupt_receiving_status_header *h)
{
    (void)priv;
    put_reply(id, h->status, NULL, 0);
}

static void on_control(void *priv, uint64_t id, struct usb_redir_control_packet_header *h,
                       uint8_t *d, int n)
{
    (void)priv;
    put_reply(id, h->status, d, n);
    if (d)
        usbredirparser_free_packet_data(g.p, d);
}

static void on_interrupt(void *priv, uint64_t id, struct usb_redir_interrupt_packet_header *h,
                         uint8_t *d, int n)
{
    (void)priv;
    if (h->endpoint == 0x81 && d && n > 0) {
        char hex[2 * 64 + 1] = "";
        for (int i = 0; i < n && i < 64; i++)
            sprintf(hex + 2 * i, "%02x", d[i]);
        say("in %s", hex);
    } else {
        put_reply(id, h->status, NULL, 0);
    }
    if (d)
        usbredirparser_free_packet_data(g.p, d);
}

static void on_iso(void *priv, uint64_t id, struct usb_redir_iso_packet_header *h, uint8_t *d,
                   int n)
{
    (void)priv;
    (void)id;
    (void)h;
    if (d && n >= 2 && d[0] <= n && g.frames && g.frames_done < frames_wanted) {
        size_t body = (size_t)(n - d[0]);
        if (g.frame_len + body <= sizeof g.frame) {
            memcpy(g.frame + g.frame_len, d + d[0], body);
            g.frame_len += body;
        }
        if (d[1] & 0x02) { // EOF: a whole frame
            if (g.frame_len) {
                fwrite(g.frame, 1, g.frame_len, g.frames);
                fflush(g.frames);
                g.frames_done++;
                say("frame %d %zu", g.frames_done, g.frame_len);
            }
            g.frame_len = 0;
        }
    }
    if (d)
        usbredirparser_free_packet_data(g.p, d);
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

// pumps both ways for up to seconds; returns 0 once the connection ends
static int pump_once(int ms)
{
    if (usbredirparser_has_data_to_write(g.p))
        usbredirparser_do_write(g.p);
    struct pollfd f = {g.fd, POLLIN, 0};
    if (poll(&f, 1, ms) > 0 && usbredirparser_do_read(g.p) == usbredirparser_read_io_error)
        return 0;
    return !stop;
}

static struct reply *wait_reply(uint64_t id)
{
    double end = now() + 5;
    while (now() < end) {
        struct reply *r = find_reply(id);
        if (r)
            return r;
        if (!pump_once(10))
            return NULL;
    }
    return NULL;
}

static struct reply *control(uint8_t rt, uint8_t req, uint16_t value, uint16_t index,
                             uint16_t length, const uint8_t *out, int out_len)
{
    struct usb_redir_control_packet_header h = {
        (uint8_t)(rt & 0x80), req, rt, 0, value, index, length};
    uint64_t id = g.next_id++;
    usbredirparser_send_control_packet(g.p, id, &h, (uint8_t *)out, out_len);
    return wait_reply(id);
}

static int enumerate(void)
{
    struct reply *r = control(0x80, 6, 0x0100, 0, 18, NULL, 0);
    if (!r || r->status != usb_redir_success || r->len != 18)
        return say("no device descriptor"), 0;
    r = control(0x80, 6, 0x0200, 0, 9, NULL, 0);
    if (!r || r->status != usb_redir_success || r->len != 9)
        return say("no configuration descriptor"), 0;
    uint16_t total = (uint16_t)(r->data[2] | r->data[3] << 8);
    r = control(0x80, 6, 0x0200, 0, total, NULL, 0);
    if (!r || r->len != total)
        return say("configuration descriptor short"), 0;
    struct usb_redir_set_configuration_header sc = {1};
    uint64_t id = g.next_id++;
    usbredirparser_send_set_configuration(g.p, id, &sc);
    r = wait_reply(id);
    if (!r || r->status != usb_redir_success)
        return say("configuration refused"), 0;
    say("configured");
    state("attached");
    return 1;
}

static void pad(void)
{
    struct usb_redir_start_interrupt_receiving_header start = {0x81};
    uint64_t id = g.next_id++;
    usbredirparser_send_start_interrupt_receiving(g.p, id, &start);
    struct reply *r = wait_reply(id);
    if (!r || r->status != usb_redir_success)
        return say("interrupt endpoint refused");
    say("polling");
}

static void camera(void)
{
    // probe (UVC 1.1, 26 bytes): bmHint, bFormatIndex, bFrameIndex, dwFrameInterval, ...
    struct reply *r = control(0xa1, 0x87 /* GET_DEF */, 0x0100, 1, 26, NULL, 0);
    if (!r || r->len != 26)
        return say("no probe default");
    uint8_t probe[26];
    memcpy(probe, r->data, 26);
    probe[0] = 1, probe[1] = 0, probe[2] = 3, probe[3] = 2; // hint, MJPEG, 160x90
    uint32_t interval = 333333;
    memcpy(probe + 4, &interval, 4);
    r = control(0x21, 0x01 /* SET_CUR */, 0x0100, 1, 26, probe, 26);
    if (!r || r->status != usb_redir_success)
        return say("probe refused");
    r = control(0xa1, 0x81 /* GET_CUR */, 0x0100, 1, 26, NULL, 0);
    if (!r || r->len != 26 || r->data[2] != 3 || r->data[3] != 2)
        return say("probe not taken");
    memcpy(probe, r->data, 26);
    r = control(0x21, 0x01, 0x0200 /* commit */, 1, 26, probe, 26);
    if (!r || r->status != usb_redir_success)
        return say("commit refused");
    struct usb_redir_set_alt_setting_header sa = {1, 13};
    uint64_t id = g.next_id++;
    usbredirparser_send_set_alt_setting(g.p, id, &sa);
    r = wait_reply(id);
    if (!r || r->status != usb_redir_success)
        return say("alternate setting refused");
    struct usb_redir_start_iso_stream_header si = {0x81, 32, 15};
    id = g.next_id++;
    usbredirparser_send_start_iso_stream(g.p, id, &si);
    r = wait_reply(id);
    if (!r || r->status != usb_redir_success)
        return say("stream refused");
    say("streaming");
    double end = now() + 30;
    while (g.frames_done < frames_wanted && now() < end)
        if (!pump_once(10))
            return;
    struct usb_redir_stop_iso_stream_header st = {0x81};
    id = g.next_id++;
    usbredirparser_send_stop_iso_stream(g.p, id, &st);
    wait_reply(id);
    say(g.frames_done >= frames_wanted ? "frames done" : "frames short");
}

static void session(int fd)
{
    memset(&g.replies, 0, sizeof g.replies);
    g.fd = fd, g.connected = g.disconnected = g.ep_infos = 0, g.nreplies = 0, g.next_id = 1;
    g.p = usbredirparser_create();
    g.p->priv = NULL;
    g.p->read_func = on_read;
    g.p->write_func = on_write;
    g.p->log_func = on_log;
    g.p->hello_func = on_hello;
    g.p->device_connect_func = on_connect;
    g.p->device_disconnect_func = on_disconnect;
    g.p->interface_info_func = on_interface_info;
    g.p->ep_info_func = on_ep_info;
    g.p->configuration_status_func = on_configuration_status;
    g.p->alt_setting_status_func = on_alt_setting_status;
    g.p->iso_stream_status_func = on_iso_stream_status;
    g.p->interrupt_receiving_status_func = on_interrupt_receiving_status;
    g.p->control_packet_func = on_control;
    g.p->interrupt_packet_func = on_interrupt;
    g.p->iso_packet_func = on_iso;
    uint32_t caps[USB_REDIR_CAPS_SIZE] = {0};
    usbredirparser_caps_set_cap(caps, usb_redir_cap_connect_device_version);
    usbredirparser_caps_set_cap(caps, usb_redir_cap_ep_info_max_packet_size);
    usbredirparser_caps_set_cap(caps, usb_redir_cap_64bits_ids);
    usbredirparser_caps_set_cap(caps, usb_redir_cap_32bits_bulk_length);
    usbredirparser_init(g.p, "fake qemu", caps, USB_REDIR_CAPS_SIZE, 0);
    double end = now() + 10;
    while (!(g.connected && g.ep_infos) && now() < end)
        if (!pump_once(10))
            goto out;
    if (g.connected && enumerate()) {
        if (g.dev.vendor_id == 0x045e && g.dev.product_id == 0x028e)
            pad();
        else if (g.dev.vendor_id == 0x046d && g.dev.product_id == 0x082d) {
            if (frames_path && !g.frames)
                g.frames = fopen(frames_path, "ab");
            camera();
        }
    }
    while (pump_once(50))
        ;
out:
    usbredirparser_destroy(g.p);
    close(fd);
    say("closed");
    state("detached");
}

static void on_term(int sig)
{
    (void)sig;
    stop = 1;
}

int main(int argc, char **argv)
{
    if (argc < 3)
        return fprintf(stderr, "usage: fake-usbredir-guest PATH LOG [FRAMES-FILE [FRAMES]]\n"), 2;
    path = argv[1];
    logf = fopen(argv[2], "a");
    if (!logf)
        return perror(argv[2]), 1;
    if (argc > 3)
        frames_path = argv[3];
    if (argc > 4)
        frames_wanted = atoi(argv[4]);
    struct sigaction sa = {0};
    sa.sa_handler = on_term; // no SA_RESTART: accept and poll return
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (strlen(path) >= sizeof a.sun_path)
        return fprintf(stderr, "fake-usbredir-guest: path too long\n"), 1;
    strcpy(a.sun_path, path);
    unlink(path);
    if (bind(s, (struct sockaddr *)&a, sizeof a) || listen(s, 1))
        return perror(path), 1;
    state("detached");
    say("listening");
    while (!stop) {
        int c = accept(s, NULL, NULL);
        if (c < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        session(c);
    }
    close(s);
    unlink(path);
    if (g.frames)
        fclose(g.frames);
    say("ended");
    return 0;
}
