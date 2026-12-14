# Video and media transport
<!-- covers: host/media/** host/helpers/media-helper/** host/viewer/core/video* -->

The emulator keeps LG's media services and pipeline control above the vendor decoder/sink
boundary. Emulator elements send compressed elementary streams to the host for decoding.
The [media stand-in contract](media-standins.md) describes that boundary.

## Guest boundary

The SoC layer provides GStreamer elements under the vendor factory names. LG's `libpf`,
`lpsink`, `decproxy` and umediaserver select and control them through the expected caps,
properties, signals and bus messages. Front ends share the `mediaport`/`streaminfo` transport.
NDL DirectMedia's first API, which has no GStreamer pipeline, reaches the same transport through
stand-ins for LG's direct decoder and audio HALs ([media stand-ins](media-standins.md)).
The cut is before vendor media kernel interfaces such as liblxv, MStar Utopia and Realtek RPC.


## Transport and session ownership

`include/webos-media.h` defines the media stream protocol. Messages carry session opening,
caps, timestamped buffers, playing/paused state, flush, EOS and close. Caps select the stream's
codec and kind; an element's name alone is insufficient because a video element may also
receive audio. `include/webos-video.h` defines the video-window protocol.

The VM's `host/helpers/media-helper` sidecar owns the guest's `webos.video` and `webos.media.<n>`
ports and the compressed video/audio decoders. It keeps decoding and retiring due output without
a viewer, retaining a real current picture and bounded future output. A late or relaunched
viewer receives that picture, including while paused, without restarting decode midway through
a GOP.

The helper serves decoded media over versioned local `SOCK_SEQPACKET` sockets
(`include/host-media.h`). Descriptors and their `SCM_RIGHTS` FDs carry native software planes in
sealed memfds, real DRM_PRIME objects/layers/planes, or 48 kHz float-stereo PCM. The viewer owns
presentation scheduling, GL composition and PCM playback. The video-window table remains on
the separate stream socket.

One viewer can own each helper socket; a second connection is refused. Viewer backpressure
uses a bounded lease budget and discards complete decoded outputs. A genuine compressed-ingress
overload explicitly resets/reconnects the guest port for session replay and a new keyframe.
`media-sessions.log` records guest lifecycle, `media-helper.log` records decoder work, and the viewer
records presentation. The helper owns both logs (`host/media/log.h`), which are bounded (printable
lines cut to 1 KiB, a burst limit per call site and port, rotation at 4 MiB), because a guest
controls element names and caps; `RLIMIT_FSIZE` backs the limits up, with SIGXFSZ ignored so that a
write past it fails rather than ending the helper. The launcher starts the helper with a minimal
environment (`launch.media_helper_environment`), not the session's sockets and secrets.
`MEDIAHUB=0` omits the
helper: decoding is off, and the launch's `vm-info.toml` says `media = "off"` so that every
viewer core of the VM runs as with `--no-media`; there is no compressed decoder in the viewer.
The helper decodes with the private FFmpeg (beanjar-vendor's, with the V4L2 Request API hwaccels;
docs/dev/guides/build.md, "The prebuilt programs").

A sink that stands in for one whose preroll waits for a decoded picture (Realtek's
dvovideosink, `picture_notice` in essink.c) asks for the first picture in its OPEN
(`WEBOS_MEDIA_OPEN_PICTURE_NOTICE`, include/webos-media.h, "The first picture"). The helper then
answers the first shown BUFFER after OPEN and after each FLUSH with one PICTURE {LAST, no picture}
once a picture of the session is decoded, and the sink's preroll, which sent that buffer, waits for
it (500 ms at most, logged once a session when it runs out), so the pipeline prerolls when the
first picture exists, as on a set. On a ROCK Pi 4 (hardware H.264, 720p) the answer came 48 to
109 ms after the buffer.

A guest decoder whose output goes to a consumer that needs pixels (media-standins.md, "Decoding
for the guest") opens a DECODE session instead. The helper decodes it (hardware first) and
answers each input on the same port with PICTURE messages in NV12 or YUY2, the last one marked
LAST; no viewer sees the session. The pictures go into the VM's media pool when it has one.
The pool is a 128 MiB file `media-pool` in the VM unit's RuntimeDirectory (a tmpfs that systemd
removes with the unit, after a crash or SIGKILL too), shared through QEMU's stock `ivshmem-doorbell`
device; the media helper is the device's ivshmem server and owns the allocator, and punches a
session's extents out of the file once it ended, so an idle VM costs nothing. Everything the guest
writes into the pool is checked on the host against the helper's own copy of the extents. If no
slot comes free within 100 ms the picture is dropped and counted (`slot-drops`), and the LAST
answer still comes; if the pool is full the session's pictures come inline from then on, as they do
in a launch without a unit (the setsid fallback), which has no device. The guest side is the
built-in `webos-ivshmem` driver (kernel patch 0018) and the `media-pool` module.

The decoded transport and lifetime contract: generation fences, immutable memory, GPU-complete releases and the bounded quarantine
plus permanent download fallback after an unclean hardware disconnect.

## Clock and decoding

The guest pipeline clock is the master. Stream state carries the base time and paused running
time; headers carry the guest monotonic and pipeline clocks. The helper maintains the minimum
receipt offset and sends clock snapshots to the viewer. Helper output retirement and viewer
picture/audio scheduling use that mapping; viewer receipt delay is not a new clock offset.
Pause freezes presentation, and flush clears queued output and pauses timing until new state
arrives. Audio-device drift is corrected in viewer playback.

The first picture of a session or after a flush is shown at once, whatever the clock says: it is
the frame a paused pipeline's sink prerolled, which a TV's video plane shows while paused (a seek
while paused shows the seek's frame). A paused sink sends that one frame and nothing more until
it plays, while a software codec holds pictures back (frame threads, B-frame reordering), so
nothing came out and the window stayed black after a seek while paused until play resumed
(hardware decoders gave it). The helper therefore drains a paused video generation that has had
packets but no picture once it has been idle for 100 ms, then flushes the codec and decodes the
generation's packets again, from its first, so later packets decode against the same references;
the pictures they give again are dropped (`host/media/decode/frame.c`, `preroll`). FFmpeg's
low-delay flag was not used instead: it outputs H.264 in decode order, wrong for B-frame
streams, and slice-only threading would still leave the reorder delay and cost software decoding
its frame threads for the whole stream.

FFmpeg video/audio decoding and media-audio resampling run in the helper. A VM's `hwdec`
setting (`MEDIA_HWDEC`) selects its initial hardware policy; viewer `--hwdec` is acknowledged for
the next codec-open boundary, without changing an active decoder. With `hwdec=none` the helper runs
`--software-only`: it refuses a viewer's preference other than none (ACK status
`HM_PREFERENCE_LOCKED`), never opens a hardware device, and opens only the short codec list of
`caps_software_only` (`host/media/decode/caps.c`). The viewer imports supported DRM PRIME pictures as EGL
images or uploads native software planes. Genuine hardware downloads and required GLES2
10-bit reduction happen in the helper. Historical hardware measurements are specific to their
host, codec and implementation; software/ownership tests do not qualify GPU synchronization.

## Display and audio

LG's window control supplies placement and visibility. The viewer combines the decoded video
with the TV's OSD. Each window also carries the scaler's input region inside its source (live TV's
overscan, the picture-size modes): the viewer shows only that part of the picture, stretched to
the window, as a scaler does (`host/viewer/core/video-place.h`). lgemu's V4L2 scaler and rtk-vsc
send it; the LG115x HAL shim and MStar's XC send none (their sets show the whole source). A video
plane without input is black, and so is a shown window without a decoded picture while decoding is on: before the first frame, between streams, after a helper
restart, and for a codec the helper has no decoder for (as on a TV). Only with decoding off
(viewer `--no-media` or a `MEDIAHUB=0` launch) does such a
window show the diagnostic checkerboard (60 guest pixels per square, light grey and dark blue),
which marks "video here, not decoded". Either way the window counts as drawn without a picture
(`video_draws` and `video_pictures` in the viewer's exit line), and VIDEO capture refuses it. Guest PCM delivered through QEMU's
D-Bus audio and host-decoded media audio are distinct paths; see [audio](viewer-audio.md).
The shared viewer core serves the GTK window and headless checks. It composes at the board's
panel refresh (60, 120, 144 Hz...: [output rate](viewer.md#output-rate)) while the guest's UI
draws at most 60 frames a second, so a clip faster than 60 fps shows at its own rate up to the
panel's, each picture chosen by its pts at the poll before the draw.

On a bare-metal board (booted by `host/core/beanjar/runtime/botw.py`, no QEMU) the guest's ports are
character devices of the board, and `media-helper --guest-devices DIR` opens `webos.video` and
`webos.media.<n>` in DIR instead of QEMU's chardev sockets; the guest side finds
`/dev/lg/webos.video` when it has no virtio port. The viewer core's media and video modules also
build without SDL and GLib for the board's own display (`MEDIA_NO_SDL`). Measurements are in
[boot to webOS](../../research/boot-to-webos.md).

## Validation and scope

The [TV feature suite](../guides/build.md#tv-feature-suite) checks web cases separately
from boot/GUI smoke tests. A boot pass or a screenshot does not establish media playback.
The helper has real decode/reconnect and lifecycle tests in `tests/integration/media-helper/test_media_helper.py`;
FD/seal and lease ownership fixtures are in the same directory.

Protected media is outside the implemented boundary. Supported factory names and advertised
caps do not imply every codec, native-app route, trick-play mode or secure-buffer path has
been exercised.
