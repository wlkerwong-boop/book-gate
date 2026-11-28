#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.gates —— 质量闸门：只放行"没丢东西"的译文。

四类闸门，按代价从低到高：
  1. 结构：段数、字数比、英文残留、删改标记
  2. 事实：逐段数字、专名、引号对数、直接引语
  3. 语气：否定词（not/never/no/without → 不没无未别非）
  4. 体裁：术语锁定（同一术语全书只有一种译法）

所有判定只依赖文本本身，不调模型——所以能在每一批翻译后零成本跑一遍。
"""
from __future__ import annotations

import re

CJK = re.compile(r"[\u4e00-\u9fa5]")
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]+")
NUM = re.compile(r"\d[\d,\.]*")
ACRONYM = re.compile(r"\b[A-Z]{2,6}\b")   # NAEP / LGBTQIA+ / OECD 这类通常保留原文
QUOTE = re.compile(r"[\"“”「」]")
NEG_EN = re.compile(
    r"\b(not|never|no|nothing|none|without|hardly|barely|isn't|aren't|don't|doesn't|didn't|won't|can't|cannot|nor)\b",
    re.I,
)
NEG_ZH = re.compile(r"[不没无未别非]")
EDIT_MARK = re.compile(r"此处删除|删除此段|[（(【]\s*(删除|省略|待补|TODO|略)\s*[）)】]|\[删除\]")


def nums(text: str) -> set[str]:
    """数字集合，去掉尾部的逗号句点（'2013,' 与 '2013' 视为同一个）。"""
    return {re.sub(r"[,\\.]+$", "", x) for x in NUM.findall(text)}


def cjk_len(text: str) -> int:
    return len(CJK.findall(text))


def word_len(text: str) -> int:
    return len(WORD.findall(text))


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()]


def check(src_paras: list[str], out, glossary: dict[str, str] | None = None) -> list[str]:
    """返回问题列表；空列表 = 通过。

    src_paras: 原文段落（逐段对应）
    out: 译文全文（空行分段），也接受已切好的段落列表
    """
    errs: list[str] = []
    if isinstance(out, (list, tuple)):
        out = "\n\n".join(out)
    ps = paragraphs(out)
    if not ps:
        return ["空输出"]
    if len(ps) != len(src_paras):
        errs.append(f"段数 {len(ps)}≠{len(src_paras)}")

    src_words = sum(word_len(p) for p in src_paras)
    ratio = cjk_len(out) / max(src_words, 1)
    if not 0.9 <= ratio <= 3.0:
        errs.append(f"字数比 {ratio:.2f}")

    if re.search(r"([A-Za-z]{3,}\s+){8,}", out):
        errs.append("英文残留")
    if EDIT_MARK.search(out):
        errs.append("出现删改标记")

    num_blank = neg_miss = short = acronym_miss = quote_diff = 0
    for en, zh in zip(src_paras, ps):
        if nums(en) and not nums(zh):
            num_blank += 1
        if NEG_EN.search(en) and not NEG_ZH.search(zh):
            neg_miss += 1
        ew = word_len(en)
        if ew > 25 and cjk_len(zh) < ew * 0.55:
            short += 1
        if set(ACRONYM.findall(en)) - set(ACRONYM.findall(zh)):
            acronym_miss += 1
        # 引语只查"整体改写成转述"：原文有成对的引语，译文一对都没有。
        # 不能比数量：中文会给术语加引号（“示范—反馈—修改”），英文没有，数量天然不等。
        qe, qz = len(QUOTE.findall(en)) // 2, len(QUOTE.findall(zh)) // 2
        if qe >= 1 and qz == 0:
            quote_diff += 1

    n = max(len(src_paras), 1)

    def bad(count: int, floor: int = 1) -> bool:
        """单批内按比例判：小批 1 段就算问题，大批允许零星。"""
        return count >= floor and count / n > 0.1

    if bad(num_blank):
        errs.append(f"整段数字缺失 {num_blank} 段")
    if bad(neg_miss):
        errs.append(f"否定缺失 {neg_miss} 段")
    if bad(short):
        errs.append(f"段落过短 {short} 段（疑似截断）")
    if bad(acronym_miss):
        errs.append(f"缩写丢失 {acronym_miss} 段")
    if bad(quote_diff):
        errs.append(f"引语数量不符 {quote_diff} 段")

    if glossary:
        for zh_term, canonical in glossary.items():
            variants = [v for v in re.split(r"[/／]", canonical) if v]
            if len(variants) > 1:
                seen = {v: out.count(v) for v in variants if out.count(v)}
                if len(seen) > 1:
                    errs.append("术语未锁定 " + "/".join(f"{k}×{v}" for k, v in seen.items()))
    return errs


def score(text: str) -> dict:
    """翻译腔体检：把"读起来不像中文"拆成几个可数的指标。

    权重是启发式的，不追求绝对准确，只要求同一套尺子量不同的书。
    """
    cjk = cjk_len(text)
    sents = [s for s in re.split(r"[。！？\n]", text) if cjk_len(s) > 3]
    lens = [cjk_len(s) for s in sents] or [0]
    cond = {
        "的": (r"的", 0.30, 30),
        "被": (r"被", 0.60, 1.2),
        "们": (r"们", 0.60, 0.8),
        "代詞": (r"(我们|你们|他们|她们|它们|人们)", 0.12, 12),
        "连接词": (r"(由于|因为|虽然|然而|因此|尽管|此外|同时)", 0.50, 5),
        "伪术语": (r"[^地得]{2}[性度化](?=[，。的是和与在])", 0.90, 1.2),
        "介词冗赘": (r"(关于|对于|在.{0,6}方面|当.{0,8}的时候)", 0.55, 1.5),
        "万能动词": (r"(进行|作出|加以|予以|给予)[一-龥]{2}", 0.70, 0.5),
    }
    hits, total = {}, 0.0
    for name, (pat, w, thr) in cond.items():
        n = len(re.findall(pat, text))
        per_k = n / max(cjk, 1) * 1000
        over = max(0.0, per_k - thr)
        hits[name] = {"n": n, "per_k": round(per_k, 2)}
        total += over * w
    long_pct = 100 * sum(1 for x in lens if x > 45) / max(len(lens), 1)
    total += long_pct * 0.05
    return {
        "score": round(total, 2),
        "cjk": cjk,
        "paras": len(paragraphs(text)),
        "avg_sent_len": round(sum(lens) / max(len(lens), 1), 1),
        "long_sent_pct": round(long_pct, 1),
        "hits": hits,
    }
