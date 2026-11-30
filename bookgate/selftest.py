#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.selftest —— 不联网、不花钱的自检。

用途：朋友装完先跑这个，确认"整条流水线在这台机器上真的是通的"，
再拿真书去翻。用内置假引擎，两秒钟出结果。

    bookgate selftest          # PASS / FAIL
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

from . import engines, epub, extract, gates, translate


class FakeEngine(engines.Engine):
    """按原文长度凑出中文占位译文：保留数字与"不/没/未"，让闸门有东西可查。"""

    name = "selftest:fake"

    def complete(self, prompt: str) -> str:
        import re
        src = prompt.split("【原文】")[-1]          # prompt_for 用这个标记分段，照抄不会错
        paras = [p.strip() for p in src.split("\n\n") if p.strip()]
        out = []
        for p in paras:
            # 源文可能是中文也可能是英文，长度单位要用 gates 的同一把尺子
            n = max(24, int(gates.tokens(p) * 1.1) + 6)
            body = ("这是自检用的占位译文，用来确认切批、闸门和出书这条路在这台机器上" * (n // 30 + 2))[:n]
            nums = re.findall(r"\d+(?:\.\d+)?%?", p)
            if nums:
                body += "数字：" + "、".join(nums[:3]) + "。"
            if re.search(r"\b(not|never|no)\b|n't", p, re.I):
                body += "这里没有否定。"
            for _ in range(len(gates.QUOTE.findall(p)) // 2):   # 原文有成对引语，译文也得有
                body += "“引用”。"
            out.append(body)
        return "\n\n".join(out)


def run(quiet: bool = False) -> int:
    say = (lambda *a: None) if quiet else print
    root = tempfile.mkdtemp(prefix="bookgate-selftest-")
    try:
        sample = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "samples", "aesop-smoke.epub")
        if not os.path.exists(sample):        # pip 安装时 samples 不进包，那就自己造一段
            sample = os.path.join(root, "src.epub")
            _mini_epub(sample)
        chapters = extract.load(sample)
        extract.write_book(sample, chapters, os.path.join(root, "src"))
        data = translate.build_jobs(root)
        say(f"  切批：{len(data['jobs'])} 批")
        stats = translate.run(root, FakeEngine(), concurrency=2)
        say(f"  翻译：{stats}")
        if stats.get("fail") or not stats.get("ok"):
            say("  ✗ 闸门没过（自检引擎的占位译文不合格，说明闸门规则或切批有问题）")
            return 1
        chapters_out = epub.assemble(root, sub="out")
        out = os.path.join(root, "自检.epub")
        info = epub.build(root, out, "自检", "bookgate")
        qa = epub.qa(out)
        say(f"  出书：{info['chapters']} 章 {info['cjk']} 字 {info['bytes']} 字节")
        if not qa.get("ok", True):
            say(f"  ✗ 电子书体检不过：{qa.get('problems')}")
            return 1
        say("  ✓ 全部通过")
        return 0
    except Exception as e:                    # noqa: BLE001 —— 自检要把任何异常变成一条 FAIL
        say(f"  ✗ 自检出错：{type(e).__name__}: {e}")
        return 1
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _mini_epub(path: str) -> None:
    """没带样书时造一本两章的迷你 epub（标准库就能写）。"""
    import zipfile
    body = ("".join(f"<p>Paragraph {i} of the self test. It has 42 apples and never says no.</p>"
                    for i in range(1, 7)))
    ch = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
          f'<body><h1>Self Test</h1>{body}</body></html>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
                   'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   '<dc:title>Self Test</dc:title><dc:identifier id="id">selftest</dc:identifier>'
                   '</metadata><manifest><item id="c1" href="c1.xhtml" '
                   'media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/>'
                   '</spine></package>')
        z.writestr("OEBPS/c1.xhtml", ch)
