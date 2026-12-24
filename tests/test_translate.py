"""translate 的 style_guard：用桩引擎验证"劈句被打回、节奏对的被保留"。"""
import json
import os
import sys
import tempfile
from unittest.mock import Mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import translate

LONG_EN = ("The sea was calm and the sky was vast, and the men, who had been silent for "
           "hours, began at last to speak of home, of the long roads they had walked. ")
LONG_ZH = ("海是静的，天是阔的，那些沉默了几个时辰的人，终于开口说起家乡，"
           "说起走过的长路，说起他们留在身后的一切。")
SPLIT_ZH = "海很静。天很阔。人们沉默了。他们开口了。说起家乡。说起长路。"


class StubEngine:
    """第一次给劈句版，第二次（带补丁）给长句版。"""

    def __init__(self, n=2):
        self.calls = []
        self.n = n

    def complete(self, prompt):
        self.calls.append(prompt)
        body = SPLIT_ZH * 10 if len(self.calls) == 1 else LONG_ZH * 6
        return "\n\n".join([body] * self.n)


def _root(paras):
    root = tempfile.mkdtemp()
    json.dump({"jobs": [{"id": "00-00", "paras": paras}]},
              open(os.path.join(root, "jobs.json"), "w"))
    return root


def test_style_guard_retries_and_keeps_long_version():
    root = _root([LONG_EN * 6, LONG_EN * 6])
    eng = StubEngine(n=2)
    stats = translate.run(root, eng, concurrency=1, style_guard=True, verbose=False)
    assert stats["ok"] == 1, stats
    out = open(os.path.join(root, "out", "00-00.md")).read()
    assert out.count("。") < 20, out[:80]              # 保留的是长句版
    assert len(eng.calls) == 2 and "长句" in eng.calls[1]   # 第二次带了补丁


def test_without_guard_no_retry():
    root = _root([LONG_EN * 6])
    eng = StubEngine(n=1)
    translate.run(root, eng, concurrency=1, style_guard=False, verbose=False)
    assert len(eng.calls) == 1


def test_style_retry_with_too_few_sentences_keeps_first_version(tmp_path):
    job = {"id": "00-00", "paras": [LONG_EN * 10]}
    (tmp_path / "jobs.json").write_text(json.dumps({"jobs": [job]}))
    engine = Mock()
    first = SPLIT_ZH * 16
    engine.complete.side_effect = [first, LONG_ZH * 7]
    stats = translate.run(tmp_path, engine, concurrency=1, style_guard=True)
    assert stats["ok"] == 1 and engine.complete.call_count == 2
    assert (tmp_path / "out/00-00.md").read_text() == first


class EmptyOnce:
    """第一次空输出（模拟 CLI 抖动），第二次正常。"""

    def __init__(self):
        self.calls = 0

    def complete(self, prompt):
        self.calls += 1
        return "" if self.calls == 1 else LONG_ZH * 6


def test_empty_output_retried_once():
    root = _root([LONG_EN * 6])
    eng = EmptyOnce()
    stats = translate.run(root, eng, concurrency=1, verbose=False)
    assert stats["ok"] == 1 and eng.calls == 2
