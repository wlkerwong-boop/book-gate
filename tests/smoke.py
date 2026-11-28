#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端烟雾测试：造一本两章的小书 → 抽段 → 分批 → 翻译 → 门禁 → 出书 → 体检。

原文用的是伊索寓言（公有领域），自带英文，不需要联网下载。

    python3 tests/smoke.py --engine codex
    python3 tests/smoke.py --engine api --base-url https://api.deepseek.com/v1 --api-key-env DEEPSEEK_API_KEY --model deepseek-chat
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import epub, extract, gates, translate

AESOP = {
    "The Fox and the Grapes": [
        "A Fox one day spied a beautiful bunch of ripe grapes hanging from a vine trained along the branches of a tree. "
        "The grapes seemed ready to burst with juice, and the Fox's mouth watered as he gazed longingly at them.",
        "The bunch hung from a high branch, and the Fox had to jump for it. The first time he jumped he missed it by a long way. "
        "So he walked off a short distance and took a running leap at it, only to fall short once more.",
        "Again and again he tried, but in vain. Now he sat down and looked at the grapes in disgust.",
        '"What a fool I am," he said. "Here I am wearing myself out to get a bunch of sour grapes that are not worth gaping for."',
        "And off he walked very, very scornfully.",
    ],
    "The North Wind and the Sun": [
        "The North Wind and the Sun were disputing which was the stronger, when a traveler came along wrapped in a warm cloak. "
        "They agreed that the one who first succeeded in making the traveler take his cloak off should be considered stronger than the other.",
        "Then the North Wind blew as hard as he could, but the more he blew the more closely did the traveler fold his cloak around him; "
        "and at last the North Wind gave up the attempt.",
        "Then the Sun shone out warmly, and immediately the traveler took off his cloak. And so the North Wind was obliged to confess "
        "that the Sun was the stronger of the two.",
    ],
}


def make_epub(path: str) -> None:
    chapters = [{"title": t, "paras": ps} for t, ps in AESOP.items()]
    root = tempfile.mkdtemp(prefix="bookgate-src-")
    json.dump(chapters, open(os.path.join(root, "chapters.json"), "w"), ensure_ascii=False)
    epub.build(root, path, "Aesop for Testing", "Aesop", lang="en")
    shutil.rmtree(root)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="codex")
    ap.add_argument("--model", default=None)
    ap.add_argument("--base-url", default="https://api.openai.com/v1")
    ap.add_argument("--api-key-env", default="OPENAI_API_KEY")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()

    work = tempfile.mkdtemp(prefix="bookgate-smoke-")
    src = os.path.join(work, "sample.epub")
    make_epub(src)
    root = os.path.join(work, "book")
    os.makedirs(root, exist_ok=True)

    chapters = extract.load(src)
    info = extract.write_book(src, chapters, os.path.join(root, "src"))
    print(f"[1/6] 抽取 {info}")
    assert info["chapters"] == 2 and info["words"] > 150

    data = translate.build_jobs(root, 1800)
    print(f"[2/6] 切批 {len(data['jobs'])} 批")
    assert len(data["jobs"]) == 2

    if a.engine == "api":
        from bookgate.engines import APIEngine
        engine = APIEngine(a.base_url, os.environ.get(a.api_key_env, ""), a.model or "gpt-4o-mini")
    else:
        from bookgate.engines import CLIEngine
        engine = CLIEngine(a.engine, a.model, root)

    stats = translate.run(root, engine, concurrency=2, glossary={"North Wind": "北风", "Sun": "太阳"})
    print(f"[3/6] 翻译 {stats}")
    assert stats["ok"] == 2, stats

    for j in data["jobs"]:
        zh = open(os.path.join(root, "out", j["id"] + ".md")).read()
        errs = gates.check(j["paras"], zh)
        assert not errs, (j["id"], errs)
    print("[4/6] 闸门全过")

    chapters_zh = epub.assemble(root, sub="out")
    out = os.path.join(work, "译本书.epub")
    built = epub.build(root, out, "测试译本", "Aesop（测试用）")
    print(f"[5/6] 出书 {built['chapters']} 章 {built['cjk']} 字 腔分 {built['score']}")

    qa = epub.qa(out)
    print(f"[6/6] 体检 {qa}")
    assert qa["ok"], qa

    print("\nSMOKE PASS  →", out)
    if not a.keep:
        print("（工作目录已保留在", work, "，可删）")


if __name__ == "__main__":
    main()
