def handle(ctx):
    if ctx.event["role"] not in {"owner", "super", "admin"} or not ctx.text.startswith(
        "/"
    ):
        return
    mapping = {"禁言": "mute", "解禁": "unmute", "撤回": "recall"}
    if ctx.command == "群管":
        ctx.reply("/禁言 成员OpenID 秒数\n/解禁 成员OpenID\n/撤回 消息ID")
    elif ctx.command in mapping and ctx.args:
        seconds = (
            ctx.args[1] if len(ctx.args) > 1 else str(ctx.config.get("seconds", 600))
        )
        if (
            not seconds.isdecimal()
            or len(seconds) > 7
            or not 1 <= int(seconds) <= 2592000
        ):
            ctx.reply("请输入 1 至 2592000 秒。")
            return
        ctx.manage(mapping[ctx.command], ctx.args[0], int(seconds))
        ctx.reply("已执行" + ctx.command)
