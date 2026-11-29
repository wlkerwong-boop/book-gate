"""术语抽取与质量报告：纯离线，用假数据。"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import report, terms

PARAS = [
    "The school was called Harlem Village Academies, and Kevin taught there.",
    "Kevin said the students were fine. Mel disagreed, and Lucas laughed.",
    "Students are students; the students are not the point, Kevin said.",
    "In Harlem Village Academies, Mel and Lucas met Debbie in 2013.",
]


def test_candidates_keep_proper_nouns_drop_common_words():
    rows = terms.candidates(PARAS, min_count=2, top=30)
    names = {r["en"] for r in rows}
    assert "Kevin" in names and "Harlem Village Academies" in names
    assert "students" not in {n.lower() for n in names}      # 小写里也高频 → 普通词
    assert not any(n.lower() == "the" for n in names)


def test_possessive_merges():
    rows = terms.candidates(["Kurtz's house stood there.", "Kurtz said no.", "Kurtz left."],
                            min_count=2, top=10)
    names = {r["en"] for r in rows}
    assert "Kurtz" in names and "Kurtz's" not in names


def test_glossary_skips_ambiguous(tmp=tempfile.mkdtemp()):
    p = os.path.join(tmp, "g.tsv")
    open(p, "w").write("en\tzh\ttype\tcount\nKevin\t凯文\tperson\t3\nHope\t\tambiguous\t2\nMel\t\t\t2\n")
    gl = terms.load(p)
    assert gl == {"Kevin": "凯文"}          # ambiguous 与空译名都不进词表


def test_report_flags_bad_batch_and_style():
    root = tempfile.mkdtemp()
    src = ["He said \"I will not go\" and left.", "The class had 42 students."]
    json.dump({"jobs": [{"id": "00-00", "paras": src}]}, open(os.path.join(root, "jobs.json"), "w"))
    os.makedirs(os.path.join(root, "out_voice"))
    zh = ["他说“我不去”，然后走了。", "班上有很多学生。"]          # 第二段丢数字
    open(os.path.join(root, "out_voice", "00-00.md"), "w").write("\n\n".join(zh))
    r = report.build(root)
    assert r["gate_bad"] == 1 and "数字" in r["bad_batches"][0]["errors"][0]
    md = report.to_markdown(r)
    assert "要回看的批次" in md and "00-00" in md


def test_report_handles_missing_translation():
    root = tempfile.mkdtemp()
    json.dump({"jobs": [{"id": "00-00", "paras": ["One sentence here."]}]},
              open(os.path.join(root, "jobs.json"), "w"))
    md = report.to_markdown(report.build(root))
    assert "还没有译文" in md
