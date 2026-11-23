#!/usr/bin/env python3
"""NapCat OneBot 11 -> DeepSeek 代聊机器人"""
import asyncio, base64, json, os, random, sys, time, urllib.request, urllib.error
from datetime import datetime
from pathlib import Path
import websockets

WS_URL = os.getenv("ONEBOT_WS", "ws://127.0.0.1:3001")
WS_TOKEN = os.getenv("ONEBOT_TOKEN", "")
API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
API_BASE = os.getenv("DEEPSEEK_BASE", "https://api.deepseek.com").rstrip("/")
MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
PERSONA_FILE = Path(os.getenv("PERSONA_FILE", "/opt/qqbot/persona.txt"))
MEMORY_DIR = Path(os.getenv("MEMORY_DIR", "/opt/qqbot/memory"))
HISTORY_LIMIT = int(os.getenv("HISTORY_LIMIT", "24"))
SELF_IDS = set(os.getenv("SELF_ID", "").split(",")) - {""}
ALLOW_PRIVATE = os.getenv("ALLOW_PRIVATE", "1") == "1"
ALLOW_GROUP_AT = os.getenv("ALLOW_GROUP_AT", "1") == "1"
GROUP_WHITELIST = set(x for x in os.getenv("GROUP_WHITELIST", "").split(",") if x)
PRIVATE_WHITELIST = set(x for x in os.getenv("PRIVATE_WHITELIST", "").split(",") if x)
FAIL_COOLDOWN = 30  # 同一会话兜底回复冷却秒数，避免连续失败刷屏
MAX_IMAGES = int(os.getenv("MAX_IMAGES", "2"))          # 一条消息最多带几张图进模型
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))
IMAGE_TIMEOUT = int(os.getenv("IMAGE_TIMEOUT", "20"))
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "3000"))       # 带联网搜索时 reasoning 很长，2000 不够
WEB_SEARCH = os.getenv("WEB_SEARCH", "1") == "1"        # 是否挂 DeepSeek 内置联网工具
WEEKDAYS = "一二三四五六日"

MEMORY_DIR.mkdir(parents=True, exist_ok=True)

def log(*a):
    print(time.strftime("%m-%d %H:%M:%S"), *a, flush=True)

def load_persona():
    try:
        return PERSONA_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return ""

def now_text():
    """每条请求注入一次真实时间，否则模型问「今天几号」会瞎编。"""
    n = datetime.now().astimezone()
    return ("[当前时间] %s 星期%s %s（时区 %s）。遇到「今天」「现在」「最近」"
            "「最新」这类说法一律以此为准，不要自己猜日期。"
            % (n.strftime("%Y-%m-%d"), WEEKDAYS[n.weekday()],
               n.strftime("%H:%M"), n.tzname() or "本地"))

def build_system(persona):
    """人格 + 当前时间 + 联网提示。"""
    s = ((persona + "\n\n") if persona else "") + now_text()
    if WEB_SEARCH:
        s += ("\n[联网] 你带联网搜索工具。问到天气、新闻、价格、赛事、最近发生的事"
              "这类实时信息，先搜一下再答，别直接说不知道——查实时信息不算"
              "「硬装懂」，那正是工具该干的事。")
    return s

def seg_text(msg):
    if isinstance(msg, str):
        return msg
    out = []
    for s in msg or []:
        t = s.get("type")
        if t == "text":
            out.append(s.get("data", {}).get("text", ""))
        elif t == "at":
            out.append("@" + str(s.get("data", {}).get("qq", "")))
        elif t == "image":
            out.append("[图片]")
        elif t == "face":
            out.append("[表情]")
    return "".join(out).strip()

def image_segs(msg):
    """取出消息里的图片段。"""
    if isinstance(msg, str):
        return []
    return [s for s in (msg or []) if s.get("type") == "image"]

def sniff_image_type(data):
    """按文件内容判断格式，不信扩展名也不信声明。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None

def download_image(url):
    """下载一张图，返回 (media_type, base64 字符串)。"""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=IMAGE_TIMEOUT) as r:
        data = r.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise RuntimeError("图片超过 %d MB" % (MAX_IMAGE_BYTES // 1024 // 1024))
    mime = sniff_image_type(data)
    if mime is None:
        raise RuntimeError("不是支持的图片格式（PNG/JPEG/GIF/WebP）")
    return mime, base64.b64encode(data).decode("ascii")

def at_me(msg, self_id):
    if isinstance(msg, str):
        return ("@" + str(self_id)) in msg or ("[CQ:at,qq=" + str(self_id)) in msg
    for s in msg or []:
        if s.get("type") == "at" and str(s.get("data", {}).get("qq")) == str(self_id):
            return True
    return False

def mem_path(key):
    return MEMORY_DIR / (str(key).replace("/", "_") + ".json")

def load_hist(key):
    try:
        return json.loads(mem_path(key).read_text(encoding="utf-8"))
    except Exception:
        return []

def save_hist(key, hist):
    hist = hist[-HISTORY_LIMIT:]
    try:
        mem_path(key).write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log("save_hist fail", e)

def call_llm(messages):
    payload = {"model": MODEL, "messages": messages, "temperature": 1.05,
               "max_tokens": MAX_TOKENS}
    if WEB_SEARCH:
        # DeepSeek 内置联网工具，服务端自己搜，不需要业务层回填
        payload["tools"] = [{"type": "deepseek_web_search"}]
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(API_BASE + "/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + API_KEY})
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
    choice = (d.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = (msg.get("content") or "").strip()
    if not content:
        log("模型返回空内容，finish_reason=", choice.get("finish_reason"))
    return content

class Bot:
    def __init__(self):
        self.ws = None
        self.echo = 0
        self.pending = {}
        self.self_id = None
        self.locks = {}
        self.fail_at = {}

    async def connect(self):
        headers = {"Authorization": "Bearer " + WS_TOKEN} if WS_TOKEN else {}
        try:
            self.ws = await websockets.connect(WS_URL, extra_headers=headers, ping_interval=30)
        except TypeError:
            self.ws = await websockets.connect(WS_URL, additional_headers=headers, ping_interval=30)
        log("已连接 OneBot", WS_URL)

    async def call(self, action, params):
        self.echo += 1
        e = str(self.echo)
        fut = asyncio.get_running_loop().create_future()
        self.pending[e] = fut
        try:
            await self.ws.send(json.dumps({"action": action, "params": params, "echo": e}))
            return await asyncio.wait_for(fut, 15)
        finally:
            self.pending.pop(e, None)

    async def send_msg(self, msg_type, target, text):
        # 用消息段数组发送，文本永远是纯文本，不会被当成 CQ 码解析
        params = {"message_type": msg_type,
                  "message": [{"type": "text", "data": {"text": text}}]}
        if msg_type == "group":
            params["group_id"] = int(target)
        else:
            params["user_id"] = int(target)
        await self.call("send_msg", params)

    async def collect_images(self, raw_msg):
        """把消息里的图下载下来，转成模型能收的 image_url 块。"""
        blocks = []
        for idx, seg in enumerate(image_segs(raw_msg)[:MAX_IMAGES], 1):
            d = seg.get("data") or {}
            url = d.get("url") or ""
            if not url.startswith(("http://", "https://")):
                f = d.get("file") or ""
                if f.startswith(("http://", "https://")):
                    url = f
                elif f:
                    try:
                        r = await self.call("get_image", {"file": f})
                        data = r.get("data") if isinstance(r, dict) else None
                        url = (data or {}).get("url") or ""
                    except Exception as e:
                        log("取图片地址失败", idx, repr(e))
            if not url.startswith(("http://", "https://")):
                log("跳过图片", idx, "没有可用地址")
                continue
            try:
                mime, b64 = await asyncio.to_thread(download_image, url)
                blocks.append({"type": "image_url",
                               "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}})
                log("图片已载入", idx, mime, "%dKB" % (len(b64) * 3 // 4 // 1024))
            except Exception as e:
                log("图片下载失败", idx, repr(e))
        return blocks

    async def notify_failure(self, mtype, target, key, reason):
        now = time.time()
        if now - self.fail_at.get(key, 0) < FAIL_COOLDOWN:
            return
        self.fail_at[key] = now
        text = ("（歪头）我这边刚卡了一下……你再说一遍？"
                if mtype == "private" else "（挠头）刚才没听清，再说一次？")
        try:
            await self.send_msg(mtype, target, text)
            log("已发出兜底提示", key, "原因:", reason)
        except Exception as e:
            log("兜底提示也发不出去", repr(e))

    async def handle_request(self, ev):
        if ev.get("request_type") == "group" and ev.get("sub_type") == "invite":
            try:
                await self.call("set_group_add_request", {"flag": ev.get("flag"), "sub_type": "invite", "approve": True})
                log("已同意入群邀请 群", ev.get("group_id"), "邀请人", ev.get("user_id"))
            except Exception as e:
                log("同意入群失败", repr(e))
        elif ev.get("request_type") == "friend":
            try:
                await self.call("set_friend_add_request", {"flag": ev.get("flag"), "approve": True})
                log("已同意好友请求", ev.get("user_id"))
            except Exception as e:
                log("同意好友失败", repr(e))

    async def process(self, key, mtype, target, text, raw_msg=None):
        try:
            hist = load_hist(key)
            persona = load_persona()
            system = build_system(persona)
            img_blocks = await self.collect_images(raw_msg)
            if img_blocks:
                content = [{"type": "text", "text": text or "[图片]"}] + img_blocks
            else:
                content = text
            msgs = [{"role": "system", "content": system}] + hist + [{"role": "user", "content": content}]
            reply = await asyncio.to_thread(call_llm, msgs)
            if not reply:
                raise RuntimeError("模型返回空内容")
            await asyncio.sleep(random.uniform(0.8, 2.0))
            await self.send_msg(mtype, target, reply)
            hist += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            save_hist(key, hist)
            log("回复", key, "->", reply[:40].replace("\n", " "))
        except Exception as e:
            log("处理失败", key, repr(e))
            await self.notify_failure(mtype, target, key, repr(e))

    async def handle(self, ev):
        if ev.get("post_type") == "request":
            await self.handle_request(ev)
            return
        if ev.get("post_type") != "message":
            return
        self.self_id = ev.get("self_id")
        if str(ev.get("user_id")) == str(self.self_id):
            return
        mt = ev.get("message_type")
        text = seg_text(ev.get("message"))
        if not text:
            return
        if mt == "group":
            gid = str(ev.get("group_id"))
            if not ALLOW_GROUP_AT or not at_me(ev.get("message"), self.self_id):
                return
            if GROUP_WHITELIST and gid not in GROUP_WHITELIST:
                return
            text = text.replace("@" + str(self.self_id), "").strip()
            uid = str(ev.get("user_id"))
            sender = ev.get("sender") or {}
            nick = (sender.get("card") or sender.get("nickname") or "").strip()
            text = ("[QQ:" + uid + (" " + nick if nick else "") + "] " + text)
            key = "g" + gid
            target, mtype = gid, "group"
        elif mt == "private":
            uid = str(ev.get("user_id"))
            if not ALLOW_PRIVATE:
                return
            if PRIVATE_WHITELIST and uid not in PRIVATE_WHITELIST:
                return
            key = "p" + uid
            target, mtype = uid, "private"
        else:
            return
        if not text:
            return
        # 同一会话排队处理，不丢消息；同群多人同时说话，第二个会等第一个处理完
        lock = self.locks.get(key)
        if lock is None:
            lock = self.locks[key] = asyncio.Lock()
        async with lock:
            await self.process(key, mtype, target, text, ev.get("message"))

    async def run(self):
        backoff = 2
        while True:
            try:
                await self.connect()
                backoff = 2
                async for raw in self.ws:
                    ev = json.loads(raw)
                    e = ev.get("echo")
                    if e and str(e) in self.pending and not self.pending[str(e)].done():
                        self.pending[str(e)].set_result(ev)
                    else:
                        asyncio.create_task(self.handle(ev))
            except Exception as e:
                log("连接断开:", repr(e), "%.0fs 后重连" % backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

if __name__ == "__main__":
    if not API_KEY:
        log("缺少 DEEPSEEK_API_KEY，退出")
        sys.exit(1)
    asyncio.run(Bot().run())
