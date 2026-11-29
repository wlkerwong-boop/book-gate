#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.terms —— 术语表自动抽取与锁定。

为什么必须有：规则第 10 条要求"术语按词表，一次锁定"，但真拿一本书时，
人名地名几十个，靠人手工喂 `--term` 不现实；不喂，同一人名就会在 59 批里
出现三四种译法（实测过：同一机构名在一本书里出现 5 种译法）。

做法分两步：
1. **机器找候选**：专名（连写大写）、缩写、高频术语，按出现次数排序。
   只找候选，不做判断——机器分不清 "Hope" 是人名还是普通词。
2. **模型定译名**：一次把所有候选丢给模型，要它给中文名、标类型。
   这一步只看候选本身，不看上下文，所以便宜；定完写进 glossary.tsv，
   后面每一批翻译都带着它，闸门也拿它查。
"""
from __future__ import annotations

import json
import os
import re

from . import gates

STOP = set("""The A An And But Or Nor For So Yet If When While Then Than That This These Those
There Here He She It They I We You His Her Its Their My Our Your Him Them Us Me
What Who Whom Whose Why How All Any Both Each Few More Most Other Some Such No Not
One Two Three Four Five Six Seven Eight Nine Ten First Second Third Last Next
Mr Mrs Ms Dr St Jr Sr Yes Oh Ah Well Now Just Even Only Also Very Much Many
Chapter Part Book Volume Introduction Preface Contents Page
January February March April May June July August September October November December
Monday Tuesday Wednesday Thursday Friday Saturday Sunday""".split())

LEAD = set("""In At On From With And But For To Of The A An When While After Before During
Because Although If As By Into Over Under Up Down Here There This That These Those
It He She They We You I His Her Their Our My""".split())
CAP = re.compile(r"\b([A-Z][a-zA-Z'\-]{1,}(?:\s+(?:of|the|de|van|von)?\s*[A-Z][a-zA-Z'\-]{1,}){0,3})\b")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")

SUGGEST_RULES = """你是译名统一员。下面是一部英文书的专名/术语候选，带出现次数。

给每一个候选定一个中文译名，规则：
1. 人名、地名、机构名、学校名：一律音译，用最通行的译法；有公认译名就用公认的（如 Bard College → 巴德学院）。
2. 缩写（NAEP、OECD、LGBTQIA+）：保留原文，不译。
3. 普通名词/概念词：给中文术语，不是解释。
4. 同一个词根的不同形式（Smith / Smith's）合并成一条。
5. 拿不准是不是专名的（比如 Hope、Grace 这种既是人名又是普通词），type 写 ambiguous，译名留空。

【输出】只输出 TSV，每行四列，不要表头、不要解释：
英文<TAB>中文<TAB>类型(person/place/org/term/acronym/ambiguous)<TAB>次数
"""


def candidates(paras: list[str], min_count: int = 3, top: int = 80) -> list[dict]:
    """专名与术语候选：只在句中出现的连写大写，避免把句首的普通词当人名。"""
    cnt: dict[str, int] = {}
    for p in paras:
        for sent in SENT_SPLIT.split(p):
            for m in re.finditer(CAP.pattern, sent):
                phrase = m.group(1).strip()
                phrase = re.sub(r"'s$", "", phrase)          # Smith's 与 Smith 合并
                words = phrase.split()
                while words and words[0] in LEAD:            # "In Harlem Village Academies" → 去掉句首介词
                    words.pop(0)
                phrase = " ".join(words)
                if not phrase:
                    continue
                if phrase in STOP or len(phrase) < 3:
                    continue
                if re.fullmatch(r"[A-Z][a-z]*'(s|t|ve|ll|re|d|m)", phrase):   # I've / It's / Don't
                    continue
                cnt[phrase] = cnt.get(phrase, 0) + 1
        for a in gates.ACRONYM.findall(p):
            if a not in STOP and len(a) >= 2:
                cnt[a] = cnt.get(a, 0) + 1
    full = " ".join(paras)
    rows = []
    for k, v in cnt.items():
        if v < min_count:
            continue
        # 单看大写会把句中的普通词也算进来（"Students Are"）。用数据反查：
        # 同一串在小写里也频繁出现 → 它是普通词，不是专名。
        low = len(re.findall(r"\b" + re.escape(k.lower()) + r"\b", full))
        if low > v * 0.3 and k not in STOP:
            continue
        rows.append({"en": k, "count": v})
    rows.sort(key=lambda r: -r["count"])
    return rows[:top]


def suggest(engine, rows: list[dict], batch: int = 40) -> list[dict]:
    """让模型定译名；分批送，坏行直接丢，不编造。"""
    out: list[dict] = []
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        body = "\n".join(f"{r['en']}\t{r['count']}" for r in chunk)
        raw = engine.complete(SUGGEST_RULES + "\n" + body)
        for line in (raw or "").splitlines():
            c = [x.strip() for x in line.split("\t")]
            if len(c) < 3 or not c[0]:
                continue
            out.append({"en": c[0], "zh": c[1] if len(c) > 1 else "",
                        "type": c[2] if len(c) > 2 else "",
                        "count": next((r["count"] for r in chunk if r["en"] == c[0]), "")})
    return out


def write(root: str, rows: list[dict]) -> str:
    path = os.path.join(root, "glossary.tsv")
    with open(path, "w", encoding="utf-8") as f:
        f.write("en\tzh\ttype\tcount\n")
        for r in rows:
            f.write(f"{r['en']}\t{r.get('zh', '')}\t{r.get('type', '')}\t{r.get('count', '')}\n")
    return path


def load(path: str) -> dict[str, str]:
    """读回词表给翻译用；ambiguous 与空译名跳过（宁可不定，也不定错）。"""
    gl: dict[str, str] = {}
    if not os.path.exists(path):
        return gl
    for i, line in enumerate(open(path, encoding="utf-8")):
        if i == 0:
            continue
        c = [x.strip() for x in line.rstrip("\n").split("\t")]
        if len(c) >= 2 and c[0] and c[1] and (len(c) < 3 or c[2] != "ambiguous"):
            gl[c[0]] = c[1]
    return gl


def missing_report(root: str, sub: str = "out_voice", limit: int = 20) -> dict:
    """术语一致性体检：词表里的译名在全文出现了几种写法（按未被锁定的原文残留反推）。"""
    path = os.path.join(root, "glossary.tsv")
    gl = load(path)
    if not gl:
        return {"ok": True, "reason": "无词表"}
    d = os.path.join(root, sub)
    if not os.path.isdir(d):
        return {"ok": False, "reason": f"没有 {sub}"}
    text = "".join(open(os.path.join(d, f)).read() for f in sorted(os.listdir(d)) if f.endswith(".md"))
    drift = [{"en": k, "zh": v, "en_left": text.count(k)} for k, v in gl.items() if k in text]
    drift.sort(key=lambda r: -r["en_left"])
    return {"ok": not drift, "latin_left": drift[:limit], "checked": len(gl)}
