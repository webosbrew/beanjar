# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""go-textshot's cache, made ready where its own downloads fail (docs/research/textshot.md).

textshot downloads ONNX Runtime and its models into its cache on the first run. Two of those
downloads return 404: ONNX Runtime's release asset on GitHub and go-textshot's `models-v1` icon
model. The runtime is fetched here instead, from the onnxruntime wheel on PyPI (the same version),
into textshot's cache layout, checked against a pinned SHA-256. The icon model has no reachable
upstream: when it is missing, the error says what it is, where it goes and how to make it. Nothing
is re-hosted."""

import hashlib
import os
import platform
import tempfile
import urllib.request
import zipfile

from ..base import Error

ORT_VERSION = "1.30.0"
ORT_LIB = f"libonnxruntime.so.{ORT_VERSION}"
_PYPI = "https://files.pythonhosted.org/packages/"
# onnxruntime 1.30.0's CPython 3.13 manylinux wheels on PyPI: (URL, SHA-256 of the wheel); the
# library inside is the same for every CPython tag
ORT_WHEELS = {
    "x86_64": (
        _PYPI + "f1/a1/ede48ab5dc54907a2999362777f541e132639fb06628ded1932058aa8a36/"
        "onnxruntime-1.30.0-cp313-cp313-manylinux_2_28_x86_64.whl",
        "86f940afc801ea9681a4da8af84fbe95e1d9ea7d80903952cc1bfad54faad38f",
    ),
    "aarch64": (
        _PYPI + "89/06/e603c71f43f4fe3fd156a053af79cbed6e27a2c649f0988a67d97fedd39f/"
        "onnxruntime-1.30.0-cp313-cp313-manylinux_2_28_aarch64.whl",
        "5327cf6aa15a02bad805fac8bd6882a62571e8b72f6f2938a8f37e6bd1966ce9",
    ),
}
ICON_MODEL = "models-v1-icon_detect_v3.onnx"
ICON_SHA256 = "a34d6ff3bd7448d4dad6db70df0cdd80b42440f5b53eab2d4469dc6694fc004a"
TIMEOUT = 120


def cache_dir(env=None):
    """textshot's cache: TEXTSHOT_CACHE_DIR, else the user cache directory's textshot."""
    env = os.environ if env is None else env
    if env.get("TEXTSHOT_CACHE_DIR"):
        return os.path.abspath(env["TEXTSHOT_CACHE_DIR"])
    base = env.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "textshot")


def fetch_runtime(cache, out=None, wheels=None, opener=urllib.request.urlopen):
    """The ONNX Runtime library in cache/onnxruntime/VERSION/, taken from the PyPI wheel (checked
    against its pinned SHA-256 before it is opened); its path. Error when there is no wheel for
    this machine or the download fails or does not match."""
    wheels = ORT_WHEELS if wheels is None else wheels
    arch = platform.machine()
    if arch not in wheels or platform.system() != "Linux":
        raise Error(
            f"no ONNX Runtime {ORT_VERSION} wheel is pinned for {platform.system()}/{arch}: set "
            "TEXTSHOT_ONNXRUNTIME_LIB to a libonnxruntime file"
        )
    url, want = wheels[arch]
    folder = os.path.join(cache, "onnxruntime", ORT_VERSION)
    os.makedirs(folder, exist_ok=True)
    if out:
        out(f"fetching ONNX Runtime {ORT_VERSION} (the PyPI wheel) into {folder}")
    fd, wheel = tempfile.mkstemp(prefix=".ort-wheel-", dir=folder)
    tmp = None
    try:
        h = hashlib.sha256()
        with os.fdopen(fd, "wb") as f, opener(url, timeout=TIMEOUT) as r:
            for block in iter(lambda: r.read(1 << 20), b""):
                h.update(block)
                f.write(block)
        if h.hexdigest() != want:
            raise Error(
                f"the ONNX Runtime wheel from {url} has SHA-256 {h.hexdigest()}, not the pinned {want}"
            )
        with zipfile.ZipFile(wheel) as z:
            fd2, tmp = tempfile.mkstemp(prefix=".ort-lib-", dir=folder)
            with os.fdopen(fd2, "wb") as f, z.open(f"onnxruntime/capi/{ORT_LIB}") as src:
                for block in iter(lambda: src.read(1 << 20), b""):
                    f.write(block)
        os.chmod(tmp, 0o755)
        path = os.path.join(folder, ORT_LIB)
        os.replace(tmp, path)
        tmp = None
    except (OSError, KeyError, zipfile.BadZipFile) as e:
        raise Error(f"cannot fetch ONNX Runtime {ORT_VERSION} from {url}: {e}") from None
    finally:
        os.unlink(wheel)
        if tmp:
            os.unlink(tmp)
    link = os.path.join(folder, "libonnxruntime.so")
    if not os.path.lexists(link):
        os.symlink(ORT_LIB, link)
    return path


def icon_model_error(cache):
    path = os.path.join(cache, "models", ICON_MODEL)
    return Error(
        f"the icon detection model is missing: {path}\n"
        "go-textshot's download of it (releases/download/models-v1/icon_detect_v3.onnx) returns "
        "404 and there is no other source.\n"
        "Make it with go-textshot's own export script, tools/export-icon-detect/export.py, in a "
        "checkout of github.com/devcell-sh/go-textshot, and put the result at that path; it has "
        f"SHA-256 {ICON_SHA256}. The steps and package versions are in docs/research/textshot.md."
    )


def ensure(env=None, out=None, wheels=None, opener=urllib.request.urlopen):
    """Make textshot's cache complete as far as can be done here: the runtime fetched (unless
    TEXTSHOT_ONNXRUNTIME_LIB names one), and an Error saying what to make when the icon model is
    missing. A cache that has both is left alone."""
    env = os.environ if env is None else env
    cache = cache_dir(env)
    if not env.get("TEXTSHOT_ONNXRUNTIME_LIB") and not os.path.isfile(
        os.path.join(cache, "onnxruntime", ORT_VERSION, ORT_LIB)
    ):
        fetch_runtime(cache, out, wheels, opener)
    if not os.path.isfile(os.path.join(cache, "models", ICON_MODEL)):
        raise icon_model_error(cache)
