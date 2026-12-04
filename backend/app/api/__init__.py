
"""API router aggregation."""
from fastapi import APIRouter

from . import projects, episodes, library, manga, novel, generate, jobs, comfy, config, compare, report


api_router = APIRouter(prefix="/api")
api_router.include_router(projects.router)
api_router.include_router(episodes.router)
api_router.include_router(library.router)
api_router.include_router(manga.router)
api_router.include_router(novel.router)
api_router.include_router(generate.router)
api_router.include_router(jobs.router)
api_router.include_router(comfy.router)
api_router.include_router(config.router)
api_router.include_router(compare.router)
api_router.include_router(report.router)

__all__ = ["api_router"]
