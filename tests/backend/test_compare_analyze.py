
"""compare_analyze 的 URL 归一化与错误上报测试。

405 的典型成因：把 base_url 填成了完整 endpoint，导致拼成
`.../chat/completions/chat/completions`，或落到只接受 GET 的页面上。
这里锁定三种情况：
1. base_url 已经是完整 endpoint 时不能重复拼接；
2. 尾部斜杠 / 多余空白要被清理；
3. 失败时要能拿到真实原因（含 URL 与响应体片段），而不是只有状态码。
"""
from __future__ import annotations

import pytest

from backend.app.pipelines.compare_analyze import _normalize_chat_url


@pytest.mark.parametrize(
    "base,expected",
    [
        # 正常 base_url
        ("https://openrouter.ai/api/v1", "https://openrouter.ai/api/v1/chat/completions"),
        # 尾部斜杠
        ("https://openrouter.ai/api/v1/", "https://openrouter.ai/api/v1/chat/completions"),
        # 用户直接粘贴了完整 endpoint（原实现会拼成 .../completions/chat/completions）
        (
            "https://openrouter.ai/api/v1/chat/completions",
            "https://openrouter.ai/api/v1/chat/completions",
        ),
        # 完整 endpoint + 尾部斜杠
        (
            "https://api.deepseek.com/v1/chat/completions/",
            "https://api.deepseek.com/v1/chat/completions",
        ),
        # 前后空白
        ("  https://x.com/v1  ", "https://x.com/v1/chat/completions"),
        # 无 /v1 前缀也要可用
        ("http://127.0.0.1:8000", "http://127.0.0.1:8000/chat/completions"),
    ],
)
def test_normalize_chat_url(base, expected):
    assert _normalize_chat_url(base) == expected


def test_normalize_chat_url_is_idempotent():
    once = _normalize_chat_url("https://x.com/v1")
    assert _normalize_chat_url(once) == once


@pytest.mark.parametrize(
    "status,expected_fragment",
    [
        (405, "不接受 POST"),
        (404, "路径不存在"),
        (401, "鉴权失败"),
        (403, "无权限"),
        (500, "HTTP 500"),
    ],
)
def test_error_message_explains_status(monkeypatch, status, expected_fragment):
    """405 等状态码必须给出可执行的排查方向，而不是只丢一个数字。"""
    import asyncio

    from backend.app.pipelines import compare_analyze as mod

    class _Resp:
        status_code = status
        text = "upstream said no"

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            return _Resp()

    monkeypatch.setattr(mod.httpx, "AsyncClient", lambda **kw: _Client())
    monkeypatch.setattr(mod, "get_config", lambda p: {
        "api_key": "k", "base_url": "https://x.com/v1", "model": "m",
    })
    monkeypatch.setattr(mod, "probe_video_info", lambda p: {})
    monkeypatch.setattr(mod, "extract_frames", lambda p, n=4: [])

    out = asyncio.run(mod.analyze_compare("p", {"magi2": {"status": "success", "video_path": "/tmp/x.mp4"}}))
    assert expected_fragment in out["error"]
    assert "url=https://x.com/v1/chat/completions" in out["error"]
