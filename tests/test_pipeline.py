import json
import subprocess
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from bookgate import check, cli, duel, engines, epub, translate, voice


def write_job(root):
    job = {"id": "00-00", "paras": ["The fox jumped 37 times."]}
    (root / "jobs.json").write_text(json.dumps({"jobs": [job]}))


def test_codex_does_not_reuse_previous_output(tmp_path, monkeypatch):
    paths = []

    def run(cmd, **kwargs):
        path = Path(cmd[cmd.index("-o") + 1])
        paths.append(path)
        if len(paths) == 1:
            path.write_text("first")
        return subprocess.CompletedProcess(cmd, 0, stdout="second")

    monkeypatch.setattr(subprocess, "run", run)
    engine = engines.CLIEngine("codex", workdir=str(tmp_path))
    assert engine.complete("one") == "first"
    assert engine.complete("two") == "second"
    assert paths[0] != paths[1]
    assert not any(path.exists() for path in paths)


def test_duel_rejects_all_failed_candidates(tmp_path, monkeypatch):
    write_job(tmp_path)
    candidates = [Mock(), Mock()]
    for engine in candidates:
        engine.name = "stub"
        engine.complete.return_value = "狐狸跳了几次。"
    stats = duel.run(tmp_path, candidates, verbose=False)
    assert stats["fail"] == 1 and stats["ok"] == 0
    assert not (tmp_path / "out/00-00.md").exists()
    assert not stats["wins"]

    monkeypatch.setattr(cli, "_parse_engine_spec", lambda spec, root: candidates[0])
    with pytest.raises(SystemExit) as exc:
        cli.main(["duel", "--root", str(tmp_path), "--engines", "a,b"])
    assert exc.value.code == 1

    candidates[1].name = "second"
    candidates[1].complete.return_value = "狐狸跳了 37 次。"
    stats = duel.run(tmp_path, candidates, verbose=False)
    assert stats["wins"] == {"second": 1}
    assert (tmp_path / "out/00-00.md").read_text() == "狐狸跳了 37 次。"


def test_short_stale_translation_is_replaced(tmp_path):
    write_job(tmp_path)
    (tmp_path / "out").mkdir()
    path = tmp_path / "out/00-00.md"
    engine = Mock()
    engine.name = "stub"
    engine.complete.return_value = "狐狸跳了 37 次。"
    for run, backend in [(translate.run, engine), (duel.run, [engine])]:
        path.write_text("兔子跑了 37 次。")
        assert run(tmp_path, backend)["ok"] == 1
        assert path.read_text() == "狐狸跳了 37 次。"


def test_voice_resume_counts_skipped_batch(tmp_path):
    write_job(tmp_path)
    for sub in ("out", "out_voice"):
        (tmp_path / sub).mkdir()
        (tmp_path / sub / "00-00.md").write_text("原来如此。" * 10)
    stats = voice.voice_pass(tmp_path, Mock())
    assert stats["skip"] == 1 and stats["fail"] == 0


def test_epub_spine_and_optional_cover(tmp_path, monkeypatch):
    monkeypatch.setattr(epub, "make_cover", lambda *args: False)
    (tmp_path / "chapters.json").write_text(json.dumps([{"title": "章", "paras": ["正文"]}]))
    path = tmp_path / "book.epub"
    for has_cover in (False, True):
        if has_cover:
            (tmp_path / "cover.jpg").write_bytes(b"placeholder")
        epub.build(tmp_path, str(path), "书", "作者")
        with ZipFile(path) as book:
            opf = book.read("OEBPS/content.opf").decode()
            assert opf.count('<itemref idref="cover"') == int(has_cover)
            assert ("OEBPS/cover.xhtml" in book.namelist()) == has_cover
        assert epub.qa(path)["ok"]


def test_containment_includes_last_window():
    assert check.containment("abcdefgh", "abcdefgh") == 1
    assert check.containment("abcdefghi", "bcdefghi") == 0.5
