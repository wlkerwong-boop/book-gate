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


def test_parse_range():
    assert pdfx._parse_range("", 100) == (0, 99)
    assert pdfx._parse_range("1-30", 100) == (0, 29)
    assert pdfx._parse_range("5-500", 10) == (4, 9)
    with pytest.raises(SystemExit):
        pdfx._parse_range("abc", 10)


@pytest.mark.parametrize("spec", ["0-1", "3-2", "11-20"])
def test_invalid_page_interval(spec):
    with pytest.raises(SystemExit):
        pdfx._parse_range(spec, 10)


def test_text_layer_threshold_uses_selected_pages(tmp_path):
    path = tmp_path / "book.pdf"
    with fitz.open() as doc:
        for _ in range(5):
            doc.new_page()
        doc[2].insert_text((72, 200), "This selected page has enough readable text for extraction.")
        doc.save(path)
    info = pdfx.extract_pdf(str(path), str(tmp_path), pages="3-3")
    assert info["pages"] == 1
    assert "selected page" in (tmp_path / "src/00.txt").read_text()


def test_hyphen_without_system_dictionary(monkeypatch):
    monkeypatch.setattr(pdfx, "_WORDS", set())
    assert pdfx._join("well-", "known") == "well-known"
    assert pdfx._join("well-", "ness") == "wellness"
    assert pdfx._join("self-", "ish") == "selfish"
    assert pdfx._join("left-to-", "right") == "left-to-right"
    assert pdfx._join("transla-", "tion") == "translation"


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
    assert all(p != "003" for p in paras)          # 页码被丢掉
