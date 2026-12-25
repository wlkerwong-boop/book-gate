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
import urllib.error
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
_CLI_QUOTA_ERROR = re.compile(
    r"insufficient[_ ]quota|insufficient balance|quota exhausted|out of credits|余额不足|额度不足|配额不足",
    re.I,
)
_CLI_AUTH_ERROR = re.compile(
    r"not (?:logged|signed) in|(?:log[ -]?in|sign[ -]in|authentication) required|"
    r"please (?:log[ -]?in|sign[ -]in)|unauthori[sz]ed|unauthenticated|"
    r"(?:http|status(?: code)?)\s*:?\s*401\b|未登录|请(?:先)?登录",
    re.I,
)
_REFUSED_ERROR = re.compile(r"connection refused|econnrefused|连接被拒绝", re.I)
QUOTA_HINT = "模型额度不足或请求过于频繁。请到服务商后台检查余额和配额，或等限流解除后重试。"
_REFUSED_HINT = "连接被拒绝。若用本地模型，请先启动模型服务。检查 --base-url 的地址和端口后重试。"


class QuotaExceeded(RuntimeError):
    """引擎请求额度已耗尽。"""


class EngineError(RuntimeError):
    """已转换成可直接显示的引擎错误。"""


def error_hint(error: BaseException) -> str:
    """根据错误类型给出操作建议，避免回显命令行、请求地址和服务商原文。"""
    if isinstance(error, QuotaExceeded):
        return QUOTA_HINT
    if isinstance(error, EngineError):
        return str(error)
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return "API 认证或授权失败。请检查服务商后台的 API 密钥和模型权限，更新配置后重试。"
        if error.code == 404:
            return "找不到模型或 API 接口。请核对 --model 和 --base-url 后重试。"
        return f"模型服务返回错误（HTTP {error.code}）。请检查服务状态和配置后重试。"
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, ConnectionRefusedError) or (
            isinstance(error, urllib.error.URLError) and _REFUSED_ERROR.search(str(reason))):
        return _REFUSED_HINT
    if isinstance(reason, (TimeoutError, subprocess.TimeoutExpired)):
        return "请求模型超时。请检查网络、代理或模型服务是否正常，再重试。"
    if isinstance(error, urllib.error.URLError):
        return "无法连接模型服务。请检查网络、代理和 --base-url 后重试。"
    if isinstance(error, FileNotFoundError) and error.filename in CLIEngine.TEMPLATES:
        return f"找不到 {error.filename} 命令。请先安装该引擎，确认终端能运行它后重试。"
    return "处理失败。请检查输入文件、输出目录和引擎配置后重试。"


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
            details = "\n".join(stream for stream in (out, r.stdout, r.stderr) if stream)
            if _CLI_AUTH_ERROR.search(details):
                raise EngineError(f"{self.kind} 未登录或登录已过期。请在终端打开 {self.kind}，完成登录后重试。")
            if QUOTA_ERROR.search(details) or _CLI_QUOTA_ERROR.search(details):
                raise QuotaExceeded()
            if _REFUSED_ERROR.search(details):
                raise EngineError(_REFUSED_HINT)
            raise EngineError(f"{self.kind} 启动或请求失败。请在终端检查引擎能否运行、是否已登录，再重试。")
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
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as error:
            if error.code in (402, 429):
                raise QuotaExceeded() from error
            if error.code == 403 and b"AllocationQuota." in error.read(8192):
                raise QuotaExceeded() from error
            raise
        return _strip_fence(data["choices"][0]["message"]["content"])


def from_config(cfg: dict, workdir: str = ".") -> Engine:
    backend = cfg.get("backend", "cli")
    if backend == "api":
        key = cfg.get("api_key_env", "OPENAI_API_KEY")
        return APIEngine(cfg["base_url"], os.environ.get(key, ""), cfg["model"],
                         float(cfg.get("temperature", 0.3)))
    return CLIEngine(cfg.get("cli", "codex"), cfg.get("model"), workdir, bool(cfg.get("no_tools", True)))
