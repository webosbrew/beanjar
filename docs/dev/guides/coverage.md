# Coverage of the host programs

A build directory of its own, `build/coverage`, builds the host programs with gcov, runs the host
unit tests, and reports per file how many lines and branches they ran: the C programs through gcovr
(or lcov), the VM manager (`host/core/beanjar`, `host/ui/beanjar_ui`) and beanjar-web
(`host/web/beanjar_web`) through coverage.py. It runs on the x86 PC; no VM, firmware or Pi is
involved. The mechanism is described in `meson/coverage/meson.build` and `meson/coverage/report.py`;
what it measured, with dates, is in [host coverage measurements](../../research/host-coverage.md).

## Running it

Debian packages: `gcovr`, `lcov`, `python3-coverage` (on top of the host build's).

```sh
meson setup build/coverage -Db_coverage=true -Doptimization=0 -Ddebug=true \
  -Dpublish_dir=$PWD/build/coverage/publish -Dfirmware_cache=disabled
meson compile -C build/coverage
meson test -C build/coverage                   # all host suites, in parallel (about 90 s)
ninja -C build/coverage coverage-report        # writes build/coverage/meson-logs/coverage-report/
```

`-Dpublish_dir` keeps the instrumented programs out of `build/`, where the checkout's VMs take
theirs. `-Doptimization=0` keeps lines and branches as written. For a fresh measurement, remove the
counters of the earlier runs first, since gcov and coverage.py add to what is there:

```sh
find build/coverage -name '*.gcda' -delete
rm -rf build/coverage/meson-logs/coverage-python
```

Meson's own `ninja -C build/coverage coverage` still works for the C side but does not apply
`meson/coverage/gcovr.cfg` and `lcovrc` (Meson reads them only from the source root), so it also
lists the tests' checkers and the generated files; `coverage-report` passes them with `--config`.
gcovr reads a config file's filters relative to that file's directory, hence `../../host/` there.

## What is measured

The C programs under `host/` and the Python packages `beanjar`, `beanjar_ui` and `beanjar_web`, in
every Python process of the tests (`meson/coverage/sitecustomize.py`, `COVERAGE_PROCESS_START`). A
process started with `-I` or `-S`, or with a `PYTHONPATH` that drops the inherited one, is not
measured. `kvm-haltpoll` is aarch64 only and is not built here. The netns tests run the build's own
relay (`BEANJAR_RELAY`, `paths.Tree.relay`), not the one published to `build/network/`.

## Stopping processes so their counters survive

gcov writes its counters at exit, and coverage.py at exit or on SIGTERM (`sigterm = true`); a
process ended with SIGKILL writes neither. Tests therefore stop what they started with SIGTERM
(`testunits.end()` in `tests/lib/testunits.py`), and use SIGKILL only after a timeout; before
`test_relay.py` did, relay.c read 84 % of lines instead of 95 %. `media-helper` has no SIGTERM
handler, so a coverage build links `meson/coverage/gcov-flush.c` into it (why it is not a signal
handler: its header; a first version done that way hung).
