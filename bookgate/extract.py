#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.extract —— 从 epub / pdf 里取出"干净的段落"。

偷懒的做法是按行切或按块切，结果是一本书变成 4,000 个碎片或 40 个巨型段落，
两种都会毁掉译文质量：碎片丢上下文，巨段超出模型注意力。

这里的原则：**段落就是段落**——epub 用 block 边界，PDF 用行距与首行缩进还原。
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

LIG = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "ft", "ﬆ": "st"}
LIG_RE = re.compile("|".join(LIG))


def clean(s: str) -> str:
    s = LIG_RE.sub(lambda m: LIG[m.group(0)], s or "")
    s = s.replace("\u00ad", "").replace("\u200b", "")
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


class _Blocks(HTMLParser):
    BLOCK = {"body", "p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "td", "figcaption"}
    SKIP = {"script", "style", "head", "nav"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._skip = 0
        self._in = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag in self.BLOCK:
            self._flush()
            self._in += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in self.BLOCK:
            self._flush()
            self._in = max(0, self._in - 1)

    def handle_data(self, data):
        if self._skip or not self._in:
            return
        if data.strip():
            self._buf.append(data)

    def _flush(self):
        text = clean(" ".join(self._buf))
        if text:
            self.blocks.append(text)
        self._buf = []


def html_blocks(markup: str) -> list[str]:
    p = _Blocks()
    p.feed(markup)
    p._flush()
    out = []
    for b in p.blocks:
        if out and not re.search(r"[.!?”\"’。！？」]$", out[-1]) and b[:1].islower():
            out[-1] += " " + b
        else:
            out.append(b)
    return out


def epub_chapters(path: str) -> list[tuple[str, list[str]]]:
    """按 spine 顺序返回 [(标题, 段落列表)]。"""
    with zipfile.ZipFile(path) as z:
        return _read_spine(z)


def _read_spine(z: zipfile.ZipFile) -> list[tuple[str, list[str]]]:
    names = z.namelist()
    opf = next((n for n in names if n.endswith(".opf")), None)
    if not opf:
        raise SystemExit("找不到 OPF，可能不是标准 epub")
    root = posixpath.dirname(opf)
    package = ET.fromstring(z.read(opf))
    manifest = {item.get("id"): item.get("href")
                for item in package.findall("{*}manifest/{*}item") if item.get("id")}
    spine = [item.get("idref") for item in package.findall("{*}spine/{*}itemref")]
    if not spine:
        raise ValueError("EPUB 缺少阅读顺序 spine")
    titles = {}
    for m in re.finditer(r"<navPoint[^>]*>(.*?)</navPoint>", z.read(next((n for n in names if n.endswith(".ncx")), opf)).decode("utf-8", "ignore"), re.S):
        seg = m.group(1)
        t = re.search(r"<text>(.*?)</text>", seg, re.S)
        c = re.search(r'src="([^"#]+)', seg)
        if t and c:
            titles[posixpath.normpath(unquote(c.group(1)))] = clean(re.sub(r"<[^>]+>", "", t.group(1)))

    out = []
    for sid in spine:
        href = manifest.get(sid)
        if not href:
            raise ValueError(f"EPUB 找不到 spine 条目：{sid}")
        href = unquote(urlsplit(href).path)
        rel = posixpath.normpath(posixpath.join(root, href))
        if rel not in names:
            raise ValueError(f"EPUB 缺少章节文件：{rel}")
        blocks = html_blocks(z.read(rel).decode("utf-8-sig"))
        # Only skip an unlisted front title page made entirely of OPF metadata.
        if (not out and posixpath.normpath(href) not in titles
                and re.fullmatch(r"title[-_]?page\.x?html?", posixpath.basename(href), re.I)):
            metadata = [clean(node.text) for key in ("title", "creator")
                        for node in package.findall("{*}metadata/{*}" + key) if node.text]
            if len(metadata) >= 2 and blocks == metadata:
                continue
        if blocks:
            out.append((titles.get(posixpath.normpath(href), posixpath.basename(href)), blocks))
    if not out:
        raise ValueError("EPUB 没有可提取的正文")
    return out


def pdf_chapters(path: str) -> list[tuple[str, list[str]]]:
    """用目录定位章节，用行距/缩进还原段落，按字号分正文与脚注。"""
    import collections

    import fitz

    doc = fitz.open(path)
    toc = doc.get_toc()
    chapters, last = [], None
    for lvl, title, page in toc:
        if lvl == 1:
            if last:
                last["end"] = page - 1
                chapters.append(last)
            last = {"title": title.strip(), "start": page, "end": None}
    if last:
        last["end"] = doc.page_count
        chapters.append(last)
    if not chapters:
        chapters = [{"title": "正文", "start": 1, "end": doc.page_count}]

    book_title = chapters[0]["title"]

    def strip_running(s: str, base: str) -> str:
        for pat in (r"^\d{1,3}\s+" + re.escape(book_title) + r"\s*",
                    r"^" + re.escape(base) + r"\s*\d{1,3}\s*",
                    r"^" + re.escape(book_title) + r"\s*\d{1,3}\s*", r"^\d{1,3}$"):
            s = re.sub(pat, "", s)
        return s.strip()

    out = []
    for c in chapters:
        if c["end"] - c["start"] < 2:
            continue
        base = re.sub(r"^\d+\s+", "", c["title"])
        pages = []
        for p in range(c["start"] - 1, min(c["end"], doc.page_count)):
            d = doc[p].get_text("dict")
            blocks = []
            for b in d["blocks"]:
                if b.get("type") != 0:
                    continue
                lines = [ln for ln in b["lines"] if ln["spans"]]
                if not lines:
                    continue
                gaps = [lines[k]["bbox"][1] - lines[k - 1]["bbox"][3] for k in range(1, len(lines))]
                med = sorted(gaps)[len(gaps) // 2] if gaps else 0
                base_x = min(ln["bbox"][0] for ln in lines)
                buf = []
                for k, ln in enumerate(lines):
                    txt = clean(" ".join(sp["text"] for sp in ln["spans"]))
                    if not txt:
                        continue
                    gap = gaps[k - 1] if k else None
                    indent = ln["bbox"][0] - base_x > 6
                    if buf and ((gap is not None and gap > max(med * 1.6, med + 4))
                                or (indent and buf[-1].rstrip().endswith((".", "?", "!", "”", "’")))):
                        blocks.append({"t": clean(" ".join(buf)),
                                       "size": round(max(sp["size"] for sp in ln["spans"]), 1)})
                        buf = []
                    buf.append(txt)
                if buf:
                    blocks.append({"t": clean(" ".join(buf)),
                                   "size": round(max(sp["size"] for ln in lines for sp in ln["spans"]), 1)})
            if blocks:
                pages.append(blocks)

        body_sizes = collections.Counter()
        for bl in pages:
            for b in bl:
                body_sizes[b["size"]] += len(b["t"])
        body_size = body_sizes.most_common(1)[0][0] if body_sizes else 0

        paras, notes = [], []
        for bl in pages:
            for b in bl:
                t = strip_running(b["t"], base)
                if not t or (len(t) < 20 and not t.isupper()):
                    continue
                if b["size"] <= body_size - 1.5 and re.match(r"^\d{1,3}\s", t):
                    notes.append(re.sub(r"^\d{1,3}\s+", "", t))
                else:
                    paras.append(t)
        merged = []
        for t in paras:
            if merged and not re.search(r"[.!?”\"’]$", merged[-1]) and t[:1].islower():
                merged[-1] += " " + t
            else:
                merged.append(t)
        if notes:
            merged += ["【注释】"] + [f"{i+1}. {n}" for i, n in enumerate(notes)]
        if merged:
            out.append((c["title"], merged))
    return out


def load(path: str) -> list[tuple[str, list[str]]]:
    if path.lower().endswith(".pdf"):
        return pdf_chapters(path)
    if path.lower().endswith(".epub"):
        return epub_chapters(path)
    raise SystemExit("目前只支持 .epub / .pdf")


def _chapter_lines(lines):
    heading = re.compile(r"(?:#{1,3} |第[零〇一二三四五六七八九十百千两\d]+章(?: |$)"
                         r"|chapter [\divxlcdm]+(?:[ .:]|$))[^\n]{0,120}", re.I)
    headings = set()
    fence = ""
    for i, line in enumerate(lines):
        if fence:
            if line.startswith(fence) and not line.strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"`{3,}|~{3,}", line)
        if marker:
            fence = marker.group()
        elif heading.fullmatch(line):
            headings.add(i)
    return headings


def from_text(path: str, root: str, chapter_words: int = 8000) -> dict:
    """纯文本/markdown：按空行分段，按 `# 标题` 或字数切章。

    为什么给 txt 留一条路：很多人的"书"其实是 txt 或复制出来的 md，
    逼他们先转 epub 毫无道理。
    """
    with open(path, encoding="utf-8-sig") as source:
        lines = [clean(line) for line in source]
    # 标题与正文之间不要求空行。已明确分章的书按原章节阅读，长章交给下游切批。
    headings = _chapter_lines(lines)
    if headings:
        chapter_words = 0
    chapters: list[tuple[str, list[str]]] = []
    title, paras, words = "正文", [], 0
    for i, line in enumerate(lines):
        if i in headings:
            if paras:
                chapters.append((title, paras))
            title, paras, words = re.sub(r"^#{1,3} ", "", line), [], 0
        elif line:
            paras.append(line)
            words += len(re.findall(r"[A-Za-z][A-Za-z'\-]+", line)) or len(line)
        elif chapter_words and words >= chapter_words:
            chapters.append((title, paras))
            title, paras, words = f"{title}（续）", [], 0
    if paras:
        chapters.append((title, paras))
    os.makedirs(os.path.join(root, "src"), exist_ok=True)
    return write_book(path, chapters, os.path.join(root, "src"))


def write_book(path: str, chapters: list[tuple[str, list[str]]], outdir: str) -> dict:
    os.makedirs(outdir, exist_ok=True)
    index = []
    for i, (title, blocks) in enumerate(chapters):
        fn = f"{i:02d}.txt"
        with open(os.path.join(outdir, fn), "w", encoding="utf-8") as output:
            output.write("\n\n".join(blocks))
        index.append({"i": i, "title": title, "file": fn,
                      "paras": len(blocks), "words": sum(len(re.findall(r"[A-Za-z][A-Za-z'\-]+", b)) for b in blocks)})
    with open(os.path.join(os.path.dirname(outdir), "book.json"), "w", encoding="utf-8") as output:
        json.dump(index, output, ensure_ascii=False, indent=1)
    return {"chapters": len(index), "words": sum(x["words"] for x in index), "paras": sum(x["paras"] for x in index)}
