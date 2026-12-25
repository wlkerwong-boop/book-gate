#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安装器与自检的测试。

为什么这些要进单测：这两处出问题，朋友那边就是"双击没反应"，
我没法远程看他的屏幕——只能保证写出来的文件字节级正确。
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from bookgate import selftest  # noqa: E402


def _load_bootstrap():
    path = os.path.join(HERE, "installer", "bootstrap.py")
    spec = importlib.util.spec_from_file_location("bg_bootstrap", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_selftest_passes_offline():
    assert selftest.run(quiet=True) == 0


def test_launchers_bytes_are_correct(tmp_path, monkeypatch):
    b = _load_bootstrap()
    monkeypatch.setattr(b, "BG_HOME", str(tmp_path))
    monkeypatch.setattr(b, "PYBIN", str(tmp_path / ".venv" / "bin" / "python"))
    made = b.write_launchers()
    names = sorted(os.path.basename(p) for p in made)
    entries = {"找书": "find", "读书笔记": "notes", "开始翻译": "wizard", "自检": "selftest"}
    assert names == sorted(name + ext for name in entries for ext in [".command", ".bat"])
    for name, command in entries.items():
        for ext in (".command", ".bat"):
            assert f"-m bookgate {command}" in (tmp_path / (name + ext)).read_text()
        assert (tmp_path / (name + ".bat")).read_bytes().splitlines()[-4:] == [
            b'set "bookgate_exit=%errorlevel%"', b"echo.", b"pause", b"exit /b %bookgate_exit%",
        ]

    bat = open(tmp_path / "开始翻译.bat", "rb").read()
    assert b"\r\r" not in bat, "换行被写成 \\r\\r\\n（cmd 会把参数读坏）"
    assert bat.startswith(b"@echo off\r\n")
    assert b"chcp 65001" in bat.split(b"\r\n")[1]
    if os.name != "nt":
        sh = tmp_path / "开始翻译.command"
        assert os.access(sh, os.X_OK), "Mac 上不可执行就双击没反应"


@pytest.mark.skipif(os.name == "nt", reason="需要 Bash 执行 .command 启动脚本")
@pytest.mark.parametrize("name", ["开始翻译", "读书笔记"])
@pytest.mark.parametrize("code", [0, 1, 2])
def test_launcher_returns_bookgate_exit_code(name, code, tmp_path, monkeypatch):
    b = _load_bootstrap()
    monkeypatch.setattr(b, "BG_HOME", str(tmp_path))
    fake_python = tmp_path / "fake-python"
    fake_python.write_text(f"#!/bin/sh\nexit {code}\n")
    fake_python.chmod(0o755)
    monkeypatch.setattr(b, "PYBIN", str(fake_python))
    b.write_launchers()
    result = subprocess.run([tmp_path / (name + ".command")], input="\n",
                            text=True, capture_output=True)
    assert result.returncode == code


def test_find_source_points_at_repo():
    b = _load_bootstrap()
    src = b.find_source()
    assert src and os.path.isfile(os.path.join(src, "pyproject.toml"))
    assert os.path.isdir(os.path.join(src, "bookgate"))
