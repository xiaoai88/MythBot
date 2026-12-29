"""Only run on an empty data directory with a disposable Redis and a running runner."""

import io
import json
import os
import secrets
import time
import zipfile

import httpx
from fastapi.testclient import TestClient

from myth import main
from myth.qq import signing


def zip_plugin(
    name="echo_test",
    src='def handle(ctx):\n ctx.log("script-ok")\n ctx.storage["ok"]=1',
):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr(
            "manifest.json",
            json.dumps(
                {
                    "id": name,
                    "version": "1.0.0",
                    "author": "test",
                    "description": "test plugin",
                    "name": "回声测试",
                    "events": ["GROUP_MESSAGE_CREATE"],
                    "permissions": ["storage", "log"],
                }
            ),
        )
        z.writestr("plugin.py", src)
    return raw.getvalue()


def wait(test):
    for _ in range(140):
        if test():
            return
        time.sleep(0.05)
    raise AssertionError("event timeout")


def exercise():
    secret = secrets.token_hex(16)
    key = signing(secret)
    aid = "12345678"
    calls = []

    def mock(req):
        calls.append(req)
        if req.url.host == "bots.qq.com":
            return httpx.Response(
                200, json={"access_token": "unit", "expires_in": "7200"}
            )
        if req.url.path.endswith("/members"):
            return httpx.Response(403, json={"code": 11253})
        if req.url.path.endswith("/files"):
            return httpx.Response(200, json={"file_info": "mock-media"})
        return httpx.Response(200, json={})

    with TestClient(main.app) as c:
        assert c.get("/api/status").json()["setup"], "Use a fresh test directory"
        assert c.get("/health").status_code == 200
        assert c.get("/api/config").status_code == 401
        assert c.post("/api/login", json={}).status_code == 403
        c.headers["X-Myth"] = "1"
        auth = {"name": "admin", "password": secrets.token_hex(12)}
        assert c.post("/api/login", json=auth).status_code == 403
        auth.update(token=os.environ["SETUP_TOKEN"])
        assert c.post("/api/login", json=auth).is_success
        assert c.post(
            "/api/bots",
            json={"name": "测试", "app": aid, "secret": secret, "mode": "webhook"},
        ).is_success
        assert secret not in c.get("/api/config").text
        main.qq.http = httpx.AsyncClient(transport=httpx.MockTransport(mock))
        assert c.post("/api/bots/" + aid + "/test").is_success

        def send(pkt, age=0):
            stamp = str(int(time.time()) - age)
            data = json.dumps(pkt).encode()
            sig = key.sign(stamp.encode() + data).hex()
            return c.post(
                "/qq/" + aid,
                content=data,
                headers={"x-signature-ed25519": sig, "x-signature-timestamp": stamp},
            )

        challenge = {"op": 13, "d": {"event_ts": "1123", "plain_token": "hello"}}
        assert send(challenge, 800).status_code == 401
        assert c.post("/qq/" + aid, json=challenge).status_code == 401
        key.public_key().verify(
            bytes.fromhex(send(challenge).json()["signature"]), b"1123hello"
        )

        def message(i, text, user="u"):
            return send(
                {
                    "op": 0,
                    "t": "GROUP_MESSAGE_CREATE",
                    "d": {
                        "group_openid": "G",
                        "id": str(i),
                        "content": text,
                        "author": {"member_openid": user},
                    },
                }
            )

        for _ in range(2):
            assert message(1, "/你好").is_success
        wait(lambda: c.get("/api/summary").json()["stats"][-1][2] == 1)
        assert len(calls) == 2 and calls[-1].url.path == "/v2/groups/G/messages"
        assert c.get("/api/summary").json()["stats"][-1][1] == 1
        group = "/api/groups/" + aid + "/G"
        assert message(2, "免 费 刷 单").is_success
        wait(lambda: c.get("/api/logs?kind=广告").json())
        assert len(calls) == 2
        assert c.post(
            group,
            json={
                "mode": "mute",
                "limit": 1,
                "words": ["加微信赚钱"],
                "allow": ["trusted"],
            },
        ).is_success
        message(3, "加薇信赚钱", "trusted")
        message(4, "加薇信赚钱")
        wait(lambda: len(calls) >= 4)
        assert calls[-2].method == "DELETE" and calls[-2].url.path.endswith(
            "/messages/4"
        )
        assert json.loads(calls[-1].content)["members"][0]["op"] == "add"
        assert len(c.get("/api/logs?kind=广告").json()) == 2
        assert c.post(group + "/action", json={"action": "members"}).status_code == 502
        assert c.post(
            group + "/action", json={"action": "unmute", "target": "u"}
        ).is_success
        assert json.loads(calls[-1].content)["members"][0]["op"] == "del"
        assert c.post(
            group + "/action",
            json={"action": "approve", "target": "u", "request_id": "id"},
        ).is_success
        assert json.loads(calls[-1].content) == {
            "op": "approve",
            "join_request_id": "id",
        }
        n = len(calls)
        assert c.post(group, json={"admins": ["op"]}).is_success
        message(6, "/禁言 target 90", "member")
        message(7, "/禁言 target 90", "op")
        wait(lambda: len(calls) >= n + 2)
        assert (
            len(calls) == n + 2
            and json.loads(calls[n].content)["members"][0]["member_openid"] == "target"
        )
        assert calls[-1].url.path.endswith("/G/messages")
        assert send(
            {
                "op": 0,
                "t": "C2C_MESSAGE_CREATE",
                "d": {
                    "id": "8",
                    "content": "/身份",
                    "author": {"user_openid": "alice"},
                },
            }
        ).is_success
        wait(lambda: len(calls) == n + 3)
        assert calls[-1].url.path == "/v2/users/alice/messages"
        assert c.post("/api/plugins", content=b"bad").status_code == 400
        assert (
            c.post("/api/plugins", content=zip_plugin(src="bad syntax")).status_code
            == 400
        )
        assert c.post("/api/plugins", content=zip_plugin()).is_success

        def plugin():
            return next(
                i
                for i in c.get("/api/config").json()["plugins"]
                if i["id"] == "echo_test"
            )

        p = plugin()
        assert not p["enabled"]
        ep = "/api/plugins/echo_test"
        p.update(enabled=True, grants=["manage"])
        assert c.post(ep, json=p).status_code == 400
        p.update(grants=["log", "storage"])
        assert c.post(ep, json=p).is_success
        message(5, "hello")
        wait(lambda: "script-ok" in c.get("/api/logs").text)
        assert c.post("/api/plugins", content=zip_plugin()).status_code == 409
        assert c.post(
            "/api/plugins", content=zip_plugin(), headers={"x-replace": p["digest"]}
        ).is_success
        assert not plugin()["enabled"]
        assert c.delete(ep).is_success
        assert c.post("/api/logout").is_success
        assert c.get("/api/summary").status_code == 401
        assert c.post("/api/login", json=auth).is_success
        print(
            "PASS initialization, authentication, signed callback, deduplication, replies, ads, allowlist, moderation, denied permissions, plugin lifecycle, re-login"
        )


if __name__ == "__main__":
    exercise()
