#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一个假的 OpenAI 兼容服务：证明"换任何后端都能跑"，也让 CI 不用联网。

    python3 bench/mock_server.py --port 8099
    bookgate translate --root /tmp/x --provider ollama --base-url http://127.0.0.1:8099/v1 --model mock

它按提示词里的「共 N 段」返回 N 段中文，字数够过闸门；不做真翻译。
用途只有两个：验证引擎链路、验证 offine 端到端。
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

FILLER = ("这是一段用来验证链路的占位译文，它不含数字，也不打算冒充真正的翻译，"
          "只求长度足以通过字数比例检查、段落数与输入严格一致，"
          "好让人看清整条链路——抽取、切批、翻译、闸门、出书、体检——是不是都通了。")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):                                   # noqa: N802
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        prompt = body.get("messages", [{}])[-1].get("content", "")
        src = prompt.split("【原文】")[-1]
        src_paras = [x.strip() for x in re.split(r"\n\s*\n", src) if x.strip()]
        m = re.search(r"共\s*(\d+)\s*段", prompt)
        k = int(m.group(1)) if m else (len(src_paras) or 3)
        src_paras = (src_paras + [""] * k)[:k]
        UNIT = "这是占位译文，用来验证链路是否打通。"

        def size(sp):
            words = len(re.findall(r"[A-Za-z][A-Za-z'\-]+", sp)) or max(4, len(sp) // 2)
            need = max(1, int(words * 1.7))
            body = (UNIT * (need // len(UNIT) + 1))[:need]
            extra = ""
            if '"' in sp or "“" in sp:
                extra += "他说“这一句是占位引语”。"
            if re.search(r"\b(not|never|no|nothing|without|hardly)\b", sp, re.I):
                extra += "原文这里的否定没有丢。"
            nums = re.findall(r"\d[\d,\.]*", sp)
            if nums and not re.search(r"\d", body):
                extra += "原文里的数字：" + "、".join(nums[:8]) + "。"
            return body + extra

        content = "\n\n".join(size(sp) for sp in src_paras)
        out = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):                           # 安静点
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    a = ap.parse_args()
    print(f"mock OpenAI 服务在 http://127.0.0.1:{a.port}/v1", flush=True)
    HTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
