#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdf_check.py —— 抽文体检（bench 版薄壳；逻辑在 bookgate/check.py，免得两份代码各说各话）。

    python3 bench/pdf_check.py 书.pdf                      # 抽到临时目录再体检
    python3 bench/pdf_check.py 书.pdf --root /tmp/x --truth 原文.txt
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import check, pdfx  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--root")
    ap.add_argument("--ocr", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--truth", help="原文纯文本，用来算丢了多少字")
    a = ap.parse_args()

    root = a.root or os.path.join(tempfile.mkdtemp(), "book")
    if not os.path.exists(os.path.join(root, "book.json")):
        pdfx.extract_pdf(a.pdf, root, ocr=a.ocr, pages=a.pages)
    rep = check.audit(a.pdf, root, a.truth)

    print(os.path.basename(a.pdf))
    for k in ("pages", "chapters", "chars", "coverage", "页码行", "目录点线",
              "Page N", "疑似页眉重复", "段数", "中位段长", "巨段(>3000字)",
              "碎段", "正文段", "无句末占比", "bilingual", "truth_containment"):
        if k in rep:
            print(f"  {k}: {rep[k]}")
    if rep.get("worst_pages"):
        print("  最差的页(页号, 覆盖率):", rep["worst_pages"][:6])
    print("  结论:", "PASS" if not rep["problems"] else "FAIL " + "、".join(rep["problems"]))


if __name__ == "__main__":
    main()
