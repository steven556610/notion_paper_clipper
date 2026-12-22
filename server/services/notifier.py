from __future__ import annotations

import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

from server.config import Settings


def send_line_message(settings: Settings, message: str) -> bool:
    """Send a push notification via LINE Messaging API (matching notion_auto_integrate)."""
    if not settings.line_channel_access_token or not settings.line_user_id:
        print("[!] LINE_CHANNEL_ACCESS_TOKEN or LINE_USER_ID not set. Skipping LINE notification.")
        return False

    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {settings.line_channel_access_token}",
    }
    payload = {
        "to": settings.line_user_id,
        "messages": [{"type": "text", "text": message[:4500]}],
    }
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        if resp.status_code == 200:
            print("[*] LINE notification sent successfully.")
            return True
        print(f"[!] LINE notification failed: {resp.status_code} - {resp.text}")
        return False
    except Exception as exc:
        print(f"[!] Error sending LINE notification: {exc}")
        return False


def send_email_message(settings: Settings, subject: str, message: str) -> bool:
    """Send an email notification via SMTP."""
    if not all([settings.sender_email, settings.sender_password, settings.receiver_email]):
        print("[!] Email SMTP credentials not fully configured. Skipping Email notification.")
        return False

    try:
        msg = MIMEMultipart()
        msg["From"] = settings.sender_email
        msg["To"] = settings.receiver_email
        msg["Subject"] = subject
        msg.attach(MIMEText(message, "plain", "utf-8"))

        server = smtplib.SMTP(settings.smtp_server, settings.smtp_port, timeout=15)
        server.starttls()
        server.login(settings.sender_email, settings.sender_password)
        server.send_message(msg)
        server.quit()
        print("[*] Email notification sent successfully.")
        return True
    except Exception as exc:
        print(f"[!] Error sending Email notification: {exc}")
        return False


def notify_paper_saved(
    settings: Settings,
    *,
    title: str,
    database_name: str,
    notion_url: str,
    venue: str = "",
    year: int | None = None,
    tldr: str = "",
    notify_line: bool = True,
    notify_email: bool = False,
) -> dict[str, bool]:
    """Dispatch LINE Messaging API and/or Email notifications after Notion page creation."""
    lines = [
        f"📚 文獻已收錄至 Notion（{database_name}）",
        f"標題：{title}",
    ]
    if venue or year:
        lines.append(f"出處：{venue or 'N/A'} ({year or 'N/A'})")
    if tldr:
        lines.append(f"重點：{tldr[:250]}")
    if notion_url:
        lines.append(f"連結：{notion_url}")
    body = "\n".join(lines)

    results = {"line": False, "email": False}
    if notify_line:
        results["line"] = send_line_message(settings, body)
    if notify_email:
        results["email"] = send_email_message(settings, f"[Paper Clipper] {title[:80]}", body)
    return results
