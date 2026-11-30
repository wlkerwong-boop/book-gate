"""引擎预设：证明"换后端只改一个词"，且不会把别人的 key 硬编码进去。"""
import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bookgate import providers


def test_preset_resolves_base_and_model(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    r = providers.resolve("deepseek")
    assert r["base_url"].startswith("https://api.deepseek.com")
    assert r["model"] == "deepseek-chat"
    assert r["api_key"] == "sk-test"


def test_local_preset_needs_no_key():
    r = providers.resolve("ollama")
    assert r["kind"] == "api" and "127.0.0.1" in r["base_url"]
    assert r["api_key"] == ""


def test_config_file_overrides_preset():
    d = tempfile.mkdtemp()
    json.dump({"provider": "ollama", "base_url": "http://127.0.0.1:8099/v1", "model": "mock"},
              open(os.path.join(d, "bookgate.json"), "w"))
    r = providers.resolve("ollama", d)
    assert r["base_url"] == "http://127.0.0.1:8099/v1" and r["model"] == "mock"


def test_cli_preset_returns_kind_cli():
    assert providers.resolve("codex")["kind"] == "cli"


def test_unknown_provider_fails_loudly():
    with pytest.raises(SystemExit) as e:
        providers.resolve("no-such-provider")
    assert "未知 provider" in str(e.value)


def test_no_key_leaves_key_empty_instead_of_guessing(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert providers.resolve("openai")["api_key"] == ""
