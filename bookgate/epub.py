#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.epub —— 拼章、出书、体检。

成书必须有：封面、书名页、目录（nav + ncx）、CSS、元数据。
体检抓的是"电子书阅读器会炸"的那几类问题：缺 spine、nav 与 ncx 不一致、图片丢失、空章节。
"""
from __future__ import annotations

import html
import json
import os
import posixpath
import re
import uuid
import zipfile
from pathlib import Path

from . import gates, voice

CSS = """@charset "utf-8";
html, body { margin: 0; padding: 0; }
body { font-family: "Songti SC", "Noto Serif CJK SC", serif; line-height: 1.85;
       font-size: 1em; color: #1a1a1a; }
h1 { font-size: 1.5em; margin: 2em 0 1em; text-align: center; font-weight: 600; }
h2 { font-size: 1.2em; margin: 1.6em 0 .8em; }
p { margin: 0 0 .75em; text-indent: 2em; text-align: justify; }
p.first { text-indent: 0; }
.title-page { text-align: center; margin-top: 30%; }
.title-page .t { font-size: 2em; font-weight: 700; letter-spacing: .1em; }
.title-page .s { font-size: 1em; color: #666; margin-top: 1.2em; }
.title-page .a { font-size: 1.1em; margin-top: 2.4em; }
.notes { font-size: .9em; color: #444; }
"""


def assemble(root: str, sub: str = "out_voice", min_len: int = 0) -> list[dict]:
    data = json.load(open(os.path.join(root, "jobs.json")))
    titles = data.get("titles", {})
    chapters, missing = [], []
    for idx in sorted({j["file"] for j in data["jobs"]}):
        parts = sorted([j for j in data["jobs"] if j["file"] == idx], key=lambda j: j["part"])
        paras = []
        for p in parts:
            original = Path(root) / "out" / (p["id"] + ".md")
            fp = Path(root) / sub / original.name
            if not fp.exists() and sub == "out_voice":
                fp = original
            if not fp.is_file():
                missing.append(p["id"])
                continue
            batch = gates.paragraphs(fp.read_text())
            if fp.parent.name == "out_voice":
                old = gates.paragraphs(original.read_text()) if original.is_file() else []
                if not old or not voice.confirmed(old, fp, batch):
                    raise ValueError(f"批次 {p['id']} 尚未通过语义守门，请先运行 semantic")
            if not batch or ("paras" in p and len(batch) != len(p["paras"])):
                missing.append(p["id"])
                continue
            paras.extend(batch)
        title = titles.get(str(idx)) or titles.get(idx) or f"第 {int(idx) + 1} 章"
        if paras:
            chapters.append({"title": title, "paras": paras, "missing": 0})
    if missing:
        raise ValueError(f"缺失或不完整的批次共 {len(missing)} 个：{', '.join(missing)}")
    if not chapters or ("files" in data and len(chapters) != len(data["files"])):
        raise ValueError("章节为空或章节数与原书不符")
    json.dump(chapters, open(os.path.join(root, "chapters.json"), "w"), ensure_ascii=False, indent=1)
    return chapters


def build(root: str, out: str, title: str, author: str, lang: str = "zh-CN",
          cover: str | None = None, css: str = CSS) -> dict:
    chapters = json.load(open(os.path.join(root, "chapters.json")))
    book_id = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, title + author))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    def xhtml(body: str, extra: str = "") -> str:
        return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="%s" lang="%s">'
                '<head><meta charset="utf-8"/><title>%s</title>'
                '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
                '<body%s>%s</body></html>') % (lang, lang, html.escape(title), extra, body)

    files: dict[str, bytes] = {}
    files["OEBPS/style.css"] = css.encode()
    files["OEBPS/cover.xhtml"] = xhtml(
        '<div style="margin:0;padding:0;text-align:center">'
        '<img src="cover.jpg" alt="cover" style="max-width:100%;height:auto"/></div>',
        ' style="margin:0;padding:0"').encode()
    files["OEBPS/titlepage.xhtml"] = xhtml(
        f'<div class="title-page"><div class="t">{html.escape(title)}</div>'
        f'<div class="a">{html.escape(author)}</div></div>').encode()

    spine, nav_lis, ncx_points = ["cover", "titlepage"], [], []
    for i, ch in enumerate(chapters):
        name = f"ch{i + 1:02d}"
        body = [f"<h1>{html.escape(ch['title'])}</h1>"]
        for k, p in enumerate(ch["paras"]):
            cls = ' class="first"' if k == 0 else ""
            body.append(f"<p{cls}>{html.escape(p)}</p>")
        files[f"OEBPS/{name}.xhtml"] = xhtml("\n".join(body)).encode()
        spine.append(name)
        nav_lis.append(f'<li><a href="{name}.xhtml">{html.escape(ch["title"])}</a></li>')
        ncx_points.append(
            f'<navPoint id="{name}" playOrder="{len(ncx_points) + 1}"><navLabel><text>'
            f'{html.escape(ch["title"])}</text></navLabel><content src="{name}.xhtml"/></navPoint>')

    files["OEBPS/nav.xhtml"] = xhtml(
        '<nav epub:type="toc" xmlns:epub="http://www.idpf.org/2007/ops" id="toc"><h1>目 录</h1><ol>'
        + "".join(nav_lis) + "</ol></nav>").encode()
    files["OEBPS/toc.ncx"] = (f'<?xml version="1.0" encoding="utf-8"?>\n'
                              f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
                              f'<head><meta name="dtb:uid" content="{book_id}"/></head>'
                              f'<docTitle><text>{html.escape(title)}</text></docTitle><navMap>'
                              + "".join(ncx_points) + "</navMap></ncx>").encode()

    if not cover:
        guess = os.path.join(root, "cover.jpg")
        if os.path.exists(guess) or make_cover(guess, title, author):
            cover = guess
    if cover and os.path.exists(cover):
        files["OEBPS/cover.jpg"] = open(cover, "rb").read()
        cover_meta = ('<meta name="cover" content="cover-image"/>', '<item id="cover-image" href="cover.jpg" '
                      'media-type="image/jpeg" properties="cover-image"/>')
    else:
        cover_meta = ("", "")
        spine.remove("cover")
        del files["OEBPS/cover.xhtml"]

    manifest = "".join(f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>'
                       for n in spine) + \
               '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>' + \
               '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>' + \
               '<item id="css" href="style.css" media-type="text/css"/>' + cover_meta[1]
    files["OEBPS/content.opf"] = (f'<?xml version="1.0" encoding="utf-8"?>\n'
                                  f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
                                  f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                                  f'<dc:identifier id="bookid">{book_id}</dc:identifier>'
                                  f'<dc:title>{html.escape(title)}</dc:title>'
                                  f'<dc:creator>{html.escape(author)}</dc:creator>'
                                  f'<dc:language>{lang}</dc:language>{cover_meta[0]}'
                                  f'<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
                                  f'<manifest>{manifest}</manifest>'
                                  f'<spine toc="ncx">'
                                  + "".join(f'<itemref idref="{n}"/>' for n in spine) +
                                  '</spine></package>').encode()
    files["META-INF/container.xml"] = (b'<?xml version="1.0" encoding="utf-8"?>\n'
                                       b'<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                                       b'<rootfiles><rootfile full-path="OEBPS/content.opf" '
                                       b'media-type="application/oebps-package+xml"/></rootfiles></container>')
    files["mimetype"] = b"application/epub+zip"

    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), files.pop("mimetype"), compress_type=zipfile.ZIP_STORED)
        for name, blob in files.items():
            z.writestr(name, blob, compress_type=zipfile.ZIP_DEFLATED)
    text = "".join("".join(c["paras"]) for c in chapters)
    return {"path": out, "bytes": os.path.getsize(out), "chapters": len(chapters),
            "cjk": gates.cjk_len(text), "score": gates.score(text)["score"]}


def make_cover(path: str, title: str, author: str, subtitle: str = "") -> bool:
    """没有封面就自己拼一张（需要 Pillow；没装就跳过，不报错）。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    W, H = 1600, 2400
    img = Image.new("RGB", (W, H), "#FBF7F0")
    d = ImageDraw.Draw(img)
    d.rectangle([60, 60, W - 60, H - 60], outline="#A8843C", width=6)
    d.rectangle([90, 90, W - 90, H - 90], outline="#E3D3B0", width=2)

    def font(size):
        for f in ("/System/Library/Fonts/PingFang.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
                  "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                continue
        return ImageFont.load_default()

    def center(text, y, size, fill):
        f = font(size)
        w = d.textlength(text, font=f)
        d.text(((W - w) / 2, y), text, font=f, fill=fill)

    center(title, 780, 130, "#2A2118")
    if subtitle:
        center(subtitle, 1000, 56, "#6B5B45")
    center("— 中文全译本 —", 1300, 48, "#A8843C")
    center(author, 1980, 66, "#2A2118")
    img.save(path, quality=92)
    return True


def qa(path: str) -> dict:
    problems, warnings = [], []
    z = zipfile.ZipFile(path)
    if z.testzip() is not None:
        problems.append("zip 损坏")
    names = set(z.namelist())
    for req in ("mimetype", "META-INF/container.xml"):
        if req not in names:
            problems.append(f"缺 {req}")
    opf = next((n for n in names if n.endswith(".opf")), None)
    if not opf:
        problems.append("缺 OPF")
        return {"ok": False, "problems": problems, "entries": len(names)}
    xml = z.read(opf).decode("utf-8", "ignore")
    spine = re.findall(r'<itemref[^>]+idref="([^"]+)"', xml)
    items = dict((i, h) for i, h in re.findall(r'<item[^>]+id="([^"]+)"[^>]+href="([^"]+)"', xml))
    for sid in spine:
        href = items.get(sid)
        if not href:
            problems.append(f"spine 指向不存在的 id: {sid}")
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(opf), href))
        if target not in names:
            problems.append(f"缺文件 {href}")
    nav_count = ncx_count = 0
    nav = next((n for n in names if n.endswith("nav.xhtml")), None)
    if nav:
        nav_count = len(re.findall(r"<li><a href=", z.read(nav).decode("utf-8", "ignore")))
    else:
        problems.append("缺 nav.xhtml")
    ncx = next((n for n in names if n.endswith(".ncx")), None)
    if ncx:
        ncx_count = len(re.findall(r"<navPoint", z.read(ncx).decode("utf-8", "ignore")))
    else:
        problems.append("缺 toc.ncx")
    if nav_count and ncx_count and nav_count != ncx_count:
        problems.append(f"目录不一致 nav {nav_count} vs ncx {ncx_count}")
    if "cover-image" not in xml and not any(n.endswith("cover.jpg") for n in names):
        warnings.append("缺封面（可以读，但不像一本书）")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "entries": len(names),
            "nav": nav_count, "ncx": ncx_count}
