"""
main.py
=======
Entry point and the long-running monitor loop.

Flow each cycle:
  1. Fetch current positions (public Data API).
  2. For each position, optionally fetch market volume/liquidity (Gamma API),
     but only if a volume/liquidity rule is enabled (saves requests).
  3. Evaluate rules against the previous snapshot.
  4. For each candidate alert, skip if it's within its cooldown window;
     otherwise dispatch to every enabled notifier and mark it fired.
  5. Update the snapshot (and re-baseline price for change-rules that fired).
  6. Sleep for poll_interval_seconds and repeat.

Run with:  python -m src.main
"""

from __future__ import annotations

import logging
import signal
import time

from .config import AppConfig, load_config
from .logging_setup import setup_logging
from .notifiers import ConsoleNotifier, Notifier, TelegramNotifier, TwilioNotifier
from .polymarket import PolymarketClient, Position
from .rules import Alert, evaluate
from .state import StateStore

log = logging.getLogger("monitor")

# Set to False by SIGINT/SIGTERM handlers so the loop exits cleanly between polls.
_running = True

# Rules that need per-market volume/liquidity data from the Gamma API.
_MARKET_STAT_RULES = {"volume_change", "liquidity_change", "resolved"}


def _build_notifiers(cfg: AppConfig) -> list[Notifier]:
    """Instantiate every enabled notifier. Console is always on for an audit trail."""
    notifiers: list[Notifier] = [ConsoleNotifier()]
    if cfg.telegram.enabled:
        notifiers.append(TelegramNotifier(cfg.telegram.bot_token, cfg.telegram.chat_id))
        log.info("Telegram notifier enabled.")
    if cfg.twilio.enabled:
        notifiers.append(TwilioNotifier(
            cfg.twilio.account_sid, cfg.twilio.auth_token,
            cfg.twilio.from_number, cfg.twilio.to_number,
        ))
        log.info("Twilio SMS notifier enabled.")
    return notifiers


def _dispatch(alert: Alert, notifiers: list[Notifier]) -> None:
    """Send one alert to every channel; failures in one channel don't block others."""
    for n in notifiers:
        try:
            ok = n.send(alert.title, alert.body)
            if not ok:
                log.warning("Notifier '%s' reported failure for alert %s",
                            n.name, alert.rule)
        except Exception:  # defence in depth: notifiers shouldn't raise, but if they do
            log.exception("Notifier '%s' raised on alert %s", n.name, alert.rule)


def _process_position(
    pos: Position,
    cfg: AppConfig,
    state: StateStore,
    client: PolymarketClient,
    notifiers: list[Notifier],
    need_market_stats: bool,
) -> None:
    snap = state.get_snapshot(pos.asset)

    # Only hit the Gamma API when a rule actually needs market-level data.
    stats = None
    if need_market_stats and pos.condition_id:
        stats = client.get_market_stats(pos.condition_id)

    alerts = evaluate(pos, snap, stats, cfg)

    # Decide the new baseline price: by default carry it forward; a fired
    # prob-change alert re-baselines to the current price.
    new_baseline = snap.baseline_price if snap else pos.cur_price

    for alert in alerts:
        if state.in_cooldown(alert.asset, alert.rule, cfg.alert_cooldown_seconds):
            log.debug("Suppressed (cooldown): %s / %s", alert.rule, pos.title)
            continue
        _dispatch(alert, notifiers)
        state.mark_fired(alert.asset, alert.rule)
        if alert.resets_baseline:
            new_baseline = pos.cur_price

    # Persist the latest values for next cycle's change calculations.
    state.upsert_snapshot(
        asset=pos.asset,
        last_price=pos.cur_price,
        baseline_price=new_baseline,
        last_volume=stats.volume if stats else (snap.last_volume if snap else 0.0),
        last_liquidity=stats.liquidity if stats else (snap.last_liquidity if snap else 0.0),
        was_redeemable=pos.redeemable or (stats.closed if stats else False),
    )


def _run_once(cfg, state, client, notifiers, need_market_stats) -> None:
    positions = client.get_positions(cfg.wallet_address, cfg.min_position_value_usd)
    log.info("Polled %d position(s).", len(positions))
    for pos in positions:
        try:
            _process_position(pos, cfg, state, client, notifiers, need_market_stats)
        except Exception:
            # Never let one bad position kill the whole cycle.
            log.exception("Error processing position '%s'", pos.title)


def _install_signal_handlers() -> None:
    def _stop(signum, _frame):
        global _running
        log.info("Received signal %s — shutting down after this cycle.", signum)
        _running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)


def main() -> None:
    cfg = load_config()
    setup_logging(cfg.log_level)
    log.info("Polymarket monitor starting for wallet %s…", cfg.wallet_address)
    log.info("Polling every %ds | cooldown %ds | rules: %s",
             cfg.poll_interval_seconds, cfg.alert_cooldown_seconds,
             ", ".join(sorted(cfg.enabled_rules)))

    state = StateStore(cfg.state_db_path)
    client = PolymarketClient()
    notifiers = _build_notifiers(cfg)
    need_market_stats = bool(_MARKET_STAT_RULES & cfg.enabled_rules)

    _install_signal_handlers()

    # On the very first run we record snapshots without alerting on pre-existing
    # threshold breaches would be surprising; instead we let the cooldown +
    # baseline logic handle it naturally. (Change rules need a baseline first,
    # which this cycle establishes.)
    while _running:
        start = time.time()
        try:
            _run_once(cfg, state, client, notifiers, need_market_stats)
        except Exception:
            log.exception("Unexpected error in poll cycle; continuing.")

        # Sleep the remainder of the interval, in short slices so a shutdown
        # signal is honoured promptly rather than after a full minute.
        elapsed = time.time() - start
        remaining = max(0.0, cfg.poll_interval_seconds - elapsed)
        slept = 0.0
        while _running and slept < remaining:
            time.sleep(min(1.0, remaining - slept))
            slept += 1.0

    state.close()
    log.info("Monitor stopped cleanly.")


if __name__ == "__main__":
    main()
