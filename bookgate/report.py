#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.report —— 一页质量报告：把闸门、风格、术语、腔分汇成一张给人看的表。

为什么要有：跑完之后散落着 out/、fail/、glossary.tsv、styce 结果，
人打开项目文件夹不知道该看哪儿。这张表回答三个问题：
哪几批要回头看、错在哪一类、这本书现在的整体水位。
"""
from __future__ import annotations

import json
import os

from . import gates, terms


def build(root: str, sub: str = "out_voice", limit: int = 12) -> dict:
    data = json.load(open(os.path.join(root, "jobs.json")))
    d = os.path.join(root, sub)
    rows, missing = [], []
    all_text, src_done = "", ""
    for j in data["jobs"]:
        p = os.path.join(d, j["id"] + ".md")
        if not os.path.exists(p):
            missing.append(j["id"])
            continue
        text = open(p).read()
        all_text += text
        src_done += " " + " ".join(j["paras"])          # 只跟已译批次比，否则句子数会被未译部分稀释
        errs = gates.check(j["paras"], text)
        rows.append({"id": j["id"], "paras": len(j["paras"]), "cjk": gates.cjk_len(text),
                     "errors": errs, "ok": not errs})

    drift = gates.style_drift(src_done, all_text) if all_text else {"ok": True, "problems": []}
    gl_path = os.path.join(root, "glossary.tsv")
    gl = terms.load(gl_path)
    latin_left = [{"en": k, "zh": v, "n": all_text.count(k)} for k, v in gl.items() if k in all_text]
    latin_left.sort(key=lambda r: -r["n"])
    sc = gates.score(all_text) if all_text else {"score": 0, "avg_sent_len": 0}

    bad = [r for r in rows if not r["ok"]]
    return {"batches": len(data["jobs"]), "done": len(rows), "missing": missing,
            "cjk": gates.cjk_len(all_text), "score": sc["score"],
            "avg_sent_len": sc["avg_sent_len"], "gate_bad": len(bad),
            "bad_batches": bad[:limit], "style": drift,
            "glossary": len(gl), "latin_left": latin_left[:limit]}


def to_markdown(r: dict, title: str = "译稿质量报告") -> str:
    st = r["style"]
    lines = [f"# {title}", "",
             f"- 批次：{r['done']}/{r['batches']} 完成" + (f"（未完成：{', '.join(r['missing'][:8])}）" if r["missing"] else ""),
             f"- 汉字：{r['cjk']:,}　腔分：{r['score']}　平均句长：{r['avg_sent_len']} 字",
             f"- 闸门：{'无译文可查' if not r['done'] else ('全部通过' if not r['gate_bad'] else str(r['gate_bad']) + ' 批有问题')}",
             f"- 风格：长句占比 {st.get('src_long_pct', '—')}% → {st.get('out_long_pct', '—')}%"
             f"（漂移 {st.get('drift_pt', 0):+.1f} 点，句子数 {st.get('sent_ratio', 1)}×）"
             + ("" if st.get("ok", True) else "　**⚠ " + "；".join(st.get("problems", [])) + "**"),
             f"- 词表：{r['glossary']} 条" + (f"，仍有 {len(r['latin_left'])} 条原形残留在正文"
                                          if r["latin_left"] else ""),
             ""]

    if not r["done"]:
        lines += ["## 要回看的批次", "", "还没有译文。先跑 `bookgate translate --root <项目>`。", ""]
    elif r["bad_batches"]:
        lines += ["## 要回看的批次", "", "| 批次 | 段数 | 汉字 | 问题 |", "|---|---|---|---|"]
        for b in r["bad_batches"]:
            lines.append(f"| {b['id']} | {b['paras']} | {b['cjk']} | {'；'.join(b['errors'])[:80]} |")
        lines.append("")
    else:
        lines += ["## 要回看的批次", "", "没有。闸门全过——注意这只证明「没丢东西」，不证明「译得好」。", ""]

    if r["latin_left"]:
        lines += ["## 术语残留（正文里还留着英文原形）", "", "| 原文 | 词表译名 | 残留次数 |", "|---|---|---|"]
        for x in r["latin_left"]:
            lines.append(f"| {x['en']} | {x['zh']} | {x['n']} |")
        lines += ["", "处理：按词表替换，或改词表后重译那几批。", ""]

    lines += ["## 这份报告不回答什么", "",
              "- 意思对不对：闸门只查「有没有丢数字/否定/专名/引语」，查不出「译反了但词都在」。",
              "- 文笔好不好：腔分把短句当优点，文学文本会误判，必须配合风格漂移一起看。",
              "- 最终仍需人抽查：随机抽 3–5 段对原文读一遍，这一步没有替代品。", ""]
    return "\n".join(lines)
