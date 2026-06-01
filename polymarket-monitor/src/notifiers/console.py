"""
notifiers/console.py
====================
Always-on fallback that just logs alerts. Handy for testing your rules before
you wire up Telegram/Twilio, and as a guaranteed record in your logs even when
a real channel is down.
"""

from __future__ import annotations

import logging

from .base import Notifier

log = logging.getLogger(__name__)


class ConsoleNotifier(Notifier):
    name = "console"

    def send(self, title: str, body: str) -> bool:
        log.info("ALERT | %s | %s", title, body.replace("\n", " · "))
        return True
