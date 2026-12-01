#!/bin/sh
# 首次部署：生成局域网模式的 .env（随机 SESSION_SECRET，不覆盖已有文件）
#
# 用法（在仓库根目录）：
#     cp deploy/bootstrap-lan.sh . && sh bootstrap-lan.sh
# 或直接：sh deploy/bootstrap-lan.sh（脚本会自动 cd 到仓库根目录）
#
# 生成后请立刻检查 .env：INIT_DB=1 只用于首次初始化，建库与建号完成后改成 0。
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$ROOT"

if [ ! -f docker-compose.yml ]; then
    echo "未找到 docker-compose.yml，请在仓库根目录执行" >&2
    exit 1
fi

if [ -f .env ]; then
    echo ".env 已存在，未覆盖：$ROOT/.env" >&2
    exit 1
fi

umask 077
SECRET=$(openssl rand -base64 48 | tr -d '\n')

cat > .env <<EOF
APP_ENV=lan
SESSION_SECRET=$SECRET
SESSION_COOKIE_SECURE=false
SESSION_MAX_AGE=604800
BIND_HOST=0.0.0.0
INIT_DB=1
SEED_DEMO=0
TZ=Asia/Shanghai
ADMIN_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/postgres
EOF

chmod 600 .env
echo "已写入 $ROOT/.env（SESSION_SECRET 随机生成，长度 ${#SECRET}）"
echo "下一步：docker compose -f docker-compose.yml -f deploy/docker-compose.lan.yml up -d --build"
