# Guest and media audio

The viewer has two PCM inputs: guest audio from QEMU's D-Bus audio service and media audio
decoded/resampled by the per-VM helper from the [compressed media transport](video.md). The GTK UI uses the shared C
viewer core.

## Guest PCM

The guest uses virtio-sound. QEMU's D-Bus audio backend delivers PCM to the viewer's audio
listener, which handles stream setup, writes and teardown and plays it through the host audio
device. Headless capture can record PCM without a window. The firmware's PulseAudio path and
the emulator's ALSA card remain distinct from FFmpeg decoding on the host.

LG's master volume and speaker mute do not touch these samples: the card plays at full scale,
and the player applies the TV's volume after them (below).

## The TV's volume: the player is the amplifier

Decision: the volume belongs at the amplifier, not on the PCM, because attenuating the samples
is lossy. In the emulator the player (the GTK viewer, the headless viewer, beanjar-vnc) is the
amplifier, so it applies the TV's level; the guest's PCM leaves the guest at full scale. This is
the emulator's model, not a claim about how a particular set's DSP applies its volume. Until this
decision the guest kernel scaled the card's PCM (a virtio-sound patch, since dropped), so QEMU,
recordings and the viewer all got the attenuated samples, a muted TV's as zeros, and the host
could neither undo it nor offer a volume of its own.

The guest only reports the value: the firmware's stand-ins (lg115x.ko, mstar-utopia.ko, rtk.ko,
mtk.ko, the card's LG control elements) pass the master (OSD) level and the speaker mute to
lgemu.ko's `snd.c`, which gives them on `/dev/lgemu-sound` as a line at each change,
`level=0x7300 mute=0 gain=16422` (the level's gain in Q16, 0 when muted or at level 0). The
initramfs's `virtio-sound` pump copies it to the `webos.sound` port, and QEMU writes it to
`sound-status` beside `qemu.pid`. The core (`core/sound-status.c`) reads the file's last whole
line every 100 ms, beside the bus socket by default or `--sound-status PATH`; a missing or empty
file is unity, as the guest is before the firmware sets a volume. Each player applies it to both
inputs in one place each: the guest's Writes as they arrive (`core/audio.c`, before the SDL
queue, `--audio-wav` and beanjar-vnc's mix, ramped over one Write) and the final media mix
(`core/media.c`, ramped over one mixing block), in one of two modes, the VM's config `tv_volume`:

- `follow` (the default): the TV's level and mute scale the output, so the TV's volume and the
  computer's multiply, as on a set connected to speakers;
- `ignore`: the TV's level is not applied and only the computer's volume decides loudness. The
  TV's speaker mute still mutes: it is an explicit user action; only the level is ignored, a level
  of 0 included.

`tv_volume` is kept in `vm.toml` as `[audio] tv_volume`, beside the audio backend, and changes
whether the VM runs or not (`beanjar config set NAME tv_volume=ignore`, `config unset NAME
tv_volume`): the players read it, not the launch. The launch writes it to `run/tv-volume`, and a
change while the VM runs writes it there again; the core looks at that file with `sound-status`,
so the GTK viewer, the headless viewer and beanjar-vnc (and through it the web viewer and a
viewer of a VM on another host) follow a change within 100 ms, without a restart and without a
gap in the sound. The GTK viewer's Sound popover has the switch (**Follow the TV's volume**): it
sets its own core at once (`wv_tv_volume`), then the config. A viewer's `--tv-volume
follow|ignore` fixes the mode whatever the file says. The viewer's own virtual AMP
(`--media-volume`, `--media-mute`) multiplies on top of the media mix. A viewer whose bus address
is not a unix socket in the run directory, with no `--sound-status`, plays at unity. Which
firmware lines report a volume at all is listed in
[viewer audio research](../../research/viewer-audio.md#implemented-the-volume-after-the-pcm-2026-10-04).

Regression runs judge what a player following the TV's volume outputs, whatever the VM's
setting. The audio step records the card with QEMU's `wavcapture` (a headless run has no D-Bus
audio and no player), so the recording is at full scale; `tv.sh` reads lgemu.ko's line before each
tone, and `tvsuite.player_tones` applies that gain to the tone's level, silence at gain 0, as the
core's follow mode does. The web step's card recording gets the gain of `sound-status` the same
way. The viewers a run starts take `--tv-volume follow`, so `--media-wav` is the follow mix.

## Host-decoded media

`host/media/decode/` in `media-helper` owns compressed audio decoding and resampling through
FFmpeg. It sends timestamped 48 kHz interleaved float-stereo PCM in sealed memfds over the
decoded host IPC. The viewer maps/copies those samples, releases the storage, and owns mixing,
playback and drift correction against the helper's snapshot of the guest pipeline clock.
Without a sound device the headless path consumes and records samples in real time. The TV's
volume applies to the final media mix as above.

The helper continues decoding and retiring expired output without a viewer; the viewer has no
codec or resampler dependency. `MEDIAHUB=0` supplies no media decoder. See
[the video architecture](video.md#transport-and-session-ownership)
for bounds, clock mapping, generations and FD ownership. Media audio and guest PCM remain
separate inputs, so a successful test of one does not establish the other.

## Listener ownership

`core/audio.c` owns the guest AudioOutListener on a dedicated thread and GMainContext.
It initiates the asynchronous RegisterOutListener call there, authenticates the returned
peer there, and registers the method vtable on that context before starting message
processing. Guest Writes therefore keep arriving while the display's default context
composes or reads back a frame. `pcm-out.c` keeps its separate 10 ms mixing clock and
locked guest FIFO; this change does not alter its buffer sizes or the wire formats.

Init, Write, SetVolume, SetEnabled and Fini remain ordered on one listener context.
The tap and its data are installed before the thread starts. SDL device/queue handling
and its underrun poll also belong to that thread, with the shared SDL lifecycle guard
still coordinating with media audio. Optional WAV capture stays synchronous on its
owner thread; slow recording storage can still delay that listener and is not a new
unbounded recording queue.

Shutdown first cancels async registration and the peer authentication's blocking I/O.
A source attached explicitly to the worker context requests its stop; pending
registration must finish before that loop exits. The worker unregisters the object,
closes the peer and finalizes WAV/SDL state. The caller joins it before releasing its
context or freeing the tap's PCM sink. A viewer that closes immediately after starting
therefore has no callback left referring to freed viewer state.

`check-audio-context` runs against fake QEMU without ever dispatching the default main
context, checks Writes and their maximum gap, then exercises immediate teardown and
cancellation against a peer that never answers authentication and a manager that never
replies to registration. The VNC tests continue
to check unchanged WAV/PCM/Opus delivery; the GTK and SDL tests cover the shared
desktop lifecycle.

## Over VNC and in a browser

The GTK viewer plays the two inputs on two SDL devices and lets the desktop's sound server mix
them. beanjar-vnc has no sound device: the core mixes them itself on a 10 ms clock (`pcm-out.c`,
`wv_audio_sink`), the guest's PCM linearly resampled from 44.1 to 48 kHz, and beanjar-vnc serves
the mix as Opus or PCM on an owner-only socket, which the web viewer's speaker plays
([vnc](vnc.md#audio), [web viewer](web-viewer.md#sound)). Opus is libopus's, in beanjar-vnc; the
core still links no codec.

## Validation

Use the [TV feature suite](../guides/build.md#tv-feature-suite) and the viewer's capture options
to check the relevant path. A recorded waveform verifies delivered samples; it does not by
itself verify acoustic output or a host device's latency.
