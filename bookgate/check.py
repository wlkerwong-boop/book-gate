#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.check —— 抽文体检：抽完之后逐页对账，回答"有没有悄悄丢掉东西"。

四个问题，四类证据：
1. 覆盖率：每页的字有多少进了产物（按字符多重集，丢字会掉下来）
2. 噪声：页码行、目录点线、"Page N"、反复出现的短行（页眉）
3. 段落粒度：巨段（模型会截断）、碎段（翻出来是碎片）、正文段是否以标点收尾
4. 标准答案（可选）：给一份原文纯文本，算 8 字窗口命中率——直接量"丢了多少"
"""
from __future__ import annotations

import os
import re

from .pdfx import norm

CJK = re.compile(r"[\u4e00-\u9fa5]")
PAGENO = re.compile(r"^\s*(?:[-–—]\s*)?\d{1,4}(?:\s*[-–—])?\s*$")
LEADER = re.compile(r"\.{4,}\s*\d+\s*$")
DOTS = re.compile(r"\.{4,}")
PROSE_MIN = {"zh": 40, "en": 120}


def _pages(pdf: str) -> list[str]:
    import fitz
    doc = fitz.open(pdf)
    return [p.get_text() for p in doc]


def _bodies(root: str) -> list[str]:
    src = os.path.join(root, "src")
    if not os.path.isdir(src):
        return []
    return [open(os.path.join(src, f), encoding="utf-8").read()
            for f in sorted(os.listdir(src)) if f.endswith(".txt")]


def _dropped(pages: list[str]) -> set[int]:
    """抽取器会主动丢目录页：体检时别把它们算成"丢字"。"""
    out = set()
    for i, pg in enumerate(pages):
        lines = [x for x in pg.splitlines() if x.strip()]
        if len(lines) < 8:
            continue
        if sum(1 for x in lines if DOTS.search(x)) >= 4:
            out.add(i)
        elif sum(1 for x in lines if re.search(r"\d{1,4}\s*$", x)) >= len(lines) * 0.5:
            out.add(i)
    return out


def coverage(pages: list[str], bodies: list[str]) -> dict:
    pool: dict[str, int] = {}
    for ch in norm("".join(bodies)):
        pool[ch] = pool.get(ch, 0) + 1
    total = hit = 0
    worst = []
    skip = _dropped(pages)
    for i, pg in enumerate(pages):
        if i in skip:
            continue
        p = norm(pg)
        if len(p) < 40:
            continue
        got = 0
        for ch in p:
            if pool.get(ch, 0) > 0:
                pool[ch] -= 1
                got += 1
        total += len(p)
        hit += got
        if len(p) >= 200 and got / len(p) < 0.9:
            worst.append((i + 1, round(got / len(p), 2)))
    return {"coverage": round(hit / max(total, 1), 3),
            "worst_pages": sorted(worst, key=lambda x: x[1])[:10]}


def containment(truth: str, got: str, k: int = 8) -> float:
    """标准答案的 k 字窗口有多少出现在产物里。比 difflib 快，直接答"丢没丢"。"""
    t, g = norm(truth).lower(), norm(got).lower()
    if k <= 0 or len(t) < k:
        return 0.0
    total = hit = 0
    step = max(1, len(t) // 4000)
    for i in range(0, len(t) - k + 1, step):
        total += 1
        if t[i:i + k] in g:
            hit += 1
    return round(hit / max(total, 1), 4)


def noise(bodies: list[str]) -> dict:
    text = "\n".join(bodies)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    from collections import Counter
    c = Counter(x for x in lines
                if 3 <= len(x) <= 60 and not re.search(r"[。！？.!?：:;；]$", x))
    # 孤立数字行：图轴标签、脚注编号、节号都会长这样，少量属正常，
    # 成批出现（>20）才说明页码没清干净
    return {"页码行": sum(1 for x in lines if PAGENO.match(x)),
            "目录点线": sum(1 for x in lines if LEADER.search(x)),
            "Page N": len(re.findall(r"(?im)^page\s+\d+$", text)),
            "疑似页眉重复": sum(1 for v in c.values() if v >= 5)}


def granularity(bodies: list[str]) -> dict:
    text = "\n\n".join(bodies)
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paras:
        return {}
    zh = sum(len(CJK.findall(p)) for p in paras) > sum(len(re.findall(r"[A-Za-z]+", p)) for p in paras)
    lens = sorted(len(p) for p in paras)
    prose = [p for p in paras if len(p) >= PROSE_MIN["zh" if zh else "en"]
             and " | " not in p and "\n" not in p]
    cut = sum(1 for p in prose if not re.search(r"[。！？.!?…”』」)\"']\s*$", p))
    zh_paras = sum(1 for p in paras if len(CJK.findall(p)) > 20)
    en_paras = sum(1 for p in paras if len(re.findall(r"[A-Za-z]{3,}", p)) > 12)
    return {"段数": len(paras), "中位段长": lens[len(lens) // 2],
            "巨段(>3000字)": sum(1 for p in paras if len(p) > (3000 if zh else 6000)),
            "碎段": sum(1 for p in paras if len(p) < (20 if zh else 60)),
            "正文段": len(prose),
            "无句末占比": round(cut / max(len(prose), 1), 3),
            "bilingual": zh_paras > 50 and en_paras > 50}


def audit(pdf: str, root: str, truth: str | None = None, pages: str = "") -> dict:
    all_pages = _pages(pdf)
    if pages:                                  # 只抽了几页时，别拿全书页去比覆盖率
        from .pdfx import _parse_range
        lo, hi = _parse_range(pages, len(all_pages))
        all_pages = all_pages[lo:hi + 1]
    pages_ = all_pages
    pages = pages_
    bodies = _bodies(root)
    rep = {"pages": len(pages_), "chapters": len(bodies),
           "chars": len(norm("".join(bodies))), **coverage(pages_, bodies),
           **noise(bodies), **granularity(bodies)}
    if truth:
        tot = open(truth, encoding="utf-8", errors="ignore").read()
        rep["truth_containment"] = containment(tot, "\n".join(bodies))
    rep["problems"] = verdict(rep)
    return rep


def verdict(rep: dict) -> list[str]:
    bad = []
    if rep.get("truth_containment", 1) < 0.97:
        bad.append("相对原文丢字")
    if rep.get("coverage", 1) < 0.95:
        bad.append("覆盖率<95%")
    if rep.get("页码行", 0) > 20 or rep.get("Page N") or rep.get("目录点线"):
        bad.append("噪声没清干净")
    if rep.get("巨段(>3000字)"):
        bad.append("有巨段")
    if rep.get("无句末占比", 0) > 0.25 and not rep.get("bilingual"):
        bad.append("断句过度")
    return bad
