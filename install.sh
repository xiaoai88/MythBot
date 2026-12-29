#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077

usage() {
  echo '用法：bash install.sh [--port 后台端口] [--redis-port 宝塔Redis端口]'
}
requested=${PORT-}
redis_port=${REDIS_PORT-}
while (( $# )); do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    -p|--port|--redis-port)
      (( $# >= 2 )) && [[ -n $2 ]] || { usage >&2; exit 2; }
      if [[ $1 == --redis-port ]]; then redis_port=$2; else requested=$2; fi
      shift 2 ;;
    --port=?*) requested=${1#*=}; shift ;;
    --redis-port=?*) redis_port=${1#*=}; shift ;;
    [0-9]*) requested=$1; shift ;;
    *) usage >&2; exit 2 ;;
  esac
done
unset PORT
command -v python3 >/dev/null || { echo '请先安装 Python 3（安装检查只使用标准库）。' >&2; exit 1; }
exec 9>.maintenance.lock
flock -n 9 || { echo '已有 MythBot 安装或维护任务正在运行。' >&2; exit 1; }

# Read only the two literal settings written by this installer. Never source .env.
setting() {
  awk -v key="$1" '
    $0 ~ "^[[:space:]]*(export[[:space:]]+)?" key "[[:space:]]*=" {
      sub(/^[^=]*=[[:space:]]*/, "")
      sub(/[[:space:]]+#.*/, "")
      gsub(/[[:space:]"\047]/, "")
      value=$0
    }
    END {print value}' .env
}
valid_port() {
  [[ $1 =~ ^[0-9]{1,5}$ ]] && (( 10#$1 >= 1 && 10#$1 <= 65535 ))
}

docker compose version >/dev/null
docker info >/dev/null
new=1
saved=8080
current=''
if [[ -f .env ]]; then
  new=0
  saved=$(setting PORT)
  saved=${saved:-8080}
  bind=$(setting BIND)
  bind=${bind:-127.0.0.1}
  if [[ -z $redis_port ]]; then redis_port=$(setting REDIS_PORT); fi
  export REDIS_PASS_B64="${REDIS_PASS_B64:-$(setting REDIS_PASS_B64)}"
  [[ -n $(setting SETUP_TOKEN) && -n $(setting MASTER_KEY) ]] || { echo '请恢复原 .env 密钥。' >&2; exit 1; }
  current=$(docker compose port app 8080 2>/dev/null || true)
  active=$(docker compose ps --status running -q app 2>/dev/null || true)
  if [[ -n $active && $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$active") == host ]]; then
    current=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$active" | awk -F= '$1=="BIND" {h=$2} $1=="PORT" {p=$2} END {if(h ~ /:/) h="[" h "]";print h ":" p}')
  fi
elif [[ -e data/identity.json || -e data/legacy.json ]] || docker volume inspect mythbot_mysql >/dev/null 2>&1; then
  echo '检测到旧数据，请先恢复原 .env。' >&2
  exit 1
else
  bind=${BIND:-127.0.0.1}
fi
unset BIND
[[ $bind =~ ^[0-9A-Fa-f:.]+$ ]] || { echo 'BIND 需要填写 IP 地址。' >&2; exit 2; }
address=$bind
if [[ $bind == *:* ]]; then address="[$bind]"; fi

redis_port=${redis_port:-6379}
valid_port "$redis_port" || { echo 'Redis 端口无效。' >&2; exit 2; }
export REDIS_PORT=$((10#$redis_port))
REDIS_PASS_B64=$(python3 manage.py redis)
export REDIS_PASS_B64
unset REDIS_PASSWORD
echo "宝塔 Redis 已连接 · 127.0.0.1:$REDIS_PORT"

# An unchanged mapping owned by this Compose service is valid on upgrades.
available() {
  local port=$1 ports
  if [[ $current == "$address:$port" ]]; then return 0; fi
  ports=$(docker ps --format '{{.Ports}}') || return 1
  if grep -Eq ":${port}->[0-9]+/tcp" <<<"$ports"; then
    return 1
  fi
  python3 - "$bind" "$port" <<'PY'
import socket, sys
host, port = sys.argv[1:]
with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as sock:
    try:
        # Match Uvicorn on Linux. Allow TIME_WAIT, never share a live listener.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, int(port)))
        sock.listen(1)
    except OSError:
        sys.exit(1)
PY
}

port=${requested:-$saved}
interactive=0
if [[ -z $requested && -t 0 ]]; then interactive=1; fi
prompt=$new
while true; do
  if (( interactive && prompt )); then
    read -r -p "请输入后台端口（1–65535，回车使用 $saved）: " answer || exit 2
    port=${answer:-$saved}
  fi
  if ! valid_port "$port"; then
    echo '端口必须是 1–65535 之间的整数。' >&2
  else
    port=$((10#$port))
    if available "$port"; then break; fi
    echo "无法绑定 $address:$port，端口可能已被占用。请更换端口。" >&2
  fi
  if (( ! interactive )); then usage >&2; exit 2; fi
  prompt=1
done

random_hex() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
tmp=$(mktemp .env.mythbot.XXXXXX)
trap 'rm -f -- "$tmp"' EXIT
if (( new )); then
  for name in MASTER_KEY SETUP_TOKEN; do
    printf '%s=%s\n' "$name" "$(random_hex)" >> "$tmp"
  done
  printf 'BIND=%s\n' "$bind" >> "$tmp"
else
  awk '!/^[[:space:]]*(export[[:space:]]+)?(PORT|APP_UID|REDIS_PORT|REDIS_PASS_B64|HEALTH_HOST|DB_ROOT|DB_PASSWORD|CACHE_PASSWORD)[[:space:]]*=/' .env > "$tmp"
fi
[[ ! -L data ]] || { echo '数据目录不能是符号链接。' >&2; exit 1; }
mkdir -p data
APP_UID=$(id -u)
if (( APP_UID == 0 )); then
  APP_UID=10001
  chown 10001:10001 data
fi
chmod 700 data
HEALTH_HOST=$address
if [[ $bind == 0.0.0.0 ]]; then HEALTH_HOST=127.0.0.1; fi
if [[ $bind == :: ]]; then HEALTH_HOST='[::1]'; fi
export PORT="$port" BIND="$bind" APP_UID HEALTH_HOST
printf 'PORT=%s\nREDIS_PORT=%s\nREDIS_PASS_B64=%s\nAPP_UID=%s\nHEALTH_HOST=%s\n' "$port" "$REDIS_PORT" "$REDIS_PASS_B64" "$APP_UID" "$HEALTH_HOST" >> "$tmp"
docker compose --env-file "$tmp" config -q
if (( new )); then mv "$tmp" .env; fi
legacy=0
if [[ ! -f data/.imported ]] && docker volume inspect mythbot_mysql >/dev/null 2>&1; then
  legacy=1
  mkdir -p backups
  if [[ ! -f backups/legacy.env ]]; then cp .env backups/legacy.env; fi
  docker compose build
  python3 manage.py migrate
fi
if (( legacy )); then
  docker compose up -d --no-build --wait --wait-timeout 300
else
  docker compose up -d --build --wait --wait-timeout 300
fi
if (( ! new )); then mv "$tmp" .env; fi
touch data/ready
if [[ -f data/.imported ]]; then python3 manage.py retire; fi
printf 'MythBot 已就绪 · http://%s:%s\n' "$address" "$port"
if (( ! new )) && [[ $port != "$saved" ]]; then
  echo "端口已从 $saved 改为 $port。使用反向代理时，请同步修改目标端口。"
fi
if docker compose exec -T app python -c "import urllib.request,json,sys;sys.exit(0 if json.load(urllib.request.urlopen('http://$HEALTH_HOST:$port/api/status'))['setup'] else 1)"; then
  printf '首次安装码 %s\n' "$(sed -n 's/^SETUP_TOKEN=//p' .env)"
fi
