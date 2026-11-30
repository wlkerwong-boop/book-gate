"""取文的"硬骨头"：双栏顺序、脚注、连字、复合连字符、前置页、加密。

每一个都对应一种"静默出错"——不报错、但产物已经错了，比崩溃更贵。
"""
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bookgate import pdfx

fitz = pytest.importorskip("fitz")


def _make(kind: str) -> str:
    from make_test_pdf import BUILDERS
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, f"{kind}.pdf")
    BUILDERS[kind](p)
    return p


def _extract(kind: str, **kw):
    p = _make(kind)
    root = os.path.join(os.path.dirname(p), "book")
    info = pdfx.extract_pdf(p, root, **kw)
    text = "\n".join(open(os.path.join(root, "src", f), encoding="utf-8").read()
                     for f in sorted(os.listdir(os.path.join(root, "src"))))
    return info, text, root


def test_two_column_reading_order():
    _, text, _ = _extract("two_column")
    i_left = text.find("LEFT COLUMN first")
    i_left2 = text.find("continuing the left")
    i_right = text.find("RIGHT COLUMN first")
    assert i_left < i_left2 < i_right, "左右栏交错了：" + text[:300]


def test_footnote_moved_to_chapter_end():
    _, text, _ = _extract("footnote")
    assert "The archive's own preface" in text
    assert "【注释】" in text
    body, notes = text.split("【注释】", 1)
    assert "archive's own preface" not in body        # 不许插在正文中间
    assert "archive's own preface" in notes


def test_footnote_drop_option():
    _, text, _ = _extract("footnote", footnotes="drop")
    assert "archive's own preface" not in text


def test_ligatures_normalised():
    # 连字要单独测 norm()：测试 PDF 用的 Helvetica 没有连字字形，
    # PyMuPDF 会落成造字残留 \x01，正好和真书里的缺字同一种表现。
    assert pdfx.norm("\ufb01rst \ufb02ight task-speci\ufb01c") == "first flight task-specific"


def test_compound_hyphen_kept_split_word_joined():
    _, text, _ = _extract("ligature")
    assert "left-to-right" in text, text[:400]      # 复合词保留连字符
    assert "well-known" in text
    assert pdfx._join("transla-", "tion of the records") == "translation of the records"


def test_front_matter_not_dropped():
    _, text, _ = _extract("front_matter")
    assert "Abstract" in text and "must survive extraction" in text
    assert "Body text of the first chapter" in text


def test_encrypted_pdf_refused():
    src = _make("base")
    doc = fitz.open(src)
    out = os.path.join(os.path.dirname(src), "locked.pdf")
    doc.save(out, encryption=fitz.PDF_ENCRYPT_AES_256,
             owner_pw="owner", user_pw="user")
    doc.close()
    with pytest.raises(SystemExit) as e:
        pdfx.extract_pdf(out, os.path.join(os.path.dirname(out), "b"))
    assert "密码" in str(e.value)


def test_soft_hyphen_and_zero_width_removed():
    assert pdfx.norm("trans\u00adlation\u200b ok") == "translation ok"
    assert pdfx.norm("\x01") == "·"


def test_ocr_paragraphs_merges_broken_lines():
    ocr = ("而正确的说法应该正好相反。不管在别人面前还是在自己面前，一个人故意要掩饰的东西，"
           "包括他不自觉隐藏于内心的东西，其语言会令之昭示于天下。\n"
           "003\n"
           "\n"
           "这应该也是这句话的含义：一个人的语言风格，最终会暴露他的本质，"
           "无论他说了什么，也无论他怎样辩解。\n")
    paras = pdfx._ocr_paragraphs(ocr)
    assert len(paras) == 2
    assert paras[0].startswith("而正确的说法") and paras[1].startswith("这应该也是")


def test_pages_range_only_takes_that_range():
    """--pages 曾经只改"报告页数"、正文照旧抽全书（截 41 页抽出 34 万字）。"""
    info, text, _ = _extract("base", pages="2-2")
    assert info["pages"] == 1
    assert "The River" in text
    assert "The Long Road" not in text


def test_parse_range():
    assert pdfx._parse_range("", 100) == (0, 99)
    assert pdfx._parse_range("1-30", 100) == (0, 29)
    assert pdfx._parse_range("5-500", 10) == (4, 9)
    with pytest.raises(SystemExit):
        pdfx._parse_range("abc", 10)
