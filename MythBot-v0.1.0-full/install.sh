#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
docker compose version >/dev/null
docker info >/dev/null
random_hex() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
if [[ ! -e .env ]]; then
  if docker volume inspect mythbot_mysql >/dev/null 2>&1; then
    echo '已有数据库，需先恢复原 .env。' >&2
    exit 1
  fi
  tmp=$(mktemp .env.XXXXXX)
  for name in DB_ROOT DB_PASSWORD CACHE_PASSWORD MASTER_KEY SETUP_TOKEN; do
    printf '%s=%s\n' "$name" "$(random_hex)" >> "$tmp"
  done
  printf 'BIND=%s\nPORT=%s\n' "${BIND:-127.0.0.1}" "${PORT:-8080}" >> "$tmp"
  mv "$tmp" .env
fi
chmod 600 .env
docker compose config -q
docker compose up -d --build --wait --wait-timeout 300
printf 'MythBot 已就绪 · http://127.0.0.1:%s\n' "$(sed -n 's/^PORT=//p' .env)"
if docker compose exec -T app python -c "import urllib.request,json,sys;sys.exit(0 if json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/status'))['setup'] else 1)"; then
  printf '首次安装码 %s\n' "$(sed -n 's/^SETUP_TOKEN=//p' .env)"
fi
