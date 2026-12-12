# Creating and running VMs

Each VM is one TV: its own firmware, settings, state disks and identity, in the library. Make
and run them from the manager window or the CLI; both work on the same library, and the window
follows what the CLI changes. `beanjar --help` and `beanjar COMMAND --help` describe every
command, and the [manager guide](../../host/core/README.md) has the details.

## The manager window

`beanjar-ui` (from a checkout, `python3 -m beanjar_ui.manager`) lists the VMs with their state.
**New VM** makes one from a `.epk` or a directory of extracted paks, with pages for its hardware,
display and audio, network and layers; it is the **+** button. The header bar has one icon button
for the selected VM's next step, its tooltip naming it: **Start** (▶) while it is off (its
dropdown: Start and Connect, Start with Reason…), **Connect** (the display icon) while it runs
(Shut Down… and Unplug… in the dropdown), and **Shut Down…** (the power icon) once the viewer is
open (Disconnect and Unplug…). Beside it is the VM menu (⋮): **Settings…** (only while the VM is
off), Rename, Clone, Wipe, New Identity and Delete. The main menu (☰) has the viewer's reconnect
option and About, and the title's tooltip shows the library's folder. Right-clicking a VM in the
list gives every action at once. Closing the window or a viewer never stops a VM.

Once a host is added (see [Other machines](#other-machines)), the list shows this machine's VMs
first and then one section per host, headed by the host's name. The window asks each host every
10 seconds, and again after an action on one of its VMs, through the same `beanjar` command line
(`list --host`), so a host that does not answer shows a short warning under its name, not an error.
A host's VM can be started (also with a reason or with Connect), shut down or unplugged, renamed,
deleted, **Take Screenshot** (saved in the Pictures folder) and **Connect**ed, which opens the
viewer on this machine; **Settings…** has the few settings `beanjar config set` takes (CPUs,
memory, display, audio, network link and mode, tags). Its Summary shows what `show` gives, without
the tiles, the picture, the traffic inspector, the VNC address and the VM's files, which are of this
machine's VMs only. **New VM** always makes a VM on this machine.

Long lists are narrowed with search and filters, which combine (a VM must pass all of them). **Ctrl+F**,
or just typing into the list, opens a search bar above it; it matches the VM's name, its firmware
and its platform ("webOS 23") without regard to case, and Escape closes and clears it. The funnel
button in the header bar has two choices: the **Machine** (All, This machine, or a host; shown once
a host is added) and the **State** (All, Running for anything that is not off, or Off). A host
whose VMs are all filtered out disappears with its heading, and a host that does not answer keeps
its warning while Machine is All or that host. While anything is filtered, the funnel is blue and a
line under the search says "N of M VMs"; when nothing is left the list says **No VMs Match** with a
**Clear Filters** button. The selected VM stays selected as long as it passes; otherwise the Summary
is empty until it passes again or another VM is picked. The Machine and State choices last as long
as the window is open; the search text is not kept.

The Summary, the first page, starts with four tiles: the VM's state (with QEMU's detail, such as
paused or standby, and "Viewer open"), then, while it runs, its uptime, CPU use and QEMU's memory
on the host (with the GPU's use where the host reports it), the figures its list row shows each
second; while it is off, when it last ran (the last write to its console log), and its CPUs and
memory as set. Beside them is a picture of the TV (`beanjar screenshot NAME - --frame 384x216`),
taken at most every 5 seconds while the VM runs, the Summary is shown, the window is active and no
viewer is open; a portrait model's picture is turned as its viewer turns it. Off, it is the last
picture kept, dimmed, or a TV outline before there is one. Clicking it connects the viewer (or
brings an open one to the front) while the VM runs and starts it while it is off. Under them come
the TV (webOS version, board and firmware version, the firmware's source, "not tested yet" for a
target that has never booted), why it runs, and its layers and tags. A narrower window puts the
tiles in a 2x2 grid; a narrow one puts the picture under them.

A banner at the top names one problem at a time, with one button where there is something to do:
a vm.toml that does not read (Open VM Folder), a QEMU that is paused or has shut the guest down, a
start or stop that failed (Show Output; it stays until the next one succeeds), firmware that is
missing (Settings…), and why the VM cannot start now (the host's memory or `max_running`; the full
reason in its tooltip).

The Hardware, Identity and Network cards follow, each with an **Edit** that opens Settings at its
page (only while the VM is off). Audio and free page reporting appear only when they differ from
the defaults (sound as the display has it, free page reporting off). Network has the VM's host
address (or LAN address) with its forwarded ports and a copy button, the connection mode, where the
service ports listen, and the traffic inspector's retention and body size limit. The Traffic
Inspector card has its status, its URL, Copy URL and Open, and folded under them its password, LAN
details, which mitmproxy it runs (or why it cannot, and how to install it) and the proxy's last lines; while the VM is off it is one line,
"Starts with the VM (MITM)", or, without a usable mitmproxy, "Off: mitmproxy not installed" (or too
old) with the reason and the install command under it. A VNC card of the same shape appears while `beanjar vnc` serves the
VM. "Files and runtime details" opens the VM's folder and its logs, and shows the firmware's
location, the systemd unit, the QEMU and viewer process IDs, and how often the guest restarted.

Keyboard: Ctrl+Return starts, Shift+Ctrl+Return connects, Shift+Ctrl+Delete shuts down,
Alt+Return opens Settings, F2 renames, Delete deletes and Ctrl+N makes a new VM.

## From the CLI

```sh
beanjar create tv1 --firmware /path/to/firmware.epk
beanjar start tv1
beanjar viewer open tv1 --remote
beanjar list --local
beanjar stop tv1
```

- `create` defaults to the firmware model's RAM, 4 CPUs, the `normal` and `gl` layers, the NAT
  network through the traffic inspector, and the D-Bus display with sound. `--mem`, `--smp`,
  `--layers`, `--link`, `--mode`, `--display` and `--audio` change them.
- A firmware whose target has never booted (`tested = false` in its file in
  [`guest/targets/`](../../guest/targets/)) is accepted with a warning, "not tested yet: may not
  boot", when the VM is created and each time it starts; New VM marks it the same way.
- `start` returns at the guest's initramfs shell, and the TV boots on to Home in the background.
  Several VMs run at once as far as the host's memory allows (`beanjar host config set
  max_running=N` caps them).
- `list --local` shows this machine's VMs and their state; `show NAME` one VM's settings, address,
  ports and SSH command.
- `beanjar host status show HOST` (`local`, a registered host, or `--all`) says why a machine is in use and since when: its own reason (`host status set HOST reason=TEXT`) and each running VM's reason with the time it was set
  ([manager README](../../host/core/README.md#why-a-host-is-in-use)).
- `status show NAME` says, while the VM runs, what the TV sends out as audio: the sound output
  and digital mode chosen in its settings, the outputs the emulated hardware has open, the mode
  (PCM, auto, passthrough) and the codec and channel count each output sends, and the streams the
  TV's player plays ([manager README](../../host/core/README.md#what-the-tv-sends-out-as-audio)).
  On an OLED Flex board (`config set NAME model=42LX3QPUA`) it also says what the set's back
  cover lighting shows: the TV's lighting settings and what its LED micom was sent ([manager
  README](../../host/core/README.md#what-the-oled-flexs-lighting-shows)).
- `log show NAME FILE` prints one of the VM's host-side logs, also of a VM on another host
  (`HOST/NAME`): `logs/console.log`, `logs/webos.log`, or while it runs a helper's, such as
  `run/media/media-helper.log`.
- `io soundbar attach NAME [--formats ac3,eac3,dts] [--arc-only]` plugs a sound bar into the TV's
  HDMI ARC input while it runs (boards whose CEC is emulated: the O22 family and the lm21 boards;
  boards with eARC: the K8 family and O22's). With the TV's eARC Support on, an eARC board
  connects it over eARC and reads its formats from its eARC capability, with no CEC needed; with
  the HDMI-CEC setting on, the TV also finds it over CEC, and turns ARC on with eARC Support off or
  for a bar made `--arc-only`. `io soundbar detach NAME` unplugs it, `io soundbar show NAME` shows
  both sides ([manager README](../../host/core/README.md#sound-bar)). The viewer's **Sound**
  button in its status bar does the same with a switch.
- `io mic play NAME FILE` plays a sound file (any format ffmpeg reads; `-` for stdin; the
  package recommends ffmpeg, and the command says so when the host has none) once to
  the built-in far-field microphone of a TV model that has one (the one "Hey LG" wakes; the O22
  family's OLED C2 boards), at real time, as its capture card records it; it returns when the
  file has been sent, with up to about 4 s still to be heard. With nothing played the microphone
  hears silence; no microphone of the host is ever captured. A model without the microphone gives
  an error. For `HOST/NAME` the file is read on this machine and sent to the host
  ([manager README](../../host/core/README.md#built-in-microphone)). The viewer's **Sound**
  button has it as "Play a sound to the microphone".
- `io usb gamepad attach NAME` plugs a virtual gamepad, a wired Xbox 360 controller, into the
  running TV; it stays plugged in until `io usb gamepad detach NAME`. `io usb gamepad press NAME a
  b down` presses and releases its buttons, triggers and d-pad in turn (`--hold 500ms` for longer
  presses), for scripted tests of games and apps; the TV's own driver and device list see it as
  the real pad ([manager README](../../host/core/README.md#usb-devices)). The viewer's **USB**
  button plugs the pad in and out, and also the virtual camera, a disk image as a stick and a USB
  device of this machine; pressing the pad's buttons stays on the command line.
  `io usb attach --image FILE` plugs a disk image in as a stick; for `HOST/NAME` the file is on
  this machine and is copied to the VM's host first, so the stick is a copy: what the guest writes
  stays on the host, and `io usb detach` removes the copy. An image over 64 GiB is refused.
- `stop` saves the guest's logs and sends the TV's own power-off; a guest that cannot take it is
  synced and stopped instead. `stop --unplug` cuts the power at once and may lose data.
- `wipe NAME` blanks the state disks (a factory-fresh TV, first-use setup included unless the
  `normal` layer skips it); `delete NAME` removes the VM.
- `identity reset NAME` makes the VM another TV (new MAC, serial and keys, state wiped);
  `clone SRC DEST` copies a VM as another TV with its state kept.
- `snapshot create NAME SNAP` saves a set-up VM's state (it must be off), and
  `snapshot reset NAME SNAP` puts it back before a test run, with every later change gone and the
  VM's identity kept; `snapshot list NAME`, `snapshot show NAME SNAP` and `snapshot delete NAME
  SNAP` manage them ([manager README](../../host/core/README.md#snapshots)).

Every command takes `--json` for scripts.

## Settings

`beanjar config show NAME` shows a VM's settings and tags, and `config set NAME KEY=VALUE` or
`config unset NAME KEY` changes them, settings while it is off, `tv_volume` and tags whenever
(`beanjar config set --help` lists every key):

```sh
beanjar config set tv1 mem=1536 layers=normal,gl,devmode
beanjar config unset tv1 broadcast
beanjar config set tv1 country=CAN    # a country of the board's group (board-profiles.md)
beanjar config set tv1 tv_volume=ignore   # only this computer's volume; the TV's mute still mutes
```

The layers add to the stock firmware; the first listed wins where two have the same file:

| Layer | What it does |
|---|---|
| `normal` | Completes the first-use setup with its defaults, as its last screen's button does |
| `gl` | Graphics through Mesa (virgl) under the stock compositor |
| `headless` | No graphics; instead of `gl` |
| `devmode` | LG Developer Mode and its SSH, for the webOS SDK tools ([apps](apps.md)) |
| `rootssh` | Root SSH with the VM's keys on port 6622 |
| `hbchannel` | Homebrew Channel, as on a rooted TV; needs `devmode`, instead of `rootssh` |

With `gl`, an app gets no higher an OpenGL ES version than the TV model's own GPU offers (ES 2.0
on the M2, M3, M14 and LM14 sets, 3.0 on H13, 3.2 on the later chips), so asking for more fails at
context creation as on the set. The host can still hold it lower: the guest never gets more than
its driver gives on that host.

A global firmware boots as a US model where one exists; to boot it as another region's model, see
[Boot a global firmware as another region's model](board-profiles.md).

`userland` is how the firmware's 32-bit ARM programs run. `auto`, the default, decides at each
start and the start says which and why: natively under TCG and where KVM's CPU has AArch32 at EL0
(a Raspberry Pi 5), under qemu-arm inside the guest where it has not. `native` and `qemu-user`
force one. NetCast and SimpleSmart firmware only run natively, and do not start on a host that
cannot.

Without 32-bit Arm KVM, `qemu-user` is what keeps a VM fast: the guest kernel still runs under
KVM, and only the TV's own programs are translated, not the whole machine as under full TCG.

Each program under qemu-arm carries qemu-arm's own memory as well, so a start that runs the
userland under qemu-user, for whatever reason, gives the guest 1536 MiB more RAM than `mem`, and
a swap disk of 1536 MiB in the host's RAM: `mem` stays the TV's own memory, the start logs
`memory: 2048 MB for the TV + 1536 MB RAM and 1536 MB host-RAM swap for qemu-user's overhead`,
`beanjar list` shows MEM as `2048+1536`, `beanjar show` shows `tv_ram`, `guest_ram` and
`host_swap`, and the host must have the larger RAM free to start it. The swap is not taken up
front: it costs the host memory only once the guest swaps to it, and it goes away with the VM.
webOS is still told the TV's own memory (the model's board parameters); only the guest kernel sees
the extra RAM and the swap.

`guest_kernel=x86-64` is **experimental**: on an x86_64 machine it boots an x86-64 guest kernel
under KVM (TCG without `/dev/kvm`) and runs the whole ARM userland under qemu-arm, which is much
faster than full TCG. It implies `userland=qemu-user`, is refused with `userland=native` and for
NetCast and SimpleSmart, and only webOS 1 (WT1H) has been booted with it so far. With the Debian
packages, install `beanjar-guest-x86-64` (amd64 only, never installed automatically, on the same
release as `beanjar-guest`: [Getting started](getting-started.md#the-x86-64-guest-kernel)) first:
it carries the x86-64 kernel and pulls in `beanjar-qemu`, which has its qemu-system-x86_64 and
qemu-arm. Without it the setting is refused, naming the package.

```sh
sudo apt install ./beanjar-guest-x86-64_*.deb
beanjar config set tv1 guest_kernel=x86-64
```

`hwdec` is how the guest's video is decoded on this host. `auto`, the default, uses a hardware
decoder where one opens (CUDA, VA-API, Vulkan, V4L2 request) and lets a viewer's `--hwdec` prefer
another or none; a device type (`cuda`, `v4l2request`, `vaapi`, `vulkan`)
allows only that one. `none` is for a VM whose guest you do not trust with the host's GPU drivers:
it decodes in software only and is locked, so a viewer asking for hardware is refused and no GPU
driver is ever loaded in the media helper; it decodes only common codecs (H.264, HEVC, VP8, VP9,
AV1, MPEG-1, MPEG-2 and MPEG-4 video; AAC, AC-3, E-AC-3, MPEG audio, Opus, Vorbis, FLAC and PCM)
and refuses the rest (WMV, VC-1, RealVideo, MSMPEG4, FLV, H.263, MJPEG, DTS, AMR, WMA, A-law,
mu-law); and it needs the media helper's sandbox, so `MEDIA_SANDBOX = "off"` in `advanced.env` is
refused with it. Software decoding costs CPU: about 15 to 18 % of a PC core for 1080p30 H.264 or
HEVC, 40 % of a Raspberry Pi 5 core for HEVC. The VM's GPU is not changed by it: the guest's 3D
still reaches the host's GL driver.

```sh
beanjar config set tv1 hwdec=none
beanjar config unset tv1 hwdec    # back to auto
```

A VM is given the tuner, a sound bar connection or the built-in microphone where its board is wired
for it, its TV model is not known to lack it, and the capability is not marked `not supported on
this model` or `not implemented in beanjar yet` for its firmware (`beanjar target show
CHIP-RELEASE` lists each board and what it is given). `try_capabilities` gives one that is not
implemented in beanjar yet anyway, to try it; it refuses one that is not supported:

```sh
beanjar config set tv1 try_capabilities=mic
beanjar config unset tv1 try_capabilities
```

## Network

These settings decide a VM's network ([guest networking](../dev/architecture/network.md)):

- `link`: `nat` (the default, behind this host), `lan` (on the host's wired LAN with its own MAC
  and DHCP lease, after `beanjar library config set lan_parent=eth0`) or `off`.
- `mode`: `mitm` (the default), which records the guest's TCP and UDP traffic, DNS included, in a
  traffic inspector (your own mitmproxy 12.0.1 or newer, `pipx install mitmproxy`), or `direct`. See [Inspect emulator traffic](inspect-emulator-traffic.md).
- `link=lan` with `mode=direct` puts the guest itself on the LAN, as a TV plugged into it: it asks
  the LAN's router for its own lease, every port of it is at that address and phones find it as
  they find a TV, with nothing of Beanjar's in between: no inspector, no relays and no LG mock, so
  it needs `lg_services=real` too
  (`beanjar config set NAME link=lan mode=direct lg_services=real`). `address` and `forward` do
  not apply (set a static address on the TV itself). This host cannot reach such a VM, as a
  network interface never reaches the macvlans on it: use it from another machine of the LAN
  (`beanjar ares-TOOL -d HOST/NAME` there, or the SDK's tools at its LAN address, which
  `beanjar show` gives as `lan_address` once the guest has its lease). VNC stays on this host.
- `lan_access`: `off` (the default) or `on`, with `link=nat`. The guest runs untrusted code, so by
  default it reaches the internet only: not the LAN (private, shared and link-local addresses,
  multicast) and not this host's own addresses. `config set NAME lan_access=on` lets it reach
  them, for a media server, another TV or a development server on the LAN; it applies at the next
  start. A `link=lan` VM is on the LAN anyway.
- `lg_services`: `mock` (the default) or `real`. With `mock` the guest does not reach LG's
  telemetry and cloud services: crash and analytics uploads, viewing beacons, ads, ACR (Live
  Plus), ThinQ and IoT, UEI QuickSet, firmware update checks, remote diagnostics and the voice
  cloud are refused, by name and by address, in `mitm` and `direct` alike; LG's online check and
  LG's SDP server are answered by Beanjar, so the TV is online and its LG account side works
  (signed in, clock set) with every logging and upload switch off; the store, Home content and
  LG Account hosts get empty answers; and the inspector never passes an LG host through unread.
  Nothing reaches LG, whatever model key the VM has. The guest trusts the library's CA for these
  answers in `direct` too. `config set NAME
  lg_services=real` lets the VM talk to all of LG's services as a TV does, for a VM with a real
  model key; nothing is refused or answered then. `link=lan` with `mode=direct` has no way to
  mock them and needs `real`. See [LG services](../dev/architecture/network.md#lg-services).

The guest never reaches this host's loopback (`127.0.0.1` and the rest of `127.0.0.0/8`), whatever
the settings: a service that listens only there (a development server, Docker's API, a local mail
server) is out of its reach. `link=nat` with `mode=direct` needs nothing of the host's but its
libslirp (Beanjar's own `beanjar-slirp`, no network namespace). `mode=mitm` and `link=lan` need
`unshare`, `ip` and `slirp4netns` and unprivileged user namespaces (`sudo apt install
slirp4netns`); without them a `mitm` VM runs as `direct` and says why. `link=lan` with
`mode=direct` needs `tc` (iproute2) instead of `slirp4netns`.

Each VM has its own loopback address, `127.0.1.N`, and its services are on the TV's own port
numbers there: SSAP 3000 and 3001, root SSH 6622, Developer Mode 9922 and its key server 9991, the
traffic inspector 18083 and VNC 5900. `beanjar show NAME` prints them. To reach them from another
machine, `config set NAME listen=0.0.0.0` (with `link=nat`), or use `link=lan` (with
`mode=direct` they are on the guest's own LAN address and not on `127.0.1.N`).
`config set NAME forward=8080` relays an app's own guest port as well.

## Identity

Each VM has its own MAC, serial, keys and LGUDID (LG's unique device ID, which apps get from the
TV), made when it is created. Wiping or resetting the VM to a snapshot keeps them; `identity reset`
and `clone` make new ones. Without a model key of your own
it has a synthetic one, which LG's servers do not accept. If you have the model key of a matching
TV, install it while the VM is off:

```sh
beanjar key model set tv1 /path/to/model-key
```

Secure-store items beyond the model key go in the VM's `identity/sestore.toml`; see
[Configure secure-store items](sestore.md) and [per-VM identity](../dev/architecture/identity.md).

## Other machines

A VM on another host is `HOST/NAME` in every command once the host is added with
`beanjar host add NAME ssh://[USER@]HOST`; `beanjar list` and the manager window then ask every
host. See
[Several machines](../../host/core/README.md#several-machines).
