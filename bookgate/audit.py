#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.audit —— 三家联合审校：证据包 → 三臂评审 → 合并 → 转成可执行替换。

为什么不是"让模型改稿"：整段重写会改长度、改信息、改语气，改完还得人再校。
改成"只挑错"，每条能核对、能追溯、能量化；再把 P0 落成唯一命中的字符串替换。
"""
from __future__ import annotations

import collections
import json
import os
import re

from pathlib import Path

from . import gates, voice
from .translate import batch_digest

ROLE_HEADER = """你是三个人，坐在一起审一部即将付印的中文译稿：

**甲：资深文学翻译家**（译过 20 部外文非虚构，最恨翻译腔，也最恨过度发挥）
**乙：外文译作的资深编辑**（在出版社做了 15 年引进书，专抓事实错误与术语前后不一）
**丙：资深出版商**（判断这本书在目标市场能不能卖、读者读不读得下去）

原书：{book_meta}
译稿：AI 全译，一条统一规则下完成，未经人校。

下面是 70 组「原文段 ↔ 中文译段」的对齐样例，外加全书统计与术语分布。

【审校铁律】
1. **只挑错，不改写**：不许整段重写、不许润色成你喜欢的风格。每条必须指出具体问题，并给出**最小改法**（改几个字能解决就只改那几个字）。
2. **不许凭空发挥**：凡涉及事实判断（误译、漏译、加译、数字、专名、术语），必须引用原文作依据。
3. **风格意见要有替代文本**：说"这句翻译腔"必须给出你自己的一句改法；给不出就别提。
4. **分级**：P0 硬伤（误译/漏译/加译/数字错/专名错/术语前后不一致/引语被改成转述）；P1 中文病（翻译腔、句子过长、成语堆砌、网络腔、语气走样）；P2 出版层（读者读不懂、章节衔接断、标题不吸引人、需要加注）。
5. 三个人各说各的，不许互相附和；有分歧就明写分歧。

【输出格式】只输出下面三张表，不要前言，不要总结段落。

### 甲·翻译家
| 编号 | 级别 | 问题（≤30字） | 依据/引文 | 最小改法 |
|---|---|---|---|---|

### 乙·编辑
| 编号 | 级别 | 问题（≤30字） | 依据/引文 | 最小改法 |
|---|---|---|---|---|

### 丙·出版商
| 编号 | 级别 | 问题（≤30字） | 依据/引文 | 最小改法 |
|---|---|---|---|---|

表格之后另起一行，用一句话写：**这本书现在这个水平，能不能直接付印？**

---
以下是证据包：
"""


def _pairs(root: str, sub: str):
    data = json.load(open(os.path.join(root, "jobs.json")))
    out = []
    for j in data["jobs"]:
        fp = os.path.join(root, sub, j["id"] + ".md")
        if not os.path.exists(fp):
            continue
        zh = gates.paragraphs(open(fp).read())
        for i, en in enumerate(j["paras"]):
            if i < len(zh):
                out.append((j["id"], i, en, zh[i]))
    return out


def _salience(p) -> int:
    en = p[2]
    s = 0
    if '"' in en or "“" in en:
        s += 2
    if re.search(r"\d", en):
        s += 2
    if gates.word_len(en) > 45:
        s += 2
    if re.search(r"(study|research|percent|%|scientist|experiment)", en, re.I):
        s += 1
    if gates.word_len(en) < 12:
        s += 1
    return s


def pack(root: str, sub: str = "out", n: int = 70, book_meta: str = "", terms: dict | None = None) -> str:
    ps = _pairs(root, sub)
    sel = sorted(ps, key=lambda p: -_salience(p))[:n]
    sel.sort(key=lambda p: (p[0], p[1]))
    full = "\n".join(p[3] for p in ps)
    term_dist = {t: {v: full.count(v) for v in vs.split("/")} for t, vs in (terms or {}).items()}
    lines = [ROLE_HEADER.format(book_meta=book_meta or "（未填写：作者《书名》，文体特征）"),
             f"## 全书统计\n\n- 对齐段数：{len(ps)}\n- 汉字数：{gates.cjk_len(full)}",
             "\n## 术语分布\n\n" + json.dumps(term_dist, ensure_ascii=False), "\n## 对齐样例\n"]
    for i, p in enumerate(sel, 1):
        lines.append(f"### S{i:02d}｜{p[0]} 第{p[1] + 1}段\n**EN**: {p[2]}\n\n**ZH**: {p[3]}\n")
    path = os.path.join(root, "audit_pack.md")
    open(path, "w").write("\n".join(lines))
    return path


ROLE_MAP = {"甲": "翻译家", "乙": "编辑", "丙": "出版商"}


def _parse(path: str):
    rows, role = [], None
    if not os.path.exists(path):
        return rows
    for line in open(path, errors="ignore"):
        s = line.strip()
        m = re.match(r"#{2,4}\s*([甲乙丙])[·\.、]", s)
        if m:
            role = ROLE_MAP.get(m.group(1), m.group(1))
            continue
        if not s.startswith("|") or set(s) <= set("|-: "):
            continue
        c = [x.strip() for x in s.strip("|").split("|")]
        if len(c) < 4 or c[0] in ("编号", ""):
            continue
        m2 = re.search(r"S(\d+)", c[0].upper().replace(" ", ""))
        rows.append({"id": "S%02d" % int(m2.group(1)) if m2 else c[0],
                     "level": (c[1][:2] or "").upper(), "role": role,
                     "issue": c[2], "evidence": c[3], "fix": c[4] if len(c) > 4 else ""})
    return rows


def merge(root: str, files: dict[str, str] | None = None) -> dict:
    files = files or {"codex": "audit_codex.md", "gemini": "audit_gemini.md", "kimi": "audit_kimi.md"}
    groups = {}
    for model, fn in files.items():
        for r in _parse(os.path.join(root, fn)):
            key = (r["id"], re.sub(r"[^一-龥A-Za-z0-9]", "", r["issue"])[:10])
            groups.setdefault(key, []).append(dict(r, model=model))
    merged = sorted(groups.values(), key=lambda g: (-len(g), g[0]["level"]))
    lines = ["# 三家审校合并\n", f"共 {len(merged)} 条独立意见\n",
             "| 段号 | 级别 | 问题 | 提出者 | 最小改法 |", "|---|---|---|---|---|"]
    for g in merged:
        r = g[0]
        who = "＋".join(sorted({f'{x["model"]}/{x["role"] or ""}' for x in g}))
        fixes = "；".join(dict.fromkeys(x["fix"] for x in g if x["fix"]))[:160]
        lines.append(f"| {r['id']} | {r['level']} | {r['issue'][:40]} | {who} | {fixes} |")
    cnt = collections.Counter(x["level"] for g in merged for x in g)
    lines.append(f"\n级别分布：{dict(cnt)}")
    open(os.path.join(root, "audit_merged.md"), "w").write("\n".join(lines))
    return {"merged": len(merged), "levels": dict(cnt)}


def fix_prompt(root: str, level: str = "P0") -> str:
    pack_path = os.path.join(root, "audit_pack.md")
    S, cur = {}, None
    for line in open(pack_path):
        m = re.match(r"### (S\d+)｜", line)
        if m:
            cur = m.group(1)
            S[cur] = ["", ""]
            continue
        if cur and line.startswith("**EN**:"):
            S[cur][0] = line[6:].strip()
        elif cur and line.startswith("**ZH**:"):
            S[cur][1] = line[6:].strip()
            cur = None
    blocks = []
    for l in open(os.path.join(root, "audit_merged.md")):
        if not (l.startswith("| S") and f"| {level} |" in l):
            continue
        c = [x.strip() for x in l.strip().strip("|").split("|")]
        p = S.get(c[0])
        if p:
            blocks.append(f"### {c[0]}｜{c[3]}\n问题：{c[2]}\nEN: {p[0]}\nZH: {p[1]}\n")
    prompt = f"""你是中文译稿的定稿编辑。下面 {len(blocks)} 条意见来自三个审校模型，它们只挑错没给可执行改法。把它们落成可直接执行的字符串替换。

【规则】
1. 只处理确有错误的；认为误报就跳过，不要凑数。
2. find 必须在 ZH 里逐字存在，≤40 字，不含换行。
3. replace 只改错处，不润色，不改信息量。
4. 一条意见最多 1 个替换对。
5. 只输出 JSON 数组，无解释、无代码块标记。

格式：[{{"sid":"S24","find":"…","replace":"…","why":"≤20字"}}]

{chr(10).join(blocks)}
"""
    open(os.path.join(root, "fix_prompt.txt"), "w").write(prompt)
    return prompt


def apply_fixes(root: str, fixes: list[dict], sub: str = "out_voice") -> dict:
    """唯一命中才落地：0 处或 ≥2 处一律弃用（宁可不改，也不改错地方）。"""
    d = os.path.join(root, sub)
    texts = {n: open(os.path.join(d, n)).read() for n in os.listdir(d) if n.endswith(".md")}
    before = texts.copy()
    ok, rejected = [], []
    changed = set()
    for it in fixes:
        find = it.get("find", "")
        if not find:
            continue
        # 前瞻也能数到重叠命中，例如「哈哈哈」里的两处「哈哈」。
        pattern = re.compile(f"(?={re.escape(find)})")
        counts = {n: sum(1 for _ in pattern.finditer(t)) for n, t in texts.items() if find in t}
        hits = sum(counts.values())
        if hits != 1:
            rejected.append({"sid": it.get("sid"), "find": find[:20], "hits": hits})
            continue
        name = next(iter(counts))
        texts[name] = texts[name].replace(find, it["replace"])
        changed.add(name)
        ok.append(it.get("sid"))
    for name in changed:
        target = Path(d) / name
        target.write_text(texts[name])
        # 明确指定的唯一替换可延续已确认稿的审校状态，不能借此放行未确认的改写。
        original = Path(root) / "out" / name
        if sub == "out_voice" and original.is_file():
            old = gates.paragraphs(original.read_text())
            if old and voice.confirmed(old, target, gates.paragraphs(before[name])):
                target.with_suffix(".semantic").write_text(batch_digest(old, gates.paragraphs(texts[name])))
    return {"applied": len(ok), "rejected": rejected}
