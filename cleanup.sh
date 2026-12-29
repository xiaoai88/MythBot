#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
exec 9>.maintenance.lock
flock -n 9 || { echo '正在安装或备份，请稍后再试。' >&2; exit 1; }
python3 manage.py cleanup "$@"
