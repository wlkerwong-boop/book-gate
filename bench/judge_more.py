#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给已有的 A/B 两臂补裁判：同一批对、同一随机种子，换裁判再判一遍。

用法：
  python3 bench/judge_more.py --out ~/Projects/book-gate/.eval --jobs .../jobs.json \
      --chapters 3,4,7 --judge codex --pairs 24 --workers 4
"""
import argparse
import collections
import json
import os
import queue
import random
import re
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate.engines import APIEngine, CLIEngine
from bench.eval3way import collect_pairs, judge_all, load_batches


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--chapters", default="")
    ap.add_argument("--max-words", type=int, default=1800)
    ap.add_argument("--pairs", type=int, default=24)
    ap.add_argument("--judge", required=True)
    ap.add_argument("--arm-a", default="A")
    ap.add_argument("--arm-b", default="B")
    ap.add_argument("--model", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    chapters = {int(x) for x in a.chapters.split(",") if x.strip()} or None
    batches = load_batches(a.jobs, chapters, a.max_words)
    pairs = collect_pairs(os.path.join(a.out, a.arm_a), os.path.join(a.out, a.arm_b),
                          batches, a.pairs, seed=a.seed)
    print("对", len(pairs))

    eng = CLIEngine(a.judge, a.model, a.out)
    results = collections.defaultdict(lambda: {"A": 0, "B": 0, "bad": 0})
    detail, lock = [], threading.Lock()
    q = queue.Queue()
    for k, p in enumerate(pairs):
        q.put((k, p))

    from bench.eval3way import JUDGE

    def worker():
        while True:
            try:
                k, p = q.get_nowait()
            except queue.Empty:
                return
            raw = eng.complete(JUDGE.format(src=p["src"], a=p["甲"], b=p["乙"]))
            m = re.search(r"\{.*\}", raw, re.S)
            pick = None
            if m:
                try:
                    w = str(json.loads(m.group(0)).get("winner", "")).strip()[:1]
                    pick = p["map"].get(w)
                except Exception:
                    pick = None
            with lock:
                if pick:
                    results[a.judge][pick] += 1
                    detail.append({"judge": a.judge, "pair": k, "batch": p["batch"], "i": p["i"], "winner": pick})
                else:
                    results[a.judge]["bad"] += 1
                    detail.append({"judge": a.judge, "pair": k, "bad": raw[:80]})

    ts = [threading.Thread(target=worker) for _ in range(a.workers)]
    [t.start() for t in ts]
    [t.join() for t in ts]

    d = os.path.join(a.out, "verdicts")
    os.makedirs(d, exist_ok=True)
    tag = f"verdicts_{a.judge}_{a.arm_a}v{a.arm_b}.json" if (a.arm_a, a.arm_b) != ("A", "B") else f"verdicts_{a.judge}.json"
    path = os.path.join(d, tag)
    json.dump(detail, open(path, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(dict(results), ensure_ascii=False), "→", path)


if __name__ == "__main__":
    main()
