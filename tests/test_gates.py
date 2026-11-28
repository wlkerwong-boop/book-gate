"""闸门单元测试：不调模型，纯文本判断，秒级跑完。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import gates


def test_clean_translation_passes():
    src = ["The Fox saw 12 grapes in 2019."]
    zh = ["狐狸在 2019 年看见 12 颗葡萄。"]
    assert gates.check(src, zh) == []


def test_paragraph_count_mismatch():
    assert any("段数" in e for e in gates.check(["a.", "b."], "只有一段。"))


def test_number_blank_flagged():
    src = ["We sampled 1,400 parents across 12 districts in 2019.",
           "Turnout rose 8 percent among the group we tracked that year."]
    zh = ["我们在多个学区取样了很多家长。", "投票率上升了。"]
    errs = gates.check(src, zh)
    assert any("数字" in e for e in errs), errs


def test_negation_loss_flagged():
    src = ["This does not refer to income.", "It never happened in those years."]
    zh = ["这指的是收入。", "那些年发生过。"]
    errs = gates.check(src, zh)
    assert any("否定" in e for e in errs), errs


def test_truncation_flagged():
    src = [" ".join(["word"] * 60) + "."]
    zh = ["太短了。"]
    assert any("过短" in e for e in gates.check(src, zh))


def test_acronym_kept():
    assert gates.check(["The NAEP data show gains."], "NAEP 的数据显示有进步。") == []
    assert any("缩写" in e for e in gates.check(
        ["The NAEP data show gains.", "NAEP is administered nationwide."],
        "全国数据有进步。",))


def test_edit_marker_flagged():
    assert any("删改标记" in e for e in gates.check(["Hello there."], "你好（删除）"))


def test_score_ranks_translationese_higher():
    plain = "狐狸看见葡萄，跳了三次，没够着，走了。"
    muddy = ("关于这只狐狸，我们进行了观察，并且作出了判断，由于葡萄的不可获得性，"
             "因此狐狸的满意度被降低了，这种情况的相关性值得人们的注意。")
    assert gates.score(muddy)["score"] > gates.score(plain)["score"]
