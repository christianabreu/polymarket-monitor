"""
tests/test_rules.py
===================
Pure unit tests for the rules engine — no network, no API, fast.

Run with:  python -m pytest    (or)    python -m unittest
"""

import unittest

from src.config import AppConfig, TelegramConfig, Thresholds, TwilioConfig
from src.polymarket import MarketStats, Position
from src.rules import evaluate
from src.state import PositionSnapshot


def make_cfg(**threshold_overrides):
    return AppConfig(
        wallet_address="0x" + "0" * 40,
        poll_interval_seconds=60,
        alert_cooldown_seconds=3600,
        min_position_value_usd=1.0,
        log_level="INFO",
        state_db_path=":memory:",
        thresholds=Thresholds(**threshold_overrides),
        telegram=TelegramConfig(True, "t", "c"),
        twilio=TwilioConfig(False, None, None, None, None),
        enabled_rules={
            "gain_pct", "loss_pct", "profit_target", "loss_limit",
            "prob_change", "resolved", "volume_change", "liquidity_change",
        },
    )


def make_pos(**kw):
    base = dict(
        asset="tok1", condition_id="cond1", title="Test market", outcome="Yes",
        size=100.0, avg_price=0.40, cur_price=0.50, current_value=50.0,
        cash_pnl=0.0, percent_pnl=0.0, redeemable=False, end_date=None, slug="s",
    )
    base.update(kw)
    return Position(**base)


def rules_fired(alerts):
    return {a.rule for a in alerts}


class TestRules(unittest.TestCase):

    def test_gain_pct_fires_at_threshold(self):
        cfg = make_cfg(gain_pct=25.0)
        pos = make_pos(percent_pnl=30.0, cash_pnl=15.0)
        self.assertIn("gain_pct", rules_fired(evaluate(pos, None, None, cfg)))

    def test_gain_pct_does_not_fire_below(self):
        cfg = make_cfg(gain_pct=25.0)
        pos = make_pos(percent_pnl=10.0)
        self.assertNotIn("gain_pct", rules_fired(evaluate(pos, None, None, cfg)))

    def test_loss_pct_fires(self):
        cfg = make_cfg(loss_pct=20.0)
        pos = make_pos(percent_pnl=-25.0, cash_pnl=-12.5)
        self.assertIn("loss_pct", rules_fired(evaluate(pos, None, None, cfg)))

    def test_profit_target(self):
        cfg = make_cfg(profit_target_usd=100.0)
        pos = make_pos(cash_pnl=150.0, percent_pnl=50.0)
        self.assertIn("profit_target", rules_fired(evaluate(pos, None, None, cfg)))

    def test_loss_limit(self):
        cfg = make_cfg(loss_limit_usd=100.0)
        pos = make_pos(cash_pnl=-120.0, percent_pnl=-40.0)
        self.assertIn("loss_limit", rules_fired(evaluate(pos, None, None, cfg)))

    def test_prob_change_fires_on_move(self):
        cfg = make_cfg(prob_change=0.10)
        pos = make_pos(cur_price=0.65)
        snap = PositionSnapshot("tok1", 0.50, baseline_price=0.50,
                                last_volume=0, last_liquidity=0, was_redeemable=False)
        alerts = evaluate(pos, snap, None, cfg)
        self.assertIn("prob_change", rules_fired(alerts))
        # The change alert must request a baseline reset.
        self.assertTrue(next(a for a in alerts if a.rule == "prob_change").resets_baseline)

    def test_prob_change_silent_on_small_move(self):
        cfg = make_cfg(prob_change=0.10)
        pos = make_pos(cur_price=0.54)
        snap = PositionSnapshot("tok1", 0.50, 0.50, 0, 0, False)
        self.assertNotIn("prob_change", rules_fired(evaluate(pos, snap, None, cfg)))

    def test_resolved_fires_once_on_transition(self):
        cfg = make_cfg()
        pos = make_pos(redeemable=True, cash_pnl=20.0, percent_pnl=40.0)
        snap_unresolved = PositionSnapshot("tok1", 0.5, 0.5, 0, 0, was_redeemable=False)
        snap_already = PositionSnapshot("tok1", 0.5, 0.5, 0, 0, was_redeemable=True)
        self.assertIn("resolved", rules_fired(evaluate(pos, snap_unresolved, None, cfg)))
        self.assertNotIn("resolved", rules_fired(evaluate(pos, snap_already, None, cfg)))

    def test_volume_change(self):
        cfg = make_cfg(volume_change_pct=0.50)
        pos = make_pos()
        stats = MarketStats("cond1", volume=2000.0, liquidity=500.0, closed=False)
        snap = PositionSnapshot("tok1", 0.5, 0.5, last_volume=1000.0,
                                last_liquidity=500.0, was_redeemable=False)
        fired = rules_fired(evaluate(pos, snap, stats, cfg))
        self.assertIn("volume_change", fired)
        self.assertNotIn("liquidity_change", fired)  # liquidity unchanged

    def test_disabled_rule_never_fires(self):
        cfg = make_cfg(gain_pct=25.0)
        cfg.enabled_rules.discard("gain_pct")
        pos = make_pos(percent_pnl=999.0)
        self.assertNotIn("gain_pct", rules_fired(evaluate(pos, None, None, cfg)))


if __name__ == "__main__":
    unittest.main()
