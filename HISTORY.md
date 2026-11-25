# 更新记录（时间线）

> 从 `DEPLOY.full.md` 拆出（2026-11-23）。按时间顺序记录每次改动、踩的坑和回滚方式。
> 影响决策的结论已经提炼进 [DEPLOY.md](DEPLOY.md) 和 [INCIDENTS.md](INCIDENTS.md)，这里留完整过程备查。

## 更新记录（时间线）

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

- 本机 `/root/workspace/olysad/qqbot` 建为 git 仓库，首次提交 `bot.py` / `watchdog.py` / `persona.txt` / `DEPLOY.md`
- 远程：`git@github.com:olysad/olysad-qqbot.git`（私有），推送 `main`
- 补 `README.md`、`.env.example`；`.gitignore` 排除 `.env`、`dsh_ecs`、`memory/`、图片
- `DEPLOY.md` 脱敏：公网 IP、QQ 号、OneBot token、WebUI token 换成占位符；完整版留在本机工作区
- 验证：远程 `main` 与本地一致，仓库内 `grep` 无敏感串残留
- 注意：以后改服务器代码，先 `scp` 回 `/root/workspace/olysad/qqbot` 再提交；服务器上那份不会自动同步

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

### 2026-11-23 12:32–13:00 · 假在线复活尝试、LLBot 试装与撤回、服务器瘦身

**起因**：12:32 用户在群里连发「大肥鱼还在不在」「大肥鱼！！！」，机器人一声不吭。查下来 NapCat 进程、OneBot 端口、qqbot 的 WS 连接全都正常，但 11:47 之后 NapCat 再没收到过任何消息（连「正在输入」都没有）——又一次**假在线**，看门狗全程无告警（它只看容器在不在、登录态、WS 连接，这三样此刻都正常）。

**试 LLBot（LuckyLilliaBot）**

- 用户想换更稳的协议端。查证：LLBot v8 起有「纯协议无头模式」，Docker 不再依赖 QQ 客户端（`LuckylilliaDev/LuckyLilliaBot` v8.0.9 release）。
- 拉 `linyuchen/pmhq` + `linyuchen/llbot`，自建 `llbot-net` 网络、`llbot-qq` 卷、`/opt/llbot/llbot_config/config_<QQ号>.json`（WebUI 3099，OneBot ws-server 3001，token 与现有一致）。
- 停掉 NapCat（改名 `napcat-old-1123-1244`）后启动两容器，pmhq 健康接口正常，但 llbot 日志卡在：**「auth_token 未配置：请到 https://auth.luckylillia.com 获取 Auth Token」**。
- 用户打开该站点，显示 **「新用户注册已关闭」**，只剩 GitHub / 微信登录。**没有已有账号就拿不到 token，这条路走不通。**

- 停 `llbot` / `pmhq`，把 `napcat-old-1123-1244` 改回 `napcat` 并启动，12:45:17 快速登录失效 → 密码回退 → 卡短信验证码。
- 用户通过 WebUI 完成密码登录后，container 日志 `12:56:08 密码回退登录成功`，qqbot 侧 `12:56:15 已连接 OneBot ws://127.0.0.1:3001`。
- 用 `get_login_info` / `get_friend_list` / `get_group_list` 实测均 `ok 0`（好友 2、群 2），确认不是假在线。

**手机怎么开 WebUI（这次绕了远路，记住这个）**

- 一开始试图把 6099 用 socat 转发到公网 16099，结果外部访问 `<服务器IP>:16099` 一律 `ERR_CONNECTION_TIMED_OUT`，服务器本机 curl 也 000（疑似腾讯云安全组未放行），已停掉转发并清理 `napcat-webui-fwd` 服务。
- 正确做法就是文档里那条：**在本机（手机 proot 环境）开 SSH 隧道**，手机浏览器访问 `127.0.0.1:6099`：

```bash
cd /root/workspace/olysad/qqbot
nohup ssh -i ./dsh_ecs -N -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=30 -L 127.0.0.1:6099:127.0.0.1:6099 \
  ubuntu@<服务器IP> >/tmp/tunnel.log 2>&1 &
```

- 注（2026-11-25）：私钥已迁到 `../server/dsh_ecs`，上面命令里的 `./dsh_ecs` 已失效；现在直接用 `/root/workspace/server/connect.sh`。
- WebUI token：`<WebUI-Token>`（`.env.local` / `/opt/napcat/config/webui.json`）。
- WebUI 的密码登录页点「登录」后若弹「密码回退需要验证码，请在 WebUi 中继续完成验证」，点「确定」会进到 NapCat 管理界面，再在「快速登录 / 密码登录 / 扫码登录」里按需切换。

**服务器瘦身（磁盘 17G → 11G，Docker 7.65G → 2.16G）**

- 删容器：`llbot`、`pmhq`、`lagrange`（Exited 3 天，V2 空跑）、`napcat-old-1123-1244`
- 删镜像：`linyuchen/llbot`、`linyuchen/pmhq`、`ghcr.io/lagrangedev/lagrange.milky:main`、`soulter/astrbot:latest`（2.85G，无任何容器 / 配置引用，疑为早前试用残留）
- 删网络 / 卷：`llbot-net`、`llbot-qq`
- 删目录：`/opt/llbot`、`/opt/lagrange`、`/opt/qqbot/__pycache__`
- 备份只留最新一份：`bot.py.bak-20261123-080102`、`watchdog.py.bak-20261123-1108`、`run.sh.bak-20261123-1100`；删掉更早的 `.bak-*` 与 `.env.bak-*`、`watchdog.state.bak-*`
- **保留**：`napcat` 容器与其数据 `/opt/napcat`（264M，删了要重登重配）、`/opt/qqbot` 全套代码与 `memory/`

**结论**

- LLBot 无头模式因注册关闭暂时不可用；等它重新开放注册再试。
- 「假在线」老问题依旧：看门狗看不出。若要补，方向是让 qqbot 定期主动发一条 `get_status` / `get_recent_contact`，比对历史上报是否停滞，而不是只看连接。

### 2026-11-23 13:00–13:06 · 看门狗 v2：分场景 + 熔断 + 自发私聊探针

参考 `wjy2468/napcat-guardian` 的实践（第三方维护者踩坑记录）重写了 `watchdog.py`。

**为什么改**

- v1 的问题是：不管什么毛病（被踢 / 等登录 / 假在线 / 网络断流）都走「重建容器」。被踢时重建反而作废登录票据；等登录时重启纯属空转；而真正的假在线它反而发现不了——下午 12:32 那次就是这么漏的。
- 社区有大量「越挂越容易被踢、最后账号被冻」的案例，都是守护脚本反复重启形成的「重启风暴」。

**改动**

1. **先诊断再下手**（`diagnose()` 返回场景）：
   - `ok` / `not_running` / `network`（断流）→ 重建容器
   - `kicked`（日志有 `KickedOffLine`）→ **不动它**，先给 NapCat 自己快速登录 5 分钟，超时才推「需要人工登录」
   - `wait_login`（Login Error 循环 / 还没登）→ 不重启、不告警，只记一笔
   - 判断顺序：先看最近一次 OneBot 有没有起来，没起来再分「被踢」和「等登录」
2. **熔断**：同一事件最多自动救 1 次（`MAX_RECOVER`），失败后 `RECOVER_CIRCUIT`（2 小时）内不再碰容器。
3. **夜间静默**：02:00–07:00 不自动抢救，等人。
4. **自发私聊探针**：每 10 分钟给机器人自己发一条私聊（内容从 `KA_POOL` 随机挑）。
   - 这是唯一能发现假在线的办法：连接死掉时 `get_status` 仍报 online，但发送会返回 `status=failed` / `1006514`
   - 距上次真实发送不足 10 分钟就不发，有人聊天时不打扰
   - 连续失败 3 次才判定假在线，避免网络抖动误判
5. **告警按类型冷却**，不再一个冷却窗口卡住所有告警。

**NapCat 侧：开了本地 HTTP API**

- `onebot11_<QQ号>.json` 加了 `httpServers`：只绑 `127.0.0.1:3000`，token 与 WS 相同（备份 `onebot11_<QQ号>.json.bak-20261123-1301`）
- **踩坑**：这个版本的 NapCat，HTTP 头的 `Access-Token` 时灵时不灵（同一条命令有时 ok 有时 token verify failed），但 **`?access_token=` query 参数每次都对**，所以看门狗用 query 传 token
- **踩坑**：宿主机直连 `127.0.0.1:3000` 会被 docker-proxy 直接 reset，所以看门狗用 `docker exec napcat curl ...` 在容器内部调

**验证**

- 真实探针：`send_private_msg` 返回 `message_id`，是真实协议活动
- 9 个场景离线回归全通过：正常 / 假在线未到阈值 / 假在线恢复 / 刚被踢 / 被踢超时告警 / 等登录静默 / 断流恢复 / 夜间拒绝 / qqbot 异常
- 线上实跑：`诊断：ok`，探针 `probe_fail=0`

**回滚**

```bash
sudo cp /opt/qqbot/watchdog.py.bak-20261123-1305 /opt/qqbot/watchdog.py
```

**未做 / 后续**

- 「被踢后直接全量重启」这条没有照抄：guardian 的实测表明 NapCat 的重启顺序要按它的具体版本调，我们先观察 v2 的表现，再决定要不要动
- 主动续期（登录满约 100 分钟主动重启）没有做：guardian 实测这条路在 worker 重启后会直接掉到扫码，比被踢更糟

### 2026-11-23 13:39–14:00 · 再次被踢 + 告警冷却 bug（自己引入的）

**13:39:09 第二次被踢**

- 日志：`[KickedOffLine] 你的账号当前登录已失效`，13:39:12 Worker 重启，13:39:18 **没有 `-q` 指令，退化成二维码登录** → 老问题原样复现
- 用户在手机 QQ 重新登录时**没有收到任何账号受限提示** → 不是封号，更像「同一账号在别处登录」把 PC 侧顶下线
- 时间线可疑点：13:38:08 正好是**探针自己发出的私聊**（`（尾巴晃了晃）`），20 秒后被踢。**因果关系未证实**
- 结论：探针虽能发现假在线，但可能加速被踢；是否保留待定（建议加开关默认关）

**告警冷却失效（v2 引入的 bug）**

- 现象：13:44 起每分钟推一条「NapCat 被踢下线」，直到用户 13:51 截图
- 根因：`main()` 开头 `load_state()` 拿一份快照，结尾整份写回；`send_alert()` 写入的 `last_alert_kicked` 被快照里的旧值 0 覆盖
- 修的过程踩了两次：
  1. 先改成「合并写」（读盘 → update → 写），但旧快照里**也有** `last_alert_kicked=0`，照样覆盖 —— 合并方向搞反了
  2. 再加「冷却键以盘上为准」保护，但 `guard` 在合并**前**取值，保护的是旧值，又把它盖了回去
- 最终方案：`save_state(state, merge=...)`
  - `merge=True`：只覆盖传入的键（`send_alert` 用）
  - `merge=False`：整份替换，但**先取盘上的 `last_alert_*` 保留，再写**（顺序不能反）
  - 全程 `fcntl.flock` 文件锁 + `os.replace` 原子写
- 验证：真机连续跑两次巡检，第二次输出「告警冷却中，跳过」

**教训**

- **状态文件别让「旧快照」整份回写**：要么每次写前重读，要么只写增量的键。
- 守护脚本自己出错时，比它守护的东西还吵。改完必须跑「连续两次巡检」看冷却是否生效。

**当前状态（14:00）**

- 机器人**仍未登录**（13:39 掉线后没救回来），需人工 WebUI 登录
- 看门狗 v2 已部署（含冷却修复），诊断正确：`kicked`
- 探针本次实际发了两条（13:28:02、13:38:08），都成功

### 2026-11-23 14:30 · 停用并归档

- 用户决定停掉 QQ 机器人，服务器腾出来做别的用途。
- 本地代码与文档已在 `79e1505` 提交，打标签 **`v1-final`** 并推送。
- 服务器侧：停用 `qqbot`、`qqbot-watchdog.timer`、`napcat` 容器，并设为开机不自启；数据目录 `/opt/napcat`、`/opt/qqbot` 保留（不删），需要时能原样拉起来。
- 复活的步骤见 DEPLOY「日常维护」；如果要彻底清掉，删 `/opt/napcat`、`/opt/qqbot` 和 Docker 里的 `napcat` 容器即可。

### 2026-11-24 14:00 · 归档并进仓库，撤销两个文件夹

- 原来的 `qqbot-archive/` 独立目录整个移进 `qqbot/archive/`，仓库外不再有第二个项目目录。
- `.gitignore` 加 `/archive/`：两个 tar.gz（含 QQ 登录态和 `.env` 真实密钥）仍然一个字节都不上传，远程仓库保持归档状态。
- 新增 `archive/restore.sh`：本机没 docker，只把归档铺回 `/opt/qqbot`、`/opt/napcat` 并自检；已存在的文件默认不覆盖。
- 回滚：把 `archive/` 移回 `../qqbot-archive/`、从 `.gitignore` 删掉那行即可。

### 2026-11-25 · 删除 archive，放弃复活

- 用户决定：这台服务器改做 B 站虚拟主播（`../olysad-bilibili`），QQBot 不再复活。
- 删除 `qqbot/archive/` 整个目录：`napcat-data.tar.gz`（180M，含 QQ 登录态）、`napcat-inspect.json`、`qqbot-code.tar.gz`、`restore.sh`、`README.md`。
- 项目体积 181M → 1.4M。代码本身仍在 git（标签 `v1-final`）与工作区 `bot.py` / `watchdog.py` 里，只是**没有登录态数据了**。
- 文档同步：`DEPLOY.md` / `DEPLOY.full.md` 的状态改为「已停用并彻底删除」，目录树去掉 `archive/` 一行。
- 不可回滚：`napcat-data.tar.gz` 是复活唯一的登录态来源，删掉即作废。
