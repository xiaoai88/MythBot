#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p backups
file="backups/myth-$(date +%Y%m%d-%H%M%S).sql.gz"
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump --single-transaction --no-tablespaces --set-gtid-purged=OFF -u myth myth' | gzip > "$file.tmp"
mv "$file.tmp" "$file"
printf '数据库备份 %s，请另行保管 .env。\n' "$file"
