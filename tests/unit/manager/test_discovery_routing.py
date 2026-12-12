# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The discovery bridge's routing between its two sides (the guest's namespace, Inner, and the LAN,
Outer), the expiry of what a guest advertisement admits, and the proxying of admitted connections
(system Python and dnspython): pytest tests/unit/manager/test_discovery_routing.py.

The module's header says what is contractual: only packets received from the guest admit
endpoints, the private Unix socket carries discovery datagrams and fixed-destination service
connections. Sockets here are socketpairs or mocks, time is a clock the tests set, and no
multicast group is joined."""

import io
import socket
import threading
from unittest.mock import MagicMock, Mock, patch

import dns.message
import dns.rrset
import pytest
from beanjar.network import discovery

ADDRESS = "192.0.2.7"
GUEST = discovery.GUEST
SEARCH = b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: ssdp:discover\r\n\r\n"
NOTIFY = b"NOTIFY * HTTP/1.1\r\nNTS: ssdp:alive\r\n\r\n"
MDNS_QUERY = dns.message.make_query("tv.local", "A").to_wire()
MDNS_RESPONSE = dns.message.make_response(dns.message.make_query("tv.local", "A")).to_wire()


class Clock:
    """time.monotonic for the module under test."""

    def __init__(self, now=100):
        self.now = now

    def __call__(self):
        return self.now

    def patch(self):
        return patch.object(discovery.time, "monotonic", self)


def outer(**fields):
    bridge = object.__new__(discovery.Outer)
    bridge.address = ADDRESS
    bridge.static = set()
    bridge.lock = threading.RLock()
    bridge.ad_lock = threading.Lock()
    bridge.endpoints = {}
    bridge.hosts = {}
    bridge.descriptions = {}
    bridge.description_resources = {}
    bridge.ssdp = {}
    bridge.mdns = {}
    bridge.udp_sessions = {}
    bridge.sent = {}
    bridge.groups = {1900: Mock(), 5353: Mock()}
    for name, value in fields.items():
        setattr(bridge, name, value)
    return bridge


class Admitting(discovery.Outer):
    """An Outer that records the endpoints it is asked to listen on instead of binding them."""

    def __init__(self):
        self.__dict__.update(outer().__dict__)
        self.calls = []

    def endpoint(self, transport, port, http=False, ttl=1800):
        self.calls.append((transport, port, http, ttl))
        return True


class Stop(Exception):
    pass


# Inner: what the guest's side forwards to the LAN side


def run_event_loop(port, datagrams, events):
    inner = object.__new__(discovery.Inner)
    inner.lock = threading.Lock()
    inner.events = events
    pending = iter(datagrams)

    def next_datagram(_sock):
        try:
            return next(pending)
        except StopIteration:
            raise Stop from None

    with patch.object(discovery, "datagram", next_datagram), pytest.raises(Stop):
        inner.event_loop(port, None)
    return inner


def frames(sock):
    sock.setblocking(False)
    out = []
    while True:
        try:
            out.append(discovery.receive(sock))
        except (BlockingIOError, OSError):
            return out


def test_event_loop_forwards_only_what_the_guest_sent():
    left, right = socket.socketpair()
    with left, right:
        run_event_loop(
            1900,
            [
                (SEARCH, ("192.0.2.99", 40000), True),  # a LAN host, not the guest
                (SEARCH, (GUEST, 40001), True),
                (NOTIFY, (GUEST, 1900), True),
                (b"HTTP/1.1 200 OK\r\n\r\n", (GUEST, 1900), False),  # neither query nor NOTIFY
            ],
            left,
        )
        got = frames(right)
    assert [(f["query"], f["source_port"], f["multicast"]) for f in got] == [
        (True, 40001, True),
        (False, 1900, True),
    ]
    assert discovery.decoded(got[0]["data"]) == SEARCH
    assert all(f["port"] == 1900 for f in got)


def test_event_loop_tells_mdns_queries_from_responses_and_drops_runts():
    left, right = socket.socketpair()
    with left, right:
        run_event_loop(
            5353,
            [
                (MDNS_QUERY, (GUEST, 5353), True),
                (MDNS_RESPONSE, (GUEST, 5353), False),
                (MDNS_QUERY[:11], (GUEST, 5353), True),
            ],
            left,
        )
        got = frames(right)
    assert [(f["query"], f["multicast"]) for f in got] == [(True, True), (False, False)]


def test_event_loop_without_a_listener_drops_and_a_broken_one_is_forgotten():
    run_event_loop(1900, [(SEARCH, (GUEST, 40000), True)], None)
    left, right = socket.socketpair()
    right.close()
    with left:
        inner = run_event_loop(1900, [(SEARCH, (GUEST, 40000), True)], left)
    assert inner.events is None


def inner_with_groups():
    inner = object.__new__(discovery.Inner)
    inner.lock = threading.Lock()
    inner.events = None
    inner.groups = {1900: Mock(), 5353: Mock()}
    return inner


def serve(inner, request):
    """One private-socket connection carrying request, served on this thread."""
    client, server = socket.socketpair()
    with client:
        discovery.send(client, request)
        inner.connection(server)
        return frames(client)


@pytest.mark.parametrize(
    "kind, extra, destination",
    [
        ("multicast", {}, ("239.255.255.250", 1900)),
        ("lan-datagram", {"multicast": True}, ("239.255.255.250", 1900)),
        ("lan-datagram", {"multicast": False, "destination_port": 45678}, (GUEST, 45678)),
        ("lan-datagram", {"multicast": False}, (GUEST, 1900)),
        ("guest-reply", {"destination_port": 45678}, (GUEST, 45678)),
        ("guest-reply", {"multicast": True, "destination_port": 45678}, (GUEST, 45678)),
    ],
)
def test_lan_datagram_destinations(kind, extra, destination):
    inner = inner_with_groups()
    serve(inner, {"kind": kind, "port": 1900, "data": discovery.encoded(b"x"), **extra})
    inner.groups[1900].sendto.assert_called_once_with(b"x", destination)
    inner.groups[5353].sendto.assert_not_called()


@pytest.mark.parametrize(
    "request_fields",
    [
        {"port": 8080},  # not a discovery group
        {"port": 1900, "destination_port": 0},
        {"port": 1900, "destination_port": 65536},
    ],
)
def test_lan_datagram_refused_ports_send_nothing(request_fields):
    inner = inner_with_groups()
    serve(inner, {"kind": "lan-datagram", "data": discovery.encoded(b"x"), **request_fields})
    for group in inner.groups.values():
        group.sendto.assert_not_called()


def test_oversized_datagram_is_refused():
    inner = inner_with_groups()
    with pytest.raises(ValueError):
        serve(inner, {"kind": "multicast", "port": 1900, "data": discovery.encoded(b"x" * 65508)})
    inner.groups[1900].sendto.assert_not_called()


@pytest.mark.parametrize(
    "request_fields",
    [
        {"kind": "query", "port": 80},  # a query goes to a discovery group only
        {"kind": "query", "port": 0},
        {"kind": "udp", "port": 0},
        {"kind": "udp", "port": 65536},
    ],
)
def test_udp_requests_to_bad_ports_open_no_socket(request_fields):
    inner = inner_with_groups()
    client, server = socket.socketpair()
    with client:
        discovery.send(client, {"data": discovery.encoded(b"x"), **request_fields})
        with patch.object(discovery.socket, "socket", side_effect=AssertionError("socket")):
            inner.connection(server)


@pytest.mark.parametrize("port, connects", [(0, False), (65536, False), (8080, True)])
def test_tcp_goes_to_the_guest_only_in_range(port, connects):
    inner = inner_with_groups()
    with (
        patch.object(discovery.socket, "create_connection", return_value=Mock()) as connect,
        patch.object(discovery, "pump") as pump,
    ):
        answer = serve(inner, {"kind": "tcp", "port": port})
    assert answer == ([{"ok": True}] if connects else [])
    if connects:
        connect.assert_called_once_with((GUEST, 8080), 5)
        pump.assert_called_once()
    else:
        connect.assert_not_called()
        pump.assert_not_called()


def test_event_channel_replaced_by_a_newer_one_survives_the_old_one_closing():
    inner = inner_with_groups()
    threads, clients, servers = [], [], []
    for _ in range(2):
        client, server = socket.socketpair()
        discovery.send(client, {"kind": "events"})
        thread = threading.Thread(target=inner.connection, args=(server,), daemon=True)
        thread.start()
        threads.append(thread)
        clients.append(client)
        servers.append(server)
        for _ in range(500):
            if inner.events is not None and inner.events.fileno() == server.fileno():
                break
            threading.Event().wait(0.01)
        assert inner.events is not None
        assert inner.events.fileno() == server.fileno()
    second = inner.events
    clients[0].close()
    threads[0].join(5)
    assert not threads[0].is_alive()
    assert inner.events is second, "the old channel's close must not drop the newer one"
    clients[1].close()
    threads[1].join(5)
    assert inner.events is None


def test_pump_relays_both_ways_and_ends_when_a_side_closes():
    a_near, a_far = socket.socketpair()
    b_near, b_far = socket.socketpair()
    thread = threading.Thread(target=discovery.pump, args=(a_far, b_far), daemon=True)
    thread.start()
    a_near.sendall(b"to-b")
    assert b_near.recv(10) == b"to-b"
    b_near.sendall(b"to-a")
    assert a_near.recv(10) == b"to-a"
    a_near.close()
    thread.join(5)
    assert not thread.is_alive()
    assert b_near.recv(10) == b"", "the far side is closed too"
    b_near.close()


# Outer: routing from the LAN into the guest


def test_lan_packet_routing_by_kind():
    bridge = outer()
    bridge.into_guest = Mock()
    bridge.channel = MagicMock()
    peer = ("192.0.2.9", 4000)
    with patch.object(discovery, "worker") as worker:
        bridge.lan_packet(1900, SEARCH, peer, True)
        worker.assert_called_once_with(bridge.query, 1900, SEARCH, peer)
        bridge.into_guest.assert_not_called()
        worker.reset_mock()
        bridge.lan_packet(1900, b"HTTP/1.1 200 OK\r\n\r\n", peer, False)
        bridge.into_guest.assert_called_once_with(1900, b"HTTP/1.1 200 OK\r\n\r\n", False)
        bridge.into_guest.reset_mock()
        bridge.lan_packet(1900, b"GET / HTTP/1.1\r\n\r\n", peer, True)  # not discovery
        bridge.lan_packet(5353, MDNS_QUERY[:11], ("192.0.2.9", 5353), True)  # a runt
        bridge.into_guest.assert_not_called()
        worker.assert_not_called()


def test_lan_mdns_query_from_an_ephemeral_port_is_answered_unicast_by_the_guest_side():
    bridge = outer()
    bridge.into_guest = Mock()
    with patch.object(discovery, "worker") as worker:
        bridge.lan_packet(5353, MDNS_QUERY, ("192.0.2.9", 45678), True)
    worker.assert_called_once_with(bridge.query, 5353, MDNS_QUERY, ("192.0.2.9", 45678))


def test_lan_mdns_multicast_query_is_forwarded_to_the_guest_group():
    bridge = outer()
    bridge.channel = MagicMock()
    with patch.object(discovery, "worker") as worker:
        bridge.lan_packet(5353, MDNS_QUERY, ("192.0.2.9", 5353), True)
    worker.assert_not_called()
    bridge.channel.assert_called_once_with(
        "multicast", port=5353, data=discovery.encoded(MDNS_QUERY)
    )


def test_lan_packet_from_this_bridge_or_a_copy_of_what_it_sent_is_dropped():
    bridge = outer()
    bridge.into_guest = Mock()
    with Clock().patch():
        bridge.lan_packet(1900, NOTIFY, (ADDRESS, 1900), True)  # our own address
        bridge.into_guest.assert_not_called()
        bridge.publish(1900, NOTIFY)  # what we multicast comes back from the LAN
        bridge.lan_packet(1900, NOTIFY, ("192.0.2.9", 1900), True)
        bridge.into_guest.assert_not_called()
    bridge.groups[1900].sendto.assert_called_once_with(NOTIFY, ("239.255.255.250", 1900))


def test_a_copy_of_sent_data_is_dropped_only_for_two_seconds():
    bridge = outer()
    bridge.into_guest = Mock()
    clock = Clock()
    with clock.patch():
        bridge.publish(1900, NOTIFY)
        clock.now = 101.9
        bridge.lan_packet(1900, NOTIFY, ("192.0.2.9", 1900), True)
        bridge.into_guest.assert_not_called()
        clock.now = 102.1
        bridge.lan_packet(1900, NOTIFY, ("192.0.2.9", 1900), True)
    bridge.into_guest.assert_called_once()


def test_publish_answers_the_asking_peer_not_the_group():
    bridge = outer()
    with Clock().patch():
        bridge.publish(1900, NOTIFY, ("192.0.2.9", 4000))
    bridge.groups[1900].sendto.assert_called_once_with(NOTIFY, ("192.0.2.9", 4000))


def test_guest_event_that_is_not_a_discovery_port_is_ignored():
    bridge = outer()
    bridge.publish = Mock()
    with patch.object(discovery, "worker") as worker:
        bridge.handle_event({"port": 8080, "data": discovery.encoded(NOTIFY)})
    worker.assert_not_called()
    bridge.publish.assert_not_called()


def test_guest_advertisement_event_is_published():
    bridge = outer()
    bridge.publish = Mock()
    bridge.handle_event({"port": 1900, "data": discovery.encoded(NOTIFY)})
    bridge.publish.assert_called_once_with(1900, NOTIFY)


def test_guest_mdns_query_from_port_5353_goes_to_the_group_as_is():
    bridge = outer()
    bridge.guest_query(5353, MDNS_QUERY, 5353)
    bridge.groups[5353].sendto.assert_called_once_with(MDNS_QUERY, ("224.0.0.251", 5353))


# Expiry of what a guest advertisement admitted


def advertisement(usn, age=None, url="http://10.0.2.15:123/a"):
    lines = ["NOTIFY * HTTP/1.1", f"USN: {usn}", "NTS: ssdp:alive", f"X-URL: {url}"]
    if age is not None:
        lines.append(f"CACHE-CONTROL: max-age={age}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def test_ssdp_ttl_comes_from_max_age_else_the_default():
    bridge = Admitting()
    with Clock().patch():
        out = bridge.advertisement(1900, advertisement("u1", 60))
        bridge.advertisement(1900, advertisement("u2", url="http://10.0.2.15:124/a"))
    assert [c[3] for c in bridge.calls] == [60, 1800]
    assert bridge.ssdp[b"u1"] == (160, {("tcp", 123)})
    assert bridge.ssdp[b"u2"][0] == 1900
    assert b"http://192.0.2.7:123/a" in out, "the guest address is the LAN address on the way out"


def test_ssdp_registration_expires_on_the_next_advertisement_after_its_time():
    bridge = Admitting()
    clock = Clock()
    with clock.patch():
        bridge.advertisement(1900, advertisement("u1", 60))
        clock.now = 159
        bridge.advertisement(1900, advertisement("u2", 600, "http://10.0.2.15:124/a"))
        assert b"u1" in bridge.ssdp
        clock.now = 161
        bridge.advertisement(1900, advertisement("u2", 600, "http://10.0.2.15:124/a"))
    assert b"u1" not in bridge.ssdp
    assert b"u2" in bridge.ssdp


def test_ssdp_refresh_keeps_the_ports_of_the_earlier_one():
    bridge = Admitting()
    with Clock().patch():
        bridge.advertisement(1900, advertisement("u1", 60, "http://10.0.2.15:123/a"))
        bridge.advertisement(1900, advertisement("u1", 60, "http://10.0.2.15:124/a"))
    assert bridge.ssdp[b"u1"][1] == {("tcp", 123), ("tcp", 124)}


def test_ssdp_registrations_are_bounded_but_a_known_one_can_refresh():
    bridge = Admitting()
    with Clock().patch():
        for number in range(256):
            bridge.advertisement(1900, advertisement(f"u{number}", 600))
        bridge.advertisement(1900, advertisement("extra", 600))
        assert b"extra" not in bridge.ssdp
        bridge.advertisement(1900, advertisement("u5", 600))
    assert len(bridge.ssdp) == 256


def test_ssdp_goodbye_retires_only_that_registrations_endpoints():
    bridge = Admitting()
    clock = Clock()
    with clock.patch():
        bridge.advertisement(1900, advertisement("u1", 600, "http://10.0.2.15:123/a"))
        bridge.advertisement(1900, advertisement("u2", 600, "http://10.0.2.15:124/a"))
        bridge.endpoints = {("tcp", 123): [None, 700, True], ("tcp", 124): [None, 700, True]}
        bridge.advertisement(1900, b"NOTIFY * HTTP/1.1\r\nUSN: u1\r\nNTS: ssdp:byebye\r\n\r\n")
    assert bridge.endpoints[("tcp", 123)][1] == 100, "the listener now expires"
    assert bridge.endpoints[("tcp", 124)][1] == 700
    assert b"u1" not in bridge.ssdp


def test_description_resources_expire_and_are_bounded():
    bridge = outer()
    clock = Clock()
    with clock.patch():
        bridge.register_description(80, "/a", 10)
        clock.now = 111
        bridge.register_description(80, "/b", 100)
        assert list(bridge.description_resources) == [(80, "/b")]
        for number in range(127):
            bridge.register_description(80, f"/r{number}", 100)
        assert len(bridge.description_resources) == 128
        with pytest.raises(ValueError):
            bridge.register_description(80, "/one-too-many", 100)
        bridge.register_description(80, "/b", 5)  # a refresh at the cap
    assert bridge.description_resources[(80, "/b")] == 211, "a shorter refresh does not shorten"


def test_endpoint_count_is_bounded_and_a_static_port_needs_no_listener():
    bridge = outer(static={22})
    with (
        Clock().patch(),
        patch.object(discovery.socket, "socket", return_value=MagicMock()) as make,
        patch.object(discovery.threading, "Thread"),
    ):
        assert bridge.endpoint("tcp", 22)
        make.assert_not_called()
        for number in range(discovery.MAX_ENDPOINTS):
            assert bridge.endpoint("tcp", 1000 + number)
        assert not bridge.endpoint("tcp", 5000)
        assert bridge.endpoint("tcp", 1000), "a known one still refreshes at the cap"
        assert not bridge.endpoint("udp", 1000), "udp 1000 is another endpoint"


def test_endpoint_that_cannot_bind_closes_its_socket_and_is_not_registered():
    bridge = outer()
    sock = MagicMock()
    sock.bind.side_effect = OSError("in use")
    with patch.object(discovery.socket, "socket", return_value=sock):
        assert not bridge.endpoint("tcp", 123)
    sock.close.assert_called_once()
    assert bridge.endpoints == {}


def test_endpoint_refresh_keeps_http_once_asked_for():
    bridge = outer()
    bridge.endpoints[("tcp", 123)] = [None, 500, False]
    with Clock().patch():
        bridge.endpoint("tcp", 123, http=True, ttl=1)
        bridge.endpoint("tcp", 123, http=False, ttl=1)
    assert bridge.endpoints[("tcp", 123)][2] is True


def test_listener_serving_loop_ends_at_expiry_and_drops_the_entry():
    bridge = outer()
    sock = Mock()
    entry = [sock, 150, False]
    bridge.endpoints[("tcp", 123)] = entry
    clock = Clock()

    def accept():
        clock.now = 151  # a second passes while it waits
        raise socket.timeout

    sock.accept.side_effect = accept
    with clock.patch():
        bridge.serve_endpoint(("tcp", 123), entry)
    assert sock.accept.call_count == 1
    sock.close.assert_called()
    assert bridge.endpoints == {}


def test_listener_closes_a_client_it_has_no_worker_for():
    bridge = outer()
    sock, client = Mock(), Mock()
    entry = [sock, 10**9, False]
    bridge.endpoints[("tcp", 123)] = entry
    sock.accept.side_effect = [(client, ("192.0.2.9", 5)), OSError]
    with patch.object(discovery, "worker", return_value=False):
        bridge.serve_endpoint(("tcp", 123), entry)
    client.close.assert_called_once()
    assert bridge.endpoints == {}


def mdns_response(*records):
    message = dns.message.Message()
    message.flags = 0x8400
    for name, rdtype, ttl, data in records:
        message.answer.append(dns.rrset.from_text(name, ttl, "IN", rdtype, data))
    return message.to_wire()


def test_mdns_guest_host_lives_for_its_ttl_and_a_zero_ttl_removes_it():
    bridge = Admitting()
    clock = Clock()
    with clock.patch():
        out = bridge.advertisement(5353, mdns_response(("tv.local.", "A", 120, GUEST)))
        assert bridge.hosts == {"tv.local.": 220}
        assert dns.message.from_wire(out).answer[0][0].address == ADDRESS
        clock.now = 150
        bridge.advertisement(5353, mdns_response(("tv.local.", "A", 0, GUEST)))
        assert bridge.hosts == {}
        bridge.advertisement(5353, mdns_response(("tv.local.", "A", 10, GUEST)))
        clock.now = 161
        bridge.advertisement(5353, mdns_response(("other.local.", "A", 10, GUEST)))
    assert list(bridge.hosts) == ["other.local."]


# Proxying


class Client:
    """A LAN client socket carrying one HTTP request."""

    def __init__(self, request):
        self.request = request
        self.output = bytearray()

    def makefile(self, *_args):
        return io.BytesIO(self.request)

    def settimeout(self, _timeout):
        pass

    def sendall(self, data):
        self.output.extend(data)

    def close(self):
        pass


def http_request(method="GET", path="/d.xml", headers=(), body=b""):
    lines = [f"{method} {path} HTTP/1.1", f"Host: {ADDRESS}:123", "Connection: close"]
    lines += [f"{k}: {v}" for k, v in headers]
    if body:
        lines.append(f"Content-Length: {len(body)}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def backend_response(status=200, headers=(), chunks=(b"",)):
    response = Mock()
    response.status, response.reason = status, "OK"
    fields = dict(headers)
    response.getheaders.return_value = list(fields.items())
    response.getheader.side_effect = lambda name, default=None: next(
        (v for k, v in fields.items() if k.lower() == name.lower()), default
    )
    response.read.side_effect = [*chunks, b""]
    return response


def proxy(bridge, request, response=None):
    client = Client(request)
    with patch.object(discovery, "Backend") as backend:
        if response is not None:
            backend.return_value.getresponse.return_value = response
        bridge.tcp_client(client, 123, [None, 0, True])
    return client, backend.return_value


def test_proxied_request_reaches_the_guest_with_its_own_address_and_no_hop_headers():
    bridge = Admitting()
    request = http_request(
        "POST",
        f"/http://{ADDRESS}:123/x",
        headers=[
            ("Keep-Alive", "5"),
            ("X-Origin", f"http://{ADDRESS}:123"),
            ("Accept-Encoding", "gzip"),
        ],
        body=b"payload",
    )
    response = backend_response(headers={"Content-Length": "2"}, chunks=(b"ok",))
    client, backend = proxy(bridge, request, response)
    method, path, body, headers = backend.request.call_args.args
    assert (method, path, body) == ("POST", f"/http://{GUEST}:123/x", b"payload")
    assert headers["Host"] == f"{GUEST}:123"
    assert headers["X-Origin"] == f"http://{GUEST}:123"
    assert headers["Accept-Encoding"] == "identity"
    assert not {"Connection", "Keep-Alive"} & set(headers)
    assert bytes(client.output).endswith(b"\r\n\r\nok")
    backend.close.assert_called()


@pytest.mark.parametrize(
    "extra",
    [
        [("Transfer-Encoding", "chunked")],
        [("Content-Length", str(discovery.MAX_BODY + 1))],
    ],
    ids=["chunked", "too_big"],
)
def test_proxied_request_with_unbounded_or_huge_body_is_refused_unforwarded(extra):
    bridge = Admitting()
    client, backend = proxy(bridge, http_request(headers=extra))
    assert bytes(client.output).startswith(b"HTTP/1.1 413")
    backend.request.assert_not_called()


def test_encoded_text_cannot_be_rewritten_so_it_is_a_bad_gateway():
    bridge = Admitting()
    response = backend_response(
        headers={"Content-Type": "text/xml", "Content-Encoding": "gzip"}, chunks=(b"\x1f\x8b",)
    )
    client, _ = proxy(bridge, http_request(), response)
    assert bytes(client.output).startswith(b"HTTP/1.1 502")


def test_text_over_the_size_bound_is_a_bad_gateway():
    bridge = Admitting()
    response = backend_response(
        headers={"Content-Type": "text/xml"}, chunks=(b"x" * (discovery.MAX_BODY + 1),)
    )
    client, _ = proxy(bridge, http_request(), response)
    assert bytes(client.output).startswith(b"HTTP/1.1 502")


def test_guest_urls_in_a_response_admit_their_ports_and_leave_with_the_lan_address():
    bridge = Admitting()
    response = backend_response(
        headers={
            "Content-Type": "application/octet-stream",
            "Content-Length": "3",
            "Location": f"http://{GUEST}:555/x",
            "Connection": "keep-alive",
        },
        chunks=(b"abc",),
    )
    client, _ = proxy(bridge, http_request(), response)
    head, body = bytes(client.output).split(b"\r\n\r\n", 1)
    assert f"Location: http://{ADDRESS}:555/x".encode() in head
    assert b"keep-alive" not in head.lower()
    assert body == b"abc"
    assert ("tcp", 555, True, 1800) in bridge.calls


def test_body_naming_a_port_that_cannot_be_listened_on_fails_the_response():
    bridge = Admitting()
    bridge.endpoint = lambda *a, **k: False
    response = backend_response(
        headers={"Content-Type": "text/xml"}, chunks=(f"http://{GUEST}:555/x".encode(),)
    )
    client, backend = proxy(bridge, http_request(), response)
    assert bytes(client.output) == b"", "no half-rewritten answer"
    backend.close.assert_called()


def test_backend_error_closes_the_client_without_an_answer():
    bridge = Admitting()
    client = Client(http_request())
    with patch.object(discovery, "Backend") as backend:
        backend.return_value.request.side_effect = ConnectionRefusedError
        bridge.tcp_client(client, 123, [None, 0, True])
    assert bytes(client.output) == b""
    backend.return_value.close.assert_called()


def test_raw_endpoint_pumps_only_after_the_guest_accepted():
    bridge = outer()
    client = MagicMock()
    for answer, pumped in (({"ok": True}, True), ({"ok": False}, False)):
        bridge.channel = MagicMock(return_value=MagicMock())
        with (
            patch.object(discovery, "receive", return_value=answer),
            patch.object(discovery, "pump") as pump,
        ):
            bridge.tcp_client(client, 8009, [None, 0, False])
        bridge.channel.assert_called_once_with("tcp", port=8009)
        assert pump.called is pumped


def test_http_backend_refused_by_the_guest_is_an_error():
    bridge = outer()
    bridge.channel = MagicMock()
    with patch.object(discovery, "receive", return_value={"ok": False}):
        with pytest.raises(OSError):
            discovery.Backend(bridge, 80).connect()
    bridge.channel.assert_called_once_with("tcp", port=80)


def test_udp_datagram_from_a_known_peer_goes_down_its_channel():
    bridge = outer()
    channel = MagicMock()
    bridge.udp_sessions[(("192.0.2.9", 5), 1900)] = (channel, threading.Lock())
    bridge.channel = Mock(side_effect=AssertionError("no new session"))
    with patch.object(discovery, "send") as send:
        bridge.udp_client(Mock(), b"more", ("192.0.2.9", 5), 1900)
    send.assert_called_once_with(channel, {"data": discovery.encoded(b"more")})


def test_udp_sessions_are_bounded():
    bridge = outer()
    bridge.udp_sessions = {(("192.0.2.9", n), 1900): (Mock(), Mock()) for n in range(32)}
    bridge.channel = Mock(side_effect=AssertionError("over the bound"))
    bridge.udp_client(Mock(), b"x", ("192.0.2.10", 1), 1900)
    assert len(bridge.udp_sessions) == 32


def test_udp_new_session_relays_replies_to_the_peer_and_is_forgotten_when_it_ends():
    bridge = outer()
    bridge.channel = Mock(return_value=MagicMock())
    sock = Mock()
    replies = iter([{"data": discovery.encoded(b"r1")}, OSError("closed")])

    def receive(_channel):
        item = next(replies)
        if isinstance(item, Exception):
            raise item
        return item

    with patch.object(discovery, "receive", receive), pytest.raises(OSError):
        bridge.udp_client(sock, b"first", ("192.0.2.9", 5), 1900)
    bridge.channel.assert_called_once_with("udp", port=1900, data=discovery.encoded(b"first"))
    sock.sendto.assert_called_once_with(b"r1", ("192.0.2.9", 5))
    assert bridge.udp_sessions == {}
