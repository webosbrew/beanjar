# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""qemu.py's GPU backend and GPU process."""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from beanjar.runtime import qemu
from launchkit import TOP


class GpuBackendTest(unittest.TestCase):
    """beanjar.display.gpu_backend: the launcher's listening vhost-user socket, QEMU's one connection
    handed to the backend as --fd, and no wait past the VM's PID."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="beanjar-gpu-")
        self.sock = os.path.join(self.tmp, "vhost-user-gpu.sock")
        # a stand-in backend: writes its arguments and what arrives on its --fd
        self.backend = os.path.join(self.tmp, "backend")
        with open(self.backend, "w") as f:
            f.write(
                f"#!{sys.executable}\n"
                "import os, sys\n"
                "fd = int(sys.argv[-1].split('=')[1])\n"
                f"open({os.path.join(self.tmp, 'out')!r}, 'w').write(' '.join(sys.argv[1:]) + "
                "' ' + os.read(fd, 16).decode())\n"
            )
        os.chmod(self.backend, 0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, pid):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(self.sock)
        listener.listen(1)
        env = dict(os.environ, PYTHONPATH=os.path.join(TOP, "host", "core"))
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "beanjar.display.gpu_backend",
                str(pid),
                str(listener.fileno()),
                self.backend,
                "--virgl",
                "--render-node=/dev/dri/renderD128",
            ],
            env=env,
            pass_fds=(listener.fileno(),),
            stderr=subprocess.PIPE,
        )
        listener.close()
        return child

    def test_qemu_connection_becomes_backend_fd(self):
        child = self.start(os.getpid())
        # QEMU's connect: accepted from the backlog even before the helper runs
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as qemu_end:
            qemu_end.connect(self.sock)
            qemu_end.sendall(b"hello")
            self.assertEqual(child.wait(10), 0)
        with open(os.path.join(self.tmp, "out")) as f:
            words = f.read().split()
        self.assertEqual(words[:2], ["--virgl", "--render-node=/dev/dri/renderD128"])
        self.assertRegex(words[2], r"^--fd=\d+$")
        self.assertEqual(words[3], "hello")

    def test_gives_up_when_the_vm_ends(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        child = self.start(gone.pid)
        self.assertEqual(child.wait(10), 1)
        self.assertIn(b"ended before QEMU connected", child.stderr.read())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "out")))


class GpuProcessTest(unittest.TestCase):
    """qemu.gpu_process (GPU_DEVICE): auto on an aarch64 host with a GPU's
    render node, a guest with two outputs too (its abort comes only on the way down, and a
    restart is a new backend); asked for, with an error where it cannot run."""

    def decide(self, env, machine="aarch64", node="/dev/dri/renderD128", backend=True):
        notes = []
        with (
            mock.patch.object(qemu.platform, "machine", return_value=machine),
            mock.patch.object(qemu, "is_char", side_effect=lambda p: p == "/dev/dri/renderD128"),
            mock.patch.object(qemu, "is_vgem", return_value=False),
            mock.patch.object(qemu.os, "access", return_value=backend),
        ):
            got = qemu.gpu_process(
                dict(env, VHOST_USER_GPU="/b/vhost-user-gpu"),
                node,
                "q",
                say=notes.append,
            )
        return got, notes

    def test_auto(self):
        """The default: the GPU process on ARM with a GPU's node, virtio-gpu-gl elsewhere."""
        self.assertEqual(self.decide({}), (True, []))
        self.assertEqual(self.decide({}, machine="x86_64"), (False, []))
        self.assertFalse(self.decide({}, node="surfaceless")[0])
        got, notes = self.decide({}, backend=False)
        self.assertFalse(got)
        self.assertIn("no vhost-user-gpu backend", notes[0])

    def test_forced(self):
        self.assertEqual(self.decide({"GPU_DEVICE": "vhost-user-gpu"}), (True, []))
        self.assertEqual(
            self.decide({"GPU_DEVICE": "vhost-user-gpu"}, machine="x86_64"), (True, [])
        )
        self.assertEqual(self.decide({"GPU_DEVICE": "virtio-gpu-gl"}), (False, []))
        for env, node, backend in (
            ({"GPU_DEVICE": "vhost-user-gpu"}, "surfaceless", True),
            ({"GPU_DEVICE": "vhost-user-gpu"}, "/dev/dri/renderD128", False),
            ({"GPU_DEVICE": "on"}, "/dev/dri/renderD128", True),
        ):
            with self.subTest(env=env, node=node, backend=backend):
                with self.assertRaises(qemu.Error):
                    self.decide(env, node=node, backend=backend)


class VirglrendererPathTest(unittest.TestCase):
    """qemu.virglrenderer_path: beanjar-vendor's virglrenderer first on QEMU's LD_LIBRARY_PATH,
    build/virglrenderer/lib in a checkout and /usr/lib/beanjar/virglrenderer/lib installed; a
    launch without it fails rather than load Debian's."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.tree = qemu.paths.Tree(self.tmp)
        self.lib = os.path.join(self.tmp, "build/virglrenderer/lib")

    def test_first_once(self):
        os.makedirs(self.lib)
        open(os.path.join(self.lib, "libvirglrenderer.so.1"), "w").close()
        self.assertEqual(qemu.virglrenderer_path({}, self.tree), self.lib)
        # the unit's launcher plans again with the path it was given: the copy stays first, once
        env = {"LD_LIBRARY_PATH": f"/opt/x:{self.lib}::/opt/y"}
        self.assertEqual(qemu.virglrenderer_path(env, self.tree), f"{self.lib}:/opt/x:/opt/y")

    def test_missing(self):
        with self.assertRaisesRegex(
            qemu.Error, "libvirglrenderer.so.1 in .*build/virglrenderer/lib"
        ):
            qemu.virglrenderer_path({}, self.tree)
        # a dry plan builds and checks nothing
        self.assertEqual(qemu.virglrenderer_path({}, self.tree, dry=True), self.lib)

    def test_installed(self):
        open(os.path.join(self.tmp, "installation.toml"), "w").close()
        self.assertEqual(self.tree.virglrenderer_lib(), "/usr/lib/beanjar/virglrenderer/lib")


class GlRendererLineTest(unittest.TestCase):
    """qemu.parse_eglinfo_renderer and gl_renderer_line: the launch log's GL renderer line."""

    D3D12 = (
        "Surfaceless platform:\n"
        "OpenGL core profile renderer: D3D12 (Intel(R) UHD Graphics 770)\n"
        "OpenGL compatibility profile renderer: D3D12 (Intel(R) UHD Graphics 770)\n"
        "OpenGL ES profile renderer: D3D12 (Intel(R) UHD Graphics 770)\n"
    )

    def test_parse_names_the_adapter(self):
        self.assertEqual(
            qemu.parse_eglinfo_renderer(self.D3D12), "D3D12 (Intel(R) UHD Graphics 770)"
        )

    def test_parse_falls_back_to_core_profile(self):
        text = "OpenGL core profile renderer: llvmpipe (LLVM 19.1.7, 256 bits)\n"
        self.assertEqual(qemu.parse_eglinfo_renderer(text), "llvmpipe (LLVM 19.1.7, 256 bits)")

    def test_parse_none(self):
        self.assertIsNone(qemu.parse_eglinfo_renderer("eglinfo: eglInitialize failed\n"))

    def test_line_runs_eglinfo_on_the_surfaceless_platform(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "eglinfo")
            with open(exe, "w") as f:
                f.write(
                    f"#!{sys.executable}\nimport os, sys\n"
                    "assert sys.argv[1:] == ['-B', '-p', 'surfaceless'], sys.argv\n"
                    "assert os.environ['EGL_PLATFORM'] == 'surfaceless'\n"
                    f"print({self.D3D12!r})\n"
                )
            os.chmod(exe, 0o755)
            line = qemu.gl_renderer_line("surfaceless", {"PATH": tmp})
        self.assertEqual(line, "gl renderer: D3D12 (Intel(R) UHD Graphics 770)")

    def test_line_without_eglinfo(self):
        self.assertEqual(
            qemu.gl_renderer_line("surfaceless", {"PATH": "/nonexistent"}),
            "gl renderer: unknown (eglinfo not installed)",
        )

    def test_line_for_another_render_node(self):
        with mock.patch.object(qemu, "first_rendernode", return_value="/dev/dri/renderD128"):
            self.assertEqual(
                qemu.gl_renderer_line("/dev/dri/renderD129", {}),
                "gl renderer: not probed (render node /dev/dri/renderD129)",
            )
