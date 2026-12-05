# Testing

The tests come in four tiers, by what they need:

| Tier | Directory | Needs | Run by |
|------|-----------|-------|--------|
| unit | `tests/unit/<area>` | nothing built, no firmware, no VM | `pytest tests/unit` |
| integration | `tests/integration/<area>` | this checkout's builds (the host build, a guest build's layers), no firmware VM | `pytest tests/integration`, after the build |
| e2e | `tests/e2e` | the host build; stand-in firmware, QEMU and guest, no real VM | `meson test -C build/host --suite e2e` |
| regress | `tests/regress` | firmware, a VM host, booted VMs | `scripts/regress` ([building](build.md), "Regression runs") |

`meson test -C build/host` runs the unit, integration and e2e tiers of the host build (one Meson
test per tier and area, so `--suite unit`, `--suite integration`, `--suite vnc` select them) and the
compiled checks; `meson test -C build/guest-<target>` the guest build's own (the `layers` area). The
tests are pytest's (Debian's `python3-pytest`); `pyproject.toml` at the top of the tree holds its
settings.

## Running

```sh
pytest tests/unit                          # from a fresh clone: no build needed
meson compile -C build/host
pytest tests/integration                   # against build/host
meson test -C build/host                   # both, and the compiled checks
meson test -C build/host --suite unit      # one tier; --suite manager, --suite vnc: one area
meson test -C build/host --suite e2e       # the CLI end to end; e2e-usb: one module
pytest tests/unit/manager/test_targets.py -k refused   # one file, some tests
meson test -C build/guest-k8lp-mullet integration-layers
```

The integration tests find the build's programs in `artefacts.json`, which Meson writes into the
build directory (`tests/meson.build`, `build/host/tests/artefacts.json`); `BEANJAR_TEST_ARTEFACTS`
names another one (a guest build's, an arm64 host build's). What a build does not have is skipped,
with the reason (`pytest -ra` lists them). Under Meson, a test whose every case skipped shows as
SKIP, as an exit status 77 does.

`tests/integration/network/test_mitm_addon.py` needs mitmproxy, the developer's own (`pipx install
mitmproxy`, 12.0.1 or newer): Meson runs it through `run-mitm-addon.py` (`integration-mitm-addon`),
with the Python of the mitmweb `mitmtool.py` finds (the interpreter its shebang names), or skips
saying why; under the system Python it is skipped. `test_netns.py` and the web `check-mitm.py` run
that mitmweb and skip without it.

## The e2e tier

`tests/e2e` runs `beanjar` as a user types it: each command line through `/bin/sh -c`, with the
checkout's CLI first on `PATH`, checked by its exit status, stdout, stderr and, with `--json`, the
parsed object. Each module (one Meson test, `e2e-<module>`, run in parallel) gets its own fixture
world (`tests/lib/world.py`: its own HOME, library and stub repository, `VM_SYSTEMD=0`), whose VMs
are made with `beanjar create` from a firmware stand-in (`add_target` builds another target's with
`mksquashfs`). `HOST/NAME` runs through the loopback host (`tests/fakes/fake-ssh`: another world).

`test_commands.py` reads the command tree from `beanjar --help` and fails for a leaf command that
has no test in the tier (`tests/e2e/commands.py` names where each is tested), and checks the
conventions for all of them: a group without a verb, a wrong order, a missing VM, `--json` errors.

A VM is the stand-in launcher (`fake-vm`) and QEMU (`qemu-system-fake`), with the build's real
programs where a command reaches one (beanjar-vnc, the headless viewer, beanjar-virtpad and
beanjar-virtcam, the tuner feeder, the shell relay). The stand-in QEMU's ends are turned on by
variables of `beanjar start`'s environment:

| Variable | The stand-in QEMU plays |
|----------|-------------------------|
| `FAKE_DISPLAY=WxH`, `FAKE_AUDIO` | its D-Bus display (`fake-qemu.py`): `run/input.log` records the keys, pointer, touches and IR codes that arrive |
| `FAKE_GUEST=1`, `FAKE_SENSORS` | a booted guest (`tests/lib/guestend.py`): its console, shell agent, mic, micom and a guest root of files (`run/guest-root`) the commands' lines read and write in a real `/bin/sh` |
| `FAKE_USBREDIR_GUEST` | the guest's USB stack on each usb-redir socket (`tests/fakes/fake-usbredir-guest.c`): `run/usb-ID.guest.log`, a camera's frames in `run/usb-ID.frames.mjpeg` |
| `FAKE_TUNER=atsc` | the guest's tuner, fed by the real feeder: `run/tuner-rx.ts` |
| `FAKE_MITM=1` | mode=mitm's network namespace and a stand-in mitmweb on loopback |

What a stand-in receives is checked with standard tools where there is one (`tsp` and `ffprobe` on
the tuner's stream, `ffprobe` on camera frames and the microphone's audio, `edid-decode` on the
sound bar's formats); a test skips, with the reason, when its tool is absent. The tier writes
nothing outside its worlds, and each world's teardown fails for a process it left running.

## The UI unit tests

The windows are tested in the unit tier too, on stand-ins of what they ask, with nothing built:
`tests/unit/ui` (area `ui`) starts its own Xvfb (`tests/lib/headless.py`: a free display number,
the abstract socket, never the desktop's display or a Wayland compositor) before anything imports
GTK, and compiles the layouts from `host/ui/data` with blueprint-compiler, as `--ui-dir` does. A
machine without Xvfb, GTK 4 and libadwaita for Python or blueprint-compiler skips them, saying
which.

- The manager (`test_manager.py`) runs `gui.Manager` on `tests/lib/fakebackend.py`, a scripted
  `Backend` (`host/ui/beanjar_ui/manager/backend.py`: everything the window asks of the library,
  the core and the CLI, and its threads, timers and file monitors). Its VMs and hosts change on
  demand, a method fails with `fail()`, `calls` logs what was asked, an operation runs until
  `op.finish(rc)`, and the timers run only when `fire(ms)` says so. The window over the real
  backend is `tests/integration/ui`'s.
- The viewer's widgets (`test_viewer_widgets.py`) are built without its C core: the status bar
  fed `RemoteStats` lines, the link field for echo timings at `link.py`'s limits, the USB, Sound
  and Tuner popovers on a stand-in `devices.Cli`, and the remote's and the header's keys on a
  stand-in core that logs the IR codes. The viewer on its core is `tests/integration/viewer`'s.
- The web pages (`tests/unit/webui`, area `webui`) run in headless Chromium driven over
  `--remote-debugging-pipe` (`tests/lib/cdp.py`'s `PipeBrowser`), each test a tab in a browser
  context of its own. There is no server and no port: the Fetch domain hands every request to
  `tests/lib/fakeweb.py`'s `FakeWeb`, which answers with the files of
  `host/web/beanjar_web/static` and a scripted API (`rows`, `answers`, and `requests`, what the
  page asked), and a script run in each new document stands in for the WebSockets and for noVNC
  (`window.testSockets`, `window.testRfbs`). Without Chromium they skip. The pages against a
  served beanjar-web are `tests/integration/web`'s.

## The media caps check

`tests/regress/media-caps-check.py` compares what our media stand-ins declare with what each
firmware's own stock elements declare, for every target of `tests/regress/tv-expect`, without a VM:

```sh
tests/regress/media-caps-check.py                     # every target, about 15 s once built
tests/regress/media-caps-check.py --target 'o22*'     # some targets (fnmatch)
tests/regress/media-caps-check.py --suggest           # also print entries for what is not recorded
```

For each target it builds the soc layer's plugin files in `build/guest-<target>` (ninja, under the
build lock; `--no-build` takes them as they are) and mounts the firmware that `tv-expect` names, from
the host's firmware collections, read-only with squashfuse. `capsprobe`
(`tests/regress/mediacaps/capsprobe.c`, built with the webOS SDK) then loads each stock media
plugin file the soc layer replaces, and our file for it, into the firmware's own GStreamer under
`qemu-arm`, and prints every factory the file registers with its rank, long name, klass and pad
templates, without making an element. The two are compared factory by factory, the caps with
GStreamer's `Gst.Caps.is_equal` (`tests/regress/lib/mediacaps.py`). The expected formats are never
written down: they are what the stock file registers in that firmware.

The stand-ins take what they declare from the same source: each chip's `gst_stock` (beside its
`gst_elements` in `guest/layers/soc/<chip>/meson.build`) names a target whose firmware's stock
elements it stands in for, and `scripts/media-stock-tables` writes what that firmware's stock plugin
files register, read the same way, to `guest/layers/soc/src/video/stock/<gst_stock>/`, which
`src/stock.h` gives the stand-ins (`--list` shows which targets take each). Rerun it after a change
of `gst_stock` or of capsprobe; a target whose stock elements differ from its `gst_stock`'s fails
this check, and gets a `gst_stock` of its own.

A difference fails unless `tests/regress/media-caps.toml` records it, as intended (with the reason)
or as known drift (with the reason and the issue that removes it); an entry that no longer matches a
checked target fails too, so the file is cut down with each fix. A target whose firmware is not in
the host's collections is skipped, saying so, as the expected formats come only from the firmware;
when none can be checked, or `qemu-arm`, squashfuse, the SDK or GStreamer for Python is missing, the
check exits 77. `tests/unit/regress/test_media_caps.py` tests the comparison and the file's form
without firmware.

## In CI

The Tests workflow (`.github/workflows/tests.yml`) runs on every pull request and push to main, in
this repository and the public one, with no secrets. Its jobs run `scripts/tests-ci.sh` in a
`debian:trixie` container, as root:

- `lint`: `scripts/format check`, `reuse lint` and `tests/unit/formatting`, with Debian's
  clang-format and reuse and the pinned ruff and pre-commit from pipx (Debian 13 has no ruff, and
  its pre-commit is older than `.pre-commit-config.yaml` asks for).
- `unit`, on amd64 and arm64 natively: role host's build dependencies and the vendored prebuilts,
  as the Packages workflow installs them, a host build, then `meson test --suite unit` (every unit
  area under pytest and the compiled checks), with the failures' logs.

The integration tier is not run there: some of its tests need what a container lacks (a user
systemd, TUN, a writable `/proc/sys`) or more than role host declares. A unit test must therefore
give the same result on any machine, as root too: what it reads of the host (its architecture,
accelerator, CPUs, an installed beanjar) is pinned or mocked, and a tool it lacks is a skip.

To reproduce a job locally, in a throwaway container on a clean clone (it installs packages and
leaves root-owned files in `build/`):

```sh
git clone . /path/to/clone
docker run --rm -v /path/to/clone:/src debian:trixie /src/scripts/tests-ci.sh unit   # or lint
```

## Layout

```
pyproject.toml            tool settings (ruff, pytest)
tests/
  conftest.py          the fixtures: top, artefacts, artefact(name), run_check
  meson.build          the Meson tests of both tiers, artefacts.json
  lib/                 helpers the tests import (testunits, rfbclient, launchkit, ...)
  fakes/               stand-ins the tests run: fake-qemu.py, fake-vm, qemu-system-fake, ...
  unit/<area>/         test_*.py; compiled checks (check-*.c) with tests/unit/meson.build
  contract/            the interfaces between hosts, run with the unit tier (below)
  e2e/                 the CLI end to end on stand-ins (above): one test_*.py per area of commands
  integration/<area>/  test_*.py, and the check-*.py programs they run
  regress/             the boot suite's guest scripts (guest.sh, tv.sh), data and app
    lib/               scripts/regress's library: tvsuite, checklist, device_census, teeref
    <area>/            what runs in or against a booted VM: guest programs, guest scripts, VM checks
```

`tests/contract` is part of the unit tier (`--suite unit`, or `--suite contract` alone): one
fixture per interface that crosses hosts, the tests that the code still produces and reads those
shapes, a manifest that ties the fixtures to `compat.PROTOCOL`, and a loopback session between two
fixture worlds. A change to an interface between hosts changes its fixture, bumps the protocol and
updates the manifest in one commit ([manager](../architecture/manager.md#the-protocol-between-hosts)).

An area is what a test exercises: `manager` (the core and its CLI), `launch` (the host runtime),
`vnc`, `viewer`, `web`, `ui` and `webui` (the windows and the web pages), `kernel` (the guest
modules' code compiled on the host), `gl`, `packaging`, and so on. A test goes in the area of the code it tests, in the tier of what it needs.

## Writing a test

- A test module is `test_*.py`. Plain functions with `assert`, fixtures for the setup they share,
  `tmp_path` for files, `pytest.mark.parametrize` for tables. Older files keep `unittest.TestCase`
  classes, which pytest runs as they are.
- Every unit test runs with an empty temporary `HOME` and XDG directories and without `BEANJAR_*`
  variables (`tests/unit/conftest.py`), so the hosts, library and settings of the machine it runs on
  cannot reach it; a test that needs a host or a library creates its own.
- A unit test must pass from a fresh clone: it writes nothing into the checkout and needs nothing
  from `build/`. What it needs from the host (a C compiler, `unsquashfs`, the unpacked kernel
  source) it checks first and skips without.
- An integration test takes what it runs from the `artefact` fixture (`artefact("vnc")`), never from
  a path it guesses. A new artefact is a new entry in `tests/meson.build` (or, for a guest build,
  in the top `meson.build`'s `guest_test_artefacts`).
- A check that is a program of its own (it starts and ends servers and stand-ins, needs a display or
  another Python) stays `check-*.py` beside the test that runs it with `run_check`: its exit status
  77 is a skip, with its last output line as the reason.
- Compiled checks (`check-*.c`) are Meson's: `executable()` and `test()` in the tier's `meson.build`.
- A new area needs its line in `tests/meson.build`'s list of areas (with a timeout), so that Meson
  runs it; pytest finds it by itself.
