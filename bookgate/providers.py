#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bookgate.providers —— 引擎预设：让"换个模型"只改一个词。

为什么要这一层：早期版本把引擎写死成 codex / kimi / DeepSeek 三个，
别人克隆下来第一件事就是改代码——这不是工具，是我的私人脚本。

现在分两类：
- **api 类**：任何 OpenAI 兼容接口（OpenAI、DeepSeek、Kimi、智谱、通义、OpenRouter、
  Ollama、LM Studio、vLLM…）。只有 base_url + key + model 三个参数不同。
- **cli 类**：本机已登录的编码 agent（codex / kimi / agy），不需要 key。

优先级：命令行 > 配置文件（bookgate.json）> 环境变量 > 预设默认值。
"""
from __future__ import annotations

import json
import os

# name -> (base_url, key_env, default_model, 备注)
API_PRESETS: dict[str, tuple[str, str, str, str]] = {
    "openai":     ("https://api.openai.com/v1",        "OPENAI_API_KEY",    "gpt-4o-mini",      "官方，最贵"),
    "deepseek":   ("https://api.deepseek.com/v1",      "DEEPSEEK_API_KEY",  "deepseek-chat",    "中文强，便宜"),
    "moonshot":   ("https://api.moonshot.cn/v1",       "MOONSHOT_API_KEY",  "kimi-k2-turbo",    "Kimi（月之暗面）"),
    "zhipu":      ("https://open.bigmodel.cn/api/paas/v4", "ZHIPU_API_KEY", "glm-4-plus",       "智谱 GLM"),
    "qwen":       ("https://dashscope.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY", "qwen-plus", "通义千问"),
    "openrouter": ("https://openrouter.ai/api/v1",     "OPENROUTER_API_KEY", "anthropic/claude-3.5-sonnet", "一个 key 通吃各家"),
    "ollama":     ("http://127.0.0.1:11434/v1",        "",                  "qwen2.5:14b",      "本地跑，不联网、不要 key"),
    "lmstudio":   ("http://127.0.0.1:1234/v1",         "",                  "local-model",      "本地 GUI，不要 key"),
    "vllm":       ("http://127.0.0.1:8000/v1",         "",                  "your-model",       "自建推理服务"),
}

CLI_PRESETS = {
    "codex": "本机已登录的 Codex CLI（慢但守规矩）",
    "kimi": "本机已登录的 Kimi CLI",
    "agy": "本机已登录的 Antigravity（Gemini）",
}

CONFIG_NAMES = ("bookgate.json", ".bookgate.json")


def find_config(start: str = ".") -> str | None:
    d = os.path.abspath(start)
    for _ in range(4):                       # 向上找四层，够覆盖项目内嵌用法
        for n in CONFIG_NAMES:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    home = os.path.join(os.path.expanduser("~"), ".bookgate.json")
    return home if os.path.exists(home) else None


def load_config(path: str | None = None) -> dict:
    """path 可以是配置文件，也可以是项目目录（内部再往上找）。"""
    if path and os.path.isdir(path):
        path = find_config(path)
    p = path or find_config()
    if not p or not os.path.isfile(p):
        return {}
    try:
        return json.load(open(p))
    except Exception:                        # noqa: BLE001 —— 配置文件坏了不该让翻译崩
        return {}


def describe() -> str:
    lines = ["【API 类：任何 OpenAI 兼容接口，只需要 base_url + key + model】"]
    for k, (base, env, model, note) in API_PRESETS.items():
        need = f"环境变量 {env}" if env else "不需要 key"
        lines.append(f"  {k:11s} {note:22s} {model:28s} {need}")
    lines += ["", "【CLI 类：本机已登录，不需要 key】"]
    for k, note in CLI_PRESETS.items():
        lines.append(f"  {k:11s} {note}")
    lines += ["", "用法：bookgate translate --root mybook --provider deepseek",
              "      bookgate translate --root mybook --provider ollama --model qwen2.5:32b",
              "自定义：bookgate translate --root mybook --engine api \\",
              "        --base-url http://x/v1 --api-key-env MY_KEY --model y"]
    return "\n".join(lines)


def resolve(provider: str, root: str = ".", model: str | None = None,
            base_url: str | None = None, key_env: str | None = None) -> dict:
    """把 --provider 解析成 {kind, base_url, api_key, model}，命令行参数优先。"""
    cfg = load_config(root)
    if provider in CLI_PRESETS:
        return {"kind": "cli", "cli": provider, "model": model or cfg.get("model")}

    if provider in API_PRESETS:
        base, env, default_model, _ = API_PRESETS[provider]
        base = base_url or cfg.get("base_url") or base
        mdl = model or cfg.get("model") or default_model
        key = ""
        for e in [key_env, cfg.get("api_key_env"), env]:
            if e and os.environ.get(e):
                key = os.environ[e].strip().split()[0]
                break
        return {"kind": "api", "base_url": base, "api_key": key, "model": mdl,
                "key_env": key_env or cfg.get("api_key_env") or env}

    raise SystemExit(f"未知 provider：{provider}\n\n" + describe())
