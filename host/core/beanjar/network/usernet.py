# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The user-mode network (docs/dev/architecture/network.md, "The user-mode network"): what runs QEMU
for link=nat without a network namespace (qemu.py's wrap "usernet": mode=direct, and mode=mitm on a
host without unprivileged network namespaces). The launcher calls run() with QEMU's argv in place
of running QEMU itself.

run() makes the socket directory (NETNS_SOCK_DIR, which the VM's unit sets to its RuntimeDirectory,
or a new webos-usernet-* in TMPDIR), starts lg_mock.py --unix there when LG's services are mocked
(NET_LG_SERVICES, default mock), then beanjar-slirp (host/helpers/network/slirp.c: libslirp behind
a filter of the guest's frames, argv()), waits for each one's "ready", runs QEMU with its netdev
(NETDEV, the stream socket filled in) and stops the helpers when QEMU exits. Nothing here needs
Linux: no namespace, no ip, no /proc; POSIX processes and Unix stream sockets only.

Env: NET_LAN_ACCESS, NET_LG_SERVICES, NETNS_FWD ("hostport:guestport ..."), LISTEN_ADDRESS and
VM_ADDRESS (qemu.py), NETSTUB_CA (the CA lg_mock.py's HTTPS certificates are issued by),
LG_MOCK_COUNTRY, NETNS_LOG_DIR (the helpers' logs), RUN_DIR (mitmweb.json, when a mode=mitm VM runs
here without its proxy: MITM_REASON).
"""

import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile

from .. import paths
from ..runtime import hostswap
from . import netns

# QEMU's netdev: a stream on beanjar-slirp's socket (SOCKET in the socket directory); qemu.py puts
# NETDEV in QEMU's argv, run() completes it with the socket's path
NETDEV = "stream,id=net0,server=off,addr.type=unix,addr.path="
SOCKET = "net.sock"
SERVICES = "guest-services"  # PORT.sock: reached by the guest at SERVICE:PORT
# vm-launcher guest-service runs a command with these: where to listen (SERVICES) and
# beanjar-slirp's pid, the one peer a connection of the guest's comes from (http-token.py checks it)
SERVICES_ENV = "BEANJAR_GUEST_SERVICES"
SLIRP_PID_ENV = "BEANJAR_GUEST_SLIRP_PID"
INFO_FILE = "usernet.json"  # in RUN_DIR while the VM runs: {"services": DIR, "slirp_pid": PID}
LG_MOCK = "lgmock"  # lg_mock.py --unix's directory
SERVICE = netns.MOCK_DNS  # 10.0.2.254, as in the namespace
MOCK_PORTS = {53: "dns", 80: "http", 443: "https"}
MITM_REASON = (
    "this host has no unprivileged network namespaces, which the inspector needs: the guest runs "
    "on the user-mode network without it"
)


class Error(Exception):
    pass


def available(env):
    """Whether mode=mitm's namespace can run here: Linux with `unshare -rn`. Else such a VM runs
    on the user-mode network without the proxy (qemu.py)."""
    if not sys.platform.startswith("linux") or not shutil.which("unshare", path=env.get("PATH")):
        return False
    r = subprocess.run(
        ["unshare", "-rn", "true"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return r.returncode == 0


def argv(env, helper, rundir, refused_lg=()):
    """beanjar-slirp's command line for env (NET_LAN_ACCESS, NET_LG_SERVICES, NETNS_FWD,
    LISTEN_ADDRESS, VM_ADDRESS); refused_lg: LG's literal addresses (lg_hosts.refused_addresses),
    refused when LG's services are mocked."""
    lan = netns.lan_access(env)
    mock = netns.lg_mock(env)
    out = [helper, "--socket", os.path.join(rundir, SOCKET)]
    for n in netns.block_nets(lan):
        out += ["--refuse", n]
    out += ["--refuse-host", "loopback" if lan else "all"]
    if mock:
        for a in refused_lg:
            out += ["--refuse", f"{a}/32"]
        out += ["--dns", SERVICE, "--dns-socket", os.path.join(rundir, LG_MOCK, "dns-udp.sock")]
        for port, name in MOCK_PORTS.items():
            out += ["--service", f"{port}={os.path.join(rundir, LG_MOCK, name + '.sock')}"]
    out += ["--service-dir", os.path.join(rundir, SERVICES)]
    listen = env.get("LISTEN_ADDRESS") or env["VM_ADDRESS"]
    for f in env.get("NETNS_FWD", "").split():
        host, guest = f.split(":", 1)
        out += ["--forward", f"{listen}:{host}={guest}"]
    return out


def qemu_argv(argv_, rundir):
    """QEMU's argv with NETDEV completed by the stream socket's path."""
    if NETDEV not in argv_:
        raise Error("usernet: QEMU's argv has no user-mode netdev (qemu.py's NETDEV)")
    return [a + os.path.join(rundir, SOCKET) if a == NETDEV else a for a in argv_]


def _ready(p, log_path, who, timeout=10):
    """p once it says "ready" on stdout, else Error with the last line of its log."""
    with p.stdout:
        ok = select.select([p.stdout], [], [], timeout)[0] and p.stdout.readline() == b"ready\n"
    if ok and p.poll() is None:
        return p
    _kill([p])
    try:
        with open(log_path) as f:
            why = f.read().strip().splitlines()[-1:]
    except OSError:
        why = []
    raise Error(f"usernet: {who} failed: {why[0] if why else 'no reply'} (see {log_path})")


def _start(cmd, env, log_path, who):
    with open(log_path, "w") as log:
        p = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=log,
            start_new_session=False,
        )
    return _ready(p, log_path, who)


def _kill(procs):
    for p in procs:
        if p.poll() is None:
            try:
                p.terminate()
            except ProcessLookupError:
                pass
    for p in procs:
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def _lg_mock(env, tree, rundir, logdir):
    """lg_mock.py --unix in rundir/LG_MOCK: the guest's resolver, online check and SDP answers,
    its HTTPS certificates from NETSTUB_CA (made if missing, as netns._lg_mock does)."""
    where = os.path.join(rundir, LG_MOCK)
    os.makedirs(where, mode=0o700, exist_ok=True)
    tls = []
    if env.get("NETSTUB_CA"):
        subprocess.run(
            [sys.executable, tree.src("host", "helpers", "network", "tlsca.py")],
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        tls = ["--ca", env["NETSTUB_CA"], "--certs", os.path.join(rundir, netns.LG_CERTS)]
    cmd = [
        sys.executable,
        tree.src("host", "helpers", "network", "lg_mock.py"),
        "--listen",
        SERVICE,
        "--unix",
        where,
        *tls,
        *(["--country", env["LG_MOCK_COUNTRY"]] if env.get("LG_MOCK_COUNTRY") else []),
    ]
    p = _start(cmd, env, os.path.join(logdir, "netns-lgmock.log"), "the LG services mock")
    print(
        "usernet: LG services mocked: telemetry and cloud hosts refused, online check, SDP and "
        f"LG's web hosts answered by {SERVICE}" + ("" if tls else " (no HTTPS: no NETSTUB_CA)"),
        file=sys.stderr,
        flush=True,
    )
    return p


def info(run_dir):
    """RUN_DIR/INFO_FILE of a VM running on this network, or None."""
    try:
        with open(os.path.join(run_dir, INFO_FILE)) as f:
            out = json.load(f)
        return out if isinstance(out.get("services"), str) and int(out["slirp_pid"]) > 0 else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def service_env(run_dir):
    """The environment a guest service of the running VM in run_dir is started with (its
    SERVICES_ENV and SLIRP_PID_ENV), or None when the VM is not on this network."""
    i = info(run_dir)
    if i is None:
        return None
    return {SERVICES_ENV: i["services"], SLIRP_PID_ENV: str(i["slirp_pid"])}


def _write_info(env, rundir, pid):
    if not env.get("RUN_DIR"):
        return None
    path = os.path.join(env["RUN_DIR"], INFO_FILE)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump({"services": os.path.join(rundir, SERVICES), "slirp_pid": pid}, f)
    os.replace(tmp, path)
    return path


def write_mitm_reason(env, rundir):
    """RUN_DIR/mitmweb.json for a mode=mitm VM on this network: no proxy, and why."""
    netns._write_info(env, rundir, {"problem": MITM_REASON})


def run(argv_, env, tree=paths.TREE):
    """Run QEMU (argv_) on the user-mode network; QEMU's exit status."""
    env = dict(env)
    helper = tree.slirp()
    if not os.access(helper, os.X_OK):
        raise Error(f"usernet: {helper} not found (scripts/build.sh host)")
    if not env.get("VM_ADDRESS"):
        raise Error("usernet: VM_ADDRESS unset (the VM's host address, qemu.py)")
    if env.get("NETNS_SOCK_DIR"):
        rundir = env["NETNS_SOCK_DIR"]
        os.makedirs(rundir, mode=0o700, exist_ok=True)
    else:
        rundir = tempfile.mkdtemp(prefix="webos-usernet-", dir=env.get("TMPDIR") or "/tmp")
    os.chmod(rundir, 0o700)
    os.makedirs(os.path.join(rundir, SERVICES), mode=0o700, exist_ok=True)
    logdir = env.get("NETNS_LOG_DIR") or tree.build()
    if env.get("NET_MODE") == "mitm":
        write_mitm_reason(env, rundir)
        print(f"usernet: no traffic inspector: {MITM_REASON}", file=sys.stderr, flush=True)
    helpers, qemu, info_path = [], None, None
    netns._raise_on(signal.SIGTERM, signal.SIGINT)
    try:
        refused = netns._lg_hosts(tree).refused_addresses() if netns.lg_mock(env) else ()
        if netns.lg_mock(env):
            helpers.append(_lg_mock(env, tree, rundir, logdir))
        helpers.append(
            _start(
                argv(env, helper, rundir, refused),
                env,
                os.path.join(logdir, "netns-slirp.log"),
                "beanjar-slirp",
            )
        )
        info_path = _write_info(env, rundir, helpers[-1].pid)
        print(
            "network: the host's loopback unreachable; "
            + (
                "the LAN and the host's other addresses reachable (LAN access)"
                if netns.lan_access(env)
                else "the LAN and the host's addresses unreachable (no LAN access)"
            )
            + " (user-mode network)",
            file=sys.stderr,
            flush=True,
        )
        cmd = qemu_argv(argv_, rundir)
        fds = hostswap.open_fds(cmd)
        try:
            qemu = subprocess.Popen(cmd, env=env, pass_fds=fds)
        finally:
            hostswap.close_fds(fds)
        return netns._status(qemu.wait())
    except netns._Stop as e:
        return 128 + e.sig
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # cleanup runs to the end
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if qemu is not None and qemu.poll() is None:
            qemu.terminate()
            try:
                qemu.wait(timeout=20)
            except subprocess.TimeoutExpired:
                qemu.kill()
                qemu.wait()
        _kill(helpers)
        if info_path:
            try:
                os.unlink(info_path)
            except OSError:
                pass
        shutil.rmtree(rundir, ignore_errors=True)
