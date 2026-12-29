# 神话机器人框架 MythBot

v0.2.0 · 酷猫爱玩机 · QQ 群聊与单聊 · [搭建说明](INSTALL.md)

## 快速验证

接入后发送 `/你好`、`/帮助`、`/身份`。最后一条会在当前会话显示发送者 OpenID 和群 OpenID。后台“事件日志”也能查看标识。配置请使用当前机器人、当前场景实际收到的 OpenID，普通 QQ 号和群号不能替代。

[QQ 开放平台](https://q.qq.com/) 决定每个 AppID 能收到哪些事件及可执行哪些操作。令牌验证只确认凭据。后台“群管理 → 群管操作”直接请求目标群的接口，返回平台结果。成员列表、机器人群状态、移出成员、黑名单等接口可能仅向获准应用开放。收到 11253 时检查平台授权。只有收到非 @ 消息的群才能覆盖全群巡查。

## 运行结构

- `app` 运行 CPython 3.12、FastAPI、Vue 3 与 TypeScript 编译的管理台。每个 AppID 独立选择 Webhook 或 WebSocket。网关默认事件位值 33554432，按平台批准的事件位组合调整。断开后重新鉴权，最长约 90 秒退避，离线期间不能保证补发。
- `data/` 保存在宿主机。配置与插件按键分文件存入 `state/`，使用临时文件同步落盘再原子替换。队列在 `queue/`，日志按日写入 `logs/`，计数合并写入 `totals.json`。异常断电可能损失最近数秒的计数。机器人密钥和排队消息使用 MASTER_KEY 加密。主密钥丢失后无法解密，切勿重新生成。管理员密码使用 scrypt 加盐保存。Web 管理员只有一个账号，修改凭据会使现有会话失效。
- 应用使用 Linux 主机网络访问宝塔 Redis，限本机 127.0.0.1，默认 6379。仅读写 DB 0 内本实例独立的 mythbot 前缀，保存登录会话、限次、去重及违规计数，不清库。缓存过期或被淘汰会重置相应临时状态。密码通过隐藏输入读取，在 .env 中做 Base64 编码，需按明文密钥保护。
- `runner` 通过专用卷接收任务，无外网，不挂载本地数据目录、Docker 套接字和主服务环境。每次调用以独立低权限 Python 进程执行。隔离不能保证任意第三方代码安全，请审核源码。不要在插件配置、日志、测试或仓库中存放秘密。
- 单实例顺序消费，勿增加 Uvicorn workers 或横向复制 app。回调先验签并写入队列，再返回 ACK。相同机器人、群和消息 ID 在 24 小时内去重，等候超过 240 秒的事件放弃。执行前认领，进程中断时可能丢失该次动作，防止重复处罚。日志保留 30 天，按北京时间统计。慢插件、图片扫描和外部模型可能延长队列等待。

## 本地备份与旧版升级

首次创建管理员后自动快照，以后每小时检查，按北京时间每天保存一份，保留最近 7 份。快照包含配置、插件、插件存储和统计。手动备份短暂停顿主服务，并包含日志，两种方式均不包含 .env、待执行消息或 Redis 临时状态。请将备份和原 .env 分开存放，数据文件及备份不得放在网站公开目录。

恢复时停止 app，另存整个 data 目录，将可信压缩包解压到新的 data 目录，保持原始所有者、权限和原 .env，执行 `bash install.sh`。部署用户需与原实例一致。单进程持有写锁，重复启动会失败。

旧版只有 .env 时自动保留端口和密钥。存在旧卷时从项目专属容器只读导出配置、插件、统计和日志。导入完成且新版启动正常后移除项目旧 MySQL、Redis 容器，保留原卷和 backups/legacy.env。旧队列和缓存不迁移。找不到旧容器或卷不匹配时停止，避免覆盖数据。已有正常业务时先确认没有待处理事件。

`bash cleanup.sh --images` 仅清理项目临时文件和未被容器引用的 mysql:8.4、redis:7.4-alpine 镜像标签。标签在同一 Docker 主机上共享，其他项目若保留这两个标签作离线使用，省略 --images。未完成的共享镜像层交给 Docker 管理，不执行全局清理。

## 群组与权限

后台“机器人”登记主人和超级管理员，“群管理”登记群管理员。角色优先级为 owner、super、admin、member。前两者在该机器人范围生效，admin 只作用于当前群。角色由后台配置，不会自动继承 QQ 群主身份。三类管理角色均可发起群管指令并免于广告巡查。普通成员不能调用管理指令。实际操作仍需机器人持有相应 QQ 权限。

内置 moderator 接受以下带斜杠的群消息。目标参数使用 OpenID 或消息 ID，不解析昵称。其他管理动作可在后台执行，执行前需确认。

| 指令 | 效果 |
| --- | --- |
| `/群管` | 显示用法 |
| `/禁言 成员OpenID 600` | 禁言 600 秒，省略时使用插件配置 |
| `/解禁 成员OpenID` | 解除禁言 |
| `/撤回 消息ID` | 撤回指定消息 |

### 广告巡查

每个群独立保存规则。guard 只处理群消息，默认观察。可指定免检成员、域名、关键词、正则、重复次数、图片文字、二维码和语义服务。域名白名单仅用于外链规则，匹配域名及子域名，填写主机名即可。链接检测不访问或展开短链。文本先做 Unicode 归一化、去符号和别名替换。正则在原文与 OCR 文本上运行，超时跳过。重复检测以首条为起点，30 秒内相同成员的相同文本累计。

每条消息最多记录一次广告。警告使用被动回复，撤回模式只撤回，累计禁言模式先撤回，达到从首次命中起 24 小时内的阈值且撤回成功后才尝试禁言。普通文本也可能误判，建议先看“广告”日志再启用自动处置。观察模式不计入处罚阈值。

图片只从允许的 QQ 相关 HTTPS 主机下载，按附件顺序检查前两项，每张最多 5 MiB、1200 万像素。Tesseract 识别简中和英文，ZXing 检测二维码的存在，不访问其中地址。开启二维码规则会将含二维码的图片判为疑似广告。

语义服务默认关闭。需要时在服务器 `.env` 填写 `AI_URL`（完整的 HTTPS Chat Completions 地址）、`AI_KEY`、`AI_MODEL`，执行 `docker compose up -d`，再单独开启目标群。会外发前 2000 个字符的正文及 OCR 内容，须先获得相应授权。只接受返回文本 AD 作为命中，调用失败记录异常。

## 插件开发

### 1. 创建可安装的插件

创建 `counter/`，在目录中放置下列两个 UTF-8 文件。ZIP 根目录只能包含这两个文件，不要额外包一层文件夹。压缩包最大 1 MiB，解压后合计最大 128 KiB。

**manifest.json**

```json
{
  "id": "counter",
  "name": "报到计数",
  "version": "1.0.0",
  "author": "示例作者",
  "description": "发送 /报到，按群或私聊累计次数",
  "events": ["GROUP_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE", "C2C_MESSAGE_CREATE"],
  "permissions": ["reply", "storage", "log"],
  "config": {"title": "报到成功"},
  "interval": 0
}
```

**plugin.py**

```python
def handle(ctx):
    if ctx.command != "报到":
        return
    user = ctx.event["user"]
    count = ctx.storage.get(user, 0) + 1
    ctx.storage[user] = count
    ctx.reply(f"{ctx.config['title']}，累计 {count} 次")
    ctx.log("完成一次报到")
```

在项目根目录执行以下命令，然后进入“插件中心 → 安装 ZIP”，上传生成的文件，核对权限、勾选启用并保存。连续发送两次 `/报到` 验证结果。

```bash
python3 pack_plugin.py counter
```

插件 ID 为 2 至 40 位小写字母、数字或下划线，首字符必须是字母。版本为三段数字。名称、作者、描述、事件、权限均须提供。配置为 JSON 对象，不超过 32 KiB。不要占用 hello、moderator、guard。插件只支持 Python 3.12 标准库和单个同步入口 `handle(ctx)`，不支持上传依赖、异步函数或常驻后台线程。安装时会执行顶层代码并检查入口，业务逻辑应放在函数中。每次调用重新加载模块，全局变量不会跨消息保留。

### 2. 事件与上下文

`events` 精确匹配 QQ 事件名，最多 32 项。群 @、群普通消息和单聊使用上方示例中的三个名称。其他已订阅的事件如 GROUP_ADD_ROBOT、GROUP_JOIN_REQUEST、GROUP_MEMBER_ADD 也可监听，仅提供归一化字段，缺失值为空。非消息事件不能直接回复。

| 属性 | 含义 |
| --- | --- |
| `ctx.event` | 字典，键包括 type、app、group、user、role、id、text、attachments |
| `ctx.text` | 去掉开头机器人提及和首尾空白的正文，最多 8000 字符 |
| `ctx.command` | 去掉开头斜杠后的第一个词，要求必须带斜杠时额外判断 ctx.text.startswith("/") |
| `ctx.args` | 其余词按空白切分的字符串数组 |
| `ctx.config` | 本插件后台配置，运行内修改不会保存 |
| `ctx.storage` | 按插件 ID、AppID、群或私聊用户隔离的 JSON 字典，上限 64 KiB。群内成员共享，按人统计应自行以 user 分键 |

程序按插件 ID 顺序分发。群策略中的禁用列表填写插件 ID，可只在一个群关闭插件。插件收到所订阅事件的正文与附件元数据，权限决定允许输出的动作。每次执行最多 8 个动作，进程墙钟限制 3 秒、CPU 时间 2 秒、地址空间 160 MiB，完整结果上限 192 KiB。超时、异常或非法输出会记录在“异常”日志。单个插件失败后继续处理其他插件。

### 3. 权限与接口

| 权限 | 用法与范围 |
| --- | --- |
| reply | `ctx.reply("收到")`，回复当前消息，纯文本最多 2000 字符 |
| media | 配合 reply 使用，允许富媒体、Markdown 和键盘 |
| storage | 允许读取和提交 ctx.storage，只有正常返回且通过校验才会提交 |
| log | `ctx.log("已处理")`，记录最多 300 字符 |
| recall | `ctx.recall()`，撤回当前普通成员消息 |
| mute | `ctx.mute(600)`，禁言当前普通成员，1 至 2592000 秒 |
| manage | `ctx.manage(action, target, seconds=600, request_id="")`，仅对管理角色发出的群消息有效 |
| flag | 内置 guard 专用，提交给当前群的广告处置策略 |

`manage` 的 action 支持 mute、extend、unmute、kick、block、unblock、approve、decline、recall。撤回使用消息 ID，其余使用成员 OpenID。入群审核可传 request_id。禁言、移出和拉黑指令保护框架登记的管理角色。普通成员的免检名单只影响巡查以及直接调用的 mute、recall。

动作先排队，插件结束后由主服务验证并按顺序调用 QQ 接口，插件不持有 AccessToken，不能同步读取 API 响应。授权不足或 QQ 拒绝会中止该插件本次后续动作，已提交存储和已执行操作不回滚。每条消息所有插件共用最多 5 次回复的预算，实际可用次数、有效期和模板以 QQ 授权为准。官方接口适配代码位于 `myth/qq.py`。

富媒体示例需替换为实际获准的 HTTPS 地址和平台模板。file_type 的 1、2、3、4 对应图片、视频、语音、文件。平台拉取媒体，应用端只发送 URL。

```python
def handle(ctx):
    if ctx.command == "图片":
        ctx.reply({"file_type": 1, "url": ctx.config["image_url"]})
    elif ctx.command == "菜单":
        ctx.reply({
            "markdown": {"custom_template_id": ctx.config["template_id"],
                         "params": [{"key": "title", "values": ["功能菜单"]}]},
            "keyboard": {"id": ctx.config["keyboard_id"]}
        })
```

### 4. 定时、更新和排查

manifest 的 interval 单位为秒，0 关闭，其他值为 60 至 86400。启用后首次扫描会执行一次，之后约每 5 秒检查到期任务。定时事件 type 为 TIMER，app、group、user、id 为空，使用插件自己的定时存储区，可写日志和维护数据，不能主动发送消息。

```python
def handle(ctx):
    if ctx.event["type"] == "TIMER":
        ctx.storage["runs"] = ctx.storage.get("runs", 0) + 1
        ctx.log(f"执行次数 {ctx.storage['runs']}")
```

更新时保持 ID，修改版本号后重打包，从原插件卡片点击“更新”。已有配置覆盖新包同名默认值，存储保留，权限清空，重新授权后启用。无需重启。卸载会删除源码、配置和该插件存储，内置插件卸载后重启不会自动恢复，可对项目内相应插件目录重新打包安装。

排错顺序为检查机器人启用状态、事件日志、目标群禁用列表、插件事件和授权、异常日志中的平台返回码。内置示例见 `plugins/hello`、`plugins/moderator`、`plugins/guard`。

## 源码构建与验证

使用 Node.js 24 和 CPython 3.12。在仓库根目录执行以下命令。源码变动后须将对应编译产物一起提交，安装脚本直接使用它们。

```bash
npm --prefix web ci
npm --prefix web run build
python3.12 build.py
```

前端产物位于 `web/dist`，后端产物为 `release/mythbot.pyz`，运行时依赖由 Docker 安装。执行器使用独立的 runner.py 和 worker.py。GitHub Actions 会重新编译并在临时环境构建容器，使用临时本地目录和宿主机 Redis和模拟 QQ 响应验证安装、验签、去重、群管、私聊、插件生命周期与重启。集成测试仅供一次性测试目录使用，会创建管理员且写入测试数据。

接口参考：[QQ 机器人开发文档](https://bot.q.qq.com/wiki/)、[群消息事件](https://bot.q.qq.com/wiki/develop/api-v2/autogen/event/group_message_create.html)、[群禁言](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_restrict_chat_setting.post.html)、[入群审批](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_groups_group_openid_approval_join_request_member_openid.post.html)。
