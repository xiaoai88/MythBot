import asyncio
import json
import random
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
import websockets
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def signing(secret):
    return Ed25519PrivateKey.from_private_bytes((secret.encode() * 32)[:32])


class QQError(Exception):
    pass


def checked(r):
    try:
        v = r.json() if r.content else {}
    except ValueError:
        raise QQError(f"QQ HTTP {r.status_code} 响应无效")
    if not r.is_success or v.get("code") not in (None, 0, "0"):
        code = v.get("code", r.status_code)
        raise QQError(
            f"QQ {code} "
            + (
                "此接口需要平台白名单"
                if str(code) == "11253"
                else str(v.get("message", "请求失败"))[:160]
            )
        )
    if v.get("fail_openids") or v.get("remove_members_result", "success") != "success":
        raise QQError("QQ 未完成对目标成员的操作")
    return v


def part(s):
    if not s or len(s) > 512 or s in (".", ".."):
        raise QQError("无效的 OpenID 或消息 ID")
    return quote(s, safe="")


class QQ:
    def __init__(self, db):
        self.db = db
        self.http = httpx.AsyncClient(timeout=12, trust_env=False)
        self.tokens = {}
        self.tasks = {}
        self.state = {}
        self.locks = {}

    def bot(self, app):
        b = self.db.get("bot:" + app)
        if not b or not b["enabled"]:
            raise QQError("机器人未启用")
        return b

    async def token(self, app):
        async with self.locks.setdefault(app, asyncio.Lock()):
            b = self.bot(app)
            t, expire = self.tokens.get(app, ("", 0))
            if expire > time.time() + 60:
                return t
            r = checked(
                await self.http.post(
                    "https://bots.qq.com/app/getAppAccessToken",
                    json={"appId": app, "clientSecret": self.db.open(b["secret"])},
                )
            )
            if not r.get("access_token"):
                raise QQError("QQ 未返回令牌")
            self.tokens[app] = (r["access_token"], time.time() + int(r["expires_in"]))
            return r["access_token"]

    async def request(self, app, method, path, body=None, params=None):
        for attempt in range(2):
            token = await self.token(app)
            host = (
                "sandbox.api.sgroup.qq.com"
                if self.bot(app)["sandbox"]
                else "api.sgroup.qq.com"
            )
            r = await self.http.request(
                method,
                "https://" + host + path,
                json=body,
                params=params,
                headers={"Authorization": "QQBot " + token, "X-Union-Appid": app},
            )
            if r.status_code == 401 and not attempt:
                self.tokens.pop(app, None)
                continue
            return checked(r)

    async def group(
        self, app, g, action, target="", seconds=600, request_id="", cursor=""
    ):
        base = "/v2/groups/" + part(g) + "/"
        if action in (
            "info",
            "bot_state",
            "members",
            "member_blacklist",
            "join_request_list",
            "restrict_chat_setting",
        ):
            return await self.request(
                app, "GET", base + action, params={"cursor": cursor} if cursor else None
            )
        uid = part(target)
        if action == "recall":
            return await self.request(app, "DELETE", base + "messages/" + uid)
        if action in ("mute", "unmute", "extend"):
            row = {
                "member_openid": target,
                "op": {"mute": "add", "unmute": "del", "extend": "update"}[action],
            }
            if action != "unmute":
                if not 1 <= seconds <= 2592000:
                    raise QQError("禁言范围为 1 至 2592000 秒")
                row["mute_expire_at"] = (
                    (datetime.now(UTC) + timedelta(seconds=seconds))
                    .isoformat(timespec="seconds")
                    .replace("+00:00", "Z")
                )
            path, body = "restrict_chat_setting", {"members": [row]}
        elif action in ("approve", "decline"):
            path, body = "approval_join_request/" + uid, {"op": action}
            if request_id:
                body["join_request_id"] = request_id
        elif action == "kick":
            path, body = "batch_remove_members", {"member_openids": [target]}
        elif action in ("block", "unblock"):
            path, body = (
                "member_blacklist",
                {
                    "op": "add" if action == "block" else "del",
                    "member_openids": [target],
                },
            )
        else:
            raise QQError("不支持的操作")
        return await self.request(app, "POST", base + path, body)

    async def reply(self, e, msg, seq):
        scope = "groups" if e["group"] else "users"
        path = "/v2/" + scope + "/" + part(e["group"] or e["user"]) + "/"
        body = {"msg_seq": seq, "msg_id": e["id"], "msg_type": 0}
        if not e["id"] or e["type"] not in (
            "GROUP_AT_MESSAGE_CREATE",
            "GROUP_MESSAGE_CREATE",
            "C2C_MESSAGE_CREATE",
        ):
            raise QQError("仅可回复消息事件")
        if isinstance(msg, str) and msg.strip():
            body["content"] = msg[:2000]
        elif isinstance(msg, dict) and msg.get("markdown"):
            body.update(msg_type=2, markdown=msg["markdown"])
            if msg.get("keyboard"):
                body["keyboard"] = msg["keyboard"]
        elif (
            isinstance(msg, dict)
            and msg.get("file_type") in (1, 2, 3, 4)
            and str(msg.get("url")).startswith("https://")
        ):
            f = await self.request(
                e["app"],
                "POST",
                path + "files",
                {
                    "file_type": msg["file_type"],
                    "url": msg["url"],
                    "srv_send_msg": False,
                },
            )
            body.update(msg_type=7, media={"file_info": f["file_info"]})
        else:
            raise QQError("回复格式错误")
        await self.request(e["app"], "POST", path + "messages", body)
        self.db.count("sent")

    def restart(self, app):
        if t := self.tasks.pop(app, None):
            t.cancel()
        self.tokens.pop(app, None)
        b = self.db.get("bot:" + app)
        self.state[app] = "已停用"
        if b and b["enabled"]:
            self.state[app] = "等待回调" if b["mode"] == "webhook" else "连接中"
            if b["mode"] == "ws":
                self.tasks[app] = asyncio.create_task(self.gateway(app))

    async def gateway(self, app):
        delay = 2
        while True:
            try:
                url = (await self.request(app, "GET", "/gateway"))["url"]
                if not url.startswith("wss://"):
                    raise QQError("网关地址异常")
                async with websockets.connect(
                    url, open_timeout=12, max_size=2**20
                ) as ws:
                    hello = json.loads(await asyncio.wait_for(ws.recv(), 15))
                    interval = hello["d"]["heartbeat_interval"] / 1000
                    seq = None
                    await ws.send(
                        json.dumps(
                            {
                                "op": 2,
                                "d": {
                                    "token": "QQBot " + await self.token(app),
                                    "intents": self.bot(app)["intents"],
                                    "shard": [0, 1],
                                    "properties": {
                                        "$os": "linux",
                                        "$browser": "mythbot",
                                        "$device": "mythbot",
                                    },
                                },
                            }
                        )
                    )
                    due = time.monotonic() + interval
                    ack = True
                    while True:
                        if time.monotonic() >= due:
                            if not ack:
                                raise QQError("心跳超时")
                            await ws.send(json.dumps({"op": 1, "d": seq}))
                            due = time.monotonic() + interval
                            ack = False
                        try:
                            p = json.loads(
                                await asyncio.wait_for(
                                    ws.recv(), max(0.01, due - time.monotonic())
                                )
                            )
                        except TimeoutError:
                            continue
                        if p["op"] == 11:
                            ack = True
                        elif p["op"] in (7, 9):
                            raise QQError("网关要求重新鉴权")
                        elif p["op"] == 0:
                            seq = p.get("s", seq)
                            if p["t"] == "READY":
                                self.state[app] = "在线"
                                self.db.log("连接", app + " 网关已连接")
                                delay = 2
                            else:
                                self.db.enqueue(app, p)
            except Exception as ex:  # noqa: BLE001 - reconnect on transport and protocol failures
                self.state[app] = "重连中"
                self.db.log(
                    "异常",
                    app
                    + " "
                    + (str(ex) if isinstance(ex, QQError) else type(ex).__name__),
                )
                await asyncio.sleep(delay + random.random())
                delay = min(90, delay * 2)

    async def close(self):
        for t in self.tasks.values():
            t.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        await self.http.aclose()
