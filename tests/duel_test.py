#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双引擎对译（duel）的端到端验证：同两章伊索寓言，codex 与 agy 各翻一遍，裁判选优。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import duel, engines, epub, extract, gates, translate
from tests.smoke import AESOP, make_epub


def main():
    work = tempfile.mkdtemp(prefix="bookgate-duel-")
    src = os.path.join(work, "sample.epub")
    make_epub(src)
    root = os.path.join(work, "book")
    os.makedirs(root, exist_ok=True)
    extract.write_book(src, extract.load(src), os.path.join(root, "src"))
    data = translate.build_jobs(root, 1800)

    env = {}
    for line in open(os.path.expanduser("~/.hermes/.env")):
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    judge = engines.APIEngine("https://api.deepseek.com/v1", env.get("DEEPSEEK_API_KEY", ""), "deepseek-chat")

    cands = [engines.CLIEngine("codex", None, root), engines.CLIEngine("kimi", None, root)]
    stats = duel.run(root, cands, judge=judge, concurrency=1, glossary={"North Wind": "北风"})
    print("STATS", json.dumps(stats, ensure_ascii=False))
    print("WAITING", work)
    for j in data["jobs"]:
        p = os.path.join(root, "out", j["id"] + ".md")
        print(j["id"], os.path.getsize(p) if os.path.exists(p) else "缺",
              gates.score(open(p).read())["score"] if os.path.exists(p) else "")
        meta = os.path.join(root, "meta", j["id"] + ".json")
        if os.path.exists(meta):
            print("  ", json.load(open(meta))["note"], "winner=", json.load(open(meta))["winner"])


if __name__ == "__main__":
    main()
