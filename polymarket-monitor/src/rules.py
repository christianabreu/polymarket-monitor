"""
rules.py
========
The decision layer. Given the current positions (and optional market stats)
plus the previous snapshot, decide which alerts to fire.

Design principles
-----------------
* **Threshold rules** (gain%, loss%, $ profit, $ loss) fire when a value is at
  or beyond a level. To avoid re-firing every poll, each rule has a cooldown
  enforced by the StateStore (see state.py).

* **Change rules** (probability move, volume move, liquidity move) compare the
  current value to a stored *baseline*. When they fire, the caller resets that
  baseline to "here", so the next alert needs a fresh move of the same size.

* **Resolution** fires once, on the transition into `redeemable == True`.

Every Alert is a plain dataclass; how it gets delivered (Telegram/SMS/etc.) is
entirely the notifier's job. This separation makes the logic easy to unit-test
with no network.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .config import AppConfig
from .polymarket import MarketStats, Position
from .state import PositionSnapshot


@dataclass
class Alert:
    asset: str          # which position
    rule: str           # which rule (used for cooldown keying)
    title: str          # human title line, e.g. "📈 +30% on ..."
    body: str           # detail lines
    resets_baseline: bool = False   # change-rules set this so caller updates baseline


def _emoji_for_pnl(value: float) -> str:
    return "📈" if value >= 0 else "📉"


def evaluate(
    pos: Position,
    snap: Optional[PositionSnapshot],
    stats: Optional[MarketStats],
    cfg: AppConfig,
) -> list[Alert]:
    """Return every alert that *should* fire for this position right now.

    Cooldown filtering happens in main.py (it owns the StateStore); this
    function is pure given its inputs, which keeps it trivially testable.
    """
    alerts: list[Alert] = []
    t = cfg.thresholds
    rules = cfg.enabled_rules
    prob_pct = pos.cur_price * 100.0   # show probability as a percentage

    # --- 1. Position gain percentage ---------------------------------------
    if "gain_pct" in rules and t.gain_pct is not None and pos.percent_pnl >= t.gain_pct:
        alerts.append(Alert(
            asset=pos.asset, rule="gain_pct",
            title=f"📈 +{pos.percent_pnl:.1f}% — {pos.title}",
            body=(f"Outcome: {pos.outcome} @ {prob_pct:.1f}%\n"
                  f"P/L: ${pos.cash_pnl:+,.2f} ({pos.percent_pnl:+.1f}%)\n"
                  f"Value: ${pos.current_value:,.2f}"),
        ))

    # --- 2. Position loss percentage ---------------------------------------
    if "loss_pct" in rules and t.loss_pct is not None and pos.percent_pnl <= -t.loss_pct:
        alerts.append(Alert(
            asset=pos.asset, rule="loss_pct",
            title=f"📉 {pos.percent_pnl:.1f}% — {pos.title}",
            body=(f"Outcome: {pos.outcome} @ {prob_pct:.1f}%\n"
                  f"P/L: ${pos.cash_pnl:+,.2f} ({pos.percent_pnl:+.1f}%)\n"
                  f"Value: ${pos.current_value:,.2f}"),
        ))

    # --- 3. Dollar profit target -------------------------------------------
    if ("profit_target" in rules and t.profit_target_usd is not None
            and pos.cash_pnl >= t.profit_target_usd):
        alerts.append(Alert(
            asset=pos.asset, rule="profit_target",
            title=f"💰 +${pos.cash_pnl:,.2f} profit — {pos.title}",
            body=(f"Hit your ${t.profit_target_usd:,.0f} profit target.\n"
                  f"Outcome: {pos.outcome} @ {prob_pct:.1f}% | "
                  f"{pos.percent_pnl:+.1f}%"),
        ))

    # --- 4. Dollar loss limit ----------------------------------------------
    if ("loss_limit" in rules and t.loss_limit_usd is not None
            and pos.cash_pnl <= -t.loss_limit_usd):
        alerts.append(Alert(
            asset=pos.asset, rule="loss_limit",
            title=f"🛑 -${abs(pos.cash_pnl):,.2f} loss — {pos.title}",
            body=(f"Hit your ${t.loss_limit_usd:,.0f} loss limit.\n"
                  f"Outcome: {pos.outcome} @ {prob_pct:.1f}% | "
                  f"{pos.percent_pnl:+.1f}%"),
        ))

    # --- 5. Probability (price) change since baseline ----------------------
    if "prob_change" in rules and t.prob_change is not None and snap is not None:
        delta = pos.cur_price - snap.baseline_price
        if abs(delta) >= t.prob_change:
            direction = "rose" if delta > 0 else "fell"
            alerts.append(Alert(
                asset=pos.asset, rule="prob_change",
                title=f"{_emoji_for_pnl(delta)} Probability {direction} "
                      f"{abs(delta)*100:.1f}pts — {pos.title}",
                body=(f"{pos.outcome}: {snap.baseline_price*100:.1f}% "
                      f"→ {prob_pct:.1f}%\n"
                      f"P/L: ${pos.cash_pnl:+,.2f} ({pos.percent_pnl:+.1f}%)"),
                resets_baseline=True,   # tell caller to re-baseline at current price
            ))

    # --- 6. Market resolved (transition into redeemable) -------------------
    if "resolved" in rules:
        was = snap.was_redeemable if snap else False
        now_resolved = pos.redeemable or (stats.closed if stats else False)
        if now_resolved and not was:
            alerts.append(Alert(
                asset=pos.asset, rule="resolved",
                title=f"🏁 Market resolved — {pos.title}",
                body=(f"Your '{pos.outcome}' position is now "
                      f"{'redeemable' if pos.redeemable else 'closed'}.\n"
                      f"Final P/L: ${pos.cash_pnl:+,.2f} ({pos.percent_pnl:+.1f}%)\n"
                      f"Value: ${pos.current_value:,.2f}"),
            ))

    # --- 7. Volume change ---------------------------------------------------
    if ("volume_change" in rules and t.volume_change_pct is not None
            and stats is not None and snap is not None and snap.last_volume > 0):
        change = (stats.volume - snap.last_volume) / snap.last_volume
        if abs(change) >= t.volume_change_pct:
            verb = "spiked" if change > 0 else "dropped"
            alerts.append(Alert(
                asset=pos.asset, rule="volume_change",
                title=f"📊 Volume {verb} {abs(change)*100:.0f}% — {pos.title}",
                body=(f"Volume: ${snap.last_volume:,.0f} → ${stats.volume:,.0f}\n"
                      f"{pos.outcome} @ {prob_pct:.1f}%"),
                resets_baseline=False,   # volume baseline updates every cycle anyway
            ))

    # --- 8. Liquidity change ------------------------------------------------
    if ("liquidity_change" in rules and t.liquidity_change_pct is not None
            and stats is not None and snap is not None and snap.last_liquidity > 0):
        change = (stats.liquidity - snap.last_liquidity) / snap.last_liquidity
        if abs(change) >= t.liquidity_change_pct:
            verb = "rose" if change > 0 else "fell"
            alerts.append(Alert(
                asset=pos.asset, rule="liquidity_change",
                title=f"💧 Liquidity {verb} {abs(change)*100:.0f}% — {pos.title}",
                body=(f"Liquidity: ${snap.last_liquidity:,.0f} "
                      f"→ ${stats.liquidity:,.0f}\n"
                      f"{pos.outcome} @ {prob_pct:.1f}%"),
            ))

    return alerts
