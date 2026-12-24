"""批次完整性、续跑和异常退出。只用临时工作区和桩引擎。"""
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from bookgate import audit, cli, duel, engines, epub, extract, gates, translate, voice, wizard


def make_jobs(root, count=1):
    jobs = [{"id": str(i), "file": i, "part": 0, "paras": ["The fox jumped 37 times."]}
            for i in range(count)]
    (root / "jobs.json").write_text(json.dumps({"jobs": jobs}))
    (root / "out").mkdir()


def test_title_requires_explicit_prefix(tmp_path):
    extract.write_book("book", [("Stop.", ["Stop."]), ("Title", ["Title", "Body."])],
                       str(tmp_path / "src"))
    index = tmp_path / "book.json"
    book = json.loads(index.read_text())
    book[1]["title_prefix"] = True
    index.write_text(json.dumps(book))
    jobs = translate.build_jobs(tmp_path)["jobs"]
    assert [j["paras"] for j in jobs] == [["Stop."], ["Body."]]


def test_epub_short_spine_entries_and_missing_file(tmp_path):
    path = tmp_path / "short.epub"
    with ZipFile(path, "w") as z:
        z.writestr("O/pkg.opf", """<package xmlns='urn:opf'><manifest>
            <item href='last.xhtml' id='b'/><item id='a' href='first%20page.xhtml'/>
            </manifest><spine><itemref idref='a'/><itemref idref='b'/></spine></package>""")
        z.writestr("O/first page.xhtml", "<p>序</p>")
    with pytest.raises(ValueError, match="last.xhtml"):
        extract.epub_chapters(path)
    with ZipFile(path, "a") as z:
        z.writestr("O/last.xhtml", "<p>End.</p>")
    assert [text for _, text in extract.epub_chapters(path)] == [["序"], ["End."]]


def test_workspace_identity_and_stale_output(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "WORK", str(tmp_path / "work"))
    monkeypatch.setattr(wizard, "OUT", str(tmp_path / "built"))
    monkeypatch.setattr(wizard, "test_engine", Mock())
    engine = Mock()
    engine.complete.return_value = "狐狸跳了好多次。" * 20
    monkeypatch.setattr(wizard, "make_engine", Mock(return_value=engine))
    monkeypatch.setattr(epub, "make_cover", lambda *args: False)
    book = tmp_path / "source.txt"
    book.write_text("The fox jumped many times. " * 20)
    args = SimpleNamespace(yes=True, pages="1-2")

    def run():
        wizard.run_pipeline(str(book), "同名", "", {"id": "stub", "kind": "cli"}, "", args)

    run()
    run()
    assert engine.complete.call_count == 1
    root = tmp_path / "work/同名"
    original = (root / "jobs.json").read_bytes()
    args.pages = ""
    with pytest.raises(SystemExit, match="工作区"):
        run()
    args.pages = "1-2"
    book.write_text("The dog jumped many times. " * 20)
    with pytest.raises(SystemExit, match="工作区"):
        run()
    book.write_text("The fox jumped many times. " * 20)
    monkeypatch.setattr(translate, "run", lambda *a, **kw: {"fail": 1})
    with pytest.raises(SystemExit) as exc:
        run()
    assert exc.value.code == 1
    (root / "workspace.json").unlink()
    with pytest.raises(SystemExit, match="工作区"):
        run()
    assert (root / "jobs.json").read_bytes() == original


def test_missing_chapter_and_partial_batch_stop_build(tmp_path):
    make_jobs(tmp_path, 3)
    (tmp_path / "out/0.md").write_text("完整。")
    (tmp_path / "out/1.md").write_text("  ")
    output = tmp_path / "book.epub"
    with pytest.raises(SystemExit, match="共 2 个：1, 2"):
        cli.main(["build", "--root", str(tmp_path), "--out", str(output),
                  "--title", "书", "--author", "作者"])
    assert not output.exists() and not (tmp_path / "chapters.json").exists()


@pytest.mark.parametrize("run", [translate.run, duel.run])
def test_short_resume_checks_input_output_and_gates(tmp_path, run):
    make_jobs(tmp_path)
    engine = Mock()
    engine.name = "stub"
    engine.complete.return_value = "狐狸跳了 37 次。"
    backend = engine if run is translate.run else [engine]
    assert run(tmp_path, backend)["ok"] == 1
    assert run(tmp_path, backend)["skip"] == 1
    assert engine.complete.call_count == 1
    (tmp_path / "out/0.md").write_text("兔子跑了 37 次。")
    assert run(tmp_path, backend)["ok"] == 1
    path = tmp_path / "jobs.json"
    path.write_text(path.read_text().replace("fox", "dog"))
    assert run(tmp_path, backend)["ok"] == 1
    assert run(tmp_path, backend, glossary={"fox": "狐狸/跳了"})["fail"] == 1


@pytest.mark.parametrize("command", ["translate", "voice", "duel"])
def test_worker_exception_does_not_lose_next_job(tmp_path, monkeypatch, command):
    make_jobs(tmp_path, 2)
    engine = Mock()
    engine.name = "stub"
    text = "狐狸跳了 37 次。"
    engine.complete.side_effect = [RuntimeError(), text]
    monkeypatch.setattr(cli, "_engine", lambda args: engine)
    extra = []
    if command == "voice":
        for i in range(2):
            (tmp_path / f"out/{i}.md").write_text(text)
    if command == "duel":
        monkeypatch.setattr(cli, "_parse_engine_spec", lambda *args: engine)
        engine.complete.return_value = text
        engine.complete.side_effect = None
        monkeypatch.setattr(duel, "pick", Mock(side_effect=[RuntimeError(), ("stub", text, "ok")]))
        extra = ["--engines", "a,b"]
    with pytest.raises(SystemExit) as exc:
        cli.main([command, "--root", str(tmp_path), "--concurrency", "1", *extra])
    assert exc.value.code == 1
    folder = tmp_path / ("out_voice" if command == "voice" else "out")
    assert not (folder / "0.md").exists()
    assert (folder / "1.md").read_text() == text


def test_failed_subprocess_cannot_publish_stdout(tmp_path, monkeypatch):
    make_jobs(tmp_path)
    result = subprocess.CompletedProcess([], 1, stdout="狐狸跳了 37 次。")
    monkeypatch.setattr(subprocess, "run", Mock(return_value=result))
    stats = translate.run(tmp_path, engines.CLIEngine("kimi"))
    assert stats["fail"] == 1
    assert not (tmp_path / "out/0.md").exists()


def test_quota_accounts_for_unstarted_jobs(tmp_path, monkeypatch):
    make_jobs(tmp_path, 3)
    engine = Mock()
    engine.complete.return_value = "quota exceeded"
    stats = translate.run(tmp_path, engine, concurrency=1)
    assert stats["quota"] == 1 and stats["fail"] == 2
    assert engine.complete.call_count == 1
    monkeypatch.setattr(cli, "_engine", lambda args: engine)
    with pytest.raises(SystemExit) as exc:
        cli.main(["translate", "--root", str(tmp_path), "--concurrency", "1"])
    assert exc.value.code == 2


@pytest.mark.parametrize("reply", [
    "", "[]", '[{"n":1,"verdict":"same"}', '[{"n":1,"verdict":"same"}]',
    '[{"n":0,"verdict":"shift"},{"n":1,"verdict":"same"}]',
    '[{"n":1,"verdict":"same"},{"n":1,"verdict":"shift"}]',
    '[{"n":1,"verdict":"same"},{"n":2,"verdict":"unknown"}]', RuntimeError(),
])
def test_unconfirmed_rewrites_reverted(tmp_path, reply, monkeypatch):
    make_jobs(tmp_path)
    original = "甲\n\n乙"
    (tmp_path / "out/0.md").write_text(original)
    (tmp_path / "out_voice").mkdir()
    target = tmp_path / "out_voice/0.md"
    target.write_text("丙\n\n丁")
    judge = Mock()
    judge.complete.side_effect = [reply]
    monkeypatch.setattr(cli, "_engine", lambda args: judge)
    with pytest.raises(SystemExit) as exc:
        cli.main(["semantic", "--root", str(tmp_path)])
    assert exc.value.code == 1
    assert target.read_text() == original


def test_mixed_verdicts_by_number(tmp_path):
    make_jobs(tmp_path)
    (tmp_path / "out/0.md").write_text("甲\n\n乙")
    (tmp_path / "out_voice").mkdir()
    target = tmp_path / "out_voice/0.md"
    target.write_text("丙\n\n丁")
    judge = Mock()
    judge.complete.return_value = '[{"n":2,"verdict":"same"},{"n":1,"verdict":"drop"}]'
    stats = voice.semantic_guard(tmp_path, judge)
    assert stats["fail"] == 0 and stats["reverted"] == 1
    assert target.read_text() == "甲\n\n丁"


def test_build_requires_semantic_decision(tmp_path):
    make_jobs(tmp_path)
    (tmp_path / "out/0.md").write_text("狐狸跳了 37 次。")
    engine = Mock()
    engine.complete.return_value = "狐狸跃了 37 次。"
    assert voice.voice_pass(tmp_path, engine)["ok"] == 1
    with pytest.raises(ValueError, match="semantic"):
        epub.assemble(tmp_path)
    engine.complete.return_value = '[{"n":1,"verdict":"same"}]'
    assert voice.semantic_guard(tmp_path, engine)["reverted"] == 0
    assert epub.assemble(tmp_path)[0]["paras"] == ["狐狸跃了 37 次。"]
    audit.apply_fixes(tmp_path, [{"find": "跃了", "replace": "跳过了"}])
    assert epub.assemble(tmp_path)[0]["paras"] == ["狐狸跳过了 37 次。"]
    (tmp_path / "out_voice/0.md").write_text("兔子跑了 37 次。")
    audit.apply_fixes(tmp_path, [{"find": "跑了", "replace": "跑过了"}])
    with pytest.raises(ValueError, match="semantic"):
        epub.assemble(tmp_path)


@pytest.mark.parametrize("translation", [
    "2019 年共 12 人", "2019 年共 112 人和 12 人", "2018 年共 12 人和 12 人",
    "2019 年共十二人和一百一十二人",
])
def test_each_number_required_even_in_large_batch(translation):
    src = ["In 2019 we saw 12 and 12 people."] + ["Good day."] * 12
    out = [translation] + ["你好。"] * 12
    assert any("数字" in err for err in gates.check(src, out))


def test_numeric_forms():
    assert not gates.check(["We saw 1,400 birds in 2019 and 12 in 2020."],
                           "二零一九年看见1400只鸟，2020年看见十二只。")


def test_decade_format_consumes_the_whole_expression():
    src = ["There were 50 people in the 1950s."]
    assert not gates.check(src, "20 世纪 50 年代有 50 人。")
    for text in ["20 世纪 50 年代有很多人。", "20 世纪 60 年代有 50 人。"]:
        assert any("数字" in e for e in gates.check(src, text))


def test_empty_failed_workspace_allows_ocr_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(wizard, "WORK", str(tmp_path / "work"))
    extract_stub = Mock(side_effect=[SystemExit("需要 OCR"), SystemExit("已进入 OCR")])
    monkeypatch.setattr(wizard, "extract_book", extract_stub)
    book = tmp_path / "scan.pdf"
    book.write_bytes(b"scan")
    for ocr, message in [(False, "需要 OCR"), (True, "已进入 OCR")]:
        with pytest.raises(SystemExit, match=message):
            wizard.run_pipeline(str(book), "扫描件", "", {}, "", SimpleNamespace(ocr=ocr, yes=True))
    assert extract_stub.call_count == 2


def test_cli_subprocess_quota_signal_stops_pending_jobs(tmp_path, monkeypatch):
    make_jobs(tmp_path, 2)
    result = subprocess.CompletedProcess([], 1, stdout="", stderr="quota exceeded")
    run_command = Mock(return_value=result)
    monkeypatch.setattr(subprocess, "run", run_command)
    engine = engines.CLIEngine("kimi")
    monkeypatch.setattr(cli, "_engine", lambda args: engine)
    with pytest.raises(SystemExit) as exc:
        cli.main(["translate", "--root", str(tmp_path), "--concurrency", "1"])
    assert exc.value.code == 2 and run_command.call_count == 1
