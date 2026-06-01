"""
notifiers/telegram.py
=====================
Recommended primary channel. Free, no per-message cost, no US 10DLC
registration, delivers to your iPhone as a push notification, and supports
basic Markdown formatting.

Setup (≈5 minutes, see README):
  1. In Telegram, message @BotFather, send /newbot, follow prompts -> get a
     bot token like 123456:ABC-DEF...
  2. Message your new bot once (say "hi") so it is allowed to message you.
  3. Get your chat id: open
        https://api.telegram.org/bot<TOKEN>/getUpdates
     and read the "chat":{"id": ...} value.
  4. Put TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env.
"""

from __future__ import annotations

import logging

import requests

from .base import Notifier

log = logging.getLogger(__name__)


class TelegramNotifier(Notifier):
    name = "telegram"

    def __init__(self, bot_token: str, chat_id: str, timeout: int = 10):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout
        self.url = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    def send(self, title: str, body: str) -> bool:
        # MarkdownV2 is fussy about escaping; plain text + a bold-ish title via
        # simple formatting is more robust for arbitrary market names.
        text = f"*{title}*\n{body}"
        try:
            resp = requests.post(
                self.url,
                json={
                    "chat_id": self.chat_id,
                    "text": text,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True,
                },
                timeout=self.timeout,
            )
            if resp.status_code == 200 and resp.json().get("ok"):
                return True
            # If Markdown parsing failed (e.g. odd characters in a market title),
            # retry once as plain text so the alert still gets through.
            resp_plain = requests.post(
                self.url,
                json={"chat_id": self.chat_id, "text": f"{title}\n{body}"},
                timeout=self.timeout,
            )
            ok = resp_plain.status_code == 200 and resp_plain.json().get("ok")
            if not ok:
                log.warning("Telegram send failed: %s", resp.text[:300])
            return bool(ok)
        except requests.RequestException as exc:
            log.warning("Telegram send error: %s", exc)
            return False
