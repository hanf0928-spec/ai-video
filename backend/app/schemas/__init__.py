
"""Pydantic schemas for API I/O."""
from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional, Literal

from pydantic import BaseModel, Field


# ---------- Common ----------
class ResponseModel(BaseModel):
    success: bool = True
    code: str = "OK"
    message: str = ""
    data: Any = None


# ---------- Project ----------
class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    style: Optional[str] = None
    settings: dict = Field(default_factory=dict)


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    style: Optional[str] = None
    cover_url: Optional[str] = None
    settings: Optional[dict] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    description: Optional[str]
    cover_url: Optional[str]
    style: Optional[str]
    settings: dict
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ---------- Episode ----------
class EpisodeCreate(BaseModel):
    project_id: str
    index: int = 1
    title: str
    script: Optional[str] = None


class EpisodeOut(BaseModel):
    id: str
    project_id: str
    index: int
    title: str
    status: str
    script: Optional[str]
    video_url: Optional[str]
    duration: Optional[float]
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- Shot ----------
class ShotCreate(BaseModel):
    episode_id: str
    index: int = 0
    prompt: Optional[str] = None
    dialogue: Optional[str] = None
    speaker: Optional[str] = None
    emotion: Optional[str] = None
    duration: float = 4.0
    model_backend: Literal["hailuo", "seedance", "comfyui"] = "hailuo"


class ShotUpdate(BaseModel):
    prompt: Optional[str] = None
    dialogue: Optional[str] = None
    speaker: Optional[str] = None
    emotion: Optional[str] = None
    duration: Optional[float] = None
    image_url: Optional[str] = None
    video_url: Optional[str] = None
    audio_url: Optional[str] = None
    model_backend: Optional[str] = None


class ShotOut(BaseModel):
    id: str
    episode_id: str
    index: int
    prompt: Optional[str]
    dialogue: Optional[str]
    speaker: Optional[str]
    emotion: Optional[str]
    duration: float
    image_url: Optional[str]
    video_url: Optional[str]
    audio_url: Optional[str]
    model_backend: str
    status: str

    class Config:
        from_attributes = True


# ---------- Character ----------
class CharacterCreate(BaseModel):
    project_id: str
    name: str
    description: Optional[str] = None
    reference_images: List[str] = Field(default_factory=list)
    voice_id: Optional[str] = None


class CharacterOut(BaseModel):
    id: str
    project_id: str
    name: str
    description: Optional[str]
    reference_images: List[str]
    voice_id: Optional[str]
    lora_path: Optional[str]

    class Config:
        from_attributes = True


# ---------- Scene ----------
class SceneCreate(BaseModel):
    project_id: str
    name: str
    description: Optional[str] = None
    reference_images: List[str] = Field(default_factory=list)
    style_prompt: Optional[str] = None


class SceneOut(BaseModel):
    id: str
    project_id: str
    name: str
    description: Optional[str]
    reference_images: List[str]
    style_prompt: Optional[str]

    class Config:
        from_attributes = True


# ---------- Manga ----------
class MangaUploadOut(BaseModel):
    id: str
    project_id: str
    filename: str
    file_type: str
    page_count: int
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class MangaPanelOut(BaseModel):
    id: str
    upload_id: str
    page: int
    order: int
    bbox: List[float]
    image_path: str
    ocr_text: Optional[str]
    bubbles: list

    class Config:
        from_attributes = True


# ---------- Job ----------
class JobOut(BaseModel):
    id: str
    type: str
    status: str
    cancelled: bool = False
    progress: float
    stage: Optional[str]
    message: Optional[str]
    result: dict
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ---------- Pipeline Requests ----------
class Manga2AnimeRequest(BaseModel):
    project_id: str
    upload_id: str
    style: Optional[str] = Field(None, description="目标动画风格，如 anime/pixar/watercolor")
    video_backend: Literal["hailuo", "seedance"] = "hailuo"
    tts_voice: Optional[str] = None
    enable_bgm: bool = True
    enable_subtitle: bool = True
    shot_duration: float = 4.0
    resolution: str = "1080P"
    strict_video: bool = Field(
        False,
        description="True 时云端 I2V 任何 shot 失败都直接整个任务失败，便于排查 adapter 配置问题；False 时降级为静态图视频",
    )


class MangaAnalyzeRequest(BaseModel):
    """漫画深度剖析请求：拆解为角色/剧本/分镜（时刻、衣着、动作、神态、环境）。不生成视频。"""
    project_id: str
    upload_id: str
    style: Optional[str] = Field(None, description="目标动画风格，如 日系动画/美式卡通/水彩等")
    extra_hint: Optional[str] = Field(None, description="额外提示：告诉 LLM 你想重点关注的方面")
    shot_duration: float = Field(4.0, description="每个分镜的默认时长（秒），用于计算 timecode")


class NovelAnalyzeRequest(BaseModel):
    """小说深度拆解请求：文本 → 角色/剧本/分镜，不生成视频。

    `novel_text` 直接传整段文本，或者先用 /novel/upload 上传后用 `upload_id` 索引。
    """
    project_id: str
    novel_text: Optional[str] = Field(None, description="小说原文（直接粘贴，与 upload_id 二选一）")
    upload_id: Optional[str] = Field(None, description="/novel/upload 返回的 upload_id（与 novel_text 二选一）")
    title_hint: Optional[str] = Field(None, description="作品标题提示（可空，LLM 可根据内容再生成）")
    style: Optional[str] = Field(None, description="目标动画风格")
    extra_hint: Optional[str] = Field(None, description="额外提示：告诉 LLM 你想重点关注的方面")
    shot_duration: float = Field(4.0, description="每个分镜的默认时长（秒）")
    chunk_size: int = Field(2500, description="单次送 LLM 的文本块大小（字符），长小说会被切成多块")


class NovelToVideoRequest(BaseModel):
    """小说 → 深度剖析 → 海螺03(MiniMax H3) 文生视频，音画同出。

    对白/音效随视频原生生成（显式关闭 remove_audio），不走"先哑剧视频、
    再用 TTS 事后配音合成"的老路径；适合追求口型/音效同步感的场景。
    """
    project_id: str
    novel_text: Optional[str] = Field(None, description="小说原文（直接粘贴，与 upload_id 二选一）")
    upload_id: Optional[str] = Field(None, description="/novel/upload 返回的 upload_id（与 novel_text 二选一）")
    title_hint: Optional[str] = Field(None, description="作品标题提示（可空，LLM 可根据内容再生成）")
    style: Optional[str] = Field(None, description="目标动画风格")
    extra_hint: Optional[str] = Field(None, description="额外提示：告诉 LLM 你想重点关注的方面")
    chunk_size: int = Field(2500, description="单次送 LLM 的文本块大小（字符），长小说会被切成多块")
    shot_duration: float = Field(5.0, description="每个分镜默认时长（秒），会被 clamp 到海螺03 允许的 4~15s")
    video_backend: Literal["hailuo", "seedance"] = Field(
        "hailuo", description="视频生成后端，推荐 hailuo（海螺03/MiniMax H3），原生支持音画同出"
    )
    resolution: str = Field("768P", description="海螺03 允许值：480P/720P/768P")
    aspect_ratio: str = Field("16:9", description="画面比例")
    enable_bgm: bool = True
    enable_subtitle: bool = True
    max_shots: Optional[int] = Field(
        None, description="安全上限：分镜数超过此值会被截断，避免一次性生成过多视频片段消耗配额"
    )
    strict_video: bool = Field(
        False,
        description="True 时任一分镜 T2VA 生成失败直接任务失败；False 时降级为占位片段（+可选TTS兜底配音）",
    )


class GenerateShotRequest(BaseModel):
    shot_id: str
    backend: Literal["hailuo", "seedance", "comfyui"] = "hailuo"
    extra: dict = Field(default_factory=dict)


class GenerateEpisodeRequest(BaseModel):
    episode_id: str
    backend: Literal["hailuo", "seedance"] = "hailuo"
    enable_tts: bool = True
    enable_bgm: bool = True
    enable_subtitle: bool = True


class CompareGenerateRequest(BaseModel):
    """同一提示词同时投递给多个视频生成后端，用于效果对比。

    每个 backend 会各自创建一个独立 Job + Celery task，互不影响、并发执行；
    前端用各自返回的 job_id 分别开 WS 监听进度，并排展示生成结果。
    """
    prompt: str = Field(..., description="视频生成提示词（完全相同的提示词同时喂给所有选中的后端）")
    image_path: Optional[str] = Field(None, description="可选首帧参考图本地路径（由 /compare/upload-image 返回）")
    duration: int = Field(5, description="时长秒；各后端会各自 clamp 到其允许范围（腾讯H3/官方H3/Seedance2.0: 4~15，Seedance2.5: 4~30，magi-2: 4~30）")
    aspect_ratio: str = Field("16:9", description="画面比例，枚举：21:9/16:9/4:3/1:1/3:4/9:16")
    backends: List[Literal["hailuo", "minimax_h3", "seedance2", "seedance25", "magi2"]] = Field(
        default_factory=lambda: ["magi2", "seedance2", "seedance25", "hailuo", "minimax_h3"],
        description="参与对比的后端列表（默认 5 个：MAGI-2、Seedance2.0、Seedance2.5、腾讯H3、官方H3）",
    )


class ScriptGenerateRequest(BaseModel):
    project_id: str
    topic: str = Field(..., description="剧本主题 / 故事大纲")
    episode_count: int = 1
    shots_per_episode: int = 8
    style: Optional[str] = None
