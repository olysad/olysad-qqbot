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


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def sh(cmd, timeout=90):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[watchdog] command error: {e!r}"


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


def check_napcat():
    """返回 (healthy, reason)"""
    running = sh("docker inspect -f '{{.State.Running}}' napcat 2>/dev/null").strip()
    if running != "true":
        return False, "napcat 容器未运行"
    logs = sh("docker logs --since 3m napcat 2>&1")
    for kw in ("KickedOffLine", "账号已离线"):
        if kw in logs:
            return False, f"NapCat 掉登录（{kw}）"
    return True, ""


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
            log("重启 napcat 容器")
            sh("docker restart napcat", timeout=180)
            state["last_napcat_restart"] = now
            save_state(state)
            time.sleep(45)
            ok2, reason2 = check_napcat()
            if not ok2:
                send_alert(f"NapCat 自动重启后仍异常：{reason2}，需要人工登录验证")
                return
            log("napcat 重启后恢复正常")
        else:
            log("重启冷却中，本次跳过")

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
