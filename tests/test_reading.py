import io
import html
import json
import re
import runpy
import subprocess
import sys
from urllib.error import HTTPError, URLError
from unittest.mock import Mock

import pytest

from bookgate import cli, extract, mindmap, reading, translate, wizard


@pytest.fixture
def book(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "HOME", str(tmp_path))
    monkeypatch.setattr(wizard, "OUT", str(tmp_path / "输出"))
    monkeypatch.setattr(wizard, "WORK", str(tmp_path / "工作区"))
    source = tmp_path / "Test 书.md"
    source.write_text("# 起点\nThe fox jumped many times.\n# 结尾\nThe fox jumped many times.")
    return str(source)


def test_shelf_offline_and_online(book, monkeypatch, capsys):
    monkeypatch.setattr(wizard, "pick_provider", Mock(side_effect=AssertionError))
    assert cli.main(["find", "--book", book]) == 0
    assert cli.main(["find", "test"]) == 0
    assert "Test 书.md" in capsys.readouterr().out
    data = {"docs": [{"title": "ABC", "key": "/works/OL1W"}]}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: io.StringIO(json.dumps(data)))
    assert cli.main(["find", "ABC", "--online"]) == 0
    assert "https://openlibrary.org/works/OL1W" in capsys.readouterr().out
    monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=TimeoutError))
    assert cli.main(["find", "test", "--online"]) == 1
    assert "未核实" in capsys.readouterr().out


def test_translate_direct_retry(book, monkeypatch, tmp_path):
    monkeypatch.setattr(wizard, "test_engine", Mock())
    engine = Mock()
    engine.complete.return_value = "狐狸跳了好多次。"
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=engine))
    args = ["translate", "--book", book, "--provider", "ollama", "--yes"]
    source = tmp_path / "Test 书.md"
    text = source.read_text()
    source.write_text("")
    with pytest.raises(SystemExit, match="没取到字"):
        cli.main(args)
    source.write_text(text)
    assert cli.main(args) == 0
    assert engine.complete.call_count == 2
    assert (tmp_path / "输出/Test 书.epub").exists()
    assert not wizard.shelf().exists()


def test_missing_book_before_key(monkeypatch):
    monkeypatch.setattr(wizard, "get_key", Mock(side_effect=AssertionError))
    with pytest.raises(SystemExit, match="上传"):
        cli.main(["wizard", "--book", "missing.epub", "--yes"])


def test_direct_notes_with_legacy_default_encoding(book, tmp_path, monkeypatch):
    original = io.open

    def legacy_open(file, mode="r", buffering=-1, encoding=None, *args, **kwargs):
        if "b" not in mode and encoding is None:
            encoding = "cp1252"
        return original(file, mode, buffering, encoding, *args, **kwargs)

    with original(book, "w", encoding="utf-8") as source:
        source.write("# 起点\n一段中文正文。")
    monkeypatch.setattr("builtins.open", legacy_open)
    monkeypatch.setattr(io, "open", legacy_open)
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=Reader()))
    target = tmp_path / "notes"
    assert cli.main(["notes", "--book", book, "--provider", "ollama",
                     "--out", str(target), "--yes"]) == 0
    chapter = json.loads((target / "reading.json").read_text(encoding="utf-8"))["chapters"][0]
    assert chapter["title"] == "起点"
    assert chapter["parts"][0]["quote"] == "一段中文正文。"


class Reader:
    def __init__(self, defect=None):
        self.read = []
        self.defect = defect

    def complete(self, prompt):
        material = json.loads(prompt.split("\n材料：", 1)[1])
        if isinstance(material, str):
            self.read.append(material)
            return json.dumps(dict(summary=material[-10:]+"（本段文字的概述）", quote=material[:10]))
        rows = material["materials"]
        if "分批提炼" in prompt:
            return json.dumps({i:[r["summary"][:40], r["summary"][1:41]] for i,r in rows.items()})
        if "压缩候选" in prompt:
            return json.dumps({i:["练琴","演出"] for i in rows})
        names = ["信任", "选择", "反馈", "习惯"] if "综合全书" in prompt else ["练习"]
        refs = list(map(int, rows))
        topics = [dict(title=name, plain="重复会更熟练", example="每天练琴",
                       pitfall="不是一遍就会", refs=refs) for name in names]
        if self.defect and "综合全书" in prompt:
            self.defect(topics)
        for t in topics:
            t.setdefault("evidence", {str(i): (1 if isinstance(rows[str(i)], list) else rows[str(i)]["summary"][:50])
                                      for i in t["refs"] if str(i) in rows})
        return json.dumps(dict(summary="每天坚持练琴带来改变", topics=topics))


def test_all_chunks_then_book(tmp_path):
    texts = ["开头" + "甲" * (reading.CHUNK * 9) + "中间"] + [f"末尾{i}" for i in range(9)]
    extract.write_book("book", [(str(i), [s]) for i, s in enumerate(texts)], str(tmp_path / "src"))
    engine = Reader()
    result = reading.understand(tmp_path, "标题", engine)
    assert "".join(engine.read) == "".join(texts)
    assert result["topics"][0]["sources"] == list(range(1, 11))
    assert len(result["chapters"][0]["parts"]) == 10
    assert "末尾8" in reading.markdown(result)


def test_long_named_chapter_preserved(tmp_path):
    path = tmp_path / "long.txt"
    path.write_text("第一章 起点\n" + "甲" * 9000 + "\n\n仍在第一章\n第二章 终点\n结尾")
    extract.from_text(str(path), str(tmp_path))
    data = reading.understand(tmp_path, "书", Reader())
    assert [ch["title"] for ch in data["chapters"]] == ["第一章 起点", "第二章 终点"]


@pytest.mark.parametrize("fence", ["````", "~~~"])
def test_code_comments_remain_in_chapter(tmp_path, fence):
    path = tmp_path / "code.md"
    path.write_text(f"# 教程\n开场\n{fence}python\n\n# 注释\n\n```\n"
                    f"## 示例\n{fence}  \n# 结尾\n结束。", encoding="utf-8")
    extract.from_text(str(path), str(tmp_path))
    engine = Reader()
    data = reading.understand(tmp_path, "书", engine)
    assert [ch["title"] for ch in data["chapters"]] == ["教程", "结尾"]
    assert "# 注释" in engine.read[0] and "## 示例" in engine.read[0]


def test_long_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(reading, "MATERIAL_LIMIT", 3400)
    sizes, visited = [], []
    class Long(Reader):
        def complete(self, prompt):
            raw = prompt.split("\n材料：", 1)[1]
            sizes.append(len(raw))
            assert len(raw) <= reading.MATERIAL_LIMIT
            if "分批提炼" in prompt:
                visited.extend(map(int, json.loads(raw)["materials"]))
            data = json.loads(super().complete(prompt))
            if "综合本章" in prompt:
                data["summary"] = "每日练琴记录第%03d次" % int(json.loads(raw)["title"])
            return json.dumps(data)
    extract.write_book("书", [(str(i), ["每日练琴记录第%03d次" % i]) for i in range(1,61)],
                       str(tmp_path/"src"))
    result = reading.understand(tmp_path, "书", Long(lambda rows: [r.update(refs=[2,59]) for r in rows]))
    assert visited == list(range(1,61))
    assert all(t["sources"] == [2,59] for t in result["topics"])
    for topic in result["topics"]:
        assert topic["evidence"] == {"2":"每日练琴记录第002次", "59":"每日练琴记录第059次"}
    print("limit=3400 max=", max(sizes), "sizes=", sizes, "sources=[2,59]", topic["evidence"])


@pytest.mark.parametrize("n", [12,120,200])
def test_final_pool(n):
    items = [{"summary":f"第{i:03}章练琴后参加演出"+"材料"*55,
              "topics":[{"title":"练习","plain":f"第{i:03}章坚持每日练琴"+"甲"*210},
                        {"title":"登台","plain":f"第{i:03}章参加公开演出"+"乙"*210}]}
             for i in range(1,n+1)]
    sizes, final, rounds = [], {}, []
    class Pool(Reader):
        def complete(self, prompt):
            raw = prompt.split("\n材料：",1)[1]
            sizes.append(len(raw))
            assert sizes[-1] <= 6000
            rows = json.loads(raw)["materials"]
            if "分批提炼" in prompt:
                return json.dumps({i:[t["plain"][:38] for t in r["topics"]] for i,r in rows.items()})
            if "压缩候选" in prompt:
                rounds.append(len(rows))
            if "综合全书" in prompt:
                final.update(rows)
            return super().complete(prompt)
    def choose(rows):
        for t in rows:
            t.update(refs=[9,n], evidence={"9":1,str(n):2})
    result = reading._synthesize(Pool(choose),"书",items,True)
    assert set(map(int,final)) == set(range(1,n+1))
    assert all(len(set(v))==2 for v in final.values())
    assert sum(rounds)==(n if n>12 else 0)
    if n==12:
        for i in ("9","10"):
            assert "练琴" in final[i][0] and "演出" in final[i][1]
    for t in result["topics"]:
        assert t["sources"] == [9,n]
        assert t["evidence"] == {"9":items[8]["topics"][0]["plain"][:38],
                                 str(n):items[-1]["topics"][1]["plain"][:38]}
    print(n, "input",len(reading._encode(dict(enumerate(items,1)))), "sizes",sizes,
          "compact batches",rounds,"final union",len(final),"missing",set(range(1,n+1))-set(map(int,final)),
          "sources",t["sources"])


@pytest.mark.parametrize("length",[7,8,50,51,65])
def test_support_bounds(length):
    item = {"summary":"春"*80}
    if 8<=length<=50:
        assert reading._support(item,"春"*length)=="春"*length
    else:
        with pytest.raises(ValueError):
            reading._support(item,"春"*length)


@pytest.mark.parametrize("bad", ["作者回忆", "父亲强迫孩子背诵鉴略"])
def test_bad_evidence(bad):
    def corrupt(rows):
        rows[0].update(plain="作者回忆背诵鉴略", refs=[1], evidence={"1":bad})
    with pytest.raises(ValueError, match="依据须"):
        reading._synthesize(Reader(corrupt), "书", [{"summary":"作者回忆冬天在百草园捕鸟"},
                                                  {"summary":"父亲强迫孩子背诵鉴略"}], True)


@pytest.mark.parametrize("defect", [
    lambda rows: rows.pop(),
    lambda rows: rows.extend(rows * 2),
    lambda rows: rows[0].update(title=rows[1]["title"]),
    lambda rows: rows[0].pop("pitfall"),
    lambda rows: rows[0].update(refs=[999]),
    lambda rows: rows[0].update(refs=[]),
    lambda rows: rows[0].update(plain="作者回忆", evidence={"1":"作者回忆","2":"作者回忆"}),
])
def test_incomplete_understanding_rejected(tmp_path, book, defect):
    extract.from_text(book, str(tmp_path))
    with pytest.raises(ValueError, match="校验失败"):
        reading.understand(tmp_path, "书", Reader(defect))


def test_unverified_quote_stops_before_synthesis(tmp_path, book):
    extract.from_text(book, str(tmp_path))
    engine = Mock()
    engine.complete.return_value = '{"summary":"摘要","quote":"捏造"}'
    with pytest.raises(ValueError, match="逐字"):
        reading.understand(tmp_path, "书", engine)
    assert engine.complete.call_count == 2


def test_markdown_external_images_are_plain_text(tmp_path, book):
    extract.from_text(book, str(tmp_path))
    data = reading.understand(tmp_path, "书", Reader())
    image = "![图](https://example.invalid/image.png)"
    raw = '<img src="https://example.invalid/image.png">'
    data["chapters"][0]["parts"][0]["quote"] = image
    data["summary"] = raw
    data["topics"][0]["example"] = image
    data["title"] = "![图][封面]"
    notes = reading.markdown(data)
    assert "![" not in notes and "<img" not in notes
    assert html.unescape(notes).count(image) == 2
    assert raw in html.unescape(notes)
    assert data["chapters"][0]["parts"][0]["quote"] == image


@pytest.mark.parametrize("command", ["notes", "mindmap"])
def test_standalone_maps_and_notes(command, book, tmp_path, monkeypatch):
    engine = Reader()
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=engine))
    monkeypatch.setattr(wizard, "run_pipeline", Mock(side_effect=AssertionError))
    out = tmp_path / "新笔记"
    args = [command, "--book", book, "--provider", "ollama", "--yes",
            "--title", "A</script> & B", "--out", str(out)]
    assert cli.main(args) == 0
    assert not wizard.shelf().exists()
    assert not (tmp_path / "工作区").exists()
    data = json.loads((out / "reading.json").read_text())
    html = (out / "导图.html").read_text()
    assert html == mindmap.render(data)
    assert (out / "笔记.md").read_text() == reading.markdown(data)
    assert html.count("<section ") == 3
    assert html.count("<details>") == 6
    assert html.count("</script>") == 1 and "&lt;/script&gt;" in html
    assert set(re.findall('href="#([^"]+)"', html)) <= set(re.findall('id="([^"]+)"', html))
    for field in reading.FIELDS.values():
        assert html.count(field) == 6
    assert len(engine.read) == 2
    with pytest.raises(SystemExit, match="已存在"):
        cli.main(args)


def test_notes_failure_no_partial_outputs(book, tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=Reader(lambda rows: rows.clear())))
    assert cli.main(["notes", "--book", book, "--provider", "ollama", "--yes"]) == 1
    assert not (tmp_path / "输出").exists()


@pytest.mark.parametrize("command", ["translate --book", "translate --root", "notes --book"])
@pytest.mark.parametrize(("failure", "code", "reason", "action"), [
    ("login", 1, "未登录", "完成登录后重试"),
    ("cli-quota", 2, "额度不足", "检查余额和配额"),
    (402, 2, "额度不足", "检查余额和配额"),
    ("qwen-quota", 2, "额度不足", "检查余额和配额"),
    (429, 2, "额度不足", "等限流解除后重试"),
    ("refused", 1, "连接被拒绝", "先启动模型服务"),
    ("unexpected", 1, "处理失败", "检查输入文件、输出目录和引擎配置"),
])
def test_engine_failure_exit_and_hint(command, failure, code, reason, action, book, tmp_path,
                                      monkeypatch, capsys):
    raw = "raw-backend-output"
    if failure in ("login", "cli-quota", "mixed"):
        provider = "kimi"
        problem = "Not logged in" if failure == "login" else "insufficient_quota"
        result = subprocess.CompletedProcess([], 1, stdout="", stderr=f"{problem}\n{raw}")
        monkeypatch.setattr(subprocess, "run", Mock(return_value=result))
    else:
        provider = "ollama"
        if failure == "refused":
            error = URLError(ConnectionRefusedError(raw))
        elif failure == "unexpected":
            error = RuntimeError(raw)
        elif failure == "qwen-quota":
            error = HTTPError("http://127.0.0.1", 403, raw, {},
                              io.BytesIO(b'{"code":"AllocationQuota.FreeTierOnly"}'))
        else:
            error = HTTPError("http://127.0.0.1", failure, raw, {}, None)
        monkeypatch.setattr("urllib.request.urlopen", Mock(side_effect=error))
    mode, flag = command.split()
    args = [mode, flag, book, "--provider", provider, "--yes"]
    if flag == "--root":
        root = tmp_path / "batch-work"
        extract.from_text(book, str(root))
        translate.build_jobs(str(root))
        args = [mode, flag, str(root), "--provider", provider, "--concurrency", "1"]
    monkeypatch.setattr(sys, "argv", ["bookgate", *args])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("bookgate", run_name="__main__")
    assert exc.value.code == code
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert reason in output and action in output
    assert raw not in output and "Traceback" not in output


def test_cli_login_error_takes_priority_over_book_text_quota(book, tmp_path, monkeypatch, capsys):
    root = tmp_path / "batch-work"
    extract.from_text(book, str(root))
    translate.build_jobs(str(root))
    result = subprocess.CompletedProcess([], 1, stdout="原文：余额不足",
                                         stderr="401 Unauthorized")
    monkeypatch.setattr(subprocess, "run", Mock(return_value=result))
    with pytest.raises(SystemExit) as exc:
        cli.main(["translate", "--root", str(root), "--provider", "kimi"])
    assert exc.value.code == 1
    assert "完成登录后重试" in capsys.readouterr().out


def test_wizard_notes_from_shelf(book, monkeypatch, tmp_path):
    inputs = iter(["2", "1", book, "3", "1", "6"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=Reader()))
    monkeypatch.setattr(wizard, "open_folder", Mock())
    assert cli.main(["wizard"]) == 0
    assert cli.main(["wizard"]) == 0
    assert (tmp_path / "输出/Test 书-笔记/导图.html").is_file()


@pytest.mark.parametrize("caption", ["", "A native caption long enough to hide a scan in the old extractor."])
def test_mixed_pdf_ocr_keeps_scan_in_reading_order(tmp_path, monkeypatch, capsys, caption):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "mixed.pdf"
    with fitz.open() as doc:
        for name in ("First", "Scan", "Last"):
            page = doc.new_page()
            if name == "Scan":
                image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 32, 32), False)
                image.clear_with(240)
                page.insert_image(page.rect, pixmap=image)
                if caption:
                    page.insert_text((70, 160), caption)
            else:
                page.insert_textbox(fitz.Rect(70, 80, 480, 600), name + " page of text." * 20)
        doc.set_toc([[1, name, i] for i, name in enumerate(("First", "Scan", "Last"), 1)])
        doc.save(path)

    def with_image_text(page, lang, dpi):
        native = page.get_textpage(flags=0).extractBLOCKS()
        scan = (10, 90, 300, 115, "Scanned text.", 1, 0)
        result = Mock()
        result.extractBLOCKS.return_value = native + [scan]
        return result

    ocr = Mock(side_effect=with_image_text)
    monkeypatch.setattr(pdfx, "_ocr_textpage", ocr)
    engine = Reader()
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=engine))
    args = ["notes", "--book", str(path), "--provider", "ollama", "--yes",
            "--ocr", "--out", str(tmp_path / "result")]
    assert cli.main(args) == 0
    assert len(engine.read) == 3
    assert engine.read[0].startswith("First") and engine.read[-1].startswith("Last")
    assert "Scanned text." in engine.read[1]
    if caption:
        assert engine.read[1].count(caption) == 1
        assert engine.read[1].startswith("Scanned text.")
        return
    assert ocr.call_count == 1
    ocr.side_effect = None
    ocr.return_value.extractBLOCKS.return_value = []
    args[-1] = str(tmp_path / "illustration")
    engine.read.clear()
    assert cli.main(args) == 0
    assert "第 2 页" in capsys.readouterr().out
    assert [text.split()[0] for text in engine.read] == ["First", "Last"]


def test_short_ocr_paragraph_beside_long_text():
    from bookgate import pdfx

    assert pdfx._ocr_paragraphs("关键结论。\n\nA much longer paragraph.") == [
        "关键结论。", "A much longer paragraph."]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_midpage_bookmark_keeps_continuation_in_previous_chapter(tmp_path, rotation):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "middle.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 300), "The reader followed the winding path through the forest")
        page = doc.new_page()
        page.insert_text((60, 100), "until the river came into view.")
        page.insert_text((60, 300), "Second")
        page.insert_text((60, 400), "another chapter begins here with new material.")
        page.set_rotation(rotation)
        doc.set_toc([[1, "First", 1], [1, "Second", 2, 300]])
        doc.save(path)
    pdfx.extract_pdf(str(path), str(tmp_path))
    assert "forest until the river" in (tmp_path / "src/00.txt").read_text()
    assert (tmp_path / "src/01.txt").read_text().startswith("Second\n\nanother chapter")


def test_stitch_respects_bookmark_even_on_blank_page():
    from bookgate import pdfx

    pages = [["unfinished ending"], [], ["opening from scanned chapter"], ["continued on next page."]]
    pdfx._stitch(pages, {0, 1})
    assert pages[0] == ["unfinished ending"]
    assert pages[2] == ["opening from scanned chapter continued on next page."]


def test_midpage_notes_follow_citations(tmp_path):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "footnotes.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 200), "The first chapter follows the original account")
        page = doc.new_page()
        page.insert_text((60, 100), "until new material appears [1].")
        page.insert_text((60, 300), "Second")
        page.insert_text((60, 350), "A separate source offers a different view [2].")
        page.insert_text((60, 700), "1 Original source.", fontsize=8)
        page.insert_text((60, 720), "2 Later source.", fontsize=8)
        doc.set_toc([[1, "First", 1], [1, "Second", 2, 300]])
        doc.save(path)
    pdfx.extract_pdf(str(path), str(tmp_path))
    first = (tmp_path / "src/00.txt").read_text()
    second = (tmp_path / "src/01.txt").read_text()
    assert "Original source" in first and "Later source" not in first
    assert "Later source" in second and "Original source" not in second


def test_right_column_table_after_bookmark(tmp_path):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "table.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 200), "The first chapter starts here.")
        page = doc.new_page()
        page.insert_text((60, 250), "The left column belongs to the first chapter.")
        page.insert_text((330, 150), "Previous chapter ends here.")
        page.insert_text((330, 200), "Second")
        page.insert_text((330, 235), "The following table lists results.")
        for row, cells in enumerate([("Group", "Total", "Mean"), ("Blue", "12", "6")]):
            for col, cell in enumerate(cells):
                page.insert_text((330 + col * 70, 270 + row * 15), cell)
        doc.new_page().insert_text((60, 150), "the following paragraph discusses the results.")
        target = {"kind": fitz.LINK_GOTO, "page": 1, "to": fitz.Point(330, 200)}
        doc.set_toc([[1, "First", 1], [1, "Second", 2, target]])
        doc.save(path)
    pdfx.extract_pdf(str(path), str(tmp_path))
    first = (tmp_path / "src/00.txt").read_text()
    second = (tmp_path / "src/01.txt").read_text()
    assert "Previous chapter" in first and "Group" not in first
    assert second.index("following table") < second.index("Group | Total | Mean")
    assert "Blue | 12 | 6\n\nthe following paragraph" in second


def test_bookmark_splits_only_its_column(tmp_path):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "columns.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 200), "The first chapter starts here.")
        page = doc.new_page()
        page.insert_text((60, 100), "First chapter ends here.")
        page.insert_text((60, 300), "Second")
        page.insert_text((60, 360), "Left paragraph.")
        for i in range(3):
            page.insert_text((330, 100 + i * 20), f"Right continuation {i}.")
        doc.set_toc([[1, "First", 1], [1, "Second", 2, 300]])
        doc.save(path)
    pdfx.extract_pdf(str(path), str(tmp_path))
    first = (tmp_path / "src/00.txt").read_text()
    second = (tmp_path / "src/01.txt").read_text()
    assert "ends here" in first and "Right" not in first
    assert second.index("Left") < second.index("Right") and second.count("Right") == 3


def test_merged_sections_keep_printed_headings(tmp_path):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "short.pdf"
    with fitz.open() as doc:
        for i in range(1, 10):
            page = doc.new_page()
            page.insert_text((60, 150), f"Section {i}")
            page.insert_text((60, 190), "A brief section with a small amount of text.")
        doc.set_toc([[1, f"Section {i}", i] for i in range(1, 10)])
        doc.save(path)
    assert pdfx.extract_pdf(str(path), str(tmp_path))["chapters"] == 1
    text = (tmp_path / "src/00.txt").read_text()
    assert all(text.count(f"Section {i}") == 1 for i in range(1, 10))


def test_nine_bookmarks_count_ocr_text(tmp_path, monkeypatch):
    fitz = pytest.importorskip("fitz")
    from bookgate import pdfx

    path = tmp_path / "nine.pdf"
    with fitz.open() as doc:
        for i in range(9):
            page = doc.new_page()
            if i == 4:
                image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 32, 32), False)
                image.clear_with(240)
                page.insert_image(page.rect, pixmap=image)
            else:
                page.insert_textbox(fitz.Rect(70, 140, 500, 690), "Native text. " * 120)
        doc.set_toc([[1, f"Chapter {i}", i] for i in range(1, 10)])
        doc.save(path)
    monkeypatch.setattr(pdfx, "_image_paragraphs", Mock(return_value=[(60, 80, "Scanned text. " * 120)]))
    assert pdfx.extract_pdf(str(path), str(tmp_path), ocr=True)["chapters"] == 9
    assert (tmp_path / "src/04.txt").read_text().startswith("Chapter 5\n\nScanned")

@pytest.mark.parametrize("size", [4799,4800,4801,4980,5827,9601,14401])
def test_balanced_roundtrip(size):
    text = "甲" * (size//2-1) + "\n" + "乙" * (size-size//2)
    chunks = list(reading._chunks(text))
    assert "".join(chunks) == text
    assert all(1200 <= len(c) <= 4800 for c in chunks)
    if 4800 < size < 6000:
        assert chunks[0].endswith("\n")


def test_sparse_sources_and_voice(tmp_path):
    class Sparse(Reader):
        def complete(self, prompt):
            assert "作者推测" in prompt and "未核实" not in prompt
            if "综合全书" in prompt:
                data = json.loads(prompt.split("\n材料：")[1])["materials"]
                assert data["2"]["topics"][0]["plain"] == "重复会更熟练"
                assert "不要求覆盖全部编号" in prompt
            return super().complete(prompt)
    extract.write_book("book", [("甲", ["传说"]), ("乙", ["推测"])], str(tmp_path/"src"))
    result = reading.understand(tmp_path, "书", Sparse(lambda rows: [r.update(refs=[1]) for r in rows]))
    assert len(result["chapters"]) == 2
    assert all(t["sources"] == [1] for t in result["topics"])


@pytest.mark.parametrize("extra", ["", "<p>序言</p>"])
def test_metadata_titlepage(tmp_path, extra):
    import zipfile
    path = tmp_path/"test.epub"
    with zipfile.ZipFile(path,"w") as z:
        z.writestr("a.opf", '<package><metadata><title>书</title><creator>人</creator></metadata>'
                   '<manifest><item id="a" href="titlepage.xhtml"/><item id="b" href="b.xhtml"/>'
                   '</manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
        z.writestr("titlepage.xhtml", "<body><p>书</p><p>人</p>"+extra+"</body>")
        z.writestr("b.xhtml", "<body><p>正文</p></body>")
    assert len(extract.epub_chapters(str(path))) == 1 + bool(extra)
