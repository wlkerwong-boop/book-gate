#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""和"裸提示词"的对照基准：同一模型、同一段原文，只换提示词。

对照组用的就是主流开源工具（bilingual_book_maker）的默认提示词——原文照抄：

    system: You are a professional book translator. Translate given paragraphs
            into {language} and be accurate, faithful, and fluent.
            Return translated {language} paragraphs only.
    user:   Translate the following paragraphs into {language}. Text:

这不是黑它：它的定位是"把书翻出来"，bookgate 的定位是"翻完能证明没翻错"。
基准要回答的问题是：**多花的这些规则和闸门，到底换来了什么。**

用法：
    python3 bench/compare_prompts.py --src English.txt --api-base ... --api-key-env ...
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import gates
from bookgate.engines import APIEngine
from bookgate.translate import DEFAULT_RULES

BASELINE_SYSTEM = ("You are a professional book translator. Translate given paragraphs into {lang} "
                   "and be accurate, faithful, and fluent. Return translated {lang} paragraphs only.")
BASELINE_USER = "Translate the following paragraphs into {lang}. Text:\n\n{text}"

JUDGE = """同一段原文有两个中文译本 A 和 B。

按顺序判断：
1. 准确（事实、数字、限定语、肯否、语气强度）——压倒一切
2. 中文（像不像中文作者写的，有没有翻译腔）
3. 得体（语气是否符合作者）

只输出 JSON：{{"winner":"A" 或 "B","why":"≤20字"}}

【原文】
{src}

【A】
{a}

【B】
{b}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="英文原文文件，段落之间空行")
    ap.add_argument("--api-base", default="https://api.deepseek.com/v1")
    ap.add_argument("--api-key-env", default="DEEPSEEK_API_KEY")
    ap.add_argument("--model", default="deepseek-chat")
    ap.add_argument("--judge-base", default=None)
    ap.add_argument("--judge-model", default=None)
    ap.add_argument("--judge-cli", default=None, help="用本机 CLI 当裁判（kimi / codex），避免同一模型自评")
    ap.add_argument("--rounds", type=int, default=3, help="抽几批做对照")
    a = ap.parse_args()

    key = os.environ.get(a.api_key_env, "")
    if not key:
        sys.exit(f"缺 {a.api_key_env}")
    eng = APIEngine(a.api_base, key, a.model)
    if a.judge_cli:
        from bookgate.engines import CLIEngine
        judge = CLIEngine(a.judge_cli, a.judge_model, "/tmp")
    else:
        judge = APIEngine(a.judge_base or a.api_base, key, a.judge_model or a.model)

    text = open(a.src).read()
    paras = gates.paragraphs(text)
    batches = [paras[i:i + 6] for i in range(0, min(len(paras), a.rounds * 6), 6)]

    rows = []
    wins = {"baseline": 0, "bookgate": 0}
    for bi, batch in enumerate(batches):
        body = "\n\n".join(batch)
        plain = eng.complete(BASELINE_SYSTEM.format(lang="Chinese") + "\n\n"
                             + BASELINE_USER.format(lang="Chinese", text=body))
        ours = eng.complete(DEFAULT_RULES.format(glossary="（无）")
                            + f"\n【本次任务】共 {len(batch)} 段，请输出 {len(batch)} 段中文。\n\n【原文】\n" + body)
        row = {"batch": bi, "paras": len(batch)}
        for name, out in (("baseline", plain), ("bookgate", ours)):
            row[name] = {"score": gates.score(out)["score"], "errs": gates.check(batch, out),
                         "chars": gates.cjk_len(out), "avg_sent": gates.score(out)["avg_sent_len"]}
        raw = judge.complete(JUDGE.format(src=body, a=plain, b=ours))
        m = re.search(r"\{.*\}", raw, re.S)
        winner = "baseline"
        if m:
            try:
                winner = "baseline" if str(json.loads(m.group(0)).get("winner")).upper() == "A" else "bookgate"
            except Exception:
                pass
        row["winner"] = winner
        wins[winner] += 1
        rows.append(row)
        print(f'批次 {bi}: 裸提示词 {row["baseline"]["score"]:.2f}分 / bookgate {row["bookgate"]["score"]:.2f}分 → {winner}')

    print("\n=== 汇总 ===")
    for k in ("baseline", "bookgate"):
        sc = [r[k]["score"] for r in rows]
        errs = sum(len(r[k]["errs"]) for r in rows)
        print(f'{k:9s} 平均腔分 {sum(sc) / len(sc):.2f}  闸门报错 {errs} 条')
    print("胜负:", wins)
    out = os.path.join(os.path.dirname(os.path.abspath(a.src)), "bench_result.json")
    json.dump(rows, open(out, "w"), ensure_ascii=False, indent=1)
    print("明细 →", out)


if __name__ == "__main__":
    main()
