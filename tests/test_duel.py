"""duel 的纯逻辑测试：不联网，用桩裁判。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import duel, gates


class BatchJudge:
    name = "stub"

    def complete(self, prompt):
        return '{"winner":"A","why":"stub"}'


class ParaJudge:
    name = "stub"

    def complete(self, prompt):
        return '[{"n":1,"pick":"乙"},{"n":2,"pick":"甲"}]'


def test_arbitrate_picks_per_paragraph():
    src = ["Alpha one.", "Beta two."]
    a = ["甲一。", "甲二。"]
    b = ["乙一。", "乙二。"]
    merged, took = duel.arbitrate_paragraphs(src, a, b, ParaJudge())
    assert merged == ["乙一。", "甲二。"]
    assert took == 1


def test_gate_blocks_bad_merge_and_falls_back():
    src = ["The fox jumped 37 times.", "He left."]
    a = ["狐狸跳了 37 次。", "他走了。"]
    b = ["狐狸跳了又跳。", "他走了。"]          # 乙丢了数字
    winner, text, note = duel.pick(src, [("A", "\n\n".join(a)), ("B", "\n\n".join(b))],
                                    judge=ParaJudge(), arbitrate=True)
    assert "37" in text                     # 不能拼出丢数字的版本
    assert winner.startswith("A")


def test_single_passing_candidate_wins_without_judge():
    src = ["He said \"go\" and left."]
    good = ["他说“走”，然后走了。"]
    bad = ["他说走。"]
    winner, text, note = duel.pick(src, [("A", good[0]), ("B", bad[0])])
    assert winner == "A" and "go" not in text
    assert note == "gate"
