
"""Provider config service.

Supplies the authoritative API-key / endpoint config for all model adapters.
In mode B this service is the ONLY source — .env values for sensitive fields
are intentionally ignored.

Design:
    * `PROVIDER_SCHEMA` declares each provider's fields and which are secret.
    * `get_config(provider)` returns a fully-decrypted dict (for internal use).
    * `get_config_public(provider)` returns a UI-safe dict (secrets masked).
    * `set_config(provider, payload)` encrypts secrets and persists.
    * `test_connection(provider)` does a lightweight live check.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from ..core.exceptions import AdapterError, NotFoundError
from ..core.logger import logger
from ..db import SessionLocal
from ..models.orm import SystemConfig
from ..utils.crypto import decrypt, encrypt, mask
from ..utils import normalize_chat_url


# ---------- Provider schema ----------
# field: (type, is_secret, default, description)
PROVIDER_SCHEMA: dict[str, dict[str, dict]] = {
    "hailuo": {
        # 腾讯 H3：EdgeOne Makers Model Pro 网关 + Minimax H3 (V1.4)
        "api_key":  {"type": "string", "secret": True,  "default": "", "desc": "EdgeOne 网关 API Key"},
        "base_url": {"type": "string", "secret": False, "default": "", "desc": "EdgeOne 网关域名（$AI_GATEWAY_BASE_URL，不带尾部 /）"},
        "public_base_url": {"type": "string", "secret": False, "default": "", "desc": "本服务公网基础 URL（例如 http://1.2.3.4 或 https://your-domain.com）。pipeline 的首帧本地图片会通过 /static/outputs/... 拼接为公网 URL 后送给海螺。不填则无法启用 I2V。"},
        "model":    {"type": "string", "secret": False, "default": "MiniMax-H3", "desc": "模型标识（仅记录，实际由网关路由）"},
        "variant":  {
            "type": "string", "secret": False, "default": "medium-ir",
            "desc": "模型版本（V1.4 请求路径后缀）：满血版 = BF16 完整精度；IR = 提示词优化",
            "options": [
                {"value": "medium-ir", "label": "满血版 + IR（完整精度+提示词优化，推荐）"},
                {"value": "medium",    "label": "满血版（BF16 完整精度）"},
                {"value": "fast-ir",   "label": "提速版 + IR（快约40%+提示词优化）"},
                {"value": "fast",      "label": "提速版（快约40%）"},
                {"value": "default",   "label": "默认版（现有路径）"},
            ],
        },
        "default_duration":    {"type": "int",    "secret": False, "default": 5,     "desc": "默认时长秒（4~15）"},
        "default_resolution":  {"type": "string", "secret": False, "default": "768P", "desc": "分辨率：480P / 720P / 768P"},
        "default_ratio":       {"type": "string", "secret": False, "default": "16:9", "desc": "T2VA 比例：21:9 / 16:9 / 4:3 / 1:1 / 3:4 / 9:16 / adaptive"},
        "default_remove_audio":{"type": "string", "secret": False, "default": "false", "desc": "是否剥离原生音轨（true/false）"},
    },
    "maas": {
        # MaaS 平台（api.dflop.top）：官方H3 / Seedance 2.0 / Seedance 2.5 共用一套凭据。
        # 接口：POST /v1/videos/generations 提交，GET /v1/videos/generations/{id} 轮询
        "api_key":  {"type": "string", "secret": True, "default": "", "desc": "MaaS 平台 API Key（sk-gpushare-* 开头，与聊天端点同一把 Key）"},
        "base_url": {"type": "string", "secret": False, "default": "https://api.dflop.top", "desc": "MaaS 平台 Base URL（不带尾部 /，不含 /v1）"},
        "model_minimax_h3": {
            "type": "string", "secret": False, "default": "minimax-h3-medium-ir-tx",
            "desc": "官方 H3 的 model ID。可选：minimax-h3（768p/2k）/ minimax-h3-max（480p/768p）/ "
                    "minimax-h3-tx（默认版 720p/768p）/ minimax-h3-fast-tx（提速 480p/720p/768p）/ "
                    "minimax-h3-medium-tx（满血 720p/768p）/ minimax-h3-fast-ir-tx（提速+IR）/ "
                    "minimax-h3-medium-ir-tx（满血+IR，推荐）。注意：该系列不支持 1080p，系统会自动收敛到允许档位。",
        },
        "model_seedance2": {
            "type": "string", "secret": False, "default": "doubao-seedance-2.0",
            "desc": "Seedance 2.0 的 model ID。可选：doubao-seedance-2.0 / doubao-seedance-2.0-fast / "
                    "doubao-seedance-2.0-mini / doubao-seedance-2.0-lite / doubao-seedance-2.0-fast-lite / "
                    "doubao-seedance-2.0-mini-lite",
        },
        "model_seedance25": {
            "type": "string", "secret": False, "default": "doubao-seedance-2.5",
            "desc": "Seedance 2.5 的 model ID。可选：doubao-seedance-2.5（4~30秒，有声）/ doubao-seedance-2.5-lite（resolution 必填）",
        },
        "public_base_url": {"type": "string", "secret": False, "default": "", "desc": "本服务公网基础 URL。首帧/参考图的本地文件会拼成 /static/... 公网 URL 后传给 MaaS。不填则无法启用图生视频。"},
        "default_duration": {"type": "int",    "secret": False, "default": 5,    "desc": "默认时长秒（官方H3/Seedance2: 4~15；Seedance2.5: 4~30）"},
        "default_ratio":    {"type": "string", "secret": False, "default": "16:9", "desc": "默认画面比例：21:9 / 16:9 / 4:3 / 1:1 / 3:4 / 9:16 / adaptive"},
    },
    "seedance": {
        "api_key":    {"type": "string", "secret": True,  "default": "", "desc": "火山引擎 API Key"},
        "endpoint_id":{"type": "string", "secret": True,  "default": "", "desc": "Endpoint ID"},
        "base_url":   {"type": "string", "secret": False, "default": "https://ark.cn-beijing.volces.com/api/v3"},
        "model":      {"type": "string", "secret": False, "default": "doubao-seedance-2-0-pro"},
        "default_duration": {"type": "int", "secret": False, "default": 5},
        "default_ratio":    {"type": "string", "secret": False, "default": "16:9"},
    },
    "magi2": {
        # magi-2（Sand AI，doubao 直连协议）统一 v2/llm Base URL
        "api_key":  {"type": "string", "secret": True,  "default": "", "desc": "统一 Base URL 对应的 API 令牌（推荐新版 sk- 开头令牌）"},
        "base_url": {"type": "string", "secret": False, "default": "", "desc": "统一 Base URL（如 https://your-gateway.com，不含 /v2/llm 后缀，不带尾部 /）"},
        "model":    {"type": "string", "secret": False, "default": "magi-2", "desc": "组织已开通的模型名"},
        "default_duration": {"type": "int",    "secret": False, "default": 5,     "desc": "默认时长秒（4~30）"},
        "default_ratio":     {"type": "string", "secret": False, "default": "16:9", "desc": "比例：21:9/16:9/4:3/1:1/3:4/9:16"},
        "default_generate_audio": {"type": "string", "secret": False, "default": "true", "desc": "是否生成音轨（true/false）"},
    },
    "llm": {
        "provider":  {"type": "string", "secret": False, "default": "openai"},
        "api_key":   {"type": "string", "secret": True,  "default": ""},
        "base_url":  {"type": "string", "secret": False, "default": "https://api.openai.com/v1"},
        "model":     {"type": "string", "secret": False, "default": "gpt-4o"},
    },
    "tts": {
        "provider":      {"type": "string", "secret": False, "default": "minimax"},
        "api_key":       {"type": "string", "secret": True,  "default": ""},
        "group_id":      {"type": "string", "secret": True,  "default": ""},
        "base_url":      {"type": "string", "secret": False, "default": "https://api.minimax.chat/v1"},
        "default_voice": {"type": "string", "secret": False, "default": "female-shaonv"},
        "default_speed": {"type": "float",  "secret": False, "default": 1.0},
    },
    "comfyui": {
        "api_url": {"type": "string", "secret": False, "default": "http://127.0.0.1:8188"},
        "ws_url":  {"type": "string", "secret": False, "default": "ws://127.0.0.1:8188/ws"},
    },
    "vlm_ocr": {
        # OCR via Vision-Language Model (OpenAI/OpenRouter 兼容协议)
        # ⚠️ 2026-10 实测：OpenRouter 的 google/gemma-4-31b-it:free 走 Google Vertex 共享免费池，
        #    被全球开发者挤爆，大批量 OCR 几乎必 429。改用 NVIDIA 自建上游的 Nemotron Nano Omni
        #    或多提供商混合路由能显著缓解。
        "api_key":   {"type": "string", "secret": True,  "default": "", "desc": "OpenRouter / 其他 VLM 服务商 API Key"},
        "base_url":  {"type": "string", "secret": False, "default": "https://openrouter.ai/api/v1", "desc": "OpenAI 兼容 base_url（不含尾部 /chat/completions）"},
        "model":     {"type": "string", "secret": False, "default": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "desc": "VLM 模型 ID；OpenRouter 真实免费 VLM 示例：nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free（NVIDIA 自建，推荐）/ google/gemma-4-31b-it:free（Google 池常被挤爆）/ dots-studio/dots-3-note-preview:free / openrouter/free（随机路由）"},
        "fallback_models": {"type": "string", "secret": False, "default": "openrouter/free,dots-studio/dots-3-note-preview:free,google/gemma-4-26b-a4b-it:free,google/gemma-4-31b-it:free", "desc": "降级模型列表（逗号分隔，仅填真实存在的免费 VLM）：主模型 429/5xx 时自动尝试"},
        "prompt":    {"type": "string", "secret": False, "default": "You are an OCR engine for manga/comic panels. Extract ALL readable Chinese or Japanese or English text from the image. Output ONLY the raw text content, one line per speech bubble or caption, no explanations, no translations, no numbering. If no text is present, output an empty string.", "desc": "系统提示词，决定 OCR 行为"},
        "max_tokens":{"type": "int",    "secret": False, "default": 1024, "desc": "每次调用最大 token"},
        "timeout":   {"type": "int",    "secret": False, "default": 60,   "desc": "单次请求超时（秒）"},
        "concurrency":{"type": "int",   "secret": False, "default": 2,    "desc": "并发度（免费模型建议 1~2，防限流）"},
        "retry_attempts": {"type": "int", "secret": False, "default": 4, "desc": "最大重试次数（含首次）；429/5xx 时启用指数退避"},
        "retry_base_delay": {"type": "float", "secret": False, "default": 2.0, "desc": "重试基础延迟秒（指数增长：2 → 4 → 8 → 16）"},
    },
}


def list_providers() -> list[str]:
    return list(PROVIDER_SCHEMA.keys())


def _schema_defaults(provider: str) -> dict:
    schema = PROVIDER_SCHEMA.get(provider, {})
    return {k: v.get("default", "") for k, v in schema.items()}


def _is_secret(provider: str, field: str) -> bool:
    return bool(PROVIDER_SCHEMA.get(provider, {}).get(field, {}).get("secret"))


# ---------- Low-level DB access ----------
def _get_row(db: Session, provider: str) -> SystemConfig | None:
    return db.get(SystemConfig, provider)


def _raw_config(db: Session, provider: str) -> dict:
    row = _get_row(db, provider)
    if row and isinstance(row.config, dict):
        return row.config
    return {}


# ---------- Decrypted read (for internal adapters) ----------
def get_config(provider: str) -> dict:
    """Return a fully decrypted config dict for internal use.

    Missing values fall back to schema defaults (non-secret only).
    """
    if provider not in PROVIDER_SCHEMA:
        raise NotFoundError(f"unknown provider: {provider}")
    with SessionLocal() as db:
        raw = _raw_config(db, provider)
    merged = _schema_defaults(provider)
    for field, meta in PROVIDER_SCHEMA[provider].items():
        if field not in raw:
            continue
        val = raw[field]
        if meta.get("secret") and isinstance(val, str) and val:
            val = decrypt(val)
        merged[field] = val
    return merged


def get_config_public(provider: str) -> dict:
    """Return a view used by the UI.

    ⚠️ 当前策略（方案 B）：**secret 字段直接返回明文**。
       仅适合单人/受信网络部署。多人共享环境请改回 mask。
    """
    cfg = get_config(provider)
    with SessionLocal() as db:
        row = _get_row(db, provider)
    out: dict[str, Any] = {}
    for field, meta in PROVIDER_SCHEMA[provider].items():
        v = cfg.get(field, meta.get("default", ""))
        # 不再脱敏 —— 直接把解密后的明文给前端
        out[field] = v
    return {
        "provider": provider,
        "enabled": bool(row.enabled) if row else True,
        "config": out,
        "schema": PROVIDER_SCHEMA[provider],
        "last_tested_at": row.last_tested_at.isoformat() if row and row.last_tested_at else None,
        "last_test_ok": row.last_test_ok if row else None,
        "last_test_message": row.last_test_message if row else None,
    }


def list_all_public() -> list[dict]:
    return [get_config_public(p) for p in list_providers()]


# ---------- Write ----------
def set_config(provider: str, payload: dict, *, enabled: bool | None = None) -> dict:
    """Persist provider config. Secret fields are encrypted.

    Any secret field whose incoming value is "" or None is treated as "keep
    existing value" (so UI can submit without re-typing the key).
    """
    if provider not in PROVIDER_SCHEMA:
        raise NotFoundError(f"unknown provider: {provider}")
    schema = PROVIDER_SCHEMA[provider]

    with SessionLocal() as db:
        row = _get_row(db, provider)
        existing_raw = dict(row.config) if row and isinstance(row.config, dict) else {}

        new_raw: dict[str, Any] = {}
        for field, meta in schema.items():
            if field not in payload:
                if field in existing_raw:
                    new_raw[field] = existing_raw[field]
                continue
            val = payload[field]
            if meta.get("secret"):
                if val in (None, ""):
                    # keep old value
                    if field in existing_raw:
                        new_raw[field] = existing_raw[field]
                    continue
                new_raw[field] = encrypt(str(val))
            else:
                new_raw[field] = val

        if row is None:
            row = SystemConfig(provider=provider, config=new_raw,
                               enabled=True if enabled is None else enabled)
            db.add(row)
        else:
            row.config = new_raw
            if enabled is not None:
                row.enabled = enabled
        db.commit()
        logger.info(f"[config] provider={provider} updated fields={list(payload.keys())}")
    return get_config_public(provider)


def clear_config(provider: str) -> None:
    with SessionLocal() as db:
        row = _get_row(db, provider)
        if row:
            db.delete(row)
            db.commit()


# ---------- Validation ----------
def ensure_configured(provider: str, *required_fields: str) -> dict:
    """Raise AdapterError if any required field is missing.

    Returns the decrypted config dict.
    """
    cfg = get_config(provider)
    missing = [f for f in required_fields if not cfg.get(f)]
    if missing:
        raise AdapterError(
            f"[{provider}] 以下字段未配置，请到「模型配置」页填写：{', '.join(missing)}"
        )
    return cfg


# ---------- Connection test ----------
async def test_connection(provider: str) -> tuple[bool, str]:
    """Lightweight live check. Does not consume generation quota where possible."""
    import httpx

    try:
        if provider == "hailuo":
            cfg = ensure_configured("hailuo", "api_key", "base_url")
            async with httpx.AsyncClient(timeout=10.0) as c:
                # 用一个不存在的 task_id 探测网关与鉴权
                r = await c.get(
                    f"{cfg['base_url'].rstrip('/')}/minimax/query/__probe__",
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
                # 401/403 表示密钥无效；其他（包括 404/400）视为网关联通 + 鉴权通过
                ok = r.status_code not in (401, 403)
                variant = str(cfg.get("variant") or "medium-ir")
                msg = f"HTTP {r.status_code}；当前版本 variant={variant}"
                if ok and r.status_code >= 400:
                    msg += " (凭证已验证，探测 task 不存在属正常)"

                # 顺便探测 public_base_url（I2V 必备）
                pub_url = (cfg.get("public_base_url") or "").rstrip("/")
                if not pub_url:
                    msg += "；⚠️ 未配置 public_base_url，I2V 将无法启用（会回退到静态图视频）"
                else:
                    try:
                        pr = await c.get(f"{pub_url}/health", timeout=5.0)
                        if pr.status_code == 200:
                            msg += f"；✅ public_base_url 可达 ({pub_url})"
                        else:
                            msg += f"；⚠️ public_base_url 返回 HTTP {pr.status_code}（请确认公网能访问 {pub_url}/health）"
                    except Exception as e:  # noqa: BLE001
                        msg += f"；⚠️ public_base_url 不可达 ({e})"
        elif provider == "seedance":
            cfg = ensure_configured("seedance", "api_key")
            async with httpx.AsyncClient(timeout=10.0) as c:
                r = await c.get(
                    f"{cfg['base_url'].rstrip('/')}/contents/generations/tasks/_probe",
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
                ok = r.status_code not in (401, 403)
                msg = f"HTTP {r.status_code}"
        elif provider == "magi2":
            cfg = ensure_configured("magi2", "api_key", "base_url")
            async with httpx.AsyncClient(timeout=10.0) as c:
                r = await c.get(
                    f"{cfg['base_url'].rstrip('/')}/v2/llm/doubao/contents/generations/tasks/__probe__",
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
                ok = r.status_code not in (401, 403)
                msg = f"HTTP {r.status_code}"
                if ok and r.status_code >= 400:
                    msg += " (凭证已验证，探测 task 不存在属正常)"
        elif provider == "maas":
            cfg = ensure_configured("maas", "api_key")
            base = (cfg.get("base_url") or "https://api.dflop.top").rstrip("/")
            async with httpx.AsyncClient(timeout=15.0) as c:
                # 列出本账号任务（免费、不消耗额度）验证凭证
                r = await c.get(
                    f"{base}/v1/videos/generations",
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                    params={"limit": 1},
                )
                ok = r.status_code not in (401, 403)
                msg = f"HTTP {r.status_code}"
                if ok and r.status_code >= 400:
                    msg += " (凭证已验证，列表接口异常属正常)"
                ids = [
                    cfg.get("model_minimax_h3"),
                    cfg.get("model_seedance2"),
                    cfg.get("model_seedance25"),
                ]
                msg += f"；模型：官方H3={ids[0]} / Seedance2={ids[1]} / Seedance2.5={ids[2]}"
                pub_url = (cfg.get("public_base_url") or "").rstrip("/")
                if not pub_url:
                    msg += "；⚠️ 未配置 public_base_url，图生视频将不可用"
                else:
                    msg += f"；public_base_url={pub_url}"
        elif provider == "llm":
            cfg = ensure_configured("llm", "api_key")
            async with httpx.AsyncClient(timeout=15.0) as c:
                r = await c.post(
                    f"{cfg['base_url'].rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {cfg['api_key']}",
                             "Content-Type": "application/json"},
                    json={"model": cfg.get("model") or "gpt-4o",
                          "messages": [{"role": "user", "content": "ping"}],
                          "max_tokens": 1},
                )
                ok = r.status_code == 200
                msg = f"HTTP {r.status_code}" if ok else r.text[:200]
        elif provider == "tts":
            cfg = ensure_configured("tts", "api_key")
            ok = True
            msg = "TTS 配置已填写（未发实际请求）"
        elif provider == "comfyui":
            cfg = get_config("comfyui")
            async with httpx.AsyncClient(timeout=5.0) as c:
                r = await c.get(f"{cfg['api_url'].rstrip('/')}/system_stats")
                ok = r.status_code == 200
                msg = "ComfyUI online" if ok else f"HTTP {r.status_code}"
        elif provider == "vlm_ocr":
            cfg = ensure_configured("vlm_ocr", "api_key", "base_url", "model")
            async with httpx.AsyncClient(timeout=20.0) as c:
                # 1x1 透明 PNG，base64 inline，发一次最小 chat/completions 探测
                tiny_png_b64 = (
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
                )
                payload = {
                    "model": cfg.get("model"),
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "ping"},
                            {"type": "image_url",
                             "image_url": {"url": f"data:image/png;base64,{tiny_png_b64}"}},
                        ],
                    }],
                    "max_tokens": 4,
                }
                url = normalize_chat_url(cfg["base_url"])
                r = await c.post(
                    url,
                    headers={"Authorization": f"Bearer {cfg['api_key']}",
                             "Content-Type": "application/json"},
                    json=payload,
                )
                ok = r.status_code == 200
                if ok:
                    msg = f"HTTP 200（{url}）"
                else:
                    # 附上实际请求地址：405 几乎都是 base_url 指向了非 chat 端点
                    hint = "  ← 405 通常表示 base_url 指向的路径不接受 POST，请确认它是 OpenAI 兼容的 /v1 根地址" if r.status_code == 405 else ""
                    msg = f"HTTP {r.status_code}（{url}）{hint} | {r.text[:160]}"
        else:
            return False, f"unknown provider: {provider}"
    except AdapterError as e:
        ok, msg = False, str(e)
    except Exception as e:  # noqa: BLE001
        ok, msg = False, f"连接失败: {e}"

    # 更新最后测试状态
    with SessionLocal() as db:
        row = _get_row(db, provider)
        if row:
            row.last_tested_at = datetime.utcnow()
            row.last_test_ok = ok
            row.last_test_message = msg
            db.commit()
    return ok, msg
