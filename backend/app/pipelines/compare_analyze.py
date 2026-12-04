
"""模型对比结果的多维度 LLM 视觉分析。

把各后端生成的视频抽取关键帧（+ 时长/分辨率/音轨等元数据）一起喂给视觉大模型，
从 视频质量 / 角色形象 / 环境细节 / 背景配音 / 耗时时长 五个维度产出结构化对比报告。

复用「模型配置 -> VLM OCR」已配置的视觉大模型（该 provider 本就是为"云端视觉大模型"场景
设计，这里只是换一个系统提示词，不需要用户额外配置新的 provider）。
"""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from ..adapters.llm.adapter import LLMAdapter
from ..core.logger import logger
from ..services.config_service import get_config
from ..utils import extract_frames, normalize_chat_url, probe_video_info


BACKEND_LABEL = {
    "hailuo": "腾讯H3 (EdgeOne)",
    "minimax_h3": "官方H3 (MiniMax)",
    "seedance2": "Seedance 2.0",
    "seedance25": "Seedance 2.5",
    "magi2": "MAGI-2 (Sand AI)",
}


def _normalize_chat_url(base_url: str) -> str:
    """向后兼容的别名，实际实现在 utils，供连接测试复用。"""
    return normalize_chat_url(base_url)

SYSTEM_PROMPT = """\
你是一名专业的 AI 视频生成效果评测师。接下来会给你同一个提示词分别投给多个视频生成模型后产出的
关键帧截图（每个模型若干张，按时间先后顺序排列）以及各模型的生成元数据（实际生成耗时、视频时长、
分辨率、是否含音轨、文件大小）。请从以下 5 个维度逐一对比每个模型（用 backend key 作为对象的 key）：

1. video_quality：画面清晰度、流畅度、是否有明显伪影/闪烁/变形/失真
2. character_consistency：角色/主体形象在镜头内的一致性与稳定性（是否崩坏、是否贴合提示词描述）
3. environment_detail：背景/环境细节的丰富度、与提示词的贴合程度
4. audio：背景配音/音效——你只能看到图像看不到声音，只能依据"是否含音轨"等元数据推断，
   请在评价文字中明确说明"仅依据元数据判断，未实际听取音频内容"这一局限，不要编造具体声音内容
5. generation_time：实际生成耗时对比（数值越小通常体验越好，但不是唯一评判标准，可结合画质综合判断）

请只输出严格的 JSON，不要输出任何其他说明文字或 Markdown 代码围栏，结构如下（<backend_key> 替换为
实际传入的 backend key，如 hailuo / magi2）：
{
  "dimensions": {
    "video_quality": {"<backend_key>": "该模型在此维度的简要评价(1~2句)", "winner": "<backend_key 或 tie>"},
    "character_consistency": {"<backend_key>": "...", "winner": "..."},
    "environment_detail": {"<backend_key>": "...", "winner": "..."},
    "audio": {"<backend_key>": "...", "winner": "..."},
    "generation_time": {"<backend_key>": "...", "winner": "..."}
  },
  "overall_winner": "<backend_key 或 tie>",
  "summary": "一句话总结，给出整体推荐理由"
}
"""


async def analyze_compare(prompt: str, slots: dict) -> dict:
    """slots: {backend: {status, video_path, elapsed_seconds, ...}}；只分析 status==success 的条目。"""
    ok = {b: s for b, s in slots.items() if s.get("status") == "success" and s.get("video_path")}
    if not ok:
        return {"error": "没有成功生成的视频可供分析"}

    cfg = get_config("vlm_ocr")
    api_key = cfg.get("api_key") or ""
    base_url = (cfg.get("base_url") or "").rstrip("/")
    model = cfg.get("model") or ""
    if not api_key or not base_url:
        return {"error": "视觉大模型（「模型配置」->「VLM OCR」）未配置 api_key/base_url，无法进行视频对比分析"}

    content: list[dict] = [
        {"type": "text", "text": f"原始提示词：{prompt}\n\n下面依次给出各模型的生成元数据与关键帧截图："}
    ]

    meta_lines = []
    for backend, slot in ok.items():
        label = BACKEND_LABEL.get(backend, backend)
        video_path = slot["video_path"]
        info = probe_video_info(video_path)
        meta_lines.append(
            f"- {label}（key={backend}）：实际生成耗时 {slot.get('elapsed_seconds', '?')}s，"
            f"视频时长 {info.get('duration', 0):.1f}s，分辨率 {info.get('width')}x{info.get('height')}，"
            f"是否含音轨 {'是' if info.get('has_audio') else '否'}，文件大小 {info.get('size_bytes', 0) / 1024 / 1024:.1f}MB"
        )
    content.append({"type": "text", "text": "\n".join(meta_lines)})

    for backend, slot in ok.items():
        label = BACKEND_LABEL.get(backend, backend)
        content.append({"type": "text", "text": f"\n===== {label}（key={backend}）关键帧 ====="})
        frames = extract_frames(slot["video_path"], n=4)
        for fp in frames:
            try:
                b64 = base64.b64encode(Path(fp).read_bytes()).decode()
            except OSError as e:
                logger.warning(f"[compare_analyze] 读取关键帧失败 {fp}: {e}")
                continue
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
        "max_tokens": 2048,
        "temperature": 0.3,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    url = _normalize_chat_url(base_url)
    async with httpx.AsyncClient(timeout=120.0) as c:
        try:
            r = await c.post(url, headers=headers, json=payload)
        except httpx.HTTPError as e:
            logger.error(f"[compare_analyze] LLM 请求异常 url={url}: {e}")
            return {"error": f"LLM 分析请求异常: {type(e).__name__}"}
    if r.status_code != 200:
        # 完整记录 URL 与响应体：405 多为 base_url 配错（见 normalize_chat_url 注释）
        logger.error(
            f"[compare_analyze] LLM 调用失败 url={url} model={model} "
            f"HTTP {r.status_code} {r.text[:300]}"
        )
        if r.status_code == 405:
            reason = "路径存在但不接受 POST，通常是 base_url 填成了非 chat 端点（应填 OpenAI 兼容的 /v1 根地址）"
        elif r.status_code == 404:
            reason = "路径不存在，通常是 base_url 少写或多写了 /v1，或该服务不提供 chat/completions"
        elif r.status_code == 401:
            reason = "鉴权失败，检查 api_key 是否有效"
        elif r.status_code == 403:
            reason = "无权限，检查 key 的可用范围或账户额度"
        else:
            reason = None
        detail = f"：{reason}" if reason else ""
        return {"error": f"LLM 分析请求失败: HTTP {r.status_code}{detail}（url={url}）"}

    data = r.json()
    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError):
        return {"error": f"LLM 响应格式异常: {data}"}

    try:
        result = LLMAdapter._safe_parse_json(text)  # noqa: SLF001 (复用其健壮的 JSON 修复逻辑)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[compare_analyze] JSON 解析失败，回退为纯文本摘要: {e}")
        result = {"summary": text.strip()}
    return result
