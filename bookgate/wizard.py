#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.wizard —— 给不懂命令行的朋友用的中文向导。

设计原则就一条：**每一步只问一个问题，答错了当场说人话**。
不问"provider""base_url""token"这种词，只问"用哪个 AI""书在哪"。

    bookgate wizard                       # 普通人：一路回车
    bookgate wizard --book 书.epub --provider deepseek --key sk-xxx   # 脚本/测试用

真正的质量在流水线里（闸门、术语、报告），向导只负责别让人卡在门口。
"""
from __future__ import annotations

from contextlib import suppress
import getpass
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HOME = os.environ.get("BOOKGATE_HOME") or os.path.join(os.path.expanduser("~"), "Bookgate")
WORK = os.path.join(HOME, "工作区")
OUT = os.path.join(HOME, "输出")
KEYDIR = os.path.join(HOME, "密钥")

# 选项：(编号里显示的名字, provider id, provider 类型, 一句人话, 需要 key 吗)
CHOICES = [
    ("DeepSeek", "deepseek", "api", "最便宜，中文好，推荐先试这个", True),
    ("Kimi（月之暗面）", "moonshot", "api", "长文本强，价格中等", True),
    ("通义千问", "qwen", "api", "阿里云，国内速度稳", True),
    ("本机的 codex", "codex", "cli", "已经登录过就不用 key，慢一些", False),
    ("本机的 Kimi 命令行", "kimi", "cli", "已经登录过就不用 key", False),
    ("本机 Ollama", "ollama", "api", "完全免费，但要先装模型，电脑要够强", False),
]

LINE = "─" * 58


def say(*a):
    print(*a, flush=True)


def head(n, text):
    say()
    say(LINE)
    say(f"第 {n} 步　{text}")
    say(LINE)


def ask(prompt, default=""):
    try:
        s = input(prompt).strip().strip('"').strip("'")
    except EOFError:                        # 管道里没输入了：别甩栈，说清楚
        raise SystemExit("\n  需要你输入但没有读到内容（这一行是空的）。重新双击再来一次。")
    return s or default


def ask_secret(prompt):
    if not sys.stdin.isatty():
        return input(prompt).strip()
    try:
        return getpass.getpass(prompt).strip()
    except Exception:                       # noqa: BLE001 —— 某些终端不支持隐藏输入
        return input(prompt).strip()


WIN_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} \
    | {f"LPT{i}" for i in range(1, 10)}


def slug(s: str) -> str:
    """书名 → 文件夹名。Windows 不允许 <>:"/\|?* 和结尾的点/空格，这里一并处理。"""
    bad = set('<>:"/\\|?*') | {chr(i) for i in range(32)}
    s = "".join(c if (c.isalnum() or c in " -_（）()《》" or c == "　") and c not in bad
                else "_" for c in s).strip(" .")
    s = s[:40].strip(" .")
    if not s:
        return "书"
    return "书_" + s if s.upper().split(".")[0] in WIN_RESERVED else s


def key_path(provider: str) -> str:
    return os.path.join(KEYDIR, provider + ".txt")


def load_saved_key(provider: str) -> str:
    p = key_path(provider)
    if os.path.exists(p):
        try:
            return open(p).read().strip()
        except Exception:                   # noqa: BLE001
            return ""
    return ""


def save_key(provider: str, key: str) -> None:
    os.makedirs(KEYDIR, exist_ok=True)
    p = key_path(provider)
    with open(p, "w") as f:
        f.write(key + "\n")
    try:
        os.chmod(p, 0o600)                  # 只有自己能读
    except Exception:                       # noqa: BLE001 —— Windows 上 chmod 无效，忽略
        pass


def pick_provider(args) -> dict:
    if getattr(args, "provider", None):
        for name, pid, kind, note, need in CHOICES:
            if pid == args.provider:
                return {"name": name, "id": pid, "kind": kind, "note": note, "need": need}
        return {"name": args.provider, "id": args.provider, "kind": "api",
                "note": "", "need": True}

    head(1, "先选一个 AI 帮你翻")
    for i, (name, pid, kind, note, need) in enumerate(CHOICES, 1):
        mark = "要 key" if need else "不要 key"
        say(f"  {i}) {name:<16}{note}（{mark}）")
    say("  0) 退出")
    say()
    say("  不知道选哪个就按回车，默认用 DeepSeek。")
    while True:
        c = ask("  输入编号 [1]: ", "1")
        if c == "0":
            say("\n好，下次再来。")
            raise SystemExit(0)
        if c.isdigit() and 1 <= int(c) <= len(CHOICES):
            name, pid, kind, note, need = CHOICES[int(c) - 1]
            return {"name": name, "id": pid, "kind": kind, "note": note, "need": need}
        say("  没这个编号，输入 1–6 之间的数字。")


def get_key(prov: dict, args) -> str:
    if not prov["need"]:
        return ""
    from . import providers
    env = providers.API_PRESETS.get(prov["id"], ("", "", "", ""))[1]
    key = getattr(args, "key", None) or (os.environ.get(env, "").strip() if env else "")
    if not key:
        key = load_saved_key(prov["id"])
        if key:
            say(f"\n  上次存过 {prov['name']} 的 key，直接用了（想换就删掉 {KEYDIR}）。")
    if not key:
        head(2, f"填 {prov['name']} 的 key")
        say("  key 是一长串字母，在服务商网站后台的「API 密钥」里能生成。")
        say("  粘贴进来按回车就行（屏幕上看不到字，是正常的）。")
        say()
        key = ask_secret("  key: ")
        while not key:
            say("  没读到内容，再试一次（直接右键粘贴，然后回车）。")
            key = ask_secret("  key: ")
    save_key(prov["id"], key)
    return key


def make_engine(prov: dict, key: str, root: str, args):
    from . import engines, providers
    if prov["kind"] == "cli":
        return engines.CLIEngine(prov["id"], getattr(args, "model", None), os.path.abspath(root))
    base, _, model, _ = providers.API_PRESETS.get(prov["id"], ("", "", "", ""))
    base = getattr(args, "base_url", None) or base
    model = getattr(args, "model", None) or model
    return engines.APIEngine(base, key, model)


def test_engine(eng, prov: dict) -> None:
    """连不通就让朋友当场知道，别等翻了一半才报错。"""
    say(f"\n  正在试一下 {prov['name']} 通不通……")
    t = time.time()
    try:
        out = eng.complete("只回复两个字：可用")
    except Exception as e:                  # noqa: BLE001
        msg = str(e)
        say("\n  ✗ 连不上。")
        if "401" in msg or "Unauthorized" in msg or "invalid" in msg.lower():
            say("    原因多半是 key 不对或已过期（复制时少了字符）。")
            say(f"    改法：删掉 {key_path(prov['id'])} 重新跑，粘贴时别带空格。")
        elif "timeout" in msg.lower() or "timed out" in msg.lower():
            say("    原因：网络超时。换个网络，或把代理关掉/打开再试。")
        elif "404" in msg or "model" in msg.lower():
            say(f"    原因：这个模型名它不认（{getattr(eng, 'model', '')}）。")
            say("    改法：加参数指定模型，例如 --model deepseek-chat")
        else:
            say("    原始信息：" + msg[:300])
        raise SystemExit(1)
    say(f"  ✓ 通了（{time.time() - t:.1f} 秒）")


def pick_book(args) -> str:
    if getattr(args, "book", None):
        return args.book
    head(3, "书在哪")
    say("  支持三种：epub（最好）、pdf、txt / markdown。")
    say("  把这几个文件直接拖进这个窗口，路径会自动填上，然后回车。")
    say()
    while True:
        p = ask("  书的路径: ")
        p = os.path.expanduser(p.replace("\\ ", " "))
        if not p:
            say("  还没填。拖进来或者手打路径都行。")
            continue
        if not os.path.isfile(p):
            say(f"  找不到这个文件：{p}")
            continue
        ext = os.path.splitext(p)[1].lower()
        if ext not in (".epub", ".pdf", ".txt", ".md"):
            say(f"  这个格式（{ext}）还不会处理，换 epub / pdf / txt。")
            continue
        return p


def extract_book(path: str, root: str, args) -> dict:
    """三种输入统一成 {chapters, chars, pages}——上层不该关心它是哪种格式。"""
    from . import extract, pdfx
    info = _extract_any(path, root, args)
    info.setdefault("chapters", len([f for f in os.listdir(os.path.join(root, "src"))
                                    if f.endswith(".txt")])
                    if os.path.isdir(os.path.join(root, "src")) else 0)
    info.setdefault("chars", _src_chars(root))
    info.setdefault("pages", 0)
    return info


def _extract_any(path: str, root: str, args) -> dict:
    from . import extract, pdfx
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        try:
            import fitz  # noqa: F401
        except ImportError:
            raise SystemExit("读 PDF 要装一个小库：pip install pymupdf。"
                             "（用安装脚本装过的机器不会碰到这个。）")
        info = pdfx.extract_pdf(path, root, ocr=getattr(args, "ocr", False),
                                pages=getattr(args, "pages", "") or "")
        if info["chars"] < info["pages"] * 40 and not getattr(args, "ocr", False):
            raise SystemExit(
                "这本书是扫描版（整页都是图片，没有文字层），直接读只能得到空页。\n"
                "  两条路：\n"
                "   1) 先装 OCR：brew install tesseract tesseract-lang（Mac）\n"
                "      然后重跑，选项加上 --ocr，先用 --pages 18-27 试十页质量\n"
                "   2) 换一本有文字层的电子书（epub 最稳）")
        return info
    if ext in (".txt", ".md"):
        return extract.from_text(path, root)
    info = extract.write_book(path, chapters=extract.load(path),
                              outdir=os.path.join(root, "src"))
    info.setdefault("chars", _src_chars(root))
    info.setdefault("pages", 0)
    return info


def _src_chars(root: str) -> int:
    d = os.path.join(root, "src")
    if not os.path.isdir(d):
        return 0
    return sum(len(open(os.path.join(d, f), encoding="utf-8").read())
               for f in os.listdir(d) if f.endswith(".txt"))


def _digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_pipeline(book: str, title: str, author: str, prov: dict, key: str, args) -> str:
    from . import epub, extract, report, translate  # noqa: F401

    root = os.path.join(WORK, slug(title))
    identity = {"source": _digest(book), "format": Path(book).suffix.lower(),
                "pages": getattr(args, "pages", "") or "", "ocr": bool(getattr(args, "ocr", False)),
                "max_words": getattr(args, "max_words", 1800)}
    manifest = Path(root) / "workspace.json"
    jobs_path = Path(root) / "jobs.json"
    resumed = os.path.exists(root)
    if resumed:
        if (not manifest.is_file() or not jobs_path.is_file() or not (Path(root) / "book.json").is_file()
                or json.loads(manifest.read_text()) != dict(identity, jobs=_digest(jobs_path))):
            raise SystemExit("工作区来源或切批记录缺失、不匹配。请换一个书名或移走旧工作区后重试。")
        if not getattr(args, "yes", False):
            if ask("  接着做按回车，退出输入 n: ", "").lower().startswith("n"):
                raise SystemExit("请换一个书名或移走旧工作区后重新开始。")
        data = translate.load_jobs(root)
    else:
        os.makedirs(root)
        say("\n  正在从书里取文字……")
        t = time.time()
        try:
            info = extract_book(book, root, args)
        except (Exception, SystemExit, KeyboardInterrupt):
            # 扫描件可能在写入任何文件前要求重试 OCR。只移除本次新建的空目录。
            with suppress(OSError):
                os.rmdir(root)
            raise
        say(f"  取到 {info['chapters']} 章、{info['chars']:,} 字"
            f"（{time.time() - t:.0f} 秒）")
        if info["chars"] < 200:
            raise SystemExit("这本书几乎没取到字，可能文件损坏或者整本都是图片。")
        cfg = {"provider": prov["id"]}
        from . import providers
        if prov["kind"] == "api":
            base, env, model, _ = providers.API_PRESETS.get(prov["id"], ("", "", "", ""))
            cfg.update({"base_url": getattr(args, "base_url", None) or base,
                        "model": getattr(args, "model", None) or model,
                        "api_key_env": env})
        else:
            cfg["model"] = getattr(args, "model", None)
        json.dump(cfg, open(os.path.join(root, "bookgate.json"), "w"),
                  ensure_ascii=False, indent=1)

        data = translate.build_jobs(root, getattr(args, "max_words", 1800))
        if _digest(book) != identity["source"]:
            raise SystemExit("抽取期间原书发生变化，请换一个工作区重试。")
        manifest.write_text(json.dumps(dict(identity, jobs=_digest(jobs_path))))
        n = len(data["jobs"])
        say(f"\n  切成 {n} 批（每批约一千八百字，模型一次能稳稳吃完的量）")
        say("  一次不会跑完就结束：中途关掉窗口也没事，重新双击会接着做。")

    eng = make_engine(prov, key, root, args)
    if not resumed:
        test_engine(eng, prov)
    say(f"\n  开始翻，共 {len(data['jobs'])} 批。屏幕上会一行一批地往下走……")
    say("  （慢是正常的，一本书通常几十分钟到几小时，取决于模型和网速）\n")
    t = time.time()
    stats = translate.run(root, eng, concurrency=getattr(args, "concurrency", 3),
                          glossary={}, max_words=getattr(args, "max_words", 1800))
    ok, fail = stats.get("ok", 0), stats.get("fail", 0)
    say(f"\n  这一轮：新翻好 {ok} 批，之前已有的 {stats.get('skip', 0)} 批，"
        f"被打回 {fail} 批（用时 {time.time() - t:.0f} 秒）")

    if stats.get("quota"):
        raise SystemExit(2)
    if fail or ok + stats.get("skip", 0) != len(data["jobs"]):
        raise SystemExit(1)

    left = 0
    for j in data["jobs"]:
        if not os.path.exists(os.path.join(root, "out", j["id"] + ".md")):
            left += 1
    if left:
        say(f"  还有 {left} 批没过关（多半是模型漏了数字或段落）。")
        say("  再双击一次向导、选同一本书，就只补这些没过的。")
        raise SystemExit(1)

    say("\n  全部过关。正在拼成电子书……")
    chapters = epub.assemble(root, sub="out")
    out = getattr(args, "out", None) or os.path.join(OUT, slug(title) + ".epub")
    info = epub.build(root, out, title, author or "佚名", cover=getattr(args, "cover", None))
    qa = epub.qa(out)
    if not qa["ok"]:
        raise SystemExit(f"电子书体检有问题：{qa.get('problems')}")
    say(f"  ✓ 做好了：{info['path']}")
    say(f"    {info['chapters']} 章、{info['cjk']:,} 个汉字，文件 {info['bytes'] / 1024 / 1024:.1f} MB")
    say(f"    用手机或电脑的阅读器（Apple 图书、微信读书、多看）打开就能看。")
    return out


def open_folder(path: str) -> None:
    import subprocess
    d = os.path.dirname(os.path.abspath(path))
    try:
        if os.name == "nt":
            os.startfile(d)                 # type: ignore[attr-defined] —— explorer 对长路径更挑
        elif sys.platform == "darwin":
            subprocess.run(["open", d], check=False)
    except Exception:                       # noqa: BLE001
        pass


def _console_utf8() -> None:
    """Windows 控制台默认 GBK：中文和框线字符会直接抛错或变乱码。"""
    import subprocess
    if os.name == "nt":
        try:
            subprocess.run(["chcp", "65001"], shell=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:                   # noqa: BLE001
            pass
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[attr-defined]
        except Exception:                   # noqa: BLE001
            pass


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="bookgate wizard", add_help=True,
                                 description="中文向导：选 AI、拖进一本书、出锅")
    ap.add_argument("--book")
    ap.add_argument("--title")
    ap.add_argument("--author", default="")
    ap.add_argument("--provider")
    ap.add_argument("--key")
    ap.add_argument("--model")
    ap.add_argument("--base-url")
    ap.add_argument("--out")
    ap.add_argument("--cover")
    ap.add_argument("--ocr", action="store_true")
    ap.add_argument("--pages", default="")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--max-words", type=int, default=1800)
    ap.add_argument("--yes", action="store_true", help="不提问（脚本用）")
    args = ap.parse_args(argv)
    _console_utf8()

    say()
    say("  ╔══════════════════════════════════════════════════╗")
    say("  ║   bookgate · 中文书翻译助手                      ║")
    say("  ║   翻完会自查：段落、数字、否定、引语，错的重译   ║")
    say("  ╚══════════════════════════════════════════════════╝")

    prov = pick_provider(args)
    key = get_key(prov, args)
    book = pick_book(args)
    if not os.path.isabs(book):
        book = os.path.abspath(book)

    auto = getattr(args, "yes", False) or not sys.stdin.isatty()
    base = os.path.splitext(os.path.basename(book))[0]
    if getattr(args, "title", None):
        title = args.title
    elif auto:
        title = base
    else:
        say(f"\n  书名就用「{base}」，想改现在改，不改按回车。")
        title = ask("  书名: ", base)
    if getattr(args, "author", None):
        author = args.author
    elif auto:
        author = ""
    else:
        say("  作者是谁？留空也行。")
        author = ask("  作者: ", "")

    try:
        out = run_pipeline(book, title, author, prov, key, args)
    except KeyboardInterrupt:
        say("\n\n  你按了停止，活儿留着。下次双击接着做，不会从头再来。")
        return 130
    except SystemExit:
        raise
    except Exception as e:                  # noqa: BLE001 —— 向导的职责是别让人对着栈发呆
        say(f"\n  出错了：{e}")
        say("  想自己看看细节，可以把这个窗口的内容截图发给帮你装的人。")
        return 1

    say()
    say(f"  文件在：{out}")
    if not getattr(args, "yes", False):
        open_folder(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
