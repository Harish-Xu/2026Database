from __future__ import annotations

import asyncio
import re

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.errors import ConflictError, PermissionDenied, ValidationError
from app.main import app
from app.services import knowledge_point_service


@pytest.fixture
def client(conn):
    app.dependency_overrides[get_conn] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def _student(base, name: str) -> dict:
    return {"id": base["users"][name], "system_role": "student"}


def _login(client: TestClient) -> None:
    html = client.get("/login").text
    match = re.search(r'name="csrf-token" content="([^"]+)"', html)
    assert match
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


def test_create_update_delete_requires_editor(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    point = knowledge_point_service.create_point(
        conn, alice, base["courses"]["DB"], "MVCC", "多版本并发控制"
    )
    assert point["name"] == "MVCC"

    with pytest.raises(ConflictError):
        knowledge_point_service.create_point(
            conn, alice, base["courses"]["DB"], "mvcc"
        )

    # bob 在 DB 课程里是只读成员
    with pytest.raises(PermissionDenied):
        knowledge_point_service.create_point(
            conn, bob, base["courses"]["DB"], "锁粒度"
        )

    renamed = knowledge_point_service.update_point(
        conn, alice, point["id"], name="MVCC 快照", description="快照隔离"
    )
    assert renamed["name"] == "MVCC 快照"

    knowledge_point_service.delete_point(conn, alice, point["id"])
    remaining = conn.execute(
        "SELECT count(*) AS n FROM app.knowledge_points WHERE id = %s",
        (point["id"],),
    ).fetchone()["n"]
    assert remaining == 0


def test_attach_and_detach_conversation_point(conn, base):
    alice = _student(base, "alice")
    conversation_id = base["conversations"]["db-1"]

    knowledge_point_service.attach(
        conn, alice, conversation_id, name="幻读", origin="manual"
    )
    points = knowledge_point_service.list_conversation_points(conn, conversation_id)
    names = {item["name"] for item in points}
    assert "幻读" in names and "事务" in names

    point_id = next(item["id"] for item in points if item["name"] == "幻读")
    knowledge_point_service.detach(conn, alice, conversation_id, point_id)
    names = {
        item["name"]
        for item in knowledge_point_service.list_conversation_points(
            conn, conversation_id
        )
    }
    assert "幻读" not in names


def test_attach_rejects_point_from_another_course(conn, base):
    alice = _student(base, "alice")
    foreign = conn.execute(
        "INSERT INTO app.knowledge_points (course_id, name, origin) "
        "VALUES (%s, '进程调度', 'manual') RETURNING id",
        (base["courses"]["OS"],),
    ).fetchone()["id"]
    with pytest.raises(ValidationError):
        knowledge_point_service.attach(
            conn,
            alice,
            base["conversations"]["db-1"],
            knowledge_point_id=foreign,
        )


def test_attach_requires_conversation_with_course(conn, base):
    alice = _student(base, "alice")
    with pytest.raises(ValidationError):
        knowledge_point_service.attach(
            conn, alice, base["conversations"]["misc-1"], name="索引"
        )


def test_offline_suggestions_and_apply(conn, base):
    alice = _student(base, "alice")
    result = asyncio.run(
        knowledge_point_service.suggest(conn, alice, base["conversations"]["db-1"])
    )
    # 测试环境没有模型 Key，应走离线规则
    assert result["mode"] == "offline"
    assert all(
        {"name", "reason", "confidence"} <= set(item) for item in result["candidates"]
    )

    applied = knowledge_point_service.apply_suggestions(
        conn, alice, base["conversations"]["db-1"], ["B+ 树", "B+ 树", "事务"]
    )
    assert applied["created"] == 1  # B+ 树新建；事务已存在
    assert applied["linked"] >= 1
    rows = conn.execute(
        """
        SELECT kp.name, ckp.origin
          FROM app.conversation_knowledge_points ckp
          JOIN app.knowledge_points kp ON kp.id = ckp.knowledge_point_id
         WHERE ckp.conversation_id = %s
         ORDER BY kp.name
        """,
        (base["conversations"]["db-1"],),
    ).fetchall()
    assert ("B+ 树", "llm") in {(row["name"], row["origin"]) for row in rows}


def test_conversation_page_renders_knowledge_panel(client, conn, base):
    _login(client)
    page = client.get(f"/conversations/{base['conversations']['db-1']}")
    assert page.status_code == 200
    assert "本会话知识点" in page.text
    assert "AI 分析知识点" in page.text
    assert "事务" in page.text
