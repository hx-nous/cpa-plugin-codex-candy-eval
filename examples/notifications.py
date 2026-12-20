"""Optional notification transports. Secrets come from the process environment."""
import base64
import json
import os
import re
import smtplib
import ssl
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward authentication or private notification bodies on redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect())


def https_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("notification endpoint must be HTTPS without URL credentials")
    return url


def post(url, data, headers=None, read_json=False):
    request = urllib.request.Request(https_url(url), data=data, headers=headers or {}, method="POST")
    with OPENER.open(request, timeout=30) as response:
        if read_json:
            return json.load(response)


def telegram(env, title, message):
    token, chat = env.get("TELEGRAM_BOT_TOKEN", ""), env.get("TELEGRAM_CHAT_ID", "")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not chat:
        raise ValueError("invalid Telegram configuration")
    # Plain text, no Markdown interpretation; keep each message below Telegram's limit.
    for chunk in range(0, len(message) or 1, 1800):
        result = post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json.dumps({"chat_id": chat, "text": title + "\n\n" + message[chunk:chunk+1800]}).encode(),
            {"Content-Type": "application/json"}, read_json=True,
        )
        if result.get("ok") is not True:
            raise RuntimeError("Telegram rejected message")


def email(env, title, message):
    host = env.get("SMTP_HOST", "")
    mode = env.get("SMTP_SECURITY", "ssl").lower()
    if mode not in ("ssl", "starttls"):
        raise ValueError("SMTP requires TLS")
    port = int(env.get("SMTP_PORT") or (465 if mode == "ssl" else 587))
    sender = env.get("SMTP_FROM", "")
    recipients = [x.strip() for x in env.get("SMTP_TO", "").split(",") if x.strip()]
    user, password = env.get("SMTP_USERNAME", ""), env.get("SMTP_PASSWORD", "")
    if not host or not sender or not recipients or bool(user) != bool(password):
        raise ValueError("incomplete SMTP configuration")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = title, sender, ", ".join(recipients)
    msg.set_content(message)
    context = ssl.create_default_context()
    client = (smtplib.SMTP_SSL(host, port, timeout=30, context=context)
              if mode == "ssl" else smtplib.SMTP(host, port, timeout=30))
    with client as smtp:
        if mode == "starttls":
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
        if user:
            smtp.login(user, password)
        if smtp.send_message(msg, from_addr=sender, to_addrs=recipients):
            raise RuntimeError("SMTP refused some recipients")


def ntfy(env, title, message):
    url = env.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/") + "/" + urllib.parse.quote(env["NTFY_TOPIC"], safe="")
    url += "?" + urllib.parse.urlencode({"title": title})
    headers = {}
    user, password = env.get("NTFY_USERNAME", ""), env.get("NTFY_PASSWORD", "")
    if password:
        headers["Authorization"] = ("Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
                                    if user else "Bearer " + password)
    post(url, message.encode(), headers)


def bark(env, title, message):
    post(env["BARK_URL"], urllib.parse.urlencode({"title": title, "body": message}).encode(),
         {"Content-Type": "application/x-www-form-urlencoded"})


def notify(title, message, env=None, report=print):
    """Try every configured channel; never print URLs, tokens or raw remote errors."""
    env = os.environ if env is None else env
    channels = [
        ("Telegram", bool(env.get("TELEGRAM_BOT_TOKEN") or env.get("TELEGRAM_CHAT_ID")), telegram),
        ("SMTP", bool(env.get("SMTP_HOST") or env.get("SMTP_TO")), email),
        ("ntfy", bool(env.get("NTFY_TOPIC")), ntfy),
        ("Bark", bool(env.get("BARK_URL")), bark),
    ]
    enabled = [(name, send) for name, active, send in channels if active]
    if not enabled:
        report("未配置通知渠道")
        return False
    ok = True
    for name, send in enabled:
        try:
            send(env, title, message)
            report(f"{name}: 已发送")
        except Exception as exc:
            ok = False
            detail = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
            report(f"{name}: 发送失败（{detail}）")
    return ok
