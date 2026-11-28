#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.voice —— 文风层：把"译对了"磨成"像中文"，外加语义守门。

为什么文风层必须有守门人：
实测 360 段改写里有 89 段（24.7%）把意思改坏了——"住过"变"体验过"、
"聊到最后"变"临别时"、限定语被抹掉。改写越顺，越容易顺手丢东西。
所以流程是：改写 → 机械守门 → 语义守门 → 改坏的段落退回原文。
"""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Callable

from . import gates

VOICE_RULES = """你是中文出版编辑。下面是一部从外文译来的书稿，事实已经校过，现在只做一件事：把它改成像中文作者写的。

【六条判据】
1. 假定原作者是中国人：这句话她会怎么说？答不上来，说明你在复制外文句法。
2. 念出声不绊嘴才算过；要回读、一口气读不完，就是没写好。
3. 比喻、双关、反讽译效果不译字面。
4. 点烦：删掉两三个字意思不变的，就删。中文的力量在短。
5. 文学性段落允许比原文更短、更有节奏，不许更松更软更绕。
6. 露痕迹即不合格：不许"进行/作出/加以 + 名词"、伪术语（可读性/知名度/前瞻性）、复数"们"、「……之一」、连接词泛滥（由于……使得）、介词冗赘（关于…/在…方面/当…的时候）、被动"被"滥用。

【绝对不许动的】
- 段落数与段序完全不变（N 段进，N 段出）；只输出正文，不要编号、不要说明。
- 事实、数字、人名、地名、书名、研究结论、引语方向，一个字都不许改；不许补原文没有的内容。
- 直接引语仍是直接引语。
"""

SEMANTIC_RULES = """你是译稿的事实校对员。下面每一组是同一段文字的「改写前」与「改写后」。改写的目的是让中文更自然，但常常顺手改掉意思。

逐组判断改写后有没有：
- add：添了原文没有的内容（动作、场面、评价、程度）
- drop：漏掉了原文有的信息（限定语、条件、主语、时态）
- shift：意思变了（对象、程度、因果、肯否、时态）

只要三种都没有，就算 same。

【输出】只输出一个 JSON 数组，每组一个对象，不要解释：
[{"n":1,"verdict":"same"},{"n":2,"verdict":"shift","why":"把住过改成体验"}]"""


def _mech_guard(old: str, new: str) -> tuple[list[str] | None, int]:
    """机械守门：段数、字数、数字、专名、引号。返回 (可用段落, 被拦段数)，段数不一致返回 (None, n)。"""
    a, b = gates.paragraphs(old), gates.paragraphs(new)
    if len(a) != len(b):
        return None, abs(len(a) - len(b))
    out, blocked = [], 0
    for x, y in zip(a, b):
        bad = (gates.cjk_len(x) and abs(gates.cjk_len(y) - gates.cjk_len(x)) / gates.cjk_len(x) > 0.25) \
            or gates.nums(x) != gates.nums(y) \
            or set(gates.ACRONYM.findall(x)) != set(gates.ACRONYM.findall(y)) \
            or len(gates.QUOTE.findall(x)) != len(gates.QUOTE.findall(y))
        if bad:
            blocked += 1
            out.append(x)
        else:
            out.append(y)
    return out, blocked


def voice_pass(root: str, engine, concurrency: int = 3, rules: str = VOICE_RULES) -> dict:
    """逐批改写；机械守门不过的段落保留原文。产出 root/out_voice/<id>.md。"""
    src, dst = os.path.join(root, "out"), os.path.join(root, "out_voice")
    os.makedirs(dst, exist_ok=True)
    jobs = [j for j in json.load(open(os.path.join(root, "jobs.json")))["jobs"]
            if os.path.exists(os.path.join(src, j["id"] + ".md"))]
    lock = threading.Lock()
    stats = {"ok": 0, "skip": 0, "fail": 0, "blocked": 0}

    def work(job):
        jid = job["id"]
        target = os.path.join(dst, jid + ".md")
        if os.path.exists(target) and os.path.getsize(target) > 100:
            return jid, "skip"
        text = open(os.path.join(src, jid + ".md")).read().strip()
        n = len(gates.paragraphs(text))
        out = engine.complete(rules + f"\n【本次任务】共 {n} 段。\n\n【译文】\n" + text)
        merged, blocked = _mech_guard(text, out)
        if merged is None:
            return jid, f"FAIL 段数不符"
        open(target, "w").write("\n\n".join(merged))
        return jid, f"ok blocked={blocked}"

    def worker():
        while True:
            try:
                job = jobs.pop()
            except IndexError:
                return
            jid, res = work(job)
            with lock:
                stats["ok" if res.startswith("ok") else "fail"] += 1
                if res.startswith("ok"):
                    stats["blocked"] += int(res.split("=")[-1])
                print(f"{jid} {res}", flush=True)

    ts = [threading.Thread(target=worker) for _ in range(max(1, concurrency))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return stats


def semantic_guard(root: str, judge, batch: int = 12) -> dict:
    """逐段判等价；判 out 的段落退回原文。judge 只回答 same/add/drop/shift。"""
    src, dst = os.path.join(root, "out"), os.path.join(root, "out_voice")
    total = reverted = 0
    for name in sorted(os.listdir(dst)):
        if not name.endswith(".md"):
            continue
        a, b = os.path.join(src, name), os.path.join(dst, name)
        if not os.path.exists(a):
            continue
        old, new = gates.paragraphs(open(a).read()), gates.paragraphs(open(b).read())
        if len(old) != len(new):
            continue
        diff = [(i, o, n) for i, (o, n) in enumerate(zip(old, new)) if o != n]
        if not diff:
            continue
        flags = {}
        for s in range(0, len(diff), batch):
            chunk = diff[s:s + batch]
            body = "\n\n".join(f"【{k + 1}】\n改写前：{o}\n改写后：{n}" for k, (_, o, n) in enumerate(chunk))
            raw = judge.complete(SEMANTIC_RULES + "\n\n" + body)
            m = re.search(r"\[.*\]", raw, re.S)
            if not m:
                continue
            try:
                for it in json.loads(m.group(0)):
                    if it.get("verdict") != "same":
                        flags[chunk[int(it["n"]) - 1][0]] = it.get("verdict")
            except Exception:
                continue
        if flags:
            fixed = list(new)
            for i in flags:
                fixed[i] = old[i]
            open(b, "w").write("\n\n".join(fixed))
            reverted += len(flags)
        total += len(diff)
    return {"rewritten": total, "reverted": reverted,
            "rate": round(reverted / max(total, 1) * 100, 1)}


QUOTE_MAP = str.maketrans({"「": "“", "」": "”", "『": "‘", "』": "’"})


def normalize(root: str, terms: dict[str, str] | None = None, sub: str = "out_voice",
              curly_quotes: bool = True) -> dict:
    """批译必然带来的表层分裂：引号体例、术语两种译法。审校之前先归一。"""
    d = os.path.join(root, sub)
    report = {}
    for name in sorted(os.listdir(d)):
        if not name.endswith(".md"):
            continue
        p = os.path.join(d, name)
        t = orig = open(p).read()
        if curly_quotes:
            t = t.translate(QUOTE_MAP)
        for k, v in (terms or {}).items():
            n = t.count(k)
            if n:
                t = t.replace(k, v)
                report[k] = report.get(k, 0) + n
        if t != orig:
            open(p, "w").write(t)
    return report
