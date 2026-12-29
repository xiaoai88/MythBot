"""Linux host helpers for the installer. Python 3 standard library only."""

import argparse
import base64
import getpass
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

DATA = Path("data")
LEGACY = "mythbot_mysql"


def docker(*args, check=True):
    proc = subprocess.run(
        ["docker", *args],
        check=check,
        stdout=subprocess.PIPE,
        stderr=None if check else subprocess.DEVNULL,
        text=True,
    )
    return proc.stdout.rstrip("\r\n") if not proc.returncode else ""


def probe_redis(port):
    raw = os.getenv("REDIS_PASSWORD")
    secret = (
        raw.encode()
        if raw is not None
        else base64.b64decode(os.getenv("REDIS_PASS_B64", ""), validate=True)
    )
    for attempt in range(2):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                stream = client.makefile("rb")

                def send(*parts, stream=stream):
                    request = b"*%d\r\n" % len(parts)
                    for part in parts:
                        request += b"$%d\r\n" % len(part) + part + b"\r\n"
                    client.sendall(request)
                    return stream.readline(4096).rstrip()

                reply = send(b"PING")
                if reply.startswith(b"-NOAUTH") and secret:
                    if send(b"AUTH", secret) == b"+OK":
                        reply = send(b"PING")
                elif reply == b"+PONG":
                    secret = b""
                if reply == b"+PONG":
                    print(base64.b64encode(secret).decode())
                    return
                if not reply.startswith(b"-NOAUTH"):
                    raise SystemExit("Redis 响应异常，请检查端口和访问权限。")
        except OSError:
            raise SystemExit(
                f"无法连接本机 Redis（127.0.0.1:{port}）。请在宝塔 → 软件商店安装并启动 Redis，或用 --redis-port 指定已有端口。"
            )
        if attempt or not sys.stdin.isatty():
            raise SystemExit(
                "宝塔 Redis 需要正确密码。请在终端重新执行安装，或设置 REDIS_PASSWORD 环境变量。"
            )
        secret = getpass.getpass("请输入宝塔 Redis 密码（不回显）: ").encode()
    raise SystemExit(1)


def service(name):
    ids = docker(
        "ps",
        "-aq",
        "--filter",
        "label=com.docker.compose.project=mythbot",
        "--filter",
        "label=com.docker.compose.service=" + name,
    ).split()
    if len(ids) > 1:
        raise SystemExit("存在多个同名服务，已停止。")
    if not ids:
        return ""
    cid = ids[0]
    path = docker(
        "inspect",
        "-f",
        '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}',
        cid,
    )
    if Path(path).resolve() != Path.cwd():
        raise SystemExit("检测到其他目录的 MythBot 服务，已停止。")
    return cid


def is_running(cid):
    return cid and docker("inspect", "-f", "{{.State.Running}}", cid) == "true"


def migrate():
    if (DATA / ".imported").exists() or (DATA / "legacy.json").exists():
        return
    if (DATA / "identity.json").exists():
        raise SystemExit("本地数据已存在，停止覆盖。请核实原数据卷。")
    cid = service("mysql")
    if not cid:
        raise SystemExit(
            "检测到旧 MySQL 数据卷，未找到对应容器。请保留原 .env 和数据卷，恢复原容器后再升级。"
        )
    if (
        LEGACY
        not in docker(
            "inspect", "-f", "{{range .Mounts}}{{println .Name}}{{end}}", cid
        ).split()
    ):
        raise SystemExit("旧数据卷与容器不匹配，已停止。")

    def query(sql):
        return docker(
            "exec",
            cid,
            "sh",
            "-c",
            'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -NBr -u myth myth -e "$1"',
            "sh",
            sql,
        ).splitlines()

    started = not is_running(cid)
    if started:
        docker("start", cid)
    app = service("app")
    running = is_running(app)
    try:
        for _ in range(40):
            try:
                query("SELECT 1")
                break
            except subprocess.CalledProcessError:
                time.sleep(2)
        else:
            raise SystemExit("旧数据库未就绪，已保留原数据。")
        if running:
            docker("stop", app)

        def decode(v):
            return bytes.fromhex(v).decode()

        tables = set(query("SHOW TABLES"))
        if tables and not {"records", "totals", "journal"}.issubset(tables):
            raise SystemExit("旧表结构不完整，已停止迁移。")
        records, totals, logs = {}, {}, []
        if tables:
            for line in query("SELECT HEX(k),HEX(v) FROM records"):
                k, v = line.split("\t")
                records[decode(k)] = json.loads(decode(v))
            for line in query("SELECT d,received,sent,hits FROM totals"):
                d, *nums = line.split("\t")
                totals[d] = list(map(int, nums))
            for line in query(
                "SELECT id,stamp,HEX(kind),HEX(detail) FROM journal ORDER BY id"
            ):
                i, stamp, kind, detail = line.split("\t")
                logs.append(
                    {
                        "id": int(i),
                        "time": int(stamp),
                        "kind": decode(kind),
                        "text": decode(detail),
                    }
                )
        tmp = DATA / "legacy.tmp"
        tmp.write_text(
            json.dumps(
                {"records": records, "totals": totals, "logs": logs}, ensure_ascii=False
            )
        )
        if os.getuid() == 0:
            os.chown(tmp, 10001, 10001)
        tmp.replace(DATA / "legacy.json")
        print("旧配置与日志已导出，保留原数据卷。")
    except BaseException:
        if running:
            docker("start", app)
        raise
    finally:
        if started:
            docker("stop", cid)


def retire():
    if not (DATA / ".imported").exists() or not (DATA / "identity.json").exists():
        return
    for name in ("mysql", "redis"):
        cid = service(name)
        if cid:
            if is_running(cid):
                docker("stop", cid)
            docker("rm", cid)
    for network in ("mythbot_private", "mythbot_edge"):
        label = docker(
            "network",
            "inspect",
            "-f",
            '{{ index .Labels "com.docker.compose.project" }}',
            network,
            check=False,
        )
        if label == "mythbot":
            docker("network", "rm", network, check=False)


def cleanup(images):
    for path in Path.cwd().glob(".env.mythbot.??????"):
        if path.is_file() and not path.is_symlink():
            path.unlink()
    for path in Path("backups").glob("myth-*.tmp"):
        if path.is_file() and not path.is_symlink():
            path.unlink()
    if (DATA / "ready").exists():
        retire()
    if images:
        for image in ("mysql:8.4", "redis:7.4-alpine"):
            ident = docker("image", "inspect", "-f", "{{.Id}}", image, check=False)
            if not ident:
                continue
            if docker("ps", "-aq", "--filter", "ancestor=" + ident):
                print("保留容器正在引用的镜像", image)
                continue
            print(docker("image", "rm", image))
    print("清理完成。保留宝塔服务、配置、备份、数据卷和 Docker 共享缓存。")


if __name__ == "__main__":
    os.umask(0o077)
    os.chdir(Path(__file__).resolve().parent)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("redis", "migrate", "retire", "cleanup"))
    parser.add_argument("--images", action="store_true")
    args = parser.parse_args()
    if args.action == "redis":
        probe_redis(int(os.environ.get("REDIS_PORT", "6379")))
    elif args.action == "migrate":
        migrate()
    elif args.action == "retire":
        retire()
    else:
        cleanup(args.images)
