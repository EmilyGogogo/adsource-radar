"""Feishu (Lark) notification slot: reserved, off until configured.

The workspace already knows every point where a person needs to be told something happened:

* ``legal_submit``   — business submitted a material for legal review → the client's legal reviewers
* ``legal_verdict``  — legal gave a conclusion (可投放 / 待补授权 / 需替换) → the business handler
* ``license_expiring`` — an authorization is about to expire → legal plus the business line using it
* ``replace_requested`` — legal asked for a replacement → the business handler

Nothing is sent unless ``FEISHU_ENABLED=1`` **and** a delivery method is configured, so an unconfigured
workspace behaves exactly as before. Two delivery methods are supported, both using credentials only
from the environment (never written into the workspace):

1. **Webhook / 群机器人** — ``FEISHU_WEBHOOK_URL`` (+ ``FEISHU_WEBHOOK_SECRET`` for ``sign`` verification).
   One message card per event, @-mentioning the person by name in the text. This path is complete and can
   be switched on by setting the two variables.
2. **App bot / 应用机器人** — ``FEISHU_APP_ID`` + ``FEISHU_APP_SECRET`` address each person directly.
   ``data/feishu-members.json`` maps a workspace member name to ``{"open_id": "ou_…"}`` (or ``"email"`` /
   ``"user_id"``); until the 通讯录 sync below fills it, everyone falls back to the webhook. The send call
   is written against the documented ``im/v1/messages`` request; the only piece left for a deployment is
   the mapping file (``sync_members`` is the reserved hook for 通讯录 sync).

``send`` never raises: a failed notification must not block a screening or a review. The result
(``sent`` / ``skipped`` / ``failed`` + reason) is returned to the caller and written to the operation log by
``server.py``'s ``POST /api/notify`` handler, so every notification attempt is visible in 操作日志.
"""
import hashlib
import hmac
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

EVENTS = {
    "legal_submit": ("素材提交法务审核", "blue"),
    "legal_verdict": ("法务已给出结论", "green"),
    "license_expiring": ("授权即将到期", "orange"),
    "replace_requested": ("需替换风险元素", "red"),
}
ROOT = "http://127.0.0.1:8765"  # 素材链接的默认前缀，可用 RADAR_PUBLIC_URL 覆盖
TIMEOUT = 8


class NotConfigured(Exception):
    """Delivery method missing; the event is recorded but nothing is sent."""


def env(*names):
    values = [os.getenv(n, "").strip() for n in names]
    return values if all(values) else None


def allowed():
    """The on/off switch. Off by default so an untouched workspace never calls out."""
    return os.getenv("FEISHU_ENABLED", "").strip() in {"1", "true", "yes"}


def mode():
    """Which delivery method would be used, or None. Used by the UI and 来源与客户 page."""
    if not allowed():
        return None
    if env("FEISHU_WEBHOOK_URL"):
        return "webhook"
    if env("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
        return "app"
    return None


def configured():
    """Capability flag for ``/api/workspace``: ``{"feishu": {"allowed", "mode", "events"}}``."""
    return {"allowed": allowed(), "mode": mode(), "events": list(EVENTS)}


# ------------------------------------------------------------------ message building
def card(event, payload):
    """One message card per event. Text only — no images are uploaded to Feishu."""
    if event not in EVENTS:
        raise ValueError("未知的通知事件")
    title, color = EVENTS[event]
    link = (os.getenv("RADAR_PUBLIC_URL", "").strip() or ROOT).rstrip("/")
    material = str(payload.get("material") or "").strip()[:120]
    actor = str(payload.get("actor") or "").strip()[:40]
    detail = str(payload.get("detail") or "").strip()[:400]
    to = str(payload.get("to") or "").strip()[:40]
    lines = [f"**素材**：{material or '（未命名）'}", f"**操作人**：{actor or '—'}",
             f"**时间**：{time.strftime('%Y-%m-%d %H:%M')}"]
    if detail:
        lines.append(f"**说明**：{detail}")
    if to:
        lines.insert(0, f"{to}，请处理：")
    lines.append(f"[在工作台查看]({link}/#{payload.get('materialId') or ''})")
    return {"config": {"wide_screen_mode": True}, "header": {
        "template": color, "title": {"tag": "plain_text", "content": f"素材版权雷达 · {title}"}},
        "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}}]}


def sign(timestamp, secret):
    """Feishu custom-bot signature: HMAC-SHA256 over ``timestamp + "\\n" + secret``, empty message."""
    key = f"{timestamp}\n{secret}".encode()
    return hmac.new(key, b"", hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ delivery
def post(url, body, headers=None):
    data = json.dumps(body, ensure_ascii=False).encode()
    request = Request(url, data, {"Content-Type": "application/json; charset=utf-8", **(headers or {})})
    with urlopen(request, timeout=TIMEOUT) as response:
        answer = json.loads(response.read(65536) or b"{}")
    if isinstance(answer, dict) and answer.get("code") not in (None, 0):
        raise RuntimeError(f"飞书返回错误 {answer.get('code')}：{answer.get('msg', '')}")
    return answer


def webhook(message):
    url, = env("FEISHU_WEBHOOK_URL")
    body = {"msg_type": "interactive", "card": message}
    secret = os.getenv("FEISHU_WEBHOOK_SECRET", "").strip()
    if secret:  # 开启「签名校验」的群机器人
        timestamp = str(int(time.time()))
        body = {"timestamp": timestamp, "sign": sign(timestamp, secret), **body}
    post(url, body)


def token():
    app_id, app_secret = env("FEISHU_APP_ID", "FEISHU_APP_SECRET")
    answer = post("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                  {"app_id": app_id, "app_secret": app_secret})
    if not answer.get("tenant_access_token"):
        raise RuntimeError("飞书应用鉴权失败")
    return answer["tenant_access_token"]


def members_path():
    """工作区数据目录（server.py 启动时写入 RADAR_DATA_DIR），成员映射表放在其中。"""
    return os.getenv("RADAR_DATA_DIR", "").strip() or "data"


def member_id(name):
    """open_id / email / user_id for a workspace member, from data/feishu-members.json."""
    path = os.path.join(members_path(), "feishu-members.json")
    try:
        with open(path, encoding="utf-8") as handle:
            table = json.load(handle)
    except (OSError, ValueError):
        return None
    entry = table.get(name) if isinstance(table, dict) else None
    if isinstance(entry, str):
        entry = {"open_id": entry}
    if isinstance(entry, dict):
        for key in ("open_id", "email", "user_id"):
            if entry.get(key):
                return key, str(entry[key])
    return None


def app(message, to):
    """Send to one person with the app bot; returns False when ``to`` has no Feishu id yet."""
    found = member_id(to) if to else None
    if not found:
        return False
    key, value = found
    post("https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=" + key,
         {"receive_id": value, "msg_type": "interactive", "content": json.dumps(message, ensure_ascii=False)},
         {"Authorization": "Bearer " + token()})
    return True


def send(event, payload):
    """Deliver one event. Returns ``{"sent": bool, "mode", "reason"}``; never raises."""
    try:
        message = card(event, payload)
    except ValueError as exc:
        return {"sent": False, "mode": None, "reason": str(exc)}
    how = mode()
    if not how:
        return {"sent": False, "mode": None, "reason": "飞书通知未启用（设置 FEISHU_ENABLED=1 并配置群机器人或应用后生效）"}
    try:
        if how == "app" and app(message, payload.get("to")):
            return {"sent": True, "mode": "app", "reason": ""}
        if how == "app":
            # 通讯录里还没有这个人：退回群机器人，不丢通知
            if not env("FEISHU_WEBHOOK_URL"):
                return {"sent": False, "mode": "app", "reason": "该成员未配置飞书身份，且未设置群机器人"}
            webhook(message)
            return {"sent": True, "mode": "webhook", "reason": "该成员未配置飞书身份，已发送到群机器人"}
        webhook(message)
        return {"sent": True, "mode": "webhook", "reason": ""}
    except (HTTPError, URLError, RuntimeError, TimeoutError, OSError, ValueError) as exc:
        return {"sent": False, "mode": how, "reason": f"发送失败：{exc}"[:160]}


def sync_members():
    """预留：从飞书通讯录同步成员 → data/feishu-members.json（name → open_id）。

    需要企业自建应用开通「通讯录」只读权限，按部门拉取成员列表后写入映射表；
    未实现前，``member_id`` 只读取手工维护的映射文件，缺失的人退回群机器人。
    """
    raise NotImplementedError("飞书通讯录同步已预留，待开通通讯录权限后对接")
