#!/bin/sh
# 学习空间 · 校内服务器数据库备份（POSIX sh）
#
# 设计：
#   1. 宿主机有 pg_dump 且能导入 app 包时，调用仓库自带的 scripts/backup.py
#      （读取 .env 里的 ADMIN_DATABASE_URL，使用 --keep 自己保留最近 N 份）。
#   2. 没有 pg_dump（例如只有 Docker 的最小化服务器）时，回退到 db 容器内执行
#      pg_dump，输出同样写到 $BACKUP_DIR，本脚本自己按份数保留。
#
# 用法：
#   deploy/backup.sh
#   BACKUP_DIR=/var/backups/learning-space KEEP=30 deploy/backup.sh
#
# cron 示例见 docs/deployment.md。

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
cd "$REPO_DIR"

BACKUP_DIR=${BACKUP_DIR:-$REPO_DIR/data/backups}
KEEP=${KEEP:-14}
DB_NAME=${DB_NAME:-learning_space}
LOG_FILE=${LOG_FILE:-$BACKUP_DIR/backup.log}
PYTHON=${PYTHON:-python3}
COMPOSE=${COMPOSE:-docker compose}

mkdir -p "$BACKUP_DIR"

# 简单日志轮转：超过 1 MiB 就挪成 .1，避免长期无人看导致占满磁盘。
if [ -f "$LOG_FILE" ] && [ "$(wc -c <"$LOG_FILE")" -gt 1048576 ]; then
    mv -f "$LOG_FILE" "$LOG_FILE.1"
fi
# 日志目录不可写时退化为只输出到 stderr，备份本身不因此失败。
if ! touch "$LOG_FILE" 2>/dev/null; then
    LOG_FILE=/dev/null
fi

log() {
    printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"
}

prune_dumps() {
    # 只清理本脚本命名的文件；按修改时间从新到旧，保留最近 $KEEP 份。
    # 文件名由本脚本生成、不含空格，因此这里的单词拆分是安全的。
    count=0
    for dump in $(ls -1t "$BACKUP_DIR"/learning-space-*.dump 2>/dev/null || true); do
        count=$((count + 1))
        if [ "$count" -gt "$KEEP" ]; then
            rm -f "$dump"
            log "清理过期备份：$dump"
        fi
    done
}

STAMP=$(date '+%Y%m%d-%H%M%S')
TARGET="$BACKUP_DIR/learning-space-$STAMP.dump"
PARTIAL="$TARGET.part"
# 任何中断都只留下 .part，prune 只匹配 *.dump，不会把残缺文件当有效备份。
trap 'rm -f "$PARTIAL"' EXIT HUP INT TERM

log "开始备份数据库 $DB_NAME → $BACKUP_DIR（保留 $KEEP 份）"

if command -v pg_dump >/dev/null 2>&1 && command -v "$PYTHON" >/dev/null 2>&1; then
    log "使用宿主机 pg_dump + scripts/backup.py"
    if "$PYTHON" scripts/backup.py --output-dir "$BACKUP_DIR" --keep "$KEEP" >>"$LOG_FILE" 2>&1; then
        log "备份完成（scripts/backup.py）"
        exit 0
    fi
    log "scripts/backup.py 失败（详见上方日志），回退到容器内 pg_dump"
fi

if ! command -v docker >/dev/null 2>&1; then
    log "错误：宿主机没有可用的 pg_dump，也没有 docker；请安装 postgresql-client 或 Docker"
    exit 1
fi

log "使用 db 容器执行 pg_dump"
# pg_dump 把自定义格式写到 stdout，由宿主机重定向到文件，因此不需要在容器里挂载备份目录。
if $COMPOSE exec -T db pg_dump -U postgres -d "$DB_NAME" --format=custom >"$PARTIAL"; then
    mv "$PARTIAL" "$TARGET"
    prune_dumps
    log "备份完成：$TARGET（$(wc -c <"$TARGET") 字节）"
else
    log "错误：容器内 pg_dump 失败"
    exit 1
fi
