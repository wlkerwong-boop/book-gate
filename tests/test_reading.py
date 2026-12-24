import io
import json
from unittest.mock import Mock

import pytest

from bookgate import cli, extract, reading, wizard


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
    args = ["wizard", "--book", book, "--provider", "ollama", "--yes"]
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


class Reader:
    def __init__(self, defect=None):
        self.read = []
        self.defect = defect

    def complete(self, prompt):
        material = json.loads(prompt.split("\n材料：", 1)[1])
        if isinstance(material, str):
            self.read.append(material)
            return json.dumps(dict(summary=material[-10:], quote=material[:10]))
        if isinstance(material, list):
            return json.dumps({"summary": str(material[-1])[-50:]})
        names = ["信任", "选择", "反馈", "习惯"] if "综合全书" in prompt else ["练习"]
        refs = list(range(1, len(material["materials"]) + 1))
        topics = [dict(title=name, plain="重复会更熟练", example="每天练琴",
                       pitfall="不是一遍就会", refs=refs) for name in names]
        if self.defect and "综合全书" in prompt:
            self.defect(topics)
        return json.dumps(dict(summary="练习带来改变", topics=topics))


def test_all_chunks_then_book(tmp_path):
    texts = ["开头" + "甲" * (reading.CHUNK * 9) + "中间"] + [f"末尾{i}" for i in range(9)]
    extract.write_book("book", [(str(i), [s]) for i, s in enumerate(texts)], str(tmp_path / "src"))
    engine = Reader()
    result = reading.understand(tmp_path, "标题", engine)
    assert "".join(engine.read) == "".join(texts)
    assert result["topics"][0]["sources"] == list(range(1, 11))
    assert len(result["chapters"][0]["parts"]) == 10
    assert "末尾8" in reading.markdown(result)


@pytest.mark.parametrize("defect", [
    lambda rows: rows.pop(),
    lambda rows: rows.extend(rows * 2),
    lambda rows: rows[0].update(title=rows[1]["title"]),
    lambda rows: rows[0].pop("pitfall"),
    lambda rows: rows[0].update(refs=[999]),
    lambda rows: [row.update(refs=[1]) for row in rows],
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
