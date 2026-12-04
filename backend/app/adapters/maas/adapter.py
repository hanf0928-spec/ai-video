"""MaaS 平台（model.dflop.top / api.dflop.top）统一视频生成适配器。

一份代码同时服务三个后端：官方 H3（MiniMax）、Seedance 2.0、Seedance 2.5，
差异仅在 config 里的 model ID（用户要求 modelID 做成配置）。

接口规范（https://model.dflop.top/docs/reference/media-apis）：
  POST /v1/videos/generations          -> 提交，异步入队，返回 {id, status, model, created_at}
  GET  /v1/videos/generations/{id}     -> 轮询（免费）

状态机：queued -> running -> succeeded / failed / expired / cancelled
成功取 `content.video_url`（或顶层平铺的 `video_url`，两者恒同值）
失败取 `error.{code,message}`

鉴权：Authorization: Bearer <sk-gpushare-*>
建议带 Idempotency-Key：同键+同请求体只执行一次只扣一次费，保留 7 天。
本 adapter 用「请求体 SHA256」作为幂等键，保证 tenacity 重试不会重复扣费。

与腾讯 EdgeOne 版（adapters/hailuo）的差别：
  - 走通用 /v1/videos/generations，不再区分 /fast /medium /-ir 路径
    （版本差异体现为不同 model ID，如 minimax-h3-medium-ir-tx）
  - content[] 结构与海螺 03 一致（text / image_url + role）
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ...core.config import settings
from ...core.exceptions import AdapterError
from ...core.logger import logger
from ...services.config_service import ensure_configured
from ..base import VideoAdapter, VideoGenRequest, VideoGenResult


DEFAULT_BASE_URL = "https://api.dflop.top"

# 后端 key -> (配置里的 model 字段名, 展示名, 时长下限, 时长上限)
BACKEND_SPEC: dict[str, tuple[str, str, int, int]] = {
    "minimax_h3": ("model_minimax_h3", "官方 H3 (MiniMax)", 4, 15),
    "seedance2":  ("model_seedance2",  "Seedance 2.0",      4, 15),
    "seedance25": ("model_seedance25", "Seedance 2.5",      4, 30),
}

_ALLOWED_RATIOS = {"adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}


class MaasVideoAdapter(VideoAdapter):
    """MaaS 平台通用视频生成适配器；backend 决定用哪个模型 ID。"""

    name = "maas"

    def __init__(self, backend: str, **_: Any):
        if backend not in BACKEND_SPEC:
            raise AdapterError(f"MaasVideoAdapter 不支持的 backend: {backend}")
        self.backend = backend
        self.name = backend
        model_field, self.display_name, self._dur_min, self._dur_max = BACKEND_SPEC[backend]

        cfg = ensure_configured("maas", "api_key")
        self.api_key = cfg.get("api_key") or ""
        self.base_url = (cfg.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
        self.model = cfg.get(model_field) or ""
        if not self.model:
            raise AdapterError(
                f"MaaS 平台未配置 {model_field}（对应「{self.display_name}」的 model ID），"
                f"请到「模型配置」页的「MaaS 平台」卡片填写"
            )
        self.public_base_url = (cfg.get("public_base_url") or "").rstrip("/")
        self._default_duration = int(cfg.get("default_duration") or 5)
        self._default_ratio = str(cfg.get("default_ratio") or "16:9")
        self._client = httpx.AsyncClient(timeout=90.0)
        self._download_client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0))

    # ---------- helpers ----------
    def _headers(self, idem_key: str | None = None) -> dict:
        h = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if idem_key:
            h["Idempotency-Key"] = idem_key
        return h

    def _clamp_duration(self, d: Any) -> int:
        try:
            v = int(d) if d is not None else self._default_duration
        except (TypeError, ValueError):
            v = self._default_duration
        return max(self._dur_min, min(self._dur_max, v))

    def _local_path_to_public_url(self, image_path: str) -> str:
        """本地文件 → 公网 URL（MaaS 与上游同理，不接受 base64/本地路径）。"""
        if not self.public_base_url:
            raise AdapterError(
                "MaaS 平台 public_base_url 未配置。请到「模型配置」页的「MaaS 平台」卡片填写本服务公网 URL，"
                "否则无法把本地首帧图片传给云端。"
            )
        try:
            abs_img = Path(image_path).resolve()
        except Exception as e:  # noqa: BLE001
            raise AdapterError(f"image_path 无效：{image_path} ({e})") from e
        if not abs_img.exists():
            raise AdapterError(f"image_path 不存在：{abs_img}")

        for base, prefix in [
            (Path(settings.OUTPUT_DIR).resolve(), "outputs"),
            (Path(settings.UPLOAD_DIR).resolve(), "uploads"),
        ]:
            try:
                rel = abs_img.relative_to(base).as_posix()
                return f"{self.public_base_url}/static/{prefix}/{rel}"
            except ValueError:
                continue
        raise AdapterError(f"image_path 不在 OUTPUT_DIR / UPLOAD_DIR 之内：{abs_img}")

    def _resolve_url(self, v: str) -> str:
        if v.startswith("http://") or v.startswith("https://") or v.startswith("data:"):
            return v
        return self._local_path_to_public_url(v)

    def _build_content(self, req: VideoGenRequest) -> list[dict]:
        content: list[dict] = [{"type": "text", "text": req.prompt or ""}]
        extra = req.extra or {}

        first = req.image_url or extra.get("first_frame_url") or req.image_path
        if first:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._resolve_url(first)},
            })

        last = req.last_frame_url or extra.get("last_frame_url")
        if last:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._resolve_url(last)},
                "role": "last_frame",
            })

        # 多模态参考（仅 Seedance 2.0 系）：参考图 ≤10 张
        for ref in (extra.get("reference_images") or [])[:10]:
            if not ref:
                continue
            try:
                url = self._resolve_url(ref)
            except AdapterError as e:
                logger.warning(f"[{self.name}] reference_image 转换失败，已跳过: {e}")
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
            "duration": self._clamp_duration(req.duration),
        }
        if req.resolution:
            # 平台/上游只认小写档位（720p / 1080p / 768p / 2k）
            payload["resolution"] = str(req.resolution).strip().lower()
        ratio = (req.aspect_ratio or self._default_ratio or "16:9").strip()
        if ratio in _ALLOWED_RATIOS:
            payload["ratio"] = ratio
        if req.seed is not None:
            payload["seed"] = req.seed
        if extra.get("watermark") is not None:
            payload["watermark"] = bool(extra["watermark"])

        reserved = {
            "first_frame_url", "last_frame_url", "reference_images",
            "reference_video", "reference_audio", "watermark",
        }
        for k, v in extra.items():
            if k not in reserved and k not in payload:
                payload[k] = v
        return payload

    @staticmethod
    def _idempotency_key(payload: dict) -> str:
        """用请求体指纹做幂等键：重试时不会重复扣费。"""
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        return "manga-" + hashlib.sha256(raw).hexdigest()[:40]

    # ---------- submit ----------
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    async def submit(self, req: VideoGenRequest) -> VideoGenResult:
        payload = self._build_payload(req)
        idem = self._idempotency_key(payload)
        logger.info(
            "[%s] submit model=%s duration=%s resolution=%s roles=%s prompt='%s...'",
            self.name,
            payload["model"],
            payload["duration"],
            payload.get("resolution"),
            [c.get("role") or c.get("type") for c in payload["content"]],
            (req.prompt or "")[:60],
        )
        r = await self._client.post(
            f"{self.base_url}/v1/videos/generations",
            headers=self._headers(idem),
            json=payload,
        )
        if r.status_code != 200:
            raise AdapterError(
                f"[{self.name}] submit failed: HTTP {r.status_code} "
                f"trace={r.headers.get('x-gateway-trace', '')} body={r.text[:300]}"
            )
        data = r.json()
        task_id = data.get("id") or data.get("task_id")
        if not task_id:
            raise AdapterError(f"[{self.name}] missing task id in response: {data}")
        logger.info(f"[{self.name}] submit OK task_id={task_id} status={data.get('status')}")
        return VideoGenResult(task_id=str(task_id), status="pending", raw=data)

    # ---------- query ----------
    async def query(self, task_id: str) -> VideoGenResult:
        r = await self._client.get(
            f"{self.base_url}/v1/videos/generations/{task_id}",
            headers=self._headers(),
        )
        if r.status_code != 200:
            raise AdapterError(f"[{self.name}] query failed: {r.status_code} {r.text[:300]}")
        data = r.json()
        raw_status = str(data.get("status") or "queued").lower()
        status_map = {
            "queued": "pending",
            "pending": "pending",
            "running": "running",
            "processing": "running",
            "succeeded": "success",
            "success": "success",
            "failed": "failed",
            "expired": "failed",
            "cancelled": "failed",
            "canceled": "failed",
        }
        status = status_map.get(raw_status, "running")
        res = VideoGenResult(task_id=task_id, status=status, raw=data)

        if status == "success":
            content = data.get("content") or {}
            res.video_url = content.get("video_url") or data.get("video_url")
            if not res.video_url:
                res.status = "failed"
                res.message = "任务成功但响应中没有视频地址"
            dur = data.get("duration") or data.get("duration_sec")
            if dur is not None:
                try:
                    res.duration = float(dur)
                except (TypeError, ValueError):
                    pass
        elif status == "failed":
            err = data.get("error") or {}
            res.message = (
                err.get("message")
                or f"failed (status={raw_status}, code={err.get('code', '?')})"
            )
        return res

    # ---------- download ----------
    async def download(self, result: VideoGenResult, dest: str) -> str:
        if not result.video_url:
            raise AdapterError("no video_url to download")
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        logger.info(f"[{self.name}] downloading task={result.task_id} -> {p}")
        async with self._download_client.stream("GET", result.video_url) as r:
            r.raise_for_status()
            with p.open("wb") as f:
                async for chunk in r.aiter_bytes(1024 * 64):
                    f.write(chunk)
        result.local_path = str(p)
        logger.info(f"[{self.name}] downloaded {p.stat().st_size / 1024 / 1024:.1f}MB -> {p}")
        return str(p)
