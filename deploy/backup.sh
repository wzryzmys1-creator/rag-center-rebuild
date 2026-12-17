#!/usr/bin/env bash
# Postgres 每日备份：保留最近 7 天
# 用法：crontab -e 加一行
#   0 3 * * * /opt/rag-center/deploy/backup.sh >> /var/log/rag-center-backup.log 2>&1
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/opt/rag-center/backups}"
CONTAINER="${CONTAINER:-rag-prod-postgres}"
DB="${POSTGRES_DB:-rag_center_rebuild}"
USER="${POSTGRES_USER:-postgres}"
KEEP_DAYS="${KEEP_DAYS:-7}"

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${DB}_${STAMP}.sql.gz"

docker exec "$CONTAINER" pg_dump -U "$USER" "$DB" | gzip > "$FILE"
echo "[$(date '+%F %T')] backup ok -> $FILE ($(du -h "$FILE" | cut -f1))"

# 只留最近 N 天
find "$BACKUP_DIR" -name "${DB}_*.sql.gz" -mtime "+$KEEP_DAYS" -delete
