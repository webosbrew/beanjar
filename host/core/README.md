# Beanjar: the VM manager

Beanjar (application ID `org.webosbrew.beanjar`) keeps LG webOS, NetCast and SimpleSmart
TV VMs, each with its own firmware, in one directory, the library, and starts, stops,
wipes and views them; see the [manager architecture](../../docs/dev/architecture/manager.md).
Run it on the machine that runs QEMU: a board with KVM, or an x86_64 workstation for TCG. The
CLI is the core package `beanjar` (this directory) and needs Python 3.11 or newer (the
dependencies are in `pyproject.toml`). The GUI is the package `beanjar_ui` (`host/ui`) over it, and also
needs GTK 4 and libadwaita (1.7 or newer) for Python and its layouts, which the checkout's host
build makes (`scripts/build.sh host`: `build/manager/beanjar.gresource`).

From a checkout, `PYTHONPATH=host/core:host/ui python3 -m beanjar` is the CLI and `python3 -m
beanjar_ui.manager` the window. `beanjar --help` lists the commands and `beanjar COMMAND --help`
describes each one; `beanjar target list` lists the firmware targets and the state of each
capability on each. The first steps for a user are in
[getting started](../../docs/user/getting-started.md).

The supported targets are the files of [`guest/targets/`](../../guest/targets/) (see the [project README](../../README.md#supported-firmware)).
Build the guest artifacts for the imported firmware's target before starting it. webOS and
SimpleSmart use the webOS SDK; NetCast 4.5 requires the lgtv SDK and its initial cross-file
setup described in [Building](../../docs/dev/guides/build.md#commands).

Several VMs run at once. Each has a slot N (`network.slot`, assigned when it is made and kept
while it exists), and all its host ports are on its own address, `127.0.1.N`, at the TV's stock
numbers: SSAP 3000 and 3001 (webOS), root SSH 6622, developer mode 9922 and its key server 9991,
the mitm proxy's inspector 18083 (docs/dev/architecture/network.md, "Host addresses and
ports"). A start is refused only when the host's free memory does not cover the VM's RAM and the
host's memory headroom (docs/dev/architecture/manager.md, "Several VMs at once"), or when
`beanjar host config set max_running=N` is reached; the refusal names the VMs that run.

To reach a VM from another PC (ares, a second-screen app), `listen=` puts its TV-service ports
on another address and `forward=` relays an app's own guest ports (`beanjar config set --help`).
No password is added: the SSH servers take keys only, the key server's key is encrypted with the
guest's passphrase, and SSAP pairs a client only when it is accepted on the TV's screen, as on a
TV. The mitm inspector and VNC keep their own settings and password rules. The ports are the TV's,
so two VMs cannot listen on overlapping addresses (`0.0.0.0` overlaps every address): a start
that would collide fails, naming the other VM or the port's holder.

The network is two settings (docs/dev/architecture/network.md): `link`, where the VM's NIC is
attached (`nat`, behind this host, the default; `lan`, on the host's wired LAN as a TV of its
own; `off`), and `mode`, whether its TCP and UDP go through the recording proxy (`mitm`, the
default: mitmweb in tun mode, the user's own mitmproxy 12.0.1 or newer, `pipx install mitmproxy`;
[inspect emulator traffic](../../docs/user/inspect-emulator-traffic.md#install-mitmproxy)) or
not (`direct`). The guest never reaches this host's loopback; reaching the LAN and this host's
own addresses is the per-VM `lan_access` opt-in, and `lg_services = "mock"`, the default, refuses
LG's telemetry and cloud hosts while `"real"` reaches LG as a TV does (the same document, "What
the guest reaches", "LG services"). `link = "lan"` needs the library's `lan_parent` (`beanjar
library config set lan_parent=eth0`) and one privileged helper that the package installs.

## This machine's settings

`$XDG_CONFIG_HOME/beanjar/config.toml` (`~/.config/beanjar/config.toml` by default) holds what is
one for the whole host, every library's alike: the firmware collections that `create --firmware
NAME` and `scripts/regress` look a firmware up in, the memory headroom, the running limit and the
`runner`. Show and set them with `beanjar host config --help`; the `[hosts]` tables are
[Several machines](#several-machines). `.running.lock` beside it is held while a start checks the
limit and starts its unit.

`memory_headroom_mib` tunes admission on this machine and the soft `MemoryHigh` limit of newly
started KVM units; it does not change guest RAM. Tune it with VMs off: existing units keep their
limit, and their actual `MemoryHigh` remains the reservation when another VM is admitted. Lower
values permit starts with less host memory available, so validate the host's intended workload
before lowering it. For a remote host, run the command there over SSH; `host config` always acts
on the machine where Beanjar is running.

## Library

`~/.local/share/beanjar` by default (`$XDG_DATA_HOME`), or `--library DIR`, or
`BEANJAR_LIBRARY`. Its layout is defined by `host/core/beanjar/vm/library.py`; the library's own
settings are `beanjar library config --help`. In short, `vms/<name>/` holds a VM: `vm.toml` (its
settings), `firmware/` (its own firmware, or `firmware-cache/` when it boots one in place),
`state/` (the state disks), `identity/` (its keys and secrets, mode 0700), `run/` (what exists
while it runs) and `logs/`; `ca/` is the mitm proxy's CA, shared by the library's VMs.

The VM's sockets are not in `run/` but in `$XDG_RUNTIME_DIR/beanjar/<hash>/`
(`/tmp/beanjar-<uid>/<hash>` without `XDG_RUNTIME_DIR`, as on macOS; a hash of the run directory,
so a long checkout or library path never reaches the 107-byte limit of a Unix socket path).
`run/sockets` links to it. The launcher makes it (`beanjar.base.sock_dir`); commands and tests
look the sockets up through `run/sockets`.

### vm.toml

VM files use grouped TOML (`[firmware]`, `[hardware]`, `[display]`, `[audio]`, `[network]`,
`[layers]`, `[identity]`, `[advanced]`, `[metadata]`). Reads use Python's `tomllib`; edits
require `python3-tomlkit` and preserve comments, ordering and formatting. `beanjar config show
NAME` prints the file and `beanjar config set --help` lists every key with its values and
default. Only the grouped schema is read, and unknown keys and invalid types or values are
errors. Paths are relative to the VM directory.

- Only `firmware.directory` is required. `network.slot` (1 to 254) is the manager's, not a
  setting: `config set` does not take it, and a VM without one gets the lowest free one of its
  library once.
- The platform and its version are derived from the selected firmware; omitted `hardware.memory_mib`
  follows the firmware model's RAM at each launch.
- Every VM has a virtio-balloon for the guest's memory statistics (the viewer's memory meter); it
  is never inflated, so the guest keeps all of its memory.
- `advanced.env` holds additional launcher environment values (`env = { PMLOG_DEBUG = "1" }`).
  Settings and runtime paths owned by the launcher cannot be overridden, and checkout-only
  experiments such as `ROOTFS` are rejected.
- The CLI's setting names (`mem`, `smp`, `fw`, ...) are shortcuts to the grouped fields.
- A global firmware (one whose paks name no broadcast standard) boots as the model of
  `firmware.broadcast`, `firmware.model` or `firmware.country`: the chip's boards are
  `targets.Soc.broadcast_boards` and `targets.Soc.model_boards`, and
  [board profiles](../../docs/user/board-profiles.md) explains the choice.

### Identity

`identity.mac` and `identity.serial` are the TV's identity ([identity](../../docs/dev/architecture/identity.md)):
the board MAC, which is also the NIC's and from which LG's code derives the NDUID, and the serial
number that tvservice reports. `create` (and the GUI's New VM) makes both, neither one another VM
of the library has; the MAC prefix is the library's `mac_prefix`. A `vm.toml` without them gets
them at its next start, written back, with a warning: the VM then has another NDUID than its
state was made with. They reach the guest as `webos.ethaddr=` and `webos.serial=` on the kernel
command line, which `guest/initramfs/rootfs/init` puts in place of `board.cmdline`'s values.

A VM's files are in `identity/`, not in `vm.toml`: plain files, private keys 0600 and the rest
0644 (`beanjar/vm/keys.py`).

- **SSH keys**, made with `ssh-keygen` at `create` (and New VM); one that is missing is made
  again at the next start, with a warning. `id_ed25519` is the VM's client key: its public half
  may always log in as root, so the manager and the tests can ssh in, and the private half never
  leaves the host. `authorized_keys` holds more keys that may log in as root, and is made empty:
  every key in it goes into the guest, which can read it, and your own keys identify you (a code
  host publishes its users' public keys, and a key's comment is often `user@host`), so yours go
  in only if you add them (`beanjar identity authorized-keys add NAME --mine`). The guest gets
  every key without its comment. `known_hosts` pins both host keys at their forwarded ports, so
  no first connection has to be trusted blindly and no two VMs' pins collide. `beanjar show
  NAME` prints the `ssh` commands and the key server's URL.
- **Secure-store items** (`identity/sestore.toml`, [format](../../docs/user/sestore.md)).
- **The SDP model key**, in the same file: set, unset and show with `beanjar key model --help`
  while the VM is off (the value is never printed; the GUI's Settings has the same on its Network
  page). With the default `missing` policy a VM without one has libhal_crypto's built-in model
  secret; `missing = "error"` disables that fallback.
- **The LGUDID**, `identity/lgudid.toml`: LG's unique device ID, made as a set's factory makes it
  (`beanjar/board/macadr.py`), at `create` or at the next start of a VM without one, with a
  warning. `wipe`, `snapshot reset` and a change of MAC keep it; `identity reset` and `clone` make
  a new one ([the LGUDID](../../docs/research/lgudid.md)).

The mitm proxy's CA is the library's, `ca/` (`host/helpers/network/tlsca.py`; valid from 2000 so
a guest clock in the past accepts it), made with the first VM and shared by all: one CA to trust
in a browser or wherever the proxy's leaves are checked. The proxy does not verify the servers it
talks to (`ssl_insecure`; it is a debug tool), so LG's SDP servers, from LG's private root, are
decrypted like any other host; a server it cannot complete TLS with fails once and is then
passed through undecrypted.

At each start the launcher assembles `run/share/vm/` afresh from `identity/` with only what the
guest needs of it (the sestore, the SSH host and authorized keys of the `rootssh`, `hbchannel`
and `devmode` layers, the proxy CA's certificate) and gives it to the guest as a read-only 9p
share (tag `vm`). Nothing else of `identity/` reaches the guest, the client key never; the
layers themselves hold no key and are the same for every VM.

The guest sees only its runtime tree, `run/share/`
(`beanjar/guestside/share.py`; the checkout VM's `build/share/`), never the checkout,
`identity/`, the CA or the firmware directory. The 9p tags are `vm` (read-only, the per-VM
layer above), `host` (read-only: `boot.conf`, the layer sources, `binds.conf`, guest scripts,
whatever `host/scripts/vm-launcher put` adds) and `out` (read-write: what the guest writes, its
logs, tests' results). The host reads the guest's files in `out` only through
`host/scripts/vm-launcher get-out`, a regular file only, never through a link, never from a FIFO.

`firmware/manifest.toml` records the firmware target import resolved and where the VM's paks came
from; the launcher takes the VM's target from it.

A VM is started by `host/scripts/vm-launcher start --dir <vm-dir>`, which you can also run by
hand (`host/scripts/vm-launcher --help`); it boots what is built and does not run the build. The
VM runs as the transient systemd user service `beanjar-vm-<tag>-<name>` (`run/unit`), or, without
a user systemd, in a session of its own. `<tag>` is its library's (`vmunits.library_tag`), so VMs
of one name in two libraries never collide. Every VM unit runs in `beanjar.slice`, one child
slice per library; the regress harness's VMs are `beanjar-vm-regress-<target>` in
`beanjar-regress.slice`. `beanjar list --all` lists every library's VMs and the regress targets
from the units in `beanjar.slice`.

## Firmware

A VM boots either a firmware used in place or one of its own (`beanjar create --help`).

- **In place** (`create --firmware NAME|PATH`, or the GUI's New VM picking one of the
  collections): `vm.toml`'s `firmware.directory` names the directory, absolute. It is never
  written, so it may be a shared, read-only collection (an NFS export, the same path on every
  host); what the launcher derives from it (the partition map, the paks' digest stamps:
  `beanjar/board/partmap.py`, `beanjar/firmware/cache.py`) goes into the VM's `firmware-cache/`.
  A bare name is looked up in the host's firmware collections. The firmware needs a
  `manifest.toml` with its `name`, `chip` and `release`, and the target's paks: `create` refuses
  it otherwise, so its target is never guessed from the rootfs. A `super.pak` firmware cannot be
  used in place; import it. Deleting the VM leaves the firmware alone.
- **Its own** (`create --firmware DIR --import`, or `create --firmware FILE.epk`): `vms/<name>/firmware/`
  with the paks, `manifest.toml` and `cache/`; deleting the VM deletes it. A directory's paks
  are hard links when it is on the library's filesystem, else copies. An `.epk` is extracted by
  `epk2extract -c -n` (on `PATH`, `~/.local/bin`, `BEANJAR_EPK2EXTRACT`, or `config.toml`'s
  `epk2extract`) in the new VM's scratch directory, and only the target's paks (`targets.pak_files`)
  are moved into `firmware/`, with the `.epk`'s name, size and sha256 in `manifest.toml`.

An imported firmware is resolved to its firmware target first, by its manifest or else by the
model code in its name and its release. webOS uses the rootfs's `etc/starfish-release`; legacy
firmware uses `root.pak`, `mode.pak`'s `RELEASE.cfg` and the vendor graphics library to
distinguish SimpleSmart from NetCast 4.5. Firmware without a target (`targets.MODELS`) is refused.

`config set NAME fw=/path` (or Settings' "Directory in Place...") changes `firmware.directory`
later; a relative `fw` is relative to the VM's folder, and `config unset NAME fw` goes back to
the VM's own `firmware/`. New VM makes the VM in a scratch directory of the library
(`vms/.new-*`) and renames it into place at the end: Ctrl-C, SIGTERM, a failure or the GUI's
Cancel leaves nothing behind.

## Commands

Every command is `VERB NAME` or `NOUN... VERB NAME`: the verb comes before the VM, and nothing
but the command's arguments and options follows `NAME` (`-d NAME` for `ares-TOOL`, as the ares
tools take it). The shape and its guideline are in
[AGENTS.md](../../AGENTS.md#follow-the-command-line-guideline); `tests/unit/manager/test_manager.py`
checks it. `beanjar --help` and `beanjar COMMAND... --help` describe each command; this section
keeps what they do not say. `--repo DIR` names the checkout for that command only and never
writes the library; without it a command uses the stored checkout (`beanjar library config set
repo=DIR`), else the checkout the running code comes from, and an installed package uses its own
files.

### Reading screen elements

`beanjar elements NAME` captures the same TV picture as `beanjar screenshot` and runs the
optional [go-textshot CLI](https://github.com/devcell-sh/go-textshot) on this PC; `NAME` may be
`HOST/NAME`, and only the PNG crosses SSH. `elements --from-png PNG` reads a local PNG with no
library. Neither starts a VM. Beanjar does not build, bundle or install go-textshot: install it
separately (`go install github.com/devcell-sh/go-textshot/cmd/textshot@latest`, which needs Go
1.26 and a C compiler) and put it on `PATH` or in `BEANJAR_TEXTSHOT`. The OCR models
download on first use to go-textshot's own cache (`TEXTSHOT_CACHE_DIR` overrides it). Two of
go-textshot's downloads return 404, so beanjar covers them for a textshot it finds itself
(not one named by `BEANJAR_TEXTSHOT`, which owns its cache): the ONNX Runtime 1.30.0 library
is taken from the onnxruntime wheel on PyPI into that cache (pinned SHA-256, no pip), and the icon model
(`models/models-v1-icon_detect_v3.onnx`, SHA-256 `a34d6ff3...`) has no source anywhere, so `beanjar
elements` stops with a message naming the file and where it goes, to be made with go-textshot's
`tools/export-icon-detect/export.py` ([the steps](../../docs/research/textshot.md)). CPU is the default; for CUDA set
`TEXTSHOT_ONNXRUNTIME_LIB` (and `LD_LIBRARY_PATH` for its providers), which beanjar passes
through. When it is the library of a pip `onnxruntime-gpu` wheel, beanjar adds the wheel's own
`site-packages/nvidia/*/lib` to `LD_LIBRARY_PATH`, so a venv with the wheel and its CUDA and
cuDNN wheels is all the setup. Study: [textshot](../../docs/research/textshot.md).

The output format is documented by the tests (`tests/unit/manager/test_elements.py`). Three
things to know: `[dimmed]` is go-textshot's `disabled`, renamed for what it measures, low-contrast
text (webOS draws an alert's unfocused button grey), not a disabled control; **go-textshot does
not report focus on webOS today**, so `[focused]` will rarely appear and none is inferred; and the
`box` is corners `x0,y0,x1,y1`, not Playwright's x, y, width, height. These are pixel heuristics,
not accessibility metadata or proof that remote keys can activate a control.

No Debian packaging is added for the reader: it would need the compiled external CLI, its
model distribution or first-use download policy, licence notices and a resolution of upstream's
missing icon asset.

#### The recognition server

The textshot CLI loads its models for every image, which is most of a reading's time with CUDA.
`textshot-serve` (`host/tools/textshot-serve/`, built on go-textshot v0.2.0 with no changes to
it) keeps them loaded and answers on a unix socket with the CLI's own elements, byte for byte.
`beanjar elements` and the viewer's Elements layer start it on first use and share it; it exits
after 5 minutes without a request, and there is one per configuration. When there is no server,
or it cannot start, beanjar runs the CLI per frame; the CLI is still required. It is found as
`BEANJAR_TEXTSHOT_SERVE` (`none` never uses a server), else `textshot-serve` on `PATH`, else the
checkout's `build/textshot-serve`; Meson does not build it (`go -C host/tools/textshot-serve
build -o ../../../build/textshot-serve .`). Measurements:
[study](../../docs/research/textshot.md#a-server-that-keeps-the-models-loaded-2026-11-25).

### Pointer

`beanjar remote click NAME X Y` clicks the TV picture where a screenshot shows X Y, so a script
can click a box `elements` reports (its `centre`); `remote move` only moves. Both need the VM's
front end, beanjar-vnc (`beanjar vnc start NAME`) or the viewer; a front end older than the
command answers that it has no `Pointer`: update beanjar on that host and restart its beanjar-vnc.

The path is the Magic Remote's, as the viewer's and a VNC client's pointer: the front end's
`org.beanjar.Display1.Pointer(x, y, buttons)` (display pixels, a button mask, bit 0 left) sets
QEMU's virtio tablet, and the initramfs's bridge (`guest/initramfs/src/virtio-pointer.c`) gives
it to libim as a builtin M-RCU, scaled to LG's 1920x1080 pointer space.

- **Coordinates.** X Y are in the screenshot's frame: the guest's display scaled to fit,
  centred, the rest black (1920x1080 on every webOS board here but MStar M2, M3 and k8ap's
  1280x720). A point in a letterbox bar or off the frame is an error, and nothing is sent.
- **Wake.** LG's cursor hides after a short idle, and a press with no motion on a hidden cursor
  can land where the cursor was before, so each call first moves 4 display pixels beside the
  target, then onto it. A target with the M-RCU wakeup (`pointer_wakeup`) shows the cursor again
  on a cursor-on key the bridge sends only with motion.
- **Settle.** 300 ms between arrival and press by default, which leaves room for slower guests
  (TCG).
- **Audio Guidance.** From W17H on, Audio Guidance `"on"` turns the pointer off; the
  emulator-settings step turns it off once per state, and a user who turns it on again disables
  clicks.

Measurements: [W20L pointer](../../docs/research/w20l-pointer.md).

### Touch

A model with a touch screen (`targets.Soc.touch`: the StanbyME, `lm21u`) gets QEMU's
`virtio-multitouch-pci` beside the tablet, and the initramfs's bridge
(`guest/initramfs/src/virtio-touch.c`) gives it to libim as the panel, `LGE Touch Device`
([guest input](../../guest/initramfs/src/README.md#touch-screen)). `vm-info.toml` and `list
--json` say `touch = true` for it. The front end's `org.beanjar.Display1.Touch(kind, slot, x, y)`
(kind 0 begin, 1 move, 2 end, 3 cancel; slots 0 to 9; display pixels) calls QEMU's
`org.qemu.Display1.MultiTouch`; one client's touches at a time, ended when it leaves the bus.

`remote tap` and `remote swipe` take a screenshot's coordinates as `remote click` does; a point
in a letterbox bar starts no touch, and a moving finger is held to the picture's edge. The GTK
viewer sends its touchscreen's events, and the web viewer a phone's or tablet's touches on the
picture (`touch` lines on `remote pipe`); a mouse stays the Magic Remote's pointer in both.

### Rotation

A model that turns to portrait (`targets.Soc.portrait`: the StanbyME, `lm21u`) is turned from the
host with `beanjar sensor set rotate NAME ANGLE` (`beanjar sensor set --help`); `beanjar sensor
show rotate NAME` prints the rotation the guest last reported. Other models refuse it, and so
does a VM started before the rotation port existed. The guest's framebuffer stays the panel's
landscape, as on the set, where the panel itself turns.

- **The sensor.** The StanbyME's firmware turns its UI by its motion sensor service msc, which
  reads lgemu's BMA422 on `/dev/i2c-3` (`guest/kernel/modules/lgemu/accel.c`); `option.screenRotation`
  stays off. `rotate` writes the sensor's gravity vector for ANGLE (`rotation.gravity`) to
  lgemu's `accel_mg` over the console and keeps ANGLE in the VM's `state/sensor-rotation`, which
  the next start gives the sensor, as the set stays where it was turned.
- **The guest is the truth.** The initramfs's `guest/initramfs/rootfs/bin/beanjar-rotation`
  subscribes to msc's `getOrientationInfo` and writes each orientation as its angle
  (`rotation.ORIENTATIONS`) to the `webos.rotation` virtio-serial port, which QEMU keeps in
  `run/rotation`. `rotate` waits for that line, and the viewers read it; nothing on the host
  keeps a copy of its own. At 180 the webOS 24 firmware's msc keeps the orientation it had
  (`rotation.REFUSED`): `rotate` turns the sensor, reports the rotation the guest still has and
  says so; the webOS 6 firmware turns to 180.
- **Which way.** The compositor draws the UI turned clockwise by the angle (at 90 the text runs
  down the panel), so the UI is upright on a set turned that far counter-clockwise. The viewers
  turn the panel's picture by (360 - ANGLE) % 360 clockwise (`rotation.picture_turn`), and their
  Rotate buttons turn the set a quarter clockwise (`rotation.clockwise`).
- **Input.** Touch and the pointer keep panel pixels: the viewers map their own touches and
  clicks back through the turn, and `remote tap`/`click` take a screenshot's coordinates, which
  are the panel's (screenshots stay unturned). `vm-info.toml` and `list --json` say `portrait =
  true` for such a model; `remote pipe` reports `rotation N` at its start and at each change, and
  takes `pointer X Y BUTTONS WxH` lines.

### Light and temperature

Two of the board's sensors are set from the host on a running VM, over the console into lgemu's
module parameters (`host/core/beanjar/devices/sensors.py`); neither is kept across a restart.
`beanjar sensor set --help` describes the values.

- **Ambient light.** pqcontroller reports the two channels as `luminance` and
  `visibleLuminance` and, with energy saving on auto, moves `backlightValue` by them. The sensor
  is lgemu's `light1` or `light2` device (`guest/kernel/modules/lgemu/light.c`) on the I2C
  channel of the firmware's libdile_i2c `LIGHT_SENSOR` rows (`targets.Soc.light_bus`), present
  where the board's own tool option digitalEye says the set has one (`lls.digital_eye`;
  `targets.light_dev`). The StanbyME has none, and older chips, which read it through the micom,
  none yet.
- **SoC temperature.** What `/proc/thermalinfo/soc_temperature` reads, which fancontroller
  reports each second; every chip whose firmware has fancontroller has the directory
  (`targets.Soc.thermal`; lgemu `thermal.c`). No board has fan control, so the overheating
  warning and shutdown stay unreachable.

Measurements: [guest-host I/O](../../docs/research/guest-host-io.md).

### Presence (ToF motion sensor)

`beanjar sensor set presence NAME present|absent|MM` sets who is in front of the set's ToF motion
sensor, an AMS TMF8821. It is lgemu's `tof` device (`guest/kernel/modules/lgemu/tof.c`) on the
I2C channel `targets.Soc.tof_bus`, present where the board's own tool option
`supportMotionDetectSensor` (`lls.motion_sensor`; `targets.tof_dev`) is `ToF_TBD_22Y`: the W23O
and W24G DVB boards. The W22O boards and the US defaults say `off`, and the StanbyME's one-bit
item is 0 (it would choose msc's micom-relayed sensor, which is not modelled).

msc drives the sensor only while `option.lifeOnScreenUsingMotionSensor` is on,
`general.lifeOnScreenMode` is `allEnabled` and tvpower's sub state is `always on display`,
`active standby` or `always ready`; otherwise `getMotionStatus` stays 0. Its motion status is a
pulse, 1 for one result when a zone's distance changes and then holding for 2, 4 or 6 results
(the sensitivity), so a person standing still is no motion; the model steps the person an eighth
further every 10 results. nopd's no-motion timers restart on each pulse; alwaysready turns the
panel on from active standby on one (`onAoDByMotion`), and the Life On Screen app turns it off
with `noMotionAutoOff` when its `addNoMotionAndNoOperationTimer` expires. Life On Screen needs a
GL display (`egl-headless` or `dbus`). Measurements:
[guest-host I/O](../../docs/research/guest-host-io.md).

### Tuner

`beanjar io tuner list|map|unmap|lineup NAME` (`beanjar io tuner --help`; the lineup format is in
[docs/user/tuner.md](../../docs/user/tuner.md)). An RF is a channel number, or C and the number
for a cable channel, and carries its own delivery system, so air 7 and cable C7, both on 177 MHz,
are two RFs. Only boards whose SoC data loads `dtv_soc` have the tuner (`targets.Soc.modules`).
The lineup is a TOML file (`beanjar/tuner/lineup.py`): the built-in one of the board's broadcast
standard (`beanjar/tuner/builtin-lineups/`) unless `lineup set` gave the VM its own. Mapping a
channel makes its transport stream with TSDuck and ffmpeg into the cache's `tuner/` (keyed on the
lineup's values and its files' content); `--stream FILE` puts a user's transport stream on one
RF instead (`beanjar/tuner/user_stream.py`), with its clock tables set to now and looped at its
PCR's rate.

Beside QEMU a helper (`python -m beanjar.tuner.antenna`, `run/tuner.log`) sends the map and, while
frontend 0 is tuned within 1 MHz of a mapped channel with that channel's delivery system, its
stream over the `webos.tuner` virtio-serial port (`include/webos-tuner.h`). In the guest the
initramfs's `virtio-tuner` pump hands it to `dtv_soc.ko`, which makes `webos_tv`'s frontend lock
on a mapped channel and feeds its software demuxes (`/proc/dtv_soc` shows the state); the stock
`legacy-broadcast` service runs unmodified above it. `dtv_soc.ko` also has LG's video decoder
node, `/dev/video20`; the pump sends each running decoder's stream as a session on a free
`webos.media.<n>` port, timed on the PCR, and the media helper decodes it as it does an app's.

The helper is a feeder that needs neither TSDuck nor ffmpeg when a feed serves it: a generator
connected to `run/sockets/tuner-feed.sock`. `beanjar io tuner map HOST/NAME RF...` uses that for a
VM on a host without the tools (the boards): it makes the streams here, keeps the map on the
host and, while the VM runs, starts a detached feed here that reaches the socket through a
Unix-socket forward of the host's shared ssh connection. Only the tuned channel crosses the
network, under 5 Mbit/s. The feed ends when the VM stops and when `unmap` leaves nothing mapped;
a VM started again is fed again by the next `map` from here. The regress checks are
`tests/regress/tuner/run-scan.py` and `run-watch.py`; design and measurements:
[tuner emulation](../../docs/research/tuner-emulation.md).

### USB devices

A USB device of this machine, or of the machine `beanjar` runs on, is plugged into a running VM
with usbredir (`beanjar/devices/usb.py`), the protocol QEMU's `usb-redir` device speaks and
`usbredirect` (Debian's `usbredirect` package) serves for a local device. The commands and their
options are `beanjar io usb --help`; what they do not say:

- `io usb attach --device` (or `--camera`) feeds the device from here, so it holds until
  Ctrl-C, until the device is unplugged here, or until `usbredirect` ends, and unplugs the device
  from the VM whatever ends it. `usbredirect` opens `/dev/bus/usb/BBB/DDD` read-write, which is
  root's by default: `--sudo` runs it through `sudo`, or a udev rule gives the user the device.
- Without a source, `io usb attach` adds only the `usb-redir` device on the VM's host and
  prints its unix socket `run/sockets/usb-ID.sock` (a socket, not TCP, since QEMU runs in the VM's
  network namespace with `mode = "mitm"`); the guest sees nothing until a usbredir client
  connects. For `HOST/NAME` the way to the socket is a Unix-socket forward of the host's shared
  ssh connection. `usbredirect --to` takes only `host:port`, so `attach --device` puts a relay in
  its process between a loopback port and the way.
- A guest restart keeps what is attached, as a TV keeps what is in its ports: the unit records
  each device (`usb.json`) and puts them back on the new QEMU before its guest boots, at the same
  sockets and in the same order (`beanjar/runtime/lifecycle.py`,
  docs/dev/architecture/gpu-process.md). `attach --device` waits while the VM restarts and starts
  its client again; a client of an `attach` without a source has to connect again by itself. A
  stop and start has none of them, since they are QEMU's, not settings.
- `--camera` is `beanjar-virtcam` (`host/helpers/virtcam`): a Logitech C920 as LG's camera
  service accepts it, showing GStreamer's test pattern. It runs here, where `gst-launch-1.0` is,
  also for `HOST/NAME`. `tests/regress/virtcam/run-camera.py NAME` checks it in the guest.
- `io usb gamepad` is a wired Xbox 360 controller (045e:028e) with that controller's own
  descriptors (from a published USB capture of a genuine one), so the guest's own `xpad` driver
  binds it and LG's PDM lists it as an `XPAD` device. Unlike `--device` and `--camera` it is not
  held by the command: `beanjar-virtpad` (`host/helpers/virtpad`) runs in a session of its own
  against the device's socket, so the pad stays plugged in for scripts to press its controls;
  for `HOST/NAME` the whole command runs on that host, which needs the program installed.
  Reports reach the guest only while its driver polls the pad, which `xpad` does while the pad's
  input device is open (webOS's surface manager opens it); otherwise `press` warns.
  `tests/regress/virtpad/run-gamepad.py NAME` checks it in the guest.
- `io usb attach --image` plugs a disk image in as a USB stick (`usb-storage`, `removable`)
  with no client; `io usb mkimage` makes one with the layout LG's PDM mounts (an MBR with one
  partition from sector 2048, type `0c` for FAT32 and `07` for exFAT and NTFS). The guest writes
  to the image, so it is used in place. For `HOST/NAME` it is a copy in the VM's `run` directory on
  the host: the guest's changes stay there, `io usb detach HOST/NAME ID` removes the copy, and a
  copy of a VM stopped without a detach stays until the next `attach --image` for that VM. QEMU's
  file lock refuses a second writer of one image. Detaching is like pulling a stick out: eject it
  in webOS first unless the test is the pulling.
- QMP serves one client at a time; these commands wait up to 15 s for one that holds it. An
  `attach --device` killed outright leaves its `usb-redir` device with no client, which the guest
  does not see; `io usb detach` removes it. The guest kernel's USB class drivers are per release
  ([build and boot](../../docs/dev/architecture/build-and-boot.md), "Peripheral modules").

Gamepad details: [USB gamepads](../../docs/research/gamepad.md). Measurements:
[guest-host I/O](../../docs/research/guest-host-io.md).

### Built-in microphone

A VM that presents LG's far-field microphone (`firmware/capability.py`: a board wired for it,
`targets.Soc.mic_wired`, the OLED C2 boards of the O22 family; the target's `mic` state `works`
or `unknown`, or `unimplemented` with `try_capabilities=mic`) has `lgemu`'s capture card `LGSIC`
(`mic.c`) with the five PCMs LG's echo canceller front end opens, and a `webos.mic` virtio-serial
port whose host side is `run/sockets/mic.sock`. `beanjar io mic play NAME FILE` decodes a sound
file with the system ffmpeg to 48 kHz stereo S16_LE and sends it to that socket; the guest's pump
(`guest/initramfs/src/virtio-mic.c`) writes it to `/dev/lgemu-mic`, and `lgemu` plays it at real
time into every capture of `hw:1,0`. The writer is held back while it is half a second ahead, so
the port's flow control paces the sender, and `play` returns when the whole file has been sent,
with up to about 4 s of it still in buffers. With nothing sent the microphone hears silence; no
microphone of the host is ever captured. A model without the microphone has no port, and `play`
says so.

### Sound bar

`beanjar io soundbar attach|detach|show NAME` plugs a sound bar into a running VM's HDMI ARC
input and switches it on (`beanjar io soundbar attach --help`). The bar has the two links a real
one has, each where the board has ours, and it is not a setting: a stop and start, or a guest
reboot, has no bar, as after unplugging it.

- CEC: an HDMI-CEC audio system on the emulated CEC bus (`lgemu`'s `cec.c`, logical address 5,
  physical address `PORT.0.0.0` on the firmware's own ARC input), answering the device queries,
  the ARC handshake, System Audio Mode, the audio status and the volume keys, and Request Short
  Audio Descriptor with the CTA-861 descriptors of its formats. On boards whose CEC is `lgemu`'s
  adapter (`cec=1`: the O22 family and the lm21 boards).
- eARC: the receiver at the other end of the board's eARC transmitter (`lgemu`'s `earc.c`,
  `/dev/earc0`, `earc=1`: the K8 family and the O22 family), which arccontroller enables with the
  user's eARC Support on. The bar answers with an eARC connection and its capability (the HDMI
  2.1 eARC capabilities data structure: a CTA-861 audio data block and a speaker allocation data
  block). A bar is an eARC one by default; `--arc-only` makes one whose discovery fails, so that
  the TV starts ARC over CEC with eARC Support on.

The descriptors and the capability's data blocks are checked with `edid-decode` in
`tests/unit/manager/test_soundbar.py`. Over CEC the TV asks only for the formats its own profile
names, so `arcSADs` lists those of the bar's that it asked for; over eARC it reads the whole
capability. The host sets `lgemu`'s `soundbar` and `earc_bar` parameters over the VM's shell port
and reads `soundbar_status` and `earc_status`, and for the TV's side eim's `cec/getCECState` and
arccontroller's `getARCState`; `--json` has them (`cec`, `earc`, `link`, `port`, `sads`,
`formats`, `status`, `earc_status`, `tv`). While the bar is attached, its HDMI cable's 5 V shows
on its input of the HDMI receiver (`v4l2-hdmi.c`).

What the TV does with it is the user's settings, which stay theirs. With eARC Support
(`sound/eArcSupport`) on and the output on the HDMI(ARC) device (`soundOutput` `external_arc`),
it connects the bar over eARC; CEC (HDMI-CEC, SIMPLINK) is not needed for that. With eARC Support
off, or with an ARC-only bar, it starts ARC over CEC, which needs HDMI-CEC on. `arcSADs` keeps the
last list after `detach`, as libcecp keeps it. The host still gets the decoded stereo PCM: there
is no IEC 61937 path. What each firmware does is measured in
[sound bar CEC and eARC](../../docs/research/soundbar-cec-earc.md).

### ares tools

`beanjar ares-TOOL -d NAME [ARGS...]` runs a webOS SDK tool against one running VM, which needs
the `devmode` layer, or with `--root` a layer that forwards root SSH (`beanjar ares-TOOL
--help`). Either implementation works, unchanged: the Rust ares-cli (webosbrew/ares-cli-rs) or
the official Node.js CLI (webos-tools/cli).

The tool runs with `HOME` set to `run/ares-home/` of the VM (owner-only, written at each run),
whose device lists name the VM alone, as the default device (`.webos/ose/novacom-devices.json`
for the Rust tools, `.webos/tv/novacom-devices.json` for the official ones), with a copy of the
VM's developer key. `APPDATA` and `ARES_DEVICE` are unset, and the user's own `~/.webos` is never
read or written. Neither implementation checks a device's host key, so none is pinned. A device
list the tool changes (`ares-novacom --getkey`, `ares-setup-device`) is written over at the next
run. `--root` makes the device root, on the VM's root SSH port with the client key, and its
`HOME` is `run/ares-home-root/`, so that a root run and a prisoner run at the same time never
share a device list. With the Rust ares-cli, `ares-shell -r CMD` passes the command's stdout,
stderr, stdin and exit status through without a terminal, so it runs scripts (`ares-shell --root
-d tv1 -r sh < script.sh`).

LG's `luna-send` watches its stdin for a hang-up and exits 0 at once, before its reply is printed
(every build from webOS 6 to 26 has the watch; measured live on W22O 33.31.61.01 only, the others
were read, not run). A caller with no stdin (a script, a test harness) gives the Rust ares-cli an
ended stdin, which it forwards as EOF. `beanjar ares-shell -r CMD` therefore runs CMD with `exec
</dev/null;` in front when its own stdin is /dev/null, closed, or a pipe or socket at end of
file; data piped in, an open stdin and the interactive shell are left alone. Inside the guest, a
luna-send run with `</dev/null` is fine for the same reason.

A VM on another host (`HOST/NAME`) is reached from this machine: the tool always runs here, so
it needs installing on this machine only, and its path arguments are this machine's paths. beanjar
asks the host's beanjar one internal query over the shared connection (`beanjar _ares
local/NAME [--root] --json`), then adds a forward to the host's shared ssh connection
(`ssh -O forward -L 127.0.0.1:PORT:ADDRESS:9922`), where `PORT` is a free port of this machine,
so no second SSH handshake is made. The tool runs with `HOME` a temporary owner-only directory
(under `$XDG_RUNTIME_DIR`) whose device lists name `127.0.0.1:PORT`. Each run has its own forward
and directory, so concurrent runs do not collide; when the tool ends the forward is cancelled
and the directory removed, also on an error or a signal. A beanjar killed outright leaves both
(`beanjar-ares-PID-*`), and the next remote ares run cancels that forward and removes the
directory. Connection errors of a forwarded connection are the master's, which runs in the
background, so they are not shown. The host needs nothing but its `beanjar` and
`AllowTcpForwarding` in its sshd (the default).

### Shell

`beanjar shell NAME [-- CMD...]` is an interactive root shell inside webOS, or runs one command
there, on any running VM with the default layers: no SSH, developer mode or network
(`beanjar shell --help`). It is the debug console's `webos-enter`, reached over a virtio-serial
port of its own, `webos.shell`, that every VM has, apart from the serial console. A session whose
client goes away is given up in the guest: its process group gets SIGHUP, then SIGKILL 3 s later.
`beanjar shell NAME -- --initramfs CMD...` runs CMD in the initramfs instead, from the agent's
start on, before webOS too: `scripts/regress` runs its guest steps that way
(`tests/regress/step.py`).

How it works: the launcher starts the relay (`python3 -m beanjar.access.guestshell`, log
`run/shell-relay.log`), which holds QEMU's socket for the port (`run/sockets/shell-qemu.sock`,
which takes one client) and serves `run/sockets/shell.sock` to any number of clients. The
initramfs's agent (`guest/initramfs/src/virtio-shell.c`) runs each session's command with
`webos-enter`. Both speak the frames of `include/webos-shell.h`: sessions multiplexed on the one
port, with a window of 256 KiB per direction and session, so a slow reader holds up only its own
session. The agent starts before webOS and serves until the VM stops; when webOS restarts, its
sessions end with the status their commands got.

Access: whoever can open `run/sockets/shell.sock` (mode 0600, the VM's owner) is root in the VM,
the same trust as the serial console's `console.sock`. `HOST/NAME` adds a forward of the host's
shared ssh connection to the host's `shell.sock`, a Unix socket of this machine (mode 0600) while
it runs: no TCP port is opened. `beanjar ares-shell` is unchanged: the developer-mode user over
SSH, with the `devmode` layer.

### Stopping a VM

`stop NAME` saves the guest's logs, then sends the power-off signal: tvpowerd's `powerOff` with
the force reason `cpuCommand`, typed on the initramfs console into webOS. The set runs its own
shutdown (never Quick Start+'s standby), and the guest's `webos-start` turns it into the
machine's power-off, so QEMU exits by itself. The VM shows as Stopping meanwhile; the stop waits
`poweroff.POWER_OFF_TIMEOUT` (90 s). Timings are in
[guest power-off](../../docs/research/guest-power-off.md).

The signal needs a guest that can take it now (`VM.power_off_refusal`, which the GUI shares): a
webOS target (`targets.takes_power_off`: NetCast 4.5 and SimpleSmart have no tvpowerd), QEMU
running it past the initramfs shell, not paused or in Quick Start+'s standby (QMP), and webOS's
power stack started. The last is read from the micom Beanjar emulates, not from the console:
lgemu's micom sees the firmware's first read of the power state (0xB1), and the `ready=1` word of
`run/micom-status` carries it to the host (`include/webos-ir.h`). The micom's other traffic does
not mark it.

The call is typed on the console only when the stop runs. It is a refusal, and the stop falls back
at once, only when tvpowerd replies `"returnValue": false`, luna-send reports an error (the
service does not exist) or webOS is not running. No reply, or a luna-send that timed out, is not:
webOS has been seen to power off after a call that printed none, so the stop waits for QEMU to
exit. Where the guest cannot take the signal, or refuses it, or where QEMU still runs when the
timeout passes, `stop` says why on stderr and stops the VM as before the signal existed: its logs
saved, the guest's disks synced from the initramfs shell, QEMU's unit stopped (SIGTERM, SIGKILL 20
s later). The unit's own `ExecStop` sync stays for stops that come from systemd, such as the host
shutting down. `--no-fallback` fails instead and leaves the VM running; a later stop of the same
QEMU does not send the signal again but waits for it once more (`run/power-off`, removed when
webOS refuses the call). The launcher's `stop --power-off` exits 4 when QEMU still runs after the
timeout and 5 when webOS refused the call. `stop --unplug` is a TV losing its power: SIGKILL of
everything in the VM's unit, no logs and no sync.

Crash reports: LG's crash daemon writes `/var/log/reports/librdx/*.gz` in the guest's RAM. Before
a stop ends the guest (whatever its kind, `--unplug` and `--force` included: a guest that does not
answer within 15 s, 5 s for `--unplug`, is skipped and said so), beanjar runs a copy over the VM's
shell port (`vm/crash.py`): when the guest has at least one report, the reports and
`/var/log/messages*` go into `<vm>/crash/<boot start, UTC>/` (`reports/`, `messages`), and only
the newest 10 such boots are kept. The stop prints `crash reports saved to <vm dir>/crash/<boot>`;
`show` does not list them. The files hold the model secret like the VM's other logs and stay on the host. The
regress runs only list the directory (`tests/regress/guest.sh`), so the two do not conflict; the
stop's saved logs (`logs/saved/`) also hold a copy of `/var/log`, which an unplug does not save.

### Why a VM runs

A running VM can carry a reason, one line of up to 300 characters saying why it runs, so that
another agent or the user can see whose it is before stopping it (`start --reason`, `status set
NAME reason=TEXT`, `--by LABEL`; `beanjar status --help`). It is the VM's status, which lasts only
while it runs, where its config (`config`) is kept. `list` shows it in `REASON`, `show` as
`reason.*`, `--json` as `reason` (`{"text", "set", "user", "by"}`, or `null`), and the web viewer
on the VM's card.

`stop` refuses a VM that has a reason, printing it, unless `--force`. A script that stops its own
VM passes `--force` or clears the reason first. The GUI's Shut Down dialog shows the reason and its
OK is the confirmation; the web viewer's Stop shows it in its confirmation and then stops with
`--force`.

A reason is not persistent: it is `reason.json` in the VM unit's `RuntimeDirectory`, which
systemd makes when the unit starts and removes when it stops, whether by a stop, a crash or the
host's reboot. A VM without a unit (the setsid fallback without a user systemd) cannot have one:
`start --reason` is refused there before anything starts.

### Why a host is in use

A host carries a reason of its own, in the same one line, saying who is using it and why (a deploy, a reboot, a run of scratch VMs, a regress run), so that the next person sees it before using the host: `beanjar host status set HOST reason=TEXT [--by LABEL]`, `unset HOST reason`, `show HOST`; `HOST` is `local` (this machine) or a registered host (`beanjar host list`), whose own beanjar does it over ssh. `show` prints the reason with the UTC time it was set and, below it, each VM running on that host, of any library, with its own status reason and when that was set. `beanjar host status show --all` shows this machine and every registered host at once; a host that does not answer within the usual ssh limits is shown as `unreachable` with the reason, and does not hold up the others. `--json` is an object per host: `{"host", "reason", "since", "user", "by", "vms": [{"name", "unit", "reason", "since", "user", "by"}], "unreachable"}`, `reason` and `since` null when none is set, `unreachable` null or the error of a host that did not answer, `unsupported` null or the version of a host whose beanjar answered but has no host status (`--all` is an array of them). A VM's own `status show` carries the time as `reason.set`.

The status is `$XDG_RUNTIME_DIR/beanjar-host/status.json`, beside the VMs' `reason.json` files and with the same life: it survives a beanjar restart, and the host's reboot clears it (a reboot ends what the reason described). `scripts/regress` sets it to `regress run NAME` on each VM host for the length of a run and clears it at its end, an error or interrupt included. beanjar only stores and shows the reason and its time: it does not age or judge it.

### What the TV sends out as audio

`status show NAME` on a running VM also reports its audio, as `audio` in `--json` (`null` when it
is off). It is read when asked, over the VM's shell port: the guest's `/proc/lgemu/sound_out`,
the table where the emulated hardware keeps what the firmware selected for its sound outputs, and
the TV's own `soundOutput` and `soundOutputDigital` settings; the streams come from the media
helper's `media-streams` file, each with its `output`, `speakers` or `digital` (a second session
of the same sound for the TV's digital output, which is not counted as another stream).
`beanjar/devices/soundout.py` decodes the table per line of
firmware and its result is the schema of the keys; the per-firmware numbers are in
[docs/research/tv-sound-outputs.md](../../docs/research/tv-sound-outputs.md). Two caveats: an
output's `codec` is the one the firmware writes only on webOS 22 (release 7) and later, and on
older lines it is `derived` from the mode (in `auto` it stays `null`, since what auto sends for
each input codec is the sound processor's choice); and on webOS 22 and later PCM, auto and
passthrough write the same values until a compressed stream plays, so `mode` is `null` until
then while `selected` still shows the setting.

### What the OLED Flex's lighting shows

On a VM whose board has the OLED Flex's gaming LED micom (lgemu's `ledmicom`: a board of tool
type LX3Q, `model=42LX3QPUA`), `status show NAME` also reports its lighting, as `lighting` in
`--json` (`null` when the VM is off or its board has no micom). It is read when asked, over the
VM's shell port: the guest's `/proc/lgemu/led_micom`, what the stock lightingcontroller wrote to
the micom per command byte, and the TV's own lighting settings. `beanjar/devices/lighting.py`
decodes it and its result is the schema of the keys
([docs/research/led-lighting.md](../../docs/research/led-lighting.md) has the commands).

### Tags

Tags are short labels on a VM, kept with its settings in `vm.toml` (`metadata.tags`) so they last
until changed: `create --tag`, `config set NAME tags=...`, and `list --tag TAG` (`beanjar config
set --help` has the rules). They are labels, not settings: a running VM's tags change too, and
its launch never reads them. `clone` copies them and `rename` keeps them.

Two tags are conventions, which nothing enforces or acts on: `scratch` (throwaway: safe to delete
once it is stopped) and `keep` (do not delete: a VM someone relies on). Beanjar never deletes a VM
by its tags; an agent cleaning up asks `list --tag scratch` and deletes what it made.

### Snapshots

A snapshot saves a VM that has been set up (first use done, apps installed, settings as wanted)
so that it can be put back before a test run, without the first-use setup a `wipe` brings back
(`beanjar snapshot --help`). It holds every file of `state/` and `identity/sestore.toml`, in
`snapshots/SNAP/` of the VM's folder, as a full copy (a reflink where the filesystem has them,
else a sparse copy).

What it does not hold: the VM's identity. `vm.toml` (MAC, serial, slot, settings, tags), the key
pairs, `authorized_keys`, `known_hosts`, the VNC password and the LGUDID are never saved or put
back, and a reset keeps the model key the VM has now. A reset is refused for a snapshot of another
serial or another firmware than the VM boots now. `create` and `reset` need the VM off and hold
its start lock while they copy; `list`, `show` and `delete` work while it runs.

A reset is committed by renaming a complete copy to `snapshots/.reset`, then swapping `state/`
and `sestore.toml` with it (a few renames, with Ctrl-C, SIGTERM and SIGHUP held off). Interrupted
before the commit, the VM is as it was; killed after it, the next `start`, `wipe` or `snapshot
create`/`reset` finishes the reset first, so a VM never starts half-restored. `delete NAME`
removes the VM's snapshots with it, `rename` keeps them, and `clone` does not copy them. Design
and measurements: [vm-snapshots](../../docs/research/vm-snapshots.md).

### Using the CLI from scripts and agents

Every command follows the same rules, enforced by `tests/unit/manager/test_manager.py`:

- **Output.** The result goes to stdout; progress and warnings go to stderr. With `--json`,
  which every command but `shell` takes, stdout is one JSON document. `vnc password set` and
  `reset` give the password's file, never the password; only `vnc password show` prints it.
- **Text.** Without `--json`, `list` prints aligned columns under a header row, `show` and the
  config commands one `KEY: value` line each (a nested table's keys joined with a dot; `-` for
  none). No colour.
- **Exit status.** 0 when it is done, 1 when the operation fails, 2 for a usage error (an unknown
  command or option, a missing argument, a group without its verb, a wrong order).
- **Errors.** Without `--json` an error is one line on stderr, `beanjar: MESSAGE`. With `--json`
  it is one JSON object on stderr, `{"error": MESSAGE}`, with `"key"` when it concerns one setting
  and `"usage": true` for a usage error; stdout stays empty.
- **No prompts without a terminal.** Only a terminal on stdin is asked anything (a VNC password).
- **Version.** `beanjar --version [--json]` prints the beanjar and `beanjar-guest` versions and
  commits (a checkout: the commit it holds, from git or the `source-identity.toml` a regression
  run writes), and the cross-host `protocol`.

### Native screensaver

`beanjar screensaver start|stop NAME [--timeout DURATION]` control the native screensaver through
the initramfs root console; they need neither a viewer nor root SSH. Completion requires both the
native power state and SAM's actual screensaver window types; an accepted launch alone is
insufficient. The timeout leaves margin for cold Flutter fallback startup.

This path is verified on webOS 25 (10.3.1) only. If native Ready persists for five seconds with
no screensaver window and the video-ad app has exited, the helper launches the real builtin
`com.webos.app.screensaver` once, and `stop` can recover that Ready state, request native
screen-on, then close only the builtin screensaver normally and wait for its window to disappear.
Overlapping helper commands are refused; unsupported API schemas, other power states, unrelated
transitions and API errors fail explicitly. The VM must be running webOS, outside standby, pause,
startup and pending shutdown. These commands do not change automatic stop/power behavior or
ad/privacy settings. Measurements: [W22O screensaver ready](../../docs/research/w22o-screensaver-ready.md).

## Several machines

One `beanjar` can drive the VMs of other machines over plain SSH. Nothing runs on the other
machines but their own `beanjar`: no server and no daemon. A remote call is the system `ssh`
running `beanjar COMMAND ... --json` there, whose JSON is read here; there is no remote viewer
(use `beanjar vnc start`). Requirements: key-based (non-interactive) ssh login to each host, and
`beanjar` installed on it and on the `PATH` of a non-interactive login, of this machine's
protocol. Hosts are added with `beanjar host add --help` (`ssh://[user@]host[:port]`, where
`host` may be an alias of `~/.ssh/config`; the host must be in `known_hosts` already, since ssh
never asks); a host's `--remote-library` makes every command sent to it carry `--library PATH`.

**Versions and protocol.** A command sent to a host runs that host's code, which may be another
commit's than this machine's. Before it, `beanjar` asks the host's `beanjar --version --json`
(kept for 60 seconds in the shared connection's directory; a host that does not answer within 10
seconds is skipped for the minute) and compares it with its own. Each difference is one
`beanjar: warning: ...` on stderr naming both versions and the command that fixes it, and with
`--json` an item of a `drift` array; a difference never stops the command. What crosses between
two machines' beanjars is one numbered protocol (`compat.PROTOCOL`, `protocol` in `beanjar
--version --json`; [manager](../../docs/dev/architecture/manager.md#the-protocol-between-hosts)),
and the two must match: a host whose number is another, or that has none, is refused before
anything runs there, naming which side to update (`list` leaves it out with the line as its
warning). `beanjar host show NAME` shows a host's version, drift or refusal.

**SSH.** Calls share one connection per host (`ControlMaster`, `ControlPersist=60`, the control
path in `$XDG_RUNTIME_DIR/beanjar-ssh/`), with `BatchMode`, a 5 s connect timeout and a 15 s
keep-alive limit, so no call waits on a dead connection. The remote's stderr is passed on, each
line prefixed `HOST: `. A remote exit status of 0, 1 or 2 is ours; ssh's own failure (255) and a
missing `beanjar` (127) are an error naming the host.

**list.** With hosts configured, `list` asks every host in parallel (as `list --local`, its own
VMs only, so a machine reached both directly and through another host is listed once) and lists
this machine's VMs first. Text has a `HOST` column first; `--json` rows always have a `host` key
(`null` for this machine's). A host that fails is a `beanjar: warning: host NAME: REASON` on stderr
and its VMs are left out; the exit status is 0 unless every source failed. In a remote row
`library`, `unit`, `fw` and `run_dir` are paths on that host. `--local` asks no host and `--host
HOST` lists one.

**Addressing.** The commands that take a VM take `NAME` or `HOST/NAME`; `local/NAME` is this
machine's. A bare `NAME` is looked up on this machine and on every host (a read-only `config show
local/NAME`, in parallel), so a duplicate is never hidden: found in one place, the command runs
there; in several, it is an error listing the `HOST/NAME` forms; nowhere, `no VM named NAME`.
With `--library DIR` given, a bare `NAME` is that library's VM and no host is asked. A host that
cannot be asked is warned about and left out, so with a host down a bare name still works but is
not proven unique. The same subcommand then runs on the host as `local/NAME` with the same
options (without `--library` and `--repo`, which are this machine's paths), and its stdout,
stderr and exit status are relayed. Exceptions:

- `show` always reads the host's JSON and adds `host`; its `dir`, `identity`, `ssh.*`,
  `inspector.password_file` and `vnc.password_file` are paths and commands on that host.
- `screenshot HOST/NAME FILE` runs `screenshot NAME -` there (the PNG alone on stdout) and writes
  `FILE` here.
- `vnc password set HOST/NAME [FILE]` reads the password here and sends it on the remote's stdin,
  never as an argument.
- `viewer open` and `viewer close` of a remote VM are refused, pointing at `beanjar vnc start
  HOST/NAME`.
- `ares-TOOL`, `shell`, `io usb attach --device|--camera|--image`, `io mic play` and `io tuner
  map|unmap` run here and reach the host through forwards of its shared ssh connection (see each
  section).
- `create`, `key model set NAME FILE` and `identity authorized-keys add NAME --mine` are local
  only for now (a directory, a file, the keys of this machine): they refuse `HOST/NAME`.
- `clone SRC DEST` takes a `HOST/NAME` for either and runs here, asking the hosts' `beanjar show`
  and copying over their shells.

## GUI

`python3 -m beanjar_ui.manager [--library DIR] [--ui-dir DIR]` is a libadwaita window laid out
like VirtualBox or GNOME Boxes: the VM list in a sidebar, the actions for the selection in the
header bar and the list's context menu, and beside the list the details (Summary, Console, Output).
New VM and Settings have a page per category. What it shows, for users, is in
[docs/user/vms.md](../../docs/user/vms.md); the code is `host/ui/beanjar_ui/manager/` and
`host/ui/data/manager/*.blp` (Blueprint layouts, templates of the classes in `widgets.py`; the
host build compiles them into `build/manager/beanjar.gresource`). To try out an edited layout
without a build, give the GUI the directory of `.blp` files, which it compiles at start with
blueprint-compiler (`--ui-dir host/ui/data/manager`).

Behaviours worth knowing:

- Shut Down… asks how, as VirtualBox's close dialog does: "Send power-off signal", the default, or
  "Unplug (may lose data)" (`stop --unplug`). Whether the guest can take the signal is read from
  QMP and the micom's `run/micom-status` (Stopping a VM); where it cannot, the signal's radio is
  greyed out and says why, and Shut Down runs `stop`, which syncs the disks and stops the VM
  instead. With the signal the window runs `stop --no-fallback`; if the VM has not powered off in
  time, or webOS refused the call, the window asks whether to wait longer or unplug it. Closing
  the window or a viewer never stops a VM.
- Start is greyed out, with the reason as its tooltip, when the host's free memory does not cover
  the selected VM. The viewer is its own process, so it and the VMs outlive the window, which
  finds them again from their pidfiles.
- The window follows the library whoever changes it (the CLI, an agent, another window, a
  `vm.toml` edited by hand): file monitors on `vms/` and each VM's folder and `run/` trigger a
  refresh, and a timer refreshes anyway every 5 s. A VM whose `vm.toml` does not read is listed
  with the reason, and only Delete and its folders are offered. Below the library's VMs,
  "Running Elsewhere" lists, read-only, the VMs up in `beanjar.slice` that are not the library's,
  as `list --all` does.
- A layer in the VM's `layers` that has no `layer.toml` is shown, but Save refuses it until it is
  switched off; `create`, `set`, Save and the launcher refuse a selection that breaks a layer's
  rules ([layer metadata](../../docs/dev/architecture/firmware-targets.md#layer-metadata-layertoml)).
- A New VM that extracts or copies runs in the background (`python3 -m beanjar.vm.create`, the
  GUI's own; Cancel cancels it); after a failure or a cancel nothing is left.

### Homebrew Channel

The `hbchannel` layer makes a VM a rooted TV with Homebrew Channel installed and elevated, for
testing real apps: the app is a developer app, as on a rooted TV, and its service runs as root.
Its SSH server is root SSH on `127.0.1.N:6622` (`SSH_PORT`), with the VM's own keys. The layer is
built once per Homebrew Channel release: `layers=normal,devmode,hbchannel@0.7.3` picks one, plain
`hbchannel` is the default, and an unknown version is refused with the list. HBC can update itself
in the VM as on a TV; a newer copy there then stays whatever the layer's version, until `beanjar
wipe`. It needs `devmode` (HBC installs apps through developer mode's `dev/install`) and cannot be
combined with `rootssh` (both are the guest's port 22); its `layer.toml` says so, and `set` and
the launcher refuse a selection that does not follow it. Its root telnet is not forwarded, and
HBC's placeholder password is not set, since the keys are provisioned
([firmware targets](../../docs/dev/architecture/firmware-targets.md#homebrew-channel-hbchannel)).

### MITM inspector in the manager

The Summary of a VM whose network is mitm has a Traffic Inspector card: that VM's own mitmweb
(each such VM runs one, on its own port and with its own password; only the CA certificate it
signs with is the library's). A link lan VM's inspector is also on its LAN address, but Open in
Browser uses the VM's own address ("On this host"), since the host cannot reach its own macvlan
children. The endpoint comes from the running QEMU's environment, so custom ports and settings
edited during a run do not point the window at another service; an inspector that does not answer
cannot be opened. The folded details say which mitmproxy the inspector runs, or why it cannot and
how to install it.

### VNC in the manager

While `beanjar vnc start` serves the selected VM, its Summary has a VNC card with the address,
Copy Address and Open (the system's vnc:// handler), and the password folded under it. The window
does not start VNC itself.

### Web viewer

`beanjar-web` (package `beanjar-web`, or `host/web/bin/beanjar-web` from the checkout) serves the
VMs in a browser (`beanjar-web --help`; [web viewer](../../docs/dev/architecture/web-viewer.md)).
It starts VNC for a VM itself and shows the manager's refusal while the GTK viewer holds it, and a
VM on another host works the same way, over the manager's ssh.

### VM Summary

The Summary (`host/ui/beanjar_ui/manager/summary_ui.py`; what it shows, for users, is in
[docs/user/vms.md](../../docs/user/vms.md)) opens with four stat tiles and the TV's picture, which
is `beanjar screenshot NAME - --frame 384x216` while the VM runs and `--last` once when it is off,
refreshed at most every 5 s and only while the Summary is shown, the window is active and no
viewer is open. With neither a viewer nor beanjar-vnc running, each screenshot runs a headless
viewer for about 3 s (cost: [viewer chrome](../../docs/research/viewer-chrome.md)). Clicking the
picture opens the viewer, or sends an open viewer SIGUSR1, which it presents its window on.
