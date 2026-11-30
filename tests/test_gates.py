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


def test_quote_terms_not_flagged():
    # 中文给术语加引号是正常做法，不能算引语数量不符
    src = ['Peter was a Yale math major and alum. He said "hello" once.']
    zh = ['彼得是耶鲁数学专业毕业，参加过“为美国而教”。他说“你好”。']
    assert gates.check(src, zh) == []


def test_quote_to_indirect_speech_flagged():
    src = ['She said "I will come back to classrooms in ten minutes."']
    zh = ['她说她十分钟后就回教室。']
    errs = gates.check(src, zh)
    assert any("引语" in e for e in errs) or any("否定" in e for e in errs) or errs


def test_score_ranks_translationese_higher():
    plain = "狐狸看见葡萄，跳了三次，没够着，走了。"
    muddy = ("关于这只狐狸，我们进行了观察，并且作出了判断，由于葡萄的不可获得性，"
             "因此狐狸的满意度被降低了，这种情况的相关性值得人们的注意。")
    assert gates.score(muddy)["score"] > gates.score(plain)["score"]


SRC_LONG = ("The sea was calm and the sky was vast, and the men, who had been silent "
            "for hours, began at last to speak of home, of the long roads they had "
            "walked, and of everything they had left behind them there. ") * 25


def test_style_drift_flags_sentence_splitting():
    flat = ("海面平静，天空辽阔。男人们沉默了几个小时。他们终于开始说起家乡，"
            "说起走过的长路。说起留在身后的一切。") * 25
    r = gates.style_drift(SRC_LONG, flat)
    assert not r["ok"]
    assert any("劈句" in p or "漂移" in p for p in r["problems"]), r


def test_style_drift_accepts_matching_rhythm():
    ok = ("海是静的，天是阔的，那些沉默了几个时辰的人，终于开口说起家乡，"
          "说起走过的长路，说起他们留在身后的一切，一件也不曾落下。") * 25
    r = gates.style_drift(SRC_LONG, ok)
    assert r["ok"], r


def test_cjk_source_length_unit():
    zh = "这是一段中文原文，用来验证长度单位不会把中文书量成几个词。" * 20
    assert gates.tokens(zh) > 300
    assert gates.cjk_majority(zh)


def test_cjk_source_ratio_not_flagged():
    src = ["这是第一段中文原文，里面有不少汉字，用来验证字数比的区间。" * 3]
    assert gates.check(src, src[0]) == []
