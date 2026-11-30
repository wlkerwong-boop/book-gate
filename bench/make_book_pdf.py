#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一段纯文本排版成"像真书"的 PDF：页眉、页码、行尾断词、章标题。

用途：真实英文书 PDF 不好找，但"能不能一字不丢地取回来"必须能量。
有原文当标准答案，就能算覆盖率与相似度，而不是"看着还行"。

    python3 bench/make_book_pdf.py 原文.txt 输出.pdf [每页行数]
"""
from __future__ import annotations

import re
import sys

import fitz


def wrap(text: str, width: int, hyphenate: int = 9) -> list[str]:
    """按宽度断行；长词在行尾加连字符断开（真书排版就是这么干的）。"""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            if cur:
                lines.append(cur)
            if len(w) > hyphenate:
                cut = max(4, width - len(w) // 2)
                lines.append(w[:cut] + "-")
                cur = w[cut:]
            else:
                cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def build(src: str, out: str, lines_per_page: int = 34, seed: int = 0):
    text = open(src, encoding="utf-8", errors="ignore").read()
    paras = [re.sub(r"\s+", " ", p).strip() for p in text.split("\n\n") if p.strip()]
    doc = fitz.open()
    page = None
    y = 0.0
    first = True

    def new_page():
        nonlocal page, y, first
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 45), "HEART OF DARKNESS", fontname="helv", fontsize=8)
        page.insert_text((520, 45), "1", fontname="helv", fontsize=8)
        page.insert_text((290, 800), str(len(doc)), fontname="helv", fontsize=9)
        y = 90.0
        first = True

    new_page()
    used = 0
    for pi, p in enumerate(paras):
        if pi % 9 == 0:                       # 每 9 段来一个"章标题"
            if y > 700:
                new_page()
            page.insert_text((72, y), f"CHAPTER {pi // 9 + 1}", fontname="helv", fontsize=17)
            y += 28
            used = 0
        for li, line in enumerate(wrap(p, 78)):
            if used >= lines_per_page:
                new_page()
                used = 0
            x = 72 + (18 if li == 0 else 0)          # 真书首行缩进 18pt
            page.insert_text((x, y), line, fontname="helv", fontsize=11)
            y += 15.5
            used += 1
        y += 6
        used += 1
    n = len(doc)
    doc.save(out)
    doc.close()
    return n


if __name__ == "__main__":
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "/tmp/book.pdf"
    n = build(src, out)
    print(f"{out}  {n} 页")
