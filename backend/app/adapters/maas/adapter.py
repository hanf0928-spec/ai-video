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

# 具体 model ID -> 该模型允许的交付分辨率档位（小写）
# 依据 https://model.dflop.top/docs/reference/models 的模型列表。
# ⚠️ 上游对不支持的档位直接返回 400，所以必须按 model ID 精确校验，
#    不能只按 backend 粗粒度放行（例如 minimax-h3-medium-ir-tx 只有 720p/768p）。
MODEL_RESOLUTIONS: dict[str, tuple[str, ...]] = {
    # ---- MiniMax H3 系列 ----
    "minimax-h3":             ("768p", "2k"),
    "minimax-h3-max":         ("480p", "768p"),
    "minimax-h3-tx":          ("720p", "768p"),
    "minimax-h3-1014":        ("720p", "768p"),   # tx 的旧 ID 别名
    "minimax-h3-fast-tx":     ("480p", "720p", "768p"),
    "minimax-h3-medium-tx":   ("720p", "768p"),
    "minimax-h3-fast-ir-tx":  ("480p", "720p", "768p"),
    "minimax-h3-medium-ir-tx": ("720p", "768p"),
    # ---- Seedance 2.0 系列 ----
    "doubao-seedance-2.0":          ("480p", "720p", "1080p"),
    "doubao-seedance-2.0-fast":     ("480p", "720p"),
    "doubao-seedance-2.0-mini":     ("480p", "720p"),
    "doubao-seedance-2.0-lite":     ("720p", "1080p"),
    "doubao-seedance-2.0-fast-lite": ("720p",),
    "doubao-seedance-2.0-mini-lite": ("720p",),
    "doubao-seedance-2-0-260128":   ("480p", "720p", "1080p"),
    "doubao-seedance-2-0-fast-260128": ("480p", "720p"),
    # ---- Seedance 2.5 系列 ----
    "doubao-seedance-2.5":      ("480p", "720p", "1080p"),
    "doubao-seedance-2.5-lite": ("720p", "1080p"),
}

# 后端 key -> 规格
#   model_field : 配置里存 model ID 的字段名
#   label       : 展示名
#   dur_min/max : 允许时长（秒）
#   resolutions : 未在 MODEL_RESOLUTIONS 中命中时的兜底档位
#   default_res : 该后端默认档位（必须为其 model ID 支持的档位）
BACKEND_SPEC: dict[str, dict] = {
    "minimax_h3": {
        "model_field": "model_minimax_h3",
        "label": "官方 H3 (MiniMax)",
        "dur_min": 4, "dur_max": 15,
        "resolutions": ("720p", "768p"),
        "default_res": "768p",
    },
    "seedance2": {
        "model_field": "model_seedance2",
        "label": "Seedance 2.0",
        "dur_min": 4, "dur_max": 15,
        "resolutions": ("480p", "720p", "1080p"),
        "default_res": "720p",
    },
    "seedance25": {
        "model_field": "model_seedance25",
        "label": "Seedance 2.5",
        "dur_min": 4, "dur_max": 30,
        "resolutions": ("480p", "720p", "1080p"),
        "default_res": "720p",
    },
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
        spec = BACKEND_SPEC[backend]
        self.display_name: str = spec["label"]
        self._dur_min: int = spec["dur_min"]
        self._dur_max: int = spec["dur_max"]
        self._resolutions: tuple[str, ...] = spec["resolutions"]
        self._default_res: str = spec["default_res"]

        cfg = ensure_configured("maas", "api_key")
        self.api_key = cfg.get("api_key") or ""
        self.base_url = (cfg.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
        self.model = cfg.get(spec["model_field"]) or ""
        if not self.model:
            raise AdapterError(
                f"MaaS 平台未配置 {spec['model_field']}（对应「{self.display_name}」的 model ID），"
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

    def _allowed_resolutions(self) -> tuple[str, ...]:
        """按具体 model ID 取允许档位；未知 model ID 回退到后端级默认。"""
        return MODEL_RESOLUTIONS.get(self.model.lower(), self._resolutions)

    def _normalize_resolution(self, r: str | None) -> str:
        """按当前 model ID 的允许档位归一化；传错档位上游会直接 400。

        VideoGenRequest.resolution 默认值是 "1080P"，但 minimax-h3-medium-ir-tx 等
        只支持 720p/768p，直接透传必然失败——这是「官方H3调用报错」的根因。
        """
        allowed = self._allowed_resolutions()
        v = str(r or "").strip().lower()
        if v in allowed:
            return v
        if v and not v.endswith(("p", "k")) and (v + "p") in allowed:
            return v + "p"
        fallback = self._default_res if self._default_res in allowed else allowed[0]
        if v:
            logger.warning(
                f"[{self.name}] 模型 {self.model} 不支持分辨率 '{v}'，已回退到 {fallback}"
                f"（该模型支持：{', '.join(allowed)}）"
            )
        return fallback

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
        # 分辨率按该模型允许档位归一化（传错上游直接 400，这是官方H3 报错的主因）
        payload["resolution"] = self._normalize_resolution(req.resolution)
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
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10), reraise=True)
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
