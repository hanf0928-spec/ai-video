
"""magi-2（Sand AI，doubao 直连协议）视频生成适配器。

Endpoints（统一 v2/llm Base URL，参照厂商 PDF《magi-2 · 视频生成 API 使用说明》）:
  POST ${base_url}/v2/llm/doubao/contents/generations/tasks        -> submit
  GET  ${base_url}/v2/llm/doubao/contents/generations/tasks/{id}   -> poll
  GET  ${video_url}                                                 -> download（二进制 mp4，1小时有效期）

鉴权: Authorization: Bearer ${token}

请求体 content[] 多模态数组，结构与海螺03基本一致：
  - T2V 文生视频：仅 text（必须显式指定 duration/ratio）
  - I2V 图生视频：text + image_url(role=first_frame[/last_frame])
  - 全模态参考：text + image_url(role=reference_image) / video_url(role=reference_video)
    / audio_url(role=reference_audio)

与海螺03的关键差异：
  - image_url.url 原生支持 `data:<mime>;base64,<数据>` inline，本地文件无需先转公网 URL，
    直接 base64 编码即可送入（本 adapter 不依赖 public_base_url）。
  - 输出固定 1080p；时长 4~30 秒；ratio 枚举与海螺03相同。
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ...core.exceptions import AdapterError
from ...core.logger import logger
from ...services.config_service import ensure_configured
from ..base import VideoAdapter, VideoGenRequest, VideoGenResult


_ALLOWED_RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
_DURATION_MIN, _DURATION_MAX = 4, 30
_IMAGE_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".heic": "image/heic", ".heif": "image/heif",
}


class Magi2Adapter(VideoAdapter):
    name = "magi2"

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        **_: Any,  # 向后兼容：忽略未知参数
    ):
        # 配置来源：仅从 UI 配置的 DB 读取（与 hailuo/seedance 一致）。
        if api_key:
            cfg: dict = {}
        else:
            cfg = ensure_configured("magi2", "api_key", "base_url")
        self.api_key = api_key or cfg.get("api_key") or ""
        # base_url 对应 PDF 中的 "新版统一 Base URL"（不含 /v2/llm 后缀，不带尾部 /）
        self.base_url = (base_url or cfg.get("base_url") or "").rstrip("/")
        self.model = model or cfg.get("model") or "magi-2"
        self._default_duration = int(cfg.get("default_duration") or 5)
        self._default_ratio = str(cfg.get("default_ratio") or "16:9")
        self._default_generate_audio = self._to_bool(cfg.get("default_generate_audio", True))
        self._client = httpx.AsyncClient(timeout=60.0)
        self._download_client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0))

    @staticmethod
    def _to_bool(v: Any) -> bool:
        if isinstance(v, bool):
            return v
        if v is None:
            return True
        return str(v).strip().lower() in ("1", "true", "yes", "y", "on")

    # ---------- helpers ----------
    def _headers(self, *, json_content: bool = True) -> dict:
        if not self.api_key:
            raise AdapterError("magi-2 API Key 未配置，请到「模型配置」页填写")
        if not self.base_url:
            raise AdapterError("magi-2 base_url 未配置，请到「模型配置」页填写统一 Base URL")
        h = {"Authorization": f"Bearer {self.api_key}"}
        if json_content:
            h["Content-Type"] = "application/json"
        return h

    @staticmethod
    def _clamp_duration(d: Any, default: int) -> int:
        try:
            v = int(d) if d is not None else default
        except (TypeError, ValueError):
            v = default
        return max(_DURATION_MIN, min(_DURATION_MAX, v))

    def _normalize_ratio(self, ratio: Optional[str]) -> str:
        r = (ratio or self._default_ratio or "16:9").strip()
        return r if r in _ALLOWED_RATIOS else "16:9"

    @staticmethod
    def _encode_image_data_url(path: str) -> str:
        p = Path(path)
        if not p.exists():
            raise AdapterError(f"image_path 不存在: {p}")
        mime = _IMAGE_MIME.get(p.suffix.lower(), "image/png")
        b64 = base64.b64encode(p.read_bytes()).decode()
        return f"data:{mime};base64,{b64}"

    # ---------- payload ----------
    def _build_content(self, req: VideoGenRequest) -> list[dict]:
        content: list[dict] = [{"type": "text", "text": req.prompt or ""}]
        extra = req.extra or {}

        # 首帧：优先 image_url；否则尝试本地 image_path -> base64 inline（无需公网 URL）
        first_frame_url = req.image_url or extra.get("first_frame_url")
        if not first_frame_url and req.image_path:
            first_frame_url = self._encode_image_data_url(req.image_path)
        if first_frame_url:
            content.append({
                "type": "image_url",
                "image_url": {"url": first_frame_url},
                "role": "first_frame",
            })

        last_frame_url = req.last_frame_url or extra.get("last_frame_url")
        if last_frame_url:
            content.append({
                "type": "image_url",
                "image_url": {"url": last_frame_url},
                "role": "last_frame",
            })

        # 角色一致性等场景可能透传的参考图（本地路径 -> base64 inline；已是 http(s)/data: 则原样使用）
        for ref_img in (extra.get("reference_images") or [])[:9]:
            if not ref_img:
                continue
            url = ref_img
            if not (url.startswith("http://") or url.startswith("https://") or url.startswith("data:")):
                try:
                    url = self._encode_image_data_url(ref_img)
                except AdapterError as e:
                    logger.warning(f"[magi2] reference_image 编码失败，已跳过: {e}")
                    continue
            content.append({
                "type": "image_url",
                "image_url": {"url": url},
                "role": "reference_image",
            })

        if extra.get("reference_video"):
            content.append({
                "type": "video_url",
                "video_url": {"url": extra["reference_video"]},
                "role": "reference_video",
            })
        if extra.get("reference_audio"):
            content.append({
                "type": "audio_url",
                "audio_url": {"url": extra["reference_audio"]},
                "role": "reference_audio",
            })

        return content

    def _build_payload(self, req: VideoGenRequest) -> dict:
        extra = req.extra or {}
        payload: dict[str, Any] = {
            "model": self.model,
            "content": self._build_content(req),
            "duration": self._clamp_duration(req.duration, self._default_duration),
            "ratio": self._normalize_ratio(req.aspect_ratio),
        }
        if req.seed is not None:
            payload["seed"] = req.seed
        generate_audio = extra.get("generate_audio", self._default_generate_audio)
        if generate_audio is not None:
            payload["generate_audio"] = self._to_bool(generate_audio)
        if "enhance_prompt" in extra:
            payload["enhance_prompt"] = bool(extra["enhance_prompt"])
        if extra.get("watermark"):
            payload["watermark"] = True

        reserved = {
            "first_frame_url", "last_frame_url", "reference_images",
            "reference_video", "reference_audio", "generate_audio",
            "enhance_prompt", "watermark",
        }
        for k, v in extra.items():
            if k not in reserved and k not in payload:
                payload[k] = v
        return payload

    # ---------- submit ----------
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10), reraise=True)
    async def submit(self, req: VideoGenRequest) -> VideoGenResult:
        payload = self._build_payload(req)
        logger.info(
            "[magi2] submit prompt='%s...' duration=%s ratio=%s roles=%s",
            (req.prompt or "")[:60],
            payload["duration"],
            payload["ratio"],
            [c.get("role") or c.get("type") for c in payload["content"]],
        )
        url = f"{self.base_url}/v2/llm/doubao/contents/generations/tasks"
        r = await self._client.post(url, headers=self._headers(), json=payload)
        if r.status_code != 200:
            raise AdapterError(f"magi-2 submit failed: HTTP {r.status_code} body={r.text[:300]}")
        data = r.json()
        task_id = data.get("id")
        if not task_id:
            raise AdapterError(f"magi-2 missing id in response: {data}")
        logger.info(f"[magi2] submit OK task_id={task_id}")
        return VideoGenResult(task_id=str(task_id), status="pending", raw=data)

    # ---------- query ----------
    async def query(self, task_id: str) -> VideoGenResult:
        url = f"{self.base_url}/v2/llm/doubao/contents/generations/tasks/{task_id}"
        r = await self._client.get(url, headers=self._headers(json_content=False))
        if r.status_code != 200:
            raise AdapterError(f"magi-2 query failed: {r.status_code} {r.text}")
        data = r.json()
        raw_status = (data.get("status") or "queued").lower()
        status_map = {
            "queued": "pending",
            "running": "running",
            "succeeded": "success",
            "failed": "failed",
            "expired": "failed",
            "cancelled": "failed",
        }
        status = status_map.get(raw_status, "running")

        res = VideoGenResult(task_id=task_id, status=status, raw=data)
        if status == "success":
            res.video_url = (data.get("content") or {}).get("video_url")
            dur = data.get("duration")
            if dur is not None:
                try:
                    res.duration = float(dur)
                except (TypeError, ValueError):
                    pass
        elif status == "failed":
            err = data.get("error") or {}
            res.message = err.get("message") or f"failed (status={raw_status})"
        return res

    # ---------- download ----------
    async def download(self, result: VideoGenResult, dest: str) -> str:
        if not result.video_url:
            raise AdapterError("no video_url to download")
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        logger.info(f"[magi2] downloading task={result.task_id} -> {p}")
        # PDF: 下载接口也需要带 Authorization 头（签名链接有效期 1 小时）
        async with self._download_client.stream(
            "GET", result.video_url, headers=self._headers(json_content=False)
        ) as r:
            r.raise_for_status()
            with p.open("wb") as f:
                async for chunk in r.aiter_bytes(1024 * 64):
                    f.write(chunk)
        result.local_path = str(p)
        size_mb = p.stat().st_size / 1024 / 1024
        logger.info(f"[magi2] downloaded {size_mb:.1f}MB -> {p}")
        return str(p)
