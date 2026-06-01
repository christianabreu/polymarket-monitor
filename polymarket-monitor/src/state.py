"""
state.py
========
Persistent state so the monitor behaves sensibly across restarts and does not
spam you with the same alert on every poll.

We keep two kinds of state in a small SQLite file:

1. **Per-position snapshot** (`position_state`): the last values we saw for each
   position -- current price (the baseline for "probability changed by X"),
   volume, liquidity, and whether it was redeemable. These let us compute
   *changes* between polls.

2. **Alert cooldowns** (`alert_cooldown`): the last time we fired a given
   (position, rule) alert. A rule won't fire again until its cooldown window
   has elapsed. This is what prevents a flapping market from texting you 60
   times an hour.

SQLite is perfect here: zero setup, single file, survives restarts, and the
write volume is microscopic.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from typing import Optional


@dataclass
class PositionSnapshot:
    asset: str
    last_price: float
    baseline_price: float    # the price we compare against for prob-change alerts
    last_volume: float
    last_liquidity: float
    was_redeemable: bool


class StateStore:
    def __init__(self, db_path: str = "state.db"):
        # check_same_thread=False is fine: the monitor is single-threaded but
        # this keeps things simple if you ever add a thread.
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS position_state (
                asset           TEXT PRIMARY KEY,
                last_price      REAL NOT NULL,
                baseline_price  REAL NOT NULL,
                last_volume     REAL NOT NULL DEFAULT 0,
                last_liquidity  REAL NOT NULL DEFAULT 0,
                was_redeemable  INTEGER NOT NULL DEFAULT 0,
                updated_at      REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alert_cooldown (
                asset       TEXT NOT NULL,
                rule        TEXT NOT NULL,
                fired_at    REAL NOT NULL,
                PRIMARY KEY (asset, rule)
            );
            """
        )
        self.conn.commit()

    # ---------------------------------------------------------------- snapshots
    def get_snapshot(self, asset: str) -> Optional[PositionSnapshot]:
        row = self.conn.execute(
            "SELECT * FROM position_state WHERE asset = ?", (asset,)
        ).fetchone()
        if row is None:
            return None
        return PositionSnapshot(
            asset=row["asset"],
            last_price=row["last_price"],
            baseline_price=row["baseline_price"],
            last_volume=row["last_volume"],
            last_liquidity=row["last_liquidity"],
            was_redeemable=bool(row["was_redeemable"]),
        )

    def upsert_snapshot(
        self,
        asset: str,
        last_price: float,
        baseline_price: float,
        last_volume: float,
        last_liquidity: float,
        was_redeemable: bool,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO position_state
                (asset, last_price, baseline_price, last_volume,
                 last_liquidity, was_redeemable, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(asset) DO UPDATE SET
                last_price     = excluded.last_price,
                baseline_price = excluded.baseline_price,
                last_volume    = excluded.last_volume,
                last_liquidity = excluded.last_liquidity,
                was_redeemable = excluded.was_redeemable,
                updated_at     = excluded.updated_at
            """,
            (asset, last_price, baseline_price, last_volume,
             last_liquidity, int(was_redeemable), time.time()),
        )
        self.conn.commit()

    # ---------------------------------------------------------------- cooldowns
    def in_cooldown(self, asset: str, rule: str, cooldown_seconds: int) -> bool:
        """True if (asset, rule) fired within the cooldown window."""
        row = self.conn.execute(
            "SELECT fired_at FROM alert_cooldown WHERE asset = ? AND rule = ?",
            (asset, rule),
        ).fetchone()
        if row is None:
            return False
        return (time.time() - row["fired_at"]) < cooldown_seconds

    def mark_fired(self, asset: str, rule: str) -> None:
        self.conn.execute(
            """
            INSERT INTO alert_cooldown (asset, rule, fired_at)
            VALUES (?, ?, ?)
            ON CONFLICT(asset, rule) DO UPDATE SET fired_at = excluded.fired_at
            """,
            (asset, rule, time.time()),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
