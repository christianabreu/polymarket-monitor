"""
config.py
=========
Loads and validates all configuration for the monitor.

Two sources, deliberately separated:

1. **Secrets / environment** -> `.env` file (or real environment variables).
   Things that must never be committed to git: API tokens, your wallet
   address (not strictly secret, but convenient to keep here), chat IDs.

2. **Behaviour / rules** -> `config.yaml`.
   Non-secret tuning: how often to poll, which alert thresholds to use.
   Safe to commit and easy to edit.

We never store a private key anywhere, because monitoring is read-only and
the Polymarket Data/Gamma APIs are fully public. If a future version of this
tool ever asked you for a private key just to *read* positions, that would be
a red flag.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

import yaml
from dotenv import load_dotenv


# Load .env into os.environ as early as possible. override=False means a real
# environment variable (e.g. set by Docker or systemd) wins over the .env file.
load_dotenv(override=False)


def _get_bool(name: str, default: bool) -> bool:
    """Parse a truthy/falsey environment string into a real bool."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class TelegramConfig:
    enabled: bool
    bot_token: Optional[str]
    chat_id: Optional[str]


@dataclass
class TwilioConfig:
    enabled: bool
    account_sid: Optional[str]
    auth_token: Optional[str]
    from_number: Optional[str]
    to_number: Optional[str]


@dataclass
class Thresholds:
    """All alert thresholds. Any value left as None disables that rule."""
    # Fire when a position's total P/L percentage rises to / above this (e.g. 25 = +25%).
    gain_pct: Optional[float] = 25.0
    # Fire when a position's total P/L percentage falls to / below the negative of this
    # (e.g. 20 means alert at -20%).
    loss_pct: Optional[float] = 20.0
    # Fire when cash P/L (USD) rises to / above this dollar amount.
    profit_target_usd: Optional[float] = 100.0
    # Fire when cash P/L (USD) falls to / below the negative of this amount.
    loss_limit_usd: Optional[float] = 100.0
    # Fire when the outcome price (probability, 0-1) moves by at least this many
    # *probability points* since the last alert baseline. 0.10 == 10 percentage points.
    prob_change: Optional[float] = 0.10
    # Fire when 24h-style volume changes by at least this fraction since last seen.
    # 0.50 == a 50% jump or drop in volume.
    volume_change_pct: Optional[float] = 0.50
    # Fire when liquidity changes by at least this fraction since last seen.
    liquidity_change_pct: Optional[float] = 0.50


@dataclass
class AppConfig:
    wallet_address: str
    poll_interval_seconds: int
    alert_cooldown_seconds: int
    min_position_value_usd: float          # ignore dust positions below this value
    log_level: str
    state_db_path: str
    thresholds: Thresholds
    telegram: TelegramConfig
    twilio: TwilioConfig
    enabled_rules: set = field(default_factory=set)


def load_config(yaml_path: str = "config.yaml") -> AppConfig:
    """Build a fully-validated AppConfig or raise a clear error explaining what's missing."""

    # ---- 1. Behaviour from YAML (with safe defaults if file is absent) ----
    data = {}
    if os.path.exists(yaml_path):
        with open(yaml_path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}

    monitor = data.get("monitor", {})
    thr = data.get("thresholds", {})
    rules = data.get("enabled_rules", [
        "gain_pct", "loss_pct", "profit_target", "loss_limit",
        "prob_change", "resolved", "volume_change", "liquidity_change",
    ])

    thresholds = Thresholds(
        gain_pct=thr.get("gain_pct", 25.0),
        loss_pct=thr.get("loss_pct", 20.0),
        profit_target_usd=thr.get("profit_target_usd", 100.0),
        loss_limit_usd=thr.get("loss_limit_usd", 100.0),
        prob_change=thr.get("prob_change", 0.10),
        volume_change_pct=thr.get("volume_change_pct", 0.50),
        liquidity_change_pct=thr.get("liquidity_change_pct", 0.50),
    )

    # ---- 2. Secrets / identity from environment ----
    wallet = os.getenv("POLYMARKET_WALLET_ADDRESS", "").strip()
    if not wallet:
        raise SystemExit(
            "POLYMARKET_WALLET_ADDRESS is not set. Put your public wallet address "
            "in the .env file (copy .env.example to .env). This is read-only; no "
            "private key is ever required."
        )
    if not (wallet.startswith("0x") and len(wallet) == 42):
        raise SystemExit(
            f"POLYMARKET_WALLET_ADDRESS '{wallet}' does not look like a valid "
            "0x-prefixed 40-hex-character Ethereum address."
        )

    telegram = TelegramConfig(
        enabled=_get_bool("TELEGRAM_ENABLED", True),
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN"),
        chat_id=os.getenv("TELEGRAM_CHAT_ID"),
    )

    twilio = TwilioConfig(
        enabled=_get_bool("TWILIO_ENABLED", False),
        account_sid=os.getenv("TWILIO_ACCOUNT_SID"),
        auth_token=os.getenv("TWILIO_AUTH_TOKEN"),
        from_number=os.getenv("TWILIO_FROM_NUMBER"),
        to_number=os.getenv("TWILIO_TO_NUMBER"),
    )

    # Validate that at least one notifier is properly configured.
    if telegram.enabled and not (telegram.bot_token and telegram.chat_id):
        raise SystemExit(
            "Telegram is enabled but TELEGRAM_BOT_TOKEN and/or TELEGRAM_CHAT_ID are "
            "missing. See README section 'Telegram setup'."
        )
    if twilio.enabled and not all(
        [twilio.account_sid, twilio.auth_token, twilio.from_number, twilio.to_number]
    ):
        raise SystemExit(
            "Twilio is enabled but one of TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / "
            "TWILIO_FROM_NUMBER / TWILIO_TO_NUMBER is missing."
        )
    if not telegram.enabled and not twilio.enabled:
        raise SystemExit(
            "No notifier is enabled. Set TELEGRAM_ENABLED=true or TWILIO_ENABLED=true "
            "in .env (the console notifier always prints to logs regardless)."
        )

    return AppConfig(
        wallet_address=wallet,
        poll_interval_seconds=int(monitor.get("poll_interval_seconds", 60)),
        alert_cooldown_seconds=int(monitor.get("alert_cooldown_seconds", 3600)),
        min_position_value_usd=float(monitor.get("min_position_value_usd", 1.0)),
        log_level=monitor.get("log_level", "INFO"),
        state_db_path=monitor.get("state_db_path", "state.db"),
        thresholds=thresholds,
        telegram=telegram,
        twilio=twilio,
        enabled_rules=set(rules),
    )
