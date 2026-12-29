"""One ASGI process owns the ordered event consumer and mutations."""

import hashlib
import hmac
import json
import os
import secrets
import time
from base64 import urlsafe_b64encode
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pymysql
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


class Store:
    def __init__(self):
        self.conn = pymysql.connect(
            host=os.environ["DB_HOST"],
            user="myth",
            password=os.environ["DB_PASSWORD"],
            database="myth",
            port=int(os.getenv("DB_PORT", "3306")),
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=4,
            read_timeout=5,
            write_timeout=5,
        )
        self.cache = redis.Redis.from_url(
            os.environ["REDIS_URL"],
            decode_responses=True,
            socket_timeout=2,
            socket_connect_timeout=2,
        )
        self.cache.ping()
        self.box = Fernet(urlsafe_b64encode(bytes.fromhex(os.environ["MASTER_KEY"])))
        suffix = " CHARACTER SET utf8mb4 COLLATE utf8mb4_bin"
        pk = "BIGINT AUTO_INCREMENT PRIMARY KEY"
        self.sql(
            "CREATE TABLE IF NOT EXISTS records (k VARCHAR(500) PRIMARY KEY, v LONGTEXT NOT NULL)"
            + suffix
        )
        self.sql(
            f"CREATE TABLE IF NOT EXISTS journal (id {pk}, stamp BIGINT, kind VARCHAR(32), detail TEXT)"
            + suffix
        )
        self.sql(
            f"CREATE TABLE IF NOT EXISTS inbox (id {pk}, fingerprint VARCHAR(64) UNIQUE, app VARCHAR(40), body LONGTEXT, stamp BIGINT, pending SMALLINT DEFAULT 1)"
            + suffix
        )
        if not self.sql("SHOW INDEX FROM inbox WHERE Key_name='pending_id'"):
            self.sql("CREATE INDEX pending_id ON inbox(pending,id)")
        self.sql(
            "CREATE TABLE IF NOT EXISTS totals (d VARCHAR(16) PRIMARY KEY, received BIGINT DEFAULT 0, sent BIGINT DEFAULT 0, hits BIGINT DEFAULT 0)"
            + suffix
        )

    def sql(self, s, params=()):
        self.conn.ping(reconnect=True)
        s = s.replace("?", "%s")
        with closing(self.conn.cursor()) as c:
            c.execute(s, params)
            return list(c.fetchall()) if c.description else c.rowcount

    def get(self, k, default=None):
        rows = self.sql("SELECT v FROM records WHERE k=?", (k,))
        return json.loads(rows[0][0]) if rows else default

    def items(self, prefix):
        return {
            k[len(prefix) :]: json.loads(v)
            for k, v in self.sql(
                "SELECT k,v FROM records WHERE k LIKE ? ORDER BY k", (prefix + "%",)
            )
        }

    def put(self, k, v):
        self.sql("REPLACE INTO records (k,v) VALUES (?,?)", (k, encode(v)))

    def delete(self, k):
        self.sql("DELETE FROM records WHERE k=?", (k,))

    def log(self, kind, msg):
        self.sql(
            "INSERT INTO journal(stamp,kind,detail) VALUES(?,?,?)",
            (int(time.time()), kind, str(msg)[:1200]),
        )

    def logs(self, kind="", before=0):
        return [
            dict(zip(("id", "time", "kind", "text"), r))
            for r in self.sql(
                "SELECT id,stamp,kind,detail FROM journal WHERE id<?"
                + (" AND kind=?" if kind else "")
                + " ORDER BY id DESC LIMIT 100",
                (before or 2**62, kind) if kind else (before or 2**62,),
            )
        ]

    def count(self, col):
        if col not in ("received", "sent", "hits"):
            raise ValueError
        self.sql(
            "INSERT IGNORE" + " INTO totals (d) VALUES (?)",
            (day(),),
        )
        self.sql(f"UPDATE totals SET {col}={col}+1 WHERE d=?", (day(),))

    def stats(self):
        rows = {
            r[0]: r[1:] for r in self.sql("SELECT * FROM totals WHERE d>=?", (day(6),))
        }
        return [[day(i), *rows.get(day(i), (0, 0, 0))] for i in reversed(range(7))]

    def enqueue(self, app, packet):
        data = packet.get("d") or {}
        key = packet.get("id") or encode(packet)
        if packet.get("t") in (
            "GROUP_AT_MESSAGE_CREATE",
            "GROUP_MESSAGE_CREATE",
            "C2C_MESSAGE_CREATE",
        ) and data.get("id"):
            key = str(data.get("group_openid", "")) + ":" + str(data["id"])
        ident = hashlib.sha256((app + ":" + str(key)).encode()).hexdigest()
        self.sql(
            "INSERT IGNORE" + " INTO inbox(fingerprint,app,body,stamp) VALUES(?,?,?,?)",
            (ident, app, self.seal(encode(packet)), int(time.time())),
        )

    def seal(self, s):
        return self.box.encrypt(s.encode()).decode()

    def open(self, s):
        return self.box.decrypt(s.encode()).decode()

    def cleanup(self):
        now = int(time.time())
        self.sql("DELETE FROM inbox WHERE stamp<? AND body IS NULL", (now - 86400,))
        self.sql("DELETE FROM journal WHERE stamp<?", (now - 30 * 86400,))

    def close(self):
        self.cache.close()
        self.conn.close()
