#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""库级三方对照：同一引擎、同一原文，只换"方法"，再换裁判盲评。

四臂：
  A 裸提示词        —— 行业默认（bilingual_book_maker 的默认 prompt 原文）
  B 规则            —— bookgate 的翻译规则
  C 规则 + 闸门      —— B 的产物过闸门，不过就带提醒重试一次（记录拦截率）
  D 换引擎          —— 同一套规则，换成另一个引擎（默认 codex CLI）

评：段落级盲评，A vs B 打乱匿名，多个裁判各自作答，统计胜负并记录裁判间分歧。

为什么坚持同一引擎：否则"方法"和"模型"两个变量混在一起，结论不可解释。

用法：
  python3 bench/eval3way.py --src en.txt --jobs jobs.json --chapters 3,4,7 \
      --out ~/eval --arms A,B,C --judge kimi,deepseek
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import gates
from bookgate.engines import APIEngine, CLIEngine
from bookgate.translate import DEFAULT_RULES

BASELINE_SYSTEM = ("You are a professional book translator. Translate given paragraphs into {lang} "
                   "and be accurate, faithful, and fluent. Return translated {lang} paragraphs only.")
BASELINE_USER = "Translate the following paragraphs into {lang}. Text:\n\n{text}"

JUDGE = """同一段原文有两个中文译本，编号随机，谁在前由程序决定。

按顺序判断：
1. 准确（事实、数字、限定语、肯否、语气强度）——压倒一切
2. 中文（像不像中文作者写的，有没有翻译腔）
3. 得体（语气是否符合作者）

只输出 JSON：{{"winner":"甲" 或 "乙","why":"≤20字"}}

【原文】
{src}

【甲】
{a}

【乙】
{b}"""


def load_batches(jobs_path, chapters, max_words):
    data = json.load(open(jobs_path))
    sel = list(data["jobs"]) if chapters is None else [j for j in data["jobs"] if j["file"] in chapters]
    sel.sort(key=lambda j: (j["file"], j["part"]))
    out, cur, words = [], [], 0
    for j in sel:
        if words + j["words"] > max_words and cur:
            out.append(cur)
            cur, words = [], 0
        cur.append(j)
        words += j["words"]
    if cur:
        out.append(cur)
    batches = []
    for grp in out:
        paras, ids = [], []
        for j in grp:
            paras += j["paras"]
            ids.append(j["id"])
        batches.append({"ids": ids, "paras": paras})
    return batches


def run_arm(name, batches, call, workdir):
    os.makedirs(workdir, exist_ok=True)
    stats = {"ok": 0, "fail": 0, "blocked": 0, "chars": 0}

    def work(b):
        idx = b["idx"]
        path = os.path.join(workdir, f"{idx:02d}.md")
        if os.path.exists(path) and os.path.getsize(path) > 50:
            return
        out = call(b["paras"])
        errs = gates.check(b["paras"], out)
        if errs and name in ("C", "D"):                      # 只有带闸门的臂才重试
            n = len(b["paras"])
            out = call(b["paras"], f"\n\n【提醒】上次输出段数或数字有问题（{';'.join(errs[:2])}）。必须 {n} 段，段间空一行，数字一个不落。")
            errs2 = gates.check(b["paras"], out)
            stats["blocked"] += 1 if errs2 else 0
        open(path, "w").write(out)
        stats["ok"] += 1
        stats["chars"] += gates.cjk_len(out)

    for i, b in enumerate(batches):
        b["idx"] = i
    import queue
    q = queue.Queue()
    for b in batches:
        q.put(b)

    def worker():
        while True:
            try:
                b = q.get_nowait()
            except queue.Empty:
                return
            try:
                work(b)
            except Exception:
                stats["fail"] += 1

    ts = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return stats


def make_caller(engine, arm, glossary_text):
    def call(paras, reminder=""):
        body = "\n\n".join(paras)
        if arm == "A":
            prompt = (BASELINE_SYSTEM.format(lang="Chinese") + "\n\n"
                      + BASELINE_USER.format(lang="Chinese", text=body))
        else:
            prompt = (DEFAULT_RULES.format(glossary=glossary_text)
                      + f"\n【本次任务】共 {len(paras)} 段，输出 {len(paras)} 段中文。\n\n【原文】\n" + body + reminder)
        return engine.complete(prompt)
    return call


def collect_pairs(dir_a, dir_b, src_batches, n, seed=7):
    """按段抽出成对译文，左右顺序随机，记下映射。"""
    rng = random.Random(seed)
    pairs = []
    for bi, b in enumerate(src_batches):
        fa = os.path.join(dir_a, f"{bi:02d}.md")
        fb = os.path.join(dir_b, f"{bi:02d}.md")
        if not (os.path.exists(fa) and os.path.exists(fb)):
            continue
        pa, pb = gates.paragraphs(open(fa).read()), gates.paragraphs(open(fb).read())
        if not (len(pa) == len(pb) == len(b["paras"])):
            continue
        for i in range(len(pa)):
            if gates.cjk_len(pa[i]) < 20 or pa[i] == pb[i]:
                continue
            swap = rng.random() < 0.5
            pairs.append({"batch": bi, "i": i, "src": b["paras"][i],
                          "甲": pb[i] if swap else pa[i],
                          "乙": pa[i] if swap else pb[i],
                          "map": {"甲": "B" if swap else "A", "乙": "A" if swap else "B"}})
    rng.shuffle(pairs)
    return pairs[:n]


def judge_all(pairs, judges, rounds_judge_dir):
    os.makedirs(rounds_judge_dir, exist_ok=True)
    results = collections.defaultdict(lambda: {"A": 0, "B": 0, "bad": 0})
    detail = []
    for jname, jeng in judges.items():
        for k, p in enumerate(pairs):
            raw = jeng.complete(JUDGE.format(src=p["src"], a=p["甲"], b=p["乙"]))
            m = re.search(r"\{.*\}", raw, re.S)
            pick = None
            if m:
                try:
                    w = json.loads(m.group(0)).get("winner", "")
                    pick = p["map"].get(str(w).strip()[:1]) or p["map"].get(str(w).strip())
                except Exception:
                    pick = None
            if pick:
                results[jname][pick] += 1
                detail.append({"judge": jname, "pair": k, "batch": p["batch"], "i": p["i"], "winner": pick})
            else:
                results[jname]["bad"] += 1
    json.dump(detail, open(os.path.join(rounds_judge_dir, "verdicts.json"), "w"), ensure_ascii=False, indent=1)
    return dict(results)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True, help="jobs.json（含英文段落）")
    ap.add_argument("--chapters", default="", help="逗号分隔的 file 编号，空=全部")
    ap.add_argument("--max-words", type=int, default=1800)
    ap.add_argument("--out", required=True)
    ap.add_argument("--arms", default="A,B")
    ap.add_argument("--api-base", default="https://api.deepseek.com/v1")
    ap.add_argument("--api-key-env", default="DEEPSEEK_API_KEY")
    ap.add_argument("--model", default="deepseek-chat")
    ap.add_argument("--judge", default="", help="逗号分隔：kimi / codex / deepseek")
    ap.add_argument("--pairs", type=int, default=20)
    a = ap.parse_args()

    chapters = {int(x) for x in a.chapters.split(",") if x.strip()} or None
    batches = load_batches(a.jobs, chapters, a.max_words)
    print(f"批次 {len(batches)}，段 {sum(len(b['paras']) for b in batches)}，"
          f"词 {sum(len(p.split()) for b in batches for p in b['paras'])}")

    key = os.environ.get(a.api_key_env, "")
    api = APIEngine(a.api_base, key, a.model)
    arms = [x.strip() for x in a.arms.split(",") if x.strip()]
    stats = {}
    for arm in arms:
        engine = api if arm in ("A", "B", "C") else CLIEngine("codex", None, a.out)
        d = os.path.join(a.out, arm)
        t0 = time.time()
        stats[arm] = run_arm(arm, batches, make_caller(engine, arm, "（无）"), d)
        stats[arm]["sec"] = round(time.time() - t0)
        print(f"臂 {arm} 完成 {stats[arm]}", flush=True)

    # 机械指标
    mech = {}
    for arm in arms:
        d = os.path.join(a.out, arm)
        text = "".join(open(os.path.join(d, f)).read() for f in sorted(os.listdir(d)) if f.endswith(".md"))
        errs = 0
        for bi, b in enumerate(batches):
            p = os.path.join(d, f"{bi:02d}.md")
            if os.path.exists(p):
                errs += len(gates.check(b["paras"], open(p).read()))
        mech[arm] = {"score": gates.score(text)["score"], "cjk": gates.cjk_len(text),
                     "gate_errs": errs, "avg_sent": gates.score(text)["avg_sent_len"]}
        print(f"臂 {arm} 腔分 {mech[arm]['score']} 汉字 {mech[arm]['cjk']} 闸门错 {errs}")

    # 盲评
    if a.judge and "A" in arms and "B" in arms:
        pairs = collect_pairs(os.path.join(a.out, "A"), os.path.join(a.out, "B"), batches, a.pairs)
        print(f"盲评对 {len(pairs)} 组")
        judges = {}
        for j in [x.strip() for x in a.judge.split(",") if x.strip()]:
            judges[j] = api if j == "deepseek" else CLIEngine(j, None, a.out)
        res = judge_all(pairs, judges, os.path.join(a.out, "verdicts"))
        print("盲评结果", json.dumps(res, ensure_ascii=False))

    json.dump({"stats": stats, "mech": mech}, open(os.path.join(a.out, "summary.json"), "w"),
              ensure_ascii=False, indent=1)
    print("完成 →", a.out)


if __name__ == "__main__":
    main()
