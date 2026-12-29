import re
import unicodedata
from urllib.parse import urlsplit


def clean(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def handle(ctx):
    e = ctx.event
    rules = e["policy"]
    raw = ctx.text + "\n" + e["ocr"]
    text = clean(raw)
    for a, b in ctx.config.get("aliases", {}).items():
        text = text.replace(clean(a), clean(b))
    for key in rules["words"]:
        if clean(key) and clean(key) in text:
            ctx.flag("关键词 " + key)
            return
    if e["pattern"]:
        ctx.flag("正则匹配")
    elif e["qr"] and rules["qr"]:
        ctx.flag("图片含二维码")
    elif e["ai"]:
        ctx.flag("语义识别")
    elif e["repeat"]:
        ctx.flag("重复刷屏")
    elif rules["links"]:
        for value in re.findall(
            r"(?i)(?:https?://|www\.)[^\s<>]+|(?:[a-z0-9-]+\.)+(?:com|net|cn|org|cc|top|xyz|vip|io|me)\b",
            unicodedata.normalize("NFKC", raw),
        ):
            try:
                host = (
                    urlsplit(value if "://" in value else "https://" + value).hostname
                    or ""
                ).lower()
            except ValueError:
                host = ""
            if not any(
                host == d or host.endswith("." + d) for d in rules["domains"] if d
            ):
                ctx.flag("外部链接 " + host)
                break
