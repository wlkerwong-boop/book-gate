#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.translate —— 分批翻译 + 断点续跑 + 逐批过闸门。

设计要点（都是踩过坑才写进去的）：
- **一批一文件**：out/<id>.md 原文和译文摘要匹配且过闸门就跳过，崩了重跑不重译。
- **一臂一进程**：同一 id 永不被两个进程写（写 .raw 再 os.replace）。
- **撞额度立刻停**：检测到 limit / quota 就停止后续请求，别把额度烧在必败的请求上。
- **闸门不放行就不落盘**：失败批留 fail/<id>.txt 供人看，不污染 out/。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from . import gates
from .engines import QUOTA_ERROR, QUOTA_HINT, QuotaExceeded, error_hint


DEFAULT_RULES = """你是给中文出版社做非虚构翻译的中译者。

【硬规则】
1. 段落数与输入完全一致（N 段），顺序不变；只输出中文段落，段间空一行，不要编号、不要解释。
2. 事实、数字、人名、书名、研究结论不许改、不许删、不许补。直接引语保留引号。
3. 数字用阿拉伯数字；年代写「20 世纪 50 年代」。
4. 否定不得丢：not / never / no / nothing / without / hardly，中文必须有对应的否定词。
5. 引语标点：英文 "...", he said 译作「……。」他说，不要把英文逗号照搬。
6. 列表编号（1. 2. 3.）单独成段时原样保留。
7. 一段之内最多一个四字成语；禁用网络腔（咱们、大伙儿、实锤、拉满）。
8. 假定原作者是中国人：这句话她会怎么说？念出声不绊嘴才算过。
9. 不许露翻译痕迹：的的不休、被字句滥用、人们、……之一、关于……、当……的时候、进行、作出、加以。
10. 术语按词表，一次锁定，全篇不换。

【专名（实测最容易失分的一条）】
11. 人名、地名、学校名、机构名**一律音译**，不许留英文：Chappaqua→查帕夸，Scarsdale→斯卡斯代尔，
    Sidwell Friends→西德维尔友谊学校；有通行译名的用通行译名（Bard College→巴德学院）。
    只有缩写（NAEP、OECD）、法案编号、文献引注、书名原文可以留英文。
12. 英文缩写第一次出现写成「BC·克雷格（BC）」这种形式，之后直接用。

【引号与标点】
13. 引号统一用中文双引号“……”，不用「」，不用英文引号；引语里的句号照中文习惯放在引号内。
14. 分号、破折号用中文全角；英文的 em dash 译成破折号，不要留 "-"。

【常见硬译，见到了就换】
- intellectual（形容校园文化）→ 智识氛围／思想气息（不是“智性”）
- transmission of a message → 传递／传承（“这一传递”不能说）
- worksheet → 练习册（不是“练习纸”）
- 极简提示：宁可把一个抽象名词拆成动宾短语，也不要留一个“××性／××化”的空壳词。

【词表】
{glossary}
"""

# 文学批次的补丁：长句被劈成短句时带这段重译。
# 为什么单列：非虚构要短句，文学要节奏，同一套规则不能两头讨好。
STYLE_HINT = """
【这一批的额外要求】
这一批是文学文本。原文的长句（从句套从句、并列推进、长定语）必须译成一个长句，
不许拆成两三个短句。判断标准：译文的句子数量应与原文大致相当，多出 10% 以上就算劈句。
宁可句子长一点、拗一点，也不要把它改写成短句串联。
"""


def load_jobs(root: str) -> dict:
    path = os.path.join(root, "jobs.json")
    if not os.path.exists(path):
        raise SystemExit(f"没有 {path}。先切批：bookgate jobs --root {root}")
    return json.load(open(path))


def _read_source(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text()  # 兼容旧版按系统编码写入的工作区


def build_jobs(root: str, max_words: int = 1800) -> dict:
    """按词数切批，绝不切断段落。"""
    book = json.loads(_read_source(Path(root) / "book.json"))
    jobs = []
    for ch in book:
        text = _read_source(Path(root) / "src" / ch["file"])
        paras = gates.paragraphs(text)
        # 只移除抽取器明确添加的标题，旧数据缺少标记时保留首段。
        if ch.get("title_prefix") and paras and paras[0] == ch["title"].strip():
            paras = paras[1:]
        if not paras:
            raise ValueError(f"章节没有正文：{ch['file']}")
        cur, curw, part = [], 0, 0
        for p in paras:
            w = gates.tokens(p)
            if cur and curw + w > max_words:
                jobs.append({"id": f'{ch["i"]:02d}-{part:02d}', "file": ch["i"], "part": part,
                             "paras": cur, "words": curw})
                cur, curw, part = [], 0, part + 1
            cur.append(p)
            curw += w
        if cur:
            jobs.append({"id": f'{ch["i"]:02d}-{part:02d}', "file": ch["i"], "part": part,
                         "paras": cur, "words": curw})
    if not jobs:
        raise ValueError("没有可切批的章节")
    data = {"files": [c["file"] for c in book], "titles": {c["i"]: c["title"] for c in book}, "jobs": jobs}
    json.dump(data, open(os.path.join(root, "jobs.json"), "w"), ensure_ascii=False, indent=1)
    return data


def batch_digest(source: list[str], output: list[str]) -> str:
    payload = json.dumps([source, output], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def reusable(dst, job, glossary):
    if not os.path.isfile(dst):
        return False
    text = Path(dst).read_text()
    receipt = Path(dst + ".sha256")
    return (receipt.is_file()
            and receipt.read_text() == batch_digest(job["paras"], gates.paragraphs(text))
            and not gates.check(job["paras"], text, glossary))


def save_translation(dst, job, text):
    tmp = Path(dst + ".raw")
    tmp.write_text(text)
    os.replace(tmp, dst)
    tmp.write_text(batch_digest(job["paras"], gates.paragraphs(text)))
    os.replace(tmp, dst + ".sha256")


def prompt_for(job: dict, rules: str, glossary: str) -> str:
    n = len(job["paras"])
    body = "\n\n".join(job["paras"])
    return rules.format(glossary=glossary) + f"\n【本次任务】共 {n} 段，请输出 {n} 段中文。\n\n【原文】\n" + body


@dataclass
class BatchResult:
    status: str
    message: str = ""
    winner: str | None = None
    blocked: int = 0


def run_batches(jobs, concurrency, work, stats, verbose=True):
    """主线程逐批收结果。额度耗尽时停止新请求，未执行的批次也计入失败。"""
    if not jobs:
        raise SystemExit("没有可处理的批次")
    stopped = threading.Event()

    def process(job):
        if stopped.is_set():
            return BatchResult("fail", "额度不足，未执行")
        try:
            result = work(job)
        except QuotaExceeded:
            if "quota" not in stats:
                return BatchResult("fail", QUOTA_HINT)
            result = BatchResult("quota")
        except (Exception, SystemExit) as exc:
            return BatchResult("fail", error_hint(exc))
        if result.status == "quota":
            stopped.set()
        return result

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {pool.submit(process, job): job["id"] for job in jobs}
        for i, future in enumerate(as_completed(futures), 1):
            result = future.result()
            stats[result.status] += 1
            if result.winner is not None:
                wins = stats["wins"]
                wins[result.winner] = wins.get(result.winner, 0) + 1
            if result.blocked:
                stats["blocked"] += result.blocked
            if verbose:
                print(f"[{i}/{len(jobs)}] {futures[future]} {result.status} {result.message}", flush=True)
    return stats


def run(root: str, engine, concurrency: int = 3, rules: str = DEFAULT_RULES,
        glossary: dict | None = None, max_words: int = 1800, only: set[str] | None = None,
        verbose: bool = True, style_guard: bool = False) -> dict:
    gl_text = "\n".join(f"{k} {v}" for k, v in (glossary or {}).items()) or "（无）"
    outdir, faildir = os.path.join(root, "out"), os.path.join(root, "fail")
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(faildir, exist_ok=True)
    jobs = load_jobs(root)["jobs"]
    if only:
        jobs = [j for j in jobs if j["id"] in only]

    stats = {"ok": 0, "skip": 0, "fail": 0, "quota": 0}

    def work(job: dict) -> BatchResult:
        jid = job["id"]
        dst = os.path.join(outdir, jid + ".md")
        if reusable(dst, job, glossary):
            return BatchResult("skip")
        t0 = time.time()
        out = engine.complete(prompt_for(job, rules, gl_text))
        if not (out or "").strip():                    # CLI 偶发空输出（额度抖动/会话异常）：重试一次
            out = engine.complete(prompt_for(job, rules, gl_text))
        if QUOTA_ERROR.search(out or ""):
            return BatchResult("quota")
        errs = gates.check(job["paras"], out, glossary)
        src_text = "\n\n".join(job["paras"])
        if style_guard and not errs:
            drift = gates.style_drift(src_text, out, min_sent=8)
            if not drift["ok"]:                      # 长句被劈碎：带补丁重译一次，取漂移小的那版
                alt = engine.complete(prompt_for(job, STYLE_HINT + rules, gl_text))
                if QUOTA_ERROR.search(alt or ""):
                    return BatchResult("quota")
                if not gates.check(job["paras"], alt, glossary):
                    d2 = gates.style_drift(src_text, alt, min_sent=8)
                    if "drift_pt" in d2 and abs(d2["drift_pt"]) < abs(drift["drift_pt"]):
                        out, drift = alt, d2
                note = f" style{drift['drift_pt']:+.1f}"
            else:
                note = ""
        else:
            note = ""
        if any(e.startswith("段数") for e in errs):        # 模型并段/拆段，重试一次
            n = len(job["paras"])
            out = engine.complete(prompt_for(job, rules, gl_text)
                                  + f"\n\n【提醒】上次输出段数不对。必须 {n} 段，段与段之间空一行，不许合并、不许拆分。")
            if QUOTA_ERROR.search(out or ""):
                return BatchResult("quota")
            errs = gates.check(job["paras"], out, glossary)
        if errs:
            open(os.path.join(faildir, f"{jid}.txt"), "w").write(out or "")
            return BatchResult("fail", ";".join(errs[:3]))
        save_translation(dst, job, out)
        return BatchResult("ok", f"{int(time.time() - t0)}s {gates.cjk_len(out)}c{note}")

    return run_batches(jobs, concurrency, work, stats, verbose)
