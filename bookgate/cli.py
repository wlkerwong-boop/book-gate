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

from . import (audit, check, duel, engines, epub, extract, gates, pdfx, providers,
               report, selftest, translate, terms, voice, wizard)


def _engine(a):
    prov = getattr(a, "provider", None)
    if not prov:                                   # 没在命令行指定，就看 bookgate.json
        prov = providers.load_config(getattr(a, "root", ".") or ".").get("provider")
    if prov:
        r = providers.resolve(prov, getattr(a, "root", ".") or ".",
                              getattr(a, "model", None), getattr(a, "base_url", None),
                              getattr(a, "api_key_env", None))
        if r["kind"] == "cli":
            return engines.CLIEngine(r["cli"], r.get("model"), os.path.abspath(a.root or "."))
        local = any(h in r["base_url"] for h in ("127.0.0.1", "localhost"))
        if not r["api_key"] and not local:
            raise SystemExit(f"{prov} 需要环境变量 {r.get('key_env') or '对应 key'}。\n"
                             f"没有 key 的话可以本地跑：--provider ollama（需先装 Ollama 并 pull 模型）\n\n"
                             + providers.describe())
        return engines.APIEngine(r["base_url"], r["api_key"], r["model"])
    if a.engine == "api":
        base = a.base_url or os.environ.get("BOOKGATE_API_BASE", "https://api.openai.com/v1")
        env = a.api_key_env or "BOOKGATE_API_KEY"
        return engines.APIEngine(base, os.environ.get(env, ""), a.model or "gpt-4o-mini")
    # 没配 provider 就落到 CLI 默认引擎：这条会悄悄烧掉 codex 的额度，
    # 必须说出来（真实踩到：配置文件被清掉后 19 批全走 codex，十分钟白跑）
    if not os.path.exists(os.path.join(os.path.abspath(a.root or "."), "bookgate.json")):
        print("提示：没找到 bookgate.json，用默认 CLI 引擎 "
              f"{a.engine}。想换后端跑 `bookgate init --provider ...`（或加 --provider）。",
              flush=True)
    return engines.CLIEngine(a.engine, a.model, os.path.abspath(a.root or "."))


def cmd_extract(a):
    if a.file.lower().endswith(".pdf"):
        info = pdfx.extract_pdf(a.file, a.root, ocr=getattr(a, "ocr", False),
                                ocr_lang=getattr(a, "ocr_lang", "chi_sim+eng"),
                                ocr_dpi=getattr(a, "ocr_dpi", 220),
                                pages=getattr(a, "pages", "") or "")
        print(f'PDF → {info["chapters"]} 章 {info["chars"]} 字 '
              f'（{info["pages"]} 页，{info["engine"]}）→ {a.root}/src')
        return
    if a.file.lower().endswith((".txt", ".md")):
        info = extract.from_text(a.file, a.root)
        print(f'文本 → {info["chapters"]} 章 → {a.root}/src')
        return
    chapters = extract.load(a.file)
    info = extract.write_book(a.file, chapters, os.path.join(a.root, "src"))
    print(f'{info["chapters"]} 章 {info["words"]} 词 {info["paras"]} 段 → {a.root}/src')


def cmd_jobs(a):
    data = translate.build_jobs(a.root, a.max_words)
    print(f'{len(data["jobs"])} 批 {sum(j["words"] for j in data["jobs"])} 词 → {a.root}/jobs.json')


def cmd_translate(a):
    try:
        glossary = dict(x.split("=", 1) for x in (a.term or []))
        if getattr(a, "glossary_file", None):
            glossary.update(terms.load(a.glossary_file))
        eng = _engine(a)
        print(f"引擎：{eng.name}", flush=True)
        stats = translate.run(a.root, eng, concurrency=a.concurrency, glossary=glossary,
                              max_words=a.max_words, style_guard=a.style_guard,
                              only=set(a.only.split(",")) if a.only else None)
    except Exception as error:
        print(engines.error_hint(error), file=sys.stderr)
        raise SystemExit(1) from None
    print("STATS", stats)
    if stats.get("quota"):
        print(engines.QUOTA_HINT, file=sys.stderr)
        raise SystemExit(2)
    sys.exit(1 if stats["fail"] else 0)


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
    if stats["fail"]:
        raise SystemExit(1)


def cmd_voice(a):
    stats = voice.voice_pass(a.root, _engine(a), concurrency=a.concurrency)
    print(stats)
    if stats["fail"]:
        raise SystemExit(1)


def cmd_semantic(a):
    stats = voice.semantic_guard(a.root, _engine(a))
    print(stats)
    if stats["fail"]:
        raise SystemExit(1)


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
    try:
        chapters = epub.assemble(a.root, sub=a.sub)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(f'拼章 {len(chapters)} 章')
    info = epub.build(a.root, a.out, a.title, a.author, cover=a.cover)
    print(f'built {info["path"]}  {info["bytes"]}B  {info["chapters"]} 章  {info["cjk"]} 字  腔分 {info["score"]}')
    qa = epub.qa(a.out)
    print("qa:", qa)
    if not qa["ok"]:
        raise SystemExit(1)


def cmd_selftest(a):
    return selftest.run()


def cmd_wizard(a):                            # 兜底：走不到这里，main 已提前分发
    return wizard.main([])


def cmd_providers(a):
    print(providers.describe())


def cmd_init(a):
    cfg = {"provider": a.provider}
    if a.provider in providers.API_PRESETS:
        base, env, model, _ = providers.API_PRESETS[a.provider]
        cfg.update({"base_url": a.base_url or base, "model": a.model or model,
                    "api_key_env": a.api_key_env or env})
    else:
        cfg["model"] = a.model
    path = os.path.join(a.root or ".", "bookgate.json")
    json.dump(cfg, open(path, "w"), ensure_ascii=False, indent=1)
    print(f"写入 {path}")
    print(json.dumps(cfg, ensure_ascii=False, indent=1))
    if a.provider in providers.API_PRESETS and providers.API_PRESETS[a.provider][1]:
        print(f"\n下一步：export {providers.API_PRESETS[a.provider][1]}=你的key")


def cmd_check(a):
    """抽文体检：拿 PDF 和抽出来的 src 对账，看丢没丢字、有没有噪声。"""
    r = check.audit(a.pdf, a.root, a.truth, getattr(a, "pages", "") or "")
    for k in ("pages", "chapters", "chars", "coverage", "页码行", "目录点线",
              "Page N", "疑似页眉重复", "段数", "中位段长", "巨段(>3000字)",
              "碎段", "正文段", "无句末占比", "truth_containment"):
        if k in r:
            print(f"  {k}: {r[k]}")
    if r.get("worst_pages"):
        print("  最差的页(页号, 覆盖率):", r["worst_pages"][:6])
    print("  结论:", "PASS" if not r["problems"] else "FAIL " + "、".join(r["problems"]))
    if r["problems"]:
        raise SystemExit(1)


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
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["wizard"]:               # 向导自己解析参数，别让外层先挑刺
        return wizard.main(argv[1:])
    if argv and argv[0] in ("find", "notes", "mindmap"):
        return wizard.main(argv[1:], mode=argv[0])
    if argv[:1] == ["translate"] and any(
            arg == "--book" or arg.startswith("--book=") for arg in argv[1:]):
        return wizard.main(argv[1:])
    ap = argparse.ArgumentParser(prog="bookgate")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def engine_args(p):
        p.add_argument("--engine", default="codex", help="codex | agy | kimi | api")
        p.add_argument("--model", default=None)
        p.add_argument("--base-url", default=None, help="默认取 provider 预设")
        p.add_argument("--api-key-env", default=None, help="默认取 provider 预设")
        p.add_argument("--concurrency", type=int, default=3)
        p.add_argument("--provider", help="预设引擎：providers 命令可列出（openai/deepseek/kimi/ollama…）")

    p = sub.add_parser("extract"); p.add_argument("file"); p.add_argument("--root", required=True)
    p.add_argument("--ocr", action="store_true", help="扫描件：用 tesseract 逐页 OCR（慢，可缓存续跑）")
    p.add_argument("--ocr-lang", default="chi_sim+eng"); p.add_argument("--ocr-dpi", type=int, default=220)
    p.add_argument("--pages", default="", help="只处理某几页，如 1-30（先试质量）")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("jobs"); p.add_argument("--root", required=True)
    p.add_argument("--max-words", type=int, default=1800); p.set_defaults(func=cmd_jobs)

    p = sub.add_parser("translate", help="翻译工作区，或用 --book 上传电子书",
                       description="直接出书：bookgate translate --book 书.epub --provider ollama。"
                                   "上传选项见 bookgate wizard --help。已有工作区请使用 --root。")
    p.add_argument("--root", required=True)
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

    p = sub.add_parser("providers"); p.set_defaults(func=cmd_providers)
    p = sub.add_parser("init"); p.add_argument("--root", default=".")
    p.add_argument("--provider", required=True); p.add_argument("--model")
    p.add_argument("--base-url"); p.add_argument("--api-key-env")
    p.set_defaults(func=cmd_init)
    p = sub.add_parser("selftest", help="不联网自检：切批/闸门/出书是不是通的")
    p.set_defaults(func=cmd_selftest)
    sub.add_parser("find", help="找书或上传电子书到书架")
    sub.add_parser("notes", help="上传电子书，生成读书笔记与全书、逐章导图")
    sub.add_parser("mindmap", help="同 notes，共用一次阅读结果")
    p = sub.add_parser("wizard", help="中文向导：找书、翻译、读书笔记")
    p.set_defaults(func=cmd_wizard)
    p = sub.add_parser("check"); p.add_argument("pdf"); p.add_argument("--root", required=True)
    p.add_argument("--truth", help="原文纯文本（可选），用来算丢字率")
    p.add_argument("--pages", default="", help="只抽了某几页时，只比这几页，如 30-70")
    p.set_defaults(func=cmd_check)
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
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main() or 0)
