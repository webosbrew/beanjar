# Beanjar Viewer

Beanjar's desktop viewer (application ID `org.webosbrew.beanjar.viewer`): a GTK 4 window for QEMU's
D-Bus display (docs/dev/architecture/viewer.md). For a local VM it runs **on the QEMU host**:
imported dmabuf file descriptors cannot cross SSH or another machine. For a VM on another
registered host, `beanjar viewer open HOST/NAME` runs it here with `--vm HOST/NAME`: the picture
is the host's beanjar-vnc's H.264, decoded by the core (libavcodec, the hardware decoder first),
the sound its Opus, the input its RFB and remote pipe, all through the manager's ssh
(docs/dev/architecture/viewer.md, "A VM on another host"; `--bitrate`, `--hwdec`, and
`--latency-probe MS`, which measures the picture's round trip). The guest picture is drawn
in a `GtkGLArea` by the viewer's C core (`libbeanjar-viewer-core.so`: the D-Bus listener, the OSD
over the video windows, LG's cursor, decoded-media presentation, audio, input); the window around
it (libadwaita), a status bar and the TV remote in a window of its own, is Python with PyGObject
(`beanjar_ui/viewer/`). Audio plays through SDL audio. The same core without a window,
`viewer-headless` (SDL's offscreen driver), serves the tests and scripts.

## Build and run

The viewer is part of the host build (`scripts/build.sh host`, docs/dev/guides/build.md), which
publishes `build/viewer/`: `beanjar-viewer` (the launcher), `beanjar_ui/viewer/`,
`beanjar-viewer.gresource` (the layouts), `libbeanjar-viewer-core.so` and `viewer-headless` (each
replaced by a rename, so a running viewer is not disturbed). The build dependencies are in
`packaging/debian/build-deps/host.control` and `host/viewer/meson.build`; SDL 2.26 or newer is
required, and the window needs GTK 4.12 and libadwaita 1.7 or newer for Python, at build time too,
for its layouts; without them the viewer builds and runs headless only. The viewer core links the
private FFmpeg of the host build (`ffmpeg-helper`, `packaging/vendor.toml`) to decode a VM on
another host.

```sh
LAYERS=normal,gl DISPLAY_BACKEND=dbus host/scripts/vm-launcher start
build/viewer/beanjar-viewer "unix:path=$(readlink -f build/sockets)/dbus.sock" --remote
```

Run the last command in the host desktop session (Wayland or X11); the VM itself remains headless.
`beanjar-viewer` runs `viewer-headless` in its place for `--headless`, `--replay`,
`--screenshot`, `--screenshot-every`, `--osd-alpha`, `--no-osd` and `--capture-sink` (the capture
relay's on-demand viewer, `host/core/beanjar/display/capture_relay.py`), before anything imports
GTK, so hosts without GTK run every test.

## The window and its input

A libadwaita window in the dark style: a compact header bar with the VM's name and firmware
between the remote's **Back**, **Home** and **Settings** keys (sent as the remote's IR buttons)
and **Save Screenshot** (the guest picture only), **Fullscreen** and the **Remote** toggle; the
picture; the status bar. F11 toggles fullscreen; like the Menu key, F11 is not sent to the
guest. Nothing in the chrome takes keyboard focus. The TV image always keeps its aspect ratio,
with black bars, and input coordinates use the displayed image rectangle, including HiDPI scaling;
clicks in the bars are ignored and an active drag clamps to the image edges. Resizing the viewer
does not change the guest resolution.

- Mouse movement, buttons and the vertical wheel go to the tablet.
- Every key but F11 and Menu goes to the guest, taken before GTK's own handling (a capture-phase
  key controller on each of the viewer's windows), so Tab, Space, Enter, F10 or Alt never move
  focus, press a button or open a menu. The keys for the remote's own functions are the remote's
  buttons, sent as its IR (see "PC keyboard"): Home or Super is HOME, Escape is BACK, the volume
  and mute keys are VOL and MUTE. Every other key is a keyboard key, on physical US keyboard
  positions (the evdev code: the hardware keycode - 8). Desktop shortcuts intercepted by the
  compositor or window manager cannot reach the viewer; Home avoids the usual Super-key conflict.
- Held keys and buttons are released on focus loss and exit.
- The viewer draws LG's cursor itself (libim's stock artwork, animations, hotspot and visibility)
  on top of the OSD and the video, scaled with the picture. While the host pointer is over the TV
  image the cursor is drawn at that pointer, so it moves with no guest round trip; otherwise it
  stays where libim last put it. Screenshots include it. It is not drawn while the TV is in
  standby (see **Standby**).
- Over the displayed TV picture, the desktop pointer is a transparent 1x1 texture cursor, even
  when webOS hides its cursor or the cursor channel is disconnected; the normal host pointer
  remains over black bars, controls and the remote. Only `webos.cursor` supplies displayed
  cursor pixels; QEMU `CursorDefine`/`MouseSet` calls are acknowledged and ignored.

The cursor is the guest's cursor plane: LG's gm puts libim's frames on it, and the soc layer's
libdile_gal (`guest/layers/soc/h13`) sends its picture, visibility and libim's position through
the `webos.cursor` virtio-serial port to `cursor.sock`. Only one viewer can own this connection
(`--cursor-socket PATH`, the launcher's `CURSOR_SOCK`). Stereo cursor modes are not implemented,
and no firmware cursor assets are bundled.

In RealVNC Viewer, a local fallback dot shows when the remote cursor is invisible: set
`DotWhenNoCursor=FALSE` and keep `UseLocalCursor=TRUE` in the connection's Properties, Expert (the
latter's `FALSE` displays both cursors; the
[RealVNC parameter reference](https://help.realvnc.com/hc/en-us/articles/360002254618-RealVNC-Viewer-Parameter-Reference)).

## Layouts

The static layout of the windows is in Blueprint files, `host/ui/data/viewer/*.blp`, each the
template of a class in `host/ui/beanjar_ui/viewer/` (`@Gtk.Template`;
`tests/unit/ui/test_viewer_template_ids.py` checks that their ids and handlers agree); the Python
fills in the TV picture, the remote's keys, the status bar's numbers and all behaviour. The host
build compiles them with blueprint-compiler into `beanjar-viewer.gresource`, which checks every
widget and property against the installed GTK, so a layout that needs a newer GTK than the
host's does not build. To try out an edited layout without a build, pass `--ui-dir
host/ui/data/viewer` (or a directory of compiled `.ui` files); it compiles the `.blp` files at
start.

## Status bar

Along the bottom, refreshed once a second; each field's LED is lit when its counter moved, and
hovering a field says where the number comes from, or why there is none. The sources are in
`host/ui/beanjar_ui/viewer/stats.py`; what is not obvious:

- **CPU** is QEMU's CPU time as a percentage of one host CPU (as `top`); **GPU** is the busiest
  engine of the VM's host GL, from the kernel's DRM fdinfo (`host/core/beanjar/display/gpu.py`);
  **Disk** is QMP `query-blockstats` on the viewer's own QMP socket, `viewer-qmp.sock`; **Net** is
  `tap0` in QEMU's network namespace, so mode=direct and link=off have no host-side counters.
- **Memory** is one meter of the guest's own memory: its RAM in use from the virtio-balloon's
  statistics, and where the guest has swap (webOS 6 and later) a second bar from the initramfs's
  `virtio-meminfo` (the `webos.memory` port). The tooltip also gives what the VM holds on the
  host: its unit's `memory.current` against what the admission reserved for it, or without the
  unit's memory controller (`VM_SYSTEMD=0`, or a kernel with `cgroup_disable=memory` as the
  Raspberry Pi's) QEMU's `VmRSS` and `VmSwap`.
- The pid is the launcher's `qemu.pid`, looked up in the run directory that the D-Bus socket's
  directory links as `run/`, and `viewer-qmp.sock` sits next to the D-Bus socket (`QEMU_PIDFILE`,
  `VIEWER_QMP_SOCK`). A VM started otherwise shows `-` with the reason. `--no-statusbar` hides the
  bar, and with it the device buttons.

**Device buttons** (`beanjar_ui/viewer/devices.py` without GTK, `devices_ui.py` the popovers):
**USB** on every library VM, **Sound** where the VM presents a sound bar bus or the microphone,
and **Tuner** where it presents the tuner; each popover is the `io usb`, `io soundbar`/`io mic` or
`io tuner` commands of the manager ([manager README](../core/README.md)). What a VM presents is
the core's capability rule (`beanjar/firmware/capability.py`;
`docs/dev/architecture/firmware-targets.md`), as its launch recorded it while it runs
(`run/capabilities.json`). The viewer reaches the VM only by running `python3 -m beanjar --library
L ... local/NAME --json` on a worker thread, never on the main loop. A popover reads the VM's
state when it opens: nothing polls. The camera and a host USB device are `io usb attach` children
the viewer owns; detaching one, or closing the viewer, sends them SIGTERM (then kill after 5 s).

**Standby** (Quick Start+, docs/dev/architecture/suspend.md): the same QMP connection asks
`query-chardev` each second; while the guest holds its `webos.standby` port open, the TV is in
standby. The keys still go to `ir.sock`, where the micom's always-on part on the host
(`beanjar/devices/ir_relay.py`) drops them and wakes the guest on POWER; the host also stops the
VM while the guest's SoC is down and continues it at the wake. The picture is black and LG's
cursor is not drawn in standby, and also in the micom's warm standby (`micom-status` `power=2`:
webOS's Active Standby after Power Off, the SoC running), as the guest never sends its hide. After
the wake it is what the guest last sent.

## The TV's own key and front LED

On a model with a local key (the set's own button), the header bar starts with it, left of Back.
Its power icon mirrors the set's front LED: red when lit, the normal icon colour when off or
unavailable, with no glow. The launcher decodes the model's `tv.model.localKeyType` from the
board's `ToolOpt=` as the firmware itself does (`lls.local_key`) and writes it to `vm-info.toml`
as `local_key`:

- webOS 22 on (release 7): with the firmware's `etc/factorymanager/db/optionTable.json`;
- webOS 5 and 6 (jhericurl, kisscurl): with factorymanager's tool option layout
  (`factorymanager.db.tooloption.json`, `toolOpt4.localKey`) and `LOCALKEY_TYPE_STRING_ENUM`;
- webOS 3.4 to 4.5: with where tvservice reads it, `nvm.local_key` of the release file in
  `guest/targets/release/`; webOS 1 and 2 have no such option and map the key as a joystick only.

On the default targets (as decoded) it is onekey on W18R, W19P and every webOS 5 and later
target, and joystick on WT1H, W15M, W16R and W17H. None decodes ninekey or sevenkey, and no
firmware here has a value for "no key"; the key is hidden only where nothing is decoded.

- **onekey** (the W22O C2): one button; a click is a short press, holding it a long press. The
  viewer sends only the button's edges (`wv_local_key`, records with `WEBOS_LOCAL_MAGIC` on
  `ir.sock`, include/webos-ir.h); lgemu's micom tells a short press from a long one (1 s,
  `lgemu.local_long_ms`), as the set's micom does, and reports them as its local key events, not
  as IR (guest/kernel/modules/lgemu/i2c.c, "the local key"). With the set on, a short press opens
  the firmware's one-key menu (`com.webos.app.tvhotkey`) and moves its focus; a long press
  chooses the focused item.
- **joystick, ninekey, sevenkey**: a popover with up, left, press, right and down, the micom's
  codes 0x00-0x03 and 0xEA. The codes are channel up and down and volume up and down (920-923,
  measured on W17H), and the press opens the Local Control Panel; held, it powers the set off.
  Which physical direction sends which code is not in the firmware: up and down as channel, right
  and left as volume is inferred from LG's usual joystick layout and not verified on a set.
- **In standby**: in the micom's warm standby with the SoC running the key goes to the micom,
  which reports it (unlike the remote's keys); with the SoC suspended (Quick Start+) it wakes the
  SoC, as the remote's POWER.
- **The front LED colour** reads `micom-status` next to `qemu.pid` each second: the guest's micom
  state, a line at each change (`beanjar_ui/viewer/stats.py`, `front_led()`). Off while the set
  is on; red in standby with the standby light setting on; off when that setting is off; an
  unwritten setting uses the micom's default, on. The CSS classes `led-red`, `led-off` and
  `led-unknown` carry the state, and the tooltip says `Front LED: unavailable` when there is no
  micom state (no QEMU).

## TV remote

`beanjar_ui/viewer/remote.py` provides firmware-specific LG remotes and the shared service
remote; their data (keys, colours, IR codes) is `host/core/beanjar/devices/remote_layouts.py`,
without GTK, which the web viewer's remote also draws. For an instance with `vm-info.toml`, the
chin menu offers only its **webOS Remote**, **NetCast Remote**, **SimpleSmart Remote** or
**Japanese Remote** (a webOS board whose broadcast is ARIB), plus **Service Remote**. The choice
lasts for the viewer's run; there is no viewer settings file. `--remote-layout
auto|normal|netcast|simplesmart|japan|service` selects the initial layout; an incompatible
explicit choice is refused when the firmware is known.

The header controls and Home/Super shortcuts follow the firmware, even while its service remote
is selected. NetCast's dashboard control uses `0x42`; webOS and SimpleSmart use their existing
Home key; the legacy platforms label the settings control Menu. SimpleSmart keeps the normal IR
mapping used for its successful launcher test ([SimpleSmart](../../docs/dev/architecture/simplesmart.md)).

- **Japanese**: the webOS remote with a Japanese (ISDB) remote's keys, for an ARIB board. LG's
  physical Japanese remote has not been found in public sources, so the keys are placed on the
  normal remote rather than copied from one.
- **Service**: LG's factory service remote, "Factory SVC Remocon" MKJ39170828, measured from a
  photo of it.
- NetCast codes come from LM14 US 04.11.18 RELEASE; unresolved APP/* and ENERGY SAVING labels
  are inactive.

All are scaled with the panel, with the theme's symbolic icons (Adwaita) and a text fallback. The
colours follow photos of the real remotes, sampled and rounded to a small palette (the constants
at the top of `remote_layouts.py`).

- It is always a window of its own, "Remote", or closed; it is never docked into the TV window,
  which keeps the picture and the status bar only and never changes size for it. The header bar's
  Remote toggle and the PC Menu key show and close it; `--remote` shows it at start. Each show
  builds a new window and each close destroys it (a merely hidden GTK 4 window keeps its Wayland
  surface, and WSLg leaves a stale window). On X11 it first appears right of the TV window and
  then where it was last closed; on Wayland the compositor places it.
- The window is an independent toplevel, not transient for the TV window (a click on the picture
  can put it behind the TV window while its toggle still says shown), and 1.125x as tall as the
  picture, following the picture's size. The Remote toggle is on exactly while the remote is on
  screen. It is shaped like the physical remote: no title bar or frame, transparent around the
  body, and clicks in the transparent corners go to whatever is under them (the window's input
  region is the body); drag the body anywhere but a key or control to move it. Transparency needs
  a compositor: under a bare X server (Xvfb) the corners are drawn black.
- The chin holds the window's own controls, drawn faint like a printed logo so they are not taken
  for TV keys; they never send anything to the guest: the right one closes the window, the left
  one opens its menu (the layout choice, and **Place Next to TV** on X11 only).
- Escape (not sent to the guest while that window has focus) and closing the window from the
  desktop close it. Keys typed while it has focus still go to the guest, except Escape.
- Mouse-down on a button sends the button down, mouse-up (anywhere; the press holds the pointer)
  its release, so holding a button is a long press: the micom repeats it. Focus loss, hiding,
  switching layouts and exit release what is held.
- Buttons WT1H has no key for are drawn dimmed and send nothing (a click prints why).
- `--remote-preview OUT.ppm [--remote-layout ...] [--remote-press KEY]` renders only the remote,
  with no VM. It needs a display: `xvfb-run -a` in scripts (with `GDK_BACKEND=x11` where
  `WAYLAND_DISPLAY` is set).

### Key codes

Every button is a button of an LG infrared remote: NEC coding, custom code 0x04, and a data code
per button (`remote_layouts.py`; openlgtv's OPENRELEASE `include/keys.h` lists LG's). The Linux
key each code makes on WT1H and the Qt key after it are recorded in
[the WT1H bring-up](../../docs/research/wt1h-bringup.md), with the codes that WT1H drops (the
dimmed keys belong to later remotes), and `tests/regress/input/check-ir.py --keys` checks every
key of a layout on a live guest. The Japanese remote's broadcast-type keys and 11 and 12 are
extended codes, two bytes `0xDB N` instead of a code and its complement
(`include/webos-ir.h`, `WEBOS_IR_EXT`); the host writes them as `0xDB00 | N`, which `beanjar
remote press` and `remote pipe` take as numbers too (`0xdb30`). As on the real remote, 11 and 12
are sent for the broadcast type selected last, terrestrial before any. Digit keys are pressed by
code from the CLI, since a number there is a code: `remote press NAME 0x11` for 1. tvservice
drops the direct-input keys of inputs the model lacks before injecting anything
(`_MICOM_CheckInvalidDiscreteKeyValue`).

### Delivery path

The viewer's core (`ir.c`) writes each button edge as a 4-byte record (`include/webos-ir.h`;
a Japanese remote's extended code is an `'E'` record) to `ir.sock` next to the D-Bus socket
(`--ir-socket`, the launcher's `IR_SOCK`), the chardev of the `webos.ir` virtio-serial port. In
the guest, the initramfs's IR pump (`guest/initramfs/src/virtio-ir.c`) copies the port to
lgemu.ko's micom model (`guest/kernel/modules/lgemu/i2c.c`), which queues the micom's own events;
MICOM_Task reads them with its 40 ms poll over the I2C bus (WT1H: I2C ch 2, slave 0x52, command
0xC0, 3 bytes): `02 code ~code` for a button down, `0A code ~code` for its release, and while it
is held `03 code ~code` (an extended code `DB N` in place of `code ~code`), first 500 ms after the
press, then every 108 ms (the NEC repeat frame rate). tvservice checks the code, maps it, and
injects the Linux key on its own uinput device `LGE RCU`, which libim reads, as on the set. It
also only hands keys to the UI while the micom reports the power state on (0xB1 = 3), and it
passes repeats only for OK, the arrows, VOL, PAUSE, REWIND, FASTFORWARD, CH and the colour keys.
The port works with a stock QEMU (the Pi's): no QEMU key codes are involved.
`tests/regress/input/check-ir.py` checks the path on a running VM.

### PC keyboard

The mapping is `host/ui/beanjar_ui/viewer/keys.py`: Super (either) and Home are the remote's
HOME, Escape is BACK, the volume and mute keys are VOL+, VOL- and MUTE, Menu (the Application key)
is not sent and shows and hides the remote, and every other key goes to QEMU's virtio keyboard
(D-Bus `Keyboard`). The keyboard is not a remote in the guest: nothing grabs or remaps it, and
libim reads "QEMU Virtio Keyboard" as a HID keyboard, as a USB keyboard on a TV. Only the remote's
own functions go the remote's way, so that Home, Back and the volume behave as the remote's
buttons do (Home opens the launcher, the volume goes through tvservice to PulseAudio).

## Audio

With `DISPLAY_BACKEND=dbus`, the launcher gives the guest a playback-only `virtio-sound-pci`
backed by QEMU's D-Bus audio (`AUDIO=dbus`, the default with that display): 44.1 kHz s16 stereo,
fixed, 10 ms per message. `host/viewer/core/audio.c` registers an
`org.qemu.Display1.AudioOutListener` and queues the PCM to SDL.

- The SDL queue starts playing at 40 ms (prefill). QEMU has no backpressure, so past 150 ms whole
  10 ms chunks are dropped until the queue is back at 60 ms; a stalled viewer costs one skip, not
  growing latency. A queue that runs dry while the stream is enabled counts an underrun and waits
  for the prefill again. `SetEnabled(false)` lets the queue drain, so the end of a sound is not
  cut off.
- `SetVolume` is applied to s16 and f32; virtio-sound only ever sends full volume. The guest's
  volume is set in PulseAudio (`tv.sound` stub).
- `--no-audio` skips the listener, `--audio-wav FILE` records exactly what QEMU sent, before
  volume, and `--headless` plays nothing unless `--sdl-audio` is given as well. On exit it prints
  the `audio:` counters.
- This device and the media mix's are opened from different threads, and SDL 2 does not guard its
  audio init or device open against that, so both go through `core/sdl-audio.c`, which
  serialises them: unguarded, a guest already playing media when the viewer connects crashed it
  in `SDL_InitSubSystem`.
- A VM without D-Bus audio prints `audio: none (...)` and the viewer carries on.
- Capture (microphone) is not implemented: QEMU 10.0's D-Bus capture is unsafe without an In
  listener, and the guest card has no capture stream.

The headless check is `tests/regress/audio/check-audio.py` (header, FFT peak, RMS, duration,
silence gaps; `--make-tone` writes a test WAV; its docstring has the recipe). SDL 2's disk driver
(`SDL_AUDIODRIVER=disk`) sleeps a whole number of milliseconds per 512-frame buffer, so it
consumes 5 % fast and the viewer correctly reports underruns; `SDL_DISKAUDIODELAY=12` makes it
slightly slow, which the queue absorbs over a short test.

## Video

`video.c` reads the guest's media-window table through the VM helper at `video.sock` next to the
D-Bus socket (`--video-socket`, `VIDEO_SOCK`). The writer is LG's tvservice, through the video
scaler HAL of `guest/layers/soc/h13`: one context per scaler window, `MAIN` or `SUB`, with the
scaler input it is connected to (`include/webos-video.h`).

The decoded output comes from the per-VM `media-helper` at `media-<n>.sock` (`--media-socket
PREFIX`, `MEDIA_SOCK`); the helper owns QEMU's `webos.media.0`..`7` compressed ports and all
FFmpeg decoding and resampling, and the helper/viewer boundary is the versioned `SOCK_SEQPACKET`
protocol of `include/host-media.h`. Scheduling, GL conversion and composition and PCM playback
remain in the viewer. The helper continues decoding without a viewer and retains a current
picture for attachment or relaunch, including while paused. The transport and lifetime contract
is in docs/dev/architecture/video.md. `MEDIAHUB=0` turns decoding off (`vm-info.toml` has `media
= "off"`, which the core takes as `--no-media`).

- A connected, not muted context with a window shows the decoded picture of the video stream on
  its input, stretched to the window, scaled like the OSD and under it, so it shows only where the
  OSD is alpha 0. Without a picture (none yet, between streams, a codec the helper cannot decode)
  the window is black, as on a TV. Only with decoding off does it get the checkerboard, marking
  video that is not decoded. Live TV's windows come as muted. `fullScreen` windows are 1920x1080.
- Pictures and samples are presented at the guest pipeline's clock (base time + running time),
  mapped to the host's monotonic clock; a paused pipeline freezes the picture, a seek shows the
  prerolled frame, the last picture stays after EOS until the window goes.
- The helper defaults to `--hwdec auto` (the VM's `hwdec` setting). Viewer `--hwdec
  auto|none|TYPE` sends a preference which the helper acknowledges for the next codec-open
  boundary; a software-only helper (`hwdec=none`) refuses any preference but none, and the viewer
  logs `refused: software only (hwdec=none)`.
- Media audio arrives already decoded as 48 kHz float stereo and plays through its own SDL
  device, next to the guest's PulseAudio stream (the OS mixes the two); `--media-latency MS` is
  the output latency to compensate. Headless without `--sdl-audio`, or when no device opens, a
  thread consumes it in real time instead, as `--media-silent` does in a window. Compressed data
  always flows at standard volume; the TV's master volume and speaker mute apply to the final mix
  and to the guest's own sound, which the guest's card plays at full scale: the viewer is the
  amplifier. The gain the firmware set (lgemu.ko's `snd.c`) comes as a line at each change in
  `sound-status` beside the bus socket (`--sound-status PATH`), and the VM's `tv_volume`
  (`run/tv-volume`; `--tv-volume follow|ignore` fixes it) says whether the level applies or only
  the speaker mute. The viewer's virtual AMP (`--media-volume`, `--media-mute`) multiplies on
  top.
- A session of the TV's digital output (`webos_media_open.output`
  `WEBOS_MEDIA_OUTPUT_DIGITAL`) comes in its own channels and is never played or mixed: the
  player drains it at the presentation clock, and the headless one records it with
  `--media-wav-digital PREFIX` (docs/dev/architecture/viewer-audio.md, "The TV's digital
  output").
- The helper's `RUN_DIR/media/media-helper.log` records codec selection, lifecycle and decoder
  statistics; the viewer records window changes and presentation reports (`present N video
  session=S: ...`). S is the helper's session number for the port (it moves on at every OPEN and
  CLOSE), so one stream's decode and present lines join on port and session. Tests read both
  logs rather than treating presentation counters as decoder work. `WEBOS_MEDIA_PROBE=1` logs
  when a white frame is picked for display and when a beep's first sample is due at the output.

Checks: `tests/regress/video/check-media.sh` and `tests/fakes/fake-media.py` (fake guest
compressed streams through an owned real helper; no VM needed besides a display).

## Rendering

The window's `GtkGLArea` asks for a GLES context, which GTK 4.18 makes with EGL on Wayland and
X11 alike (dmabufs are imported on EGL only; on a GLX context, `GDK_DEBUG=gl-glx`, the
Unix.Map path below still works). The core draws the scene into the area's framebuffer in GTK's
`render`; D-Bus scanouts arrive between renders, and the core asks the area to make its context
current first, then asks for a redraw. Frames are paced by GTK's frame clock.

The listener imports scanouts with `EGL_EXT_image_dma_buf_import` and their DRM modifiers on the
same GPU as QEMU. Each update is copied on the GPU into a viewer-owned texture before
acknowledging QEMU, so resize/expose redraws cannot race with reuse of a shared scanout. There is
no CPU readback in normal rendering. Basic 32-bit pixman Scanout/Update is supported for the boot
display before the GL scanout appears.

The listener also implements `org.qemu.Display1.Listener.Unix.Map`. `ScanoutMap` passes a memfd,
which the viewer maps read-only; each `UpdateMap` uploads the rectangle from it with
`glTexSubImage2D` before replying, since QEMU reads its next frame into the same memory once the
reply is in. Stock QEMU uses it only for 2D surfaces. The patched QEMU (beanjar-vendor's) also
sends GL scanouts this way when its EGL display cannot export dmabufs; the surface is
`a8r8g8b8`, so the OSD keeps its alpha and the video shows through as with a dmabuf.

The OSD is composited as premultiplied alpha by default (Qt Quick convention), over the video
windows; `--straight-alpha` is available for sources using straight alpha. D-Bus input calls are
asynchronous, with errors reported. A display disconnect closes the viewer; restart it after
restarting QEMU. It does not start or stop VMs. The D-Bus interface contract is in the installed
QEMU manual (`/usr/share/doc/qemu-system-common/interop/dbus-display.html`).

## Screenshots

`beanjar screenshot NAME FILE` asks the running window to save a PNG through
`org.beanjar.Display1.Screenshot` on the VM's bus, which a viewer window or beanjar-vnc serves
([design](../../docs/dev/architecture/viewer.md#screenshots-from-a-script)). Without a front end
it runs `--headless --screenshot OUT.ppm --screenshot-after MS`.

## Elements layer

**More > Show planes > Elements** (`--elements` at start) draws what screen recognition reads in
the TV picture over it, a debugging aid for tests that read the screen: a box around each element
in its kind's colour with its kind and text, and a line in the corner with the number of
elements, the measured reading rate and the age of the result shown. It is the window's own:
beanjar-vnc and VNC clients never show it, and it is not in Save Screenshot or `beanjar
screenshot`.

The reading is `beanjar elements`'s own (`host/core/beanjar/display/elements.py`, `read_screen`;
[manager README](../core/README.md#reading-screen-elements)) on the picture at 1280x720, so the
boxes are the elements a test gets from `beanjar elements NAME --json`. It runs in a thread
(`beanjar_ui/viewer/recognition.py`): a frame is taken only when the picture changed, at most 14
times a second, and only while no reading is in flight. The reading goes through the recognition
server (the manager README, "The recognition server"), else one textshot process per frame. The
layer costs the viewer CPU and the server's readings take about five cores, which slow the guest
on a busy host ([measurements](../../docs/research/textshot.md)). Boxes are not drawn while the
picture is turned to portrait. `--grab OUT.png --grab-every MS` saves the picture with the layer,
and each new reading's frame and elements, for comparison with `beanjar elements --from-png`.

## Headless validation

`viewer-headless` (run by `beanjar-viewer` for the headless options; `viewer-headless` prints its
options when run wrong, and `host/viewer/core/headless.c` documents the replay lines) has no
window and no chrome; SDL's offscreen driver creates an EGL context without opening a desktop
window. `--front-end` makes it the VM's front end, as the window and `beanjar-vnc` are: it serves
`org.beanjar.Display1`, so `beanjar remote press` and `beanjar screenshot` go through it
(scripts/regress's BML step, which has no other front end). `--hide-planes video,ui,cursor`
leaves those planes out of the picture and its screenshots (in a window, its More menu does so for
that window only; the guest's capture and `beanjar screenshot` always have all of them), and
`--osd-alpha` writes the guest's OSD as received next to each screenshot
(`tests/regress/video/check-hole.py` reads both).

The checks are in `tests/regress/input/` (`check-viewer.py` needs a booted VM and runs a
temporary QML probe inside it; `check-ir.py` checks the remote's path alone) and
`tests/integration/viewer/`; each file's docstring says what it checks. On a private Xvfb display
with no VM and no desktop interaction, `meson test -C build/host --suite viewer` runs
`check-cursor` and `check-gtk` (`tests/integration/viewer/check-gtk.py`, against
`tests/fakes/fake-qemu.py`, a stand-in D-Bus display that logs every input call).

SIGINT/SIGTERM: the first one ends the viewer cleanly (held keys released, counters printed); a
second one, or 5 s without the clean exit, ends it at once.
