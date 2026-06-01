"""
notifiers/base.py
=================
Common interface every notifier implements. The monitor talks only to this
abstraction, so adding Discord, email, Pushover, etc. later is just a new file
that implements `send()` — no changes to the core loop.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class Notifier(ABC):
    #: Short name used in logs.
    name: str = "base"

    @abstractmethod
    def send(self, title: str, body: str) -> bool:
        """Deliver one notification.

        Returns True on success, False on failure. Implementations must never
        raise — a notifier failure should be logged and swallowed so one broken
        channel can't take down the whole monitor.
        """
        raise NotImplementedError
