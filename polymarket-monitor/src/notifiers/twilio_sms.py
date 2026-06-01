"""
notifiers/twilio_sms.py
=======================
Optional SMS channel via Twilio. You asked for this specifically, so it is a
first-class, fully-working notifier — just disabled by default in favour of
the cheaper, zero-setup Telegram channel.

Tradeoffs vs Telegram (so the choice is informed):
  + Reaches you even with no internet/app — true "always gets through".
  - Costs ~$0.0083/SMS plus ~$1.15/month for the phone number.
  - Sending application-to-person SMS to US numbers requires A2P 10DLC brand +
    campaign registration (one-time fee + small monthly), which is paperwork
    and an approval wait. Telegram needs none of that.

SMS is plain text and length-limited, so we collapse the alert to a compact
single message. Long market titles are truncated to keep within ~2 segments.

Setup:
  1. Create a Twilio account, buy an SMS-capable number.
  2. Complete A2P 10DLC registration for US destinations.
  3. Put TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM_NUMBER /
     TWILIO_TO_NUMBER in .env and set TWILIO_ENABLED=true.
"""

from __future__ import annotations

import logging

from .base import Notifier

log = logging.getLogger(__name__)


def _shorten(text: str, limit: int = 280) -> str:
    """Keep SMS to roughly two segments; trim politely with an ellipsis."""
    text = text.replace("*", "")  # strip Markdown emphasis SMS can't render
    return text if len(text) <= limit else text[: limit - 1] + "…"


class TwilioNotifier(Notifier):
    name = "twilio"

    def __init__(self, account_sid: str, auth_token: str,
                 from_number: str, to_number: str):
        # Import here so the dependency is only required when Twilio is enabled.
        try:
            from twilio.rest import Client  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise SystemExit(
                "Twilio is enabled but the 'twilio' package isn't installed. "
                "Run: pip install twilio"
            ) from exc

        self.client = Client(account_sid, auth_token)
        self.from_number = from_number
        self.to_number = to_number

    def send(self, title: str, body: str) -> bool:
        message = _shorten(f"{title}\n{body}")
        try:
            self.client.messages.create(
                body=message,
                from_=self.from_number,
                to=self.to_number,
            )
            return True
        except Exception as exc:  # Twilio raises its own exception types
            log.warning("Twilio send error: %s", exc)
            return False
