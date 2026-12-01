from __future__ import annotations

import pytest

from app.errors import PermissionDenied
from app.permissions import can_access_conversation  # noqa: F401
from app.services import group_service


def _student(base, name: str) -> dict:
    return {"id": base["users"][name], "system_role": "student"}


def _shared_course_with_points(conn, base) -> tuple[int, int]:
    """alice 建一门课 + 一个知识点，共享给群组。"""
    with conn.transaction():
        course = conn.execute(
            "INSERT INTO app.courses (code, name, semester, created_by) "
            "VALUES ('BOARD', '看板课', '2026 秋', %s) RETURNING id",
            (base["users"]["alice"],),
        ).fetchone()
        conn.execute(
            "INSERT INTO app.course_members (course_id, user_id, role) "
            "VALUES (%s, %s, 'owner')",
            (course["id"], base["users"]["alice"]),
        )
    point = conn.execute(
        "INSERT INTO app.knowledge_points (course_id, name, origin) "
        "VALUES (%s, '索引', 'manual') RETURNING id",
        (course["id"],),
    ).fetchone()
    return course["id"], point["id"]


def _mastery(conn, user_id: int, course_id: int, point_id: int, score: int) -> None:
    conn.execute(
        "INSERT INTO app.knowledge_mastery (user_id, course_id, knowledge_point_id, score) "
        "VALUES (%s, %s, %s, %s)",
        (user_id, course_id, point_id, score),
    )


def test_mastery_board_hides_single_sample_and_averages_members(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    course_id, point_id = _shared_course_with_points(conn, base)

    group_id = group_service.create_group(conn, alice, "看板组")
    group_service.add_member(conn, alice, group_id, "bob")
    group_service.share_course(conn, alice, group_id, course_id)

    # 只有 alice 作答：样本不足，不展示分数
    _mastery(conn, alice["id"], course_id, point_id, 9)
    board = group_service.mastery_board(conn, alice["id"], group_id)
    assert board["rated_pairs"] == 0
    assert board["courses"][0]["insufficient"] == 1
    assert board["courses"][0]["points"] == []

    # bob 也作答后，展示平均分（掌握度只能由课程成员写入）
    conn.execute(
        "INSERT INTO app.course_members (course_id, user_id, role) VALUES (%s, %s, 'viewer')",
        (course_id, bob["id"]),
    )
    _mastery(conn, bob["id"], course_id, point_id, 5)
    board = group_service.mastery_board(conn, alice["id"], group_id)
    course = board["courses"][0]
    assert course["rated_pairs"] == 1
    assert course["points"][0]["name"] == "索引"
    assert course["points"][0]["average"] == 7.0
    assert course["points"][0]["rated_members"] == 2
    assert board["average"] == 7.0


def test_mastery_board_excludes_outsiders(conn, base):
    alice = _student(base, "alice")
    course_id, point_id = _shared_course_with_points(conn, base)

    group_id = group_service.create_group(conn, alice, "只有两人组")
    group_service.add_member(conn, alice, group_id, "bob")
    group_service.share_course(conn, alice, group_id, course_id)

    _mastery(conn, alice["id"], course_id, point_id, 9)
    # admin 不是群成员且有掌握度记录（模拟历史数据），不应计入
    conn.execute(
        "INSERT INTO app.course_members (course_id, user_id, role) VALUES (%s, %s, 'viewer')",
        (course_id, base["users"]["admin"]),
    )
    _mastery(conn, base["users"]["admin"], course_id, point_id, 1)

    board = group_service.mastery_board(conn, alice["id"], group_id)
    course = board["courses"][0]
    assert course["points"] == []
    assert course["insufficient"] == 1


def test_mastery_board_requires_membership(conn, base):
    alice = _student(base, "alice")
    bob = _student(base, "bob")
    group_id = group_service.create_group(conn, alice, "私有组")
    with pytest.raises(PermissionDenied):
        group_service.mastery_board(conn, bob["id"], group_id)
