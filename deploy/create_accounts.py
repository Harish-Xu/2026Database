"""批量创建账号（服务器没有自助注册时的运维入口）。

用法（在仓库根目录，本机或容器内）：

    # 1) 准备 CSV：username,display_name,role
    cat > accounts.csv <<'CSV'
    student01,张三,student
    student02,李四,student
    teacher,王老师,admin
    CSV

    # 2) 生成账号与随机密码，凭据写到 accounts-created.csv（600）
    docker compose exec -T app python deploy/create_accounts.py accounts.csv --output accounts-created.csv

    # 本机直接跑：
    python deploy/create_accounts.py accounts.csv --output accounts-created.csv

CSV 第四列（可选）可以指定密码；留空则随机生成 16 位。
已存在的用户名会被跳过，不会改密码（改密码用 create_admin.py --reset-password）。
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

USERNAME_PATTERN = str.maketrans("", "")
ROLES = ("admin", "student")
MIN_PASSWORD = 8
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"


def _valid_username(value: str) -> bool:
    import re

    return bool(re.fullmatch(r"[A-Za-z0-9_]{3,50}", value or ""))


def generate_password(length: int = 16) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def create_accounts(conn, rows: list[dict]) -> dict:
    """按行创建账号；返回 created / skipped / failed 三组结果。"""
    from psycopg.errors import UniqueViolation

    from app.services.auth_service import create_user

    created: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []

    for row in rows:
        username = (row.get("username") or "").strip()
        display_name = (row.get("display_name") or username).strip()[:100]
        role = (row.get("role") or "student").strip() or "student"
        password = (row.get("password") or "").strip() or generate_password()

        if not _valid_username(username):
            failed.append({**row, "reason": "用户名需为 3-50 位字母、数字或下划线"})
            continue
        if role not in ROLES:
            failed.append({**row, "reason": f"角色只能是 {ROLES}"})
            continue
        if len(password) < MIN_PASSWORD:
            failed.append({**row, "reason": f"密码至少 {MIN_PASSWORD} 位"})
            continue

        try:
            user = create_user(
                conn, username, password, display_name, system_role=role
            )
        except UniqueViolation:
            skipped.append({"username": username, "reason": "用户名已存在"})
            continue

        created.append(
            {
                "username": user["username"],
                "password": password,
                "role": role,
                "display_name": user["display_name"],
            }
        )
    return {"created": created, "skipped": skipped, "failed": failed}


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [
            {key: (value or "").strip() for key, value in row.items() if key}
            for row in csv.DictReader(handle)
        ]


def _write_credentials(path: Path, created: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["username", "password", "role", "display_name"])
    for row in created:
        writer.writerow(
            [row["username"], row["password"], row["role"], row["display_name"]]
        )
    path.write_text(buffer.getvalue(), encoding="utf-8")
    with contextlib.suppress(OSError):
        path.chmod(0o600)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="批量创建学习空间账号")
    parser.add_argument("csv_path", help="输入 CSV：username,display_name,role,password(可选)")
    parser.add_argument("--output", help="把新建账号与密码写到这个 CSV（建议 600）")
    parser.add_argument(
        "--dry-run", action="store_true", help="只校验，不写数据库"
    )
    args = parser.parse_args(argv)

    path = Path(args.csv_path)
    if not path.exists():
        raise SystemExit(f"找不到 {path}")

    rows = _read_csv(path)
    if not rows:
        raise SystemExit("CSV 没有数据行")

    if args.dry_run:
        print(f"[DRY] 共 {len(rows)} 行；用户名/角色校验：")
        for row in rows:
            name = (row.get("username") or "").strip()
            role = (row.get("role") or "student").strip() or "student"
            state = "ok" if _valid_username(name) and role in ROLES else "invalid"
            print(f"  {name or '(空)'} · {role} · {state}")
        return 0

    import psycopg
    from psycopg.rows import dict_row

    from app.config import settings

    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        result = create_accounts(conn, rows)
        conn.commit()

    for row in result["created"]:
        print(f"[NEW] {row['role']:7s} {row['username']}（{row['display_name']}）")
    for row in result["skipped"]:
        print(f"[SKIP] {row['username']}：{row['reason']}")
    for row in result["failed"]:
        print(f"[FAIL] {row.get('username') or '(空)'}：{row['reason']}")

    if result["created"] and args.output:
        _write_credentials(Path(args.output), result["created"])
        print(f"[OK] 凭据已写入 {args.output}（请分发给本人后删除）")
    elif result["created"]:
        print("[提示] 未指定 --output，密码只打印在本次输出里，请立刻保存")

    print(
        f"完成：新建 {len(result['created'])}，跳过 {len(result['skipped'])}，"
        f"失败 {len(result['failed'])}"
    )
    return 0 if not result["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
