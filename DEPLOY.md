# QQ 机器人部署文档

> 目标：一个小号 QQ，由 AI 用人设自动回复私聊和群聊 @。
> 实现与维护：**DeepSeek（AI）**，人设「江晓屿」；人负责需求、决策与验证。
>
> **当前状态：⏹️ 已停用并彻底删除**（2026-11-23 14:30 停用归档；**2026-11-25 删除 `archive/` 下的 NapCat 数据备份，不再保留复活能力**。代码仍在 git 里，标签 `v1-final`）。
> **先说结论：这条路线迟早还会掉线，每次掉线都要人工登录一次，绕不过去。** 原因见 [INCIDENTS.md](INCIDENTS.md)。

## 速查

| 我想…… | 去哪看 |
| --- | --- |
| 它现在活没活着、怎么重启 | 本文件「日常维护」 |
| 它为什么又掉线了 | [INCIDENTS.md](INCIDENTS.md) |
| 每次改了什么、怎么回滚 | [HISTORY.md](HISTORY.md) |
| 账单会不会被刷爆 | [COST.md](COST.md) |
| 已知问题、还没修的坑 | 本文件「已知问题」 |

## 一句话记住的事

这几条是踩过坑换来的，改代码前先看一眼：

- **掉线后必定要人工登录。** 快速登录记录已失效，重建容器会回退到密码登录，卡在短信验证码。二维码路线在单设备上走不通。别再指望自动化救回来。
- **`run.sh` 里的日志函数必须写 stderr。** 它可能被 `$(...)` 捕获，stdout 只能留返回值，否则账号会被日志文字污染（`[account] 从日志...`），表现为「密码不正确」，其实密码没错。
- **「看着在线」不等于「能用」。** 登录状态、在线标记、翻历史都正常时，收发通道仍可能是死的（假在线，发送报 `1200` / `1006514`）。
- **看门狗别乱重启。** QQ 没登录时 3001 端口不监听，qqbot 连不上是必然的，不是它的毛病。
- **`/opt/qqbot/.env` 和机器人共用 DSH 的 key**，被刷爆是同一个钱包流血。
- **被踢后 NapCat 重启 Worker 不带 `-q`**，必然退化成二维码/密码登录，只能人工。看门狗 `kicked` 分支不会去重启，是对的。
- **状态文件只许增量写**：`save_state` 拿旧快照整份回写会冲掉告警冷却，导致每分钟一条告警（11-23 13:39 事故，详见 HISTORY）。

---

## 一、最终方案

**NapCat（QQ NT 协议端）+ OneBot 11 + 自写 Python 业务层 + DeepSeek。**

```
QQ 群 / 私聊
     │  腾讯服务器
     ▼
NapCat 容器（QQ NT Linux + Xvfb 无头）
     │  OneBot v11 WebSocket  127.0.0.1:3001
     ▼
bot.py（Python，systemd 常驻）
     │  HTTPS
     ▼
DeepSeek API（deepseek-flash，支持图片输入 + 内置联网搜索）
     │
     ▼
回复原路返回
```

三层分离：协议层（有风险）、业务层、模型层。只有协议层碰 QQ 协议。

---

## 二、服务器

| 项 | 值 |
| --- | --- |
| 公网 IP | `<服务器IP>` |
| 登录 | `ssh -i /root/workspace/qqbot/dsh_ecs ubuntu@<服务器IP>`（私钥在 `qqbot/` 下，`chmod 600`，已 gitignore） |
| 系统 | Ubuntu 24.04 LTS x86_64，2C / 2G / 40G，香港轻量 |
| 已装 | Docker 29.10.0、Compose v5.8.0、python3-websockets |
| swap | 2 GB `/swapfile`，已写入 fstab |
| 到期 | 2026-12-22（自动续费关闭，记得续费） |

---

## 三、当前部署状态

### 协议层

| 项 | 值 |
| --- | --- |
| 容器 | `napcat`，镜像 `mlikiowa/napcat-docker:v4.18.42` |
| 镜像来源 | `github.com/XingYunStar/NapCatQQ` release，sha256 `85e3fd02...452df7c` |
| 登录账号 | `<QQ号>`（账号昵称「春屿汐」；AI 人设叫「江晓屿」，两个名字别混） |
| 登录方式 | WebUI 密码登录 + 短信验证码。快速登录记录当前已失效（「用户身份已失效」），所以每次重建容器都会回退到密码登录，**卡在验证码，必须人工**。`-q` 已经能正确带上号码（11:00 修） |
| 数据 | `/opt/napcat/qq`（QQ 数据）、`/opt/napcat/config`（配置） |
| OneBot | WebSocket `127.0.0.1:3001`，token `<OneBot-Token>` |
| WebUI | `127.0.0.1:6099`，token `<WebUI-Token>` |
| 端口 | 全部只绑 `127.0.0.1`，公网不可达 |
| 当前状态 | 2026-11-23 11:05 密码登录恢复；11:05:15 bot 重连 OneBot；11:06 群聊 @ 已正常回复；看门狗每分钟巡检 |

启动命令（容器重建时用）。**注意 `--entrypoint` 指向包装脚本，不要去掉**，否则重启后会丢 `ACCOUNT`（见 [HISTORY.md](HISTORY.md) 09:58 那条）：

```bash
docker run -d --name napcat \
  -e NAPCAT_GID=1001 -e NAPCAT_UID=1000 \
  -e TZ=Asia/Shanghai -e ACCOUNT=$(sed -n 's/^ACCOUNT=//p' /opt/napcat/.account) \
  --env-file /opt/napcat/.quickpass \
  -v /opt/napcat/config:/app/napcat/config \
  -v /opt/napcat/qq:/app/.config/QQ \
  -v /opt/napcat/.account:/opt/napcat/.account:ro \
  -v /opt/napcat/run.sh:/opt/napcat/run.sh:ro \
  --restart=always \
  -p 127.0.0.1:6099:6099 -p 127.0.0.1:3000:3000 -p 127.0.0.1:3001:3001 \
  --entrypoint /opt/napcat/run.sh \
  mlikiowa/napcat-docker:v4.18.42
```

现役容器由 `watchdog.py` 的 `restart_napcat()` 按同样的参数重建，手写这条只用于应急。

`/opt/napcat` 下三个配置文件：

| 文件 | 权限 | 内容 |
| --- | --- | --- |
| `.account` | 600 | `ACCOUNT=<QQ号>`，自动登录账号的唯一来源，**不写死进代码** |
| `.quickpass` | 600 | `NAPCAT_QUICK_PASSWORD=<小号密码>`，快速登录失败时的密码回退 |
| `run.sh` | 755 | 容器入口包装，找账号 → 交给原 entrypoint；找不到就报错退出。**`LOG()` 必须写 stderr**，否则打日志的内容会混进 `$(get-account)` 的返回值（11:00 修的就是这个） |

`run.sh` 找账号的顺序：`NAPCAT_ACCOUNT_CONF` → `docker inspect` 容器环境 → `.quickpass`。

### 业务层

| 项 | 值 |
| --- | --- |
| 代码 | `/opt/qqbot/bot.py` |
| 备份 | `/opt/qqbot/bot.py.bak-*`，最新 `bot.py.bak-20261123-080102`；各版本含义见 [HISTORY.md](HISTORY.md) |
| 配置 | `/opt/qqbot/.env`（600，含 API key；2026-11-23 新增 `WEB_SEARCH`、`MAX_TOKENS`） |
| 人格 | `/opt/qqbot/persona.txt`（江晓屿，鲸鱼娘） |
| 记忆 | `/opt/qqbot/memory/p<QQ号>.json`、`g<群号>.json`，滑窗 24 条 |
| 服务 | `qqbot.service`（systemd，`Restart=always`，开机自启） |
| 模型 | `deepseek-flash`（2026-11-22 由 `deepseek-chat` 换过来，才有视觉） |
| 联网 | DeepSeek 内置 `deepseek_web_search` 工具，服务端自己搜（2026-11-23 加） |
| 时间 | 每条请求注入当前日期时间，`now_text()`（2026-11-23 加） |
| 图片 | 从消息段下载 → 按内容识别格式 → base64 data URL 随当条消息送模型 |
| 日志 | `journalctl -u qqbot` |

行为：

- 私聊：所有人都回（白名单为空 = 全开）
- **费用：目前没有任何次数 / 额度 / 上下限，见 [COST.md](COST.md)**
- 群聊：仅被 @ 时回，回复控制在一两句
- 群消息带 `[QQ:号 昵称]` 前缀，模型能区分发言人
- 入群邀请、好友请求自动同意（**用户明确要求保留**）
- 发送用消息段数组，模型输出不会被当 CQ 码执行
- 私聊 / 群里 @ 时带的图片会下载后随当条消息送进模型，最多 2 张、单张 8 MB；历史里只留 `[图片]` 占位
- 问天气、新闻、价格、日期这类实时问题时会自动联网搜索，由 DeepSeek 服务端完成，业务层不参与；不知道对方城市时会先答一个再反问
- 每条请求的 system prompt 末尾都带当前时间，问「今天几号」不再瞎编
- 同会话排队处理，不丢消息
- 自动登录：容器启动时由 `run.sh` 注入 `ACCOUNT`，QQ 带 `-q` 启动；账号从 `.account` 读
- 失败有兜底回复，30 秒冷却

---

## 四、日常维护

```bash
# 看服务状态
sudo systemctl status qqbot
sudo journalctl -u qqbot -f

# 改人格（改完重启生效）
sudo nano /opt/qqbot/persona.txt && sudo systemctl restart qqbot

# 改白名单 / 记忆窗口 / 联网开关（编辑 .env）
sudo nano /opt/qqbot/.env && sudo systemctl restart qqbot

# 回滚代码（回最近一次改动前；各版本备份的含义见 HISTORY.md）
cp /opt/qqbot/bot.py.bak-20261123-080102 /opt/qqbot/bot.py
sudo systemctl restart qqbot

# 看 NapCat 登录状态
sudo docker logs --tail 50 napcat | grep -iE "登录|login|二维码"

# 手机看 WebUI：在本机（手机 proot）开隧道，隧道「建在手机这一端」，不是公网转发
cd /root/workspace/qqbot
nohup ssh -i ./dsh_ecs -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
  -L 127.0.0.1:6099:127.0.0.1:6099 ubuntu@<服务器IP> >/tmp/tunnel.log 2>&1 &
# 手机浏览器开 http://127.0.0.1:6099/webui/ ，token 见 .env.local 的 WEBUI_TOKEN
# 用完：pkill -f "6099:127.0.0.1:6099"
# 别试把 6099 转发到公网端口：实测 <服务器IP>:16099 从外部一律超时（腾讯云安全组没放行）

# 看门狗 v2（每分钟一次）：先分场景再下手，一个事件最多自动救一次
#   ok / not_running / network → 重建容器
#   kicked（KickedOffLine）    → 不动它，给 NapCat 自己快速登录 5 分钟，超时才告警
#   wait_login（Login Error）  → 不重启、不告警，只记日志
#   02:00–07:00 夜间静默，不自动抢救
systemctl list-timers qqbot-watchdog.timer
sudo journalctl -u qqbot-watchdog -n 30
cat /opt/qqbot/alert.log
cat /opt/qqbot/watchdog.state     # probe_fail / circuit_until / recovered_event 都在这里
# 告警 webhook 配置在 /opt/qqbot/watchdog.env

# 手动验证假在线探针（会真发一条私聊给机器人自己）
sudo python3 -c "
import importlib.util
s=importlib.util.spec_from_file_location('wd','/opt/qqbot/watchdog.py')
m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
print(m.diagnose()); print(m.probe(force=True))"
# 返回 ok 说明收发通道活着；failed 说明假在线
```

### 代码版本管理

2026-11-23 起，`/root/workspace/qqbot` 是机器人唯一的本地目录，也是 git 仓库。远程为 GitHub 私有仓库 `git@github.com:olysad/olysad-qqbot.git`（分支 `main`，已归档只读）。**2026-11-25 起 `archive/` 已删除**（两个 tar.gz、docker inspect 快照、restore.sh），不再保留复活材料。

```text
qqbot/
├── bot.py            业务层
├── watchdog.py       看门狗
├── persona.txt       人设
├── DEPLOY.md         主文档（脱敏版，进仓库）
├── README.md / .env.example / .gitignore
├── publish.sh        由完整版生成脱敏版并推送
├── DEPLOY.full.md    主文档完整版（本机源文件，gitignore）
├── HISTORY.md        更新记录 / 时间线（进仓库）
├── COST.md           费用风险与限额方案（进仓库）
├── INCIDENTS.md      事故复盘（进仓库）
├── .env.local        真实 IP / QQ 号 / token（gitignore，600）
└── dsh_ecs           服务器私钥（gitignore，600）
```

规矩：

- 真实值只写在 `.env.local` 和服务器 `.env` 里，文档一律用占位符
- 改文档只改 `DEPLOY.full.md`，然后跑 `./publish.sh "这次改了什么"`：它会脱敏成 `DEPLOY.md`、检查有没有残留、提交并推送
- 改代码则先从服务器拉回来，再提交：

```bash
cd /root/workspace/qqbot
scp -i dsh_ecs ubuntu@<服务器IP>:/opt/qqbot/bot.py .
git commit -am "说明改了什么" && git push
```

- `.gitignore` 挡着 `.env`、`.env.local`、`DEPLOY.full.md`、`dsh_ecs`、`memory/`、图片

---

## 五、已知问题

### 未解决（从重到轻）

1. **账号会被腾讯风控下线（最严重，已实际发生）**：NapCat 是注入式第三方客户端，QQ 客户端的完整性校验、机房 IP（香港阿里云）、无头 Linux + Xvfb 设备指纹，三层叠加。2026-11-23 00:38 被 `[KickedOffLine]`，03:02 账号功能受限（身份验证失效）。这不是代码 bug，是这条路线本身的风险，改代码根除不了，只能降低触发概率 + 掉线告警。
2. **掉线后无法自愈（最拖人）**：快速登录记录已失效，重建容器必然回退到密码登录；`-q` 现在能正确带号（11:00 修），密码也通过了，但**卡在短信验证码**。二维码路线在单设备场景又走不通（相册识别被拒）。结论：**每次掉线都必须人工登录一次**，这层自动化已经到头了。
3. **私聊关系存疑（未解决，11-23 再次确认）**：`get_friend_list` 返回 **0 条好友**，用户号不在好友列表里；私聊能通靠的是「群临时会话」。11-23 登录恢复后积压的私聊也补收进来了，说明临时会话暂时还在，但随时可能失效。建议正式加好友。
4. **自动同意所有入群/好友请求**（用户要求保留）：被拉进违规群有连带封号风险，陌生人可加好友。
5. **没有长度保护**：单条消息和总上下文都没截断，用户发长文可能超上下文静默失败。
6. **没法按次数限流、也没法预算熔断**（2026-11-23 复核）：`bot.py` 里没有任何次数、额度或成本的上限，群里刷屏会一条条烧 API。细节与方案见 [COST.md](COST.md)。
7. **记忆只有滑窗，没有摘要**：每次写盘都截到最近 24 条（`save_hist` 里截断），所以文件不会无限长；但没有 TTL、没有长期摘要，久远的事会直接掉出窗口。写文件非原子，极端情况会丢一条。
8. **引用消息、合并转发没解析**，群里引用着问它，它看不到引用内容。
9. **群名片昵称直接进 prompt**，可被用来做指令注入。
10. **日志会记回复前 40 字**，私聊内容进 journald。

- **探针可能加速被踢（未证实）**：2026-11-23 13:38:08 探针发出私聊，13:39:09 被踢。因果关系没验证，但值得警惕。**建议**：给探针加开关、默认关，确认安全再开。
- **账号像是被自己手机顶掉（待验证）**：13:39 被踢时用户在手机 QQ 重新登录，**没有收到任何账号受限提示**——不像封号，更像同号双端在线。验证方法：手机上小号保持登录，观察服务器是否在一两小时内再次被踢。

### 路线选择（2026-11-23 讨论）

用户已被反复掉线耗到心力交瘁，讨论过是否转官方渠道。结论记在这里，免得反复纠结：

| 路线 | 好处 | 代价 |
| --- | --- | --- |
| 现状（NapCat + 小号） | 像真人、能进群聊、能叫外号、能力全 | 随时被踢，每次掉线都要人工登录 |
| 官方 QQ 机器人 | 不会掉登录、不用扫码验证码 | 形态是「机器人」不是真人；个人主体只能加自己当群主的群；群内主动推送受额度与群主开关限制；SDK 更新慢、能力少 |
| 先停一停 | 不折腾、不花 token | 机器人不在线 |

两者不是「有没有代价」，是**选哪种代价**。

### 已修

- ~~**没有健康检查**~~ → 2026-11-23 07:27 加 watchdog（每分钟查容器、`KickedOffLine` / `账号已离线`、服务状态、WS 连接）。**残留盲区**：「假在线」发现不了——11-23 10:27–11:05 真切发生了一次（`get_status` 报在线、能翻历史，但收发全死，发送报 `1006514 网络连接异常`），看门狗全程没报；告警有 30 分钟冷却。~~`Login Error` 循环发现不了~~ → 2026-11-23 10:45 已补（`_started_after_login()`），并修掉等登录期间误报 qqbot 故障的老毛病。
- ~~**模型不知道当前时间，问几号会瞎编**~~ → 2026-11-23 08:01 每轮注入 `now_text()`。
- ~~**`call()` 里 `ws.send` 抛异常时 `pending` 泄漏 future**~~ → 已用 try 包住 send。
- ~~**没有 git / 版本管理**~~ → 2026-11-23 纳入 GitHub 私有仓库 `olysad-qqbot`，敏感文件由 `.gitignore` 隔离。
- ~~**告警冷却被旧快照冲掉**~~ → 2026-11-23 13:57 修：`save_state(merge=...)` + 冷却键强制以盘上为准 + 文件锁原子写。真机验证连跑两次第二次被拦。
- ~~**假在线发现不了**~~ → 2026-11-23 13:06 加「自发私聊探针」：每 10 分钟给机器人自己发一条私聊（真实协议活动），连接死掉时响应 `status=failed`，连续 3 次就重启容器。注意本地 OneBot 调用（`get_status`）不走腾讯服务器，**不能当保活用**，只有真实消息才算。
- ~~**重启风暴**~~ → 2026-11-23 13:06 看门狗 v2：先分场景（被踢 / 等登录 / 断流 / 假在线各走各的），同一事件最多自动救一次，失败后 2 小时熔断，02:00–07:00 夜间静默。
- ~~**换 LLBot 无头模式**~~ → 2026-11-23 12:44 试装，卡在 `auth.luckylillia.com` **新用户注册已关闭**，拿不到 auth_token，撤回并清理。容器、镜像、配置已全部删除；等它重开注册再试。
- ~~**`run.sh` 把 `[account]` 当账号传给 QQ，导致密码回退一直报「账号或密码不正确」**~~ → 2026-11-23 11:00 修：`LOG()` 改走 stderr。之前一直以为是密码错了，其实是账号被日志污染。

---

## 六、安全提醒

- `/opt/qqbot/.env` 含 DeepSeek key（与 DSH 共用同一个 key），权限 600，别外发。
- `qqbot/dsh_ecs` 是服务器私钥，等同密码，别贴聊天、别提交仓库（已在 `.gitignore` 里）。
- WebUI token `<WebUI-Token>` 是临时口令，建议换掉；SSH 隧道用完就关（11-23 登录用的就是这条隧道，用完已关闭）。
- `/opt/qqbot/watchdog.env` 含 Server酱 SendKey（微信推送用），权限 600，别外发；泄露后可去后台重置。
- 这是第三方协议登录，封号风险由使用者承担，别拿主号冒险。
- **即使用小号也会被风控**：2026-11-23 已实际发生。QQ 安全中心判定「设备存在外挂或其他软件影响 QQ 正常使用」，平台直接对设备下线并限制功能。小号只是损失小，并不免疫。
- 被限制后必须本人完成人脸/短信验证才能解除，脚本和自动重登都代替不了。
- API key 与 DSH 共用同一个，**机器人被刷爆就是同一个钱包在流血**，去后台单独给 key 设额度也是对 DSH 的保险。
- 别在手机上再登录 `<QQ号>`，会把服务器顶下线。
- 这份报告本身写着 IP、账号、两个 token，属于敏感文档，外发前先把这些删掉或打码。

---

## 七、后续建议

已完成（2026-11-23）：

1. ~~健康检查 + 掉线告警~~（watchdog + Server酱）
2. ~~配 `NAPCAT_QUICK_PASSWORD`~~（`/opt/napcat/.quickpass`）；被风控要求短信验证时仍会失败，只能人工
3. ~~联网 + 当前时间~~（`deepseek_web_search` + `now_text()`）；若嫌搜索贵，可改成只在关键词命中时挂 tool
4. ~~代码纳入版本管理~~（GitHub 私有仓库 `olysad-qqbot`）

待做（按收益排）：

5. **看门狗补「假在线」探测**：现在辨别假在线最可靠的办法是主动发一次消息看 `retcode`（返回 `1200`/`1006514` 就是通道死了），比只看 `get_status` 准。可以低频、静默地探测（比如对某个固定群发一条然后立刻撤回），或者至少把 `get_status` 之外再加一路判断
6. 补「长度截断 + 频率限制」——最省钱也最防炸
7. 降低行为指纹：回复加随机延迟、模拟「正在输入」、设夜间休息时段，别秒回
8. 群里人多之后，按人拆记忆、加长期摘要
9. 视情况加 `DEFAULT_CITY`，省掉每次反问城市
10. 服务器 2026-12-22 到期，记得续费或提前迁移

**路线层面（长期）**：这条路的稳定性有上限，NapCat 是注入式第三方客户端，跟腾讯检测对抗，改代码改不掉风控。想彻底不用人登，只能换官方 QQ 机器人开放平台，代价是服务号形态、带平台标识、进群要审批。要不要换，是产品取舍，见 [INCIDENTS.md](INCIDENTS.md)。

---

## 八、记忆是怎么工作的

先分清一件事：**模型自己不会记住任何东西**。DeepSeek 的接口是无状态的，每次请求都是一次全新的对话；它之所以能接上前文，是因为每一轮 bot 都把最近的聊天记录重新拼进请求里发过去。

所以「记忆」在这套代码里只有一处：磁盘上的 JSON 文件。

| 项 | 值 |
| --- | --- |
| 位置 | `/opt/qqbot/memory/` |
| 文件名 | 私聊 `p<QQ号>.json`，群聊 `g<群号>.json`（一个群共用一份） |
| 内容 | `[{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}, ...]` |
| 窗口 | 最近 24 条（约 12 轮），`HISTORY_LIMIT` 可调 |

一轮消息的流程：

1. 收到消息，按会话算出 key（`p<QQ号>` / `g123456789`）
2. `load_hist(key)` 从磁盘读回那 24 条
3. 拼成 `[system: 人格 + 当前时间 + 联网提示] + 这 24 条 + [新消息]` 发给模型
4. 拿到回复，把「新消息 + 回复」两条追加进历史
5. `save_hist` 截到最近 24 条，写回同一个文件

进程里不留缓存，所以重启服务记忆不丢；反过来说，两个进程同时写会互相覆盖（现在只有 systemd 一个进程，问题不大）。

时间注入和联网搜索都不进记忆：`now_text()` 每轮现算，system prompt 不落盘；搜索过程发生在服务端，历史里只留最终那句回复。所以记忆文件还是干净的 `user / assistant` 两条。

几个容易误解的地方：

- **24 条不是 24 轮**，一问一答算两条。
- **群聊记忆是全群一份**，不是每人一份；每条消息前面带 `[QQ:号 昵称]`，模型靠这个分清谁在说话。
- **图片不进记忆**，只存 `[图片]` 三个字，因为 base64 会把文件撑得很大。
- **没有摘要、没有检索、没有过期**，超了窗口就真的忘了。

---
