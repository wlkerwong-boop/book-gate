import io
import json
from unittest.mock import Mock

import pytest

from bookgate import cli, wizard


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
