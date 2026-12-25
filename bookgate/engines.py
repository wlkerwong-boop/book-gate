#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.engines —— 把"谁来翻"和"怎么翻"解耦。

支持三类执行器：
  cli   —— 本机已登录的编码 agent（codex / gemini-cli 风格的 agy / kimi），零 API key
  api   —— 任何 OpenAI 兼容接口（DeepSeek、DashScope、vLLM、Ollama…）
  任意命令 —— 只要它读 stdin、写 stdout

引擎只负责把一段 prompt 变成文本；质量由 gates 兜底，所以换引擎不改流水线。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.request

NO_TOOLS = "严禁使用任何工具或联网查证。只做文本处理，直接输出结果，不要解释、不要代码块标记。\n\n"


def _strip_fence(s: str) -> str:
    s = re.sub(r"^\s*```[a-zA-Z]*\s*\n", "", s or "", flags=re.M)
    s = re.sub(r"\n\s*```\s*$", "", s)
    # 有些 CLI 会带会话尾巴和项目符号
    s = re.sub(r"^\s*To resume this session:.*$", "", s, flags=re.M)
    s = re.sub(r"^\s*[•·]\s?", "", s, flags=re.M)
    return s.strip()


QUOTA_ERROR = re.compile(r"usage limit|rate limit|quota exceeded|too many requests", re.I)


class QuotaExceeded(RuntimeError):
    """引擎请求额度已耗尽。"""


class Engine:
    name = "base"

    def complete(self, prompt: str) -> str:  # pragma: no cover - interface
        raise NotImplementedError


class CLIEngine(Engine):
    """codex / agy / kimi 这类本机 CLI。默认给它们加"不许调工具"的前缀。"""

    TEMPLATES = {
        "codex": ["codex", "exec", "-s", "read-only", "--skip-git-repo-check",
                  "--ephemeral", "-C", "{workdir}", "-o", "{tmp}", "-"],
        "agy": ["agy", "-p", "{prompt}", "--mode", "plan"],
        "kimi": ["kimi", "-p", "{prompt}"],
    }

    def __init__(self, kind: str, model: str | None = None, workdir: str = ".", no_tools: bool = True):
        self.kind = kind
        self.model = model
        self.workdir = workdir
        self.no_tools = no_tools
        self.name = f"{kind}:{model or 'default'}"

    def complete(self, prompt: str) -> str:
        prompt = (NO_TOOLS if self.no_tools else "") + prompt
        tpl = list(self.TEMPLATES[self.kind])
        if self.model and self.kind == "codex":
            tpl = tpl[:2] + ["-m", self.model] + tpl[2:]
        if self.model and self.kind in ("agy", "kimi"):
            tpl += ["--model", self.model] if self.kind == "agy" else []
        if tpl[-1] == "-":
            with tempfile.TemporaryDirectory(dir=self.workdir) as tmpdir:
                tmp = os.path.abspath(os.path.join(tmpdir, "output.txt"))
                cmd = [t.replace("{workdir}", self.workdir).replace("{tmp}", tmp) for t in tpl]
                r = subprocess.run(cmd, input=prompt, capture_output=True, encoding="utf-8", timeout=1800)
                out = r.stdout
                if os.path.isfile(tmp):
                    with open(tmp, encoding="utf-8") as f:
                        out = f.read()
        else:
            cmd = [t.replace("{prompt}", prompt) for t in tpl]
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=1800)
            out = r.stdout
        if r.returncode:
            if any(QUOTA_ERROR.search(stream or "") for stream in (out, r.stdout, r.stderr)):
                raise QuotaExceeded()
            raise RuntimeError(f"{self.kind} 退出码 {r.returncode}")
        return _strip_fence(out)


class APIEngine(Engine):
    """OpenAI 兼容接口。base_url 形如 https://api.example.com/v1。"""

    def __init__(self, base_url: str, api_key: str, model: str, temperature: float = 0.3, timeout: int = 600):
        self.base_url = base_url.rstrip("/")
        self.api_key = (api_key or "").strip().split()[0] if api_key else ""
        self.model = model
        self.temperature = temperature
        self.timeout = timeout
        self.name = f"api:{model}"

    def complete(self, prompt: str) -> str:
        body = json.dumps({
            "model": self.model,
            "temperature": self.temperature,
            "messages": [{"role": "user", "content": prompt}],
        }).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.api_key},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read())
        return _strip_fence(data["choices"][0]["message"]["content"])


def from_config(cfg: dict, workdir: str = ".") -> Engine:
    backend = cfg.get("backend", "cli")
    if backend == "api":
        key = cfg.get("api_key_env", "OPENAI_API_KEY")
        return APIEngine(cfg["base_url"], os.environ.get(key, ""), cfg["model"],
                         float(cfg.get("temperature", 0.3)))
    return CLIEngine(cfg.get("cli", "codex"), cfg.get("model"), workdir, bool(cfg.get("no_tools", True)))
