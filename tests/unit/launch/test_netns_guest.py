# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The guest's address in the namespace (netns.guest_network): 10.0.2.15 behind NAT, the LAN
lease's own with link=lan; the forwards and the DHCP lease follow it."""

import importlib.util
import os
import socket

import pytest
from beanjar.network import discovery, netns
from launchkit import TOP

LAN = {
    "NETNS_LAN_ADDRESS": "192.168.1.50",
    "NETNS_LAN_PREFIX": "24",
    "NETNS_LAN_ROUTER": "192.168.1.1",
}


def test_nat_keeps_the_private_guest():
    assert netns.guest_network({}) == {
        "address": "10.0.2.15",
        "netmask": "255.255.255.0",
        "router": "10.0.2.2",
    }


def test_lan_hands_the_guest_the_lease():
    assert netns.guest_network(LAN) == {
        "address": "192.168.1.50",
        "netmask": "255.255.255.0",
        "router": "192.168.1.1",
    }
    wide = dict(
        LAN, NETNS_LAN_ADDRESS="10.0.0.4", NETNS_LAN_PREFIX="16", NETNS_LAN_ROUTER="10.0.0.1"
    )
    assert netns.guest_network(wide)["netmask"] == "255.255.0.0"


@pytest.mark.parametrize(
    "router, address, expected",
    [
        ("", "192.168.1.50", "192.168.1.1"),  # none in the lease
        ("198.51.100.1", "192.168.1.50", "192.168.1.1"),  # off the prefix
        ("192.168.1.50", "192.168.1.50", "192.168.1.1"),  # the guest's own
        ("", "192.168.1.1", "192.168.1.2"),  # the first host is the guest
    ],
)
def test_router_always_on_link(router, address, expected):
    env = dict(LAN, NETNS_LAN_ADDRESS=address, NETNS_LAN_ROUTER=router)
    assert netns.guest_network(env)["router"] == expected


@pytest.mark.parametrize("address", ["10.0.2.2", "10.0.2.3", "10.0.2.100", "10.0.2.254"])
def test_lan_address_of_the_guests_network_is_refused(address):
    env = dict(LAN, NETNS_LAN_ADDRESS=address, NETNS_LAN_ROUTER="10.0.2.1")
    with pytest.raises(netns.Error, match="guest network's own"):
        netns.guest_network(env)


def test_lease_without_room_for_a_router_is_refused():
    with pytest.raises(netns.Error, match="no router"):
        netns.guest_network(dict(LAN, NETNS_LAN_PREFIX="32"))


def test_forwards_go_to_the_guests_address(tmp_path):
    env = {"NETNS_FWD": "3000:3000 8081:80"}
    assert netns.inner_relay_pairs(env, "/r", "18083") == [
        "unix:/r/mitmweb.sock=tcp:127.0.0.1:18083",
        "unix:/r/fwd-3000.sock=tcp:10.0.2.15:3000",
        "unix:/r/fwd-8081.sock=tcp:10.0.2.15:80",
    ]
    assert netns.inner_relay_pairs(dict(env, NET_MODE="direct", **LAN), "/r", "18083") == [
        "unix:/r/fwd-3000.sock=tcp:192.168.1.50:3000",
        "unix:/r/fwd-8081.sock=tcp:192.168.1.50:80",
    ]


def dhcp_module():
    spec = importlib.util.spec_from_file_location(
        "netns_dhcp", os.path.join(TOP, "host/helpers/network/netns_dhcp.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def discover():
    pkt = bytearray(240)
    pkt[0], pkt[1], pkt[2] = 1, 1, 6
    pkt[4:8] = b"\x01\x02\x03\x04"
    pkt[28:34] = bytes.fromhex("525400123456")
    pkt[236:240] = bytes((99, 130, 83, 99))
    return bytes(pkt) + bytes((53, 1, 1, 255))


def test_dhcp_hands_out_the_lease_with_its_netmask():
    mod = dhcp_module()
    guest = netns.guest_network(dict(LAN, NETNS_LAN_PREFIX="23"))
    reply = mod.dhcp_reply(
        discover(),
        "10.0.2.254",
        guest["address"],
        guest["router"],
        "10.0.2.254",
        600,
        guest["netmask"],
    )
    opts = mod.dhcp_options(reply[240:])
    assert socket.inet_ntoa(reply[16:20]) == "192.168.1.50"
    assert socket.inet_ntoa(opts[1]) == "255.255.254.0"
    assert socket.inet_ntoa(opts[3]) == "192.168.1.1"
    assert socket.inet_ntoa(opts[54]) == "10.0.2.254"  # renewals still come to the TAP
    assert socket.inet_ntoa(opts[6]) == "10.0.2.254"


def test_dhcp_netmask_defaults_to_the_guests_network():
    mod = dhcp_module()
    reply = mod.dhcp_reply(discover(), "10.0.2.254", "10.0.2.15", "10.0.2.2", "10.0.2.3")
    assert socket.inet_ntoa(mod.dhcp_options(reply[240:])[1]) == "255.255.255.0"


class Bridge(discovery.Outer):
    """An Outer whose guest has the LAN address itself (link=lan), endpoints only recorded."""

    def __init__(self, address, guest):
        self.address, self.guest = address, guest
        self.ports = []
        self.descriptions, self.description_resources = {}, {}
        self.ssdp, self.mdns, self.hosts, self.endpoints = {}, {}, {}, {}
        import threading

        self.lock = threading.RLock()

    def endpoint(self, transport, port, **kwargs):
        self.ports.append((transport, port))
        return True


def test_discovery_with_the_guest_on_the_lan_address_rewrites_nothing():
    bridge = Bridge("192.168.1.50", "192.168.1.50")
    wire = b"NOTIFY * HTTP/1.1\r\nLOCATION: http://192.168.1.50:1234/d.xml\r\nUSN: u\r\nNTS: ssdp:alive\r\n\r\n"
    bridge.register_description = lambda *a: None
    bridge.descriptions["http://192.168.1.50:1234/d.xml"] = (float("inf"), set())
    assert bridge.advertisement(1900, wire) == wire
    assert ("tcp", 1234) in bridge.ports  # the advertised port still opened on the LAN
    assert (
        discovery.replace_address(b"x 192.168.1.50 y", "192.168.1.50", "192.168.1.50")
        == b"x 192.168.1.50 y"
    )


def test_discovery_behind_nat_still_rewrites():
    bridge = Bridge("192.168.1.50", "10.0.2.15")
    wire = b"NOTIFY * HTTP/1.1\r\nLOCATION: http://10.0.2.15:1234/d.xml\r\nUSN: u\r\n\r\n"
    bridge.register_description = lambda *a: None
    bridge.descriptions["http://10.0.2.15:1234/d.xml"] = (float("inf"), set())
    assert b"http://192.168.1.50:1234/d.xml" in bridge.advertisement(1900, wire)
    assert ("tcp", 1234) in bridge.ports
