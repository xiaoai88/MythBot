def handle(ctx):
    if ctx.command == "你好":
        ctx.reply(ctx.config["greeting"])
    elif ctx.command == "帮助":
        ctx.reply("/你好　测试连接\n/身份　查看当前标识\n/帮助　查看指令")
    elif ctx.command == "身份":
        ctx.reply(
            "成员 OpenID："
            + ctx.event["user"]
            + "\n群 OpenID："
            + (ctx.event["group"] or "私聊")
        )
