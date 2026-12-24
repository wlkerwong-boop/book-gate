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
from collections import Counter

CJK = re.compile(r"[\u4e00-\u9fa5]")
WORD = re.compile(r"[A-Za-z][A-Za-z'\-]+")
NUM = re.compile(r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?")
CN_NUM = re.compile(r"[零〇一二两三四五六七八九十百千万亿]+")
ACRONYM = re.compile(r"\b[A-Z]{2,6}\b")   # NAEP / LGBTQIA+ / OECD 这类通常保留原文
QUOTE = re.compile(r"[\"“”「」]")
NEG_EN = re.compile(
    r"\b(not|never|no|nothing|none|without|hardly|barely|isn't|aren't|don't|doesn't|didn't|won't|can't|cannot|nor)\b",
    re.I,
)
NEG_ZH = re.compile(r"[不没无未别非]")
# 中文常用"没有否定词却是否定"的句式：才（直到…才）、除非、否则、要不是。
# 文学文本里 "would not begin till" → "要到…才开始" 属于正确译法，
# 逐字对否定词会把好译文判成错译——误报比漏报更伤，所以放行这些结构。
EDIT_MARK = re.compile(r"此处删除|删除此段|[（(【]\s*(删除|省略|待补|TODO|略)\s*[）)】]|\[删除\]")
NEG_ALT_ZH = re.compile(r"[才仅只]|除非|否则|要不|差一点|几乎|难以|谈何|岂")

CN_DIGIT = "零一二三四五六七八九"
CN_UNIT = ["", "十", "百", "千"]


def _cn_under_10000(v: int) -> str:
    """0-9999 的标准中文写法（不带"零"的省略式，够用）。"""
    out, zero = "", False
    for i in range(3, -1, -1):
        d = v // (10 ** i) % 10
        if d == 0:
            zero = bool(out)
            continue
        if zero:
            out += "零"
            zero = False
        out += CN_DIGIT[d] + CN_UNIT[i]
    return out or "零"


def num_cn(n: str) -> set[str]:
    """一个数字在中文里可能怎么写：60 → 六十；200 → 二百/两百；2013 → 二千零一十三/二零一三。"""
    forms = {n}
    if not n.isdigit() or len(n) > 8:
        return forms
    v = int(n)
    if v < 10:
        return forms          # 个位数不收"三/七"：正文里碰巧出现太容易，收了会漏判真缺失
    if v < 10000:
        zh = _cn_under_10000(v)
        forms.add(zh)
        if zh.startswith("二"):
            forms.add("两" + zh[1:])
        if zh.startswith("一十"):
            forms.add(zh[1:])
    forms.add("".join(CN_DIGIT[int(c)] for c in n))    # 逐位：二零一三
    return {f for f in forms if f}


def nums(text: str) -> set[str]:
    """数字集合，去掉尾部的逗号句点（'2013,' 与 '2013' 视为同一个）。"""
    return set(NUM.findall(text))


def _missing_numbers(src: str, dst: str) -> bool:
    # 先抵消阿拉伯数字，再逐个消耗完整中文数字，避免 12 匹配到 112 或一百一十二。
    def counts(text):
        return Counter(x.replace(",", "") for x in NUM.findall(text))

    # 提示词指定 1950s → 20 世纪 50 年代。整组抵扣，不能再用 20 或 50 抵其他数字。
    for year in re.findall(r"\b(\d{3}0)['’]?s\b", src, re.I):
        century = int(year[:2]) + 1
        pattern = rf"(?<![\d.]){century}\s*世纪\s*{year[2:]}\s*年代"
        dst = re.sub(pattern, f" {year} ", dst, count=1)
    missing = counts(src) - counts(dst)
    if not missing:
        return False
    chinese = Counter(CN_NUM.findall(dst.replace("〇", "零")))
    for number in missing.elements():
        for form in num_cn(number):
            if chinese[form]:
                chinese[form] -= 1
                break
        else:
            return True
    return False


def cjk_len(text: str) -> int:
    return len(CJK.findall(text))


def word_len(text: str) -> int:
    return len(WORD.findall(text))


def tokens(text: str) -> int:
    """长度单位：汉字按字算，西文按词算。只用 word_len 会把中文书量成"8 个词"。"""
    return cjk_len(text) + word_len(text)


def cjk_majority(text: str) -> bool:
    return cjk_len(text) > word_len(text)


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

    src_units = sum(tokens(p) for p in src_paras)
    src_zh = cjk_majority(" ".join(src_paras[:20]))
    out_units = cjk_len(out) if src_zh else cjk_len(out)
    ratio = out_units / max(src_units, 1)
    lo, hi = (0.5, 2.2) if src_zh else (0.9, 3.0)      # 中译中/中译外的合理区间不同
    if not lo <= ratio <= hi:
        errs.append(f"字数比 {ratio:.2f}")

    if re.search(r"([A-Za-z]{3,}\s+){8,}", out):
        errs.append("英文残留")
    if EDIT_MARK.search(out):
        errs.append("出现删改标记")

    num_blank = neg_miss = short = acronym_miss = quote_diff = 0
    for en, zh in zip(src_paras, ps):
        if _missing_numbers(en, zh):
            num_blank += 1
        # 只查"外文进来、中文出去"这一种方向；中文源稿的否定在两边都难对齐，宁可不查
        if not cjk_majority(en) and NEG_EN.search(en) and not (NEG_ZH.search(zh) or NEG_ALT_ZH.search(zh)):
            neg_miss += 1
        ew = tokens(en)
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

    if num_blank:
        errs.append(f"数字缺失或改写 {num_blank} 段")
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


def style_drift(src: str, out: str, max_drift_pt: float = 5.0, max_ratio: float = 1.15,
                min_sent: int = 20) -> dict:
    """句长分布漂移：译文的"长句占比"该跟原文接近，不是越短越好。

    为什么需要这个闸门：腔分把短句当优点，在非虚构里成立；
    但在文学文本里，"把长句劈成三句"就是在削平作者的呼吸。
    实测《黑暗的心》：原文 16% 长句，codex 译成 10%（劈句），
    而腔分把它评为四臂第一——只看腔分会系统性误判文学译稿。
    """
    en_s = [s for s in re.split(r"(?<=[.!?])\s+", src) if len(s.split()) > 2]
    zh_s = [s for s in re.split(r"(?<=[。！？])", out) if cjk_len(s) > 4]
    if len(en_s) < min_sent or len(zh_s) < min_sent:
        return {"ok": True, "reason": "样本不足"}
    en_long = sum(1 for s in en_s if len(s.split()) > 30) / len(en_s)
    zh_long = sum(1 for s in zh_s if cjk_len(s) > 40) / len(zh_s)
    drift = round((zh_long - en_long) * 100, 1)
    ratio = len(zh_s) / len(en_s)
    problems = []
    if abs(drift) > max_drift_pt:
        problems.append(f"长句占比漂移 {drift:+.1f} 点")
    if ratio > max_ratio:
        problems.append(f"句子数增加 {(ratio - 1) * 100:.0f}%（劈句）")
    return {"ok": not problems, "problems": problems, "src_long_pct": round(en_long * 100, 1),
            "out_long_pct": round(zh_long * 100, 1), "drift_pt": drift,
            "sent_ratio": round(ratio, 2)}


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
