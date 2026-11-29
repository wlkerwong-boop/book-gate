#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从公有领域的古登堡文本切出评测样本（jobs.json），不落原文进仓库以外的地方。

    python3 bench/fiction_sample.py --out .eval-fiction --batches 12 --words 1800

古登堡官网常年抽风（503），所以先试官网，失败自动换 GITenberg 的 GitHub 镜像。
"""
import argparse
import json
import os
import re
import sys
import urllib.request

MIRRORS = [
    "https://raw.githubusercontent.com/GITenberg/Heart-of-Darkness_219/master/219.txt",
    "https://www.gutenberg.org/cache/epub/219/pg219.txt",
]


def fetch(dest: str) -> str:
    if os.path.exists(dest) and os.path.getsize(dest) > 50_000:
        return dest
    last = None
    for url in MIRRORS:
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read().decode("utf-8", "ignore")
            if len(data) > 50_000:
                open(dest, "w", encoding="utf-8").write(data)
                print(f"取到 {url}")
                return dest
        except Exception as e:            # noqa: BLE001 —— 取不到就换镜像，失败原因最后一起报
            last = e
    raise SystemExit(f"所有镜像都失败：{last}\n"
                     "本机走代理时可加环境变量 HTTPS_PROXY=http://127.0.0.1:7900")


def strip_gutenberg(raw: str) -> str:
    s = raw.replace("\r\n", "\n")
    m = re.search(r"\*\*\*\s*START OF[^\n]*\*\*\*", s)
    if m:
        s = s[m.end():]
    m = re.search(r"\*\*\*\s*END OF[^\n]*\*\*\*", s)
    if m:
        s = s[:m.start()]
    return s


def build(raw: str, batches: int, cap: int) -> list[dict]:
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", raw)]
    paras = [p for p in paras if len(p.split()) >= 25]     # 去掉目录、题词、残行
    jobs, cur, curw = [], [], 0
    for p in paras:
        w = len(p.split())
        if cur and curw + w > cap:
            jobs.append(cur)
            cur, curw = [], 0
            if len(jobs) >= batches:
                break
        cur.append(p)
        curw += w
    if cur and len(jobs) < batches:
        jobs.append(cur)
    return [{"id": f"{i:02d}-00", "file": i, "part": 0, "paras": ps,
             "words": sum(len(x.split()) for x in ps),
             "chars": sum(len(x) for x in ps)} for i, ps in enumerate(jobs)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".eval-fiction")
    ap.add_argument("--batches", type=int, default=12)
    ap.add_argument("--words", type=int, default=1800)
    ap.add_argument("--text", default="")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    raw = open(a.text, encoding="utf-8", errors="ignore").read() if a.text else \
        open(fetch(os.path.join(a.out, "hod.txt")), encoding="utf-8", errors="ignore").read()
    jobs = build(strip_gutenberg(raw), a.batches, a.words)
    data = {"book": "Heart of Darkness", "jobs": jobs}
    path = os.path.join(a.out, "jobs.json")
    json.dump(data, open(path, "w"), ensure_ascii=False, indent=1)
    print(f"批次 {len(jobs)} 词 {sum(j['words'] for j in jobs)} "
          f"段 {sum(len(j['paras']) for j in jobs)} → {path}")


if __name__ == "__main__":
    sys.exit(main())
