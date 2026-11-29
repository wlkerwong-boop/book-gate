#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate 命令行。

    bookgate extract  book.epub --root mybook
    bookgate jobs     --root mybook --max-words 1800
    bookgate translate --root mybook --engine codex --model gpt-x
    bookgate voice    --root mybook
    bookgate semantic --root mybook --engine api --base-url ... --api-key-env ...
    bookgate normalize --root mybook --terms 伪食=便便食品 --terms 便品=便便食品
    bookgate audit pack|merge|fix --root mybook
    bookgate build    --root mybook --out 中文版.epub --title 书名 --author 作者 --cover cover.jpg
    bookgate qa       中文版.epub
    bookgate score    --root mybook
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import audit, duel, engines, epub, extract, gates, report, translate, voice, terms


def _engine(a):
    if a.engine == "api":
        return engines.APIEngine(a.base_url, os.environ.get(a.api_key_env, ""), a.model or "gpt-4o-mini")
    return engines.CLIEngine(a.engine, a.model, os.path.abspath(a.root or "."))


def cmd_extract(a):
    chapters = extract.load(a.file)
    info = extract.write_book(a.file, chapters, os.path.join(a.root, "src"))
    print(f'{info["chapters"]} 章 {info["words"]} 词 {info["paras"]} 段 → {a.root}/src')


def cmd_jobs(a):
    data = translate.build_jobs(a.root, a.max_words)
    print(f'{len(data["jobs"])} 批 {sum(j["words"] for j in data["jobs"])} 词 → {a.root}/jobs.json')


def cmd_translate(a):
    glossary = dict(x.split("=", 1) for x in (a.term or []))
    if getattr(a, "glossary_file", None):
        glossary.update(terms.load(a.glossary_file))
    stats = translate.run(a.root, _engine(a), concurrency=a.concurrency, glossary=glossary,
                          max_words=a.max_words, style_guard=a.style_guard,
                          only=set(a.only.split(",")) if a.only else None)
    print("STATS", stats)
    sys.exit(2 if stats.get("quota") else 0)


def _parse_engine_spec(spec: str, workdir: str):
    kind, _, model = spec.partition(":")
    if kind == "api":
        base, _, mdl = model.partition("@")
        return engines.APIEngine(os.environ.get("BOOKGATE_API_BASE", "https://api.openai.com/v1"),
                                 os.environ.get("BOOKGATE_API_KEY", ""), mdl or "gpt-4o-mini")
    return engines.CLIEngine(kind, model or None, workdir)


def cmd_duel(a):
    workdir = os.path.abspath(a.root)
    specs = [s.strip() for s in a.engines.split(",") if s.strip()]
    if len(specs) < 2:
        sys.exit("duel 至少要两个引擎：--engines codex:model,agy:model")
    engines_list = [_parse_engine_spec(s, workdir) for s in specs]
    judge = None
    if a.judge:
        judge = _parse_engine_spec(a.judge, workdir)
    glossary = dict(x.split("=", 1) for x in (a.term or []))
    stats = duel.run(a.root, engines_list, judge=judge, concurrency=a.concurrency,
                     glossary=glossary, only=set(a.only.split(",")) if a.only else None)
    print("STATS", json.dumps(stats, ensure_ascii=False))


def cmd_voice(a):
    print(voice.voice_pass(a.root, _engine(a), concurrency=a.concurrency))


def cmd_semantic(a):
    print(voice.semantic_guard(a.root, _engine(a)))


def cmd_normalize(a):
    terms = dict(x.split("=", 1) for x in (a.terms or []))
    print(voice.normalize(a.root, terms, sub=a.sub))


def cmd_audit(a):
    if a.action == "pack":
        terms = dict(x.split("=", 1) for x in (a.terms or []))
        print(audit.pack(a.root, a.sub, book_meta=a.book_meta, terms=terms))
    elif a.action == "merge":
        print(audit.merge(a.root))
    else:
        audit.fix_prompt(a.root)
        print(f"{a.root}/fix_prompt.txt")


def cmd_fix(a):
    fixes = json.load(open(a.file))
    if isinstance(fixes, dict):
        fixes = fixes.get("fixes", [])
    print(audit.apply_fixes(a.root, fixes, sub=a.sub))


def cmd_build(a):
    chapters = epub.assemble(a.root, sub=a.sub)
    print(f'拼章 {len(chapters)} 章')
    info = epub.build(a.root, a.out, a.title, a.author, cover=a.cover)
    print(f'built {info["path"]}  {info["bytes"]}B  {info["chapters"]} 章  {info["cjk"]} 字  腔分 {info["score"]}')
    print("qa:", epub.qa(a.out))


def cmd_report(a):
    r = report.build(a.root, a.sub)
    md = report.to_markdown(r)
    out = a.out or os.path.join(a.root, "report.md")
    open(out, "w").write(md)
    print(md[:2000])
    print("\n→", out)


def cmd_terms(a):
    data = json.load(open(os.path.join(a.root, "jobs.json")))
    paras = [p for j in data["jobs"] for p in j["paras"]]
    rows = terms.candidates(paras, a.min_count, a.top)
    print(f"候选 {len(rows)} 个（出现 ≥{a.min_count} 次）", flush=True)
    if a.suggest:
        rows = terms.suggest(_engine(a), rows)
        print(f"定名 {len(rows)} 条")
    path = terms.write(a.root, rows)
    for r in rows[:a.show]:
        print(f"  {r['en']}\t{r.get('zh', '')}\t{r.get('type', '')}\t{r.get('count', '')}")
    print("→", path)


def cmd_style(a):
    """全书风格漂移：长句占比、句子数膨胀。文学译稿必查，否则会把劈碎长句的版本当好评。"""
    data = json.load(open(os.path.join(a.root, "jobs.json")))
    src = " ".join(" ".join(j["paras"]) for j in data["jobs"])
    d = os.path.join(a.root, a.sub)
    text = "".join(open(os.path.join(d, f)).read()
                   for f in sorted(os.listdir(d)) if f.endswith(".md"))
    r = gates.style_drift(src, text, a.max_drift, a.max_ratio)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    sys.exit(0 if r["ok"] else 1)


def cmd_qa(a):
    result = epub.qa(a.file)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    sys.exit(0 if result["ok"] else 1)


def cmd_score(a):
    sub = a.sub
    d = os.path.join(a.root, sub)
    total_text = "".join(open(os.path.join(d, n)).read() for n in sorted(os.listdir(d)) if n.endswith(".md"))
    print(json.dumps(gates.score(total_text), ensure_ascii=False, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bookgate")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def engine_args(p):
        p.add_argument("--engine", default="codex", help="codex | agy | kimi | api")
        p.add_argument("--model", default=None)
        p.add_argument("--base-url", default="https://api.openai.com/v1")
        p.add_argument("--api-key-env", default="OPENAI_API_KEY")
        p.add_argument("--concurrency", type=int, default=3)

    p = sub.add_parser("extract"); p.add_argument("file"); p.add_argument("--root", required=True)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("jobs"); p.add_argument("--root", required=True)
    p.add_argument("--max-words", type=int, default=1800); p.set_defaults(func=cmd_jobs)

    p = sub.add_parser("translate"); p.add_argument("--root", required=True)
    engine_args(p); p.add_argument("--term", action="append"); p.add_argument("--only")
    p.add_argument("--style-guard", action="store_true",
                   help="文学文本用：长句被劈碎时带补丁重译一次")
    p.add_argument("--glossary-file", help="terms 生成的 glossary.tsv")
    p.add_argument("--max-words", type=int, default=1800); p.set_defaults(func=cmd_translate)

    p = sub.add_parser("duel"); p.add_argument("--root", required=True)
    p.add_argument("--engines", required=True, help="codex:model,agy:model[,kimi]")
    p.add_argument("--judge", default=None, help="裁判引擎，形如 api:deepseek/base@model 或 codex:model")
    p.add_argument("--term", action="append"); p.add_argument("--only")
    p.add_argument("--concurrency", type=int, default=2); p.set_defaults(func=cmd_duel)

    p = sub.add_parser("voice"); p.add_argument("--root", required=True)
    engine_args(p); p.set_defaults(func=cmd_voice)

    p = sub.add_parser("semantic"); p.add_argument("--root", required=True)
    engine_args(p); p.set_defaults(func=cmd_semantic)

    p = sub.add_parser("normalize"); p.add_argument("--root", required=True)
    p.add_argument("--terms", action="append"); p.add_argument("--sub", default="out_voice")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("audit"); p.add_argument("action", choices=["pack", "merge", "fix"])
    p.add_argument("--root", required=True); p.add_argument("--sub", default="out_voice")
    p.add_argument("--book-meta", default=""); p.add_argument("--terms", action="append")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("fix"); p.add_argument("--root", required=True); p.add_argument("--file", required=True)
    p.add_argument("--sub", default="out_voice"); p.set_defaults(func=cmd_fix)

    p = sub.add_parser("build"); p.add_argument("--root", required=True); p.add_argument("--out", required=True)
    p.add_argument("--title", required=True); p.add_argument("--author", required=True)
    p.add_argument("--cover", default=None); p.add_argument("--sub", default="out_voice")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("report"); p.add_argument("--root", required=True)
    p.add_argument("--sub", default="out_voice"); p.add_argument("--out")
    p.set_defaults(func=cmd_report)
    p = sub.add_parser("terms"); p.add_argument("--root", required=True)
    engine_args(p); p.add_argument("--min-count", type=int, default=3)
    p.add_argument("--top", type=int, default=80); p.add_argument("--show", type=int, default=15)
    p.add_argument("--suggest", action="store_true", help="让模型定中文译名（不带就只出候选）")
    p.set_defaults(func=cmd_terms)
    p = sub.add_parser("style"); p.add_argument("--root", required=True)
    p.add_argument("--sub", default="out_voice"); p.add_argument("--max-drift", type=float, default=5.0)
    p.add_argument("--max-ratio", type=float, default=1.15); p.set_defaults(func=cmd_style)
    p = sub.add_parser("qa"); p.add_argument("file"); p.set_defaults(func=cmd_qa)
    p = sub.add_parser("score"); p.add_argument("--root", required=True)
    p.add_argument("--sub", default="out_voice"); p.set_defaults(func=cmd_score)

    a = ap.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
