# The viewer, VNC, the web viewer and the remote

A running VM's TV picture, sound and remote reach you through one front end at a time: the
desktop viewer (on the VM's host, or on this machine for a VM on another host), a VNC client, or a
browser through the web viewer. All of them need the VM's default `display=dbus`.

## The viewer

```sh
beanjar viewer open tv1 --remote
beanjar viewer close tv1
```

The manager window's **Connect** does the same.

For a VM on another host (`beanjar host list`), the viewer opens on this machine:

```sh
beanjar viewer open pi/tv1 --remote
beanjar viewer close pi/tv1
```

Its picture, sound and input come from that host through the same ssh connection as every
`beanjar ... HOST/NAME` command; nothing else needs to be reachable. The host composes the TV picture and
sends it as H.264, which this machine decodes, on its graphics card where it can; the host runs the
VM's VNC server for it, started for the viewer if it was not running and stopped again when the
viewer closes. `--bitrate KBITS` (100 to 50000, default 10000) caps the stream. Its status bar has
the connection's signal bars, whose tooltip gives the round trip and the pictures a second, the
host's own CPU, GPU, memory, disk and network figures for the VM (as for a VM on this machine;
`beanjar status pipe` on the host sends them, so a host on an older release shows none), and
the USB, Sound and Tuner buttons below, each only on a board that has that hardware. The buttons act on the VM on its host: a USB device, a disk image,
a sound file or a recording is read on this machine and sent to the host over the same ssh. The power button in
the header is the remote's power key; the set's own key is not sent. Measured from a ROCK Pi 4 on
the LAN, the picture follows the mouse about 34 ms later, the round trip. Only one viewer is open
per VM on this machine; a viewer open on the VM's own host refuses VNC, so close that one first.

- The header bar has the remote's **Back**, **Home** and **Settings** keys, **Save Screenshot**
  (a PNG in `~/Pictures`), **Fullscreen** (F11) and the **Remote** toggle (also the PC's Menu
  key). The status bar shows the guest's CPU, disk and network, and on its left the device
  buttons, each opening a popover upward: **USB** (every VM: the devices attached, each with a
  detach button, and plug in the virtual gamepad, the virtual camera, a disk image as a USB stick,
  or a USB device of this machine), **Sound** (every VM: **Follow the TV's volume**, the VM's
  `tv_volume`; on a board with a sound bar connection or the microphone also an on/off switch for
  the sound bar and its state, and a sound file to play to the microphone) and **Tuner** (on a board with Beanjar's tuner: the lineup, which channels carry a
  signal, a recording on a channel, and what the set is tuned to). They run the same `beanjar io`
  commands as the command line, and the devices the viewer feeds (the camera, a USB device of
  this machine) are unplugged when it closes.
- The mouse is the Magic Remote's pointer where the platform has one. The keyboard is a USB
  keyboard on the TV, except Home or Super (the remote's HOME), Escape (BACK) and the volume and
  mute keys.
- The picture keeps the TV's aspect ratio at any window size; `--size 960x540` sets the starting
  size.
- The TV's own volume and this computer's multiply: at volume 10 on the TV and 10 % here you
  hear about 1 %. With **Follow the TV's volume** off (`beanjar config set NAME tv_volume=ignore`,
  whether the VM runs or not) the TV's volume level is ignored and only this computer's volume
  decides; the TV's mute still mutes. The viewer, the headless viewer and `beanjar-vnc` (and so
  the web viewer) of a running VM follow a change at once.

The [viewer guide](../../host/viewer/README.md) has every option, the remotes of each platform
and the audio and video paths.

## VNC

With the `beanjar-vnc` package (or a checkout's host build), a VM's picture and sound are served
over VNC on its own address, port 5900, behind the VM's own password:

```sh
beanjar vnc start tv1
beanjar vnc password show tv1
beanjar vnc stop tv1
```

`vnc start tv1 --listen 0.0.0.0` (with `link=nat`) lets other machines connect; a `link=lan` VM
serves on its LAN address too. VNC and the viewer cannot run for the same VM at once. Clients
need RSA-AES authentication and may give any user name. See [beanjar-vnc](../dev/architecture/vnc.md).

## The web viewer

With the `beanjar-web` package (from a checkout, `host/web/bin/beanjar-web`), a browser shows the
VMs, their pictures (noVNC), their sound and a popup TV remote:

```sh
beanjar-web start      # a systemd user unit; prints the URL to open
beanjar-web status
beanjar-web stop
```

It listens on `127.0.0.1:8059` (a VM's Traffic Inspector on `8060`, an origin of its own, so
that the traffic it shows cannot act as you in beanjar-web), and the URL carries a token kept in
`~/.config/beanjar/web.token`. `--listen 0.0.0.0 --auth password` opens it to the LAN behind a
login page; `--certificate` and `--key` serve HTTPS; `beanjar-web enable` keeps it across reboots.
It starts VNC for a VM itself (so it needs `beanjar-vnc`), and reaches VMs on other hosts through
the manager's SSH. See [the web viewer](../dev/architecture/web-viewer.md).

## The remote from the CLI

The remote's buttons and the pointer go through the open front end, so scripts start one first
(`beanjar vnc start` on a host without a desktop); a screenshot needs none:

```sh
beanjar remote press tv1 HOME
beanjar remote press tv1 DOWN DOWN ENTER
beanjar remote click tv1 640 360
beanjar screenshot tv1 shot.png
```

`beanjar remote layout tv1` lists the key names of the VM's remote: the remote of its firmware,
the Japanese remote (with d, the broadcast types and 1-12) for a webOS VM on an ARIB (Japanese)
board. Coordinates are those of the
1280x720 screenshot. See [Commands](../../host/core/README.md#commands) in the manager guide.
