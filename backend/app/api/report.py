"""
模型对比 · 独立分享报告（公开读接口）。

站内 /api/jobs/{id} 会把 job 全量字段（payload / 项目关联 / 内部路径）一并返回，
不适合直接暴露成"发出去就能打开的链接"。这里单独提供一个只读投影：
仅包含渲染报告真正需要的字段（模型名、耗时、成片 URL、分析结论），
并按 job_id 精确查询、限定 job.type，不泄露本地文件路径与项目关联信息。

job id 本身是服务端生成的 32 位随机十六进制串（见 models/orm.Job.id），
256 bit 熵，等价于一个不可猜的分发令牌，因此可作为 URL 中的分享凭证。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..core.config import settings
from ..db import SessionLocal
from ..models.orm import Job


router = APIRouter(prefix="/report", tags=["report"])

# 是否在分享报告中显示提示词。提示词可能包含未公开的创作内容，
# 涉及敏感题材的部署可用环境变量 REPORT_INCLUDE_PROMPT=0 全局关闭。
_INCLUDE_PROMPT = settings.REPORT_INCLUDE_PROMPT

_SLOT_KEYS = ("status", "elapsed_seconds", "video_url", "message")
# optimized_prompt（magi2 按官方指南改写后的提示词）与原始 prompt 同属"用户创作内容"，
# 敏感题材部署下应随 REPORT_INCLUDE_PROMPT 一起关闭，因此不放进 _SLOT_KEYS 做无条件投影。
_SLOT_PROMPT_KEY = "optimized_prompt"


def _project_slot(slot: Any, *, include_prompt: bool) -> dict[str, Any]:
    """逐字段白名单投影，避免把适配器内部字段（请求体、本地路径等）带出去。"""
    if not isinstance(slot, dict):
        return {}
    out: dict[str, Any] = {k: slot.get(k) for k in _SLOT_KEYS if slot.get(k) is not None}
    # 报告场景只保留可播放的成片地址；失败原因可能含上游原始报错，做长度截断
    if isinstance(out.get("message"), str):
        out["message"] = out["message"][:300]
    if include_prompt and isinstance(slot.get(_SLOT_PROMPT_KEY), str):
        out[_SLOT_PROMPT_KEY] = slot[_SLOT_PROMPT_KEY][:600]
    return out


def _project_analysis(analysis: Any) -> Any:
    if not isinstance(analysis, dict):
        return None
    if analysis.get("error"):
        return {"error": str(analysis["error"])[:300]}
    dims_in = analysis.get("dimensions") or {}
    dims: dict[str, dict[str, Any]] = {}
    if isinstance(dims_in, dict):
        for dim_key, dim_val in dims_in.items():
            if not isinstance(dim_val, dict):
                continue
            dims[str(dim_key)] = {
                str(k): str(v) for k, v in dim_val.items() if isinstance(v, (str, int, float))
            }
    return {
        "overall_winner": analysis.get("overall_winner"),
        "summary": analysis.get("summary"),
        "dimensions": dims,
    }


@router.get("/compare/{job_id}")
def get_compare_report(job_id: str):
    """返回一份可用于独立分享的模型对比报告（无需登录）。

    只接受 type=compare_generate 的任务；其它类型统一 404，避免这个
    公开端点变成"任意 job 数据查看器"。
    """
    with SessionLocal() as db:  # type: Session
        job = db.get(Job, job_id)
        if not job or job.type != "compare_generate":
            raise HTTPException(404, "report not found")

        result: dict[str, Any] = job.result or {}
        payload: dict[str, Any] = job.payload or {}
        slots_raw = result.get("slots") or {}

        slots: dict[str, Any] = {}
        if isinstance(slots_raw, dict):
            for backend, slot in slots_raw.items():
                slots[str(backend)] = _project_slot(slot, include_prompt=_INCLUDE_PROMPT)

        report: dict[str, Any] = {
            "job_id": job.id,
            "status": job.status,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "duration": payload.get("duration"),
            "aspect_ratio": payload.get("aspect_ratio"),
            "backends": list(slots.keys()),
            "slots": slots,
            "analysis": _project_analysis(result.get("analysis")),
        }
        if _INCLUDE_PROMPT:
            report["prompt"] = payload.get("prompt")

    return JSONResponse(report)
