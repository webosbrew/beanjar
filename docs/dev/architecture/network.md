# Guest networking
<!-- covers: host/core/beanjar/network/** host/helpers/network/** tests/integration/network/** -->

A VM's network is two settings in its `vm.toml`, `link` (`nat`, `lan` or `off`: where the guest's
NIC is attached) and `mode` (`mitm` or `direct`: whether its traffic is intercepted), with the
defaults `nat` and `mitm`. Every network setting, its values and its validation:
`beanjar config set --help` and `host/core/beanjar/vm/settings.py`. LG's own hosts are treated apart
only by `lg_services` ([LG services](#lg-services)). Earlier canned-response, selective relay and
zero-egress-default designs, and the single `NET=off | direct | mitm` setting these two replaced, are
historical.

| `link` | `mode` | Guest connection | Host implementation |
|---|---|---|---|
| `nat` | `mitm` | NAT to the internet, every TCP and UDP connection passing through mitmweb (tun mode); ICMP direct | Rootless network namespace, TAP, routing into mitmweb's TUN device and slirp4netns uplink (Linux); where a host has no namespaces, the user-mode network without the proxy |
| `nat` | `direct` | NAT without the proxy | [The user-mode network](#the-user-mode-network): `beanjar-slirp`, libslirp behind a filter of the guest's frames, on QEMU's `-netdev stream`; no namespace, on every host |
| `lan` | `direct` | The guest itself on the host's wired LAN as a TV of its own: its own DHCP lease, every port at that address, SSDP and mDNS natively, nothing intercepted, relayed or mocked; this host cannot reach it | A macvlan on `lan_parent` with the VM's MAC, joined to the guest's TAP by tc in a rootless namespace that has no address of its own (below) |
| `lan` | `mitm` | On the LAN at its own address and MAC, with SSDP/mDNS discovery and best-effort web capture | A LAN namespace gets a macvlan on `lan_parent` with the VM's MAC and its DHCP lease or static `address`; the guest has that address too, behind it, with service and discovery relays (below) |
| `off` | ignored | NIC present with link down and no uplink | Isolated QEMU hub port; QMP sets link down before execution resumes |

Rules the settings enforce:

- `listen` belongs to `link = "nat"` and `address` to `link = "lan"` with `mode = "mitm"`; either one
  elsewhere is a validation error. Changing the link clears it in the same command (`set tv1
  link=lan listen=`).
- `link = "lan"` with `mode = "direct"` needs `lg_services = "real"` ([below](#lan-with-direct):
  nothing can mock LG's services there) and takes no `forward` (every guest port is on its own LAN
  address already).
- `lan` needs the library's `lan_parent` (`beanjar library config set lan_parent=eth0`), the host's wired
  interface, named explicitly and never guessed: a VPN interface such as ZeroTier may sit in the
  same subnet as the LAN. It must exist, and a wireless one is refused, at `config` and at a `lan` start
  (`/sys/class/net/IF/wireless`): macvlan and macvtap generally fail on Wi-Fi.
- `lan` VMs never collide with each other's ports: each has its own LAN address. With macvlan the
  host itself cannot reach its own children unless it adds a host-side macvlan of its own.
- Privileges: a small helper with only `CAP_NET_ADMIN` creates the macvlan on the allowed
  `lan_parent` only, with the VM's MAC, in that VM's namespace, for both modes. The rest of
  Beanjar stays rootless.

## What the guest reaches

The guest runs untrusted code (LG's firmware, user apps), so what it can open a connection to on
the host is attack surface. Rules, in every mode:

- **The host's loopback, never.** No setting reaches `127.0.0.0/8` or `::1` of the host. QEMU's own
  user networking (`-netdev user`) maps the router address `10.0.2.2` to the host's `127.0.0.1`
  and has no switch against it, which on one PC let a guest drive an unauthenticated Docker API;
  so no mode uses it. `nat` with `mitm` runs in the rootless namespace below, whose uplink is
  slirp4netns with `--disable-host-loopback`: `10.0.2.2` is refused. `nat` with `direct` runs on [the
  user-mode network](#the-user-mode-network), whose helper refuses the same addresses itself before
  libslirp sees the guest's packets. `lan` is in a namespace of its
  own, where the host's loopback does not exist; with `direct` the guest's frames do not even enter
  that namespace's IP stack, and go out on the LAN only.
- **The LAN and the host's own addresses, only with `lan_access = "on"`** (`link = "nat"`; `link =
  "lan"` is on the LAN by definition, and with `direct` reaches the host as any other LAN device
  would, below). slirp4netns and beanjar-slirp open their sockets in the host's namespace, where
  the host's LAN, bridge (`docker0`, `virbr0`) and VPN addresses are local, so a wildcard service
  there is reachable unless refused. Without LAN access the guest reaches neither the LAN nor them.
- **The internet** as each mode has it: through mitmweb (`mitm`) or straight out (`direct`). DNS is
  slirp's resolver at `10.0.2.3`, which asks the host's own resolver, LAN or loopback, from
  the host side.

In the namespace they are policy rules of the inner namespace (`netns.block_rules`, `host_rules`; routing, no
netfilter, as the interception), `prohibit` so a refused connection fails at once:

| Pref | To | When |
|---|---|---|
| 90 | `127.0.0.0/8`, `0.0.0.0/8` | always |
| 90 | LG's literal addresses (`lg_hosts.py`); the guest's DNS (UDP and TCP 53, TCP 853) to any server but the namespace's own | `lg_services = "mock"` ([LG services](#lg-services)) |
| 90 | `10.0.0.0/8` (but the guest's own `10.0.2.0/24`), `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10`, `169.254.0.0/16`, `224.0.0.0/4` | without LAN access |
| 91 | each of the host's addresses outside those ranges (a public address), `/32` | without LAN access |
| 100 | the interception into mitmweb (above) | `mitm`, once mitmweb is ready |

They come before the interception and have no `iif`, so they hold for the guest's forwarded packets
and for mitmweb's own upstream connections, and for the fallback without mitmweb. The namespace's
own addresses (its relays, mitmweb's web port, the DHCP server) are the local table's at pref 0,
before them, as before. The pref 91 list is not a snapshot of the start: the outer process watches
the host's addresses (`netns.HostWatch`: `ip -o monitor address`, and a full read every 30 s) and
writes them to `host-addresses` in the socket directory, and the inner namespace adds and removes
its rules to match within 0.2 s (`netns.HostRules`, from `_wait_guest`'s loop), the new ones before
the old go. A start whose rules cannot be added stops rather than run the guest without them.
IPv6 needs no rule: slirp4netns runs without `--enable-ipv6` and the namespace forwards no IPv6,
so the guest has link-local IPv6 on the TAP at most.

A service for one guest alone is reached by the guest at `10.0.2.254` and by nothing else, as the
LG services mock below. `host/scripts/vm-launcher guest-service [--dir VM-DIR] COMMAND...` runs a
command so for the running VM (`launch.guest_service`; refused for `link = "off"`): in the
namespace (`nsenter` into the running QEMU's user and network namespaces, `netns.enter_argv`),
where the TAP's own address, `10.0.2.254` (`netns.DHCP_SERVER`), is local and it listens there; on
the user-mode network with `BEANJAR_GUEST_SERVICES` and `BEANJAR_GUEST_SLIRP_PID` set
([below](#the-user-mode-network)). The TV suite's test server (`tests/regress/http-token.py`,
`scripts/regress --tv`) runs so on a port of its own at `10.0.2.254`, and logs each request from
the guest's own `10.0.2.15`: no host address, no LAN access.

The namespace needs `unshare`, `ip`, slirp4netns and unprivileged user namespaces. Debian 13 on
amd64 and arm64 (the PC, the Raspberry Pis, the RK3399 boards) has them all; the Debian package
depends on slirp4netns and iproute2. A host without user namespaces runs `mitm` on the user-mode
network without the proxy; `lan` needs them.

## The user-mode network

`link = "nat"` with `mode = "direct"` runs without a network namespace, on Linux as on a host that
has none (a Flatpak, macOS, Windows): the guest's network is our own helper,
`beanjar-slirp` (`host/helpers/network/slirp.c`), libslirp behind a filter of the guest's frames,
which QEMU joins through `-netdev stream` on a Unix socket, the way Lima's usernet and Podman's
gvproxy attach. `mode = "mitm"` keeps the namespace where the host has one: mitmweb's tun mode
needs it. A host without unprivileged network namespaces runs a `mitm` VM on the user-mode network
without the proxy, the reason recorded in `run/mitmweb.json` as for a missing mitmweb. `link = "lan"`
stays Linux-only (a macvlan in a namespace), `link = "off"` needs neither.

```
QEMU (virtio-net) ── -netdev stream, unix: SOCK_DIR/net.sock
 └─ beanjar-slirp: the guest's frames judged, then libslirp (10.0.2.0/24, sockets of the host's)
     ├─ 10.0.2.254:53/udp ── framed ── lg_mock.py --unix (dns-udp.sock)
     ├─ 10.0.2.254:53, 80, 443/tcp ── lg_mock.py's dns.sock, http.sock, https.sock (libslirp's guest forwards)
     ├─ 10.0.2.254:PORT/tcp ── SOCK_DIR/guest-services/PORT.sock, when it exists
     └─ VM_ADDRESS:PORT (or LISTEN_ADDRESS) ── the guest's forwarded ports (libslirp's host forwards)
```

- **Process.** `beanjar.network.usernet.run` (the launcher's `wrap = "usernet"`) makes the socket
  directory (`NETNS_SOCK_DIR`, else a new one in `TMPDIR`), starts `lg_mock.py --unix` when LG's
  services are mocked and `beanjar-slirp`, waits for each one's `ready`, then runs QEMU with the
  stream netdev, and stops the helpers when QEMU exits. `beanjar-slirp` is single-threaded C on
  poll(2), POSIX and libslirp only (Debian's `libslirp0`, Homebrew's `libslirp`); it ends when QEMU's
  connection closes. It holds no privilege, opens no namespace and needs no `unshare`, `ip` or
  slirp4netns.
- **Addresses.** libslirp's own: the guest `10.0.2.15` by its DHCP, the router `10.0.2.2`, slirp's
  DNS `10.0.2.3`. No IPv6, twice over: libslirp runs with `in6_enabled` off, and the helper passes
  it only ARP and IPv4 frames, so no IPv6 packet reaches it and none gets around the IPv4 rules. The service address
  `10.0.2.254` is the helper's: it answers ARP for it and passes TCP to it to the sockets above.
  With LG's services mocked the guest's resolver is `10.0.2.254`, as in the namespace: libslirp's
  DHCP hands out its `vnameserver`, which must stay `10.0.2.3` (libslirp refuses a guest forward at
  its vnameserver), so the helper sets the DNS option of its offers and acks to `10.0.2.254` on the
  way to the guest. The lease, the router and the resolver are what `tvsuite.judge_network` expects
  of the namespace's.
- **The rules, without nftables or policy routing.** Every IPv4 packet of the guest is judged
  before libslirp sees it (`judge` in `slirp.c`), from the same lists the namespace's rules are made
  of (`netns.block_nets`, `lg_hosts.refused_addresses`, `--refuse`): `127.0.0.0/8` and `0.0.0.0/8`
  always (libslirp's `disable_host_loopback` covers only `10.0.2.2`: a guest addressing
  `127.0.0.1` itself would reach it); without LAN access the LAN's ranges and every address of the
  host (getifaddrs, read again at most once a second); with it, the addresses of the host's loopback
  interfaces only. With LG's services mocked, LG's literal addresses and the guest's DNS (UDP and TCP
  53, TCP 853) to any address but `10.0.2.254`. Inside `10.0.2.0/24`: `10.0.2.2` only for DHCP,
  ping and the guest's side of the forwarded connections (a TCP segment that is not a new
  connection; libslirp refuses a connection the guest opens there anyway), `10.0.2.3` only on port
  53 and only when it is the guest's resolver (`real`), `10.0.2.254` only from the lease's own
  `10.0.2.15` and only on its service ports, nothing else (libslirp would try any other address of
  it, a guest forward's included, on the host's real network). Multicast is dropped without an
  answer where it is refused (no ICMP error about a multicast packet). A refused
  packet is answered with ICMP "administratively prohibited" from `10.0.2.2`, so a connection fails
  at once with "No route to host", as the namespace's `prohibit`; a service port with nothing behind
  it with "port unreachable" (connection refused). Each refused destination is logged once a minute
  (`netns-slirp.log`). The judgement is per packet, so a rule that changes (a host address added)
  holds for connections already open, as the namespace's rules do.
- **LG's services.** `lg_mock.py --unix DIR` is the same resolver and the same answers on Unix
  sockets instead of ports of `10.0.2.254`: a name of a refused class NXDOMAIN, the online check and
  the answered classes resolved to `10.0.2.254`, the rest forwarded to the host's own resolver (the
  first `nameserver` of `/etc/resolv.conf`, as libslirp's DNS does on Linux); HTTP and HTTPS by
  `Host` and SNI with the library's CA. The guest's UDP queries reach it through the helper, each
  after its 2-byte length as over TCP (`dns-udp.sock`, forwarded upstream over UDP), and its TCP
  connections to ports 53, 80 and 443 through libslirp's guest forwards (`slirp_add_unix`: one
  new Unix connection per guest connection). An answer too long for one frame goes back truncated
  (TC), and the guest asks again over TCP. Telemetry refused, SDP answered and content hosts refused
  by name and by address, as in the namespace, whatever the mode.
- **Forwards.** The forwarded ports (`layermeta.forwards`, the VM's `forward=`) are libslirp's host
  forwards, bound by the helper on `LISTEN_ADDRESS` (by default `VM_ADDRESS`) as QEMU's `hostfwd`
  was: no relay. A connection from the host's loopback reaches the guest from `10.0.2.2`. A port
  that cannot be bound stops the start with its reason.
- **A service for one guest alone.** In the namespace it listens on `10.0.2.254` inside it; here it
  listens on `SOCK_DIR/guest-services/PORT.sock`, and the guest reaches it at `10.0.2.254:PORT`
  (the helper joins it on the guest's first connection after the socket appears, and drops it when
  the socket is gone). `vm-launcher guest-service` runs a command with `BEANJAR_GUEST_SERVICES`
  naming that directory and `BEANJAR_GUEST_SLIRP_PID` the helper's pid (from `RUN_DIR/usernet.json`,
  written while the VM runs). The server sees a Unix connection, not an address. The socket
  directory is the owner's alone (0700), the helper passes on only the lease's `10.0.2.15`, and
  `http-token.py` logs a request as the guest's `10.0.2.15` only when the peer's credentials name
  that pid (`SO_PEERCRED` on Linux, `LOCAL_PEERPID` on macOS), else `unverified`, so the TV suite's
  `http` check still proves the request came from this VM's guest.
- **Discovery.** None, as with `nat` in the namespace: SSDP and mDNS are carried only for `lan`.
- **What differs from the namespace.** No mitmweb (`mode = "direct"`), ICMP refusals come from
  `10.0.2.2` rather than `10.0.2.254`, the forwarded ports' connections from `10.0.2.2`, and a
  guest service sees the helper as its peer, not the guest's address. As in the namespace, `10.0.2.3:53` with `real` reaches the
  host's resolver whatever its address, a loopback one (`127.0.0.53`) included, on port 53 only.
- **Other hosts.** The helper is POSIX and libslirp; macOS's build and a Windows one (whose
  `AF_UNIX` is stream only, which is all the helper uses) are still to be done, and so is binding
  `VM_ADDRESS` where the loopback has `127.0.0.1` only (macOS).

## WiFi

Every webOS release (`wifi` in `guest/targets/release/afro.toml`, inherited by the later ones) gets a
WiFi radio: init loads the guest kernel's `mac80211_hwsim` with `radios=1` before webOS starts. That
gives `wlan0` (the name `WiFiDevice=wlan0` in the firmware's `/etc/connman/main.conf` expects) and
its P2P device. The firmware's own stack does the rest, unchanged: its `wpa_supplicant -u -s`
(nl80211, built with P2P) takes the interface when connman asks over D-Bus, and connman lists the
`wifi` and `p2p` technologies, powered and not connected. There is no access point, so the scan
list is empty and nothing connects; the wired service stays connected and the default route
stays on `eth0`. connman does not autoscan while the wired service is connected ("Other device is
already connected"). The radio's MAC is mac80211_hwsim's own `02:00:00:00:00:00`.

A set always has this radio, and LG's code assumes it: without it,
`luna://com.palm.wifi/p2p/getstate` fails with "P2P technology unavailable" (errorCode 17), and
webOS 23's `wowplay` asks again every 500 ms, together with three other WiFi calls. Measured on
the Pi, W22O 13.30.56, idle at Home, 60 s: before, 240 "WiFi technology unavailable" and 120 "PNP
technology unavailable" lines and about 110 KB of log a minute; with the radio, none of either and
about 50 KB a minute, and `p2p/getstate` answers `returnValue: true` (`P2P: enabled`,
`listenState: disabled`). The settings show "Wired Connection (Ethernet): Connected to Internet"
and "Wi-Fi Connection: Not Connected".

Not under qemu-user (`USERLAND=qemu-user`, which the x86-64 guest kernel uses): its qemu-arm
refuses generic netlink sockets, so wpa_supplicant's nl80211 driver cannot start ("nl80211:
Failed to connect to generic netlink"), and the radio would only turn "P2P technology unavailable"
into "WiFi switched off" at the same rate. boot.conf has no `WIFI_RADIOS` there.

## LG services

`lg_services` (`vm.toml`'s `network.lg_services`, `NET_LG_SERVICES`) is `mock`, the default, or
`real`, one or the other for the whole VM. `link = "lan"` with `mode = "direct"` refuses `mock`
(validation and start): see [`lan` with `direct`](#lan-with-direct). `real` is the network as described elsewhere on this
page, with nothing done about LG: a VM with a real model key behaves as a set does, and the CA is
there for inspection only. `mock` keeps the guest from LG's telemetry and cloud services and
answers LG's online check, LG's SDP server and LG's other web hosts itself, in `mitm` and
`direct` alike, and whether mitmweb runs, is missing or has failed: nothing goes to LG. The
study behind it is
[docs/research/lg-services-block-or-mock.md](../../research/lg-services-block-or-mock.md).

The host classes are one table, `host/helpers/network/lg_hosts.py`: per class its DNS name
patterns, any literal addresses, and what `mock` does (`refuse`, `online`, `answer` or `reach`;
no class is reached at present), each with
a comment naming its row of the study: refused are the telemetry, ads, ACR, ThinQ, push,
billing, firmware update and remote diagnostics hosts, and the rest of LG's domains (Home
content, the store, LG Account: pages and content are not faked, so the stock store shows its own
"check network connection" screen, error -105, naming the host); answered are SDP and sdx's
smartConfig hosts (what boot needs). All of them count as LG's for the TLS rule below.

Enforcement is below mitmweb, in the inner namespace, beside the loopback and LAN rules:

- **Names.** `host/helpers/network/lg_mock.py` runs in the inner namespace on the TAP's own
  address, `10.0.2.254` (`netns.MOCK_DNS`), which the namespace's DHCP server hands out as the
  guest's name server instead of slirp4netns's `10.0.2.3`. On UDP and TCP port 53 it answers
  NXDOMAIN for every name of a refused class, whatever the record type; resolves
  `lgtvonline.lge.com` and every name of an answered class to itself (an A record, no AAAA);
  and forwards every other query unchanged to `10.0.2.3`, from
  `10.0.2.254`, returning slirp's answer as it is (SERVFAIL if none comes in two tries of 4 s).
  The guest's queries to that address are the local table's (pref 0), so no mode sends them
  anywhere else. In `mitm` two more interception rules (pref 100, `from 10.0.2.254/32 ipproto
  udp|tcp dport 53`) route the resolver's own upstream queries into mitmweb, so the inspector
  still lists every lookup that leaves, now from `10.0.2.254`; refused and answered names never
  appear there. `netns-lgmock.log` in the VM's logs records each refused or answered name (once
  a minute at most). A start whose resolver does not come up stops.
- **Around the resolver.** Rules at pref 90 refuse the guest's UDP and TCP port 53 and TCP 853
  (DNS over TLS) to any other address (`iif tap0`, so the resolver's own upstream is not
  matched): a resolver compiled into a program, slirp's `10.0.2.3` or `8.8.8.8`, gets no answer.
  DNS over HTTPS is not covered.
- **Literal addresses.** The table's addresses get `prohibit` rules at pref 90 with no `iif`,
  like the loopback ones: the guest's connection fails at once with "No route to host" (ICMP
  administratively prohibited, not a timeout), in `mitm` before mitmweb sees it, and mitmweb's
  own upstream connections are refused too.
- **The online check.** `lg_mock.py` serves port 80 on `10.0.2.254` with LG's own answer to
  `GET http://lgtvonline.lge.com/` (fetched from LG's server): `200 OK`, `Content-Type: text/html`,
  `Server: Apache`, `Accept-Ranges: bytes`, `X-ConnMan-Status: online` and its 347-byte "LDAS
  Service html Test" page, without the `Date`, `Last-Modified` and `ETag` that vary between LG's
  servers, and closing the connection (`lg_mock.ONLINE_RESPONSE`). connman's online check
  (`Ipv4StatusUrl` in `/etc/connman/main.conf` on every release) needs a 200; from W18R on a
  successful lookup alone counts as online (`TakeDnsIpResolutionAsOnline`), which the answer
  gives too. The answer is in the namespace rather than in mitmweb so that `direct`, and `mitm`
  without a working mitmweb, are online the same way. A request on port 80 whose `Host` is an
  answered name gets that name's answer instead (below).
- **SDP and LG's web hosts.** `host/helpers/network/lg_sdp.py`, inside `lg_mock.py`, serves HTTPS
  on port 443 of `10.0.2.254` (and HTTP on 80 by `Host`) and forwards nothing. Its certificate
  for each name the client asks for (SNI) is issued by the library's interception CA
  (`NETSTUB_CA`, `tlsca.leaf`: the system's `openssl ca`, RSA 2048, SHA-256, valid 2000 to 2049
  as the CA), minted on first use into `lgmock-certs/` in the socket directory with one leaf key;
  a client without SNI gets one certificate for every answered domain and its `*.` names. TLS 1.0
  and its ciphers are allowed for the old clients. The guest trusts that CA wherever it is mocked:
  `qemu.py` puts `netstub-ca.pem` in the per-VM layer in `direct` too, and the initramfs adds it to
  `ca-certificates.crt`, `sdp-ca.pem` and NSS as in `mitm`. Clients with their own roots (Node)
  fail the handshake (`tls-failed` in `netns-lgmock.log`); nothing reaches LG either way.

  The answers are data, `host/helpers/network/lg_answers.py`: an ordered list of routes, each a
  host class, methods and a path pattern, with a status, a JSON body and headers. `${now_ms}`,
  `${country}`, `${country3}` and `${ric}` are filled in per request (the country from the TV's
  `X-Device-Country` where the table has it, else the VM's `country` setting, which the launcher
  passes as `lg_mock.py --country`, as LG's server answers from the TV's address, else the host's
  prefix, else US). Every 2xx answer carries `X-Server-Time`
  (Unix milliseconds, the host's clock), from which sdx sets the TV's clock (`clock/setTime`,
  source `sdp`). The shapes are the firmware clients' (sdx, uploadd, pmlogd, firstuse; WT1H, W19P,
  W21A, W22O number1, W24P and queue read statically, and LG's own mock data in W22O's rootfs):

  A TV whose smart service country is still its group's "Others" row of sdx's table (`US7`,
  `EU7`, ...: FirstUse has not stored its country yet) gets no answer: its SDP host
  (`us7.nextlgsdp.com`) does not resolve (SERVFAIL) and a request naming such a country in
  `X-Device-Country` is closed unanswered, both logged as `withheld`. A set has no network until
  FirstUse has stored the country; sdx, answered earlier, takes the real country for a change and
  raises LG's restart prompt (`lg_sdp.first_use_pending`, [country
  setting](../../research/country-setting.md)). With `lg_services = "real"` nothing is withheld.

  The routes and their JSON bodies are in `lg_answers.py` (its docstring says how a route is
  matched). A request no route matches gets a 404 JSON that echoes the request, logged
  as `unknown`: JSON because firmware parsers expect it (iconnectivity trims a reply back to its
  last `}` and spins on one without).

  The `services` answer has every `loggingStatus` switch `off` and the whitelist not updated, so
  uploadd schedules no upload ("no server-side consent"), and a `serverDomain` of version 0, never
  newer than the firmware's own, so no domain list is fetched. Country detection (`country`) is
  answered with the TV's own country and ric (sdx needs the ric for its smartConfig host), so the
  TV keeps the country it was set up with; v5.1's is not answered. `initservices` names a
  `smartConfigVer`, which makes sdx fetch the mock's smartConfig once per version
  ([voice path](../../research/voice-recognition-path.md#what-makes-sdx-fetch-the-configuration-2026-12-12)).
  Each request is logged as `answered
  METHOD URL STATUS (route)` or `unknown ...`, its query reduced to the parameter names; no header
  or body is logged.
- **TLS.** In `mitm` the addon (`mitm_addon.Capture`) passes no host of the table through
  undecrypted: when the guest rejects the proxy's certificate for an LG name (SNI), or the
  upstream TLS fails, the connection fails as before but no `ignore_hosts` bypass is added, so
  later connections fail too instead of reaching LG unread (`tls-refused` in `netstub.log`).
  Other hosts keep the automatic pass-through. mitmweb's sandbox binds `lg_hosts.py` read-only
  beside the addon, and `NET_LG_SERVICES` is in its environment.

The checks are `tests/integration/network/test_netns.py` (`test_reach_lg_services`: the resolver, the
bypass refusal, the literal address, the online check and an SDP answer over HTTPS, in both modes,
and that `real` has none of them) and `tests/unit/launch/test_lg_sdp.py` (the certificates, the
answers per SDP layout and the fallback). `tests/unit/launch/test_lg_hosts_seen.py` asserts that every
LG-owned host name found in six firmwares (`data/lg-hosts-seen.txt`, made by
`host/tools/research/network/lg-host-scan.py`) is in a class. Dated measurements against real firmware are in
[the study](../../research/lg-services-block-or-mock.md#measurements-in-the-guest-2026-11-21).

## The proxy's start

mitmweb is the user's own mitmproxy, 12.0.1 or newer (`host/core/beanjar/network/mitmtool.py`:
`NETNS_MITMWEB`, else `mitmweb` on `PATH`, else `~/.local/bin/mitmweb`, pipx's default; the version
from the package metadata beside it, else `mitmweb --version`, once per start). It runs as
`mitmweb --mode tun:mitm0` with `connection_strategy=eager` and `mitm_addon.py`, and makes the TUN
device `mitm0` itself in the inner namespace. Once it is ready the policy rules `iif tap0 ipproto
tcp` and `iif tap0 ipproto udp` look up a table whose one route is `default dev mitm0`: all of the
guest's TCP and UDP, every port, DNS included, and nothing else (ICMP goes to slirp). mitmweb's own
upstream connections do not arrive on the TAP and leave by the main table. What the start found
(version, path, and the problem when it cannot serve) is written to `run/mitmweb.json`, which
`beanjar mitm show` and the manager read.

Whoever reaches mitmweb's API with the password (or a script on its origin) can set any option
and run any command: `PUT /options` is `options.update(**body)` and `POST /commands/NAME` calls any
command. Two layers keep that from reaching the user's files. mitmweb runs under bubblewrap
(`netns.mitmweb_sandbox`): a mount namespace with `/usr` and `/etc` read-only, its installation
(the pipx venv) and interpreter read-only, `mitm_addon.py` and the password file read-only, and
only its confdir (the library's CA), `mitmweb.d/` in the socket directory (the ready file) and
`NETSTUB_LOG` writable; private `/proc` (its own pid namespace), `/dev` (with `/dev/net/tun`) and
`/tmp`; a cleared environment. It keeps `CAP_NET_ADMIN` of the inner namespace for its TUN device
and makes no user or network namespace of its own, so tun mode works as before. Not `$HOME`, not
the VM's shares (the guest writes `out`), not the run directory. Without `bwrap` the inspector is
off (`mitmtool.check`). Then `mitm_addon.Freeze`, at mitmweb's `running`, freezes the options that
load code or files, open listeners or set the password (`FROZEN` in `mitm_addon.py`) and refuses the
commands that take a path or start a program. It subscribes to the
options, whose subscribers run before any addon's `configure`, so a refused `scripts` is never
loaded; the update is rolled back whole and the API answers 400. It is a deny-list over an
allow-list: every option of mitmproxy 12.3.1 was reviewed (`REVIEWED`), the rest of them stay
settable because mitmweb's Options menu offers them all, and an option a newer mitmproxy adds is
frozen until it is reviewed (logged at start; `test_every_option_reviewed` fails until then).

mitmweb starts beside QEMU, not before it: the launcher does not wait for it to be ready. Until it
is (its addon's ready file, its web port and `mitm0` all there), the guest's TCP and UDP are held
by policy rules of the inner namespace that drop them (`blackhole`, `netns._hold`), and once it is
the route and interception rules are added and then the hold removed (`netns._wait_guest`). A connection the guest opens meanwhile is not refused and
not reset: its SYN is dropped, TCP sends it again (after 1 s, 3 s, 7 s, ...), and a retransmission
after mitmweb is up is accepted by it. Letting such a connection go directly instead would get it
reset when interception starts, since its later packets would then be delivered to a mitmweb that
has no such connection. A mitmweb that exits, or is not ready within 60 s (`PROXY_WAIT`), has
the hold removed and the guest's traffic goes directly, as with no inspector; so does a start with
no mitmweb or one older than 12.0.1, whose reason is printed and recorded.

`tests/integration/network/test_netns_failopen.py` (mode `late`) shows a connection opened during the
hold completing once the TUN device is there. On an RK3399 board mitmweb took about 10 s to listen;
the guest's network is up some 30 s after QEMU starts, so in practice nothing is held, and the start
no longer waits those 10 s.

## `lan` with `mitm`

`netns.py`'s `lan()` puts the whole `nat`+`mitm` arrangement one namespace further in:

```
host ── VM_ADDRESS relay (127.0.1.N: service ports, inspector)
 └─ LAN namespace (unshare -rnm)   lan0: macvlan on lan_parent, the VM's MAC, the lease
     ├─ busybox udhcpc (lan_dhcp.py), released at stop; or the static address
     ├─ relay: the service ports, the inspector and VNC (5900) on 0.0.0.0, the LAN address
     ├─ slirp4netns ── the inner namespace's up0 (10.0.2.0/24)
     └─ inner namespace (unshare -rn): tap0, proxy ARP, mitmweb, the guest's DHCP, QEMU
```

- **The helper.** `beanjar-lan-helper macvlan PARENT MAC PID` (`host/helpers/network/lan-helper.c`),
  installed with the file capability `cap_net_admin=ep` by the package's postinst, is the only
  privileged step. It refuses anything but a physical, wired Ethernet `PARENT` (not wireless, a
  bridge, bond or virtual interface), a unicast MAC and a PID of the calling user in another network
  namespace, then runs `ip link add link PARENT name lan0 address MAC netns PID type macvlan mode
  bridge` with that one capability and an empty environment. lan0 is made inside the LAN namespace
  in one step and never exists on the host side. In a checkout the helper is
  `build/network/beanjar-lan-helper` and needs the same `setcap` to work. Any local user who can run
  the installed helper can put a macvlan with a MAC of their choosing on a wired interface of the
  host into a namespace of their own; that is the boundary of this design.
- **DHCP.** Debian's `busybox udhcpc` in the foreground on lan0, with
  `host/helpers/network/lan_dhcp.py` as its event script, which configures lan0 and writes the
  lease. It runs rootless, as root of the LAN namespace's user namespace, and releases the lease
  (`-R`) when the VM stops. A static `address` is `A.B.C.D/NN,GATEWAY`, and the gateway is then the
  DNS server too. The LAN namespace's own `/etc/resolv.conf` is a bind mount of the lease's DNS, in
  its mount namespace only, which is what slirp4netns's resolver (the guest's 10.0.2.3) forwards to.
- **What the LAN sees.** One host at the lease's address with the VM's MAC: the guest's traffic, and
  mitmweb's upstream connections, leave through slirp4netns from that address. The TV-service ports
  (`layermeta.forwards`, with the VM's own `forward=` ports) are served there by a relay in the LAN namespace; `listen` does not apply.
  The same relay serves the inspector there, at `NETSTUB_WEB_PORT` (18083), behind the same
  password. The host itself cannot reach its own macvlan children, so the host-side relay keeps the
  same ports on `VM_ADDRESS`, and the inspector on `NETSTUB_WEB_HOST` (by default `VM_ADDRESS`).
  VNC (`beanjar vnc start`, on demand) is there too, at 5900: the relay joins it to `vnc.sock` in the
  socket directory, on which beanjar-vnc listens beside `VM_ADDRESS` ([vnc](vnc.md)). Dedicated
  discovery helpers carry IPv4 SSDP and mDNS between the guest and the LAN, and open on the LAN
  address the ports the guest advertises there; this is protocol forwarding, not a general Ethernet
  broadcast bridge. A port an app opens without advertising it, and that no `forward` names, stays
  out of the LAN's reach.
- **The guest's own address.** The inner namespace's DHCP hands the guest the lease's own address
  and prefix, with the LAN's router as its router (`netns.guest_network`; without a router in the
  lease, the prefix's first other host), and routes that address to `tap0` in place of `10.0.2.15`.
  So the guest's interface, connman and every app report the address LAN clients reach it at (cast
  receivers' QR codes, DLNA URLs), and the discovery helpers' rewriting of the guest's address has
  nothing to rewrite. Everything the guest takes as on-link, its router included, is answered on
  `tap0` by the namespace's proxy ARP and routed as before: TCP and UDP into mitmweb, ICMP to
  slirp4netns, which answers a source outside its 10.0.2.0/24 as one inside it (libslirp 4.8).
  The mock resolver and the namespace's services stay at `10.0.2.254`, now off the guest's network
  and reached through its router; the block and interception rules match `iif tap0`, not the
  guest's address. A LAN address that is one of the guest network's own (`10.0.2.2`, `.3`, `.100`,
  `.254`) is refused at the start.
- **Hostname.** The DHCP request carries the VM's name as its hostname (option 12, `NET_LAN_HOSTNAME`),
  so a router that registers DHCP hostnames gives the VM a name in the LAN's own domain. The name is
  made a DNS label (`VM.lan_hostname` in `host/core/beanjar/vm/library.py`); two names that map to one label collide at
  the router. A renamed VM sends its new name from its next start. The checkout's own VM
  (`host/scripts/vm-launcher`) sends none.
- **Status.** The lease is in `run/lan.json` while the VM runs, and `beanjar show` reads it (`lan_address`,
  `inspector.url` for the LAN, `inspector.local_url` for the host itself, `vnc.url`, `vnc.local_url`).
  The host's browser cannot reach its own macvlan child, so the GUI's Open in Browser uses the local URL
  and Copy URL the LAN one.
- **Cleanup.** A stop releases the lease and deletes lan0. lan0 also belongs to the LAN namespace,
  and every process there is started with `PR_SET_PDEATHSIG`, so a killed wrapper takes the
  namespace, and lan0, with it. The kernel may keep such a namespace, and with it lan0 and the
  VM's MAC on the parent, until its last TCP sockets are torn down: measured on the Pi, about four
  minutes after a stop that left the deletion to the namespace. A macvlan cannot come up while
  another on the parent has its MAC, so a start waits up to a minute for that, then says why.
  `tests/integration/network/test_netns_lan.py` checks a stop and a kill, with a veth pair as the LAN.

## `lan` with `direct`

The guest's own NIC on the LAN, as a TV plugged into it, with nothing of Beanjar's in its traffic:

```
host ── (nothing of the VM: no relay, no address; beanjar-vnc on VM_ADDRESS as always)
 └─ LAN namespace (unshare -rnm), no address but lo
     lan0: macvlan on lan_parent, the VM's MAC ── tc ── tap0 ── QEMU (virtio-net, the same MAC)
```

- **The wire.** `netns.lan()` sees `NET_MODE=direct` once lan0 is up (the same helper call, the same
  wait for the VM's MAC as `mitm`) and runs `_lan_direct` instead of the DHCP client, slirp4netns,
  the inner namespace and the relays: it makes `tap0`, turns `allmulticast` on for lan0 (a macvlan
  passes only the multicast groups on its own list, and the guest's IGMP joins never reach it, so
  without it mDNS and SSDP would not arrive), disables IPv6 on lan0 before it comes up (the
  namespace must not send its own link-local, router or neighbour solicitations with the guest's
  MAC) and joins the two with tc (`netns.join_commands`): a `clsact` qdisc on each and a `matchall`
  filter on each one's ingress whose `mirred egress redirect` sends every frame on to the other.
  The redirect happens at ingress, before the namespace's IP stack, so no address, route or policy
  rule of that namespace ever applies to the guest's frames. QEMU runs in the LAN namespace with
  the same `tap` netdev as every other mode, the guest's NIC already having the VM's MAC (`MAC` or
  the board's), which is lan0's.
- **Why not macvtap.** A macvtap's character device, `/dev/tapN`, is made by the kernel owned by
  the host's root, mode 0600, whatever namespace the interface is in: measured on WSL2 (kernel
  6.18), a macvtap made in a rootless namespace showed as `crw------- 65534 65534` there and opening
  it was refused. Handing QEMU its descriptor would need a helper with `CAP_DAC_OVERRIDE` or a udev
  rule, a new privilege on the host. The macvlan and tc do the same job with the privilege `mitm`
  already has: `beanjar-lan-helper macvlan`, unchanged. tc needs only `CAP_NET_ADMIN` of the
  namespace (it works rootless) and the kernel's `sch_ingress` (clsact), `cls_matchall` and
  `act_mirred` (modules in the WSL2 kernel, loaded on first use from the rootless namespace); a
  start without them stops with that reason.
- **The guest's address.** The guest asks the LAN's DHCP server itself, with its own MAC and
  whatever hostname its firmware sends (Beanjar's `NET_LAN_HOSTNAME` does not apply), and takes whatever DNS that server gives; a static address is set on the
  TV, not in `vm.toml` (`address` is refused). `netns.LeaseWatch` reads the frames on tap0 (a
  packet socket, which sees both directions before the redirect) for the server's DHCPACK to the
  guest's MAC (`netns.guest_lease`) and writes `RUN_DIR/lan.json` with `source = "guest"`, so
  `beanjar show` (`lan_address`), `list` and the GUI show it. It only reads. A guest with a static
  address has no `lan.json`.
- **What reaches it.** Every port of the guest, at its own LAN address, from any host of the LAN:
  nothing is forwarded or relayed, so `forward` is refused and the layers' ports are not on
  `VM_ADDRESS` (`VM.listeners()` is empty, and no start conflicts with another over them). This
  host is the exception: a macvlan's parent never reaches its children, so neither the host's
  tools nor its browser reach the guest. `beanjar ares-TOOL -d NAME` on the VM's own host says so;
  from another machine `beanjar ares-TOOL -d HOST/NAME` asks that host for the guest's LAN address
  (`_ares`'s `lan`, from `lan.json`) and connects there itself, without a forward through the
  host, root on the guest's port 22. VNC (beanjar-vnc) does not use the guest's network and stays
  on `VM_ADDRESS`; `--listen` may open it as with `nat`.
- **What it reaches.** The LAN and through its router the internet, as any device there. The
  host's loopback, never: it is in another namespace and the guest's frames enter no IP stack of
  the host's. The host's address on `lan_parent` is unreachable too (the same parent rule, the
  other way round). The host's other addresses (a Wi-Fi address on the same LAN, a VPN, `docker0`)
  are reached only as the LAN routes to them, exactly as from another device of the LAN: a service
  the host opens to the LAN is open to the guest. That is the point of the mode; `nat` without
  `lan_access` is the one that keeps the guest away from the LAN.
- **LG's services.** `mock` cannot hold here, and the setting refuses it (`vm.settings.validate`,
  `qemu.plan` and `Library.start`: "needs lg_services=real"). Every means `mock` has sits in the
  inner namespace's IP stack: the resolver at `10.0.2.254` handed out by the namespace's own DHCP
  server, the pref 90 `prohibit` rules for LG's literal addresses and for other resolvers, and the
  SDP answers on `10.0.2.254:443`. In this mode the guest's DHCP, DNS and connections are the LAN's,
  and its frames are redirected before any IP stack of ours sees them (the LAN namespace has no
  address; `tests/integration/network/netns_lan_cases.py`, `LanDirect`, checks it has none and
  that the guest's lease and connections are the LAN server's). Refusing names and addresses there
  would mean steering the guest's DNS and LG's addresses out of the wire into a stack of ours
  (tc rewriting of MAC and IP addresses): interception again, which this mode is defined
  without. Partial enforcement (dropping LG's literal addresses with tc, say) would leave names
  through and call it mock. So `lan` + `direct` is `real` only, stated, and `lan` + `mitm` is the
  LAN mode that keeps the mock.
- **Cleanup.** As `mitm`'s: a stop deletes lan0 and `lan.json`; every process of the namespace dies
  with its parent; the next start waits for the MAC.

`tests/integration/network/netns_lan_cases.py` (`LanDirect`) runs this mode end to end with a veth pair
as the LAN; `tests/unit/launch/test_netns_lan_direct.py` covers the tc commands and the ACK reading.

## Ownership and interception

`host/core/beanjar/network/netns.py` owns the namespace and networking helpers. The `mitm` path
uses routing rather than netfilter, and mitmweb's own tun mode rather than any mitmproxy
internals. The proxy's inspector is available at the configured
host port (normally the VM's address, `127.0.1.<slot>:18083`, and with `link = "lan"` the VM's LAN
address too), behind a password made for each
start (or `BEANJAR_MITM_PASSWORD`), which the VM's owner-only `run/mitmweb.password` holds and the
manager shows ([inspect emulator traffic](../../user/inspect-emulator-traffic.md#the-password)).
`mode = "direct"` runs the same namespace without the proxy: no mitmweb, no inspector relay, no
password, no CA in the guest.
`link = "off"` is the topology used when a run must have no guest network egress.

`mode = "mitm"` requests best-effort outbound capture. A missing proxy or failed
proxy startup leaves the routed guest network usable without interception. The
ingress interception rules are installed only after proxy readiness; if that
process exits, the rules are removed while the guest continues running. Existing
connections may fail and require a client retry. Beanjar does not install the
optional proxy; the user does (`pipx install mitmproxy`).

TLS handshake failures also allow later connections to the same endpoint through
undecrypted, except to LG's hosts with `lg_services = "mock"` ([LG services](#lg-services)).
The failed connection is not replayed. These automatic bypasses are
bounded and preserve manual `ignore_hosts` rules. The inspector distinguishes
decrypted HTTP flows from passthrough TCP flows; it cannot capture traffic while
the proxy is unavailable.

## Discovery on LAN with MITM

`discovery.py` runs one helper beside `lan0` and one beside the guest TAP, exchanging framed messages
and fixed-guest service tunnels over a private Unix socket. Their lifetime is the VM's, independently
of mitmweb; the system `python3-dnspython` package supplies the DNS codec without the optional proxy.
This is protocol forwarding of SSDP and mDNS, in both directions, not a general broadcast bridge.

Reasons the code is the way it is:
- Only verified guest advertisements and actual guest descriptions admit dynamic TCP/UDP listeners,
  each ready before its advertisement is published, and every backend is the fixed guest address:
  the guest cannot make the helper open arbitrary ports. SSDP LOCATION and HTTP endpoint references
  are translated to the LAN address. All the listener, client, session, packet and body counts are
  bounded.
- Reflection is prevented by multicast loopback controls, source checks and a bounded transmission
  cache.
- A registered SSDP description is treated as bounded text even without a MIME type: queue's Gramlink
  XML omits `Content-Type` and carries a plain `X_LGLINK-LOCATION` address. Other untyped binary
  resources stream unchanged, and HEAD responses keep their empty body.
- Guest AAAA records are omitted, because this topology does not forward IPv6 services; guest A
  records become the LAN IPv4 address. Actual SRV TTLs govern listeners, and a goodbye retires a
  port only after its other SSDP/mDNS references end (`discovery_dns.py`).

The live verification against real LAN clients is in
[network proxy](../../research/network-proxy.md#lan-discovery-verification-on-the-pi).

## Host addresses and ports

Every VM has a slot N, and every host port of it is on its own loopback address, `127.0.1.N`
(Linux routes all of `127.0.0.0/8` to the loopback), at the TV's stock numbers. Several VMs run
side by side this way, and each is reached as a TV of its own, ares included, without port
arithmetic.

The layers' ports are the `forwards` of the selected layers' `layer.toml`
([layer metadata](firmware-targets.md#layer-metadata-layertoml)).

| Port on `127.0.1.N` | Guest | What | Override |
|---|---|---|---|
| 3000 | 3000 | SSAP, the second-screen API over WebSocket (`webos` layer: every webOS VM). The stock xinetd takes it from localhost only on most releases (`only_from = 127.0.0.1`; W21P has none), so a forwarded connection is closed there, as on a TV | `listen` (the address) |
| 3001 | 3001 | The same over TLS, open to every client: the second-screen clients' port. The certificate is the VM's own | `listen` (the address) |
| 6622 | 22 | Root SSH (`rootssh` layer, or Homebrew Channel's with `hbchannel`, whose `layer.toml` conflicts with `rootssh`); 22 is privileged on the host | `SSH_PORT` (the number); `listen` (the address) |
| 9922 | 9922 | Developer mode's jailed SSH, `prisoner` (`devmode` layer) | `listen` (the address) |
| 9991 | 9991 | Developer mode's key server, `ares-novacom --getkey` | `listen` (the address) |
| 18083 | (inside the namespace) | The `mitm` inspector (mitmweb), with a password (`run/mitmweb.password`) wherever it listens; with `link = "lan"` also on the LAN address | `NETSTUB_WEB_HOST`, `NETSTUB_WEB_PORT`, `BEANJAR_MITM_PASSWORD` |
| 5900 | none | The TV picture over VNC, [beanjar-vnc](vnc.md) (`beanjar vnc start NAME`), on the host, always with the VM's password (`identity/vnc.password`, `beanjar vnc password show NAME`); with `link = "lan"` also on the LAN address; a held port is refused with its holder named | `beanjar vnc start NAME --port N` (with `lan`, this host's listener only); `--listen ADDRESS` (`nat` only); `beanjar vnc password set NAME` |

Homebrew Channel's telnet (guest port 23, unauthenticated root) has no host port: it stays inside
the guest.

- **A VM's own ports.** `forward` (`vm.toml`'s `network.forward`, the launcher's `FORWARD`)
  adds guest TCP ports of the VM's choosing, an app's server under test, to the same list:
  `beanjar config set NAME forward=8080,3000`. `layermeta.forwards` appends them after the
  layers' (as layer `forward`), so they take every path the TV-service ports take: `direct`'s
  `hostfwd`, `mitm`'s `NETNS_FWD` and both relays, on `listen` with `nat` and on the LAN address as
  well as `VM_ADDRESS` with `lan`; `capacity.listen_conflict` checks them at a start like the others,
  `lan` VMs' too (on `VM_ADDRESS`, the host side of their relay). An item is `PORT` or `HOST:GUEST`
  (`8081:80` is guest 80 on host 8081, since the forward path carries both numbers anyway). Refused,
  when set and again at a start (a later change of the layers or `SSH_PORT` included): a host port a
  selected layer has (on webOS, 3000 and 3001 are the webos layer's), 5900 (VNC), 18083 (the
  inspector), one given twice, and one below 1024, which an unprivileged host process cannot bind.
  A guest port a layer forwards may be forwarded again from another host port. Settings change only
  while the VM is off, so a change applies at its next start; `unset forward` removes them all
  (none is the default). The ports carry no password of ours: whatever listens in the guest
  answers whoever reaches the address. On a `lan` VM a discovery listener (DIAL's port, say) on the
  same port as a `forward=` one cannot bind there.

- **Addresses.** `127.0.1` is the default prefix. A library's `config.toml` `addresses`
  (`beanjar library config set addresses=127.0.2`; three octets inside `127.0.0.0/8`, not `127.0.0`) gives its
  VMs, and those of its development libraries, `<prefix>.N` instead, so the VMs of two libraries
  run side by side. It changes only while every VM of the library is off. Everything derives
  the address from it: `keys.address`, the launcher's `ADDRESS_PREFIX` and so `VM_ADDRESS`, the
  forwards, the relay and the inspector, the `known_hosts` pins (rewritten at the VM's next start;
  no alias for the old address is kept), `beanjar show` and its ares profile, `list`, the GUI and
  `vm-launcher config ADDRESS`. The rest of this section says `127.0.1.N` for the default.
- **Slots.** A VM's slot is `network.slot` in its `vm.toml` (`vm.identity.ensure_slot`, `keys.address`),
  from 1 to 254. It is assigned when the VM is made: the lowest slot no VM of its slot domain
  holds, chosen under the domain's lock (`<library>/.slots.lock`) together with the rename that
  publishes the VM, so two VMs made at once never share one. It is kept while the VM exists and
  is not a setting. The slot domain is a library and the development libraries inside it
  (`<library>/development-*`: the checkout's VM and each `INSTANCE`, which regression uses), so a
  checkout VM never shares an address with a manager VM. A VM made before slots gets one once,
  written back, when its library is opened or it is started. A VM folder outside any library is
  alone in its domain (slot 1).
- **Both modes of `nat`.** `qemu.plan` turns `SLOT` (the launcher's variable from `vm.toml`) into
  `VM_ADDRESS`. `direct` forwards with QEMU's `hostfwd=tcp:127.0.1.N:PORT-:GUEST`; `mitm`'s
  host-side relay (`beanjar-relay`, `host/helpers/network/relay.c`) binds the same address and ports and bridges them into the
  namespace, the inspector included unless `NETSTUB_WEB_HOST` names another address. `link = "off"`
  forwards nothing, and a `lan` + `direct` VM's ports are on its own LAN address, not forwarded.
- **Reaching a VM.** Everything that says how to reach a VM uses its address: the launcher's
  notes, `beanjar show`'s `ssh` commands, `beanjar ares-TOOL -d NAME` (the ares tools
  with a device list of the VM alone: `127.0.1.N`, port 9922, user `prisoner`), `beanjar list`, the GUI's
  summary and `host/scripts/vm-launcher config ADDRESS [--dir VM]`. Each VM's `identity/known_hosts`
  pins its host keys as `[127.0.1.N]:6622` and `[127.0.1.N]:9922`, so two VMs' pins never
  overwrite each other.
- **The LAN.** The TV-service ports are one list, `layermeta.forwards` (the `forwards` of the
  selected and always-used layers, then the VM's own `forward=`; a new service port joins there). `vm.toml`'s `network.listen`
  (`link = "nat"` only; `beanjar config set NAME listen=0.0.0.0`, the launcher's `LISTEN_ADDRESS`) moves them all to `0.0.0.0`
  or one of the host's addresses, for ares or a second-screen client on another PC; unset, they
  stay on `127.0.1.N`. They need no password of ours: the SSH servers take keys only, the key
  server's key is encrypted with the guest's passphrase, and SSAP pairs a client only when it is
  accepted on the TV's screen. With one address the `ssh` commands and `known_hosts` use it; with
  `0.0.0.0`, `127.0.1.N` still reaches them from the host. The ports stay the TV's, so
  `Library.start` (`capacity.listen_conflict`) refuses a start whose ports overlap a starting or
  running VM's (the same address, or `0.0.0.0` on either side), naming it, or a listener of the
  host's, naming its holder. The inspector and VNC keep their own addresses and password rules.

The library CA and per-firmware trust-store handling are described in [identity](identity.md).
Host interception alone does not establish that every guest TLS client trusts the CA; legacy
platforms have their own layer and trust-store boundaries. The
[traffic inspection guide](../../user/inspect-emulator-traffic.md) covers normal use and
troubleshooting.

## Identity and validation

MAC, serial and model-key provisioning belong to VM identity, not the network mode. A synthetic
identity is not a valid LG server credential.

Regression with `NET_LINK=off` captures the guest NIC, validates the pcap and checks it for recognized
LG contacts after the VM stops. An empty valid capture is consistent with the link-down
topology. Network capture results do not establish application TLS or authentication success.
