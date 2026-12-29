"""Single-process, crash-safe file persistence. Redis holds only ephemeral keys."""

import fcntl
import hashlib
import hmac
import json
import os
import secrets
import tarfile
import time
from base64 import b64decode, urlsafe_b64encode
from collections import deque
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import redis
from cryptography.fernet import Fernet


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def day(ago=0):
    return (
        (datetime.now(timezone(timedelta(hours=8))) - timedelta(days=ago))
        .date()
        .isoformat()
    )


def password(text, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(
            text.encode(), salt=salt.encode(), n=32768, r=8, p=1, maxmem=67108864
        ).hex()
    )


def verify(text, digest):
    return hmac.compare_digest(password(text, digest.split(":")[0]), digest)


def atomic(path, value):
    payload = encode(value).encode()
    temp = path.with_suffix(".tmp")
    with temp.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reverse_lines(path):
    with path.open("rb") as stream:
        pos = stream.seek(0, 2)
        tail = b""
        while pos:
            n = min(pos, 65536)
            pos -= n
            stream.seek(pos)
            chunks = (stream.read(n) + tail).split(b"\n")
            tail = chunks[0]
            yield from reversed(chunks[1:])
        yield tail


class Store:
    def __init__(self):
        self.root = Path(os.environ.get("DATA_DIR", "/data"))
        self.root.mkdir(exist_ok=True)
        self.lock = (self.root / ".writer").open("a")
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for folder in ("state", "logs", "queue", "snapshots"):
            (self.root / folder).mkdir(exist_ok=True, mode=0o700)
        key = bytes.fromhex(os.environ["MASTER_KEY"])
        self.box = Fernet(urlsafe_b64encode(key))
        self.namespace = "mythbot:" + hashlib.sha256(key).hexdigest()[:20] + ":"
        self.cache = redis.Redis(
            host="127.0.0.1",
            port=int(os.getenv("REDIS_PORT", "6379")),
            password=b64decode(os.environ.get("REDIS_PASS_B64", ""), validate=True)
            or None,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=redis.retry.Retry(redis.backoff.NoBackoff(), 0),
        )
        self.cache.ping()
        marker = self.root / "identity.json"
        if marker.exists():
            if self.open(json.loads(marker.read_bytes())) != "MythBot":
                raise ValueError("本地数据与主密钥不匹配")
        else:
            atomic(marker, self.seal("MythBot"))
        self.import_legacy()
        for folder in ("state", "queue", "snapshots"):
            for stale in (self.root / folder).glob("*.tmp"):
                stale.unlink()
        (self.root / "totals.tmp").unlink(missing_ok=True)
        self.values = {}
        for f in (self.root / "state").glob("*.json"):
            k, v = json.loads(f.read_bytes())
            if self.file(k) != f:
                raise ValueError("无效的本地配置文件")
            self.values[k] = v
        for b in self.items("bot:").values():
            self.open(b["secret"])
        totals = self.root / "totals.json"
        self.totals = json.loads(totals.read_bytes()) if totals.exists() else {}
        self.dirty = False
        self.last_flush = time.monotonic()
        self.pending = deque(sorted((self.root / "queue").glob("*.json")))
        self.last_id = max(
            time.time_ns() // 1000, int(self.pending[-1].stem) if self.pending else 0
        )
        self.last_id = max(self.last_id, next(iter(self.logs()), {}).get("id", 0))
        if (self.root / "configured").exists() and "admin" not in self.values:
            raise RuntimeError("管理员数据缺失，请从备份恢复")

    def import_legacy(self):
        path = self.root / "legacy.json"
        marker = self.root / ".imported"
        if not path.exists():
            return
        if not marker.exists():
            data = json.loads(path.read_bytes())
            for k, value in data["records"].items():
                if k.startswith("bot:"):
                    self.open(value["secret"])
                atomic(self.file(k), [k, value])
            if "admin" in data["records"]:
                (self.root / "configured").touch()
            atomic(self.root / "totals.json", data["totals"])
            rows = {}
            for row in data["logs"]:
                d = (
                    datetime.fromtimestamp(row["time"], timezone(timedelta(hours=8)))
                    .date()
                    .isoformat()
                )
                rows.setdefault(d, []).append(encode(row) + "\n")
            for d, lines in rows.items():
                (self.root / "logs" / (d + ".jsonl")).write_text("".join(lines))
            atomic(marker, True)
        path.unlink()

    def cache_key(self, k):
        return self.namespace + k

    def next_id(self):
        self.last_id = max(self.last_id + 1, time.time_ns() // 1000)
        return self.last_id

    def file(self, k):
        return self.root / "state" / (hashlib.sha256(k.encode()).hexdigest() + ".json")

    def get(self, k, default=None):
        return deepcopy(self.values.get(k, default))

    def items(self, prefix):
        return {
            k[len(prefix) :]: self.get(k)
            for k in sorted(self.values)
            if k.startswith(prefix)
        }

    def put(self, k, v):
        if self.values.get(k) == v and k in self.values:
            return
        atomic(self.file(k), [k, v])
        self.values[k] = deepcopy(v)
        if k == "admin":
            (self.root / "configured").touch()

    def delete(self, k):
        self.file(k).unlink(missing_ok=True)
        self.values.pop(k, None)

    def delete_prefix(self, prefix):
        for k in list(self.values):
            if k.startswith(prefix):
                self.delete(k)

    def log(self, kind, msg):
        entry = {
            "id": self.next_id(),
            "time": int(time.time()),
            "kind": kind,
            "text": str(msg)[:1200],
        }
        with (self.root / "logs" / (day() + ".jsonl")).open("a", encoding="utf8") as f:
            f.write(encode(entry) + "\n")

    def logs(self, kind="", before=0):
        result = []
        for file in sorted((self.root / "logs").glob("*.jsonl"), reverse=True):
            for line in reverse_lines(file):
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except (UnicodeError, ValueError):
                    continue
                if (not before or row["id"] < before) and (
                    not kind or kind == row["kind"]
                ):
                    result.append(row)
                    if len(result) == 100:
                        return result
        return result

    def count(self, col):
        row = self.totals.setdefault(day(), [0, 0, 0])
        row[("received", "sent", "hits").index(col)] += 1
        self.dirty = True

    def flush(self, force=False):
        if self.dirty and (force or time.monotonic() - self.last_flush >= 3):
            atomic(self.root / "totals.json", self.totals)
            self.last_flush = time.monotonic()
            self.dirty = False

    def stats(self):
        return [
            [day(i), *self.totals.get(day(i), (0, 0, 0))] for i in reversed(range(7))
        ]

    def enqueue(self, app, packet):
        data = packet.get("d") or {}
        identity = packet.get("id") or encode(packet)
        if packet.get("t") in (
            "GROUP_AT_MESSAGE_CREATE",
            "GROUP_MESSAGE_CREATE",
            "C2C_MESSAGE_CREATE",
        ) and data.get("id"):
            identity = str(data.get("group_openid", "")) + ":" + str(data["id"])
        digest = hashlib.sha256((app + ":" + str(identity)).encode()).hexdigest()
        key = self.cache_key("seen:" + digest)
        if not self.cache.set(key, "1", nx=True, ex=86400):
            return
        path = self.root / "queue" / f"{self.next_id():020}.json"
        try:
            atomic(path, [app, self.seal(encode(packet)), int(time.time())])
        except OSError:
            self.cache.delete(key)
            raise
        self.pending.append(path)

    def claim(self):
        self.flush()
        if not self.pending:
            return None
        path = self.pending[0]
        record = json.loads(path.read_bytes())
        path.unlink()
        self.pending.popleft()
        return record

    def seal(self, s):
        return self.box.encrypt(s.encode()).decode()

    def open(self, s):
        return self.box.decrypt(s.encode()).decode()

    def cleanup(self):
        for file in (self.root / "logs").glob("*.jsonl"):
            if file.stem < day(29):
                file.unlink()
        dest = self.root / "snapshots" / (day() + ".tar.gz")
        if self.get("admin") and not dest.exists():
            self.flush(True)
            with tarfile.open(
                dest.with_suffix(".tmp"), "w:gz", compresslevel=2
            ) as archive:
                for name in (
                    "identity.json",
                    "configured",
                    ".imported",
                    "state",
                    "totals.json",
                ):
                    if (self.root / name).exists():
                        archive.add(self.root / name, arcname=name)
            dest.with_suffix(".tmp").replace(dest)
            for file in sorted(dest.parent.glob("*.tar.gz"))[:-7]:
                file.unlink()

    def close(self):
        try:
            self.flush(True)
        finally:
            self.cache.close()
            self.lock.close()
