"""PDF / 纯文本取文：没有 PyMuPDF 时整组跳过，不让 CI 因为可选依赖挂掉。"""
import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bookgate import extract, pdfx

fitz = pytest.importorskip("fitz")


def _pdf(tmp) -> str:
    from make_test_pdf import build
    p = os.path.join(tmp, "t.pdf")
    build(p)
    return p


def test_pdf_chapters_and_paragraphs():
    tmp = tempfile.mkdtemp()
    root = os.path.join(tmp, "book")
    info = pdfx.extract_pdf(_pdf(tmp), root)
    assert info["chapters"] == 2
    files = sorted(os.listdir(os.path.join(root, "src")))
    assert files == ["00.txt", "01.txt"]
    first = open(os.path.join(root, "src", "00.txt")).read()
    assert first.splitlines()[0] == "The Long Road"           # 章标题
    assert "The River" not in first                          # 第二章没串进来


def test_pdf_joins_hyphenated_word():
    tmp = tempfile.mkdtemp()
    root = os.path.join(tmp, "book")
    pdfx.extract_pdf(_pdf(tmp), root)
    text = open(os.path.join(root, "src", "00.txt")).read()
    assert "translation" in text and "transla-" not in text


def test_pdf_drops_running_head_and_page_numbers():
    tmp = tempfile.mkdtemp()
    root = os.path.join(tmp, "book")
    pdfx.extract_pdf(_pdf(tmp), root)
    text = "".join(open(os.path.join(root, "src", f)).read()
                   for f in os.listdir(os.path.join(root, "src")))
    assert "A TEST BOOK" not in text
    assert "\n1\n" not in text


def test_plain_text_import():
    tmp = tempfile.mkdtemp()
    src = os.path.join(tmp, "a.txt")
    open(src, "w").write("# 第一章\n\n第一段文字。\n\n第二段文字。\n\n# 第二章\n\n第三段。")
    root = os.path.join(tmp, "book")
    info = extract.from_text(src, root)
    assert info["chapters"] == 2
    book = json.load(open(os.path.join(root, "book.json")))
    assert book[0]["title"] == "第一章" and book[1]["title"] == "第二章"
