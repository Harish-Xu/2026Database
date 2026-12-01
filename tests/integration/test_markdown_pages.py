from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.main import app


@pytest.fixture
def client(conn):
    app.dependency_overrides[get_conn] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def _login(client: TestClient) -> None:
    html = client.get("/login").text
    match = re.search(r'name="csrf-token" content="([^"]+)"', html)
    assert match, "登录页缺少 CSRF 令牌"
    response = client.post(
        "/login",
        data={
            "username": "alice",
            "password": "Passw0rd!",
            "csrf_token": match.group(1),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def _markdown_message(conn, conversation_id: int, seq_no: int) -> None:
    conn.execute(
        "INSERT INTO app.messages (conversation_id, seq_no, sender, content) "
        "VALUES (%s, %s, 'assistant', %s)",
        (
            conversation_id,
            seq_no,
            "**结论**：可重复读能避免幻读。\n\n```sql\nSELECT * FROM t;\n```\n\n"
            "| 级别 | 幻读 |\n| --- | --- |\n| 可重复读 | 否 |",
        ),
    )


def test_conversation_page_renders_markdown(client, conn, base):
    _login(client)
    _markdown_message(conn, base["conversations"]["db-1"], 5)

    page = client.get(f"/conversations/{base['conversations']['db-1']}")
    assert page.status_code == 200
    html = page.text
    assert "<strong>结论</strong>" in html
    assert "<pre><code" in html
    assert "<table>" in html
    # 正文不再作为转义后的纯文本整体输出
    assert "**结论**" not in html


def test_markdown_html_is_never_executed(client, conn, base):
    _login(client)
    conn.execute(
        "INSERT INTO app.messages (conversation_id, seq_no, sender, content) "
        "VALUES (%s, 5, 'assistant', %s)",
        (base["conversations"]["db-1"], "<script>alert(1)</script>"),
    )

    html = client.get(f"/conversations/{base['conversations']['db-1']}").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_offline_snapshot_includes_rendered_html(client, conn, base):
    _login(client)
    _markdown_message(conn, base["conversations"]["db-1"], 5)

    response = client.get(f"/api/conversations/{base['conversations']['db-1']}/offline")
    assert response.status_code == 200
    messages = response.json()["messages"]
    rendered = [item for item in messages if item["seq_no"] == 5]
    assert rendered, "离线快照缺少新插入的消息"
    assert "<strong>结论</strong>" in rendered[0]["content_html"]
    assert "<table>" in rendered[0]["content_html"]
