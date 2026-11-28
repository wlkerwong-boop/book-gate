#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证"逐段选优"是否真的胜过任一单臂。

拿已有的 B（DeepSeek+规则）与 D（codex+规则）两臂产物，逐批逐段让裁判挑，
拼出第三份，再和两份单臂比：腔分、闸门错、以及盲评胜率。

    python3 bench/arbitrate_check.py --eval ./.eval --jobs .../jobs.json --chapters 3,4,7
"""
import argparse
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import gates
from bookgate.duel import arbitrate_paragraphs
from bookgate.engines import APIEngine, CLIEngine
from bench.eval3way import load_batches, JUDGE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--chapters", default="")
    ap.add_argument("--max-words", type=int, default=1800)
    ap.add_argument("--judge", default="kimi")
    ap.add_argument("--pairs", type=int, default=16)
    a = ap.parse_args()

    chapters = {int(x) for x in a.chapters.split(",") if x.strip()} or None
    batches = load_batches(a.jobs, chapters, a.max_words)
    if a.judge == "deepseek":
        key = os.environ.get("DEEPSEEK_API_KEY", "")
        judge = APIEngine("https://api.deepseek.com/v1", key, "deepseek-chat")
    else:
        judge = CLIEngine(a.judge, None, a.eval)

    merged_dir = os.path.join(a.eval, "M")
    os.makedirs(merged_dir, exist_ok=True)
    took_total = seg_total = 0
    for bi, b in enumerate(batches):
        pb = os.path.join(a.eval, "B", f"{bi:02d}.md")
        pd = os.path.join(a.eval, "D", f"{bi:02d}.md")
        if not (os.path.exists(pb) and os.path.exists(pd)):
            continue
        x, y = gates.paragraphs(open(pb).read()), gates.paragraphs(open(pd).read())
        if not (len(x) == len(y) == len(b["paras"])):
            print(f"批 {bi} 段数不齐，跳过"); continue
        merged, took = arbitrate_paragraphs(b["paras"], x, y, judge)
        took_total += took; seg_total += len(merged)
        open(os.path.join(merged_dir, f"{bi:02d}.md"), "w").write("\n\n".join(merged))
        print(f"批 {bi}: 取 codex {took}/{len(merged)}")

    def measure(d):
        text, errs = "", 0
        for bi, b in enumerate(batches):
            p = os.path.join(d, f"{bi:02d}.md")
            if not os.path.exists(p):
                continue
            t = open(p).read()
            text += t
            errs += len(gates.check(b["paras"], t))
        return gates.score(text)["score"], errs

    rows = {}
    for name, d in (("B(DeepSeek)", os.path.join(a.eval, "B")),
                    ("D(codex)", os.path.join(a.eval, "D")),
                    ("M(逐段拼)", merged_dir)):
        sc, er = measure(d)
        rows[name] = {"score": sc, "errors": er}
        print(f"{name:12s} 腔分 {sc:.2f} 闸门错 {er}")
    print(f"\n拼出来的段落里 {took_total}/{seg_total}（{took_total / max(seg_total,1) * 100:.0f}%）取自 codex")

    # M vs D 盲评（D 是单臂里更强的一支）
    rng = random.Random(11)
    pairs = []
    for bi, b in enumerate(batches):
        pm = os.path.join(merged_dir, f"{bi:02d}.md")
        pd = os.path.join(a.eval, "D", f"{bi:02d}.md")
        if not (os.path.exists(pm) and os.path.exists(pd)):
            continue
        x, y = gates.paragraphs(open(pm).read()), gates.paragraphs(open(pd).read())
        if len(x) != len(y):
            continue
        for i in range(min(len(x), len(b["paras"]))):
            if x[i] == y[i] or gates.cjk_len(x[i]) < 20:
                continue
            swap = rng.random() < 0.5
            pairs.append({"src": b["paras"][i], "甲": y[i] if swap else x[i],
                          "乙": x[i] if swap else y[i],
                          "map": {"甲": "D" if swap else "M", "乙": "M" if swap else "D"}})
    rng.shuffle(pairs)
    pairs = pairs[:a.pairs]
    win = {"M": 0, "D": 0, "bad": 0}
    for p in pairs:
        raw = judge.complete(JUDGE.format(src=p["src"], a=p["甲"], b=p["乙"]))
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            w = str(json.loads(m.group(0)).get("winner", "")).strip()[:1]
            win[p["map"][w]] += 1
        except Exception:
            win["bad"] += 1
    print("M vs D 盲评:", win, f"（{len(pairs)} 组）")
    json.dump({"rows": rows, "took_codex": took_total, "segs": seg_total, "verdict": win},
              open(os.path.join(a.eval, "arbitrate.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
