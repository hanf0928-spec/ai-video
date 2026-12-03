
"""模型对比：同一提示词同时投递给多个视频生成后端，并发生成后再用视觉大模型汇总对比分析。

与分镜/剧集无关，不依赖 Shot/Episode/Project，纯粹"prompt(+可选首帧图) -> 多个后端并发生成
-> 汇总进同一个 Job"。前端只需用这一个 job_id 连 /jobs/ws/{job_id} 即可监听所有后端的进度，
并在全部完成后拿到 Job.result.analysis 里的多维度对比报告。
"""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..celery_app import task_compare_generate
from ..core.config import settings
from ..db import get_db
from ..models.orm import Job
from ..schemas import CompareGenerateRequest, JobOut


router = APIRouter(prefix="/compare", tags=["compare"])

_ALLOWED_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


@router.post("/upload-image")
def upload_compare_image(file: UploadFile = File(...)):
    """上传一张可选的首帧参考图，返回本地路径供 /compare/generate 的 image_path 使用。"""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _ALLOWED_IMAGE_EXT:
        raise HTTPException(400, f"unsupported image type: {ext}")

    upload_dir = settings.UPLOAD_DIR_PATH / "compare"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dst = upload_dir / f"{uuid.uuid4().hex}{ext}"
    with dst.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"image_path": str(dst)}


@router.post("/generate", response_model=JobOut)
def compare_generate(body: CompareGenerateRequest, db: Session = Depends(get_db)):
    """创建一个汇总 Job：内部并发投递给所有选中后端，完成后自动调用 LLM 产出对比报告。"""
    if not body.backends:
        raise HTTPException(400, "backends 不能为空")

    job = Job(type="compare_generate", status="pending", payload=body.model_dump())
    db.add(job); db.commit(); db.refresh(job)

    async_result = task_compare_generate.delay(
        job.id, body.prompt, body.image_path, body.duration, body.aspect_ratio, body.backends,
    )
    job.celery_task_id = async_result.id
    db.add(job); db.commit(); db.refresh(job)
    return job
