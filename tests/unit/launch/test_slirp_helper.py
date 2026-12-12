# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar-slirp (host/helpers/network/slirp.c), the user-mode network, driven as QEMU drives it: the
guest's Ethernet frames on its -netdev stream socket, each after its 4-byte length. Its DHCP lease
and resolver, what it refuses (ICMP administratively prohibited) and how, the service address
10.0.2.254 (ARP, the mock's UDP DNS through --dns-socket, guest services), its host forwards, and
IPv6 dropped. No guest and no QEMU: the frames are made here."""

import os
import select
import socket
import struct
import subprocess
import tempfile
import threading
import time

import pytest
from beanjar import paths
from beanjar.network import usernet

HELPER = paths.TREE.slirp()
pytestmark = pytest.mark.skipif(
    not os.access(HELPER, os.X_OK), reason=f"{HELPER} not built (scripts/build.sh host)"
)

GUEST_MAC = bytes.fromhex("525400123456")
GUEST, ROUTER, SLIRP_DNS, SERVICE = "10.0.2.15", "10.0.2.2", "10.0.2.3", "10.0.2.254"


def csum(data):
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def ip4(src, dst, proto, payload, ttl=64):
    h = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        20 + len(payload),
        1,
        0,
        ttl,
        proto,
        0,
        socket.inet_aton(src),
        socket.inet_aton(dst),
    )
    h = h[:10] + struct.pack("!H", csum(h)) + h[12:]
    return h + payload


def eth(payload, ethertype=0x0800, dst=b"\xff" * 6):
    return dst + GUEST_MAC + struct.pack("!H", ethertype) + payload


def tcp_syn(src, dst, sport, dport):
    seg = struct.pack("!HHIIBBHHH", sport, dport, 1000, 0, 5 << 4, 0x02, 65535, 0, 0)
    pseudo = socket.inet_aton(src) + socket.inet_aton(dst) + struct.pack("!BBH", 0, 6, len(seg))
    seg = seg[:16] + struct.pack("!H", csum(pseudo + seg)) + seg[18:]
    return eth(ip4(src, dst, 6, seg))


def udp(src, dst, sport, dport, data):
    seg = struct.pack("!HHHH", sport, dport, 8 + len(data), 0) + data
    return eth(ip4(src, dst, 17, seg))


def dhcp_discover():
    bootp = struct.pack("!BBBBIHH4s4s4s4s16s64s128s", 1, 1, 6, 0, 0x1234, 0, 0x8000,
                        b"\0" * 4, b"\0" * 4, b"\0" * 4, b"\0" * 4, GUEST_MAC.ljust(16, b"\0"),
                        b"", b"")  # fmt: skip
    bootp += b"\x63\x82\x53\x63" + b"\x35\x01\x01" + b"\xff"
    return udp("0.0.0.0", "255.255.255.255", 68, 67, bootp)


def arp_request(target):
    a = struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + GUEST_MAC + socket.inet_aton(GUEST)
    a += b"\0" * 6 + socket.inet_aton(target)
    return eth(a, 0x0806)


def dns_query(name, qid=0x4242):
    q = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    q += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    return q + struct.pack("!HH", 1, 1)


class Link:
    """QEMU's side of the stream."""

    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(path)
        self.buf = b""

    def send(self, frame):
        self.sock.sendall(struct.pack("!I", len(frame)) + frame)

    def frames(self, timeout=3):
        end = time.monotonic() + timeout
        while True:
            while len(self.buf) >= 4:
                n = struct.unpack("!I", self.buf[:4])[0]
                if len(self.buf) < 4 + n:
                    break
                frame, self.buf = self.buf[4 : 4 + n], self.buf[4 + n :]
                yield frame
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.sock], [], [], left)[0]:
                return
            data = self.sock.recv(65536)
            if not data:
                return
            self.buf += data

    def wait(self, match, timeout=3):
        """The first IPv4 or ARP frame for which match(frame) holds, else None."""
        for f in self.frames(timeout):
            if match(f):
                return f
        return None


def ipv4(f):
    return f[12:14] == b"\x08\x00"


def icmp_unreach(f, code):
    if not ipv4(f) or f[14 + 9] != 1:
        return False
    icmp = f[14 + (f[14] & 0xF) * 4 :]
    return icmp[0] == 3 and icmp[1] == code


class Helper:
    def __init__(self, tmp, extra=(), env=None, mock=True):
        self.tmp = tmp
        self.services = os.path.join(tmp, "services")
        os.makedirs(self.services, exist_ok=True)
        self.sock = os.path.join(tmp, "net.sock")
        args = [HELPER, "--socket", self.sock, "--service-dir", self.services]
        e = dict(os.environ, VM_ADDRESS="127.0.0.1", NET_LG_SERVICES="mock" if mock else "real")
        e.update(env or {})
        for n in usernet.netns.block_nets(usernet.netns.lan_access(e)):
            args += ["--refuse", n]
        args += ["--refuse-host", "all", *extra]
        if mock:
            args += ["--dns", SERVICE, "--dns-socket", os.path.join(tmp, "dns-udp.sock")]
        self.log = open(os.path.join(tmp, "log"), "w+")
        self.p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=self.log)
        assert self.p.stdout.readline() == b"ready\n", self.logtext()
        self.link = Link(self.sock)

    def logtext(self):
        self.log.flush()
        with open(self.log.name) as f:
            return f.read()

    def close(self):
        self.link.sock.close()
        try:
            self.p.wait(5)  # QEMU's connection closed: the helper ends
        finally:
            if self.p.poll() is None:
                self.p.kill()
                self.p.wait()
        self.log.close()


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory(prefix="bjslirp-") as d:
        yield d


@pytest.fixture
def helper(tmp):
    h = Helper(tmp)
    yield h
    h.close()


def test_dhcp_lease_router_and_mock_resolver(helper):
    helper.link.send(dhcp_discover())
    offer = helper.link.wait(
        lambda f: ipv4(f) and f[14 + 9] == 17 and f[14 + 20 : 14 + 22] == b"\0\x43"
    )
    assert offer, helper.logtext()
    bootp = offer[14 + 28 :]
    assert socket.inet_ntoa(bootp[16:20]) == GUEST
    opts, i = {}, 240
    while i < len(bootp) and bootp[i] != 255:
        if bootp[i] == 0:
            i += 1
            continue
        opts[bootp[i]] = bootp[i + 2 : i + 2 + bootp[i + 1]]
        i += 2 + bootp[i + 1]
    assert socket.inet_ntoa(opts[3]) == ROUTER
    assert socket.inet_ntoa(opts[6]) == SERVICE  # the mock's resolver, not slirp's 10.0.2.3
    assert socket.inet_ntoa(opts[1]) == "255.255.255.0"


def test_real_lg_services_get_slirps_resolver(tmp):
    h = Helper(tmp, mock=False)
    try:
        h.link.send(dhcp_discover())
        offer = h.link.wait(lambda f: ipv4(f) and f[14 + 9] == 17)
        assert socket.inet_aton(SLIRP_DNS) in offer[14 + 28 + 240 :]
    finally:
        h.close()


def test_arp_for_the_service_address(helper):
    helper.link.send(arp_request(SERVICE))
    r = helper.link.wait(lambda f: f[12:14] == b"\x08\x06")
    assert r and r[14 + 7] == 2 and r[14 + 14 : 14 + 18] == socket.inet_aton(SERVICE)
    assert r[:6] == GUEST_MAC


@pytest.mark.parametrize(
    "dst,port",
    [
        ("127.0.0.1", 22),  # the host's loopback, which disable_host_loopback leaves reachable
        ("127.0.1.1", 6622),
        ("0.0.0.0", 80),
        ("192.168.1.1", 80),  # the LAN, without LAN access
        ("10.0.0.1", 80),  # elsewhere in 10/8
        ("10.0.2.2", 22),  # slirp's router: the host's loopback
        ("10.0.2.3", 22),  # slirp's DNS, not on 53
        ("10.0.2.3", 53),  # slirp's DNS, not the guest's resolver with the mock
        ("10.0.2.77", 80),  # nobody on the guest's network
        ("8.8.8.8", 53),  # a resolver of its own, around the mock
        ("8.8.8.8", 853),
    ],
)
def test_refused_with_admin_prohibited(helper, dst, port):
    helper.link.send(tcp_syn(GUEST, dst, 40000, port))
    r = helper.link.wait(lambda f: icmp_unreach(f, 13))
    assert r, f"{dst}:{port} not refused: {helper.logtext()}"
    assert socket.inet_ntoa(r[14 + 12 : 14 + 16]) == ROUTER
    assert f"refused tcp {dst}:{port}" in helper.logtext()


def test_multicast_without_lan_access_dropped_silently(helper):
    """No ICMP error about a multicast packet (mDNS, IGMP): it is dropped."""
    helper.link.send(udp(GUEST, "224.0.0.251", 5353, 5353, b"\0" * 12))
    helper.link.send(arp_request(SERVICE))  # the next answer is the ARP's
    f = next(helper.link.frames(), None)
    assert f is not None and f[12:14] == b"\x08\x06"


def test_udp_to_a_resolver_of_its_own_refused(helper):
    helper.link.send(udp(GUEST, "1.1.1.1", 5353, 53, dns_query("example.com")))
    assert helper.link.wait(lambda f: icmp_unreach(f, 13))


def test_the_hosts_own_address_refused(tmp):
    addr = next(
        (
            a
            for a in subprocess.run(
                ["hostname", "-I"], capture_output=True, text=True
            ).stdout.split()
            if "." in a
            and not a.startswith(("10.", "192.168.", "172.", "127.", "100.", "169.254."))
        ),
        None,
    )
    if addr is None:
        pytest.skip("this host has no IPv4 address outside the LAN ranges")
    h = Helper(tmp)
    try:
        h.link.send(tcp_syn(GUEST, addr, 40000, 22))
        assert h.link.wait(lambda f: icmp_unreach(f, 13))
    finally:
        h.close()


def test_lg_literal_address_refused(tmp):
    h = Helper(tmp, extra=["--refuse", "203.0.113.9/32"])
    try:
        h.link.send(tcp_syn(GUEST, "203.0.113.9", 40000, 443))
        assert h.link.wait(lambda f: icmp_unreach(f, 13))
    finally:
        h.close()


def test_mock_dns_over_udp_through_the_socket(tmp):
    path = os.path.join(tmp, "dns-udp.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(4)
    seen = []

    def serve():
        c, _ = srv.accept()
        with c:
            n = struct.unpack("!H", c.recv(2))[0]
            msg = c.recv(n)
            seen.append(msg)
            answer = msg[:2] + b"\x81\x83" + msg[4:]  # NXDOMAIN
            c.sendall(struct.pack("!H", len(answer)) + answer)

    threading.Thread(target=serve, daemon=True).start()
    h = Helper(tmp)
    try:
        q = dns_query("snu.lge.com")
        h.link.send(udp(GUEST, SERVICE, 33333, 53, q))
        r = h.link.wait(lambda f: ipv4(f) and f[14 + 9] == 17)
        assert r, h.logtext()
        ip = r[14:]
        assert socket.inet_ntoa(ip[12:16]) == SERVICE and socket.inet_ntoa(ip[16:20]) == GUEST
        sport, dport, length = struct.unpack("!HHH", ip[20:26])
        assert (sport, dport) == (53, 33333)
        assert ip[28:30] == q[:2] and ip[30:32] == b"\x81\x83"
        assert seen == [q]
        pseudo = ip[12:20] + struct.pack("!BBH", 0, 17, length)
        assert csum(pseudo + ip[20 : 20 + length]) == 0
    finally:
        h.close()
        srv.close()


def test_service_port_closed_then_open(helper):
    helper.link.send(tcp_syn(GUEST, SERVICE, 40000, 8123))
    assert helper.link.wait(lambda f: icmp_unreach(f, 3))
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(os.path.join(helper.services, "8123.sock"))
    srv.listen(1)
    try:
        helper.link.send(dhcp_discover())  # the guest's lease: slirp knows where 10.0.2.15 is
        helper.link.wait(lambda f: ipv4(f) and f[14 + 9] == 17)
        helper.link.send(tcp_syn(GUEST, SERVICE, 40001, 8123))
        synack = helper.link.wait(
            lambda f: ipv4(f) and f[14 + 9] == 6 and f[14 + 20 + 13] & 0x12 == 0x12
        )
        assert synack, helper.logtext()
        assert socket.inet_ntoa(synack[14 + 12 : 14 + 16]) == SERVICE
    finally:
        srv.close()


def test_service_address_from_the_lease_only(helper):
    """A guest service's connection through the helper is the guest at 10.0.2.15: any other
    source is refused, so the test server may log the lease's address."""
    open(os.path.join(helper.services, "8124.sock"), "w").close()
    helper.link.send(tcp_syn("10.0.2.16", SERVICE, 40000, 8124))
    assert helper.link.wait(lambda f: icmp_unreach(f, 13))
    helper.link.send(udp("10.0.2.16", SERVICE, 5353, 53, dns_query("example.com")))
    assert helper.link.wait(lambda f: icmp_unreach(f, 13))


def test_ipv6_dropped(helper):
    six = (
        bytes([0x60, 0, 0, 0, 0, 8, 17, 64])
        + b"\xfe\x80"
        + b"\0" * 14
        + b"\xff\x02"
        + b"\0" * 13
        + b"\x01"
    )
    helper.link.send(eth(six + b"\0" * 8, 0x86DD))
    helper.link.send(arp_request(SERVICE))  # the next answer is the ARP's: nothing came of the IPv6
    f = next(helper.link.frames(), None)
    assert f is not None and f[12:14] == b"\x08\x06"


def test_host_forward(tmp):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    h = Helper(tmp, extra=["--forward", f"127.0.0.1:{port}=22"])
    try:
        h.link.send(dhcp_discover())  # the guest's lease: slirp knows where 10.0.2.15 is
        h.link.wait(lambda f: ipv4(f) and f[14 + 9] == 17)
        c = socket.create_connection(("127.0.0.1", port), 3)
        syn = h.link.wait(lambda f: ipv4(f) and f[14 + 9] == 6, timeout=5)
        assert syn, h.logtext()
        ip = syn[14:]
        assert socket.inet_ntoa(ip[12:16]) == ROUTER  # from slirp's router
        sport, dport, seq = struct.unpack("!HHI", ip[20:28])
        assert dport == 22 and ip[20 + 13] & 0x12 == 0x02
        # the guest's SYN-ACK to the router goes on to slirp (not refused): slirp ACKs it
        seg = struct.pack("!HHIIBBHHH", 22, sport, 5000, seq + 1, 5 << 4, 0x12, 65535, 0, 0)
        pseudo = socket.inet_aton(GUEST) + socket.inet_aton(ROUTER) + struct.pack("!BBH", 0, 6, 20)
        seg = seg[:16] + struct.pack("!H", csum(pseudo + seg)) + seg[18:]
        h.link.send(eth(ip4(GUEST, ROUTER, 6, seg)))
        ack = h.link.wait(
            lambda f: ipv4(f) and f[14 + 9] in (1, 6) and not (f[14 + 9] == 6 and f[14 + 33] & 0x02)
        )
        assert ack and ack[14 + 9] == 6, h.logtext()
        c.close()
    finally:
        h.close()


def test_forward_that_cannot_bind_stops_the_start(tmp):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    p = subprocess.run(
        [HELPER, "--socket", os.path.join(tmp, "n.sock"), "--forward", f"127.0.0.1:{port}=22"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    s.close()
    assert p.returncode == 1 and p.stdout == "" and "cannot listen" in p.stderr


def test_argv_from_the_environment(tmp):
    env = {"VM_ADDRESS": "127.0.1.7", "NETNS_FWD": "6622:22 3000:3000", "NET_LG_SERVICES": "mock"}
    a = usernet.argv(env, "beanjar-slirp", tmp, ["203.0.113.9"])
    joined = " ".join(a)
    assert "--refuse 127.0.0.0/8" in joined and "--refuse 192.168.0.0/16" in joined
    assert "--refuse-host all" in joined and "--refuse 203.0.113.9/32" in joined
    assert "--dns 10.0.2.254" in joined
    assert f"--service 443={tmp}/lgmock/https.sock" in joined
    assert "--forward 127.0.1.7:6622=22" in joined and "--forward 127.0.1.7:3000=3000" in joined
    lan = usernet.argv(dict(env, NET_LAN_ACCESS="on", NET_LG_SERVICES="real"), "h", tmp)
    joined = " ".join(lan)
    assert "192.168.0.0/16" not in joined and "--refuse-host loopback" in joined
    assert "--dns" not in lan and "127.0.0.0/8" in joined


def test_qemu_argv_gets_the_socket(tmp):
    assert usernet.qemu_argv(["qemu", "-netdev", usernet.NETDEV], tmp)[-1] == (
        usernet.NETDEV + os.path.join(tmp, usernet.SOCKET)
    )
    with pytest.raises(usernet.Error):
        usernet.qemu_argv(["qemu", "-netdev", "user,id=net0"], tmp)
