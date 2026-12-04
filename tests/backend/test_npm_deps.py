
"""前端依赖安装判定逻辑（scripts/lib/npm_deps.sh）的行为测试。

背景：原 build_frontend.sh 用 `[ ! -d node_modules ]` 决定是否安装依赖，
node_modules 一旦存在就再也不重装 —— package.json / package-lock.json
变更（例如新增 antd 依赖）后，部署机上跑的仍是旧依赖树。

这里锁定「何时该重新安装」的判定，覆盖五种目录状态。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "scripts" / "lib" / "npm_deps.sh"

pytestmark = pytest.mark.skipif(
    not shutil.which("bash") or not LIB.exists(),
    reason="需要 bash 且 scripts/lib/npm_deps.sh 存在",
)


def _run(frontend: Path, call: str) -> str:
    """在真实 bash 里 source lib 并执行一行调用。"""
    return subprocess.run(
        ["bash", "-c", f'. "{LIB}" && {call}'],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _needs_install(frontend: Path) -> bool:
    return _run(frontend, f'npm_deps_needs_install "{frontend}" && echo YES || echo NO') == "YES"


def _write_stamp(frontend: Path) -> None:
    _run(frontend, f'npm_deps_write_stamp "{frontend}"')


@pytest.fixture()
def frontend(tmp_path: Path) -> Path:
    d = tmp_path / "frontend"
    d.mkdir()
    return d


def test_missing_node_modules_needs_install(frontend: Path):
    """全新克隆，什么都没装。"""
    assert _needs_install(frontend) is True


def test_installed_without_lockfile_is_skipped(frontend: Path):
    """无锁文件时无法判断是否过期，保持原行为：存在就跳过，避免每次重装。"""
    (frontend / "node_modules").mkdir()
    assert _needs_install(frontend) is False


def test_lockfile_present_but_no_stamp_needs_install(frontend: Path):
    """有锁文件但没有安装记录 —— 无法证明与当前依赖匹配，必须装。"""
    (frontend / "node_modules").mkdir()
    (frontend / "package-lock.json").write_text('{"lockfileVersion": 3}')
    assert _needs_install(frontend) is True


def test_stamp_matches_lockfile_is_skipped(frontend: Path):
    """锁文件未变，第二次构建应跳过安装（低配机省时间）。"""
    (frontend / "node_modules").mkdir()
    (frontend / "package-lock.json").write_text('{"lockfileVersion": 3}')
    _write_stamp(frontend)
    assert _needs_install(frontend) is False


def test_changed_lockfile_needs_install(frontend: Path):
    """核心回归：新增依赖改了锁文件后，必须重装而不是沿用旧 node_modules。"""
    (frontend / "node_modules").mkdir()
    lock = frontend / "package-lock.json"
    lock.write_text('{"lockfileVersion": 3}')
    _write_stamp(frontend)
    assert _needs_install(frontend) is False

    lock.write_text('{"lockfileVersion": 3, "packages": {"added": "1"}}')
    assert _needs_install(frontend) is True
