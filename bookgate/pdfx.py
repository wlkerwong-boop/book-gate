#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.pdfx —— PDF 取文：把一本 PDF 变成"章 + 干净段落"。

PDF 没有段落，只有一行行字。直接按行翻译会得到满地断句；只按块又常把整页并成
一个"巨段"。所以这里按行重建段落：

1. 连字（ﬁ ﬂ ﬃ）、软连字符、零宽字符、造字残留 \\x01 先归一
2. 行尾断词接回（transla-/tion）；**复合词保留连字符**（left-to-/right）——
   靠系统词典判断：前后两截都是词就留连字符，否则当拆词
3. 页眉页脚按"跨页重复 + 位于页边"删；页码按形状删；目录页整页丢
4. 按行距（>1.6×中位）与首行缩进重切段落——块被并成上千字的巨段时这是唯一出路
5. 脚注按字号（正文 −13%）+ 落在页下半 → 挪到章末，免得插进正文中间毁语义
6. 双栏按 x 坐标先分栏再排序（按内容流顺序会左右交错）
7. 分章：书签目录 → 字号；第一个标题之前的封面/摘要/前言不许丢
8. 加密 PDF、扫描件都给明确处置方式，不静默产出空文
"""
from __future__ import annotations

import json
import os
import re
import subprocess

CJK = re.compile(r"[\u4e00-\u9fa5]")
ROMAN = re.compile(r"^[ivxlcdm]{1,7}$", re.I)
PAGENO = re.compile(r"^[-–—\s]*\d{1,4}[-–—\s]*$")
LEADER = re.compile(r"\.{4,}\s*\d+\s*$")           # 目录点引导线：标题……282
LEADER_ANY = re.compile(r"\.{4,}")                  # 任何 4 个以上的点：目录引导线，
#                                                      正文里不会出现（省略号是 … 或 ...）
PAGE_MARK = re.compile(r"^(page|p\.)\s*\d+$", re.I)
HEADER_ZONE = 70                                   # 页面上下的页眉页脚区（pt）

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u2011": "-"}
JUNK = {"\u00ad": "", "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "",
        "\x01": "·", "\u00a0": " "}

_WORDS: set[str] | None = None


# ---------------------------------------------------------------- 基础工具

def _need_fitz():
    try:
        import fitz
        return fitz
    except ImportError:
        return None


def _dict_words() -> set[str]:
    """系统词典（/usr/share/dict/words）。没有就返回空集。"""
    global _WORDS
    if _WORDS is None:
        _WORDS = set()
        for p in ("/usr/share/dict/words", "/usr/share/dict/american-english"):
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8", errors="ignore") as f:
                        _WORDS = {w.strip().lower() for w in f if 1 < len(w.strip()) < 30}
                except OSError:
                    _WORDS = set()
                break
    return _WORDS


def norm(text: str) -> str:
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    for k, v in JUNK.items():
        text = text.replace(k, v)
    return re.sub(r"[ \t]+", " ", text).strip()


def _join(prev: str, nxt: str) -> str:
    """接两行：中文不加空格；行尾连字符按词典判断是拆词还是复合词。"""
    a, b = prev.rstrip(), nxt.lstrip()
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-"):
        dic = _dict_words()
        frag = re.split(r"[\s\-]", a[:-1])[-1] if a[:-1].strip() else ""
        head = re.match(r"[A-Za-z]+", b)
        if frag and head:
            joined = (frag + head.group(0)).lower()
            if not dic:
                # 无词典时仅保留明确的复合词和多段连接词，避免拆开 wellness 等。
                compound = f"{frag}-{head.group(0)}".lower()
                if compound in {"well-known", "well-being", "self-esteem", "self-aware"}:
                    return a + b
                if re.search(r"-(to|of|in|and|by|on)-$", a, re.I):
                    return a + b
                return a[:-1] + b
            # 接上后是真词 → 是排版拆词（transla-/tion）；
            # 接上不是词、带连字符才是（left-to-/right、well-/known）
            if joined in dic:
                return a[:-1] + b
            if f"{frag.lower()}-{head.group(0).lower()}" in dic:
                return a + b
            if frag.lower() in dic and head.group(0).lower() in dic:
                return a + b        # 两截都是词 → 复合词（well-/known）
        return a[:-1] + b
    if CJK.match(a[-1]) and CJK.match(b[0]):
        return a + b
    return a + " " + b


def _join_lines(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        ln = norm(ln)
        if ln:
            out = _join(out, ln) if out else ln
    return out


# ---------------------------------------------------------------- 取行与段落

def _page_lines(page) -> list[dict]:
    """一页拆成行（带字号、坐标、页面尺寸），后续判断都基于行。"""
    out = []
    w, h = page.rect.width, page.rect.height
    for blk in page.get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = norm("".join(s["text"] for s in spans))
            if not text:
                continue
            sizes = [s["size"] for s in spans]
            out.append({
                "text": text,
                "x0": min(s["bbox"][0] for s in spans),
                "x1": max(s["bbox"][2] for s in spans),
                "y0": min(s["bbox"][1] for s in spans),
                "y1": max(s["bbox"][3] for s in spans),
                "size": max(set(sizes), key=sizes.count),
                "w": w, "h": h,
                "bold": any("bold" in s.get("font", "").lower() for s in spans),
            })
    return out


def _body_size(lines: list[dict]) -> float:
    """正文字号：按字符数加权取众数，比按行数取众数更抗小标题干扰。"""
    weight: dict[float, int] = {}
    for ln in lines:
        s = round(ln["size"], 1)
        weight[s] = weight.get(s, 0) + len(ln["text"])
    return max(weight, key=weight.get) if weight else 0.0


def _columns(lines: list[dict]) -> list[list[dict]]:
    """按 x 坐标分 1–2 栏并按(y,x)排序。双栏书里左右交错是最难发现的错。"""
    if not lines:
        return []
    w = lines[0]["w"]
    mid = w / 2
    left = [ln for ln in lines if ln["x0"] < mid - 8]
    right = [ln for ln in lines if ln["x0"] >= mid - 8]
    r_chars = sum(len(x["text"]) for x in right)
    all_chars = sum(len(x["text"]) for x in lines)
    if len(right) >= 3 and r_chars / max(all_chars, 1) >= 0.25:
        return [sorted(left, key=lambda x: (x["y0"], x["x0"])),
                sorted(right, key=lambda x: (x["y0"], x["x0"]))]
    return [sorted(lines, key=lambda x: (x["y0"], x["x0"]))]


def _paragraphs(lines: list[dict], body: float, pos: bool = False) -> list:
    """按行距与缩进切段。学术/双栏排版里一块就是一整页，必须重切。"""
    if not lines:
        return []
    gaps = [lines[i]["y0"] - lines[i - 1]["y1"] for i in range(1, len(lines))]
    gaps = sorted(g for g in gaps if g > -2)
    median = gaps[len(gaps) // 2] if gaps else body * 0.3
    limit = max(median * 1.6, body * 0.9)

    # 左边界取"最常见的 x0"（= 版面左缘）。拿上一行 x0 当基准会把
    # 首行缩进的段落整段拆成一行一段——实测 610 段、中位段长 16 字就是这么来的。
    from collections import Counter
    xs = Counter(round(ln["x0"]) for ln in lines)
    margin = xs.most_common(1)[0][0] if xs else 0

    paras, cur, prev, top = [], "", None, 0.0
    for ln in lines:
        text = ln["text"].strip()
        if not text:
            continue
        if not cur:
            cur, prev, top = text, ln, ln["y0"]
            continue
        gap = ln["y0"] - prev["y1"]
        new_indent = ln["x0"] > margin + body * 0.8
        size_jump = ln["size"] > prev["size"] * 1.15        # 只有变大才算标题
        if gap > limit or new_indent or size_jump:
            paras.append((cur, top) if pos else cur)
            cur, top = text, ln["y0"]
        else:
            cur = _join(cur, text)
        prev = ln
    if cur:
        paras.append((cur, top) if pos else cur)
    paras = [p for p in paras if (p[0] if pos else p).strip()]
    return _split_huge(_merge_bare_numbers(paras, pos), pos)


def _merge_bare_numbers(paras: list, pos: bool) -> list:
    """单独一个 "2" 后面跟着标题 → "2 标题"。章节号不是页码，别当噪声删。"""
    out: list = []
    i = 0
    while i < len(paras):
        text = paras[i][0] if pos else paras[i]
        nxt = (paras[i + 1][0] if pos else paras[i + 1]) if i + 1 < len(paras) else ""
        if re.fullmatch(r"\d{1,2}", text.strip()) and 2 < len(nxt) < 90 and not END_OK.search(nxt):
            merged = f"{text.strip()} {nxt.strip()}"
            out.append((merged, paras[i][1]) if pos else merged)
            i += 2
        else:
            out.append(paras[i])
            i += 1
    return out


def _split_huge(paras: list, pos: bool, limit: int = 2500) -> list:
    """超长段切开（按句号）。3000 字一段进模型，中间必被截断或丢句。"""
    out: list = []
    for item in paras:
        text = item[0] if pos else item
        if len(text) <= limit:
            out.append(item)
            continue
        buf = ""
        for sent in re.split(r"(?<=[。！？.!?])", text):
            if len(buf) + len(sent) > limit and buf:
                out.append((buf, item[1]) if pos else buf)
                buf = sent
            else:
                buf += sent
        if buf:
            out.append((buf, item[1]) if pos else buf)
    return out


def _page_tables(lines: list[dict], body: float) -> tuple[list[dict], list[dict]]:
    """按"同一水平线上的多段短文字"识别表格行，整段摘出来。

    为什么不用 find_tables：它在这种无框线学术表格上只认出一半，剩下的一半会被
    拆成几十个"段"——实测一篇 16 页论文里 500 多个碎片，段落中位数掉到 6 个字。
    同一 y 上并排 ≥3 段且都很短，就是表格行；连续的行合成一个块，行内用 " | " 连。
    """
    rows: dict[int, list[dict]] = {}
    for ln in lines:
        rows.setdefault(int(round(ln["y0"] / 3.0)), []).append(ln)

    table_rows, used = [], set()
    for key in sorted(rows):
        cells = sorted(rows[key], key=lambda x: x["x0"])
        if len(cells) >= 3 and all(len(c["text"]) <= 32 for c in cells):
            table_rows.append((cells[0]["y0"], cells))
            used.update(id(c) for c in cells)

    blocks, run = [], []
    for y0, cells in table_rows:
        if run and y0 - run[-1][0] > max(14.0, body * 1.6):
            if len(run) >= 2:
                blocks.append(run)
            run = []
        run.append((y0, cells))
    if len(run) >= 2:
        blocks.append(run)

    tables = [{"x0": min(cells[0]["x0"] for _, cells in b), "y0": b[0][0],
               "text": "\n".join(" | ".join(c["text"] for c in cells) for _, cells in b)}
              for b in blocks]
    in_table = {id(c) for b in blocks for _, cells in b for c in cells}
    return tables, [ln for ln in lines if id(ln) not in in_table]


def _split_footnotes(lines: list[dict], body: float):
    """字号比正文小 13% 且落在页下半 → 脚注。留在原位会插进正文毁语义。"""
    notes, keep = [], []
    for ln in lines:
        small = body and ln["size"] <= body * 0.87
        low = ln["y0"] > ln["h"] * 0.55
        numbered = bool(re.match(r"^[\[(]?\d{1,3}[)\].]?\s", ln["text"]))
        if small and low and (numbered or ln["text"].startswith(("注", "*", "†"))):
            notes.append(ln)
        else:
            keep.append(ln)
    return keep, notes


def _partition_notes(notes, leading, current):
    """只移动在前章续文中有唯一归属的脚注，歧义标记沿用原页归属。"""
    previous, remaining = [], []
    before, after = "\n".join(leading), "\n".join(current)
    for note in notes:
        marker = re.match(r"^(?:注\s*)?[\[(]?(\d{1,3}|[*†]+)", note["text"])
        if not marker:
            remaining.append(note)
            continue
        label = marker.group(1)
        if label.isdigit():
            superscript = label.translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
            pattern = rf"\[{label}\]|\({label}\)|注{label}(?!\d)|(?<![⁰¹²³⁴⁵⁶⁷⁸⁹]){superscript}(?![⁰¹²³⁴⁵⁶⁷⁸⁹])"
        else:
            pattern = rf"(?<![*†]){re.escape(label)}(?![*†])"
        if re.search(pattern, before) and not re.search(pattern, after):
            previous.append(note)
        else:
            remaining.append(note)
    return previous, remaining


def _drop_noise(pages: list[list[dict]]) -> list[list[dict]]:
    """删页眉页脚、页码、目录点线；目录页整页丢。"""
    from collections import Counter
    counter = Counter()
    for lines in pages:
        for ln in lines:
            t = ln["text"].strip()
            if _is_edge(ln) and len(t) <= 80:
                counter[t] += 1
    running = {t for t, c in counter.items() if c >= max(2, len(pages) * 0.25)}
    # 目录页：没有点引导线、但整页都是"标题+页码"的行（实测中文书目录就是这样）
    tocish = set()
    for idx, lines in enumerate(pages):
        if not lines:
            continue
        # 只认结构信号：整页都是"标题 + 页码"的行。别认"目录/Contents"这类字样——
        # 页眉里就印着 Table of Contents 的书，会把 433/440 页全当目录丢掉（实测踩过）
        ends_num = sum(1 for ln in lines if re.search(r"\d{1,4}\s*$", ln["text"]))
        if len(lines) >= 8 and ends_num >= len(lines) * 0.5:
            tocish.add(idx)

    out = []
    for idx, lines in enumerate(pages):
        if idx in tocish or sum(1 for ln in lines if LEADER_ANY.search(ln["text"])) >= 4:
            out.append([])                                  # 目录页
            continue
        keep = []
        for ln in lines:
            t = ln["text"].strip()
            # 反复出现的极短行（书名、章名、单字页眉）不管位置一律删：
            # 实测中文书页眉是"河""山"两个单字，位置在 15% 边线附近，靠页边判断漏掉 59 处
            if t in running and len(t) <= 12:
                continue
            if _is_edge(ln) and (t in running or PAGENO.match(t)
                                 or ROMAN.match(t) or PAGE_MARK.match(t)):
                continue
            if PAGE_MARK.match(t) or (LEADER_ANY.search(t) and len(t) < 200):
                continue
            keep.append(ln)
        out.append(keep)
    return out


def _is_edge(ln: dict) -> bool:
    """页边：上下各 15%（不小于 70pt）。固定 70pt 会漏掉 708pt 高页面上 68pt 的书名，
    实测一本中文书因此留下 64 处"河山"页眉。"""
    zone = max(HEADER_ZONE, ln["h"] * 0.15)
    return ln["y0"] < zone or ln["y1"] > ln["h"] - zone


# ---------------------------------------------------------------- 分章

END_OK = re.compile(r"[。！？…”』」.!?;:;\"'）)]\s*$")


def _stitch(per_page_paras: list[list[str]], starts: set[int]) -> None:
    """页边界会把一句话切成两段：上一页末段没句末标点、下一页首段接着写，就接回去。

    实测一本中文书 47% 的段落不以句号结尾，一半是这种页断裂缝——不缝，
    译出来每页开头都是半句话。
    """
    prev = None
    for pi, paras in enumerate(per_page_paras):
        if pi in starts:
            prev = None
        if not paras:
            continue
        if prev is not None and prev:
            last, first = prev[-1], paras[0]
            # 正文行已并为段落，表格保留行间换行。表格两端都不能拼接正文。
            if "\n" in last or "\n" in first:
                prev = paras
                continue
            if re.fullmatch(r"\d{1,2}", last.strip()) and 2 < len(first) < 90:
                prev[-1] = f"{last.strip()} {first.strip()}"        # "2" + "Related Work"
                paras.pop(0)
            elif (not END_OK.search(last) and len(first) > 15
                  and re.match(r"[a-z\u4e00-\u9fa5]", first)):
                prev[-1] = _join(last, first)
                paras.pop(0)
        if paras:
            prev = paras


def _heads_from_toc(doc, npages: int, lo: int = 0):
    """书签页码是绝对页号；--pages 截取后要减掉起点，否则章边界全错位。"""
    toc = doc.get_toc(simple=False) or []
    if len(toc) < 2:
        return [], {}
    out = []
    offsets = {}
    for t in toc:
        pi = t[2] - 1
        if lo <= pi < lo + npages:
            out.append((pi - lo, t[1].strip()))
            target = t[3].get("to")
            if pi == lo:
                offsets.setdefault(0, (0, 0, t[1].strip()))
            elif hasattr(target, "y"):
                point = target * doc[pi].derotation_matrix
                offsets.setdefault(pi - lo, (point.x, point.y, t[1].strip()))
    return out, offsets


def _heads_from_size(pages: list[list[dict]], body: float) -> list[tuple[int, str]]:
    heads = []
    for pi, lines in enumerate(pages):
        for ln in lines:
            t = ln["text"].strip()
            if (body and ln["size"] >= body * 1.18 and 2 < len(t) <= 80
                    and not t.endswith((".", ",", "。", "，", "、", "；", ":", "?", "!"))):
                heads.append((pi, t))
                break                                       # 每页只取一个标题
    return heads


def _chapters(heads: list[tuple[int, str]], npages: int,
              paragraphs: list[list[str]]) -> list[tuple[str, int, int]]:
    if not heads:
        heads = [(0, "正文")]
    heads = sorted(heads, key=lambda x: x[0])
    if heads[0][0] > 0:
        heads.insert(0, (0, "前置"))          # 第一个标题之前的封面/摘要/前言不能丢
    chapters = []
    for i, (start, title) in enumerate(heads):
        end = heads[i + 1][0] - 1 if i + 1 < len(heads) else npages - 1
        chapters.append((title, start, max(start, end)))

    if len(chapters) > 8:                     # 碎章合并（章数多时才做）
        sizes = [sum(map(len, page)) for page in paragraphs]
        merged: list[list] = []
        for title, s, e in chapters:
            size = sum(sizes[s:e + 1])
            prev = sum(sizes[merged[-1][1]:merged[-1][2] + 1]) if merged else 0
            if merged and (size < 1200 or prev < 1200):
                merged[-1][2] = e
            else:
                merged.append([title, s, e])
        chapters = [(t, s, e) for t, s, e in merged]

    if len(chapters) > max(40, npages // 4):  # 章数离谱 → 按页均分
        per = max(8, npages // 40)
        chapters = [(f"第 {k // per + 1} 部分（原书第 {k + 1}–{min(k + per, npages)} 页）",
                     k, min(k + per - 1, npages - 1))
                    for k in range(0, npages, per)]
    return chapters


# ---------------------------------------------------------------- 纯文本退路 / OCR

def _parse_range(spec: str, total: int) -> tuple[int, int]:
    """'1-30' → (0, 29)；空 → 全书。先试 10 页看 OCR 质量，再决定跑整本。"""
    if not spec:
        return 0, total - 1
    m = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", spec.strip())
    if not m:
        raise SystemExit("--pages 要写成 1-30 这种页码区间")
    lo, hi = int(m.group(1)), int(m.group(2))
    if lo < 1 or hi < lo or lo > total:
        raise SystemExit(f"--pages 页码区间无效（全书 {total} 页）")
    return lo - 1, min(total - 1, hi - 1)


def _ocr_textpage(page, lang, dpi):
    try:
        return page.get_textpage_ocr(language=lang, dpi=dpi, full=False, flags=0)
    except Exception as e:
        raise SystemExit(
            f"OCR 失败：{e}\n需要 tesseract（brew install tesseract tesseract-lang），"
            f"并确认装了 {lang} 语言包。")


def _image_paragraphs(page, lang, dpi):
    """用相同的文字提取选项排除原生块，保留图中文字的纵坐标。"""
    native = {block[:5] for block in page.get_textpage(flags=0).extractBLOCKS()}
    combined = _ocr_textpage(page, lang, dpi)
    items = []
    for block in combined.extractBLOCKS():
        if block[6] == 0 and block[:5] not in native:
            items.extend((block[0], block[1], text) for text in _ocr_paragraphs(block[4]))
    return items


def _ocr_page(page, cache_dir: str, idx: int, lang: str, dpi: int) -> str:
    """渲染成图再 OCR，结果落盘缓存——411 页的书 OCR 要十几分钟，必须能断点续。"""
    cache = os.path.join(cache_dir, f"{idx:04d}.txt")
    if os.path.exists(cache):
        return open(cache, encoding="utf-8").read()
    tp = _ocr_textpage(page, lang, dpi)
    text = page.get_text("text", textpage=tp)
    os.makedirs(cache_dir, exist_ok=True)
    open(cache, "w", encoding="utf-8").write(text)
    return text


def _ocr_paragraphs(text: str) -> list[str]:
    """OCR 出来是一行行碎字，按行尾标点和空行并回段落。"""
    paras, cur = [], ""
    for ln in (x.strip() for x in text.splitlines()):
        if not ln:
            if cur:
                paras.append(cur)
                cur = ""
            continue
        if PAGENO.match(ln) or ROMAN.match(ln):
            continue
        cur = _join_lines([cur, ln]) if cur else norm(ln)
        if re.search(r"[。！？…”』」]\s*$", ln) and len(cur) > 80:
            paras.append(cur)
            cur = ""
    if cur:
        paras.append(cur)
    return paras


def _ocr_dir(root, path):
    return os.path.join(root, ".ocr", re.sub(r"[^\w\-]+", "_", os.path.basename(path))[:40])


def _extract_ocr(path: str, root: str, doc, lo: int, hi: int,
                 lang: str, dpi: int, chunk_chars: int = 15000) -> dict:
    cache_dir = _ocr_dir(root, path)
    paras: list[str] = []
    for i in range(lo, hi + 1):
        got = _ocr_paragraphs(_ocr_page(doc[i], cache_dir, i, lang, dpi))
        paras.extend(got)
        if (i - lo) % 10 == 0:
            print(f"  OCR {i + 1}/{hi + 1} 页，累计 {len(paras)} 段", flush=True)
    if sum(len(p) for p in paras) < 500:
        raise SystemExit("OCR 没有取到可用文字。检查扫描清晰度，或换语言包（--ocr-lang）。")

    chapters: list[tuple[str, list[str]]] = []
    cur: list[str] = []
    size = 0
    for p in paras:
        cur.append(p)
        size += len(p)
        if size >= chunk_chars:
            chapters.append((f"第 {len(chapters) + 1} 部分", cur))
            cur, size = [], 0
    if cur:
        chapters.append((f"第 {len(chapters) + 1} 部分", cur))

    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    book = []
    for title, parts in chapters:
        name = f"{len(book):02d}.txt"
        body = "\n\n".join(parts)
        open(os.path.join(root, "src", name), "w", encoding="utf-8").write(f"{title}\n\n{body}")
        book.append({"i": len(book), "file": name, "title": title, "title_prefix": True, "paras": len(parts),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", body)),
                     "chars": len(body)})
    with open(os.path.join(root, "book.json"), "w", encoding="utf-8") as output:
        json.dump(book, output, ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": hi - lo + 1, "engine": f"tesseract:{lang}"}


def _extract_pdftotext(path: str, root: str) -> dict:
    """没装 PyMuPDF 时的退路：poppler 的 pdftotext，按分页符切。"""
    try:
        raw = subprocess.run(["pdftotext", "-layout", path, "-"],
                             capture_output=True, text=True, check=True).stdout
    except Exception:
        raise SystemExit("取 PDF 需要 PyMuPDF：pip install 'bookgate[pdf]'\n"
                         "（或装 poppler 提供 pdftotext）")
    pages = [p for p in raw.split("\f") if p.strip()]
    if sum(len(p) for p in pages) < len(pages) * 40:
        raise SystemExit("这个 PDF 没有文字层，是扫描件，先 OCR 再译。")
    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    book, chunk = [], 20
    for i in range(0, len(pages), chunk):
        part = pages[i:i + chunk]
        paras = [_join_lines(blk.splitlines()) for p in part
                 for blk in re.split(r"\n\s*\n", p)]
        paras = [p for p in paras if len(p) > 40]
        if not paras:
            continue
        name = f"{len(book):02d}.txt"
        title = f"第 {i // chunk + 1} 部分"
        open(os.path.join(root, "src", name), "w", encoding="utf-8").write(
            f"{title}\n\n" + "\n\n".join(paras))
        book.append({"i": len(book), "file": name, "title": title, "title_prefix": True, "paras": len(paras),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", " ".join(paras))),
                     "chars": sum(len(x) for x in paras)})
    with open(os.path.join(root, "book.json"), "w", encoding="utf-8") as output:
        json.dump(book, output, ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": len(pages), "engine": "pdftotext"}


# ---------------------------------------------------------------- 主流程

def _page_sections(lines, body, offset, extras):
    """先分栏，再在书签所在栏内拆段。返回前章续文与本章正文。"""
    columns = _columns(lines)
    x, y, title = offset
    divider = lines[0]["w"] / 2 - 8 if len(columns) == 2 else float("inf")
    target = int(x >= divider)
    items = []
    for index, column in enumerate(columns):
        if index != target:
            groups = [column]
        else:
            before = [ln for ln in column if ln["y1"] < y]
            after = [ln for ln in column if ln["y1"] >= y]
            if after:
                y = min(y, after[0]["y0"])
                if after[0]["text"].strip() == title:
                    items.append(((index, after[0]["y0"]), title))
                    after = after[1:]
            groups = [before, after]
        for group in groups:
            for text, top in _paragraphs(group, body, pos=True):
                items.append(((index, top), text))
    items.extend(((int(left >= divider), top), text) for left, top, text in extras)
    items.sort(key=lambda item: item[0])
    leading, current = [], []
    for position, text in items:
        if y > 0 and position < (target, y):
            leading.append(text)
        else:
            current.append(text)
    return leading, current


def extract_pdf(path: str, root: str, ocr: bool = False, ocr_lang: str = "chi_sim+eng",
                ocr_dpi: int = 220, pages: str = "", footnotes: str = "end") -> dict:
    fitz = _need_fitz()
    if fitz is None:
        return _extract_pdftotext(path, root)

    doc = fitz.open(path)
    if doc.needs_pass:
        raise SystemExit("这个 PDF 有打开密码。先解密（qpdf --decrypt 输入.pdf 输出.pdf）再抽。")
    lo, hi = _parse_range(pages, len(doc))

    all_lines = [_page_lines(doc[i]) for i in range(lo, hi + 1)]
    body = _body_size([ln for lines in all_lines for ln in lines])
    counts = [sum(len(ln["text"]) for ln in lines) for lines in all_lines]
    chars = sum(counts)
    if chars < len(all_lines) * 40 and not (ocr and max(counts) >= 40):
        if not ocr:
            raise SystemExit(
                f"这个 PDF 没有文字层（所选 {len(all_lines)} 页只有 {chars} 个字符），是扫描件或图片版。\n"
                "两种办法：\n"
                "  1) 让 bookgate 直接 OCR（需要 tesseract）："
                "bookgate extract 书.pdf --root mybook --ocr\n"
                "  2) 先自己 OCR 成文字层：ocrmypdf --language chi_sim+eng 输入.pdf 输出.pdf")
        return _extract_ocr(path, root, doc, lo, hi, ocr_lang, ocr_dpi)

    cleaned = _drop_noise(all_lines)
    heads, offsets = _heads_from_toc(doc, len(cleaned), lo)
    if not heads:
        heads = _heads_from_size(cleaned, body)

    per_page_paras: list[list[str]] = []
    per_page_notes: list[list[str]] = []
    for pi, lines in enumerate(cleaned):
        kept, notes = _split_footnotes(lines, body) if footnotes != "inline" else (lines, [])
        tables, kept = _page_tables(kept, body)
        extras = [(t["x0"], t["y0"], t["text"]) for t in tables]
        if ocr and doc[lo + pi].get_image_info():
            extras.extend(_image_paragraphs(doc[lo + pi], ocr_lang, ocr_dpi))
            if not extras and not kept:
                print(f"请核对第 {lo + pi + 1} 页，OCR 未取到文字，可能是无字插图或识别失败。")
        leading, current = _page_sections(kept, body, offsets.get(pi, (0, 0, "")), extras)
        if leading:
            if notes:
                previous, notes = _partition_notes(notes, leading, current)
                per_page_notes[-1].extend(_paragraphs(previous, body))
            _stitch([per_page_paras[-1], leading], set())
            per_page_paras[-1].extend(leading)
        per_page_paras.append(current)
        per_page_notes.append(_paragraphs(notes, body) if notes else [])

    _stitch(per_page_paras, {pi for pi, _ in heads})
    for i, paras in enumerate(per_page_paras):      # 缝合后可能又冒出巨段
        per_page_paras[i] = _split_huge(paras, pos=False)

    chapters = _chapters(heads, len(cleaned), per_page_paras)

    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    book = []
    seen_titles = set()
    for title, start, end in chapters:
        parts: list[str] = []
        notes: list[str] = []
        for pi in range(start, min(end, len(per_page_paras) - 1) + 1):
            for p in per_page_paras[pi]:
                t = p.strip()
                if t == title or (t in seen_titles):        # 章标题本身不进正文
                    continue
                parts.append(t)
            notes.extend(per_page_notes[pi])
        seen_titles.add(title.strip())
        text = "\n\n".join(parts).strip()
        if not text:
            continue
        if notes and footnotes != "drop":
            text += "\n\n【注释】\n\n" + "\n\n".join(notes)
        name = f"{len(book):02d}.txt"
        open(os.path.join(root, "src", name), "w", encoding="utf-8").write(f"{title}\n\n{text}")
        book.append({"i": len(book), "file": name, "title": title, "title_prefix": True,
                     "paras": len(parts) + len(notes),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", text)),
                     "chars": len(text)})
    if not book:
        raise SystemExit("PDF 里没有取到正文（可能整本都是图片或图表）。")

    with open(os.path.join(root, "book.json"), "w", encoding="utf-8") as output:
        json.dump(book, output, ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": len(all_lines), "engine": "pymupdf"}
