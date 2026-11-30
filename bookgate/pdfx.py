#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.pdfx —— PDF 取文：把一本 PDF 变成"章 + 干净段落"。

PDF 没有段落这个概念，只有一行行文字。直接按行翻译会得到满地断句，
所以这一步必须做四件事：
1. 用文字块（block）而不是行（line）当段落——PyMuPDF 会给出接近段落的块。
2. 拆词连字符接回去（transla- tion → translation）。
3. 页眉页脚、页码按"跨页重复"和"位置在边缘"两条规则删掉。
4. 分章：优先用 PDF 自带目录（TOC）；没有就按字号找标题。

扫描件（没有文字层）直接报错并说明要先 OCR——不猜、不硬转。
依赖 PyMuPDF（pip install 'bookgate[pdf]'），没有它时退回 pdftotext，再没有就报错。
"""
from __future__ import annotations

import json
import os
import re
import subprocess

CJK = re.compile(r"[\u4e00-\u9fa5]")
ROMAN = re.compile(r"^[ivxlcdm]{1,7}$", re.I)
PAGENO = re.compile(r"^[-–—\s]*\d{1,4}[-–—\s]*$")
LEADER = re.compile(r"\.{4,}\s*\d+\s*$")        # 目录的点引导线：标题……282
PAGE_MARK = re.compile(r"^(page|p\.)\s*\d+$", re.I)
HEADER_ZONE = 70          # 页面上下各 70pt 视为页眉页脚区


def _need_fitz():
    try:
        import fitz  # noqa: F401
        return fitz
    except ImportError:
        return None


def _join_lines(lines: list[str]) -> str:
    """把一个块里的多行接成一段：中文不加空格，英文加空格，连字符拆词接回去。"""
    out = ""
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if not out:
            out = ln
            continue
        if out.endswith("-") and len(out) > 1 and out[-2].isalpha() and ln[:1].islower():
            out = out[:-1] + ln                      # transla- / tion
        elif CJK.match(out[-1]) and CJK.match(ln[0]):
            out += ln
        else:
            out += " " + ln
    return re.sub(r"\s+", " ", out).strip()


def _page_blocks(page, fitz) -> list[dict]:
    h = page.rect.height
    blocks = []
    for b in page.get_text("blocks"):
        x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], b[4]
        if not text.strip():
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        sizes = []
        for blk in page.get_text("dict")["blocks"]:
            for line in blk.get("lines", []):
                for span in line.get("spans", []):
                    if span["text"].strip() and y0 - 2 <= span["bbox"][1] <= y1 + 2:
                        sizes.append(round(span["size"], 1))
        blocks.append({"text": _join_lines(lines),
                       "y0": y0, "y1": y1, "h": h,
                       "edge": y0 < HEADER_ZONE or y1 > h - HEADER_ZONE,
                       "size": max(sizes) if sizes else 0})
    return blocks


def _drop_running_heads(pages: list[list[dict]]) -> None:
    """跨页重复的边缘短行 = 页眉页脚/书名，删掉。页码单独按形状删。"""
    from collections import Counter
    counter = Counter()
    for blocks in pages:
        for b in blocks:
            if b["edge"] and len(b["text"]) < 80:
                counter[b["text"]] += 1
    running = {t for t, c in counter.items() if c >= max(2, len(pages) * 0.3)}
    # 目录页：点引导线成串出现，整页不是正文（实测某本双语 PDF 目录占 20 页）
    for blocks in pages:
        if sum(1 for b in blocks if LEADER.search(b["text"])) >= 4:
            blocks.clear()
    for blocks in pages:
        keep = []
        for b in blocks:
            t = b["text"].strip()
            if b["edge"] and (t in running or PAGENO.match(t) or ROMAN.match(t)):
                continue
            if PAGE_MARK.match(t) or (LEADER.search(t) and len(t) < 200):
                continue
            keep.append(b)
        blocks[:] = keep


def _ocr_page(page, cache_dir: str, idx: int, lang: str, dpi: int) -> str:
    """渲染成图再 OCR，结果落盘缓存——411 页的书 OCR 要十几分钟，必须能断点续。"""
    cache = os.path.join(cache_dir, f"{idx:04d}.txt")
    if os.path.exists(cache):
        return open(cache, encoding="utf-8").read()
    try:
        tp = page.get_textpage_ocr(language=lang, dpi=dpi, full=False)
        text = page.get_text("text", textpage=tp)
    except Exception as e:                    # noqa: BLE001 —— 缺 tesseract 等环境问题要说清楚
        raise SystemExit(
            f"OCR 失败：{e}\n需要 tesseract（brew install tesseract tesseract-lang），"
            f"并确认装了 {lang} 语言包。")
    os.makedirs(cache_dir, exist_ok=True)
    open(cache, "w", encoding="utf-8").write(text)
    return text


def _ocr_paragraphs(text: str) -> list[str]:
    """OCR 出来是一行行碎字，按行尾标点和缩进并回段落。"""
    lines = [ln.strip() for ln in text.splitlines()]
    paras, cur = [], ""
    for ln in lines:
        if not ln:
            if cur:
                paras.append(cur)
                cur = ""
            continue
        if PAGENO.match(ln) or ROMAN.match(ln):
            continue
        cur = _join_lines([cur, ln]) if cur else ln
        if re.search(r"[。！？…”』」]\s*$", ln) and len(cur) > 80:
            paras.append(cur)
            cur = ""
    if cur:
        paras.append(cur)
    return [p for p in paras if len(p) > 15]


def _parse_range(spec: str, total: int) -> tuple[int, int]:
    """'1-30' → (0, 29)；空 → 全书。方便先试 20 页看 OCR 质量，再决定跑不跑整本。"""
    if not spec:
        return 0, total - 1
    m = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", spec.strip())
    if not m:
        raise SystemExit("--pages 要写成 1-30 这种页码区间")
    lo, hi = int(m.group(1)), int(m.group(2))
    return max(0, lo - 1), min(total - 1, hi - 1)


def _extract_ocr(path: str, root: str, doc, fitz, lo: int, hi: int,
                 lang: str, dpi: int, chunk_chars: int = 15000) -> dict:
    """扫描件：逐页 OCR → 并段 → 按字数分章。慢，所以每页结果都缓存。"""
    cache_dir = os.path.join(root, ".ocr", re.sub(r"[^\w\-]+", "_", os.path.basename(path))[:40])
    paras: list[str] = []
    for i in range(lo, hi + 1):
        text = _ocr_page(doc[i], cache_dir, i, lang, dpi)
        got = _ocr_paragraphs(text)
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
        open(os.path.join(root, "src", name), "w").write(f"{title}\n\n{body}")
        book.append({"i": len(book), "file": name, "title": title, "paras": len(parts),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", body)),
                     "chars": len(body), "pages": 0})
    json.dump(book, open(os.path.join(root, "book.json"), "w"), ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": hi - lo + 1, "engine": f"tesseract:{lang}"}


def extract_pdf(path: str, root: str, ocr: bool = False, ocr_lang: str = "chi_sim+eng",
                ocr_dpi: int = 220, pages: str = "") -> dict:
    fitz = _need_fitz()
    if fitz is None:
        return _extract_pdftotext(path, root)

    doc = fitz.open(path)
    lo, hi = _parse_range(pages, len(doc))
    pages_data, chars = [], 0
    for page in doc:
        blocks = _page_blocks(page, fitz)
        pages_data.append(blocks)
        chars += sum(len(b["text"]) for b in blocks)
    if chars < len(doc) * 40:
        if not ocr:
            raise SystemExit(
                f"这个 PDF 没有文字层（{len(doc)} 页只有 {chars} 个字符），是扫描件或图片版。\n"
                "两种办法：\n"
                "  1) 让 bookgate 直接 OCR（需要 tesseract）："
                "bookgate extract 书.pdf --root mybook --ocr\n"
                "  2) 先自己 OCR 成文字层：ocrmypdf --language chi_sim+eng 输入.pdf 输出.pdf"
                "，再 extract 一次（之后可删 PDF，纯文本更快）")
        return _extract_ocr(path, root, doc, fitz, lo, hi, ocr_lang, ocr_dpi)

    pages = pages_data[lo:hi + 1] if (lo, hi) != (0, len(pages_data) - 1) else pages_data
    _drop_running_heads(pages)

    all_sizes = [b["size"] for blocks in pages for b in blocks if b["text"]]
    body_size = max(set(all_sizes), key=all_sizes.count) if all_sizes else 0

    # 分章：先按 TOC，再按字号。按"块"定位，才能一章结束在同一页中间
    toc = doc.get_toc() or []
    heads: list[tuple[int, int, str]] = []          # (page, block_idx, title)
    if len(toc) >= 2:
        for t in toc:
            pi = t[2] - 1
            if 0 <= pi < len(pages):
                heads.append((pi, -1, t[1].strip()))
    if not heads:
        for pi, blocks in enumerate(pages):
            for bi, b in enumerate(blocks):
                t = b["text"].strip()
                if (body_size and b["size"] >= body_size * 1.18 and 2 < len(t) <= 60
                        and not t.endswith((".", ",", "。", "，"))):
                    heads.append((pi, bi, t))
    if not heads:
        heads = [(0, -1, "正文")]

    def collect(start: tuple[int, int], end: tuple[int, int] | None) -> list[str]:
        sp, sb = start
        ep, eb = (end if end else (len(pages), 0))
        out = []
        for pi in range(sp, len(pages)):
            if pi > ep or (pi == ep and eb <= 0 and end):
                break
            for bi, b in enumerate(pages[pi]):
                if pi == sp and bi <= sb:
                    continue                       # 跳过标题块本身
                if end and pi == ep and 0 <= eb <= bi:
                    break
                out.append(b["text"].strip())
        return [x for x in out if x]

    chapters = []
    for i, (pi, bi, title) in enumerate(heads):
        end = (heads[i + 1][0], heads[i + 1][1]) if i + 1 < len(heads) else None
        parts = collect((pi, bi), end)
        if any(p.strip() == title for p in parts):
            parts = [p for p in parts if p.strip() != title]
        chapters.append((title, parts))
    if not chapters or not any(p for _, p in chapters):
        raise SystemExit("PDF 里没有取到正文（可能整本都是图片或图表）。")

    # 碎章合并：按字号找标题会把每个加粗小标题都当成章，
    # 实测一份 440 页双语 PDF 被切成 518 章。按字数下限合并，宁可章少而完整。
    merged: list[tuple[str, list[str]]] = []
    for title, parts in (chapters if len(chapters) > 8 else []):
        size = sum(len(x) for x in parts)
        prev_size = sum(len(x) for x in merged[-1][1]) if merged else 0
        if merged and (size < 1200 or prev_size < 1200):
            ptitle, pparts = merged[-1]
            merged[-1] = (ptitle, pparts + ([title] if title else []) + parts)
        else:
            merged.append((title, parts))
    if len(chapters) > 8:
        chapters = merged

    # 章数离谱（>40 且超过每 4 页一章）说明标题识别把正文小标题全当章了，
    # 这时按页数均分反而更可用：实测双语 PDF 被切成 409 章，无法作为"章"来读。
    if len(chapters) > max(40, len(pages) // 4):
        per = max(8, len(pages) // max(1, len(pages) // 40))
        chunks: list[tuple[str, list[str]]] = []
        for start in range(0, len(pages), per):
            parts = [b["text"].strip() for pg in pages[start:start + per]
                     for b in pg if b["text"].strip()]
            if parts:
                chunks.append((f"第 {len(chunks) + 1} 部分（原书第 {start + 1}–"
                               f"{min(start + per, len(pages))} 页）", parts))
        chapters = chunks

    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    book = []
    for i, (title, parts) in enumerate(chapters):
        body = "\n\n".join(parts).strip()
        if not body:
            continue
        name = f"{i:02d}.txt"
        open(os.path.join(root, "src", name), "w").write(f"{title}\n\n{body}")
        book.append({"i": len(book), "file": name, "title": title,
                     "paras": len(parts),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", body)),
                     "chars": len(body), "pages": 0})
    if not book:
        raise SystemExit("PDF 里没有取到正文（可能整本都是图片或图表）。")

    json.dump(book, open(os.path.join(root, "book.json"), "w"), ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": len(pages), "engine": "pymupdf"}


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
    book = []
    chunk = 20
    for i in range(0, len(pages), chunk):
        part = pages[i:i + chunk]
        paras = []
        for p in part:
            for blk in re.split(r"\n\s*\n", p):
                t = _join_lines(blk.splitlines())
                if len(t) > 40:
                    paras.append(t)
        if not paras:
            continue
        name = f"{len(book):02d}.txt"
        title = f"第 {i // chunk + 1} 部分"
        open(os.path.join(root, "src", name), "w").write(f"{title}\n\n" + "\n\n".join(paras))
        book.append({"i": len(book), "file": name, "title": title, "paras": len(paras),
                     "words": len(re.findall(r"[A-Za-z][A-Za-z'\-]+", " ".join(paras))),
                     "chars": sum(len(x) for x in paras), "pages": len(part)})
    json.dump(book, open(os.path.join(root, "book.json"), "w"), ensure_ascii=False, indent=1)
    return {"chapters": len(book), "chars": sum(b["chars"] for b in book),
            "pages": len(pages), "engine": "pdftotext"}
