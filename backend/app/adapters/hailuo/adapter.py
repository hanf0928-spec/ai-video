"""Minimax H3 (海螺03) video generation adapter.

对接 EdgeOne Makers Model Pro 网关的 Minimax H3 接口（V1.4）。

Endpoints（V1.4 「1.1 模型版本与请求路径」——入参完全一致，仅创建任务路径不同）:
  POST ${AI_GATEWAY_BASE_URL}/minimax/v2/video_generation            -> 默认版
  POST ${AI_GATEWAY_BASE_URL}/minimax/v2/video_generation/fast       -> 提速版（快约40%）
  POST ${AI_GATEWAY_BASE_URL}/minimax/v2/video_generation/medium     -> 满血版（BF16 完整精度）
  POST ${AI_GATEWAY_BASE_URL}/minimax/v2/video_generation/fast-ir    -> 提速版 + IR 提示词优化
  POST ${AI_GATEWAY_BASE_URL}/minimax/v2/video_generation/medium-ir  -> 满血版 + IR 提示词优化（本服务默认）
  GET  ${AI_GATEWAY_BASE_URL}/minimax/query/{task_id}                -> poll status（三种版本共用）

鉴权:
  Authorization: Bearer $AI_GATEWAY_API_KEY

请求体采用多模态 content[] 数组:
  - T2VA 文生视频     : 仅 text（必须显式指定 ratio）
  - I2VA 图生视频     : text + image_url(role=first_frame[/last_frame])
  - R2VA 全能参考生成 : text + 任意组合参考 image / video / audio

本地图片公网桥接：
  pipeline 的首帧用的是本地文件路径（如 data/outputs/{pid}/m2a_xxx/panels/*.png）。
  海螺03 不支持 base64 内联，必须公网 URL。本 adapter 通过 config.hailuo.public_base_url
  自动把 OUTPUT_DIR / UPLOAD_DIR 内的本地文件拼接成 `${public_base_url}/static/outputs/...`，
  由后端 FastAPI 的 StaticFiles 直接对外提供。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from ...core.config import settings
from ...core.exceptions import AdapterError
from ...core.logger import logger
from ...services.config_service import ensure_configured
from ..base import VideoAdapter, VideoGenRequest, VideoGenResult


# PDF V1.4: duration 范围 4~15 秒；ratio 枚举；resolution 三挡
_ALLOWED_RATIOS = {"adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
_ALLOWED_RESOLUTIONS = {"480P", "720P", "768P"}
_DURATION_MIN, _DURATION_MAX = 4, 15

# PDF V1.4 §1.1 模型版本 → 创建任务路径后缀
#   medium   = 满血版（BF16 完整精度）
#   -ir      = 在对应版本基础上增加提示词优化（IR）
VARIANT_PATHS: dict[str, str] = {
    "default":   "",
    "fast":      "/fast",
    "medium":    "/medium",
    "fast-ir":   "/fast-ir",
    "medium-ir": "/medium-ir",
}
DEFAULT_VARIANT = "medium-ir"

VARIANT_LABELS: dict[str, str] = {
    "default":   "默认版",
    "fast":      "提速版（快约40%）",
    "medium":    "满血版（BF16 完整精度）",
    "fast-ir":   "提速版+IR（提示词优化）",
    "medium-ir": "满血版+IR（完整精度+提示词优化）",
}


class HailuoAdapter(VideoAdapter):
    name = "hailuo"

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        variant: Optional[str] = None,
        **_: Any,  # 向后兼容：旧的 group_id 等参数被忽略
    ):
        # 配置来源：仅从 UI 配置的 DB 读取；.env 中的对应字段被忽略。
        # 如果外部显式传入 api_key（例如 ComfyUI 节点面板），则不走 DB 校验。
        if api_key:
            cfg: dict = {}
        else:
            cfg = ensure_configured("hailuo", "api_key", "base_url")
        self.api_key = api_key or cfg.get("api_key") or ""
        # base_url 对应 PDF 中的 ${AI_GATEWAY_BASE_URL}
        self.base_url = (base_url or cfg.get("base_url") or "").rstrip("/")
        # 本服务公网基础 URL（用于把本地 image_path 拼成公网 URL 喂给海螺）
        self.public_base_url = (cfg.get("public_base_url") or "").rstrip("/")
        self.model = model or cfg.get("model") or "MiniMax-H3"
        # V1.4：模型版本 default / fast / medium / fast-ir / medium-ir（默认满血版+IR）
        self.variant = self._normalize_variant(variant or cfg.get("variant"))
        self._default_duration = int(cfg.get("default_duration") or 5)
        self._default_resolution = str(cfg.get("default_resolution") or "768P")
        self._default_ratio = str(cfg.get("default_ratio") or "16:9")
        self._default_remove_audio = self._to_bool(cfg.get("default_remove_audio"))
        # submit/query 用 60s；download 大视频单独用 300s
        self._client = httpx.AsyncClient(timeout=60.0)
        self._download_client = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0))

    @staticmethod
    def _to_bool(v: Any) -> bool:
        if isinstance(v, bool):
            return v
        if v is None:
            return False
        return str(v).strip().lower() in ("1", "true", "yes", "y", "on")

    # ---------- helpers ----------
    def _headers(self) -> dict:
        if not self.api_key:
            raise AdapterError("海螺03 API Key 未配置，请到「模型配置」页填写")
        if not self.base_url:
            raise AdapterError(
                "海螺03 base_url (AI_GATEWAY_BASE_URL) 未配置，请到「模型配置」页填写 EdgeOne 网关域名"
            )
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _clamp_duration(d: Any, default: int) -> int:
        try:
            v = int(d) if d is not None else default
        except (TypeError, ValueError):
            v = default
        return max(_DURATION_MIN, min(_DURATION_MAX, v))

    @staticmethod
    def _normalize_variant(v: Any) -> str:
        """把配置/入参归一化为合法 variant key；非法值回退到默认（满血版+IR）。"""
        s = str(v or "").strip().lower()
        if s in VARIANT_PATHS:
            return s
        if s and s != DEFAULT_VARIANT:
            logger.warning(f"[Hailuo] 未知 variant='{v}'，回退到 {DEFAULT_VARIANT}")
        return DEFAULT_VARIANT

    @property
    def submit_url(self) -> str:
        """V1.4：创建任务路径随模型版本变化，查询路径不变。"""
        return f"{self.base_url}/minimax/v2/video_generation{VARIANT_PATHS[self.variant]}"

    def _normalize_ratio(self, ratio: Optional[str]) -> str:
        r = (ratio or self._default_ratio or "16:9").strip()
        return r if r in _ALLOWED_RATIOS else "16:9"

    def _normalize_resolution(self, resolution: Optional[str]) -> str:
        r = (resolution or self._default_resolution or "768P").strip().upper()
        return r if r in _ALLOWED_RESOLUTIONS else "768P"

    # ---------- local → public URL bridge ----------
    def _local_path_to_public_url(self, image_path: str) -> str:
        """把本地文件路径拼成公网可访问的 URL。

        规则：
          - 文件必须位于 OUTPUT_DIR 或 UPLOAD_DIR 之内（分别对应 /static/outputs/、/static/uploads/）
          - public_base_url 必须已配置

        失败时抛出 AdapterError 给出明确提示。
        """
        if not self.public_base_url:
            raise AdapterError(
                "海螺03 public_base_url 未配置。请到「模型配置」页的「海螺 03」卡片填写本服务公网 URL "
                "（例如 http://你的公网IP 或 https://你的域名），否则无法把本地首帧图片喂给海螺。"
            )

        try:
            abs_img = Path(image_path).resolve()
        except Exception as e:  # noqa: BLE001
            raise AdapterError(f"image_path 无效：{image_path} ({e})") from e

        if not abs_img.exists():
            raise AdapterError(f"image_path 不存在：{abs_img}")

        candidates = [
            (Path(settings.OUTPUT_DIR).resolve(), "outputs"),
            (Path(settings.UPLOAD_DIR).resolve(), "uploads"),
        ]
        for base, prefix in candidates:
            try:
                rel = abs_img.relative_to(base).as_posix()
                return f"{self.public_base_url}/static/{prefix}/{rel}"
            except ValueError:
                continue

        raise AdapterError(
            f"image_path 不在 OUTPUT_DIR / UPLOAD_DIR 之内，无法生成公网 URL：{abs_img}. "
            f"请把文件放到 {settings.OUTPUT_DIR} 或 {settings.UPLOAD_DIR} 之内。"
        )

    def _build_content(self, req: VideoGenRequest) -> list[dict]:
        """根据请求组装多模态 content 数组。

        - 必须包含一个非空 text 元素
        - image_url 使用公网可访问 URL（PDF 明确要求：不支持 Cookie/登录态/内网）
        - 若请求只提供 image_path（本地文件），会用 public_base_url 自动转为公网 URL
        """
        content: list[dict] = [{"type": "text", "text": req.prompt or ""}]

        extra = req.extra or {}

        # 首帧：优先 req.image_url；否则用 extra.first_frame_url；最后尝试本地路径转公网
        first_frame_url = req.image_url or extra.get("first_frame_url")
        if not first_frame_url and req.image_path:
            first_frame_url = self._local_path_to_public_url(req.image_path)

        if first_frame_url:
            content.append({
                "type": "image_url",
                "image_url": {"url": first_frame_url},
                "role": "first_frame",
            })

        # 尾帧
        last_frame_url = req.last_frame_url or extra.get("last_frame_url")
        if last_frame_url:
            content.append({
                "type": "image_url",
                "image_url": {"url": last_frame_url},
                "role": "last_frame",
            })

        # R2VA 参考资源（extra 透传）：最多 9 张参考图，用于角色一致性（保持角色外观跨镜头统一）。
        # 上游（celery task_generate_shot）直接传 Character.reference_images 里存的本地磁盘路径，
        # 这里统一转换成公网 URL；若已经是 http(s) URL 则原样使用。
        for ref_img in (extra.get("reference_images") or [])[:9]:
            if not ref_img:
                continue
            url = ref_img
            if not (url.startswith("http://") or url.startswith("https://")):
                try:
                    url = self._local_path_to_public_url(ref_img)
                except AdapterError as e:
                    logger.warning(f"[Hailuo] reference_image 本地路径转公网URL失败，已跳过: {e}")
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
        content = self._build_content(req)
        has_first_frame = any(c.get("role") == "first_frame" for c in content)

        payload: dict[str, Any] = {
            "content": content,
            "duration": self._clamp_duration(req.duration, self._default_duration),
            "resolution": self._normalize_resolution(req.resolution),
        }

        # I2VA（含 first_frame）由图片决定比例，无需 ratio
        if not has_first_frame:
            payload["ratio"] = self._normalize_ratio(req.aspect_ratio)

        # 可选：去除原生音轨
        extra = req.extra or {}
        remove_audio = self._to_bool(extra.get("remove_audio", self._default_remove_audio))
        if remove_audio:
            payload["remove_audio"] = True

        # 允许 extra 内其他字段透传（排除内部用的 key）
        reserved = {
            "first_frame_url", "last_frame_url",
            "reference_images", "reference_video", "reference_audio",
            "remove_audio",
        }
        for k, v in extra.items():
            if k not in reserved and k not in payload:
                payload[k] = v

        return payload

    # ---------- submit ----------
    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10), reraise=True)
    async def submit(self, req: VideoGenRequest) -> VideoGenResult:
        payload = self._build_payload(req)

        # 提取 first_frame_url 便于排查（海螺侧要能真的下载到这个 URL）
        first_frame_url = ""
        for c in payload["content"]:
            if c.get("role") == "first_frame":
                first_frame_url = (c.get("image_url") or {}).get("url", "")
                break

        logger.info(
            "[Hailuo] submit variant=%s(%s) prompt='%s...' duration=%s resolution=%s roles=%s first_frame=%s",
            self.variant,
            VARIANT_LABELS.get(self.variant, ""),
            (req.prompt or "")[:60],
            payload["duration"],
            payload["resolution"],
            [c.get("role") or c.get("type") for c in payload["content"]],
            (first_frame_url[:100] + "...") if len(first_frame_url) > 100 else first_frame_url,
        )

        url = self.submit_url
        r = await self._client.post(url, headers=self._headers(), json=payload)
        if r.status_code != 200:
            # PDF 排障建议：保留 EO-LOG-UUID 和 request_id
            eo_log = r.headers.get("EO-LOG-UUID") or r.headers.get("eo-log-uuid") or ""
            raise AdapterError(
                f"Hailuo submit failed: HTTP {r.status_code} variant={self.variant} "
                f"EO-LOG-UUID={eo_log} body={r.text[:300]}"
            )
        data = r.json()
        # PDF: 响应 { "TaskId": "<task_id>" } —— 注意区分大小写
        task_id = data.get("TaskId") or data.get("task_id")
        if not task_id:
            raise AdapterError(f"Hailuo missing TaskId in response: {data}")
        logger.info(f"[Hailuo] submit OK task_id={task_id}")
        return VideoGenResult(task_id=str(task_id), status="pending", raw=data)

    # ---------- query ----------
    async def query(self, task_id: str) -> VideoGenResult:
        url = f"{self.base_url}/minimax/query/{task_id}"
        r = await self._client.get(url, headers=self._headers())
        if r.status_code != 200:
            raise AdapterError(f"Hailuo query failed: {r.status_code} {r.text}")
        data = r.json()
        task = data.get("task") or {}
        raw_status = (task.get("status") or "running").lower()

        # PDF: running / succeeded / failed
        status_map = {
            "pending": "pending",
            "queued": "pending",
            "queueing": "pending",
            "running": "running",
            "processing": "running",
            "succeeded": "success",
            "success": "success",
            "failed": "failed",
            "fail": "failed",
        }
        status = status_map.get(raw_status, "running")

        res = VideoGenResult(task_id=task_id, status=status, raw=data)
        if status == "success":
            # 视频 URL 带临时签名，直接可下载
            res.video_url = (task.get("content") or {}).get("url")
            dur = task.get("duration")
            if dur is not None:
                try:
                    res.duration = float(dur)
                except (TypeError, ValueError):
                    pass
        elif status == "failed":
            err = task.get("error") or {}
            res.message = (
                task.get("fail_reason")
                or err.get("message")
                or f"failed (request_id={data.get('request_id')})"
            )
        return res

    # ---------- download ----------
    async def download(self, result: VideoGenResult, dest: str) -> str:
        if not result.video_url:
            raise AdapterError("no video_url to download")
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        logger.info(f"[Hailuo] downloading task={result.task_id} -> {p}")
        async with self._download_client.stream("GET", result.video_url) as r:
            r.raise_for_status()
            with p.open("wb") as f:
                async for chunk in r.aiter_bytes(1024 * 64):
                    f.write(chunk)
        result.local_path = str(p)
        size_mb = p.stat().st_size / 1024 / 1024
        logger.info(f"[Hailuo] downloaded {size_mb:.1f}MB -> {p}")
        return str(p)
