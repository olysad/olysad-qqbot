#!/usr/bin/env python3
"""QQ 机器人看门狗 v2（2026-11-23 重写）。

和 v1 的区别，都是为了「别把自己送进风控」和「能发现假在线」：

1. 先分场景，再对症下手（v1 是不管什么毛病都重建容器）：
   - 断流   ：日志有 1006514 / 网络连接异常，没有 KickedOffLine → 重启容器复活连接
   - 假在线 ：自发私聊探针 status=failed（连接看着在，实际收不进发不出）→ 重启容器
   - 被踢   ：日志有 KickedOffLine → **不动它**，先给 NapCat 自己快速登录的机会，
              确认救不回来才报「需要人工登录」
   - 等登录 ：OneBot 一直没起来 → 不重启、不告警，只记一笔
2. 熔断：一个掉线事件只自动救一次（MAX_RECOVER=1），失败就停下来等人。
   社区大量「越挂越容易被踢、最后被封」的案例，都是守护脚本反复重启搞出来的。
3. 探针：OneBot 本地调用（get_status 等）不走腾讯服务器，**不能保活**；
   只有真实消息才有协议活动。所以每 10 分钟给机器人自己发一条私聊，
   既保活，又能在连接死掉时立刻发现（响应 status=failed）。
   只在「10 分钟内没有任何真实收发」时才发，有人聊天时不打扰。
4. 夜间静默（02:00–07:00）：风控高发时段不自动抢救，只记录。

由 systemd timer 每分钟触发一次。
"""
import fcntl
import json
import os
import random
import re
import subprocess
import time
import urllib.request
from datetime import datetime

STATE_FILE = "/opt/qqbot/watchdog.state"
ALERT_LOG = "/opt/qqbot/alert.log"
ENV_FILE = "/opt/qqbot/.env"

NAPCAT_RESTART_COOLDOWN = 600   # 两次「重启容器」之间至少 10 分钟
QQBOT_RESTART_COOLDOWN = 300    # qqbot 服务重启冷却
ALERT_COOLDOWN = 1800           # 同一类告警 30 分钟内不重复
MAX_RECOVER = 1                 # 一个事件最多自动救几次（别调大）
RECOVER_CIRCUIT = 7200          # 救失败了，2 小时内不再碰容器
KICK_GRACE = 300                # 被踢后先给 NapCat 自己快速登录的时间
RECOVER_SETTLE = 45             # 重启后等它起来的秒数

PROBE_INTERVAL = 600            # 探针间隔 10 分钟
PROBE_IDLE = 600                # 距上次真实收发不足这么久就不发探针
PROBE_MAX_FAIL = 3              # 连续探针失败几次才判假在线

NIGHT_QUIET = (2, 7)            # 02:00–07:00 不自动抢救

NAPCAT_NAME = "napcat"
NAPCAT_IMAGE = "mlikiowa/napcat-docker:v4.18.42"
NAPCAT_RESTART_POLICY = "always"
NAPCAT_PORTS = ["3000", "3001", "6099"]
NAPCAT_UID = "1000"
NAPCAT_GID = "1001"

# 探针发出去的私聊内容，随机挑一句，别像机器人在自言自语
KA_POOL = [
    "（伸个懒腰）我在的。",
    "（看护一下自己）嗯，还活着。",
    "（尾巴晃了晃）",
    "（轻轻应一声）在呢。",
]


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def sh(cmd, timeout=90):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[watchdog] command error: {e!r}"


def env_value(key):
    """从 /opt/qqbot/.env 读一个值（watchdog 以 root 跑，直接读文件）。"""
    try:
        with open(ENV_FILE) as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
    except Exception:
        pass
    return os.environ.get(key, "")


def napcat_one(q, default=""):
    out = sh(f"docker inspect -f '{q}' {NAPCAT_NAME} 2>/dev/null").strip()
    return out if out and not out.startswith("[watchdog]") else default


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


STATE_LOCK = os.path.join(os.path.dirname(STATE_FILE), ".watchdog.state.lock")


def save_state(state, merge=False):
    """读盘 → 合并 → 原子写，全程持文件锁。

    merge=True  ：只覆盖传入的键，盘上其余的键原样保留（给「单独记一件小事」用，比如告警冷却）
    merge=False ：整份替换，但**冷却键（last_alert_*）永远以盘上为准**——
                  这类键只由 send_alert() 自己维护，别人手里的旧快照不许把它冲回去。

    为什么这里要特别小心（2026-11-23 13:39 事故）：
    main() 开头会 load 一份 state 拿在手里，结尾再整份写回。send_alert() 如果也用这份旧快照
    去写，冷却时间戳就会被「last_alert_kicked=0」覆盖掉，于是每分钟一条告警。
    所以 send_alert() 必须用 merge=True 单独写，并且不碰调用方的 state。
    """
    try:
        with open(STATE_LOCK, "a+") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            disk = load_state()
            if merge:
                disk.update(state)
            else:
                # 整份替换，但冷却键（last_alert_*）不能跟着旧快照一起被写回去：
                # 调用方手里的快照可能是几分钟前读的，early 的 0 会把冷却冲掉。
                keep = {k: v for k, v in disk.items() if k.startswith("last_alert")}
                disk = state
                disk.update(keep)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(disk, f)
            os.replace(tmp, STATE_FILE)
    except Exception as e:
        log(f"保存状态失败: {e!r}")


# ---------------------------------------------------------------- 账号与容器

def read_account():
    """自动登录账号：配置文件优先，其次容器创建参数。"""
    for path in ("/opt/napcat/.account", "/opt/napcat/.quickpass"):
        try:
            with open(path) as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    if k == "ACCOUNT" and v.isdigit():
                        return v
        except Exception:
            pass
    env = sh(f"docker inspect -f '{{{{range .Config.Env}}}}{{{{println .}}}}{{{{end}}}}' {NAPCAT_NAME} 2>/dev/null")
    for line in env.splitlines():
        k, _, v = line.strip().partition("=")
        if k == "ACCOUNT" and v.isdigit():
            return v
    return ""


def restart_napcat():
    """按固定参数重建容器（docker restart 不重读 --env-file 会丢 ACCOUNT）。返回 (ok, msg)。"""
    account = read_account()
    if not account:
        return False, "找不到自动登录账号（/opt/napcat/.account 里没有 ACCOUNT=），未重启"

    for _ in range(15):
        status = napcat_one("{{.State.Status}}", "missing")
        if status in ("running", "exited", "created", "missing"):
            break
        time.sleep(2)

    args = ["docker", "run", "-d", "--name", NAPCAT_NAME,
            "-e", f"NAPCAT_GID={NAPCAT_GID}", "-e", f"NAPCAT_UID={NAPCAT_UID}",
            "-e", "TZ=Asia/Shanghai", "-e", f"ACCOUNT={account}",
            "--env-file", "/opt/napcat/.quickpass",
            "-v", "/opt/napcat/config:/app/napcat/config",
            "-v", "/opt/napcat/qq:/app/.config/QQ",
            "-v", "/opt/napcat/.account:/opt/napcat/.account:ro",
            "-v", "/opt/napcat/run.sh:/opt/napcat/run.sh:ro"]
    for p in NAPCAT_PORTS:
        args += ["-p", f"127.0.0.1:{p}:{p}"]
    if napcat_one("{{.HostConfig.RestartPolicy.Name}}") != NAPCAT_RESTART_POLICY:
        args.append(f"--restart={NAPCAT_RESTART_POLICY}")
    args += ["--entrypoint", "/opt/napcat/run.sh", NAPCAT_IMAGE]

    sh(f"docker rm -f {NAPCAT_NAME}", timeout=120)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=180,
                           stdin=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        return False, f"重建容器失败：{e!r}"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0:
        return False, f"重建容器失败（rc={r.returncode}）：{out[:200]}"
    log(f"napcat 已按带 ACCOUNT={account} 的参数重建：{out[:12]}")
    return True, out


# ---------------------------------------------------------------- OneBot HTTP

def onebot_call(action, params, timeout=15):
    """经 NapCat 的本地 HTTP API 调一个动作。

    注意：宿主机直连 127.0.0.1:3000 会被 docker-proxy 重置（实测），所以走
    docker exec 在容器内部调；鉴权头必须是 Access-Token（Authorization: Bearer 不认）。
    返回 (ok, data_or_err)。
    """
    token = env_value("ONEBOT_TOKEN")
    body = json.dumps(params, ensure_ascii=False)
    # 用 argv 传参，不拼 shell 字符串：token / 消息里的引号、中文都不会被 shell 吃掉
    # 鉴权走 query 的 access_token：这个版本的 NapCat，Access-Token 头时灵时不灵，
    # 而 ?access_token= 每次都对（Authorization: Bearer 也对，但 query 最省心）。
    args = ["docker", "exec", NAPCAT_NAME, "curl", "-s", "-m", str(timeout - 2),
            "-X", "POST",
            "-H", "Content-Type: application/json",
            "-d", body,
            f"http://127.0.0.1:3000/{action}?access_token={token}"]
    try:
        r = subprocess.run(args, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except Exception as e:
        return False, f"调用失败：{e!r}"
    out = (r.stdout or "").strip()
    if not out:
        return False, f"无响应（rc={r.returncode} {((r.stderr or '').strip())[:80]}）"
    try:
        d = json.loads(out)
    except Exception:
        return False, f"响应不是 JSON：{out[:120]}"
    if d.get("status") == "ok" or d.get("retcode") == 0:
        return True, d.get("data")
    # 连接死掉时 retcode 可能还是 200，真正要看的是 status / message
    return False, f"status={d.get('status')} retcode={d.get('retcode')} msg={d.get('message') or d.get('wording')}"


def napcat_logs(minutes=3):
    since = "" if minutes <= 0 else f" --since {minutes}m"
    return sh(f"docker logs{since} napcat 2>&1")


_TS_RE = re.compile(r"^(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})")


def last_send_time():
    """NapCat 日志里最后一条「发送 ->」的时间戳（epoch），没有返回 0。"""
    now = time.time()
    latest = 0.0
    for line in napcat_logs(60).splitlines():
        if "发送 ->" not in line:
            continue
        m = _TS_RE.match(line)
        if not m:
            continue
        mo, d, h, mi, s = (int(x) for x in m.groups())
        try:
            t = time.mktime((datetime.now().year, mo, d, h, mi, s, 0, 0, -1))
        except Exception:
            continue
        if t <= now + 60:
            latest = max(latest, t)
    return latest


def _started_after_login(logs):
    """最近的 OneBot Server Started 是否晚于最后一次登录失败。"""
    lines = logs.splitlines()
    last_ok = max((i for i, l in enumerate(lines) if "Server Started :::3001" in l), default=-1)
    last_err = max((i for i, l in enumerate(lines)
                    if "Login Error" in l or "账号已离线" in l or "KickedOffLine" in l),
                   default=-1)
    return last_ok > last_err


# ---------------------------------------------------------------- 场景判断

def diagnose():
    """返回 (kind, detail)。kind: ok / not_running / kicked / network / wait_login"""
    if napcat_one("{{.State.Status}}", "missing") == "missing":
        return "not_running", "napcat 容器不存在"
    if napcat_one("{{.State.Running}}") != "true":
        return "not_running", "napcat 容器未运行"

    logs = napcat_logs(0) or napcat_logs()
    if _started_after_login(logs):
        return "ok", ""
    # 还没起来：先看是不是被踢 —— 被踢要单独算，它和「密码回退卡验证码」不是一回事，
    # 前者等一会儿可能自己快速登录回来，后者只能等人。
    if "KickedOffLine" in logs:
        return "kicked", "NapCat 被踢下线（KickedOffLine）"
    if "Login Error" in logs or "账号已离线" in logs:
        return "wait_login", "NapCat 登录失败（Login Error 循环）"
    return "wait_login", "NapCat 还没登录上"


def check_qqbot():
    active = sh("systemctl is-active qqbot").strip()
    if active != "active":
        return False, f"qqbot 服务状态异常（{active}）"
    conn = sh("ss -tnp 2>/dev/null | grep 3001 | grep python3")
    if not conn.strip():
        return False, "qqbot 未连上 OneBot WS"
    return True, ""


def probe(force=False):
    """自发私聊探针。返回 (state, detail, fails)，state: skipped / ok / failed。

    - 距上次真实发送不足 PROBE_IDLE 就不发（有人聊天时探针没意义）
    - 冷却 PROBE_INTERVAL
    - 消息只发给自己，零打扰
    """
    state = load_state()
    now = time.time()
    last = state.get("last_probe", 0)
    if not force and now - last < PROBE_INTERVAL:
        return "skipped", "未到探针时间", 0
    last_send = last_send_time()
    if not force and last_send and now - last_send < PROBE_IDLE:
        return "skipped", "刚有过真实收发", 0
    account = read_account()
    if not account:
        return "skipped", "读不到账号", 0
    ok, data = onebot_call("send_private_msg", {
        "user_id": int(account),
        "message": [{"type": "text", "data": {"text": random.choice(KA_POOL)}}],
    }, timeout=25)
    state["last_probe"] = now
    if ok:
        state["probe_fail"] = 0
        save_state(state)
        return "ok", str(data.get("message_id") if isinstance(data, dict) else data), 0
    fails = state.get("probe_fail", 0) + 1
    state["probe_fail"] = fails
    save_state(state)
    return "failed", f"{data}（连续 {fails} 次）", fails


# ---------------------------------------------------------------- 告警

def send_alert(text, kind="default"):
    # 冷却必须「先读最新状态 → 判定 → 立刻单独落盘」，不能碰 main() 手里那份旧 state：
    # main() 最后会用自己那份覆盖写回，冷却时间戳就被冲掉了（13:39 那次一分钟一条告警就是这个）。
    now = time.time()
    key = f"last_alert_{kind}"
    disk = load_state()                      # 读盘上最新值，不看调用方手里的旧状态
    if now - disk.get(key, 0) < ALERT_COOLDOWN:
        log(f"告警冷却中，跳过（{kind}）")
        return
    save_state({key: now}, merge=True)       # 只写这一个键，盘上其余键原样保留

    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}"
    log("ALERT: " + text)
    try:
        with open(ALERT_LOG, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass

    webhook = os.environ.get("ALERT_WEBHOOK", "").strip()
    if not webhook:
        log("未配置 ALERT_WEBHOOK，告警只写本地日志")
        return
    try:
        if "sctapi.ftqq.com" in webhook:
            import urllib.parse
            body = urllib.parse.urlencode({
                "title": "QQ 机器人告警",
                "desp": f"**{text}**\n\n时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
            }).encode()
            req = urllib.request.Request(
                webhook, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
        elif "pushplus" in webhook:
            import urllib.parse
            body = urllib.parse.urlencode({
                "title": "QQ 机器人告警", "content": text, "template": "txt",
            }).encode()
            req = urllib.request.Request(
                webhook, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
        else:
            payload = json.dumps({
                "text": text, "content": text, "msg_type": "text",
                "timestamp": int(time.time()),
            }).encode()
            req = urllib.request.Request(
                webhook, data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
        log("告警已推送")
    except Exception as e:
        log(f"告警推送失败: {e!r}")


# ---------------------------------------------------------------- 主流程

def in_night_quiet():
    h = datetime.now().hour
    a, b = NIGHT_QUIET
    return h >= a and h < b if a < b else (h >= a or h < b)


def recover(state, now, reason, event_key):
    """执行一次恢复：重建容器 → 等 → 复查。一个事件最多一次。"""
    if in_night_quiet() and not state.get("night_override"):
        log(f"夜间静默时段（02:00–07:00），{reason} 先不抢救，等人")
        return False
    if state.get("recovered_event") == event_key:
        log(f"同一事件已抢救过一次（{event_key}），失败就等人，不再重启")
        return False
    if now - state.get("circuit_until", 0) < 0:
        log("熔断中，不碰容器")
        return False
    if now - state.get("last_napcat_restart", 0) < NAPCAT_RESTART_COOLDOWN:
        log("重建冷却中，本次跳过")
        return False

    log(f"恢复（{reason}）：重建 napcat 容器")
    ok, msg = restart_napcat()
    state["last_napcat_restart"] = now
    state["recovered_event"] = event_key
    save_state(state)
    if not ok:
        send_alert(f"NapCat 需要重启但重建失败：{msg}", "rebuild_fail")
        return False

    time.sleep(RECOVER_SETTLE)
    kind, detail = diagnose()
    if kind == "ok":
        log("napcat 重建后已恢复")
        p_state, p_detail, _ = probe(force=True)
        log(f"恢复后探针：{p_state} {p_detail}")
        return p_state != "failed"
    tip = "" if "人工" in detail or "登录" in detail else "，需要人工登录验证"
    send_alert(f"NapCat 重建后仍异常：{detail}{tip}", "rebuild_bad")
    state["circuit_until"] = now + RECOVER_CIRCUIT
    save_state(state)
    return False


def main():
    state = load_state()
    now = time.time()

    kind, detail = diagnose()
    log(f"诊断：{kind} {detail}".strip())

    if kind in ("not_running", "network"):
        recover(state, now, detail, f"{kind}:{int(now // 3600)}")

    elif kind == "wait_login":
        # 3001 没监听，qqbot 连不上是必然的，重启没用、也不该吵人
        log("QQ 未登录，等待人工登录（不重启、不告警）")

    elif kind == "kicked":
        first = state.get("kicked_at", 0)
        if not first:
            state["kicked_at"] = now
            save_state(state)
            log("发现被踢下线，先给 NapCat 自己快速登录的机会")
        elif now - first > KICK_GRACE:
            send_alert("NapCat 被踢下线（KickedOffLine），快速登录没救回来，"
                       "需要到 WebUI 人工登录一次", "kicked")
        # 熔断期内也不该再折腾

    else:  # ok
        state.pop("kicked_at", None)

        # ① 假在线探针
        p_state, p_detail, fails = probe()
        # fails 是包含本次在内的连续失败次数，达到阈值就动
        if p_state == "failed" and fails >= PROBE_MAX_FAIL:
            log(f"探针连续失败 {fails} 次，判定假在线：{p_detail}")
            if recover(state, now, "假在线（探针 status=failed）", f"probe:{int(now // 3600)}"):
                state["probe_fail"] = 0
                save_state(state)
        elif p_state == "failed":
            log(f"探针失败（第 {fails} 次），再观察")

        # ② qqbot 业务层
        ok, reason = check_qqbot()
        if not ok:
            log(f"qqbot 异常：{reason}")
            if now - state.get("last_qqbot_restart", 0) > QQBOT_RESTART_COOLDOWN:
                log("重启 qqbot 服务")
                sh("systemctl restart qqbot")
                state["last_qqbot_restart"] = now
                save_state(state)
                time.sleep(5)
                ok2, reason2 = check_qqbot()
                if not ok2:
                    send_alert(f"qqbot 自动重启后仍异常：{reason2}", "qqbot")

    state["last_check"] = time.time()
    save_state(state)


if __name__ == "__main__":
    main()
