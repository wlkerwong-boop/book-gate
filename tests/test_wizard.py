#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""向导的单元测试：只测"不该靠手点才知道"的部分。

端到端（装包 → 双击 → 出书）在 installer/ 里用真机跑，不进单测——
单测不联网、不起服务，才不会变成时好时坏的东西。
"""
from __future__ import annotations

import os
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import wizard  # noqa: E402


def test_slug_keeps_chinese_drops_path_chars(tmp_path):
    assert wizard.slug("黑暗的心 / Heart of Darkness") == "黑暗的心 _ Heart of Darkness"[:40]
    assert "/" not in wizard.slug("a/b/c")
    assert wizard.slug("") == "书"


def test_slug_is_windows_safe(tmp_path):
    """Windows 不允许 <>:"/\|?* 和结尾的点：书名带这些符号时不能在建目录时炸掉。"""
    for name in ['a/b:c*?"<>|d', "CON", "  ..  ", "书. ", "NUL.txt"]:
        s = wizard.slug(name)
        assert not set(s) & set('<>:"/\\|?*')
        assert s == s.strip(" .")
        assert s


def test_key_saved_private_and_readable(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "KEYDIR", str(tmp_path / "keys"))
    wizard.save_key("deepseek", "sk-test-123")
    assert wizard.load_saved_key("deepseek") == "sk-test-123"
    p = wizard.key_path("deepseek")
    if os.name != "nt":                       # Windows 上 chmod 不做数，别假测
        assert stat.S_IMODE(os.stat(p).st_mode) == 0o600


def test_saved_key_absent_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "KEYDIR", str(tmp_path / "nokeys"))
    assert wizard.load_saved_key("moonshot") == ""


def test_extract_book_normalizes_txt(tmp_path):
    class A:
        ocr = False
        pages = ""

    book = tmp_path / "t.txt"
    book.write_text("第一段。\n\n第二段。\n", encoding="utf-8")
    info = wizard.extract_book(str(book), str(tmp_path / "work"), A())
    assert info["chapters"] >= 1
    assert info["chars"] > 0
    assert "pages" in info


def test_extract_book_normalizes_epub(tmp_path):
    class A:
        ocr = False
        pages = ""

    sample = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "samples", "aesop-smoke.epub")
    info = wizard.extract_book(sample, str(tmp_path / "work"), A())
    assert info["chapters"] == 1
    assert info["chars"] > 100
