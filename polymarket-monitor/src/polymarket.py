"""
polymarket.py
=============
Thin, read-only client for the two PUBLIC Polymarket APIs we need.

  * Data API  (https://data-api.polymarket.com)  -> your positions
  * Gamma API (https://gamma-api.polymarket.com) -> per-market volume & liquidity

Both are public: no API key, no signing, no private key. We only ever issue
HTTP GET requests, so this tool can never move funds or place trades.

We use a `requests.Session` with a retry policy so transient network blips or
brief API hiccups don't crash the long-running loop.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

DATA_API = "https://data-api.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"


@dataclass
class Position:
    """A normalised view of one Polymarket position we care about.

    Field names mirror the Data API response so the mapping is obvious.
    `asset` is the ERC-1155 token id and is our stable unique key for a position
    (a single market has two tokens, Yes and No, so token id beats conditionId
    as the per-position identity).
    """
    asset: str               # token id (unique per outcome) -> primary key
    condition_id: str        # market id (shared by Yes/No tokens)
    title: str
    outcome: str             # "Yes" / "No" (or the named outcome)
    size: float              # number of shares held
    avg_price: float
    cur_price: float         # current outcome price == probability (0..1)
    current_value: float     # USD value of the position right now
    cash_pnl: float          # USD profit/loss
    percent_pnl: float       # P/L as a percentage (e.g. 212.6 == +212.6%)
    redeemable: bool         # True once the market resolved in your favour
    end_date: Optional[str]
    slug: Optional[str]

    @classmethod
    def from_api(cls, d: dict) -> "Position":
        # The API occasionally returns numbers as strings; coerce defensively.
        def num(key, default=0.0):
            try:
                return float(d.get(key, default) or default)
            except (TypeError, ValueError):
                return default

        return cls(
            asset=str(d.get("asset", "")),
            condition_id=str(d.get("conditionId", "")),
            title=str(d.get("title", "Unknown market")),
            outcome=str(d.get("outcome", "")),
            size=num("size"),
            avg_price=num("avgPrice"),
            cur_price=num("curPrice"),
            current_value=num("currentValue"),
            cash_pnl=num("cashPnl"),
            percent_pnl=num("percentPnl"),
            redeemable=bool(d.get("redeemable", False)),
            end_date=d.get("endDate"),
            slug=d.get("slug"),
        )


@dataclass
class MarketStats:
    """Volume / liquidity snapshot for a market, from the Gamma API."""
    condition_id: str
    volume: float
    liquidity: float
    closed: bool


class PolymarketClient:
    def __init__(self, timeout: int = 15):
        self.timeout = timeout
        self.session = requests.Session()

        # Retry on transient server/network errors with exponential backoff.
        retry = Retry(
            total=3,
            backoff_factor=1.5,            # 0s, 1.5s, 3s, ...
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.headers.update({"User-Agent": "polymarket-monitor/1.0"})

    # ----------------------------------------------------------------- positions
    def get_positions(self, wallet: str, min_value: float = 0.0) -> list[Position]:
        """Return current open positions for `wallet`.

        We request the largest positions first and filter out dust below
        `min_value` so we don't waste alerts (and Gamma lookups) on $0.01 scraps.
        """
        url = f"{DATA_API}/positions"
        params = {
            "user": wallet,
            "sizeThreshold": 0.1,    # API-side filter for tiny share counts
            "limit": 500,
            "sortBy": "CURRENT",     # current value, descending
            "sortDirection": "DESC",
        }
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            log.warning("Failed to fetch positions: %s", exc)
            return []

        raw = resp.json()
        if not isinstance(raw, list):
            log.warning("Unexpected positions payload (not a list): %r", raw)
            return []

        positions = [Position.from_api(item) for item in raw]
        # Drop dust. Keep redeemable positions regardless of value so we never
        # miss a resolution alert.
        return [
            p for p in positions
            if p.current_value >= min_value or p.redeemable
        ]

    # --------------------------------------------------------------- market stats
    def get_market_stats(self, condition_id: str) -> Optional[MarketStats]:
        """Fetch volume & liquidity for one market via the Gamma API.

        Returns None on failure so the caller can simply skip volume/liquidity
        rules for that market this cycle rather than crashing.
        """
        url = f"{GAMMA_API}/markets"
        try:
            resp = self.session.get(
                url, params={"condition_ids": condition_id}, timeout=self.timeout
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            log.debug("Failed to fetch market stats for %s: %s", condition_id, exc)
            return None

        data = resp.json()
        # Gamma returns a list of markets; we asked for exactly one.
        if isinstance(data, list):
            if not data:
                return None
            market = data[0]
        elif isinstance(data, dict):
            market = data
        else:
            return None

        def num(*keys):
            for k in keys:
                v = market.get(k)
                if v is not None:
                    try:
                        return float(v)
                    except (TypeError, ValueError):
                        continue
            return 0.0

        return MarketStats(
            condition_id=condition_id,
            # Gamma exposes both numeric and string variants depending on version;
            # try the numeric ones first, fall back to the plain names.
            volume=num("volumeNum", "volume", "volume24hr"),
            liquidity=num("liquidityNum", "liquidity"),
            closed=bool(market.get("closed", False)),
        )
