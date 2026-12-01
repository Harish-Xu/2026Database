"""在服务器部署里创建账号或重置密码（管理员 / 学生）。

本版本没有自助注册：服务器模式下 /setup 返回 404，账号只能由维护者创建。
在容器内执行（推荐，连接串来自 compose 环境变量）：

    docker compose exec app python deploy/create_admin.py --username teacher --role admin
    docker compose exec app python deploy/create_admin.py --username student01 --role student

重置已有账号的密码：

    docker compose exec app python deploy/create_admin.py --username student01 --reset-password

自动化脚本可用 --password-stdin 从标准输入读取密码，避免进程列表泄露：

    printf '%s' "$LS_INITIAL_PASSWORD" | docker compose exec -T app \
        python deploy/create_admin.py --username teacher --password-stdin

注意：重置密码不会让已经登录的浏览器会话失效（会话里只存 user_id，按 SESSION_MAX_AGE 过期）。
需要强制下线时停用账号（管理页）或更换 SESSION_SECRET。
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,50}$")
ROLES = ("admin", "student")


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("密码（至少 8 位，输入不回显）：")
    second = getpass.getpass("再次输入密码：")
    if first != second:
        raise SystemExit("两次输入的密码不一致")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="创建学习空间账号")
    parser.add_argument("--username", required=True, help="3–50 位字母、数字或下划线")
    parser.add_argument("--display-name", help="显示名称，默认与用户名相同")
    parser.add_argument("--role", choices=ROLES, default="admin")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="只重置已有账号的密码，不新建账号",
    )
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="从标准输入读一行作为密码（非交互场景）",
    )
    args = parser.parse_args(argv)

    username = args.username.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise SystemExit("用户名需为 3–50 位字母、数字或下划线")
    display_name = (args.display_name or username).strip()
    if not display_name or len(display_name) > 100:
        raise SystemExit("显示名称需为 1–100 字")

    password = read_password(args.password_stdin)
    if len(password) < 8:
        raise SystemExit("密码至少 8 位")

    import psycopg
    from psycopg.errors import UniqueViolation
    from psycopg.rows import dict_row

    from app.auth import hash_password
    from app.config import settings
    from app.services.auth_service import create_user

    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        if args.reset_password:
            user = conn.execute(
                "UPDATE app.users SET password_hash = %s "
                "WHERE lower(username) = lower(%s) "
                "RETURNING username, display_name, system_role",
                (hash_password(password), username),
            ).fetchone()
            if user is None:
                raise SystemExit(f"没有找到账号 {username}，请先创建")
            print(f"[OK] 已重置 {user['username']} 的密码，请通知本人尽快登录确认。")
            return 0

        try:
            user = create_user(
                conn, username, password, display_name, system_role=args.role
            )
        except UniqueViolation:
            raise SystemExit(
                f"用户名 {username} 已存在；改密码请加 --reset-password"
            ) from None

    print(
        f"[OK] 已创建 {user['system_role']} 账号 {user['username']}"
        f"（{user['display_name']}），现在可以用它登录。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
