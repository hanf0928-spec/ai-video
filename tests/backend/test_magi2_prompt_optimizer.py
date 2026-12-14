
"""magi2_prompt_optimizer 的行为测试。

对比生成里 magi2 会额外走一次"按官方指南优化提示词"的 LLM 调用。核心约束：
1. 优化失败（LLM 未配置 / 网络异常 / 返回空）必须静默回退到 None，
   调用方据此继续用原始提示词生成，不能让对比任务因为优化失败而挂掉；
2. 优化结果要清理模型常加的前缀/引号包裹；
3. 优化结果与原文完全相同时不应当展示为"已优化"。
"""
from __future__ import annotations

import pytest

from backend.app.pipelines import magi2_prompt_optimizer as mod


class _FakeLLM:
    def __init__(self, *, text: str | None = None, raise_on_chat: Exception | None = None):
        self._text = text
        self._raise = raise_on_chat

    async def chat(self, messages, **kwargs):
        if self._raise:
            raise self._raise
        return self._text


@pytest.mark.asyncio
async def test_empty_prompt_returns_none(monkeypatch):
    monkeypatch.setattr(mod, "LLMAdapter", lambda: _FakeLLM(text="不该被调用"))
    assert await mod.optimize_magi2_prompt("") is None
    assert await mod.optimize_magi2_prompt("   ") is None


@pytest.mark.asyncio
async def test_llm_construction_failure_returns_none(monkeypatch):
    def _boom():
        raise RuntimeError("api_key 未配置")
    monkeypatch.setattr(mod, "LLMAdapter", _boom)
    assert await mod.optimize_magi2_prompt("女孩在雨中奔跑") is None


@pytest.mark.asyncio
async def test_chat_exception_falls_back_to_none(monkeypatch):
    monkeypatch.setattr(mod, "LLMAdapter", lambda: _FakeLLM(raise_on_chat=RuntimeError("timeout")))
    out = await mod.optimize_magi2_prompt("女孩在雨中奔跑")
    assert out is None


@pytest.mark.asyncio
async def test_successful_optimization_strips_prefix_and_quotes(monkeypatch):
    monkeypatch.setattr(
        mod, "LLMAdapter",
        lambda: _FakeLLM(text='优化后的提示词："一个女孩在暴雨中的东京街头奔跑，霓虹灯反射在积水里"'),
    )
    out = await mod.optimize_magi2_prompt("女孩在雨中奔跑")
    assert out == "一个女孩在暴雨中的东京街头奔跑，霓虹灯反射在积水里"


@pytest.mark.asyncio
async def test_identical_output_is_treated_as_not_optimized(monkeypatch):
    raw = "女孩在雨中奔跑"
    monkeypatch.setattr(mod, "LLMAdapter", lambda: _FakeLLM(text=raw))
    assert await mod.optimize_magi2_prompt(raw) is None


@pytest.mark.asyncio
async def test_empty_llm_response_returns_none(monkeypatch):
    monkeypatch.setattr(mod, "LLMAdapter", lambda: _FakeLLM(text="   "))
    assert await mod.optimize_magi2_prompt("女孩在雨中奔跑") is None


@pytest.mark.asyncio
async def test_has_reference_image_hint_is_forwarded(monkeypatch):
    captured = {}

    class _Spy(_FakeLLM):
        async def chat(self, messages, **kwargs):
            captured["messages"] = messages
            return "改写后的内容和原文不同"

    monkeypatch.setattr(mod, "LLMAdapter", lambda: _Spy())
    await mod.optimize_magi2_prompt("女孩在雨中奔跑", duration=15, aspect_ratio="9:16", has_reference_image=True)
    user_msg = captured["messages"][1]["content"]
    assert "是否提供了参考图" in user_msg and "是" in user_msg
    assert "15" in user_msg and "9:16" in user_msg
