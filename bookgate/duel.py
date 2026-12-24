#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.duel —— 两个引擎各自独立翻译同一批，再按闸门 + 裁判取优。

为什么不是"一个更强的模型翻全书"：
实测同一模型两次跑分差能到 38%，单引擎的稳定性撑不起一本 15 万字的书。
两个独立初译 + 逐批择优，把"运气"摊平成"下限"，代价是 token 翻倍、时间翻倍。

选择顺序（不浪费裁判）：
  1. 只有一个候选过了闸门 → 直接要它
  2. 都过闸门 → 先比机械指标（翻译腔分、字数比异常），差得明显就不要裁判
  3. 机械指标也接近 → 交裁判，只回答"哪一段更好、为什么"，不许改写
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time

from . import gates
from .translate import load_jobs, prompt_for, DEFAULT_RULES

JUDGE_RULES = """你是译稿评审。下面同一段原文有两个中文译本，A 与 B。

判断标准，按顺序：
1. **准确**：谁更贴近原文（事实、数字、限定语、肯否、语气强度）——这一条压倒一切。
2. **中文**：谁读起来更像中文作者写的（短、顺、不拗口、没有翻译腔）。
3. **得体**：谁的语气更贴合作者（学理文不要口语化，记叙文不要公文腔）。

规则：
- 不许改写、不许合并，只判断。
- 两个都不满意也要选一个更接近的。
- 只输出 JSON：{{"winner":"A" 或 "B","why":"≤20字"}}

【原文】
{src}

【A】
{a}

【B】
{b}
"""


PARA_JUDGE = """同一段原文有甲、乙两个中文译法。逐段判断哪个更好，按顺序：
1. 准确（事实、数字、限定语、肯否、语气强度）——压倒一切
2. 中文（像不像中文作者写的）
3. 得体（语气符合作者）

【输出】只输出 JSON 数组，每段一个对象，不要解释：
[{{"n":1,"pick":"甲"}},{{"n":2,"pick":"乙"}}]

{body}
"""


def arbitrate_paragraphs(src_paras, a_paras, b_paras, judge, glossary=None):
    """逐段选优：两臂都过闸门后，按段落拼出更好的那一版。

    整批选优会浪费掉"这一批整体略差但其中几段更好"的情况——
    实测两臂各有 25% 左右的段落是对方更好，混着拼才是上限。
    """
    n = min(len(src_paras), len(a_paras), len(b_paras))
    if n == 0:
        return a_paras, 0
    body = "\n\n".join(f"【{i + 1}】\n原文：{src_paras[i]}\n甲：{a_paras[i]}\n乙：{b_paras[i]}"
                        for i in range(n))
    raw = judge.complete(PARA_JUDGE.format(body=body))
    picks = {}
    m = re.search(r"\[.*\]", raw, re.S)
    if m:
        try:
            for it in json.loads(m.group(0)):
                picks[int(it.get("n", 0)) - 1] = str(it.get("pick", "")).strip()[:1]
        except Exception:
            picks = {}
    out, took_b = [], 0
    for i in range(n):
        if picks.get(i) == "乙":
            out.append(b_paras[i])
            took_b += 1
        else:
            out.append(a_paras[i])
    return out, took_b


def _ratio_ok(src_paras, out) -> float:
    cjk = gates.cjk_len(out)
    words = sum(gates.word_len(p) for p in src_paras)
    return cjk / max(words, 1)


def pick(src_paras, cands, judge=None, glossary=None, arbitrate: bool = False):
    """cands: [(engine_name, text)] → (winner_name, text, note)。"""
    scored = []
    for name, text in cands:
        errs = gates.check(src_paras, text, glossary)
        sc = gates.score(text)["score"] if text else 999
        scored.append({"engine": name, "text": text, "errs": errs, "score": sc})

    ok = [c for c in scored if not c["errs"] and c["text"]]
    if len(scored) == 1:
        c = scored[0]
        return c["engine"], c["text"], ("pass" if ok else "only:" + ";".join(c["errs"][:2]))

    if not ok:
        c = min(scored, key=lambda x: (len(x["errs"]), x["score"]))
        return c["engine"], c["text"], "all-fail:" + ";".join(c["errs"][:2]) or "empty"

    if len(ok) == 1:
        return ok[0]["engine"], ok[0]["text"], "gate"

    a, b = ok[0], ok[1]
    if abs(a["score"] - b["score"]) >= 0.6:          # 机械指标差距明显，不用裁判
        best = min(ok, key=lambda x: x["score"])
        return best["engine"], best["text"], f'mech {a["score"]}/{b["score"]}'

    if judge is None:
        best = min(ok, key=lambda x: x["score"])
        return best["engine"], best["text"], "mech-tie"

    if arbitrate:                                    # 逐段选优：两臂都过闸门才拼
        pa, pb = gates.paragraphs(a["text"]), gates.paragraphs(b["text"])
        if len(pa) == len(pb) == len(src_paras):
            merged, took_b = arbitrate_paragraphs(src_paras, pa, pb, judge, glossary)
            errs = gates.check(src_paras, merged, glossary)
            if not errs:
                return (f'{a["engine"]}+{b["engine"]}' if took_b else a["engine"]), \
                       "\n\n".join(merged), f"para-jury 乙{took_b}/{len(merged)}"

    src = "\n\n".join(src_paras)
    try:
        raw = judge.complete(JUDGE_RULES.format(src=src, a=a["text"], b=b["text"]))
    except Exception:
        return a["engine"], a["text"], "judge-error"
    m = re.search(r"\{.*\}", raw, re.S)
    winner, why = a["engine"], "judge-parse-fail"
    if m:
        try:
            data = json.loads(m.group(0))
            winner = a["engine"] if str(data.get("winner", "")).upper() == "A" else b["engine"]
            why = data.get("why", "")
        except Exception:
            pass
    text = a["text"] if winner == a["engine"] else b["text"]
    return winner, text, "judge:" + why


def run(root: str, engines: list, judge=None, concurrency: int = 2,
        rules: str = DEFAULT_RULES, glossary: dict | None = None,
        only: set[str] | None = None, verbose: bool = True) -> dict:
    gl = "\n".join(f"{k} {v}" for k, v in (glossary or {}).items()) or "（无）"
    outdir = os.path.join(root, "out")
    metadir = os.path.join(root, "meta")
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(metadir, exist_ok=True)
    jobs = load_jobs(root)["jobs"]
    if only:
        jobs = [j for j in jobs if j["id"] in only]

    q: queue.Queue = queue.Queue()
    for j in jobs:
        q.put(j)
    lock = threading.Lock()
    stats = {"ok": 0, "skip": 0, "fail": 0, "wins": {}, "notes": {}}

    def work(job):
        jid = job["id"]
        dst = os.path.join(outdir, jid + ".md")
        if os.path.exists(dst) and os.path.getsize(dst) > 100:
            if not gates.check(job["paras"], open(dst).read(), glossary):
                return jid, "skip", "-"
        prompt = prompt_for(job, rules, gl)
        cands = []
        for e in engines:
            try:
                cands.append((e.name, e.complete(prompt)))
            except Exception as ex:                     # 单引擎失败不该毁掉整批
                cands.append((e.name, ""))
        name, text, note = pick(job["paras"], cands, judge, glossary)
        errs = gates.check(job["paras"], text, glossary)
        if errs:
            return jid, "FAIL " + ";".join(errs[:3]), note
        tmp = dst + ".raw"
        open(tmp, "w").write(text)
        os.replace(tmp, dst)
        json.dump({"job": jid, "winner": name, "note": note, "errors": errs,
                   "ratio": round(_ratio_ok(job["paras"], text), 2),
                   "candidates": [{"engine": n, "chars": len(t or ""),
                                   "score": gates.score(t)["score"] if t else None} for n, t in cands]},
                  open(os.path.join(metadir, jid + ".json"), "w"), ensure_ascii=False, indent=1)
        return jid, "ok", name

    def worker():
        while True:
            try:
                job = q.get_nowait()
            except queue.Empty:
                return
            t0 = time.time()
            jid, res, winner = work(job)
            with lock:
                stats["ok" if res.startswith("ok") else "skip" if res == "skip" else "fail"] += 1
                if res == "ok":
                    stats["wins"][winner] = stats["wins"].get(winner, 0) + 1
                if verbose:
                    print(f"{jid} {res} ← {winner}  {int(time.time() - t0)}s", flush=True)

    ts = [threading.Thread(target=worker) for _ in range(max(1, concurrency))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return stats
