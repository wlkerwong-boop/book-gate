#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""风格漂移体检：逐臂算长句占比、句子数膨胀，跟原文比。

    python3 bench/style_check.py --eval .eval-fiction --jobs .eval-fiction/jobs.json

为什么单独一个脚本：腔分把短句当优点，在文学文本里"把长句劈碎"会被它奖励。
这个脚本量的是另一件事——译文的句法节奏还在不在。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import gates


def arm_text(d: str) -> str:
    return "".join(open(os.path.join(d, f)).read()
                   for f in sorted(os.listdir(d)) if f.endswith(".md"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--max-words", type=int, default=1800)
    a = ap.parse_args()

    data = json.load(open(a.jobs))
    src = " ".join(" ".join(j["paras"]) for j in data["jobs"])
    print(f"原文 {len(data['jobs'])} 批 / {len(src.split())} 词")
    rows = {}
    for arm in sorted(os.listdir(a.eval)):
        d = os.path.join(a.eval, arm)
        if not os.path.isdir(d) or arm == "verdicts":
            continue
        files = [f for f in os.listdir(d) if f.endswith(".md")]
        if not files:
            continue
        r = gates.style_drift(src, arm_text(d))
        rows[arm] = r
        flag = "OK " if r["ok"] else "!! "
        print(f"{flag}{arm}: 长句 {r['src_long_pct']}% → {r['out_long_pct']}% "
              f"漂移 {r['drift_pt']:+.1f} 点  句子数 {r['sent_ratio']}×  "
              f"{'；'.join(r.get('problems') or [])}")
    out = os.path.join(a.eval, "style_drift.json")
    json.dump(rows, open(out, "w"), ensure_ascii=False, indent=1)
    print(f"→ {out}")


if __name__ == "__main__":
    main()
