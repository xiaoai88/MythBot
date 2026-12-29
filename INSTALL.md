# MythBot 搭建说明

## 环境

Linux、Git、Docker Engine、Docker Compose v2.20 或以上。建议至少 2 核 2 GB。服务器需能访问 Docker Hub、Debian 软件源、PyPI 和 QQ 开放平台。Webhook 需要公网 HTTPS 域名。

## 安装

将解压出的项目文件放在仓库根目录。替换仓库地址后执行。

```bash
git clone --depth 1 你的仓库地址 MythBot && cd MythBot && bash install.sh
```

已有源码时在项目根目录执行 `bash install.sh`。首次启动会打印安装码，配置存入 `.env`。

1. 宝塔新建 HTTPS 站点，将根路径反向代理至 `http://127.0.0.1:8080`，保留原始请求体和签名头。使用 HTTPS 时在 `.env` 增加 `SECURE_COOKIE=1`，执行 `docker compose up -d`。
2. 打开站点，用安装码创建管理员，密码至少 10 位。进入“机器人”添加 AppID、AppSecret，保存后验证令牌。
3. 在 [QQ 开放平台](https://q.qq.com/) 配置对应场景、事件和服务器出口 IP。Webhook 填写 `https://你的域名/qq/你的AppID`。如平台已开放网关，可在两端选择 WebSocket。
4. 向机器人发送 `/你好`。群内巡查需要开放全部群消息，自动处置还需相应管理权限。

## 维护

```bash
docker compose ps
docker compose logs -f --tail 100 app runner
bash backup.sh
git pull --ff-only && bash install.sh
```

数据库备份放在 `backups/`。单独保管原 `.env`，勿上传仓库或删除数据卷。
