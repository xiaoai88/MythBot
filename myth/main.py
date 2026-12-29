import asyncio
import hmac
import json
import os
import re
import secrets
import time
import zipfile
from contextlib import asynccontextmanager
from typing import Literal

import httpx
import psutil
from cryptography.exceptions import InvalidSignature
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .engine import Engine, Policy, reason
from .plugins import SPOOL, invoke, seed, unpack
from .qq import QQ, QQError, signing
from .store import Store, encode, password, verify

VERSION = "0.2.0"


@asynccontextmanager
async def life(app):
    global db, qq, engine, started
    started = time.time()
    db = Store()
    seed(db)
    qq = QQ(db)
    engine = Engine(db, qq)
    for k in db.items("bot:"):
        qq.restart(k)
    task = asyncio.create_task(engine.loop())
    db.log("系统", "MythBot " + VERSION + " 已启动")
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await qq.close()
        db.close()


app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def secure(r: Request, call_next):
    if (
        r.method not in ("GET", "HEAD")
        and r.url.path.startswith("/api/")
        and r.headers.get("x-myth") != "1"
    ):
        return JSONResponse({"detail": "缺少请求标识"}, 403)
    if (
        not r.headers.get("content-length", "0").isdigit()
        or int(r.headers.get("content-length", "0")) > 1048576
        or r.headers.get("transfer-encoding")
    ):
        return JSONResponse({"detail": "请求体过大或缺少长度"}, 413)
    resp = await call_next(r)
    resp.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:",
        }
    )
    return resp


@app.exception_handler(RequestValidationError)
async def validation(r, ex):
    return JSONResponse(
        {"detail": "参数不正确，请检查 " + str(ex.errors()[0]["loc"][-1])}, 422
    )


@app.exception_handler(QQError)
@app.exception_handler(httpx.HTTPError)
async def failure(r, ex):
    db.log("异常", r.url.path + " " + reason(ex))
    return JSONResponse({"detail": reason(ex)}, 502)


async def require(r: Request):
    user = db.get("admin")
    if (
        not user
        or db.cache.get(db.cache_key("session:" + r.cookies.get("myth", "")))
        != user["epoch"]
    ):
        raise HTTPException(401, "请重新登录")
    return user


@app.get("/health")
async def health():
    if not (db.root / "identity.json").is_file():
        raise HTTPException(503, "数据目录不可用")
    db.cache.ping()
    if not ready():
        raise HTTPException(503, "插件执行器未就绪")
    return {"version": VERSION}


def ready():
    try:
        return time.time() - (SPOOL / "alive").stat().st_mtime < 15
    except OSError:
        return False


@app.get("/api/status")
async def status(r: Request):
    try:
        user = (await require(r))["name"]
    except HTTPException:
        user = ""
    return {"version": VERSION, "setup": not db.get("admin"), "user": user}


class Login(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=10, max_length=128)
    token: str = Field(default="", max_length=128)
    old: str = Field(default="", max_length=128)


@app.post("/api/login")
async def login(body: Login, r: Request, response: Response):
    key = db.cache_key("login:" + r.client.host)
    n = db.cache.incr(key)
    if n == 1:
        db.cache.expire(key, 300)
    if n > 12:
        raise HTTPException(429, "尝试过多，请稍后再试")
    user = db.get("admin")
    if not user:
        if not body.token or not hmac.compare_digest(
            body.token.encode(), os.environ["SETUP_TOKEN"].encode()
        ):
            raise HTTPException(403, "安装码错误")
        user = {
            "name": body.name,
            "hash": password(body.password),
            "epoch": secrets.token_hex(),
        }
        db.put("admin", user)
        db.log("系统", "管理员初始化完成")
        db.cleanup()
    elif not verify(body.password, user["hash"]) or body.name != user["name"]:
        raise HTTPException(403, "账号或密码错误")
    db.cache.delete(key)
    session = secrets.token_hex(32)
    db.cache.setex(db.cache_key("session:" + session), 43200, user["epoch"])
    response.set_cookie(
        "myth",
        session,
        httponly=True,
        secure=r.url.scheme == "https" or os.getenv("SECURE_COOKIE") == "1",
        samesite="strict",
        max_age=43200,
    )
    db.log("系统", "管理员已登录")
    return {"user": user["name"]}


api = APIRouter(prefix="/api", dependencies=[Depends(require)])


@api.post("/logout")
async def logout(r: Request, response: Response):
    db.cache.delete(db.cache_key("session:" + r.cookies["myth"]))
    response.delete_cookie("myth")
    return {}


@api.post("/account")
async def account(body: Login):
    if not verify(body.old, db.get("admin")["hash"]):
        raise HTTPException(403, "原密码错误")
    db.put(
        "admin",
        {
            "name": body.name,
            "hash": password(body.password),
            "epoch": secrets.token_hex(),
        },
    )
    db.log("系统", "登录凭据已更改")
    return {}


@api.get("/summary")
async def summary():
    return {
        "stats": db.stats(),
        "states": qq.state,
        "runner": ready(),
        "uptime": int(time.time() - started),
        "memory": round(psutil.Process().memory_info().rss / 2**20),
        "queue": len(db.pending),
        "logs": db.logs()[:8],
    }


@api.get("/config")
async def config():
    return {
        "bots": [{**v, "secret": ""} for v in db.items("bot:").values()],
        "groups": db.items("group:"),
        "plugins": [
            {k: v for k, v in p.items() if k != "source"}
            for p in db.items("plugin:").values()
        ],
        "defaults": Policy().model_dump(),
        "ai": all(os.getenv(k) for k in ("AI_KEY", "AI_URL", "AI_MODEL")),
    }


@api.get("/logs")
async def logs(kind: str = "", before: int = 0):
    return db.logs(kind, before)


class Bot(BaseModel):
    app: str = Field(pattern=r"^\d{4,32}$")
    name: str = Field(min_length=1, max_length=48)
    secret: str = Field(default="", max_length=256)
    sandbox: bool = False
    enabled: bool = True
    mode: Literal["ws", "webhook"] = "webhook"
    intents: int = Field(default=33554432, ge=1, le=2147483647)
    owners: list[str] = []
    supers: list[str] = []


@api.post("/bots")
async def save_bot(b: Bot):
    k = "bot:" + b.app
    old = db.get(k, {})
    if b.secret:
        b.secret = db.seal(b.secret.strip()) if b.secret.strip() else ""
    else:
        b.secret = old.get("secret", "")
    if not b.secret:
        raise HTTPException(400, "请填写 AppSecret")
    db.put(k, b.model_dump())
    qq.restart(b.app)
    db.log("配置", b.app + " 机器人设置已保存")
    return {}


@api.post("/bots/{aid}/test")
async def test_bot(aid: str):
    qq.tokens.pop(aid, None)
    await qq.token(aid)
    return {"message": "令牌验证成功，群管权限请在目标群查询"}


@api.delete("/bots/{aid}")
async def delete_bot(aid: str):
    db.delete("bot:" + aid)
    qq.restart(aid)
    qq.state.pop(aid, None)
    db.log("配置", aid + " 已移除，保留群配置")
    return {}


def group_key(aid, g):
    if not db.get("bot:" + aid) or not re.fullmatch(r"[A-Za-z0-9_=-]{1,128}", g):
        raise HTTPException(400, "AppID 或群 OpenID 无效")
    return "group:" + aid + ":" + g


@api.post("/groups/{aid}/{g}")
async def save_group(aid: str, g: str, p: Policy):
    if p.ai and not all(os.getenv(k) for k in ("AI_KEY", "AI_URL", "AI_MODEL")):
        raise HTTPException(400, "请先配置语义服务")
    p.domains = [v.lower().strip(".") for v in p.domains if v.strip(".")]
    db.put(group_key(aid, g), p.model_dump())
    db.log("配置", aid + "/" + g + " 群策略已保存")
    return {}


class Operation(BaseModel):
    action: str
    target: str = ""
    seconds: int = 600
    request_id: str = ""
    cursor: str = ""


@api.post("/groups/{aid}/{g}/action")
async def operation(aid: str, g: str, b: Operation):
    group_key(aid, g)
    db.log("群管", f"请求 {aid}/{g} {b.action} {b.target}")
    result = await qq.group(aid, g, **b.model_dump())
    db.log("群管", f"完成 {aid}/{g} {b.action}")
    return result or {"message": "QQ 已接受操作"}


@api.post("/plugins")
async def upload(r: Request):
    try:
        p = unpack(await r.body())
        if "flag" in p["permissions"] and p["id"] != "guard":
            raise ValueError("仅限广告巡查")
        if p["id"] == "guard":
            from pathlib import Path

            if p["source"] != Path("plugins/guard/plugin.py").read_text():
                raise ValueError("保留插件 ID")
        await invoke(p, {}, {}, True)
    except (
        zipfile.BadZipFile,
        ValueError,
        OSError,
        RuntimeError,
        TypeError,
        RecursionError,
    ) as ex:
        raise HTTPException(400, "插件检查失败 · " + reason(ex))
    key = "plugin:" + p["id"]
    old = db.get(key)
    if r.headers.get("x-replace") and not old:
        raise HTTPException(409, "更新包的插件 ID 不匹配")
    if old and r.headers.get("x-replace") != old["digest"]:
        raise HTTPException(409, "同名插件已存在，请在对应插件中选择更新")
    if old:
        p["config"].update(old["config"])
        if len(encode(p["config"]).encode()) > 32768:
            raise HTTPException(400, "合并后的配置超过 32 KiB")
    db.put(key, p)
    db.delete("removed:" + p["id"])
    db.log("插件", p["id"] + " 已安装，等待授权")
    return {"id": p["id"]}


class Settings(BaseModel):
    grants: list[str]
    config: dict
    enabled: bool
    digest: str


@api.post("/plugins/{pid}")
async def settings(pid: str, v: Settings):
    k = "plugin:" + pid
    p = db.get(k)
    if not p or p["digest"] != v.digest:
        raise HTTPException(409, "插件已变化，请刷新")
    if set(v.grants) - set(p["permissions"]) or len(encode(v.config).encode()) > 32768:
        raise HTTPException(400, "权限或配置无效")
    p.update(v.model_dump())
    db.put(k, p)
    db.log("插件", pid + " 已更新 · " + ("启用" if v.enabled else "停用"))
    return {}


@api.delete("/plugins/{pid}")
async def uninstall(pid: str):
    if not re.fullmatch("[a-z][a-z0-9_]{1,39}", pid):
        raise HTTPException(400)
    db.put("removed:" + pid, True)
    db.delete("plugin:" + pid)
    db.delete_prefix("data:" + pid + ":")
    db.log("插件", pid + " 已卸载")
    return {}


@app.post("/qq/{aid}")
async def webhook(aid: str, r: Request):
    b = db.get("bot:" + aid)
    if not b or not b["enabled"] or b["mode"] != "webhook":
        raise HTTPException(404)
    raw = await r.body()
    key = signing(db.open(b["secret"]))
    try:
        stamp = r.headers["x-signature-timestamp"]
        if abs(time.time() - int(stamp)) > 300:
            raise ValueError()
        key.public_key().verify(
            bytes.fromhex(r.headers["x-signature-ed25519"]), stamp.encode() + raw
        )
        pkt = json.loads(raw)
        if pkt["op"] == 13:
            d = pkt["d"]
            return {
                "plain_token": d["plain_token"],
                "signature": key.sign(
                    (str(d["event_ts"]) + d["plain_token"]).encode()
                ).hex(),
            }
    except (
        InvalidSignature,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ):
        raise HTTPException(401, "签名或时间戳错误")
    if pkt["op"] == 0:
        db.enqueue(aid, pkt)
        qq.state[aid] = "已收回调"
    return {"op": 12, "d": 0}


app.include_router(api)
app.mount("/", StaticFiles(directory="web/dist", html=True, check_dir=False))
