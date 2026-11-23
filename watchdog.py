#!/usr/bin/env python3
"""QQ 机器人看门狗。

检查 NapCat 登录态和 qqbot 的 OneBot 连接：
- NapCat 掉登录 / 容器挂了 → 自动重启容器
- qqbot 服务异常 / 没连上 WS → 自动重启服务
- 自动重启后仍异常 → 推送告警（ALERT_WEBHOOK），并写 alert.log

由 systemd timer 每分钟触发一次。
"""
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime

STATE_FILE = "/opt/qqbot/watchdog.state"
ALERT_LOG = "/opt/qqbot/alert.log"
NAPCAT_RESTART_COOLDOWN = 600   # 同一故障 10 分钟内只重启一次
QQBOT_RESTART_COOLDOWN = 300    # 5 分钟
ALERT_COOLDOWN = 1800           # 30 分钟内不重复告警

# 容器重建用。docker restart 不会重新读 --env-file，ACCOUNT 会丢，
# 重启后 QQ 就没有 -q 参数、自动退化成扫码登录（2026-11-23 09:29 事故）。
# 所以这里改成按下面这套参数删掉重建，保证每次启动都带着账号。
NAPCAT_NAME = "napcat"
NAPCAT_IMAGE = "mlikiowa/napcat-docker:v4.18.42"
NAPCAT_RESTART_POLICY = "always"
NAPCAT_PORTS = ["3000", "3001", "6099"]
NAPCAT_UID = "1000"
NAPCAT_GID = "1001"


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def sh(cmd, timeout=90):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[watchdog] command error: {e!r}"


def napcat_one(q, default=""):
    """docker inspect 取单个字段，失败给默认值。"""
    out = sh(f"docker inspect -f '{q}' {NAPCAT_NAME} 2>/dev/null").strip()
    return out if out and not out.startswith("[watchdog]") else default


def read_account():
    """自动登录账号：配置文件优先，其次容器创建参数，最后 .quickpass。全部读不到返回空。"""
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
    """按固定参数重建容器，保证 ACCOUNT 每次都进环境变量。返回 (ok, msg)。"""
    account = read_account()
    if not account:
        return False, "找不到自动登录账号（/opt/napcat/.account 里没有 ACCOUNT=），未重启"

    # 等原容器正在进行的重启策略收尾，否则 rm 会把容器变成 starting 卡住
    for _ in range(15):
        status = napcat_one("{{.State.Status}}", "missing")
        if status in ("running", "exited", "created", "missing"):
            break
        time.sleep(2)

    # --entrypoint 指向包装脚本：它在容器里负责把 ACCOUNT 交回 entrypoint，
    # 这样即便这里以后被改回 docker restart，也不会再丢 -q。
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

    # 用参数列表、不走 shell：不受登录 shell / 长命令 / 引号影响，
    # docker run 起的 daemon 也不会把调用方的连接占住导致 ssh 卡死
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


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f)
    except Exception as e:
        log(f"保存状态失败: {e!r}")


def send_alert(text):
    state = load_state()
    now = time.time()
    if now - state.get("last_alert", 0) < ALERT_COOLDOWN:
        log("告警冷却中，跳过")
        return
    state["last_alert"] = now
    save_state(state)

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
            # Server酱：form 表单
            import urllib.parse
            body = urllib.parse.urlencode({
                "title": "QQ 机器人告警",
                "desp": f"**{text}**\n\n时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
            }).encode()
            req = urllib.request.Request(
                webhook, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
        elif "pushplus" in webhook:
            # PushPlus
            import urllib.parse
            body = urllib.parse.urlencode({
                "title": "QQ 机器人告警", "content": text, "template": "txt",
            }).encode()
            req = urllib.request.Request(
                webhook, data=body,
                headers={"Content-Type": "application/x-www-form-urlencoded"})
        else:
            # 通用 JSON webhook（钉钉/飞书/Telegram 中转等）
            payload = json.dumps({
                "text": text,
                "content": text,
                "msg_type": "text",
                "timestamp": int(time.time()),
            }).encode()
            req = urllib.request.Request(
                webhook, data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
        log("告警已推送")
    except Exception as e:
        log(f"告警推送失败: {e!r}")


def napcat_logs(minutes=3):
    """minutes<=0 取全部日志。"""
    since = "" if minutes <= 0 else f" --since {minutes}m"
    return sh(f"docker logs{since} napcat 2>&1")


def _started_after_login(logs):
    """OneBot 服务是否在最近一次登录失败「之后」才起来的。

    NapCat 掉登录时会每 2 分钟报一次 Login Error 并发新二维码，
    人工登录成功后才会打 Server Started :::3001；只有后者晚于前者才算真登录上。
    """
    lines = logs.splitlines()
    last_ok = max((i for i, l in enumerate(lines) if "Server Started :::3001" in l), default=-1)
    last_err = max((i for i, l in enumerate(lines)
                    if "Login Error" in l or "账号已离线" in l or "KickedOffLine" in l),
                   default=-1)
    return last_ok > last_err


def check_napcat():
    """返回 (healthy, reason)。healthy 只表示「在线可收发」，不代表没毛病。"""
    if napcat_one("{{.Config.Entrypoint}}", "missing") == "missing":
        return False, "napcat 容器不存在"
    entrypoint = napcat_one("{{json .Config.Entrypoint}}")
    if "/opt/napcat/run.sh" not in entrypoint:
        # 老容器（entrypoint 直接是镜像默认的 bash）重启后会丢 ACCOUNT，
        # 重建一次换成包装脚本，之后不管怎么重启都稳。
        ok, msg = restart_napcat()
        if not ok:
            return False, f"容器入口不是 run.sh，且重建失败：{msg}"
        time.sleep(5)
    running = napcat_one("{{.State.Running}}")
    if running != "true":
        return False, "napcat 容器未运行"
    logs = napcat_logs()
    # KickedOffLine / 账号已离线 = 确定掉线，走下面的重启流程。
    for kw in ("KickedOffLine", "账号已离线"):
        if kw in logs:
            return False, f"NapCat 掉登录（{kw}）"
    # 容器在跑、没掉线，但 OneBot 没起来、日志在刷 Login Error = 密码回退也没过去，
    # 只能等人工登录。这时候重启容器没用，告警一次让人去 WebUI 登就行。
    if not _started_after_login(napcat_logs(0)):
        return False, "NapCat 登录失败（Login Error 循环），需要人工登录验证"
    return True, ""


def napcat_waiting_login():
    """NapCat 是不是掉了、正等着人工登录。

    这种情况 OneBot 的 3001 端口根本没在监听，qqbot 连不上是必然的，
    不该算 qqbot 的毛病，更不该重启它、给它发告警——之前的误报都出在这。

    判定：只看**最近一次** OneBot 有没有起来，再去翻它前面那句登录事件。
      - 最近有 Server Started，且它后面没有掉线/登录失败 → 在线，False
      - 最近是 Login Error / 掉线，中间没有成功起来的 Server Started → 等登录，True
      - 日志里从来没有 Server Started（刚重建、还没登录过）→ 等登录，True
    不看「最近 3 分钟」：安静在线时那个窗口是空的，会误判。
    """
    if napcat_one("{{.State.Running}}") != "true":
        return True
    logs = napcat_logs(0)  # 0 = 全部日志
    if not logs.strip():
        logs = napcat_logs()
    return not _started_after_login(logs)


def check_qqbot():
    """返回 (healthy, reason)"""
    active = sh("systemctl is-active qqbot").strip()
    if active != "active":
        return False, f"qqbot 服务状态异常（{active}）"
    conn = sh("ss -tnp 2>/dev/null | grep 3001 | grep python3")
    if not conn.strip():
        return False, "qqbot 未连上 OneBot WS"
    return True, ""


def main():
    state = load_state()
    now = time.time()

    ok, reason = check_napcat()
    if not ok:
        log(f"NapCat 异常：{reason}")
        if now - state.get("last_napcat_restart", 0) > NAPCAT_RESTART_COOLDOWN:
            log("重建 napcat 容器（带 ACCOUNT，走 run.sh）")
            ok_run, msg_run = restart_napcat()
            if not ok_run:
                send_alert(f"NapCat 需要重启但重建失败：{msg_run}")
                return
            state["last_napcat_restart"] = now
            save_state(state)
            time.sleep(45)
            ok2, reason2 = check_napcat()
            if not ok2:
                # reason 里可能已经带了「需要人工登录验证」，别重复拼
                tip = "" if "人工" in reason2 else "，需要人工登录验证"
                send_alert(f"NapCat 重建后仍异常：{reason2}{tip}")
                return
            log("napcat 重建后已恢复")
        else:
            log("重建冷却中，本次跳过")

    else:
        if napcat_waiting_login():
            # QQ 还没登上来，3001 没监听，qqbot 连不上是必然的。
            # 这里重启 qqbot 没用，也不该告警吵人，只记一笔。
            log("NapCat 还没登录上（等待人工登录），qqbot 暂不检查、不告警")
            state["last_check"] = time.time()
            save_state(state)
            return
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
                    send_alert(f"qqbot 自动重启后仍异常：{reason2}")

    state["last_check"] = time.time()
    save_state(state)


if __name__ == "__main__":
    main()
