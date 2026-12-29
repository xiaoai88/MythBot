#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
exec 9>.maintenance.lock
flock -n 9 || { echo '正在安装或清理，请稍后再试。' >&2; exit 1; }
[[ -f data/identity.json && -f .env ]] || { echo '未找到本地数据或配置。' >&2; exit 1; }
mkdir -p backups
file="backups/myth-$(date +%Y%m%d-%H%M%S).tar.gz"
paused=0
finish_backup() {
  if (( paused )); then docker compose unpause app >/dev/null; fi
  rm -f -- "$file.tmp"
}
trap finish_backup EXIT
if [[ -n $(docker compose ps --status running -q app) ]]; then
  docker compose pause app >/dev/null
  paused=1
fi
tar --exclude='./snapshots' --exclude='./queue' --exclude='./.writer' --exclude='*.tmp' -C data -czf "$PWD/$file.tmp" .
tar -tzf "$file.tmp" >/dev/null
mv "$file.tmp" "$file"
printf '已备份至 %s，请另行保管 .env。\n' "$file"
