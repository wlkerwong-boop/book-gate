#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""造各种"会踩坑的版式"的测试 PDF，供 test_pdf_hard.py 用。

    python3 tests/make_test_pdf.py /tmp/t.pdf          # 基础（页眉页脚/页码/连字符/两章）
    python3 tests/make_test_pdf.py --all /tmp/dir      # 全部版式，各出一份
"""
import os
import sys

import fitz


def build(path: str):
    doc = fitz.open()
    chapters = [
        ("The Long Road", [
            "The road ran north through a country that had been described to me as empty, "
            "although it was in fact full of the small evidences of a life that had been "
            "lived there for a very long time: walls, ditches, a line of trees.",
            "I had been told that the translation of the old records was incomplete, and "
            "that this did not matter, since nobody had ever read them in either language.",
        ]),
        ("The River", [
            "The river was dark and wide, and it carried the sound of the forest with it, "
            "so that even in the middle of the stream one could hear the insects.",
            'He said "I will not go back", and then he went back, which surprised nobody.',
        ]),
    ]
    for ci, (title, paras) in enumerate(chapters):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 40), "A TEST BOOK OF THE RIVER", fontname="helv", fontsize=8)
        page.insert_text((72, 110), title, fontname="helv", fontsize=20)
        y = 150
        for p in paras:
            for line in _wrap(p, 78):
                page.insert_text((72, y), line, fontname="helv", fontsize=11)
                y += 16
            y += 10
        page.insert_text((290, 800), str(ci + 1), fontname="helv", fontsize=9)
    doc.save(path)
    doc.close()


def build_two_column(path: str):
    """左栏一段，右栏一段，同一 y。按内容流顺序会交错，按坐标才正确。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 100), "CHAPTER ONE", fontname="helv", fontsize=18)
    left = ["LEFT COLUMN first line of the left paragraph,",
            "continuing the left paragraph here."]
    right = ["RIGHT COLUMN first line of the right paragraph,",
             "continuing the right paragraph here."]
    for i, (a, b) in enumerate(zip(left, right)):
        page.insert_text((60, 140 + i * 14), a, fontname="helv", fontsize=11)
        page.insert_text((320, 140 + i * 14), b, fontname="helv", fontsize=11)
    page.insert_text((60, 300), "LEFT COLUMN second paragraph starts here and runs on",
                     fontname="helv", fontsize=11)
    page.insert_text((320, 300), "RIGHT COLUMN second paragraph starts here as well",
                     fontname="helv", fontsize=11)
    doc.save(path)
    doc.close()


def build_footnote(path: str):
    """正文 11pt，页脚 8pt 带编号——留在原位会插进正文，必须挪到章末。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "A CHAPTER", fontname="helv", fontsize=18)
    body = ("The main argument of this chapter is that the record was kept for a reason, "
            "and that the reason was not the one the archive itself claims.")
    for i, line in enumerate(_wrap(body, 80)):
        page.insert_text((72, 140 + i * 15), line, fontname="helv", fontsize=11)
    page.insert_text((72, 720), "1  The archive's own preface says otherwise, as we shall see.",
                     fontname="helv", fontsize=8)
    doc.save(path)
    doc.close()


def build_ligature(path: str):
    """连字 ﬁ ﬂ 与行尾复合连字符，检查归一并保留连字符。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "LIGATURES", fontname="helv", fontsize=18)
    lines = ["The \ufb01rst \ufb02ight was not a simple task-speci\ufb01c achievement; it was a",
             "well-",
             "known example of the left-to-",
             "right progress of engineering."]
    for i, line in enumerate(lines):
        page.insert_text((72, 150 + i * 15), line, fontname="helv", fontsize=11)
    doc.save(path)
    doc.close()


def build_front_matter(path: str):
    """第一个标题之前有摘要——早期版本会把这段整块丢掉。"""
    doc = fitz.open()
    p0 = doc.new_page(width=595, height=842)
    p0.insert_text((72, 100), "THE TITLE OF THE PAPER", fontname="helv", fontsize=20)
    p0.insert_text((72, 140), "Abstract: this abstract sits before any chapter heading and",
                   fontname="helv", fontsize=11)
    p0.insert_text((72, 156), "must survive extraction, because losing it is silent.",
                   fontname="helv", fontsize=11)
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Chapter One", fontname="helv", fontsize=20)
    p1.insert_text((72, 140), "Body text of the first chapter begins here and continues.",
                   fontname="helv", fontsize=11)
    doc.save(path)
    doc.close()


BUILDERS = {"base": build, "two_column": build_two_column, "footnote": build_footnote,
            "ligature": build_ligature, "front_matter": build_front_matter}


def _wrap(text: str, width: int, hyphenate: int = 9) -> list[str]:
    """宽度不够时，长词按连字符断开（模拟真实排版里的 transla-/tion）。"""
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


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--all":
        d = sys.argv[2]
        os.makedirs(d, exist_ok=True)
        for name, fn in BUILDERS.items():
            fn(os.path.join(d, f"{name}.pdf"))
            print("写出", os.path.join(d, f"{name}.pdf"))
    else:
        out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/bookgate-test.pdf"
        build(out)
        print("写出", out)
