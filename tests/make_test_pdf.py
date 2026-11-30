#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""造一本测试用的 PDF：带页眉页脚、页码、跨行连字符、两级标题。

    python3 tests/make_test_pdf.py /tmp/t.pdf
"""
import sys

import fitz


def build(path: str):
    doc = fitz.open()
    title_font = "helv"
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
        page.insert_text((72, 40), "A TEST BOOK OF THE RIVER", fontname=title_font, fontsize=8)
        page.insert_text((72, 110), title, fontname=title_font, fontsize=20)
        y = 150
        for p in paras:
            for line in _wrap(p, 78):
                page.insert_text((72, y), line, fontname=title_font, fontsize=11)
                y += 16
            y += 10
        page.insert_text((290, 800), str(ci + 1), fontname=title_font, fontsize=9)
    doc.save(path)
    doc.close()


def _wrap(text: str, width: int, hyphenate: int = 9) -> list[str]:
    """宽度不够时，长词按连字符断开（模拟真实排版里的 transla-/tion）。"""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            if cur:
                lines.append(cur)
            if len(w) > hyphenate:                   # 断一个长词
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
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/bookgate-test.pdf"
    build(out)
    print("写出", out)
