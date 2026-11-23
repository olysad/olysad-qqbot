# olysad-qqbot

小号 QQ 的 AI 代聊机器人：NapCat（OneBot 11）+ 自写 Python 业务层 + DeepSeek。

## 目录

| 文件 | 作用 |
| --- | --- |
| `bot.py` | 业务层。收 OneBot 事件、拼历史与人格、调 DeepSeek、回消息 |
| `watchdog.py` | 看门狗。每分钟巡检，掉线自动重启，异常推 Server酱 |
| `persona.txt` | 人设（江晓屿） |
| `DEPLOY.md` | 部署状态、已知问题、事故复盘、更新记录 |
| `.env.example` | 配置模板 |

## 部署要点

- 代码路径 `/opt/qqbot/`，由 `qqbot.service`（systemd）常驻
- NapCat 容器只把 OneBot 6001 端口绑在 `127.0.0.1:3001`
- 看门狗靠 `qqbot-watchdog.timer` 每分钟触发
- 详细步骤、踩过的坑、两次掉线复盘都写在 `DEPLOY.md`

## 敏感信息

真实 IP、QQ 号、token 都在服务器 `/opt/qqbot/.env` 与 `/opt/napcat/.quickpass`，**不随仓库走**。`DEPLOY.md` 里已脱敏成 `<服务器IP>` / `<QQ号>` / `<Token>` 这类占位。

## 已知风险

NapCat 是注入式第三方客户端，会被腾讯风控下线，改代码根除不了。详见 `DEPLOY.md` 第十节。
