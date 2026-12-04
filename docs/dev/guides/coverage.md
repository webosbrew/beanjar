# Coverage of the host programs

A build directory of its own, `build/coverage`, builds the host programs with gcov, runs the
host unit tests, and reports per file how many lines and branches they ran: the C programs
through gcovr (or lcov), the VM manager (`host/core/beanjar`, `host/ui/beanjar_ui`) and beanjar-web
(`host/web/beanjar_web`) through coverage.py. It runs on
the x86 PC; no VM, firmware or Pi is involved.

## Running it

Debian packages: `gcovr`, `lcov`, `python3-coverage` (on top of the host build's).

```sh
meson setup build/coverage -Db_coverage=true -Doptimization=0 -Ddebug=true \
  -Dpublish_dir=$PWD/build/coverage/publish -Dfirmware_cache=disabled
meson compile -C build/coverage
meson test -C build/coverage                   # all host suites, in parallel (about 90 s)
ninja -C build/coverage coverage-report        # the report below
```

`-Dpublish_dir` keeps the instrumented programs out of `build/`, where the checkout's VMs take
theirs. `-Doptimization=0` keeps lines and branches as written. For a fresh measurement, remove
the counters of the earlier runs first, since gcov and coverage.py add to what is there:

```sh
find build/coverage -name '*.gcda' -delete
rm -rf build/coverage/meson-logs/coverage-python
```

`coverage-report` writes `build/coverage/meson-logs/coverage-report/`:

- `summary.txt`: per file, lines and branches run, with totals per directory. It is also printed.
- `c/index.html`: gcovr's per-line HTML of the C files.
- `python/index.html`: coverage.py's HTML of the manager.

Meson's own `ninja -C build/coverage coverage` still works for the C side. It writes
`coverage.txt`, `coverage.xml` and the lcov HTML `coveragereport/` into `meson-logs/`.
`meson/coverage/gcovr.cfg` limits the report to `host/`; `coverage-report` passes it to gcovr with
`--config`. gcovr reads a config file's filters relative to that file's directory, so the filter
is `../../host/`; `host/` there matched nothing. Meson itself only reads `gcovr.cfg` and `.lcovrc` from the source root, so its own
`coverage` target does not apply them: it also lists the tests' checkers and the generated files.
`meson/coverage/lcovrc` is the equivalent for lcov (`--config-file`).

## What it measures

- **C:** `beanjar-relay` and `beanjar-lan-helper` (`host/helpers/network`); `media-helper` and
  `host/media`; the viewer core `libbeanjar-viewer-core.so` and `viewer-headless`
  (`host/viewer/core`); `beanjar-vnc` (`host/vnc`); `beanjar-virtcam` and `virtpad`
  (`host/helpers`). `kvm-haltpoll` is aarch64 only and is not
  built here. gcovr counts a branch as covered when it is taken.
- **Python:** `host/core/beanjar`, `host/ui/beanjar_ui` and `host/web/beanjar_web`, in every Python process of the tests. That includes the
  CLI, the launcher, the units and netns, which the tests start as their own processes. The
  test setup (`meson/coverage/meson.build`, the default setup of a `-Db_coverage=true` build)
  puts `meson/coverage/sitecustomize.py` on `PYTHONPATH` and sets `COVERAGE_PROCESS_START` to
  the build's `coveragerc`. Each process writes a parallel data file, and `coverage-report`
  combines them. A process started with `-I` or `-S`, or with a `PYTHONPATH` that drops the
  inherited one, is not measured.

## Stopping processes so their counters survive

gcov writes its counters at exit, and coverage.py writes at exit or on SIGTERM
(`sigterm = true`). A process ended with SIGKILL writes neither. Tests therefore stop what they
started with SIGTERM, and use SIGKILL only after a timeout. `testunits.end()` (`tests/lib/testunits.py`) does this
for the manager tests. Before `test_relay.py` did, relay.c read 84 % of lines instead of 95 %.

`media-helper` has no SIGTERM handler, so the default action would end it without writing
anything. A coverage build links `meson/coverage/gcov-flush.c` into it. That file blocks SIGTERM
and SIGINT before `main` and waits for them in a thread of its own, which writes the counters
and ends the process with the signal. It cannot be a signal handler: gcov takes locks a decoder
thread may hold, and a first version done that way hung. `beanjar-relay` (signalfd),
`beanjar-vnc` and `viewer-headless` exit cleanly on SIGTERM by themselves.

The netns tests run the build's own relay (`BEANJAR_RELAY`, `paths.Tree.relay`), not the one
published to `build/network/`.

## First measurement (2026-10-13)

The whole host suite, 46 tests passed and 2 skipped (packaging checks that need a published
tree). Lines and branches run:

| Program | Lines | Branches |
|---|---|---|
| beanjar-relay | 94.9 % (240/253) | 67.2 % (164/244) |
| beanjar-lan-helper | 0 % (0/97) | 0 % (0/84) |
| media-helper + host/media | 78.4 % (1034/1319) | 52.1 % (771/1479) |
| viewer core (libbeanjar-viewer-core) | 47.9 % (904/1887) | 28.0 % (490/1752) |
| viewer-headless | 49.4 % (76/154) | 31.1 % (76/244) |
| beanjar-vnc | 92.6 % (313/338) | 64.7 % (238/368) |
| Python manager (beanjar) | 84.7 % (7249/8554) | 78.5 % (2761/3519) |

The weakest spots:

- **`beanjar-lan-helper`:** no test runs it. `test_netns_lan.py` uses a stand-in through
  `BEANJAR_LAN_HELPER`, because the real helper needs CAP_NET_ADMIN.
- **Viewer core, `audio.c`:** 6 %. The D-Bus audio listener (`registered`, `on_init`,
  `on_write`) never runs, because the stand-in QEMU offers no audio.
- **Viewer core, `media.c`, `media-ipc.c` and `media-frame.c`:** 15 %, 0 % and 0 %. The viewer's
  video path is not run: `reader`, `media_update`, `draw_stream`, `import_drm`, `media_close`.
  `check-media-mix` drives only the mixer.
- **Viewer core, other functions:** `video.c` is at 38 %, and `core.c`'s
  `capture_render_frame`, `scanout_dma` and `scanout_map` never run.
- **`viewer-headless`:** `load_replay` and the evdev input never run.
- **host/media:** `codec.c` 54 % (the hardware decoder path: `hw_device`, `get_format`),
  `export.c` 66 % (`export_frame`), and the 10-bit conversions in `frame.c` (`p010_to_nv12`,
  `to_8bit`).
- **Python:** `lls.py` 44 % (`generate`, `generate_nyx`, `extract`, `tvconfig`), `launch.py`
  65 % (`run`, `qmp`, half of `main`), `ui.py` 70 % and
  `netns.py` 73 % (`off`, part of `lan`).

## Measurement of 2026-11-28

The whole host suite, headless (`env -u WAYLAND_DISPLAY GDK_BACKEND=x11 xvfb-run -a meson test -C
build/coverage`): 55 passed, 1 skipped (`integration-packaging`, which needs a published tree),
1 failed (`integration-web`: check-web ran past its 90 s limit once beanjar-web was measured too;
the limit is 240 s since, and `integration-web` then passed on the same counters). From fresh
counters. Totals: C 69.1 % of lines (9616/13919) and 51.8 % of branches (5692/10991); Python
83.1 % of lines (26383/31735) and 76.8 % of branches (9484/12356).

| Program | Lines | Branches |
|---|---|---|
| beanjar-relay | 84.5 % (377/446) | 71.8 % (227/316) |
| beanjar-lan-helper | 0 % (0/97) | 0 % (0/84) |
| media-helper + host/media | 78.4 % (2497/3185) | 63.1 % (1603/2539) |
| viewer core (libbeanjar-viewer-core) | 64.1 % (3077/4800) | 49.1 % (1623/3306) |
| viewer-headless | 44.2 % (117/265) | 35.7 % (104/291) |
| beanjar-vnc | 72.8 % (2305/3168) | 58.4 % (1232/2109) |
| beanjar-virtcam | 71.9 % (914/1271) | 46.2 % (660/1430) |
| virtpad | 47.9 % (329/687) | 26.5 % (243/916) |
| Python manager (beanjar) | 83.9 % (19852/23657) | 78.3 % (7541/9636) |
| GTK manager and viewer (beanjar_ui) | 79.3 % (5094/6427) | 68.8 % (1414/2054) |
| beanjar-web (beanjar_web) | 87.0 % (1437/1651) | 79.4 % (529/666) |

Since the first measurement the C side has grown from about 4 000 to 13 900 lines. Files at or
near 0 %: `host/viewer/core/remote.c` (0/782), `host/helpers/virtpad/main.cpp` (0/248),
`host/helpers/virtcam/main.cpp` (0/132), `host/helpers/network/lan-helper.c` (0/97),
`host/vnc/frames.c` (3/158), `host/vnc/h264v4l2.c` (3/88) and `host/vnc/v4l2.c` (4/83); the
last three need GBM buffers or a V4L2 encoder, which the PC's fake QEMU does not give
(`check-rate` skips with "gbm_bo_create failed").

## Measurement with the e2e tier (2026-11-28)

The same run with the e2e tier (`tests/e2e`, nine modules) added, from fresh counters: 69 Meson
tests in 326 s, 63 passed, 1 skipped (`integration-packaging`), 4 failed and 1 timed out under
the load of the whole suite instrumented at once (`unit-publish` past its 60 s, check-vnc past
its 90 s, `test_viewer.py::test_gtk`, two `test_gamepad.py` cases whose fake pad had not answered
yet, and two `e2e-remote` cases, which found the remote pipe's ordering fixed since). Each passed
when run again alone on the same counters. Totals: C 74.2 % of lines (10335/13932) and 56.2 % of
branches (6173/10991); Python 85.1 % of lines (27012/31738) and 78.8 % of branches (9738/12351).

| File | Lines before | Lines now | Branches now |
|---|---|---|---|
| `host/viewer/core/remote.c` | 0 % (0/782) | 45.1 % (353/782) | 33.3 % (157/472) |
| `host/vnc/remote.c` | 95.5 % (192/201) | 95.5 % (192/201) | 77.3 % (167/216) |
| `host/helpers/virtpad/main.cpp` | 0 % (0/248) | 77.4 % (192/248) | 42.1 % (192/456) |
| `host/helpers/virtcam/main.cpp` | 0 % (0/132) | 77.3 % (102/132) | 41.9 % (83/198) |
| `host/helpers/network/lan-helper.c` | 0 % (0/97) | 0 % (0/97) | 0 % (0/84) |
| `host/core/beanjar/tuner/atsc.py` | 55.4 % (170/307) | 94.5 % (290/307) | 84.9 % (107/126) |
| `host/core/beanjar/display/pipe.py` | 85.8 % (289/337) | 93.8 % (316/337) | 90.8 % (109/120) |
| `host/core/beanjar/cli/devices.py` | 68.4 % (242/354) | 96.1 % (344/358) | 86.6 % (103/119) |

The Python manager (`beanjar`) went from 83.9 % to 86.5 % of lines (20475/23671) and from 78.3 %
to 80.8 % of branches (7788/9633). `lan-helper.c` stays at 0 %: only a `link=lan` VM's network
namespace runs it, which needs CAP_NET_ADMIN and a real launch, so neither the stand-in VMs nor
the integration tier reach it.

## Measurement with the UI unit tests (2026-11-28)

The whole host suite again, headless and from fresh counters, with the manager's, the viewer
widgets' and the web pages' unit tests added (`tests/unit/ui`, `tests/unit/webui`;
[testing](testing.md), "The UI unit tests"): 70 Meson tests, 61 passed, 1 skipped
(`integration-packaging`), and under the load of the whole suite instrumented at once 3 failed
and 5 timed out (check-gui, check-gtk and check-web past their limits; `unit-regress` and four e2e
modules past theirs). Those eight passed when run again, two at a time, on the same counters.
Totals: Python 87.0 % of lines (27737/31890) and 80.7 % of branches (9971/12357), from 85.1 %
and 78.8 %; C 74.1 % of lines, as before (these tests run no C).

| File | Lines before | Lines now | Branches now |
|---|---|---|---|
| `host/ui/beanjar_ui/manager/gui.py` | 76.9 % (1365/1774) | 90.3 % (1485/1645) | 85.0 % (466/548) |
| `host/ui/beanjar_ui/manager/widgets.py` | 93.1 % (420/451) | 96.5 % (435/451) | 88.8 % (135/152) |
| `host/ui/beanjar_ui/manager/backend.py` (new) | - | 81.9 % (221/270) | 75.0 % (21/28) |
| `host/ui/beanjar_ui/viewer/devices_ui.py` | 15.1 % (52/344) | 87.8 % (302/344) | 70.5 % (86/122) |
| `host/ui/beanjar_ui/viewer/main.py` | 39.4 % (126/320) | 41.6 % (133/320) | 35.8 % (53/148) |
| `host/ui/beanjar_ui/viewer/statusbar.py` | 86.1 % (93/108) | 100 % (108/108) | 100 % (28/28) |
| `host/ui/beanjar_ui/viewer/preview.py` | 0 % (0/66) | 53.0 % (35/66) | 40.0 % (4/10) |
| `host/web/beanjar_web` | 86.9 % (1435/1651) | 87.0 % (1437/1651) | 79.3 % (528/666) |

The manager's package went from 84.5 % to 92.1 % of lines and the viewer's from 74.0 % to
85.0 %. `gui.py` has fewer lines because what it asked of the core moved to `backend.py`, whose
uncovered lines are the paths only the integration checks' real library takes when it fails.
`viewer/main.py` stays low: `run` and `run_viewer` start the viewer on its C core, which the
unit tests do not load. `preview.py`'s `remote_preview` (its own application and main loop) is
not run, only `render_widget`. `host/web` does not move: the web pages' tests run the pages'
JavaScript in Chromium, which coverage.py does not see, and no server.
