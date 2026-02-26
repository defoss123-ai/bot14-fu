from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class PairDTO:
    id: int
    exchange: str
    symbol: str
    status: str
    cycle: int
    pnl_usdt: float
    pnl_pct: float
    closed_trades: int
    autostart: bool
    config_json: str | None


@dataclass(frozen=True)
class ApiCredentialDTO:
    exchange: str
    api_key_enc: str
    api_secret_enc: str
    password_enc: str | None
    last_test_ok_at: datetime | None
