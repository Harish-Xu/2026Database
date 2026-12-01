from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _normalise(requirement: str) -> str:
    """把 `markdown-it-py>=3` / `psycopg[binary]>=3.2` 归一成包名。"""
    name = re.split(r"[<>=!~;\[\s]", requirement.strip(), maxsplit=1)[0]
    return name.lower().replace("_", "-")


def test_requirements_txt_covers_runtime_dependencies():
    """Docker 镜像按 requirements.txt 安装；漏一个依赖会让容器启动失败。"""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    runtime = {
        _normalise(item)
        for item in pyproject["project"]["dependencies"]
    }
    requirements = {
        _normalise(line)
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    missing = sorted(runtime - requirements)
    assert not missing, f"requirements.txt 缺少运行时依赖：{missing}"
