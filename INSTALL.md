# MythBot 搭建说明

## 环境

Linux、Git、Python 3.8+、flock、Docker Engine 和 Compose v2.20+。先在宝塔软件商店安装并启动 Redis，默认连接 127.0.0.1:6379，无需开放公网端口。无需 MySQL。

## 新装

```bash
git clone --depth 1 https://github.com/xiaoai88/MythBot.git MythBot && cd MythBot && bash install.sh
```

输入后台端口，默认 8080。Redis 开启密码时按提示输入。自定义端口示例为 `bash install.sh --port 8081 --redis-port 6379`。

## 已安装或上次下载中断

先停止上次安装，在原项目目录执行。保留原 .env 和 data 目录。

```bash
git pull --ff-only && bash install.sh
```

旧版自动迁移，更新后沿用原端口。确认不再需要旧版的两个 Docker 镜像时执行 `bash cleanup.sh --images`。

## 接入

1. 宝塔 HTTPS 站点反向代理至终端显示的本机地址，保留原始请求体和签名头。在 .env 增加 `SECURE_COOKIE=1`，执行 `docker compose up -d`。
2. 打开站点，用首次安装码创建管理员。添加 AppID 和 AppSecret，验证令牌。
3. 在 [QQ 开放平台](https://q.qq.com/) 配置事件、出口 IP 和回调地址 `https://你的域名/qq/你的AppID`。发送 `/你好` 测试。

## 维护

```bash
docker compose ps
docker compose logs -f --tail 100 app runner
bash backup.sh
```

自动快照在 `data/snapshots/`，手动备份在 `backups/`，另行保管原 `.env`。
