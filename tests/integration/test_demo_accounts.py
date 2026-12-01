from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_conn
from app.main import app


@pytest.fixture
def client(conn):
    app.dependency_overrides[get_conn] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_demo_accounts_page_hidden_by_default(client):
    response = client.get("/demo-accounts")
    assert response.status_code == 404


def test_demo_accounts_page_lists_accounts_when_enabled(client, tmp_path):
    path = tmp_path / "demo-accounts.csv"
    path.write_text(
        "username,password,role,display_name\n"
        "team01,LS-team01-2026,student,小组01\n"
        "team02,LS-team02-2026,student,小组02\n",
        encoding="utf-8",
    )
    original_show = settings.show_demo_accounts
    original_file = settings.demo_accounts_file
    object.__setattr__(settings, "show_demo_accounts", True)
    object.__setattr__(settings, "demo_accounts_file", path)
    try:
        page = client.get("/demo-accounts")
        login = client.get("/login")
    finally:
        object.__setattr__(settings, "show_demo_accounts", original_show)
        object.__setattr__(settings, "demo_accounts_file", original_file)

    assert page.status_code == 200
    assert "team01" in page.text and "LS-team01-2026" in page.text
    assert "team02" in page.text
    # 登录页给出入口
    assert "/demo-accounts" in login.text


def test_demo_accounts_page_without_file_stays_empty(client, tmp_path):
    original_show = settings.show_demo_accounts
    original_file = settings.demo_accounts_file
    object.__setattr__(settings, "show_demo_accounts", True)
    object.__setattr__(settings, "demo_accounts_file", tmp_path / "missing.csv")
    try:
        page = client.get("/demo-accounts")
    finally:
        object.__setattr__(settings, "show_demo_accounts", original_show)
        object.__setattr__(settings, "demo_accounts_file", original_file)

    assert page.status_code == 200
    assert "还没有放测试账号文件" in page.text
