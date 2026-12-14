
"""独立分享报告接口（/api/report/compare/{job_id}）的契约测试。

重点验证三件事：
1. 只暴露渲染报告必需的字段，本地路径 / 项目关联 / payload 其余内容不外泄；
2. 只接受 compare_generate 类型的任务，其它类型一律 404；
3. 分析结论中的非字符串脏值被丢弃，error 文本被截断。
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db import Base
from backend.app.models.orm import Job


@pytest.fixture()
def session_factory(tmp_path, monkeypatch):
    """独立 sqlite 库 + 把 report 模块里的 SessionLocal 指向它。"""
    engine = create_engine(f"sqlite:///{tmp_path / 'report.db'}", future=True)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    from backend.app.api import report as report_mod
    monkeypatch.setattr(report_mod, "SessionLocal", factory)
    return factory


def _make_job(factory, **overrides) -> str:
    job = Job(
        type=overrides.pop("type", "compare_generate"),
        status=overrides.pop("status", "success"),
        payload=overrides.pop("payload", {
            "prompt": "a girl in rain",
            "duration": 5,
            "aspect_ratio": "16:9",
            "image_path": "/Users/someone/secret/frame.png",
        }),
        result=overrides.pop("result", {
            "slots": {
                "magi2": {
                    "status": "success",
                    "elapsed_seconds": 71.2,
                    "video_url": "/static/outputs/compare/magi2.mp4",
                    "video_path": "/Users/someone/secret/outputs/magi2.mp4",
                    "adapter_debug": {"api_key": "sk-leak"},
                },
                "seedance2": {
                    "status": "failed",
                    "message": "upstream 400: " + "x" * 1000,
                    "video_path": "/Users/someone/secret/outputs/s2.mp4",
                },
            },
            "analysis": {
                "overall_winner": "magi2",
                "summary": "MAGI-2 更稳",
                "dimensions": {
                    "video_quality": {"winner": "magi2", "magi2": "清晰", "seedance2": None, "magi2_score": 9},
                },
            },
        }),
        **overrides,
    )
    with factory() as db:
        db.add(job)
        db.commit()
        return job.id


def _call(job_id: str):
    from backend.app.api.report import get_compare_report
    return get_compare_report(job_id)


def test_public_report_projects_fields(session_factory):
    import json

    job_id = _make_job(session_factory)
    resp = _call(job_id)
    assert resp.status_code == 200
    data = json.loads(resp.body)

    assert data["job_id"] == job_id
    assert data["backends"] == ["magi2", "seedance2"]
    assert data["duration"] == 5
    assert data["aspect_ratio"] == "16:9"
    assert data["analysis"]["overall_winner"] == "magi2"

    # 白名单：本地路径与适配器调试字段必须消失
    blob = resp.body.decode()
    assert "/Users/someone" not in blob
    assert "sk-leak" not in blob
    assert "adapter_debug" not in blob
    assert "video_path" not in blob

    # 耗时与成片地址保留
    assert data["slots"]["magi2"]["elapsed_seconds"] == 71.2
    assert data["slots"]["magi2"]["video_url"] == "/static/outputs/compare/magi2.mp4"

    # 失败信息截断到 300 字符
    assert len(data["slots"]["seedance2"]["message"]) <= 300


def test_report_rejects_other_job_types(session_factory):
    from fastapi import HTTPException

    job_id = _make_job(session_factory, type="manga2anime")
    with pytest.raises(HTTPException) as ei:
        _call(job_id)
    assert ei.value.status_code == 404


def test_report_missing_job_is_404(session_factory):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as ei:
        _call("0" * 32)
    assert ei.value.status_code == 404


def test_report_drops_non_string_dimension_values(session_factory):
    import json

    job_id = _make_job(session_factory)
    data = json.loads(_call(job_id).body)
    dims = data["analysis"]["dimensions"]["video_quality"]
    assert dims["magi2"] == "清晰"
    assert "seedance2" not in dims  # None 被丢弃
    assert dims["magi2_score"] == "9"  # 数字转成字符串保留


def test_report_includes_optimized_prompt_when_enabled(session_factory, monkeypatch):
    """magi2 的优化提示词应随 REPORT_INCLUDE_PROMPT 一起开关，而不是无条件暴露。"""
    import json

    from backend.app.api import report as report_mod
    monkeypatch.setattr(report_mod, "_INCLUDE_PROMPT", True)

    job_id = _make_job(session_factory, result={
        "slots": {
            "magi2": {
                "status": "success",
                "video_url": "/static/outputs/compare/magi2.mp4",
                "optimized_prompt": "一个女孩在暴雨中的东京街头奔跑，霓虹灯反射在积水里" + "x" * 700,
            },
        },
        "analysis": None,
    })
    data = json.loads(_call(job_id).body)
    opt = data["slots"]["magi2"]["optimized_prompt"]
    assert opt.startswith("一个女孩在暴雨中的东京街头奔跑")
    assert len(opt) <= 600  # 做了长度截断


def test_report_hides_optimized_prompt_when_disabled(session_factory, monkeypatch):
    import json

    from backend.app.api import report as report_mod
    monkeypatch.setattr(report_mod, "_INCLUDE_PROMPT", False)

    job_id = _make_job(session_factory, result={
        "slots": {
            "magi2": {
                "status": "success",
                "video_url": "/static/outputs/compare/magi2.mp4",
                "optimized_prompt": "一个女孩在暴雨中的东京街头奔跑",
            },
        },
        "analysis": None,
    })
    data = json.loads(_call(job_id).body)
    assert "optimized_prompt" not in data["slots"]["magi2"]
    assert "暴雨" not in json.dumps(data, ensure_ascii=False)


def test_report_error_analysis_is_truncated(session_factory):
    import json

    job_id = _make_job(
        session_factory,
        result={"slots": {}, "analysis": {"error": "boom " * 200}},
    )
    data = json.loads(_call(job_id).body)
    assert set(data["analysis"].keys()) == {"error"}
    assert len(data["analysis"]["error"]) <= 300


def test_report_http_endpoint_is_public(session_factory):
    """走真实 HTTP 栈：路由已注册、无需鉴权头即可读取。"""
    from fastapi.testclient import TestClient

    from backend.app.main import app

    job_id = _make_job(session_factory)
    with TestClient(app) as client:
        ok = client.get(f"/api/report/compare/{job_id}")
        assert ok.status_code == 200
        assert ok.json()["analysis"]["overall_winner"] == "magi2"

        missing = client.get("/api/report/compare/deadbeef")
        assert missing.status_code == 404
