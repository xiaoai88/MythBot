import asyncio
import hashlib
import io
import json
import secrets
import time
import zipfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .runner import SPOOL
from .store import encode


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    name: str = Field(min_length=1, max_length=48)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$", max_length=24)
    author: str = Field(max_length=60)
    description: str = Field(max_length=180)
    events: list[str] = Field(max_length=32)
    permissions: list[
        Literal["log", "reply", "media", "storage", "recall", "mute", "manage", "flag"]
    ] = Field(max_length=8)
    config: dict = {}
    interval: int = Field(default=0, ge=0, le=86400)


def parse(manifest, source):
    p = Manifest.model_validate_json(manifest).model_dump()
    if len(encode(p["config"]).encode()) > 32768:
        raise ValueError("插件默认配置超过 32 KiB")
    if 0 < p["interval"] < 60:
        raise ValueError("定时间隔至少 60 秒")
    p.update(
        source=source,
        enabled=False,
        grants=[],
        digest=hashlib.sha256(manifest + source.encode()).hexdigest(),
    )
    return p


def unpack(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if (
            sorted(z.namelist()) != ["manifest.json", "plugin.py"]
            or sum(i.file_size for i in z.infolist()) > 131072
        ):
            raise ValueError(
                "根目录仅允许 manifest.json 和 plugin.py，合计不超过 128 KiB"
            )
        return parse(z.read("manifest.json"), z.read("plugin.py").decode("utf-8-sig"))


def seed(db):
    for folder in (Path("plugins") / pid for pid in ("guard", "hello", "moderator")):
        if not (folder / "manifest.json").is_file():
            continue
        p = parse(
            (folder / "manifest.json").read_bytes(), (folder / "plugin.py").read_text()
        )
        key = "plugin:" + p["id"]
        if not db.get(key) and not db.get("removed:" + p["id"]):
            p.update(enabled=True, grants=p["permissions"])
            db.put(key, p)


async def invoke(p, event, storage, validate=False):
    job = SPOOL / secrets.token_hex(16)
    tmp = job.with_suffix(".write")
    dest = job.with_suffix(".job")
    out = job.with_suffix(".out")
    tmp.write_text(
        encode(
            {
                "stamp": time.time(),
                "source": p["source"],
                "event": event,
                "config": p["config"],
                "storage": storage,
                "validate": validate,
            }
        )
    )
    tmp.replace(dest)
    try:
        async with asyncio.timeout(8):
            while not out.exists():
                await asyncio.sleep(0.025)
            result = json.loads(out.read_text())
            if "error" in result:
                raise ValueError(str(result["error"])[:200])
            if (
                not isinstance(result.get("actions"), list)
                or len(result["actions"]) > 8
                or not isinstance(result.get("storage"), dict)
                or len(encode(result["storage"]).encode()) > 65536
            ):
                raise ValueError("动作或数据超限")
            return result
    except TimeoutError:
        raise ValueError("执行器无响应")
    finally:
        dest.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
