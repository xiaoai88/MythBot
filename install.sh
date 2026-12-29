#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077

usage() {
  echo '用法：bash install.sh [--port 端口号]，例如 bash install.sh --port 9090'
}
requested=${PORT-}
case "$#" in
  0) ;;
  1)
    case "$1" in
      -h|--help) usage; exit 0 ;;
      --port=*) requested=${1#*=} ;;
      *) requested=$1 ;;
    esac ;;
  2)
    [[ $1 == --port || $1 == -p ]] || { usage >&2; exit 2; }
    requested=$2 ;;
  *) usage >&2; exit 2 ;;
esac
if (( $# )) && [[ -z $requested ]]; then usage >&2; exit 2; fi
unset PORT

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
  current=$(docker compose port app 8080 2>/dev/null || true)
elif docker volume inspect mythbot_mysql >/dev/null 2>&1; then
  echo '已有数据库，需先恢复原 .env。' >&2
  exit 1
else
  bind=${BIND:-127.0.0.1}
fi
unset BIND
[[ $bind =~ ^[0-9A-Fa-f:.]+$ ]] || { echo 'BIND 需要填写 IP 地址。' >&2; exit 2; }
address=$bind
if [[ $bind == *:* ]]; then address="[$bind]"; fi

# An unchanged mapping owned by this Compose service is valid on upgrades.
available() {
  local port=$1 ports listeners
  if [[ $current == "$address:$port" ]]; then return 0; fi
  ports=$(docker ps --format '{{.Ports}}') || return 1
  if grep -Eq ":${port}->[0-9]+/tcp" <<<"$ports"; then
    return 1
  fi
  if command -v python3 >/dev/null; then
    python3 - "$bind" "$port" <<'PY'
import socket, sys
host, port = sys.argv[1:]
with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as sock:
    try:
        sock.bind((host, int(port)))
    except PermissionError:
        # A rootful Docker daemon may still publish a privileged port.
        pass
    except OSError:
        sys.exit(1)
PY
  elif command -v ss >/dev/null && listeners=$(ss -H -ltn "sport = :$port" 2>/dev/null); then
    [[ -z $listeners ]]
  else
    # Docker performs the final bind check, including concurrent changes.
    return 0
  fi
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
tmp=$(mktemp .env.XXXXXX)
trap 'rm -f -- "$tmp"' EXIT
if (( new )); then
  for name in DB_ROOT DB_PASSWORD CACHE_PASSWORD MASTER_KEY SETUP_TOKEN; do
    printf '%s=%s\n' "$name" "$(random_hex)" >> "$tmp"
  done
  printf 'BIND=%s\n' "$bind" >> "$tmp"
else
  awk '!/^[[:space:]]*(export[[:space:]]+)?PORT[[:space:]]*=/' .env > "$tmp"
fi
printf 'PORT=%s\n' "$port" >> "$tmp"
export PORT="$port" BIND="$bind"
docker compose --env-file "$tmp" config -q
if (( new )); then
  # Save generated keys before the database volume is initialized.
  mv "$tmp" .env
fi
docker compose up -d --build --wait --wait-timeout 300
if (( ! new )); then mv "$tmp" .env; fi
printf 'MythBot 已就绪 · http://%s:%s\n' "$address" "$port"
if (( ! new )) && [[ $port != "$saved" ]]; then
  echo "端口已从 $saved 改为 $port。使用反向代理时，请同步修改目标端口。"
fi
if docker compose exec -T app python -c "import urllib.request,json,sys;sys.exit(0 if json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/status'))['setup'] else 1)"; then
  printf '首次安装码 %s\n' "$(sed -n 's/^SETUP_TOKEN=//p' .env)"
fi
