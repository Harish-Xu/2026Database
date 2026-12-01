from __future__ import annotations

from app.services.auth_service import authenticate
from deploy.create_accounts import create_accounts, generate_password


def test_batch_create_skips_existing_and_reports_invalid(conn, base):
    rows = [
        {"username": "student_a", "display_name": "甲", "role": "student"},
        {"username": "student_b", "display_name": "乙", "role": "student"},
        {"username": "alice", "display_name": "重复", "role": "student"},
        {"username": "x", "display_name": "太短", "role": "student"},
        {"username": "student_c", "display_name": "丙", "role": "teacher"},
        {"username": "student_d", "display_name": "丁", "role": "student", "password": "Passw0rd!x"},
    ]
    result = create_accounts(conn, rows)

    assert {row["username"] for row in result["created"]} == {
        "student_a",
        "student_b",
        "student_d",
    }
    assert [row["username"] for row in result["skipped"]] == ["alice"]
    assert {row["username"] for row in result["failed"]} == {"x", "student_c"}

    # 生成的密码可以直接登录
    created_a = next(row for row in result["created"] if row["username"] == "student_a")
    assert len(created_a["password"]) >= 12
    user = authenticate(conn, "student_a", created_a["password"])
    assert user is not None and user["system_role"] == "student"

    # 显式密码按原样使用
    assert authenticate(conn, "student_d", "Passw0rd!x") is not None


def test_generate_password_is_random_and_readable():
    first = generate_password()
    second = generate_password()
    assert len(first) == 16 and len(second) == 16
    assert first != second
    assert all(ch.isalnum() for ch in first)
