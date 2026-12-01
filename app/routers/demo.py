from __future__ import annotations

import csv

from fastapi import APIRouter, Request

from ..config import settings
from ..errors import NotFoundError
from ..web import render

router = APIRouter()


def _rows(path) -> list[dict]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    rows: list[dict] = []
    for row in reader:
        username = (row.get("username") or "").strip()
        password = (row.get("password") or "").strip()
        if not username or not password:
            continue
        rows.append(
            {
                "username": username,
                "password": password,
                "role": (row.get("role") or "student").strip() or "student",
                "display_name": (row.get("display_name") or username).strip(),
            }
        )
    return rows


@router.get("/demo-accounts")
def demo_accounts(request: Request):
    """仅在 SHOW_DEMO_ACCOUNTS=1 时开放，供组员自助查看测试账号。"""
    if not settings.show_demo_accounts:
        raise NotFoundError("页面不存在")
    return render(
        request,
        "demo_accounts.html",
        accounts=_rows(settings.demo_accounts_file),
    )
