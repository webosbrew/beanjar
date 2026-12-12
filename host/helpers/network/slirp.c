// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The guest's network without a network namespace (docs/dev/architecture/network.md, "The user-mode
 * network"): libslirp, behind a filter of the guest's frames that refuses what the namespace's
 * policy rules refuse, attached to QEMU through `-netdev stream` (each frame after its 4-byte
 * big-endian length) on a Unix socket. host/core/beanjar/network/usernet.py runs it.
 *
 *   beanjar-slirp --socket PATH [OPTION...]
 *
 *   --socket PATH         where QEMU connects (-netdev
 * stream,server=off,addr.type=unix,addr.path=PATH); one connection, and the helper ends when it
 * closes
 *   --refuse CIDR         a destination the guest may not reach (repeated): the host's loopback,
 *                         without LAN access the LAN's ranges, with LG's services mocked LG's
 *                         literal addresses
 *   --refuse-host all|loopback   the host's own IPv4 addresses (getifaddrs, read again each
 *                         HOST_TTL_MS): all of them (no LAN access) or those of its loopback
 *                         interfaces only (LAN access)
 *   --dns ADDRESS         the guest's only resolver, handed out by DHCP: SERVICE (LG's services
 *                         mocked, with --dns-socket) or slirp's own DNS (10.0.2.3, the default);
 * the guest's DNS (UDP and TCP 53, TCP 853) to any other address is refused
 *   --dns-socket PATH     the guest's UDP queries to SERVICE:53 are passed there, each after its
 *                         2-byte length (DNS over TCP's framing), and the answers returned
 *   --service PORT=PATH   the guest's TCP connections to SERVICE:PORT joined to the Unix socket
 * PATH
 *   --service-dir DIR     the same for any PORT with a socket DIR/PORT.sock when the guest connects
 *   --forward ADDRESS:PORT=GUESTPORT   a host TCP port forwarded to the guest's GUESTPORT
 *
 * The guest's network is QEMU's slirp's: 10.0.2.0/24, the guest 10.0.2.15 by DHCP, the router
 * 10.0.2.2 (with the host's loopback refused: disable_host_loopback), slirp's DNS 10.0.2.3, and
 * SERVICE, 10.0.2.254, where the host's services for this guest alone are reached (LG's services
 * mock, the TV suite's test server), from the lease's address only: a service's connection through
 * this helper is the guest at 10.0.2.15. No IPv6. A refused packet is answered with ICMP
 * "administratively prohibited" from the router, so a connection fails at once ("No route to
 * host"); one to a port of SERVICE with nothing behind it with ICMP "port unreachable" ("Connection
 * refused").
 *
 * "ready" on stdout once the socket listens and every forward is bound (nothing more there); an
 * error before that ends it with status 1 and the reason on stderr. SIGTERM or SIGINT ends it with
 * status 0. Single-threaded, poll(2); POSIX and libslirp only. */
#define _DEFAULT_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <libslirp.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define NET_ADDR     0x0a000200u /* 10.0.2.0/24 */
#define NET_MASK     0xffffff00u
#define ROUTER       0x0a000202u /* slirp's vhost */
#define SLIRP_DNS    0x0a000203u /* slirp's DNS */
#define GUEST        0x0a00020fu /* the DHCP lease */
#define SERVICE      0x0a0002feu
#define MTU          1500
#define FRAME_MAX    (MTU + 14 + 4) /* the Ethernet header and a VLAN tag at most */
#define MAX_REFUSE   256
#define MAX_SERVICES 64
#define MAX_HOST     64
#define MAX_POLL     1024
#define MAX_TIMERS   16
#define MAX_QUERIES  64
#define QUERY_MS     10000 /* a query to --dns-socket unanswered this long is dropped */
#define HOST_TTL_MS  1000  /* the host's addresses read again at most this often */
#define LOG_KEEP     256   /* refused destinations remembered, each logged once a minute */

/* slirp's MAC for one of its addresses (its special_ethaddr with the address in the last four
 * bytes, as slirp's own ARP replies give it) */
static void slirp_mac(uint8_t mac[6], uint32_t addr)
{
    mac[0] = 0x52;
    mac[1] = 0x55;
    mac[2] = addr >> 24;
    mac[3] = addr >> 16;
    mac[4] = addr >> 8;
    mac[5] = addr;
}

struct cidr {
    uint32_t addr, mask;
};

struct service {
    int port, dynamic;
    char path[sizeof(((struct sockaddr_un *)0)->sun_path)];
};

struct query {
    int fd;
    uint8_t mac[6];
    uint32_t addr;
    uint16_t port;
    int64_t deadline;
    uint8_t buf[2 + 65535];
    size_t have, out_len, out_done;
};

struct timer {
    int used;
    SlirpTimerId id;
    void *cb_opaque;
    int64_t expire; /* ms, -1 when not armed */
};

static Slirp *slirp;
static int qemu = -1, listener = -1, sigpipe[2] = {-1, -1};
static char socket_path[sizeof(((struct sockaddr_un *)0)->sun_path)];
static struct cidr refuse[MAX_REFUSE];
static int n_refuse;
static enum { HOST_NONE, HOST_ALL, HOST_LOOPBACK } refuse_host = HOST_NONE;
static uint32_t host_addr[MAX_HOST];
static int n_host;
static int64_t host_read = -HOST_TTL_MS;
static uint32_t dns = SLIRP_DNS;
static char dns_socket[sizeof(((struct sockaddr_un *)0)->sun_path)];
static struct service services[MAX_SERVICES];
static int n_services;
static char service_dir[sizeof(((struct sockaddr_un *)0)->sun_path) - 16];
static struct query queries[MAX_QUERIES];
static struct timer timers[MAX_TIMERS];
static struct {
    uint32_t addr;
    uint16_t port;
    uint8_t proto;
    int64_t at;
} logged[LOG_KEEP];
static uint8_t rbuf[4 + 65536];
static size_t rhave;
static struct pollfd pfd[MAX_POLL];
static int npfd;

static void say(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fputs("beanjar-slirp: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}

static void die(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fputs("beanjar-slirp: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    if (socket_path[0])
        unlink(socket_path);
    exit(1);
}

static int64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)(p[0] << 8 | p[1]);
}
static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}
static void put16(uint8_t *p, uint16_t v)
{
    p[0] = v >> 8;
    p[1] = v;
}
static void put32(uint8_t *p, uint32_t v)
{
    p[0] = v >> 24;
    p[1] = v >> 16;
    p[2] = v >> 8;
    p[3] = v;
}

static uint16_t checksum(const uint8_t *p, size_t len, uint32_t sum)
{
    for (; len > 1; p += 2, len -= 2)
        sum += get16(p);
    if (len)
        sum += (uint32_t)p[0] << 8;
    while (sum >> 16)
        sum = (sum & 0xffff) + (sum >> 16);
    return (uint16_t)~sum;
}

static int write_all(int fd, const void *buf, size_t len)
{
    const uint8_t *p = buf;
    while (len) {
        ssize_t n = write(fd, p, len);
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            struct pollfd w = {.fd = fd, .events = POLLOUT};
            poll(&w, 1, 1000);
            continue;
        }
        if (n <= 0)
            return -1;
        p += n;
        len -= (size_t)n;
    }
    return 0;
}

/* With LG's services mocked the guest's resolver is SERVICE, but libslirp's DHCP hands out its
 * vnameserver, which must stay slirp's own DNS: libslirp refuses a guest forward (SERVICE's ports)
 * at its vnameserver. So its DHCP offers and acks get SERVICE in their DNS option here (option 6,
 * one address), and their UDP checksum is left out (0: none, which IPv4 allows). */
static void dhcp_dns(uint8_t *f, size_t len)
{
    if (dns != SERVICE || len < 14 + 20 + 8 + 240 || get16(f + 12) != 0x0800)
        return;
    uint8_t *ip = f + 14;
    size_t ihl = (size_t)(ip[0] & 0x0f) * 4;
    if (ip[9] != 17 || get32(ip + 12) != ROUTER || len < 14 + ihl + 8 + 240)
        return;
    uint8_t *udp = ip + ihl;
    if (get16(udp) != 67 || get16(udp + 2) != 68)
        return;
    uint8_t *o = udp + 8 + 240, *end = f + len; /* past BOOTP's fixed part and its magic cookie */
    while (o < end && *o != 255) {
        if (*o == 0) {
            o++;
            continue;
        }
        if (o + 2 > end || o + 2 + o[1] > end)
            return;
        if (o[0] == 6 && o[1] == 4) {
            put32(o + 2, SERVICE);
            put16(udp + 6, 0);
        }
        o += 2 + o[1];
    }
}

/* a frame to the guest: QEMU's stream framing, the length first */
static slirp_ssize_t to_guest(const void *buf, size_t len, void *opaque)
{
    (void)opaque;
    uint8_t head[4];
    if (qemu < 0)
        return (slirp_ssize_t)len; /* nobody there yet: dropped, as on a link that is down */
    put32(head, (uint32_t)len);
    if (write_all(qemu, head, 4) < 0 || write_all(qemu, buf, len) < 0)
        return -1;
    return (slirp_ssize_t)len;
}

/* --- what the guest may reach --- */

static void read_host(void)
{
    int64_t t = now_ms();
    if (refuse_host == HOST_NONE || t - host_read < HOST_TTL_MS)
        return;
    host_read = t;
    struct ifaddrs *list, *i;
    if (getifaddrs(&list) < 0)
        return; /* the last list stays */
    n_host = 0;
    for (i = list; i && n_host < MAX_HOST; i = i->ifa_next) {
        if (!i->ifa_addr || i->ifa_addr->sa_family != AF_INET)
            continue;
        if (refuse_host == HOST_LOOPBACK && !(i->ifa_flags & IFF_LOOPBACK))
            continue;
        uint32_t a = ntohl(((struct sockaddr_in *)i->ifa_addr)->sin_addr.s_addr);
        if ((a & NET_MASK) == NET_ADDR)
            continue; /* the guest's network: slirp's, not the host's */
        host_addr[n_host++] = a;
    }
    freeifaddrs(list);
}

static int is_host(uint32_t a)
{
    read_host();
    for (int i = 0; i < n_host; i++)
        if (host_addr[i] == a)
            return 1;
    return 0;
}

static struct service *service_for(int port)
{
    for (int i = 0; i < n_services; i++)
        if (services[i].port == port)
            return &services[i];
    return NULL;
}

static int is_socket(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0 && S_ISSOCK(st.st_mode);
}

/* Whether the guest's TCP to SERVICE:port has a socket behind it: a --service, or a socket in
 * --service-dir, which is joined as one (slirp_add_unix) on the guest's first connection to it
 * and dropped again once the socket is gone. */
static int service_open(int port)
{
    struct in_addr at = {.s_addr = htonl(SERVICE)};
    struct service *s = service_for(port);
    if (s && !s->dynamic)
        return 1;
    if (s) {
        if (is_socket(s->path))
            return 1;
        slirp_remove_guestfwd(slirp, at, port);
        *s = services[--n_services];
        return 0;
    }
    if (!service_dir[0] || n_services >= MAX_SERVICES)
        return 0;
    char path[sizeof(services[0].path)];
    snprintf(path, sizeof path, "%s/%d.sock", service_dir, port);
    if (!is_socket(path) || slirp_add_unix(slirp, path, &at, port) < 0)
        return 0;
    s = &services[n_services++];
    s->port = port;
    s->dynamic = 1;
    snprintf(s->path, sizeof s->path, "%s", path);
    say("guest service %d: %s", port, path);
    return 1;
}

enum verdict { PASS, DROP, REFUSE, CLOSED, DNS_QUERY };

static const char *proto_name(int proto)
{
    return proto == 6 ? "tcp" : proto == 17 ? "udp" : proto == 1 ? "icmp" : "ip";
}

static void note(enum verdict v, uint32_t dst, int proto, int port)
{
    int64_t t = now_ms();
    int slot = -1;
    for (int i = 0; i < LOG_KEEP; i++) {
        if (logged[i].addr == dst && logged[i].port == port && logged[i].proto == proto) {
            if (t - logged[i].at < 60000)
                return;
            slot = i;
            break;
        }
        if (slot < 0 || logged[i].at < logged[slot].at)
            slot = i;
    }
    logged[slot].addr = dst;
    logged[slot].port = (uint16_t)port;
    logged[slot].proto = (uint8_t)proto;
    logged[slot].at = t;
    struct in_addr a = {.s_addr = htonl(dst)};
    if (port >= 0)
        say("%s %s %s:%d", v == REFUSE ? "refused" : "closed", proto_name(proto), inet_ntoa(a),
            port);
    else
        say("%s %s %s", v == REFUSE ? "refused" : "closed", proto_name(proto), inet_ntoa(a));
}

/* What becomes of the guest's IPv4 packet from src to dst (proto, its destination port or -1 when
 * it has none here: not TCP or UDP, or a later fragment; syn: a TCP SYN without ACK). */
static enum verdict judge(uint32_t src, uint32_t dst, int proto, int port, int syn)
{
    int tcp = proto == 6, udp = proto == 17, mocked = dns == SERVICE;
    if (dst == 0xffffffffu)
        return udp && port == 67 ? PASS : DROP; /* DHCP's broadcasts only */
    if ((dst & 0xf0000000u) ==
        0xe0000000u) { /* multicast (IGMP, mDNS, SSDP): no ICMP error about it */
        for (int i = 0; i < n_refuse; i++)
            if ((dst & refuse[i].mask) == refuse[i].addr)
                return DROP;
        return PASS;
    }
    if ((dst & NET_MASK) == NET_ADDR) {
        /* slirp itself: DHCP, ping, and the guest's side of the host forwards' connections
         * (from the router); a connection the guest opens there (the host's loopback) refused */
        if (dst == ROUTER)
            return proto == 1 || (udp && port == 67) || (tcp && port >= 0 && !syn) ? PASS : REFUSE;
        if (dst == (NET_ADDR | ~NET_MASK))
            return udp && port == 67 ? PASS : DROP; /* the network's broadcast */
        if (dst == SLIRP_DNS)                       /* slirp's DNS, only when it is the guest's */
            return !mocked && (tcp || udp) && port == 53 ? PASS : REFUSE;
        if (dst == SERVICE) {
            /* from the guest's lease only: what a service sees through its socket is the guest */
            if (src != GUEST)
                return REFUSE;
            if (udp && port == 53 && mocked)
                return DNS_QUERY;
            if (tcp && port >= 0) {
                /* only a new connection looks for a socket; the rest of one follows slirp's state
                 */
                if (!syn)
                    return PASS;
                return service_open(port) ? PASS : CLOSED;
            }
            return tcp || udp ? CLOSED : DROP;
        }
        return REFUSE; /* no one else on the guest's network */
    }
    for (int i = 0; i < n_refuse; i++)
        if ((dst & refuse[i].mask) == refuse[i].addr)
            return REFUSE;
    if (((tcp || udp) && port == 53) || (tcp && port == 853))
        return REFUSE; /* a resolver of its own, around the guest's */
    if (refuse_host != HOST_NONE && is_host(dst))
        return REFUSE;
    return PASS;
}

/* ICMP destination unreachable (code: 13 administratively prohibited, 3 port unreachable) for the
 * guest's IPv4 packet ip (len bytes) from its Ethernet frame eth, from the router (prohibited) or
 * the destination itself (port unreachable) */
static void unreachable(const uint8_t *eth, const uint8_t *ip, size_t len, int code)
{
    uint8_t f[14 + 20 + 8 + 60 + 8];
    size_t ihl = (size_t)(ip[0] & 0x0f) * 4, quote = ihl + 8;
    if (quote > len)
        quote = len;
    uint32_t from = code == 3 ? get32(ip + 16) : ROUTER;
    memcpy(f, eth + 6, 6); /* to the guest's MAC */
    slirp_mac(f + 6, ROUTER);
    put16(f + 12, 0x0800);
    uint8_t *h = f + 14, *icmp = h + 20;
    size_t total = 20 + 8 + quote;
    memset(h, 0, 20);
    h[0] = 0x45;
    put16(h + 2, (uint16_t)total);
    h[8] = 64;
    h[9] = 1;
    put32(h + 12, from);
    memcpy(h + 16, ip + 12, 4); /* to the guest's address */
    put16(h + 10, checksum(h, 20, 0));
    memset(icmp, 0, 8);
    icmp[0] = 3;
    icmp[1] = (uint8_t)code;
    memcpy(icmp + 8, ip, quote);
    put16(icmp + 2, checksum(icmp, 8 + quote, 0));
    to_guest(f, 14 + total, NULL);
}

/* the answer to the guest's DNS query, as a UDP packet from SERVICE:53 */
static void dns_answer(struct query *q, const uint8_t *msg, size_t len)
{
    static uint8_t f[14 + 20 + 8 + 65535];
    uint8_t trunc[12];
    if (20 + 8 + len >
        MTU) { /* too long for one frame: the header with TC, the guest asks over TCP */
        if (len < 12)
            return;
        memcpy(trunc, msg, 12);
        trunc[2] |= 0x02;
        memset(trunc + 4, 0, 8);
        msg = trunc;
        len = 12;
    }
    memcpy(f, q->mac, 6);
    slirp_mac(f + 6, SERVICE);
    put16(f + 12, 0x0800);
    uint8_t *h = f + 14, *u = h + 20;
    memset(h, 0, 28);
    h[0] = 0x45;
    put16(h + 2, (uint16_t)(28 + len));
    h[8] = 64;
    h[9] = 17;
    put32(h + 12, SERVICE);
    put32(h + 16, q->addr);
    put16(h + 10, checksum(h, 20, 0));
    put16(u, 53);
    put16(u + 2, q->port);
    put16(u + 4, (uint16_t)(8 + len));
    memcpy(u + 8, msg, len);
    uint32_t pseudo = (SERVICE >> 16) + (SERVICE & 0xffff) + (q->addr >> 16) + (q->addr & 0xffff) +
                      17 + 8 + (uint32_t)len;
    uint16_t sum = checksum(u, 8 + len, pseudo);
    put16(u + 6, sum ? sum : 0xffff);
    to_guest(f, 14 + 28 + len, NULL);
}

static void query_end(struct query *q)
{
    if (q->fd >= 0)
        close(q->fd);
    q->fd = -1;
}

/* the guest's UDP query (payload of len bytes) to SERVICE:53 passed to --dns-socket */
static void dns_query(const uint8_t *eth, const uint8_t *ip, const uint8_t *udp, size_t len)
{
    struct query *q = NULL;
    for (int i = 0; i < MAX_QUERIES && !q; i++)
        if (queries[i].fd < 0)
            q = &queries[i];
    if (!q || len < 12 || len > 65535)
        return; /* the guest asks again */
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0)
        return;
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    snprintf(sa.sun_path, sizeof sa.sun_path, "%s", dns_socket);
    if (connect(fd, (struct sockaddr *)&sa, sizeof sa) < 0 && errno != EINPROGRESS) {
        close(fd);
        return;
    }
    q->fd = fd;
    memcpy(q->mac, eth + 6, 6);
    q->addr = get32(ip + 12);
    q->port = get16(udp);
    q->deadline = now_ms() + QUERY_MS;
    put16(q->buf, (uint16_t)len);
    memcpy(q->buf + 2, udp + 8, len);
    q->out_len = 2 + len;
    q->out_done = 0;
    q->have = 0;
}

static void query_io(struct query *q, short revents)
{
    if (revents & POLLOUT && q->out_done < q->out_len) {
        ssize_t n = write(q->fd, q->buf + q->out_done, q->out_len - q->out_done);
        if (n < 0 && errno != EAGAIN && errno != EINTR)
            return query_end(q);
        if (n > 0)
            q->out_done += (size_t)n;
        if (q->out_done == q->out_len)
            q->have = 0; /* the buffer now takes the answer */
        return;
    }
    if (revents & (POLLIN | POLLHUP | POLLERR)) {
        ssize_t n = read(q->fd, q->buf + q->have, sizeof q->buf - q->have);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            return;
        if (n <= 0)
            return query_end(q);
        q->have += (size_t)n;
        if (q->have >= 2 && q->have >= 2 + (size_t)get16(q->buf)) {
            dns_answer(q, q->buf + 2, get16(q->buf));
            query_end(q);
        }
    }
}

/* a frame from the guest, judged, then given to slirp */
static void from_guest(const uint8_t *f, size_t len)
{
    if (len < 14)
        return;
    uint16_t type = get16(f + 12);
    if (type == 0x0806) { /* ARP: slirp answers for its own addresses, this for SERVICE */
        if (len >= 14 + 28 && get16(f + 14 + 6) == 1 && get32(f + 14 + 24) == SERVICE) {
            uint8_t r[14 + 28];
            memcpy(r, f + 6, 6);
            slirp_mac(r + 6, SERVICE);
            put16(r + 12, 0x0806);
            memcpy(r + 14, f + 14, 6); /* Ethernet, IPv4, the lengths */
            put16(r + 14 + 6, 2);      /* a reply */
            slirp_mac(r + 14 + 8, SERVICE);
            put32(r + 14 + 14, SERVICE);
            memcpy(r + 14 + 18, f + 14 + 8, 10); /* to the asker's MAC and address */
            to_guest(r, sizeof r, NULL);
            return;
        }
        slirp_input(slirp, f, (int)len);
        return;
    }
    if (type != 0x0800 || len < 14 + 20)
        return; /* IPv6 and the rest: the guest's network has none */
    const uint8_t *ip = f + 14;
    size_t ihl = (size_t)(ip[0] & 0x0f) * 4, iplen = get16(ip + 2);
    if ((ip[0] >> 4) != 4 || ihl < 20 || iplen < ihl || 14 + iplen > len)
        return;
    int proto = ip[9], port = -1, syn = 0;
    int first = (get16(ip + 6) & 0x1fff) == 0;
    const uint8_t *l4 = ip + ihl;
    if (first && (proto == 6 || proto == 17) && iplen >= ihl + 4) {
        port = get16(l4 + 2);
        if (proto == 6 && iplen >= ihl + 14)
            syn = (l4[13] & 0x12) == 0x02;
    }
    uint32_t dst = get32(ip + 16);
    enum verdict v = judge(get32(ip + 12), dst, proto, port, syn);
    switch (v) {
    case PASS:
        slirp_input(slirp, f, (int)len);
        return;
    case DROP:
        return;
    case DNS_QUERY:
        if (iplen >= ihl + 8 && (get16(ip + 6) & 0x3fff) == 0) /* not fragmented */
            dns_query(f, ip, l4, iplen - ihl - 8);
        return;
    case REFUSE:
    case CLOSED:
        note(v, dst, proto, port);
        if (proto == 1 && iplen > ihl && l4[0] != 8)
            return; /* no ICMP error about an ICMP error */
        unreachable(f, ip, iplen, v == REFUSE ? 13 : 3);
        return;
    }
}

/* --- QEMU's side --- */

static void qemu_read(void)
{
    ssize_t n = read(qemu, rbuf + rhave, sizeof rbuf - rhave);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
        return;
    if (n <= 0) {
        say("QEMU closed the connection");
        close(qemu);
        qemu = -1;
        return;
    }
    rhave += (size_t)n;
    size_t at = 0;
    while (rhave - at >= 4) {
        uint32_t flen = get32(rbuf + at);
        if (flen > sizeof rbuf - 4) {
            say("a frame of %u bytes from QEMU: the stream is out of step", flen);
            close(qemu);
            qemu = -1;
            return;
        }
        if (rhave - at < 4 + flen)
            break;
        from_guest(rbuf + at + 4, flen);
        at += 4 + flen;
    }
    memmove(rbuf, rbuf + at, rhave - at);
    rhave -= at;
}

/* --- libslirp's callbacks --- */

static void guest_error(const char *msg, void *opaque)
{
    (void)opaque;
    say("guest error: %s", msg);
}

static int64_t clock_ns(void *opaque)
{
    (void)opaque;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static void *timer_new_opaque(SlirpTimerId id, void *cb_opaque, void *opaque)
{
    (void)opaque;
    for (int i = 0; i < MAX_TIMERS; i++)
        if (!timers[i].used) {
            timers[i] = (struct timer){.used = 1, .id = id, .cb_opaque = cb_opaque, .expire = -1};
            return &timers[i];
        }
    die("out of timers");
    return NULL;
}

static void timer_free(void *timer, void *opaque)
{
    (void)opaque;
    ((struct timer *)timer)->used = 0;
}

static void timer_mod(void *timer, int64_t expire, void *opaque)
{
    (void)opaque;
    ((struct timer *)timer)->expire = expire; /* ms of clock_ns */
}

static void register_poll_fd(int fd, void *opaque)
{
    (void)fd;
    (void)opaque;
}

static void notify(void *opaque)
{
    (void)opaque;
}

static int add_poll(int fd, int events, void *opaque)
{
    (void)opaque;
    if (npfd >= MAX_POLL)
        die("more than %d sockets", MAX_POLL);
    short e = 0;
    if (events & SLIRP_POLL_IN)
        e |= POLLIN;
    if (events & SLIRP_POLL_OUT)
        e |= POLLOUT;
    if (events & SLIRP_POLL_PRI)
        e |= POLLPRI;
    pfd[npfd] = (struct pollfd){.fd = fd, .events = e};
    return npfd++;
}

static int get_revents(int idx, void *opaque)
{
    (void)opaque;
    short r = pfd[idx].revents;
    int e = 0;
    if (r & POLLIN)
        e |= SLIRP_POLL_IN;
    if (r & POLLOUT)
        e |= SLIRP_POLL_OUT;
    if (r & POLLPRI)
        e |= SLIRP_POLL_PRI;
    if (r & (POLLERR | POLLNVAL))
        e |= SLIRP_POLL_ERR;
    if (r & POLLHUP)
        e |= SLIRP_POLL_HUP;
    return e;
}

/* a frame from libslirp: DHCP's DNS option set (dhcp_dns) */
static slirp_ssize_t from_slirp(const void *buf, size_t len, void *opaque)
{
    static uint8_t copy[65536];
    if (len > sizeof copy)
        return (slirp_ssize_t)len;
    memcpy(copy, buf, len);
    dhcp_dns(copy, len);
    return to_guest(copy, len, opaque);
}

static const SlirpCb callbacks = {
    .send_packet = from_slirp,
    .guest_error = guest_error,
    .clock_get_ns = clock_ns,
    .timer_free = timer_free,
    .timer_mod = timer_mod,
    .register_poll_fd = register_poll_fd,
    .unregister_poll_fd = register_poll_fd,
    .notify = notify,
    .timer_new_opaque = timer_new_opaque,
};

/* --- the arguments --- */

static uint32_t parse_addr(const char *s, const char *what)
{
    struct in_addr a;
    if (inet_pton(AF_INET, s, &a) != 1)
        die("%s: not an IPv4 address: %s", what, s);
    return ntohl(a.s_addr);
}

static void add_refuse(const char *s)
{
    char buf[64];
    int bits = 32;
    snprintf(buf, sizeof buf, "%s", s);
    char *slash = strchr(buf, '/');
    if (slash) {
        *slash = 0;
        char *end;
        long b = strtol(slash + 1, &end, 10);
        if (*end || b < 0 || b > 32)
            die("--refuse %s: not a CIDR", s);
        bits = (int)b;
    }
    if (n_refuse >= MAX_REFUSE)
        die("more than %d --refuse", MAX_REFUSE);
    uint32_t mask = bits ? 0xffffffffu << (32 - bits) : 0;
    refuse[n_refuse++] = (struct cidr){parse_addr(buf, "--refuse") & mask, mask};
}

static int parse_port(const char *s, const char *what)
{
    char *end;
    long p = strtol(s, &end, 10);
    if (*end || p < 1 || p > 65535)
        die("%s: not a port: %s", what, s);
    return (int)p;
}

static void add_service(const char *s)
{
    const char *eq = strchr(s, '=');
    if (!eq || n_services >= MAX_SERVICES)
        die("--service %s: PORT=PATH", s);
    char port[8];
    snprintf(port, sizeof port, "%.*s", (int)(eq - s), s);
    struct service *v = &services[n_services++];
    v->port = parse_port(port, "--service");
    v->dynamic = 0;
    if (strlen(eq + 1) >= sizeof v->path)
        die("--service %s: the path is too long for a Unix socket", s);
    snprintf(v->path, sizeof v->path, "%s", eq + 1);
}

static void add_forward(const char *s)
{
    char buf[128];
    snprintf(buf, sizeof buf, "%s", s);
    char *eq = strchr(buf, '='), *colon = strrchr(buf, ':');
    if (!eq || !colon || colon > eq)
        die("--forward %s: ADDRESS:PORT=GUESTPORT", s);
    *eq = *colon = 0;
    struct in_addr host = {.s_addr = htonl(parse_addr(buf, "--forward"))};
    struct in_addr guest = {.s_addr = htonl(GUEST)};
    int hp = parse_port(colon + 1, "--forward"), gp = parse_port(eq + 1, "--forward");
    if (slirp_add_hostfwd(slirp, 0, host, hp, guest, gp) < 0)
        die("--forward %s: cannot listen on %s:%d: %s", s, buf, hp, strerror(errno));
}

static void on_signal(int sig)
{
    (void)sig;
    int e = errno;
    if (write(sigpipe[1], "x", 1) < 0) {
    }
    errno = e;
}

static int listen_unix(const char *path)
{
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    if (strlen(path) >= sizeof sa.sun_path)
        die("--socket %s: too long for a Unix socket", path);
    snprintf(sa.sun_path, sizeof sa.sun_path, "%s", path);
    if (is_socket(path))
        unlink(path);
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0 || bind(fd, (struct sockaddr *)&sa, sizeof sa) < 0 || listen(fd, 1) < 0)
        die("--socket %s: %s", path, strerror(errno));
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    snprintf(socket_path, sizeof socket_path, "%s", path);
    return fd;
}

int main(int argc, char **argv)
{
    const char *sock = NULL, *forwards[MAX_SERVICES];
    int n_forwards = 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!v)
            die("%s: needs a value", a);
        i++;
        if (!strcmp(a, "--socket"))
            sock = v;
        else if (!strcmp(a, "--refuse"))
            add_refuse(v);
        else if (!strcmp(a, "--refuse-host")) {
            if (!strcmp(v, "all"))
                refuse_host = HOST_ALL;
            else if (!strcmp(v, "loopback"))
                refuse_host = HOST_LOOPBACK;
            else
                die("--refuse-host %s: all or loopback", v);
        } else if (!strcmp(a, "--dns"))
            dns = parse_addr(v, "--dns");
        else if (!strcmp(a, "--dns-socket")) {
            if (strlen(v) >= sizeof dns_socket)
                die("--dns-socket %s: too long for a Unix socket", v);
            snprintf(dns_socket, sizeof dns_socket, "%s", v);
        } else if (!strcmp(a, "--service"))
            add_service(v);
        else if (!strcmp(a, "--service-dir")) {
            if (strlen(v) >= sizeof service_dir)
                die("--service-dir %s: too long", v);
            snprintf(service_dir, sizeof service_dir, "%s", v);
        } else if (!strcmp(a, "--forward")) {
            if (n_forwards >= MAX_SERVICES)
                die("more than %d --forward", MAX_SERVICES);
            forwards[n_forwards++] = v;
        } else
            die("unknown option %s", a);
    }
    if (!sock)
        die("--socket PATH is needed");
    if (dns != SLIRP_DNS && dns != SERVICE)
        die("--dns: %s or %s", "10.0.2.3", "10.0.2.254");
    if (dns == SERVICE && !dns_socket[0])
        die("--dns 10.0.2.254 needs --dns-socket");
    for (int i = 0; i < MAX_QUERIES; i++)
        queries[i].fd = -1;

    SlirpConfig cfg = {
        .version = 4,
        .restricted = 0,
        .in_enabled = true,
        .vnetwork = {htonl(NET_ADDR)},
        .vnetmask = {htonl(NET_MASK)},
        .vhost = {htonl(ROUTER)},
        .in6_enabled = false,
        .vdhcp_start = {htonl(GUEST)},
        .vnameserver = {htonl(SLIRP_DNS)}, /* the DHCP's DNS option: dhcp_dns */
        .if_mtu = MTU,
        .if_mru = MTU,
        .disable_host_loopback = true,
        .enable_emu = false,
    };
    slirp = slirp_new(&cfg, &callbacks, NULL);
    if (!slirp)
        die("slirp_new failed");
    struct in_addr at = {.s_addr = htonl(SERVICE)};
    for (int i = 0; i < n_services; i++)
        if (slirp_add_unix(slirp, services[i].path, &at, services[i].port) < 0)
            die("--service %d=%s: refused by libslirp", services[i].port, services[i].path);
    for (int i = 0; i < n_forwards; i++)
        add_forward(forwards[i]);

    if (pipe(sigpipe) < 0)
        die("pipe: %s", strerror(errno));
    struct sigaction sa = {.sa_handler = on_signal};
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    listener = listen_unix(sock);
    read_host();
    printf("ready\n");
    fflush(stdout);

    for (;;) {
        uint32_t timeout = 1000;
        int64_t t = clock_ns(NULL) / 1000000;
        npfd = 0;
        add_poll(sigpipe[0], SLIRP_POLL_IN, NULL);
        int at_qemu = qemu >= 0 ? add_poll(qemu, SLIRP_POLL_IN, NULL)
                                : add_poll(listener, SLIRP_POLL_IN, NULL);
        int first_query = npfd;
        for (int i = 0; i < MAX_QUERIES; i++) {
            struct query *q = &queries[i];
            if (q->fd < 0)
                continue;
            if (now_ms() > q->deadline) {
                query_end(q);
                continue;
            }
            pfd[npfd++] =
                (struct pollfd){.fd = q->fd, .events = q->out_done < q->out_len ? POLLOUT : POLLIN};
        }
        int queries_end = npfd;
        for (int i = 0; i < MAX_TIMERS; i++)
            if (timers[i].used && timers[i].expire >= 0) {
                int64_t d = timers[i].expire - t;
                if (d < 0)
                    d = 0;
                if ((uint64_t)d < timeout)
                    timeout = (uint32_t)d;
            }
        slirp_pollfds_fill(slirp, &timeout, add_poll, NULL);
        int n = poll(pfd, (nfds_t)npfd, (int)timeout);
        if (n < 0 && errno != EINTR)
            die("poll: %s", strerror(errno));
        slirp_pollfds_poll(slirp, n < 0, get_revents, NULL);
        t = clock_ns(NULL) / 1000000;
        for (int i = 0; i < MAX_TIMERS; i++)
            if (timers[i].used && timers[i].expire >= 0 && timers[i].expire <= t) {
                timers[i].expire = -1;
                slirp_handle_timer(slirp, timers[i].id, timers[i].cb_opaque);
            }
        if (n <= 0)
            continue;
        if (pfd[0].revents)
            break;
        for (int i = first_query, k = 0; i < queries_end; i++) {
            while (queries[k].fd != pfd[i].fd)
                k++;
            if (pfd[i].revents)
                query_io(&queries[k], pfd[i].revents);
            k++;
        }
        if (pfd[at_qemu].revents) {
            if (qemu >= 0)
                qemu_read();
            else {
                qemu = accept(listener, NULL, NULL);
                if (qemu >= 0) {
                    fcntl(qemu, F_SETFD, FD_CLOEXEC);
                    int buf = 1 << 20;
                    setsockopt(qemu, SOL_SOCKET, SO_SNDBUF, &buf, sizeof buf);
                    close(listener);
                    listener = -1;
                    unlink(socket_path);
                    socket_path[0] = 0;
                    say("QEMU connected");
                }
            }
            if (qemu < 0 && listener < 0)
                break; /* QEMU is gone */
        }
    }
    if (socket_path[0])
        unlink(socket_path);
    slirp_cleanup(slirp);
    return 0;
}
