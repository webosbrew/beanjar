# Building

Everything is built by Meson, in build directories of one source tree: a guest build per firmware
target and the host build. `meson.build` and `meson.options` describe both; the cross files are in
`meson/cross/`.

| Directory     | Machine                         | Builds                                                   |
|---------------|---------------------------------|----------------------------------------------------------|
| `build/guest-<chip>-<release>` (WT1H: `build/guest-h13-afro`) | cross, `meson/cross/webos-sdk.ini` for webOS/SimpleSmart or `meson/cross/lgtv-sdk.ini` for NetCast 4.5 (x86_64 SDKs), `-Dsoc=<chip> -Dwebos=<release>` | target-specific 32-bit ARM layers and tools, and the arm64 kernel with its modules (`guest/kernel/modules/`), busybox and initramfs |
| `build/host`  | native (x86_64 or the Pi's aarch64) | the viewer, the GTK layouts (viewer, VM manager), the firmware cache, the network helpers, the unit tests; the prebuilt QEMU, FFmpeg, neatvnc and virglrenderer published beside them |
| `build/host-arm64` | cross on the x86_64 PC, `meson/cross/debian-arm64.ini` (Debian's aarch64 GCC and Debian's arm64 libraries, multiarch) | the host build's programs for arm64, published to `build/publish-arm64` for the arm64 packages; its tests are built, not run; no firmware cache |

## Commands

From a fresh clone, on the x86_64 workstation, with Debian 13's Meson and Ninja:

```sh
meson setup --cross-file meson/cross/webos-sdk.ini build/guest-h13-afro -Dsoc=h13 -Dwebos=afro
meson setup build/host
meson compile -C build/guest-h13-afro && meson compile -C build/host   # builds and publishes to build/
meson test -C build/host                                         # unit and integration tests (testing.md)
host/scripts/vm-launcher start                                                 # boot the checkout's VM (host/scripts/vm-launcher --help)
```

NetCast 4.5 needs the lgtv SDK cross file on its first setup:

```sh
meson setup --cross-file meson/cross/lgtv-sdk.ini build/guest-lm14-netcast45 \
  -Dsoc=lm14 -Dwebos=netcast45
meson compile -C build/guest-lm14-netcast45
```

`scripts/build.sh guest` initializes new build directories with the webOS cross file;
preconfigure NetCast as above before using that helper. It reuses an existing build directory.
SimpleSmart uses the webOS SDK with `-Dsoc=m2 -Dwebos=simplesmart`. What `scripts/build.sh` does
is in its header. After the first setup `meson compile -C build/guest-h13-afro` (or `ninja -C`) is
all a rebuild takes: Meson reconfigures by itself when a `meson.build`, `meson.options` or wrap
changes. The Pi builds only the host side. A build directory set up by another Meson version (the
pinned 1.8.5 venv this build used on Debian 12) cannot be reused by 1.7: remove it or
`meson setup --wipe`.

A published layer is named by the digest of its content, which says nothing of the sources it was
built from, so every guest compile (the meson target `guest-sources`, run after each one, also
when no layer changed) records the commit and a fingerprint of the layers' sources (`guest/`
without the kernel and initramfs, `meson/`, `meson.build`, `subprojects/`: git's blobs at HEAD plus
the uncommitted changes) per target in `build/components/sources.json`
(`host/core/beanjar/guestside/layersources.py`). `beanjar start` compares it with the checkout's
now and, when they differ, warns that the guest layers of the target are older than the sources
and names `FW=<fw> scripts/build.sh guest`; it never refuses. A package has no sources and no such
file, a checkout without a record for the target (never built here) says nothing.

The open test guest (`virt-testguest`, [test guest](../architecture/test-guest.md)) needs no SDK:
`scripts/testguest-setup` fetches its userland and toolchain and writes the cross file
`build/testguest/cross.ini`, with which `meson setup --cross-file build/testguest/cross.ini
build/guest-virt-testguest -Dsoc=virt -Dwebos=testguest` configures it; `scripts/testguest-check`
boots it and runs the checks.

The firmware target is `-Dsoc=<chip> -Dwebos=<release>`, and a guest build needs both: the chip
names `guest/layers/soc/<chip>`, the release the codename of the firmware's `etc/starfish-release`
(`afro`, `beehive`, `dreadlocks`, ...). The targets, their boot state and each capability's state:
`beanjar target list`; one target: `beanjar target show CHIP-RELEASE`; the files are
`guest/targets/`, and [firmware targets](../architecture/firmware-targets.md) says how a firmware
resolves to one. The kernel, lgemu.ko, busybox and the initramfs take no target and are published
to the same `build/` paths; each target's build makes them anew from the same inputs. The legacy
targets (SimpleSmart, NetCast 4.5, NetCast 4) have their own layers instead of the webOS soc and
release ones, and the webOS regression runner's Luna and bootd checks do not apply to them
([SimpleSmart](../architecture/simplesmart.md), [NetCast 4.5](../architecture/netcast45.md),
[NetCast 4](../architecture/netcast4.md)).

The build needs Meson 1.7 (Debian 13's) and the packages of "Host packages" below; `meson setup`
reports a missing program or library by name.
Mesa's Panfrost compiles its internal OpenCL C kernels with Mesa's own CLC tools, built natively
once per Mesa tree against LLVM 19 (`guest/layers/gl/mesa/mesa-stack.sh`).

**Firmware facts.** The guest build reads no firmware, so a clone without any builds every target:
what it asks of a target's firmware is checked in as `guest/targets/facts/<chip>-<release>.txt`,
beside the target's `guest/targets/<chip>-<release>.toml`. The format and what each line kind
means are in `host/core/beanjar/firmware/facts.py`. Each shim rule adds its question before it
reads the answer; `meson setup` writes them to `firmware-questions.txt` in the build directory and
stops, naming them, when the facts file does not answer one. `host/scripts/vm-launcher
firmware-facts <target>` answers them from the target's paks, read in place and never extracted
(`--firmware DIR` for another firmware directory: a collection entry, or an EPK mounted with
`epkfs`):

```sh
host/scripts/vm-launcher firmware-facts k8hp-ombre --build build/guest-k8hp-ombre   # write
host/scripts/vm-launcher firmware-facts k8hp-ombre --check                          # report drift
```

With `--build`, the questions are those the build directory asked, and once its objects are
compiled the symbols are those its link steps against a firmware library leave undefined that the
library defines (a new call into GStreamer fails the link with `-z defs` until then: compile, run
the command, compile again). A new target: `meson setup` (stops with the questions), the command
with `--build`, `meson setup --wipe` with the same options, `meson compile` (its links fail), the
command again, `meson compile`.

The arm64 packages are cross-built on the PC (`scripts/build.sh host-arm64`; `packaging/debian/README.md`,
"arm64 packages from the PC"): an ordinary Meson cross build,

```sh
meson setup --cross-file meson/cross/debian-arm64.ini build/host-arm64
meson compile -C build/host-arm64      # publishes to build/publish-arm64
```

A cross file for aarch64 selects the host lane (`host_cross` in `meson.build`); one for 32-bit ARM
the guest lane. Its default `publish_dir` is `build/publish-arm64`, never `build/`, and its
programs and tests are not run on the PC. There opus, GBM and the virtual camera's libraries are
required, so a missing one fails the configure instead of dropping `beanjar-vnc` or a part of it.

**The prebuilt programs.** QEMU, FFmpeg, neatvnc (with aml) and virglrenderer are not built here: every host
build takes beanjar-vendor's release tarballs for its architecture, pinned in
`packaging/vendor.toml` (`packaging/debian/README.md`, "The prebuilt programs"). `meson/vendor.py`
downloads, hash-checks and unpacks them at `meson setup` into `build/vendor/`, and the build
fails if one cannot be had; taking a new version is a new pin. The publish step copies the trees
to `build/qemu`, `build/ffmpeg`, `build/ffmpeg-helper`, `build/neatvnc` and `build/virglrenderer`; the
launcher runs `build/qemu` with `build/virglrenderer/lib` first on its `LD_LIBRARY_PATH`.

**The build lock.** `build/.build.lock` keeps a build from replacing outputs that another command
is reading. The tools take it themselves (`scripts/build.sh` exclusive, `scripts/regress` shared
for its run, exclusive only while it builds); wrapping commands in `flock` by hand is not needed.
Modes, waiting, `BUILD_LOCKED=1` and the ancestor rule: the header of `scripts/buildlock.py`.

Each build ends with its `publish` step (`meson/publish.py`), which copies what changed to where
the launchers and any host sync use it (`build/Image`, the kernel modules, `build/initramfs.cpio.gz`,
`build/components/`, `build/viewer/`, `build/qemu` and the rest; `-Dpublish_dir=DIR` publishes
elsewhere). Files are replaced by a rename and trees by an atomic exchange, so a running QEMU or
viewer keeps the files it has open. This is not `meson install`: an install copies over files in
place and never removes one that a layer no longer has, where a layer must be replaced as a whole.
A target alone does not publish; `publish` (the default build) does. The targets are listed by
`ninja -C build/host -t targets`. The tests are pytest's, in tiers ([testing](testing.md)); a third
build directory, `build/coverage`, measures how much of the host programs they run
([coverage](coverage.md)). `meson test -C build/guest-h13-afro` checks the soc layer's shims and
the guest build's integration tests.

## Which checkout a library uses

A library's `config.toml` keeps one checkout (`repo`), changed only with
`beanjar library config set repo=DIR`. `beanjar --repo DIR COMMAND` uses `DIR` for that command
alone and writes nothing, so a command run from a scratch worktree cannot repoint the shared
library. A library with no stored checkout uses the checkout the running code comes from, in memory
only; where none is known, commands that need one refuse and name that command.

## Development VM data

`host/scripts/vm-launcher start` without `--dir` uses a managed development VM under
`$BEANJAR_LIBRARY/development-<checkout-hash>/vms/<instance-hash>` (base `$XDG_DATA_HOME/beanjar`
without `BEANJAR_LIBRARY`). `INSTANCE` selects a separate VM; a firmware change requires another
instance; fresh VMs get generated identities. The development library has its own `ca/`, and each
VM has `vm.toml`, `identity/`, `state/`, `run/` and `logs/`. The regression runner starts each
target in an instance of its own (`launch.instance_env`; the run directories and the unit name
follow the instance). Published guest artifacts stay under `build/`.

Firmware is looked up by name in the host's firmware collections, `firmware_dirs` in
`~/.config/beanjar/config.toml` (`beanjar host config set firmware_dirs=DIR[:DIR...]`; default
`/srv/beanjar/firmware`). It is read in place and never extracted into the checkout, which has no
`firmware/` directory: for a firmware not in a collection, mount its EPK read-only with
`epkfs EPK DIR` and pass `FW=DIR` (or the host build's `-Dfirmware=DIR`; the guest build takes no
firmware).

## Regression runs

`scripts/regress` runs the smoke checks over every supported target, one VM at a time per host. It
is documented where it is written: `scripts/regress --help` and the header of `scripts/regress`
give the options, the settings, the steps of a target, the multi-host spreading, the build lock and
the commit it tests; the judges are in `tests/regress/lib/`. What follows is what they do not say.

This machine's settings are in `tests/regress.local.toml`, which git ignores and neither sync
touches, so it never reaches another clone. One example with every key:

```toml
coordinator = "lab.example:20408"        # the labgrid coordinator, HOST:PORT
hosts = ["pi", "rock@board-1.example"]   # VM hosts, ssh destinations; absent or empty: run on this machine
sync = "/home/someone/bin/sync-checkout" # the executable that copies this checkout to a VM host
dest = "beanjar"                         # the VM hosts' checkout folder, in their homes (default beanjar)

[via]                                    # optional: a host whose checkout is a directory on another host's disk
"rock@board-1.example" = "pi:/srv/rockpi4/state/board-1/home/someone/beanjar"
```

```sh
scripts/regress --host pi        # build each target's guest, sync, then every target on the host `pi` (not those in bring-up, `targets.BRING_UP`, nor untested targets, `tested = false`: name them with --target)
scripts/regress -n               # dry run: print every command, run nothing
scripts/regress --target m2-dreadlocks --no-build --no-sync --keep-going --timeout 600
scripts/regress --tv --viewer    # graphics: each VM also in the viewer on the VM host's desktop
scripts/regress --headless --keep-going                  # no GPU: a system sanity run, every target
GUEST_KERNEL=x86-64 scripts/regress --headless --target kf23f-number1  # this PC: x86-64 kernel under KVM, the ARM userland under qemu-user
```

- A run over ssh tests a commit's public tree, not this checkout's working tree: several agents
  edit the checkout at once, and a run that copied it could test someone's half-finished edit
  without saying so, and every run also shows that the published tree works on its own. A failure
  that comes from a file the public tree lacks is a finding about `.github/publish/paths.txt`, not
  something to work around in the run.
- What the build publishes is not in git: `build/Image`, the components and `build/publish-arm64`
  go by the command `sync` names, from this checkout's `build/`, which is built from its whole
  working tree. A public-tree run therefore tests the published host side and scripts against guest
  outputs built from the private tree. Those outputs must come from the commit's own guest
  sources: `--commit REV` (and a run at `HEAD` with uncommitted guest changes) refuses before it
  touches a host when `guest/`, `include/`, `meson/`, `subprojects/`, the top Meson files, the guest
  test programs under `tests/regress/` or `host/core/beanjar/guestside/` differ between REV and the
  outputs' source (this checkout's working tree where the run builds, else the commit and dirty
  marker in `build/guest-installation.toml`). To test an older commit, check it out in a worktree,
  build there and run `scripts/regress --working-tree` from it. Each run's `source.json` records
  the outputs' commit and dirty marker as `outputs`.
- Claiming hosts through a labgrid coordinator is opt-in, from `coordinator` in the settings file
  or `REGRESS_COORDINATOR`; `LG_COORDINATOR` in the environment is ignored, so a user's own
  labgrid lab never opts a run in. `python3-labgrid` is a development requirement of
  `scripts/regress` only.
- Results: `build/regress/<run>/`, with `summary.txt`, `summary.json` and one directory per target;
  the exit status is 1 if any target failed.
- `--headless` is ready at `core-boot-done` made by tvservice's `tv-ready` (`guest.sh ready`); a
  `core-boot-done` by bootd's own timeout fails the target at once. Firmware with no TV service,
  and a tunerless legacy-broadcast, send no `tv-ready` as on the set and are ready at
  `core-boot-done`; webOS 5 has no tvservice, so ready waits for legacy-broadcast's `tv-ready`.
- A graphics boot that reaches `boot-done` also needs `com.palm.webappmanager` on the bus
  (`guest.sh wam`, on a firmware that has a `WebAppMgr` and an `ls-monitor`; headless has none).
  Rarely the compositor blocks forever in `poll()` on a virtio-gpu fence that never completes,
  WebAppMgr hangs behind it and `boot-done` comes only by bootd's timeout; the boot step then
  FAILs with "WebAppMgr not on the bus at boot-done", the steps after it do not run, and before the
  VM stops the fence state is kept in the target's directory: `fence.txt` (the guest's polls and
  sync_file states, `tests/regress/fence/fence-state.sh` with `fenceprobe`) and, where the GPU is
  a vhost-user-gpu process, `fence-host.txt` (its poll set, eventfds and sync_files,
  `tests/regress/fence/host-backend.py`).
- The NetCast-line targets (`lm14-netcast45`, `m2-simplesmart`) have no bootd, Luna or tvservice,
  so `scripts/regress` leaves them out and `tests/regress/netcast/run.py --firmware FW` checks them
  instead (its README).
- A guest restart ends the step waiting on it and fails the target, except for a target whose file
  says `first_boot_restart = true`, whose firmware reboots the set once on the first boot of a
  fresh state (`docs/research/spacebuns-fresh-state-restarts.md`): that one restart is followed.
- Parallel headless runs: each target boots in an instance of its own (`INSTANCE=<target>`, its own
  directories, systemd unit and address `127.0.1.<slot>`), `-j` is capped by the VM host's CPUs
  over each VM's vCPUs and by its memory, and graphics runs stay one VM at a time. The default is
  `-j 2` with the VM's default four vCPUs, the best wall time with no failure
  ([regression performance](../../research/regression-performance.md)). The run says which cap
  applied.

#### Memory per lane

Each lane's QEMU peak (`VmHWM`) is stored per target, mode and host architecture in
`build/regress/peaks.json` (ignored by git, from lanes that passed at their model's RAM), and a
headless lane with a stored peak books it plus a margin against its host's `MemAvailable`; every
other lane books its full RAM. The booking factors, the reasons for them, the admission check, the
swap guard and the OOM rule are in the header of `tests/regress/lib/lanemem.py`. A deleted entry is
measured again from the next run on. On a ROCK Pi 4 two 4-vCPU lanes at once took 20-55 % longer to
`core-boot-done` than alone, so a board runs one lane at a time and a run spreads its lanes across
its hosts (numbers: `docs/research/regression-performance.md`).

#### Two lanes: KVM and TCG

Every change is verified on both lanes: KVM on the Pi (`scripts/regress --headless`, `-j 2` is
fine) and TCG on this PC (`scripts/regress --headless -j N`, no host). A failure that is only a
timeout under TCG load (bootd's `core-boot-done` timeout, a step's `--timeout`, a standby CPU over
`STANDBY_CPU`) gets a solo re-run (`--target <target>`, `-j 1`) before it counts; a failure that
stays in the solo run counts.

bootd gives each boot signal a fixed wait and goes on without it when the wait ends, so under TCG
(and for a KVM guest whose ARM userland runs under qemu-user) the guest's slowness alone would fail
a boot. `qemu.TIME_SCALE` (`kvm` 1, `tcg` 4) is the one factor: the kernel cmdline gets
`webos.time_scale=4`, /init loads timeout-scaling preloads into the daemons (`guest/layers/webos/src/`:
`bootd-scale`, `memchute-scale`, `luna-scale`, sharing `scale-preload.h`), and `scripts/regress`
stretches its own deadlines by the same factor (`TIME_SCALE=` on the step command lines). Under
KVM nothing is loaded and the factor is 1. 4 is from the 4-VM TCG runs, where tv-ready came up to
1.6 times bootd's wait (`host/core/beanjar/runtime/qemu.py`, `TIME_SCALE`).

### Bring-up checklist

Both modes run a `checklist` step after app-calls: the pitfalls that came up again and again in
bring-ups (`first-app`, `region`, `mount-readwrite`, `tvservice`, `sysprops`, `eeprom`, `modules`,
`media`). `tests/regress/guest.sh checklist` gathers facts and does no judging;
`tests/regress/lib/checklist.py` judges them, with each item's FAIL and WARN conditions, and the
firmware's broadcast line decides which regions are right. A WARN does not fail the target, a FAIL
does. The items are in the summary's `checklist` column and in `summary.json`.

The `idle-cpu` step, once Home is up, looks for a process that spins on a value our emulation
never supplies (a polled GPIO, a tuner property, a demux node that always reads ready); the
guest's load average cannot show it, since real sets sit at load 15 to 34 while 76 to 90 % idle.
The sampling, the limits and the evidence for each are in `tests/regress/idle-cpu.sh` and
`tests/regress/lib/idlecpu.py`; the numbers go into `<target>/idle-cpu.json`.

### TV feature suite

`scripts/regress --tv` tests what the TV offers beyond the boot, separate from the default run so
that one does not get slower. It boots as the default run does, then runs its steps in place of
the boot checks and stops. The steps (`luna-info`, `network`, `apps`, `tee`, `draw`, `histogram`,
`capture-screen`, `capture-vt`, `gles`, `audio`, `web`, `smp`, `ndl`, `soak` (only when named; see below) and the capability lanes
`tuner`, `soundbar` and `mic`), what each calls and what each judge expects are in
`tests/regress/lib/tvsuite.py` (its header lists them) and `tests/regress/tv.sh`; `--tv-steps LIST`,
`--codecs LIST`, `--media`, `--broadcast STANDARD` and `--try-gaps` are in `scripts/regress --help`.

```sh
scripts/regress --tv --headless --keep-going             # every target on the Pi, two at a time
scripts/regress --tv --keep-going                        # graphics: one at a time
scripts/regress --tv --media --keep-going                # the media steps on every tested target
scripts/regress --tv --tv-steps tuner --try-gaps --broadcast dvb --target k24-ponytail
```

What the code does not say:

- The suite needs `NET_LINK=nat NET_MODE=direct`, which `--tv` sets (any other network is a usage
  error): the VM's own network namespace, with the suite's test server
  (`tests/regress/http-token.py`) beside the LG services mock at 10.0.2.254. Only that VM's guest
  reaches it, and the guest still never reaches the host's loopback ([network.md](../architecture/network.md)).
- Every check is PASS or FAIL, or GAP for a capability whose state is not `works` yet (a GAP never
  fails the run); there is no WARN. A check is SKIP only where the expected table,
  `tests/regress/tv-expect/<target>.toml`, says the firmware does not have the API, method, key or
  nyx query, and the SKIP cites the table's evidence; a check the table does not list fails.
- The table is generated, not written: `tests/regress/tv-expect-gen.py` reads each target's
  firmware and claims absence only on evidence, which it records as the check's `source`. A string
  being there proves only that the check runs: an API the firmware lacks some other way shows as a
  FAIL, to be looked at. Regenerate after adding a target or changing a check (`--target` for one).
  Hand edits are fine, but the generator is the source of truth: make the same change there.
- Bluetooth is absent by design (no adapter; out of scope): nyx's `bt_addr` passes when the guest
  reports it not available and fails if it ever answers a value. Wi-Fi is the VM's radio
  (mac80211_hwsim) where the release has one and the userland is not qemu-user
  (`targets.Release.wifi`): there `wifi_addr` passes on a MAC answer; without the radio it is
  absent like `bt_addr`.
- The test apps (`tests/regress/tvapp`, the `smp` and `ndl` check apps) are installed once, after
  the boot, and never removed: the lane's state (`STATE=none`) is thrown away when the run ends. A
  failed install fails only the steps that need that app.
- The media steps (`audio`, `web`, `smp`, `ndl`) cover every tested webOS target, each its own
  SoC and release pair; their judges run on the VM host (`zbarimg`, `multimon-ng`, `ffmpeg`,
  `ffprobe`, `qrencode`), and a run with media steps refuses a host that lacks one, naming the
  packages. The clips are made at test time and carry a QR code and DTMF marks, which is how the
  judges tell a frozen or wrong picture from a good one (`host/core/beanjar/mediacode.py`).
- The `apps` step is left out of the default suite (about 8 minutes a target); run it with
  `--tv-steps apps`.
- A capability lane follows the target's state of it (`[capabilities]`,
  [firmware targets](../architecture/firmware-targets.md)): `works` runs and a failure is a
  regression; `unsupported`, or a board without the wiring, SKIPs; `unknown` and `unimplemented`
  are gaps, not run unless `--try-gaps` runs them, which is how the evidence for a state is made:
  `works` is written into the target's file once the lane has passed on the Pi. Every gap of a run
  is listed in `summary.txt` and `summary.json`.
- Each target's screenshots are in its result directory's `apps/`, and `gallery.html` in the run
  directory shows them all; `summary.json` has every check under `tv`.

### Memory soak

`scripts/regress --tv --tv-steps soak [--soak-minutes M]` (graphics, not in the default suite) measures
whether a host's memory grows under a front end, which nothing else sees until a host runs out. It
plays the test app's H.264 clip in a loop for 240 s unsampled, then runs four segments of M/4
minutes (M is 30 by default): the remote front end (beanjar-vnc with the three pipes a web viewer
holds) with the looping video and then idle at Home, and the same with the local headless viewer. Every 10 s
`tests/regress/soak/run-soak.py` samples the host's MemAvailable and the PSS of QEMU, vhost-user-gpu, the
media helper, beanjar-vnc, the viewer and the pipe processes. The first quarter of a segment is the warm-up; the
least-squares slope of each process's PSS after it is printed in MB/hour against its limit, and a FAIL names the
process that grows and its slope. MemAvailable is printed, not judged (the page cache moves it). The step takes
M plus about 10 minutes and the board for that time: set the host's reason first. The sampling and the
judgement are `tests/regress/lib/soak.py`, whose comment has the limits and the runs they come from
(`tests/unit/regress/test_soak.py` runs them on recorded samples). Keep segments at several minutes or more: the
slope of a short one is noise.

## Incremental builds

- Compiled code: Meson/Ninja as usual. Layers, `build/ssh/bin` and the test programs are
  assembled by `meson/stage.py`, which writes a depfile of every input (source directories
  included, so an added file counts) and a stamp that changes only with the result; so touching
  one stub source rebuilds that program and its layer, and nothing else.
- External builds (kernel, busybox, SSH, the Mesa stack, QEMU) re-run when their unpacked tree,
  defconfig or config fragment, options header, cross file or build script changes; inside,
  make/Ninja are incremental, and installed files are synced by content.
- What does not depend on the whole target is built once and shared by the build directories
  that would build it the same, in `<shared_dir>/<component>/<key>` (the option `shared_dir`,
  default `build`): the kernel with its modules, busybox, the SSH programs and the Mesa stack.
  Each key hashes what the targets sharing it have alike and nothing that names a target, chip or
  release; a target's build directory copies the results from there. `meson/shared.py` runs those
  builds except Mesa's (it locks the directory and skips a build whose inputs are unchanged), and
  its inputs are listed in its header. The Mesa stack is built by `mesa-stack.sh` in
  `<shared_dir>/mesa/<key>`; its key (`guest/layers/gl/mesa/meson.build`) hashes what a target can
  differ in (the cross file's compilers and flags, the Wayland it builds against, whether Mesa links
  `libwayland-server-compat`, the EGL platforms and extra options).
- A key no target uses any more stays until its directory is removed, which costs one rebuild of
  each key still in use.
- rootssh, devmode and hbchannel are made by their own scripts in `guest/layers/<name>/`
  (`meson/layer-script.py`). They hold no keys: they are the same for every VM, and each VM's SSH
  keys reach the guest through its per-VM layer.

## What may be distributed

The published build outputs are the same for every VM and every user of a firmware family.
Everything that makes an install, a VM or a user itself (a library's identity, state and keys, the
user's firmware and what is made from it, the checkout VM's state and logs, captures, raw
screenshots and recordings, test keys, `scratch/`) lives outside them and is never in a package.
That line is what a package of Beanjar follows: `packaging/shippable.py` checks the published
initramfs and what a package ships of `build/components` (run by `meson test -C build/host --suite
packaging` and by `packaging/debian/build.py`). The layers are linked against the firmware's
libraries but contain none of them; the soc layer's `libhal_crypto.so.0` has the emulator's own
model secret compiled in, which is not LG's (a SHA-256 of a fixed string,
`guest/layers/soc/src/libhal_crypto/hal-crypto.c`). The hbchannel component is the one exception to
"built from this tree and the wraps": it carries Homebrew Channel's pinned release IPK unpacked
(MIT; its prebuilt ARM tools and Mozilla's public CA bundle, `certs/cacert-*.pem`, which
`shippable.py` allows by that path). Reviewed README screenshots in `docs/assets/screenshots/` may
be committed; raw captures stay out of packages.

## Debian packages

`packaging/debian/build.py` assembles the packages from what the build lanes published, and the
GitHub workflows build and release them: `packaging/debian/README.md` ("Built on GitHub",
"Versions and compatibility", "arm64 packages from the PC") says how,
and `packaging/VERSION` is the one
version. The arm64 packages are cross-built on the PC against Debian's own arm64 libraries (`build/host-arm64`), so their dependencies are Debian's, not
Raspberry Pi OS's (whose FFmpeg has epoch 8). At each start the launcher checks what the guest
payload has: the target's components and the module parameters its `.ko` files declare
([Host and guest compatibility](../architecture/build-and-boot.md)).

## Host packages

Both machines run Debian 13 (trixie), and every host dependency but the prebuilt QEMU, FFmpeg and
neatvnc ("The prebuilt programs" above) is one of its packages: the build bundles nothing else
(the wraps in `subprojects/` are sources of the guest, plus the virtual camera's usbipdcpp). A
fresh machine is set up with metapackages built from the control files in
`packaging/debian/build-deps/`, the one list of host packages (`equivs` builds them); because an
installed package depends on them, `apt autoremove` cannot strip these dependencies.

```sh
packaging/debian/build-deps.sh host
sudo apt install ./build/packages/beanjar-build-deps-host_*_all.deb
```

The roles: `host` (both machines, to build `build/host` and to run VMs), `host-arm64` (the x86_64
workstation, for the arm64 cross build; needs `sudo dpkg --add-architecture arm64 && sudo apt
update` first, and co-installs with the amd64 libraries), `guest` (the x86_64 workstation, which
also builds the guest) and `readers` (firmware readers that run on the workstation only,
`host/helpers/rtk/rpc-table.py`). Install each as above with its role name. The role `host` has
GTK 4.18 and libadwaita 1.7.6 for Python and `blueprint-compiler`, which build the viewer's and
the manager's layouts (without them `beanjar-viewer` runs headless only and the
manager has its CLI only), and a layout that needs a newer GTK or libadwaita than the host's fails
to build. A host that runs regress VMs needs `zbar-tools` and `multimon-ng`, which read the codes
in the test streams.

What is not a package, and why:

- The guest's toolchain: the webOS SDK in `/opt/arm-webos-linux-gnueabi_sdk-buildroot` for webOS
  and SimpleSmart, or the [lgtv SDK](https://github.com/openlgtv/buildroot-nc4) in
  `/opt/arm-lgtv-linux-gnueabi_sdk-buildroot` for NetCast 4.5 (neither is a Debian package; both
  are openlgtv/buildroot-nc4 release assets, whose pins `scripts/build-packages.sh` names). The
  wraps built with it are 32-bit ARM against the firmware's ABI, or arm64 for the guest kernel;
  Wayland's native `wayland-scanner` must be exactly the Wayland being cross-built (Debian's is
  1.23).
- **mitmproxy** (`mode = "mitm"`) is the developer's or user's own, 12.0.1 or newer: Debian 13 has
  no package, so it is `pipx install mitmproxy`. `host/core/beanjar/network/mitmtool.py` finds it
  and checks the version; mitmweb runs in its own venv's interpreter, never mixed with Debian's
  packages. Without it a mitm VM goes out directly, and the tests that need it skip
  ([testing](testing.md)).
- **QEMU** (for its patches), **FFmpeg** (for the V4L2 Request API hwaccels Debian's lacks) and
  **neatvnc** with **aml** (which trixie does not have) and **virglrenderer** (trixie's 1.1.0 with
  a fence fix) are beanjar-vendor's prebuilt tarballs.
  Their patches, build scripts and the reasons for each are in
  [beanjar-vendor](https://github.com/mariotaku/beanjar-vendor).

Debian's own QEMU runs a VM wherever there is a DRM render node, but it keeps sending every frame
to a D-Bus display listener whose connection closed (each `beanjar screenshot` with no viewer
running leaves one), logging `Failed to call update` per frame per dead listener into `qemu.out`
(a Pi VM reached 43 MB); patch 0004 drops such a listener. So every host runs the patched QEMU,
which every host build publishes as `build/qemu`: the launcher (`paths.Tree.qemu`) runs `QEMU`
when it is set, else `build/qemu` (`beanjar-qemu`'s when installed), else Debian's QEMU from
`PATH` (with `qemu-system-modules-opengl`). Under WSL, where Mesa 25's software winsys takes
llvmpipe, the launcher and the viewer set `GALLIUM_DRIVER=d3d12` when `/dev/dxg` exists and
`/dev/dri` does not.
