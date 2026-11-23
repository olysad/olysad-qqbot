# olysad-qqbot

小号 QQ 的 AI 代聊机器人：NapCat（OneBot 11）+ 自写 Python 业务层 + DeepSeek。

> **本项目由 AI 完成。** 代码、看门狗、部署排障和这份文档，全部是 **DeepSeek** 在对话里写出来、跑起来、修到能用的；人负责提需求、做决定、验证结果。署名：DeepSeek（江晓屿）。

## 目录

| 文件 | 作用 |
| --- | --- |
| `bot.py` | 业务层。收 OneBot 事件、拼历史与人格、调 DeepSeek、回消息 |
| `watchdog.py` | 看门狗。每分钟巡检，掉线自动重启，异常推 Server酱 |
| `persona.txt` | 人设（江晓屿） |
| `DEPLOY.md` | **主文档**：当前状态、日常维护、已知问题、安全提醒 |
| `INCIDENTS.md` | 事故复盘（掉线 / 假在线，讲原因） |
| `HISTORY.md` | 更新记录（按时间的完整过程、踩的坑、回滚方式） |
| `COST.md` | 费用风险与限额方案（尚未实施） |
| `.env.example` | 配置模板 |

## 部署要点

- 代码路径 `/opt/qqbot/`，由 `qqbot.service`（systemd）常驻
- NapCat 容器只把 OneBot 端口绑在 `127.0.0.1:3001`，WebUI 绑在 `127.0.0.1:6099`
- 看门狗靠 `qqbot-watchdog.timer` 每分钟触发
- 日常维护和已知问题看 `DEPLOY.md`；为什么老掉线看 `INCIDENTS.md`；改过什么看 `HISTORY.md`

## 本机工作副本

仓库里的 `*.md` 是脱敏产物，源文件是对应的 `*.full.md`（不进仓库）。要改文档，先改源文件，再跑 `./publish.sh "说明"`，它会把所有 `*.full.md` 脱敏成同名 `.md`、检查残留、提交并推送。

真实 IP / 账号 / token 放在 `.env.local`（600，不进仓库），服务器私钥 `dsh_ecs` 同样不进仓库。仓库里只有脱敏后的占位符。

## 已知风险

NapCat 是注入式第三方客户端，会被腾讯风控下线，改代码根除不了。**掉线后必须人工登录一次，无法自动化**。详见 `INCIDENTS.md`。
