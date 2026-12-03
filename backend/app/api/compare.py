
"""模型对比：同一提示词同时投递给多个视频生成后端，并排展示结果。

与分镜/剧集无关，不依赖 Shot/Episode/Project，纯粹"prompt(+可选首帧图) -> 多个后端各自生成一段视频"。
每个 backend 各建一个独立 Job + Celery task，前端分别用各自 job_id 连 /jobs/ws/{job_id} 监听进度。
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


@router.post("/generate", response_model=list[JobOut])
def compare_generate(body: CompareGenerateRequest, db: Session = Depends(get_db)):
    """为每个选中的后端各建一个独立 Job + Celery task 并发执行，返回的 Job 顺序与 body.backends 一致。"""
    if not body.backends:
        raise HTTPException(400, "backends 不能为空")

    jobs: list[Job] = []
    for backend in body.backends:
        payload = body.model_dump()
        payload["backend"] = backend
        job = Job(type="compare_generate", status="pending", payload=payload)
        db.add(job); db.commit(); db.refresh(job)

        async_result = task_compare_generate.delay(
            job.id, backend, body.prompt, body.image_path, body.duration, body.aspect_ratio,
        )
        job.celery_task_id = async_result.id
        db.add(job); db.commit(); db.refresh(job)
        jobs.append(job)
    return jobs
