
"""Adapter factory + registry."""
from __future__ import annotations

from typing import Literal

from ..core.exceptions import AdapterError
from .base import VideoAdapter, VideoGenRequest, VideoGenResult
from .hailuo import HailuoAdapter
from .seedance import SeedanceAdapter
from .magi2 import Magi2Adapter
from .maas import MaasVideoAdapter
from .tts import TTSAdapter
from .llm import LLMAdapter


# 视频生成后端 key：
#   hailuo      = 腾讯 EdgeOne 网关版 H3（满血版+IR 走路径后缀）
#   minimax_h3  = 官方 MiniMax H3（走 MaaS 平台）
#   seedance2   = Seedance 2.0（走 MaaS 平台）
#   seedance25  = Seedance 2.5（走 MaaS 平台）
#   seedance    = 旧版直连火山 Ark（保留兼容）
#   magi2       = sand.ai MAGI-2
VideoBackend = Literal[
    "hailuo", "minimax_h3", "seedance2", "seedance25", "seedance", "magi2",
]

# 「模型对比」页固定展示的 5 个模型（按展示顺序）
COMPARE_BACKENDS: list[str] = ["magi2", "seedance2", "seedance25", "hailuo", "minimax_h3"]

BACKEND_LABELS: dict[str, str] = {
    "hailuo":     "腾讯H3 (EdgeOne)",
    "minimax_h3": "官方H3 (MiniMax)",
    "seedance2":  "Seedance 2.0",
    "seedance25": "Seedance 2.5",
    "seedance":   "Seedance 2 (Ark 直连)",
    "magi2":      "MAGI-2 (Sand AI)",
}


def get_video_adapter(backend: VideoBackend) -> VideoAdapter:
    if backend == "hailuo":
        return HailuoAdapter()
    if backend == "seedance":
        return SeedanceAdapter()
    if backend == "magi2":
        return Magi2Adapter()
    if backend in ("minimax_h3", "seedance2", "seedance25"):
        return MaasVideoAdapter(backend)
    raise AdapterError(f"unknown video backend: {backend}")


def get_tts_adapter() -> TTSAdapter:
    return TTSAdapter()


def get_llm_adapter() -> LLMAdapter:
    return LLMAdapter()


__all__ = [
    "VideoAdapter",
    "VideoGenRequest",
    "VideoGenResult",
    "HailuoAdapter",
    "SeedanceAdapter",
    "Magi2Adapter",
    "MaasVideoAdapter",
    "TTSAdapter",
    "LLMAdapter",
    "VideoBackend",
    "COMPARE_BACKENDS",
    "BACKEND_LABELS",
    "get_video_adapter",
    "get_tts_adapter",
    "get_llm_adapter",
]
