# QQ 机器人部署工作报告

> 目标：一个小号 QQ，由 AI 用人设自动回复私聊和群聊 @。
> 实现与维护：**DeepSeek（AI）**，人设「江晓屿」；人负责需求、决策与验证。
> **当前状态：✅ 在线（2026-11-23 11:06 核实，已正常收发）。** 09:29 被风控下线、10:20 人工登录恢复；11:00 修掉 `run.sh` 把 `[account]` 当账号传的 bug，rebuild 后 `-q` 才是真号；11:05 密码登录 + 短信验证码人工完成，机器人恢复。看门狗已改为「重建容器并带 ACCOUNT」，并修掉「等登录时误报 qqbot 故障」的老毛病。
> 初版 2026-11-22 晚；11-23 早补充掉线复盘、08:05 加联网搜索、08:20 纳入 git、08:25 本地文件归位；09:05 补「费用风险与限额方案」；期间整合过全文、消除前后矛盾。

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

## 三、选型时踩过的坑（2026-11-22 晚）

1. **官方 QQ 机器人路线被否**：个人主体「QQ 群」场景仍受限，机器人账号带平台标识去不掉，形态是服务号不是人。用户要的是「像个人一样陪聊」。
2. **NapCat 官方镜像下架**：`mlikiowa/napcat-docker` 在 Docker Hub 已 `denied`，原仓库 404；各镜像站（xuanyuan / 1ms / daocloud / rat.dev 等）全部无缓存。
3. **SnowCat 接盘项目也不可用**：仓库 2026-11-16 被作者归档只读，且本质是 Windows 注入 DLL，Linux 服务器跑不了；其「独立模式」只跑协议外壳，真消息仍依赖登录态。
4. **Lagrange.Milky 密码登录被挡**：镜像能拉能跑，但登录需要 `sign.lagrangecore.org` 签名服务，无 token 直接 401。
5. **扫码登录卡在「只有一台手机」**：QQ 登录码只认摄像头实拍，相册识别被拒；没第二块屏幕。
6. **最终破局**：
   - 在社区 fork `XingYunStar/NapCatQQ` 的 release 里找到 **Docker 镜像 tar**（`v4.18.42`，比原交接文档的 4.18.28 还新），下载后 sha256 校验一致。
   - `docker load` 后跑起来，走 **NapCat WebUI 的账号密码登录**（不是命令行，NapCat 的密码登录只暴露在 WebUI 接口里）。
   - 用 **SSH 本地端口转发**把服务器的 6099 映射到手机本机，手机浏览器直接打开 WebUI 完成登录，不用开公网端口。

---

## 四、当前部署状态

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

启动命令（容器重建时用）。**注意 `--entrypoint` 指向包装脚本，不要去掉**，否则重启后会丢 `ACCOUNT`（见第 12 节 09:58 那条）：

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
| 备份 | `/opt/qqbot/bot.py.bak-*`，最新 `bot.py.bak-20261123-080102`（加联网、时间注入之前）；历史见「日常维护」 |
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
- **费用：目前没有任何次数 / 额度 / 上下限，见第 8 节**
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

## 五、日常维护

```bash
# 看服务状态
sudo systemctl status qqbot
sudo journalctl -u qqbot -f

# 改人格（改完重启生效）
sudo nano /opt/qqbot/persona.txt && sudo systemctl restart qqbot

# 改白名单 / 记忆窗口 / 联网开关（编辑 .env）
sudo nano /opt/qqbot/.env && sudo systemctl restart qqbot

# 回滚代码（回最近一次改动前）
cp /opt/qqbot/bot.py.bak-20261123-080102 /opt/qqbot/bot.py
sudo systemctl restart qqbot
# 更老的备份，按需用：
#   bot.py.bak-20261122-221902  = 刚加完识图
#   bot.py.bak-20261122-214647  = 加识图之前（回这里会丢识图和联网）

# 看 NapCat 登录状态
sudo docker logs --tail 50 napcat | grep -iE "登录|login|二维码"

# 手机看 WebUI（临时）
ssh -i /root/workspace/qqbot/dsh_ecs -N -L 127.0.0.1:6099:127.0.0.1:6099 ubuntu@<服务器IP>
# 然后手机浏览器开 http://127.0.0.1:6099/webui

# 看门狗（每分钟检查，掉线自动重建容器；QQ 未登录时只记日志不告警）
systemctl list-timers qqbot-watchdog.timer
sudo journalctl -u qqbot-watchdog -n 30
cat /opt/qqbot/alert.log
# 告警 webhook 配置在 /opt/qqbot/watchdog.env
```

### 代码版本管理

2026-11-23 起，`/root/workspace/qqbot` 是机器人唯一的本地目录，也是 git 仓库；远程为 GitHub 私有仓库 `git@github.com:olysad/olysad-qqbot.git`（分支 `main`）。根目录不再散落机器人相关文件。

```text
qqbot/
├── bot.py            业务层
├── watchdog.py       看门狗
├── persona.txt       人设
├── DEPLOY.md         部署报告（脱敏版，进仓库）
├── README.md / .env.example / .gitignore
├── publish.sh        由完整版生成脱敏版并推送
├── DEPLOY.full.md    报告完整版（本机源文件，gitignore）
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

## 六、已知问题

### 未解决（从重到轻）

1. **账号会被腾讯风控下线（最严重，已实际发生）**：NapCat 是注入式第三方客户端，QQ 客户端的完整性校验、机房 IP（香港阿里云）、无头 Linux + Xvfb 设备指纹，三层叠加。2026-11-23 00:38 被 `[KickedOffLine]`，03:02 账号功能受限（身份验证失效）。这不是代码 bug，是这条路线本身的风险，改代码根除不了，只能降低触发概率 + 掉线告警。
2. **掉线后无法自愈（最拖人）**：快速登录记录已失效，重建容器必然回退到密码登录；`-q` 现在能正确带号（11:00 修），密码也通过了，但**卡在短信验证码**。二维码路线在单设备场景又走不通（相册识别被拒）。结论：**每次掉线都必须人工登录一次**，这层自动化已经到头了。
3. **私聊关系存疑（未解决，11-23 再次确认）**：`get_friend_list` 返回 **0 条好友**，用户号不在好友列表里；私聊能通靠的是「群临时会话」。11-23 登录恢复后积压的私聊也补收进来了，说明临时会话暂时还在，但随时可能失效。建议正式加好友。
4. **自动同意所有入群/好友请求**（用户要求保留）：被拉进违规群有连带封号风险，陌生人可加好友。
5. **没有长度保护**：单条消息和总上下文都没截断，用户发长文可能超上下文静默失败。
6. **没法按次数限流、也没法预算熔断**（2026-11-23 复核）：`bot.py` 里没有任何次数、额度或成本的上限，群里刷屏会一条条烧 API。细节与方案见第 8 节。
7. **记忆只有滑窗，没有摘要**：每次写盘都截到最近 24 条（`save_hist` 里截断），所以文件不会无限长；但没有 TTL、没有长期摘要，久远的事会直接掉出窗口。写文件非原子，极端情况会丢一条。
8. **引用消息、合并转发没解析**，群里引用着问它，它看不到引用内容。
9. **群名片昵称直接进 prompt**，可被用来做指令注入。
10. **日志会记回复前 40 字**，私聊内容进 journald。

### 已修

- ~~**没有健康检查**~~ → 2026-11-23 07:27 加 watchdog（每分钟查容器、`KickedOffLine` / `账号已离线`、服务状态、WS 连接）。**残留盲区**：「假在线」发现不了——11-23 10:27–11:05 真切发生了一次（`get_status` 报在线、能翻历史，但收发全死，发送报 `1006514 网络连接异常`），看门狗全程没报；告警有 30 分钟冷却。~~`Login Error` 循环发现不了~~ → 2026-11-23 10:45 已补（`_started_after_login()`），并修掉等登录期间误报 qqbot 故障的老毛病。
- ~~**模型不知道当前时间，问几号会瞎编**~~ → 2026-11-23 08:01 每轮注入 `now_text()`。
- ~~**`call()` 里 `ws.send` 抛异常时 `pending` 泄漏 future**~~ → 已用 try 包住 send。
- ~~**没有 git / 版本管理**~~ → 2026-11-23 纳入 GitHub 私有仓库 `olysad-qqbot`，敏感文件由 `.gitignore` 隔离。
- ~~**`run.sh` 把 `[account]` 当账号传给 QQ，导致密码回退一直报「账号或密码不正确」**~~ → 2026-11-23 11:00 修：`LOG()` 改走 stderr。之前一直以为是密码错了，其实是账号被日志污染。

---

## 七、安全提醒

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

## 八、费用风险与限额方案（2026-11-23 复核）

**一句话：现在这个 bot 在花钱上是完全敞开的。** 它照样陪你说话，但让人担心的是这套代码对钱一点防线都没有。

### 8.1 现状：`bot.py` 里一处限额都没有

| 口子 | 代码位置 | 会发生什么 |
| --- | --- | --- |
| 入群邀请自动同意 | `handle_request` 里 `approve: True` | 谁邀请就进哪个群，群里 @ 一下就开始烧 |
| 好友请求自动同意 | `handle_request` 里 `approve: True` | 陌生人加好友即可私聊，私聊是无门槛的 |
| 白名单为空 | `GROUP_WHITELIST` / `PRIVATE_WHITELIST` 默认空 | 「空 = 全开」，不是「空 = 全关」 |
| 输出上限偏高 | `MAX_TOKENS=3000` | 每条请求最坏都能吐 3000 token |
| 联网工具常挂 | `WEB_SEARCH=1`，每条请求都带 `tools` | 每句话都可能触发搜索，reasoning 跟着变长 |
| 图片不限来源 | 最多 2 张、单张 8 MB 的 base64 | 表情包刷屏 = 白烧 token（视觉计费通常高于纯文字） |
| 群记忆全群共用 | `g<群号>.json`，24 条滑窗 | 群里每来一句，都把这 24 条历史重发一遍，人越多涨得越快 |
| 没有按人冷却 / 每日次数 | 只有失败兜底 30 秒冷却 | 同一个人可以连续 @，每条都真调一次模型 |
| 没有全局预算熔断 | 无 | 花到什么数都不会自己停 |
| 没有用量记录 | 只记回复前 40 字 | 事后连「今天花了多少」都算不清楚 |

**一个粗略的估算**（按公开价的量级推的，不是精确账单）：一次群聊调用带着 24 条历史和联网工具，光输入就可能是几千到上万 token，输出含 reasoning 到 3000 封顶。群里一天几百次互动，一个月下来的量级很容易从个位数跳到几十块甚至更多。

> 要精确知道，得先做 8.4 的用量记录，再拿真实数字去算。现在的数字只能当「警觉信号」，不能当账。

### 8.2 钱花在哪一步

```
群里有人 @ ──▶ 排队 ──▶ 拼 [人格+时间+联网] + 24 条历史 + 图片 ──▶ 一次 API 调用
                                                                    ├─ reasoning（按输出算）
                                                                    ├─ 可能的联网搜索
                                                                    └─ 正文（≤3000）
```

- **历史最贵**：24 条每次全量重发，输入是「每条消息 × 24」的量。
- **reasoning 是隐形的**：Flash 默认先思考，思考也算输出 token，所以 `MAX_TOKENS` 不只是「回复多长」。
- **搜索是额外的**：命中一次就多一轮服务端调用。
- **图片是放大器**：一张高清图进去就是一大块输入。

### 8.3 十分钟能做的降耗（只改 `.env`，不改代码）

```bash
sudo nano /opt/qqbot/.env
```

| 变量 | 现在 | 建议 | 说明 |
| --- | --- | --- | --- |
| `MAX_TOKENS` | `3000` | `1000` 起 | 聊天够用；带联网若返回空，再往回调 |
| `HISTORY_LIMIT` | `24` | `12` | 输入量几乎砍半，代价是忘得快点 |
| `MAX_IMAGES` | `2` | `1` | 表情包刷屏时最省 |
| `MAX_IMAGE_BYTES` | `8MB` | `2MB` | 大图先卡掉 |
| `PRIVATE_WHITELIST` | 空（全开） | 填熟人 QQ 号 | 私聊只回名单里的人 |
| `GROUP_WHITELIST` | 空（全开） | 填自己的群号 | 别的群一律不理 |
| `WEB_SEARCH` | `1` | `1` 或 `0` | 嫌贵可关；或在代码里改成只在关键词命中时挂 tools |

改完 `sudo systemctl restart qqbot`。只做前四项，账单量级就能往下压一大截。

### 8.4 该加的四道闸（按优先级，需要改代码）

1. **每人每日次数 + 冷却**：按 `user_id` 计；超了安静不回，或最多回一句「今天聊够啦」；同一人 15–30 秒内只回一次。
2. **全局每日调用上限**：一个计数器，超过就当天不再调用模型（可留一条固定话术），第二天自动恢复。
3. **用量记录与告警**：每次调用把用时、`usage`（输入/输出 token、搜索次数）记进 `usage.jsonl` 或 SQLite；当日汇总超阈值经由 Server酱 推送（看门狗已经有这个通道）。有了它才「及时」得起来。
4. **截断与防炸**：单条输入截断（如 2000 字）、总上下文预算上限、超限直接回「太长啦」。

做法上，这些都可以集中在 `process()` 一个入口里做前置判断，改动量不大，而且不影响回复质量。

### 8.5 平台侧再兜一层

- 去 DeepSeek 后台给这个 key 单独设**每日/每月额度**或余额告警（控制台有额度与账单入口）。程序被绕过了，这层还在。
- 注意：**DSH 和机器人共用同一个 key**，机器人的账单和 DSH 的账单混在一起；后台设的额度对两边同时生效，别设太死把自己的活也掐了。想分开算，给机器人单独申请一把 key。
- 定期看一眼后台用量曲线，对照 8.4 的记录找异常峰值。

### 8.6 建议的阈值（可调）

| 项 | 建议值 | 触发了怎么办 |
| --- | --- | --- |
| 单人每日 | 30 次 | 静默，或回一句「今天说太多啦」 |
| 单人冷却 | 15–30 秒 | 不回复，不入队 |
| 全局每日调用 | 200 次起步，看实际调 | 熔断，固定话术 |
| 日耗预警 | 观察一两周的真实数据再定 | Server酱 推送 |

### 8.7 待办

- [ ] `.env` 收紧：`MAX_TOKENS`、`HISTORY_LIMIT`、图片上限、两个白名单
- [ ] `bot.py` 加按人次数 + 冷却 + 全局日熔断
- [ ] `bot.py` 记 `usage.jsonl`，日报推到微信
- [ ] 输入截断与上下文预算
- [ ] DeepSeek 后台设额度 / 余额告警（或给机器人单独一把 key）
- [ ] 视情况把 `WEB_SEARCH` 改成按关键词触发

---

## 九、后续建议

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

---

## 十、记忆是怎么工作的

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

## 十一、掉线事故复盘与优化方案（2026-11-23）

### 两次掉线，两种不同的病

| | 2026-11-22 晚 | 2026-11-23 凌晨 |
| --- | --- | --- |
| 表现 | 服务活着、WS 连着、QQ 显示在线，但收不到消息 | 收到 `KickedOffLine`，账号被踢 |
| 根因 | QQ 客户端假在线（连接在，消息不进） | 腾讯风控下线 + 账号功能受限 |
| 处置 | 重启容器 + 重新登录 | 需本人完成身份验证后重新登录 |
| 性质 | 客户端 / 协议层不稳 | 平台侧安全限制 |

### 为什么会被检测出来

腾讯的判定是几层叠加，不是单看某一项：

1. **注入 / 完整性（致命）**：NapCat 往 QQ 进程注入代码，QQ 的完整性校验能看出来。安全中心原文就是「设备存在外挂或其他软件影响 QQ 正常使用」。
2. **设备指纹**：机房 IP（香港阿里云）、无头 Linux + Xvfb、设备名「未知设备」——真实用户不会长这样。
3. **行为特征**：秒回（没有思考、打字停顿）、不显示「正在输入」、深夜长期在线、作息不像人。

行为层可以调，注入和设备指纹这两关改代码过不去。

### 为什么掉线后没能自己恢复

NapCat 掉线时会内部重启 Worker，但重启命令**不带 `-q` 快速登录参数**，所以只能走扫码；没配 `NAPCAT_QUICK_PASSWORD` 就永远卡在二维码循环（这次 180 次）。

### 优化方案（按优先级）

**P0 · 掉了能知道（已实现 2026-11-23）**
- `/opt/qqbot/watchdog.py` + `qqbot-watchdog.timer`，每 1 分钟跑一次
- 检查项：NapCat 容器是否在跑、最近 3 分钟日志有无 `KickedOffLine` / `账号已离线`；qqbot 服务状态与 WS 连接
- 自动重启后仍异常 → Server酱 推送微信（冷却 30 分钟），同时写 `/opt/qqbot/alert.log`
- 不用 QQ 发告警（它自己就是坏的）
- 已知盲区：「假在线」识别不到，见「已知问题 · 已修」
- 等登录期间不再误报：QQ 没登回来时 OneBot 3001 没监听，看门狗会识别成「等待人工登录」，跳过 qqbot 检查、不重启、不告警（2026-11-23 10:45 修）

**P1 · 掉了能自动重登（已实现 2026-11-23）**
- 容器已带 `--env-file /opt/napcat/.quickpass`（`NAPCAT_QUICK_PASSWORD`）
- watchdog 检测到掉线 → `docker restart napcat`（冷却 10 分钟）
- 局限：被风控要求短信/扫码验证时仍会失败，只能人工

**P2 · 降低触发概率**
- 回复加随机延迟（1–5 秒，模仿打字）
- 发送前置「正在输入」状态
- 夜间设休息时段，不要 24 小时秒回
- 固定 IP、固定设备，别频繁重启 / 换登录方式
- 小号专用，不绑重要信息

**P3 · 长期**
- 这条路线本质是与腾讯检测对抗，随时可能再掉
- 若不能接受，考虑官方 QQ 机器人（形态是服务号，不像人）或其他平台

### 当前待办

- [x] 本人在手机 QQ 完成「前往验证」，解除功能限制（2026-11-23 07:19）
- [x] 重新登录 NapCat（WebUI 密码登录 + 新设备扫码验证）
- [x] 配 `NAPCAT_QUICK_PASSWORD`（`/opt/napcat/.quickpass`，600）
- [x] 加 watchdog（systemd timer，每分钟检查，掉线自动重启）
- [x] 配置告警 webhook（Server酱，`/opt/qqbot/watchdog.env`，07:27 实测推送成功）
- [ ] 视情况加随机延迟 / 输入状态

---

## 十二、更新记录（时间线）

### 2026-11-22 22:19 · 加识图

- 模型 `deepseek-chat` → `deepseek-flash`（`.env` 与代码默认值同时改）
- `bot.py` 新增 `image_segs` / `sniff_image_type` / `download_image` / `Bot.collect_images`
- 图片段优先用 `url`，没有就调 OneBot `get_image` 换一个地址；格式按文件头判断（PNG/JPEG/GIF/WebP）
- `max_tokens` 800 → 2000：Flash 默认先思考，800 会被 reasoning 吃光，`content` 返回空（08:01 又提到 3000）
- 新增可调项：`MAX_IMAGES`（默认 2）、`MAX_IMAGE_BYTES`（默认 8 MB）、`IMAGE_TIMEOUT`（默认 20 秒）
- 验证：本地伪造一条 OneBot 图片消息，走 `collect_images` → `call_llm` 全链路，模型认图并用人设回复；服务重启后日志出现 `已连接 OneBot`
- 回滚：`cp /opt/qqbot/bot.py.bak-20261122-221902 /opt/qqbot/bot.py`、`cp /opt/qqbot/.env.bak-20261122-221902 /opt/qqbot/.env`，然后重启

### 2026-11-22 23:38–23:52 · 私聊突然不回（假在线）

- `22:47` 之后私聊全部没有回应，用户 23:38 发的三条私聊服务器一条没收到
- 排查：`qqbot` 服务 active、WS 连接 ESTAB 且 13 秒前刚收过心跳、QQ 进程在、账号 good
- NapCat 日志：22:47 后一条私聊都没有，但群消息照常进（22:51 / 23:26 等），只是没 @ 所以不回
- `get_friend_list` 返回**好友数 0**（疑点，见「已知问题」）
- `get_recent_contact`：私聊最后消息停在 22:47，用户 23:38 的三条没进 QQ 本地
- 处置：23:48 重启 NapCat（快速登录 token 已失效）→ WebUI 密码登录 + 短信验证 → 23:51 恢复，积压消息补收
- 容器日志里出现过 `NativeCrashHandler` / `crash_files` 痕迹，推测客户端崩溃过，「假在线」大概率由此而来
- 结论：QQ 客户端假在线（连接在、消息不进），不是 bot 代码问题

### 2026-11-23 00:38–06:39 · 被腾讯风控下线

- `00:38:07` 收到 `[KickedOffLine] 你的账号当前登录已失效，请重新登录`，账号离线
- NapCat 自动重启 Worker 尝试重登，但重启时**没带快速登录参数**，只能走扫码
- `00:40–06:39` 每 2 分钟报一次 `Login Error, ErrType: 1 ErrCode: 3`，累计 **180 次**，始终无人扫码
- QQ 安全中心记录：
  - `00:26`「已登录设备风险提醒」，风险类型「设备存在外挂或其他软件影响 QQ 正常使用」，登录应用「QQ 桌面版-Linux」，设备「未知设备」，平台已对风险设备下线
  - `03:02`「QQ 功能限制提醒」，身份验证信息失效，部分功能受限
- 结论：**腾讯主动风控下线**，不是用户顶号，也不是 bot.py 的 bug

### 2026-11-23 07:17–07:27 · 恢复在线 + 加看门狗

- 用本人提供的小号密码配置 `NAPCAT_QUICK_PASSWORD`（`/opt/napcat/.quickpass`，600），重建容器
- 快速登录 token 仍失效 → 密码回退 → 腾讯要求新设备扫码验证 → 本人用手机 QQ 完成验证
- `07:19:51` OneBot WS 服务启动，积压消息补收；`07:20:34` bot 重连成功
- 新增 `/opt/qqbot/watchdog.py` + `qqbot-watchdog.service` / `.timer`（每分钟）：
  - NapCat 掉登录或容器挂了 → 自动 `docker restart napcat`（冷却 10 分钟）
  - qqbot 服务异常或没连上 WS → 自动 `systemctl restart qqbot`（冷却 5 分钟）
  - 自动重启后仍异常 → 告警（写 `alert.log` + Server酱 推送，冷却 30 分钟）
- 实测：手动停掉 qqbot → watchdog 1 秒内拉起并重连成功
- 注意：被风控要求短信/扫码验证时，自动重启过不去，只能告警等人
- 告警渠道：Server酱（`/opt/qqbot/watchdog.env`），2026-11-23 07:27 实测推送成功；冷却 30 分钟

### 2026-11-23 08:01 · 加联网搜索 + 时间注入

- 背景：问「今天天气怎么样」一概不知；更糟的是模型会把日期瞎编（实测答「今天8月4日」，实际 11 月 23 日）
- `bot.py` 新增 `now_text()`，每轮拼到 system prompt 末尾，带日期、星期、时分、时区
- 新增 `build_system(persona)`：人格 + 当前时间 + `[联网]` 提示，统一拼在 system
- `call_llm` 请求体加 `"tools":[{"type":"deepseek_web_search"}]` —— DeepSeek 内置联网工具，**服务端执行搜索**，业务层不需要「调模型 → 拿 tool_calls → 自己搜 → 回填」那套回路
- 顺带确认：`https://api.deepseek.com/v1/tools/search` 这个端点**不存在**（探测返回 400），官方正路是内置工具
- `max_tokens` 2000 → 3000（`MAX_TOKENS` 可调）：带搜索时 reasoning 明显变长，2000 容易被吃光
- 新增 `WEB_SEARCH=1` 开关（写进 `.env`），设 `0` 即关闭联网
- **踩到的坑**：只挂 `tools` 不够。人格里写着「真不懂就老实说不确定」，模型于是直接回「天气我不太确定呢」，根本不调工具。补了 `[联网]` 提示、明确「查实时信息不算硬装懂」，才稳定触发
- 实测（带完整人格）：
  - 「今天几号呀，外面天气怎么样」→ 答「2026 年 11 月 23 号，星期一」，搜到天气后主动反问「你在哪个城市」，4–6 秒
  - 「在干嘛呢」→ 不触发搜索，2.9 秒，人格正常
- 注意：服务器 IP 在香港，模型默认按香港搜；没配城市时它会先报香港再反问。要更准可后续加 `DEFAULT_CITY`
- 回滚：`cp /opt/qqbot/bot.py.bak-20261123-080102 /opt/qqbot/bot.py && sudo systemctl restart qqbot`

### 2026-11-23 08:20 · 纳入 GitHub 版本管理

- 本机 `/root/workspace/qqbot` 建为 git 仓库，首次提交 `bot.py` / `watchdog.py` / `persona.txt` / `DEPLOY.md`
- 远程：`git@github.com:olysad/olysad-qqbot.git`（私有），推送 `main`
- 补 `README.md`、`.env.example`；`.gitignore` 排除 `.env`、`dsh_ecs`、`memory/`、图片
- `DEPLOY.md` 脱敏：公网 IP、QQ 号、OneBot token、WebUI token 换成占位符；完整版留在本机工作区
- 验证：远程 `main` 与本地一致，仓库内 `grep` 无敏感串残留
- 注意：以后改服务器代码，先 `scp` 回 `/root/workspace/qqbot` 再提交；服务器上那份不会自动同步

### 2026-11-23 08:25 · 本地文件归位

- 根目录的 `QQ机器人-部署工作报告.md` 移入 `qqbot/DEPLOY.full.md`（完整版，已 gitignore）
- `dsh_ecs` 私钥移入 `qqbot/`，根目录不再散落机器人相关文件
- 根目录重复的 `watchdog.py` 删除（与仓库内版本 md5 一致）
- 新增 `.env.local`（600，gitignore）存真实 IP / QQ 号 / token，代替文档里的明文
- 新增 `publish.sh`：从 `DEPLOY.full.md` 脱敏生成 `DEPLOY.md`，检查残留后提交推送

### 2026-11-23 09:05 · 补「费用风险与限额方案」一节

- 用户提出最担心的是 API 账单被群友刷爆，要求把这件事写进文档，方便以后及时处理
- 新增第 8 节「费用风险与限额方案」，原来的八～十一顺延为九～十二；文中对章节的引用同步改了编号
- 内容：现状（`bot.py` 里一处限额都没有，逐条列明）、钱花在哪、十分钟就能做的降耗、该加的四道闸、看账与熔断、待办勾选清单
- 只改文档，没动 `bot.py`；代码什么时候改，等用户确认后再照着那节做

### 2026-11-23 09:29 · 再次被风控下线，事故复盘

- `09:29:10` NapCat 日志 `[KickedOffLine]`，`09:29:19` 内部重启 Worker，走二维码
- `09:30:56` 看门狗推送告警
- 容器没崩：`Restarts=0`，是看门狗执行的 `docker restart`；内存正常，无 OOM
- 距上一次（`00:38`）不到 9 小时，触发频率明显变高

### 2026-11-23 09:58–10:05 · 修「重启丢 -q 自动登录」问题

**根因（查证，不是推测）**

1. 镜像 entrypoint 第 242–243 行：`if [ -n "${ACCOUNT}" ]` 才执行 `gosu napcat /opt/QQ/qq --no-sandbox -q $ACCOUNT`。`-q` 不是写死在脚本里，而是**完全依赖环境变量 `ACCOUNT`**。
2. `docker restart` 不会重新读 `--env-file`，所以只要容器重启过一次，`ACCOUNT` 就不在环境里，entrypoint 走 `else` 分支，连 `-q` 都没有。
3. NapCat 内部「账号已离线，正在重启 Worker」时重拉 QQ 进程，**完全绕开 entrypoint**，只能靠 `NAPCAT_QUICK_ACCOUNT` 或 WebUI 自动登录配置兜（`napcat.mjs:87701`）。

**改动**

- 新增 `/opt/napcat/.account`（600，一行 `ACCOUNT=QQ号`），账号从配置文件读，**不写死在代码里**
- 新增 `/opt/napcat/run.sh`（容器入口包装，挂载到 `/opt/napcat/run.sh`），按 `NAPCAT_ACCOUNT_CONF` → `docker inspect` → `.quickpass` 的顺序找账号，找不到就报错退出，**不再静默退化成二维码**
- 容器改为 `--entrypoint /opt/napcat/run.sh` 启动
- `watchdog.py` 的 `docker restart` 换成按固定参数重建容器（`restart_napcat()`），保证每次启动都带 `ACCOUNT`；命令用参数列表不走 shell；`main()` 改成 NapCat 正常时继续查 qqbot，NapCat 异常时跳过 qqbot 检查
- 旧版备份：`/opt/qqbot/watchdog.py.bak-20261123-1000`

**验证**

- `read_account()` 返回 `<QQ号>`
- 重建后容器内进程确认：`/opt/QQ/qq --no-sandbox -q <QQ号> [account] ...`，`-q` 已经带上
- 手动跑 `watchdog.py` 一轮，`rc=0`，不再误报「入口不是 run.sh」

**遗留问题**

- ~~**`NAPCAT_QUICK_PASSWORD` 回退登录报「账号或密码不正确」**~~：2026-11-23 10:45 查明是日志交错把账号显示成了 `[account]`，**密码本身没错**；真正的拦路虎是腾讯的新设备/验证码验证，密码回退过不去。详见本时间线 10:45–10:50 那一节
- 密码回退失败后，NapCat 每 2 分钟报一次 `Login Error` 并发新二维码，目前只能靠人工登录
- Docker 守护进程会把 `docker run` 的调用方连接占住，从 ssh 里跑会卡到 `timeout`，watchdog 里已经用 `subprocess.run` + `start_new_session=True` 规避

### 2026-11-23 10:20–10:21 · 人工登录恢复

- 扫码登录这条路在**单设备**场景下走不通：QQ 明确提示这类二维码不支持从相册识别，必须有另一块屏幕；`txz.qq.com` 解码链接实测 302、页面白屏，也不可用
- 最终由用户在 WebUI 上人工登录恢复，`10:20:31` OneBot 服务启动，`10:21:31` bot 重连成功（`ESTAB`），正常收发
- 期间 bot 报的 `did not receive a valid HTTP response` 是登录前的旧连接，不是 token 问题；两边 token 已核对完全一致
- 顺带确认：账号已能重启后自动带 `-q`，但**扫码二维码不能代替人工**，无第二块屏幕时只能靠密码回退或人工 WebUI 登录

### 2026-11-23 10:45–10:50 · 查清「账号或密码不正确」+ 修看门狗误报

**背景**：用户在 10:44 收到 Server酱 告警「qqbot 自动重启后仍异常：qqbot 未连上 OneBot WS」（10:18:33）。查完发现是两个独立问题。

**问题一：看门狗把「等登录」误报成「qqbot 坏了」（已修）**

- 现象：`10:02` / `10:08` / `10:13` / `10:18` 四条告警全是同一句话
- 根因：QQ 没登录上时 NapCat 的 OneBot 3001 端口**根本没在监听**，`bot.py` 连 `127.0.0.1:3001` 必然报 `did not receive a valid HTTP response`；`check_qqbot()` 只看 `ss | grep 3001`，于是判成 qqbot 异常 → 重启 qqbot（没用）→ 5 秒后再查还是没连上 → 告警。qqbot 每次重启后重连退避从 2s 翻倍到 60s，也加重了这个现象
- 改动（`/opt/qqbot/watchdog.py`）：
  - 新增 `napcat_logs()`、`_started_after_login()`、`napcat_waiting_login()`
  - `hit` 判定看**整份容器日志的最后一次**登录事件，不看「最近 3 分钟」窗口（安静在线时窗口是空的，会误判）
  - `check_napcat()` 增加一种情况：容器在跑、没掉线，但 OneBot 起不来且日志在刷 `Login Error` → 判「登录失败，需要人工验证」，只告警一次，**不再拿没用容器重启去试**
  - `main()`：NapCat 还卡在登录流程里时，跳过 qqbot 检查、不重启、不告警，只记一笔日志
- 踩的坑（记下来免得再犯）：`max((i for i, l in enumerate(logs) if ...))` 里 `logs` 是字符串，`enumerate` 是**逐字符**遍历，函数一直返回 `False`。必须 `logs.splitlines()` 再枚举
- 验证：用真实日志 + 5 种模拟场景（掉了没登回来 / 掉了后登录成功 / KickedOffLine 后没登录 / 安静在线窗口为空 / 从来没起来过）逐一对过，结果全部正确；部署后定时器连跑两轮全程静默
- 旧版备份：`/opt/qqbot/watchdog.py.bak-20261123-1050`

**问题二：「账号或密码不正确」不是密码错（已定位，未改动容器）**

关键证据，`09:58:38` 的启动日志：

```text
[error] 快速登录失败，未找到该 QQ 历史登录记录，将尝试密码回退登录
[info]  检测到 NAPCAT_QUICK_PASSWORD，已在内存中计算 MD5 用于回退登录
[info]  正在尝试密码回退登录  [account]
[info]  正在密码登录  [account]
[error] 密码回退登录失败： 账号或密码不正确，请重新输入。
```

- 账号那一栏是**字面量 `[account]`**，不是 QQ 号。`09:58:38` 的启动输出 `[account] 交给 entrypoint，账号` 和 `[account] 从配置文件读到账号` 两段交错在了一起——`run.sh` 里 `get-account()` 的 `LOG` 走 stderr、`echo` 走 stdout，两路同时写进 docker 日志时把彼此切开了
- 容器环境变量是对的（`ACCOUNT=<QQ号>`），所以入口没丢账号；但 NapCat 拿 `[account]` 去登，当然是「账号或密码不正确」——**密码本身大概率没错**
- 后续三次密码登录（`10:11:39` / `10:18:38`）账号都是正确的 `<QQ号>`，密码被接受，卡在 `需要验证码` → `result: '140022010'` → `验证码登录后需要新设备验证`
- 结论：`140022010` / `新设备验证` 是腾讯对机房 IP + 新设备的风控要求，必须真人在手机 QQ 点确认；**密码回退即使完全修好也过不去这一关**
- 没有改 `run.sh` 或容器：重新 `docker run` 会登出当前登录态，而 10:20 刚人工登回来，不值得为一个已知过不去的验证门去冒险
- 如需重启容器，建议顺手把 `run.sh` 的 `LOG()` 改成 `>&2`，避免日志再交错

**仍未解决**

- 掉线后无法自愈：密码对了，卡在短信/新设备验证，只能人工
- `webui.json` 的 `autoLoginAccount` 为空，人工登录恢复不受影响，但可以考虑填上 QQ 号

### 2026-11-23 10:54–11:06 · 「假在线」排查、修 run.sh、密码登录恢复

**现象**：用户反馈群里 @ 它没反应；用户手机 QQ 显示该账号「已登录 Linux 设备」，但服务器这边一条新消息都收不到。

**排查：逐层定位，断在「腾讯服务器 ↔ Linux 客户端」这一段**

| 层 | 探测 | 结果 |
| --- | --- | --- |
| 手机 → 腾讯 | 用户手机 QQ 显示「已登录 Linux」 | ✓ 握手完成了 |
| 腾讯 → 客户端 | `get_status` / `get_login_info` | 均为 ok，`online: True, good: True`，显示在线 |
| 收消息 | `docker logs` 里 `接收 <-` | 10:27:28 之后 0 条 |
| 发消息 | `send_group_msg` 到 MOTHER BASE | **`failed` / retcode `1200`**，NapCat 报 `result: 1006514 网络连接异常` / `EventChecker Failed: NodeIKernelMsgService/sendMsg` |
| 翻历史 | `get_group_msg_history` | ok，能翻到，但最晚也是 10:27:28（读本地库，不走网络，所以「能翻历史」不能证明链路正常） |
| 拉会话 | `get_recent_contact` | ok，4 个会话 |
| bot ↔ NapCat | WS `ESTAB`，心跳 `lastrcv` 持续更新 | ✓ 通的 |
| bot ↔ DeepSeek | 出网正常（401 是没带 key 的正常响应） | ✓ 通的 |

另外 `10:54:36` 出现 16 条 `FetchRkey 失败 Cannot read properties of undefined (reading 'rkeyList')`，只在那一秒出现，怀疑是查询群历史触发的，之后再没复现。

**结论**：这是一次**「假在线」**——登录握手、在线状态、查历史都正常，但真正收发消息的通道是死的。和 11-22 晚那次同病：**状态与通道是两回事**。属于 NapCat 这条注入式路线本身的脆弱点，不是 `bot.py` 的问题。

**处置**

1. `10:58` 用看门狗的安全重建方式重建容器（带 `ACCOUNT`，备份了 `watchdog.state` 和容器日志到 `/tmp/napcat-before-restart-1058.log`）
2. 重建后暴露了老问题：`-q` 后面是 **字面量 `[account]`**，密码回退报「账号或密码不正确」
3. `11:00` 修 `run.sh`，**一行**：`LOG() { echo "[account] $*" >&2; }`
4. 重建后确认 QQ 进程命令行变成 `/opt/QQ/qq --no-sandbox -q <QQ号>`，密码回退**通过了账号+密码**，卡在 `需要验证码`
5. `11:03–11:05` 开 SSH 隧道（`-L 127.0.0.1:6099`）在用户手机上打开 WebUI，用户完成密码登录 + 短信验证码
6. `11:05:15` bot 重连 OneBot；积压消息补收 12 条；`11:06:18` 群聊 @ 已正常回复

**根因（`run.sh` 的 `[account]`）**

```bash
LOG() { echo "[account] $*"; }              # 打到 stdout
v=$(read-account-conf ...)
[ -n "$v" ] && { LOG "从配置文件读到账号"; echo "$v"; return 0; }
```

`get-account()` 整个函数被 `ACCOUNT=$(get-account)` 捕获，`LOG` 打的字**进了 stdout**，跟返回值一起被当成账号。所以 `ACCOUNT` 变成 `[account] 从配置文件读到账号` 这类脏值，透传给 QQ 的 `-q`。改成 `>&2` 后，命令替换只拿到干净的 `<QQ号>`。

> 教训：**函数里凡是给人看的日志，一律走 stderr**；如果这个函数可能被 `$(...)` 捕获，stdout 只能留返回值。

**遗留 / 注意**

- **快速登录记录已失效**（「你的用户身份已失效」），所以每次重建容器都要走密码登录，**必然卡短信验证码，必须人工**。这是机器人在掉线后无法自愈的直接原因
- 验证码登录这一步无法自动化：需要用户在手机 QQ 完成，或由人开隧道在 WebUI 完成
- WebUI 隧道用完即关，不常驻
- 备份：`run.sh.bak-20261123-1100`（改前）、`watchdog.state.bak-20261123-1058`、`watchdog.py.bak-20261123-1108`
- 11:08 顺手修掉告警文案重复：`check_napcat()` 的 reason 里已经有「需要人工登录验证」，`main()` 外层又拼了一遍，推出去的告警成了「…需要人工登录验证，需要人工登录验证」。改成含「人工」就只拼一次
- 11:00 重建后 `qqbot` 那段时间一直报 `did not receive a valid HTTP response`，是同一次假在线期的正常表现，登录成功后自行恢复
