# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""textshot's cache made ready (beanjar.display.textshot_cache) with a fake wheel, no network."""

import hashlib
import io
import os
import platform
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "host" / "core"))
from beanjar.base import Error  # noqa: E402
from beanjar.display import textshot_cache as tc  # noqa: E402

LIB = b"\x7fELF fake onnxruntime"
linux = pytest.mark.skipif(platform.system() != "Linux", reason="Linux wheels")


def wheel():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"onnxruntime/capi/{tc.ORT_LIB}", LIB)
    return buf.getvalue()


class Opened:
    def __init__(self, data):
        self.buf = io.BytesIO(data)

    def read(self, n):
        return self.buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def wheels(data):
    return {platform.machine(): ("https://example.invalid/w.whl", hashlib.sha256(data).hexdigest())}


@linux
def test_runtime_fetched_into_the_cache_layout_and_icon_model_asked_for(tmp_path):
    data, seen = wheel(), []
    env = {"TEXTSHOT_CACHE_DIR": str(tmp_path)}
    with pytest.raises(Error) as e:
        tc.ensure(env, seen.append, wheels(data), lambda url, timeout: Opened(data))
    lib = tmp_path / "onnxruntime" / tc.ORT_VERSION / tc.ORT_LIB
    assert lib.read_bytes() == LIB and os.access(lib, os.X_OK)
    assert (tmp_path / "onnxruntime" / tc.ORT_VERSION / "libonnxruntime.so").resolve() == lib
    assert seen and "fetching" in seen[0]
    text = str(e.value)
    assert str(tmp_path / "models" / tc.ICON_MODEL) in text
    assert tc.ICON_SHA256 in text and "export.py" in text and "docs/research/textshot.md" in text
    assert sorted(p.name for p in lib.parent.iterdir()) == ["libonnxruntime.so", tc.ORT_LIB]


@linux
def test_wrong_sha_refused_and_nothing_kept(tmp_path):
    data = wheel()
    bad = {platform.machine(): ("https://example.invalid/w.whl", "0" * 64)}
    with pytest.raises(Error, match="not the pinned"):
        tc.fetch_runtime(str(tmp_path), None, bad, lambda url, timeout: Opened(data))
    assert list((tmp_path / "onnxruntime" / tc.ORT_VERSION).iterdir()) == []


def test_complete_cache_is_left_alone(tmp_path):
    (tmp_path / "onnxruntime" / tc.ORT_VERSION).mkdir(parents=True)
    (tmp_path / "onnxruntime" / tc.ORT_VERSION / tc.ORT_LIB).write_bytes(b"x")
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / tc.ICON_MODEL).write_bytes(b"x")

    def never(url, timeout):
        raise AssertionError("no download")

    tc.ensure({"TEXTSHOT_CACHE_DIR": str(tmp_path)}, None, None, never)


def test_own_runtime_is_not_fetched(tmp_path):
    env = {"TEXTSHOT_CACHE_DIR": str(tmp_path), "TEXTSHOT_ONNXRUNTIME_LIB": "/x/libonnxruntime.so"}
    with pytest.raises(Error, match="icon detection model is missing"):
        tc.ensure(env)
    assert not (tmp_path / "onnxruntime").exists()


def test_pinned_wheels_are_the_same_version():
    for url, sha in tc.ORT_WHEELS.values():
        assert f"onnxruntime-{tc.ORT_VERSION}-" in url and len(sha) == 64
