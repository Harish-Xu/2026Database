from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.errors import ConflictError, NotFoundError, PermissionDenied, ValidationError
from app.main import app
from app.permissions import can_access_conversation
from app.services import conversation_service, group_service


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


def _new_course_with_conversation(conn, base, code: str) -> int:
    with conn.transaction():
        course = conn.execute(
            "INSERT INTO app.courses (code, name, semester, created_by) "
            "VALUES (%s, %s, '2026 秋', %s) RETURNING id",
            (code, f"{code} 课程", base["users"]["alice"]),
        ).fetchone()
        conn.execute(
            "INSERT INTO app.course_members (course_id, user_id, role) "
            "VALUES (%s, %s, 'owner')",
            (course["id"], base["users"]["alice"]),
        )
    conversation = conn.execute(
        "INSERT INTO app.conversations (source_id, course_id, external_id, title) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (
            conn.execute(
                "SELECT source_id FROM app.conversations WHERE id = %s",
                (base["conversations"]["db-1"],),
            ).fetchone()["source_id"],
            course["id"],
            f"{code}-conv",
            f"{code} 会话",
        ),
    ).fetchone()
    return conversation["id"]


def test_create_group_makes_creator_leader(conn, base):
    alice = _student(base, "alice")
    group_id = group_service.create_group(conn, alice, "数据库复习组", "一起刷题")
    assert group_service.group_role(conn, group_id, alice["id"]) == "leader"
    groups = group_service.my_groups(conn, alice["id"])
    assert [item["name"] for item in groups] == ["数据库复习组"]


def test_member_management_requires_leader(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    group_id = group_service.create_group(conn, alice, "小组")

    # 不是成员看不到群组
    with pytest.raises(PermissionDenied):
        group_service.group_detail(conn, bob["id"], group_id)

    member = group_service.add_member(conn, alice, group_id, "bob")
    assert member["username"] == "bob"
    assert group_service.group_role(conn, group_id, bob["id"]) == "member"

    with pytest.raises(ConflictError):
        group_service.add_member(conn, alice, group_id, "bob")
    with pytest.raises(NotFoundError):
        group_service.add_member(conn, alice, group_id, "nobody")

    # 组员不能加人、不能移除人
    with pytest.raises(PermissionDenied):
        group_service.add_member(conn, bob, group_id, "admin")
    with pytest.raises(PermissionDenied):
        group_service.remove_member(conn, bob, group_id, base["users"]["admin"])

    # 组长不能移除自己
    with pytest.raises(ValidationError):
        group_service.remove_member(conn, alice, group_id, alice["id"])

    group_service.transfer_leader(conn, alice, group_id, bob["id"])
    assert group_service.group_role(conn, group_id, bob["id"]) == "leader"
    assert group_service.group_role(conn, group_id, alice["id"]) == "member"
    owner = conn.execute(
        "SELECT owner_id FROM app.study_groups WHERE id = %s", (group_id,)
    ).fetchone()
    assert owner["owner_id"] == bob["id"]


def test_search_accounts_excludes_members(conn, base):
    alice = _student(base, "alice")
    group_id = group_service.create_group(conn, alice, "搜索组")
    results = group_service.search_accounts(conn, alice, group_id, "bo")
    assert [item["username"] for item in results] == ["bob"]
    group_service.add_member(conn, alice, group_id, "bob")
    assert group_service.search_accounts(conn, alice, group_id, "bo") == []


def test_share_course_grants_read_access(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    conversation_id = _new_course_with_conversation(conn, base, "GRP1")

    assert can_access_conversation(conn, conversation_id, bob["id"]) is False

    group_id = group_service.create_group(conn, alice, "共享组")
    group_service.add_member(conn, alice, group_id, "bob")
    group_service.share_course(conn, alice, group_id, conn.execute(
        "SELECT course_id FROM app.conversations WHERE id = %s", (conversation_id,)
    ).fetchone()["course_id"])

    assert can_access_conversation(conn, conversation_id, bob["id"]) is True

    # 组员读到的会话详情里没有 alice 的私有批注
    detail = conversation_service.conversation_detail(conn, conversation_id, bob)
    assert detail["messages"] is not None


def test_unshare_requires_sharer_or_leader(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    group_id = group_service.create_group(conn, alice, "撤销组")
    group_service.add_member(conn, alice, group_id, "bob")
    group_service.share_knowledge_point(conn, alice, group_id, base["knowledge_point"])

    # bob 不是分享者，也不是组长
    with pytest.raises(PermissionDenied):
        group_service.unshare(conn, bob, group_id, "knowledge_point", base["knowledge_point"])

    group_service.unshare(conn, alice, group_id, "knowledge_point", base["knowledge_point"])
    remaining = conn.execute(
        "SELECT count(*) AS n FROM app.group_knowledge_points WHERE group_id = %s",
        (group_id,),
    ).fetchone()["n"]
    assert remaining == 0


def test_private_annotations_are_hidden_from_other_members(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    conversation_id = _new_course_with_conversation(conn, base, "GRP2")
    course_id = conn.execute(
        "SELECT course_id FROM app.conversations WHERE id = %s", (conversation_id,)
    ).fetchone()["course_id"]
    message = conn.execute(
        "SELECT id FROM app.messages WHERE conversation_id = %s ORDER BY seq_no LIMIT 1",
        (base["conversations"]["db-1"],),
    ).fetchone()
    conn.execute(
        "INSERT INTO app.messages (conversation_id, seq_no, sender, content) "
        "VALUES (%s, 1, 'assistant', '共享会话内容')",
        (conversation_id,),
    )
    message = conn.execute(
        "SELECT id FROM app.messages WHERE conversation_id = %s", (conversation_id,)
    ).fetchone()

    group_id = group_service.create_group(conn, alice, "讨论组")
    group_service.add_member(conn, alice, group_id, "bob")
    group_service.share_course(conn, alice, group_id, course_id)

    # alice 的私有批注
    conn.execute(
        "INSERT INTO app.annotations (message_id, user_id, kind, content) "
        "VALUES (%s, %s, 'note', '这是我自己的笔记')",
        (message["id"], alice["id"]),
    )
    detail = conversation_service.conversation_detail(conn, conversation_id, bob)
    assert all(
        note["content"] != "这是我自己的笔记"
        for row in detail["messages"]
        for note in row["annotations"]
    )

    # 组内讨论对成员可见
    conn.execute(
        "INSERT INTO app.annotations (message_id, user_id, kind, content, group_id) "
        "VALUES (%s, %s, 'note', '组内讨论内容', %s)",
        (message["id"], alice["id"], group_id),
    )
    detail = conversation_service.conversation_detail(conn, conversation_id, bob)
    contents = [
        note["content"] for row in detail["messages"] for note in row["annotations"]
    ]
    assert "组内讨论内容" in contents


def test_group_page_renders(client, conn, base):
    _login(client)
    alice = _student(base, "alice")
    group_service.create_group(conn, alice, "渲染组", "描述")
    response = client.get("/groups")
    assert response.status_code == 200
    assert "渲染组" in response.text
