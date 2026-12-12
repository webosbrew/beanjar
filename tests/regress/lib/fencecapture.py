# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The boot step's WebAppMgr check, and the capture of a lost GPU fence when it fails.

Rarely a graphics boot blocks the compositor forever in poll() on a virtio-gpu sync_file (a fence that
never completes); WebAppMgr hangs at its Wayland connect behind it, com.palm.webappmanager never
registers, every app launch fails and boot-done comes only by bootd's timeout. The runner used to
pass that boot and then fail four media steps one by one. Now the boot step ends there, with
WAM_REASON, and the evidence is kept before the VM is stopped (capture): the guest's side
(tests/regress/fence/fence-state.sh, fenceprobe) and, where the VM's GPU is a vhost-user-gpu
process, the host's (host-backend.py).

scripts/regress calls these with its own guest_step and Host.run; the functions here take them as
callables, so tests/unit/regress/test_fencecapture.py runs them with none."""

NO_BACKEND = "no vhost-user-gpu backend"
WAM_REASON = "WebAppMgr not on the bus at boot-done"
# what the check puts into the VM's share (vm-launcher put): the guest script, the built probe
PUT = ("tests/regress/fence", "build/tests/regress/fence")


def wam_expected(platform, headless):
    """Whether the boot step checks for WebAppMgr: a webOS target with graphics. A headless run has
    none (the headless layer keeps it from starting), nor does NetCast or SimpleSmart. Whether the
    firmware itself has WebAppMgr the guest says (guest.sh's wam step: WAM SKIP)."""
    return platform == "webOS" and not headless


def judge_wam(rc, text):
    """(verdict, detail) of guest.sh's wam step output: PASS, SKIP (the firmware has no WebAppMgr or
    no ls-monitor to ask), FAIL (not on the bus), or UNKNOWN when the step said nothing usable (it
    timed out or the shell failed: not the hang's evidence, so the boot is judged as before)."""
    for line in text.splitlines():
        words = line.split(None, 2)
        if words[:1] == ["WAM"] and len(words) >= 2 and words[1] in ("PASS", "SKIP", "FAIL"):
            return words[1], words[2] if len(words) > 2 else ""
    return "UNKNOWN", f"rc {rc}"


def failed(verdict):
    """Whether the boot step fails (and the apps' steps are not run) on judge_wam's verdict."""
    return verdict == "FAIL"


def backend_command(run_dir, out):
    """The shell command on the VM host that writes out/fence-host.txt from host-backend.py run on the
    instance's vhost-user-gpu process and the backend's own log; with none (this host's VM has another
    GPU: software, or a board's) it writes nothing and says so. The backend is QEMU's sibling, not its
    child (the launcher execs it through beanjar.display.gpu_backend), so it is found by its stdout,
    the instance's own gpu-backend.out."""
    return (
        f"log=$(readlink -f {run_dir}/gpu-backend.out 2>/dev/null); b=; "
        f"for p in $(pgrep -x vhost-user-gpu); do "
        f'[ -n "$log" ] && [ "$(readlink /proc/$p/fd/1 2>/dev/null)" = "$log" ] && b=$p; done; '
        f'if [ -z "$b" ]; then echo "{NO_BACKEND} writing {run_dir}/gpu-backend.out"; exit 0; fi; '
        f'{{ python3 tests/regress/fence/host-backend.py "$b"; echo "== gpu-backend.out"; '
        f"cat {run_dir}/gpu-backend.out 2>/dev/null; }} > {out}/fence-host.txt 2>&1; "
        f"echo kept"
    )


def vring_command(run_dir, out):
    """The shell command on the VM host that writes out/fence-vring.txt: the GPU's virtqueue indices
    in the guest's RAM, read through QEMU's QMP (host-vring.py)."""
    return (
        f"python3 tests/regress/fence/host-vring.py {run_dir} > {out}/fence-vring.txt 2>&1 "
        f"&& echo kept"
    )


def capture(guest, host, run_dir, out):
    """Keep the fence state in out (the target's directory on the VM host): out/fence-vring.txt, the
    GPU's virtqueues (first: the guest's fenceprobe submits work that moves them), out/fence.txt,
    the guest's (the fence step's own output), and out/fence-host.txt, the backend's. guest(step) runs a
    guest.sh step and returns its status (124: timed out), host(command) a shell command on the VM host and returns
    (status, output). Each part is tried whatever the other did; the parts that produced something,
    by name."""
    kept = []
    rc, text = host(vring_command(run_dir, out))
    if rc == 0 and text.strip() == "kept":
        kept.append("vring")
    host(f"host/scripts/vm-launcher put {' '.join(PUT)} >/dev/null 2>&1; true")
    if (
        guest("fence") != 124
    ):  # timed out: the guest is as wedged as the compositor; the host's half stays
        kept.append("guest")
    rc, text = host(backend_command(run_dir, out))
    if rc == 0 and text.strip() == "kept":
        kept.append("host")
    return kept
