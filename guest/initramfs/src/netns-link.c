// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The network half of webOS's own network namespace on a netboot
 * (guest/initramfs/rootfs/bin/webos-start). The initramfs busybox has no `ip`, so this speaks
 * rtnetlink and the interface ioctls directly.
 *
 *   netns-link macvlan PID REAL NAME [MAC]
 *       creates a macvlan (bridge mode) on the interface REAL, as NAME with the address MAC
 *       (aa:bb:cc:dd:ee:ff), straight in the network namespace of process PID. The link is created
 *       in that namespace by the kernel (IFLA_NET_NS_PID), so REAL keeps its name, address and
 *       state in this namespace, and the NFS mount over it is never touched. The new link is down,
 *       as a new NIC is.
 *   netns-link lo
 *       brings the loopback interface of the current network namespace up (a new namespace has it
 *       down).
 *
 * Errors go to stderr; nothing is printed on success. */
#include <arpa/inet.h>
#include <errno.h>
#include <linux/if_link.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

struct req {
    struct nlmsghdr h;
    struct ifinfomsg i;
    char buf[512];
};

static struct rtattr *put(struct req *r, int type, const void *data, int len)
{
    struct rtattr *a = (struct rtattr *)((char *)r + NLMSG_ALIGN(r->h.nlmsg_len));
    a->rta_type = type;
    a->rta_len = RTA_LENGTH(len);
    if (len)
        memcpy(RTA_DATA(a), data, len);
    r->h.nlmsg_len = NLMSG_ALIGN(r->h.nlmsg_len) + RTA_ALIGN(a->rta_len);
    return a;
}

static void nest_end(struct req *r, struct rtattr *a)
{
    a->rta_len = (char *)r + r->h.nlmsg_len - (char *)a;
}

static int parse_mac(const char *s, uint8_t mac[6])
{
    unsigned v[6];
    char tail;
    if (sscanf(s, "%x:%x:%x:%x:%x:%x%c", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &tail) != 6)
        return -1;
    for (int i = 0; i < 6; i++) {
        if (v[i] > 255)
            return -1;
        mac[i] = v[i];
    }
    return 0;
}

static int macvlan(int pid, const char *real, const char *name, const char *mac_s)
{
    unsigned idx = if_nametoindex(real);
    if (!idx) {
        fprintf(stderr, "netns-link: no interface %s\n", real);
        return 1;
    }
    uint8_t mac[6];
    if (mac_s && parse_mac(mac_s, mac)) {
        fprintf(stderr, "netns-link: bad MAC %s\n", mac_s);
        return 1;
    }
    struct req r;
    memset(&r, 0, sizeof r);
    r.h.nlmsg_len = NLMSG_LENGTH(sizeof r.i);
    r.h.nlmsg_type = RTM_NEWLINK;
    r.h.nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK | NLM_F_CREATE | NLM_F_EXCL;
    r.i.ifi_family = AF_UNSPEC;
    put(&r, IFLA_LINK, &idx, sizeof idx);
    put(&r, IFLA_IFNAME, name, strlen(name) + 1);
    if (mac_s)
        put(&r, IFLA_ADDRESS, mac, 6);
    int32_t p = pid;
    put(&r, IFLA_NET_NS_PID, &p, sizeof p);
    struct rtattr *li = put(&r, IFLA_LINKINFO, NULL, 0);
    put(&r, IFLA_INFO_KIND, "macvlan", 8);
    struct rtattr *data = put(&r, IFLA_INFO_DATA, NULL, 0);
    uint32_t mode = MACVLAN_MODE_BRIDGE;
    put(&r, IFLA_MACVLAN_MODE, &mode, sizeof mode);
    nest_end(&r, data);
    nest_end(&r, li);

    int s = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE);
    if (s < 0) {
        perror("netns-link: netlink socket");
        return 1;
    }
    if (send(s, &r, r.h.nlmsg_len, 0) < 0) {
        perror("netns-link: send");
        return 1;
    }
    char buf[1024];
    ssize_t n = recv(s, buf, sizeof buf, 0);
    if (n < (ssize_t)NLMSG_LENGTH(sizeof(struct nlmsgerr))) {
        perror("netns-link: recv");
        return 1;
    }
    struct nlmsghdr *h = (struct nlmsghdr *)buf;
    if (h->nlmsg_type != NLMSG_ERROR) {
        fprintf(stderr, "netns-link: unexpected reply %d\n", h->nlmsg_type);
        return 1;
    }
    int err = ((struct nlmsgerr *)NLMSG_DATA(h))->error;
    if (err) {
        fprintf(stderr, "netns-link: macvlan %s on %s: %s\n", name, real, strerror(-err));
        return 1;
    }
    return 0;
}

static int lo_up(void)
{
    int s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    struct ifreq ifr;
    memset(&ifr, 0, sizeof ifr);
    strcpy(ifr.ifr_name, "lo");
    if (s < 0 || ioctl(s, SIOCGIFFLAGS, &ifr) < 0) {
        perror("netns-link: lo flags");
        return 1;
    }
    ifr.ifr_flags |= IFF_UP | IFF_RUNNING;
    if (ioctl(s, SIOCSIFFLAGS, &ifr) < 0) {
        perror("netns-link: lo up");
        return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "lo"))
        return lo_up();
    if ((argc == 5 || argc == 6) && !strcmp(argv[1], "macvlan"))
        return macvlan(atoi(argv[2]), argv[3], argv[4], argc == 6 ? argv[5] : NULL);
    fprintf(stderr, "usage: netns-link macvlan PID REAL NAME [MAC] | netns-link lo\n");
    return 2;
}
